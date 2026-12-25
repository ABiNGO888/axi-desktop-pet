# -*- coding: utf-8 -*-
"""麦克风让路（mic_guard）：把麦克风优先让给其他正在用语音的应用。

豆包、WorkBuddy、微信等应用的语音输入 / 语音转文字会占用麦克风；阿蜥的离线唤醒
长期开着麦克风采集，会让对方识别不到。这里只读 Windows 默认录音设备上的音频会话
状态（WASAPI IAudioSessionControl2）：发现「其他进程」状态为 Active（正在采集）
时，阿蜥就把自己的采集流关掉，真正释放麦克风；对方结束、会话变回 Inactive 后，
阿蜥再自动恢复监听。

只做检测，不录音、不联网、不发送任何数据。
"""
import os
import threading
import time
from pathlib import Path

LOG_PATH = Path(__file__).with_name("mic_guard.log")
_LOCK = threading.Lock()
_NAME_CACHE = {}
_LAST_STATE = {"yielding": False}


def _log(event, **fields):
    try:
        line = time.strftime("[%Y-%m-%d %H:%M:%S] ") + event + " " + \
               " ".join("%s=%r" % (k, v) for k, v in fields.items()) + "\n"
        with open(LOG_PATH, "a", encoding="utf-8") as fh:
            fh.write(line)
            if fh.tell() > 256 * 1024:
                fh.seek(0)
                data = fh.read()
                fh.seek(0)
                fh.truncate()
                fh.write(data[-128 * 1024:])
    except Exception:
        pass


def _proc_name(pid):
    """PID → 可执行文件名（取不到返回空串）。带缓存。"""
    if pid in _NAME_CACHE:
        return _NAME_CACHE[pid]
    name = ""
    try:
        import ctypes
        from ctypes import wintypes
        k32 = ctypes.windll.kernel32
        h = k32.OpenProcess(0x1000, False, int(pid))  # PROCESS_QUERY_LIMITED_INFORMATION
        if h:
            try:
                buf = ctypes.create_unicode_buffer(512)
                size = wintypes.DWORD(512)
                if k32.QueryFullProcessImageNameW(h, 0, buf, ctypes.byref(size)):
                    name = os.path.basename(buf.value)
            finally:
                k32.CloseHandle(h)
    except Exception:
        pass
    _NAME_CACHE[pid] = name
    return name


def _active_capture_pids():
    """默认录音设备（控制台/多媒体/通信三个默认角色）上处于 Active 状态的采集进程 PID。"""
    pids = set()
    try:
        import comtypes
        try:
            comtypes.CoInitializeEx(comtypes.COINIT_MULTITHREADED)
        except Exception:
            pass  # 已初始化（RPC_E_CHANGED_MODE）也没关系
        from pycaw.utils import AudioUtilities, IAudioSessionManager2, IAudioSessionControl2, ERole
        enumr = AudioUtilities.GetDeviceEnumerator()
        if enumr is None:
            return pids
        seen_dev = set()
        for role in (ERole.eConsole.value, ERole.eMultimedia.value, ERole.eCommunications.value):
            try:
                dev = enumr.GetDefaultAudioEndpoint(1, role)  # 1 = eCapture
            except Exception:
                continue
            if not dev:
                continue
            try:
                dev_id = dev.GetId()
            except Exception:
                dev_id = id(dev)
            if dev_id in seen_dev:
                continue
            seen_dev.add(dev_id)
            try:
                iface = dev.Activate(IAudioSessionManager2._iid_, 23, None)  # CLSCTX_ALL = 23
                mgr = iface.QueryInterface(IAudioSessionManager2)
                se = mgr.GetSessionEnumerator()
                for i in range(se.GetCount()):
                    try:
                        ctl = se.GetSession(i)
                        ctl2 = ctl.QueryInterface(IAudioSessionControl2)
                        if ctl2 is None:
                            continue
                        if ctl2.GetState() == 1:  # AudioSessionStateActive
                            pid = int(ctl2.GetProcessId() or 0)
                            if pid:
                                pids.add(pid)
                    except Exception:
                        continue
            except Exception:
                continue
    except Exception:
        pass
    return pids


def other_mic_users(exclude_pids=None):
    """返回正在采集默认麦克风的「其他进程」名字列表（去重）。
    阿蜥自己的进程（以及 exclude_pids）不算。检测失败时返回 []（保守：不误让路）。"""
    if os.name != "nt":
        return []
    if exclude_pids is None:
        exclude_pids = {os.getpid()}
    else:
        exclude_pids = set(exclude_pids) | {os.getpid()}
    with _LOCK:
        pids = _active_capture_pids()
    names = []
    for pid in pids:
        if pid in (0, 4) or pid in exclude_pids:
            continue
        name = _proc_name(pid) or ("PID %d" % pid)
        if name not in names:
            names.append(name)
    now_yield = bool(names)
    if now_yield != _LAST_STATE["yielding"]:
        _LAST_STATE["yielding"] = now_yield
        _log("mic_users", users=names)
    return names