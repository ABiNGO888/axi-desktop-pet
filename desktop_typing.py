# -*- coding: utf-8 -*-
"""語音接管桌面打字：安全的視窗選擇、焦點確認、輸入驗證與跨平台後端。

設計原則：
- 只操作白名單/設定解析出的程式視窗；先確認前景視窗是目標本身，才送按鍵。
- 先用 UI Automation 找可編輯控件並確認焦點，輸入後讀回比對內容，成功才送出。
- 聊天軟體說「發送」時先留在輸入框，等使用者再說「送出」確認；首次每個 app 確認一次。
- 操作日誌只記 app、字數、是否送出與狀態，絕不記輸入內容。
"""
from __future__ import annotations

import ctypes
import os
import re
import shutil
import subprocess
import sys
import threading
import time
import unicodedata
from dataclasses import dataclass, field, replace

IS_WIN = sys.platform.startswith("win") or os.name == "nt"
MAX_TEXT_CHARS = 5000
DEFAULT_TIMEOUT = 10.0
PENDING_TTL = 45.0

_LOG_FN = None
_LOG_LOCK = threading.Lock()
_TRUSTED_APPS = set()
_TRUSTED_LOCK = threading.Lock()
_PENDING = None
_PENDING_LOCK = threading.Lock()
_CANCEL = threading.Event()


def set_logger(fn):
    global _LOG_FN
    _LOG_FN = fn


def _log(event, **fields):
    fn = _LOG_FN
    if fn is None:
        return
    try:
        fn(event, **fields)
    except Exception:
        pass


def request_cancel():
    _CANCEL.set()


def clear_cancel():
    _CANCEL.clear()


def reset_session():
    """測試/重新開始時清掉信任清單與待確認送出。"""
    with _TRUSTED_LOCK:
        _TRUSTED_APPS.clear()
    with _PENDING_LOCK:
        global _PENDING
        _PENDING = None
    _CANCEL.clear()


def _cancelled():
    if _CANCEL.is_set():
        return True
    if IS_WIN:
        try:
            return bool(_USER32.GetAsyncKeyState(0x1B) & 0x8000)  # VK_ESCAPE
        except Exception:
            return False
    return False


# ---------------------------------------------------------------------------
# 設定與 App 策略
# ---------------------------------------------------------------------------

@dataclass
class AppProfile:
    id: str
    kind: str = "generic"          # editor / browser / chat / generic
    aliases: tuple = ()
    launch: bool = False           # 沒開時是否允許阿蜥自動開啟
    new_tab: bool = False          # 編輯器先開新分頁/新檔
    chat: bool = False
    send_method: str = "unsupported"  # enter / ctrl_enter / button / unsupported
    confirm: bool = True
    timeout: float = DEFAULT_TIMEOUT


def _norm_token(value):
    text = unicodedata.normalize("NFKC", str(value or "")).strip().lower()
    text = re.sub(r"\.exe$", "", text)
    return re.sub(r"[\s_\-]+", "", text)


def _norm_title(value):
    text = unicodedata.normalize("NFKC", str(value or "")).casefold()
    return re.sub(r"[\s\-_—–·:：|()（）\[\]【】]+", "", text)


def typing_cfg(cfg):
    section = (cfg or {}).get("voice_actions", {}) or {}
    value = section.get("typing")
    return dict(value) if isinstance(value, dict) else {}


def typing_enabled(cfg):
    section = (cfg or {}).get("voice_actions", {}) or {}
    tc = section.get("typing") or {}
    if isinstance(tc, dict) and "enabled" in tc:
        return bool(tc.get("enabled"))
    return bool(section.get("allow_typing", True))


_PROFILES = [
    AppProfile(
        id="notepad", kind="editor",
        aliases=("记事本", "記事本", "notepad", "windowsnotepad", "notepad.exe", "windowsnotepad.exe"),
        launch=True, new_tab=True, send_method="unsupported", timeout=10.0,
    ),
    AppProfile(
        id="wechat", kind="chat",
        aliases=("微信", "wechat", "weixin", "wechat.exe", "weixin.exe"),
        chat=True, send_method="enter", confirm=True, timeout=12.0,
    ),
    AppProfile(
        id="feishu", kind="chat",
        aliases=("飞书", "飛書", "feishu", "lark", "feishu.exe", "lark.exe"),
        chat=True, send_method="enter", confirm=True, timeout=12.0,
    ),
    AppProfile(
        id="qq", kind="chat",
        aliases=("qq", "qqnt", "tim", "qq.exe", "qqnt.exe", "tim.exe"),
        chat=True, send_method="enter", confirm=True, timeout=12.0,
    ),
    AppProfile(
        id="dingtalk", kind="chat",
        aliases=("钉钉", "釘釘", "dingtalk", "dingtalk.exe"),
        chat=True, send_method="enter", confirm=True, timeout=12.0,
    ),
    AppProfile(
        id="telegram", kind="chat",
        aliases=("telegram", "tg", "telegram.exe"),
        chat=True, send_method="enter", confirm=True,
    ),
    AppProfile(
        id="slack", kind="chat",
        aliases=("slack", "slack.exe"),
        chat=True, send_method="enter", confirm=True,
    ),
    AppProfile(
        id="discord", kind="chat",
        aliases=("discord", "discord.exe"),
        chat=True, send_method="enter", confirm=True,
    ),
    AppProfile(
        id="whatsapp", kind="chat",
        aliases=("whatsapp", "whatsapp.exe"),
        chat=True, send_method="enter", confirm=True,
    ),
    AppProfile(
        id="chrome", kind="browser",
        aliases=("chrome", "googlechrome", "谷歌浏览器", "谷歌瀏覽器", "chrome浏览器", "chrome瀏覽器", "chrome.exe"),
        launch=False, chat=False, send_method="unsupported", timeout=12.0,
    ),
    AppProfile(
        id="edge", kind="browser",
        aliases=("edge", "msedge", "microsoftedge", "msedge.exe"),
        launch=False, chat=False, send_method="unsupported", timeout=12.0,
    ),
    AppProfile(
        id="firefox", kind="browser",
        aliases=("firefox", "火狐", "firefox.exe"),
        launch=False, chat=False, send_method="unsupported", timeout=12.0,
    ),
    AppProfile(
        id="vscode", kind="editor",
        aliases=("vscode", "visualstudiocode", "code", "code.exe"),
        launch=False, new_tab=True, send_method="unsupported", timeout=15.0,
    ),
    AppProfile(
        id="photoshop", kind="generic",
        aliases=("photoshop", "ps", "photoshop.exe"),
        launch=False, send_method="unsupported", timeout=30.0,
    ),
    AppProfile(
        id="blender", kind="generic",
        aliases=("blender", "blender.exe"),
        launch=False, send_method="unsupported", timeout=25.0,
    ),
]


def _override_for(names, cfg):
    overrides = typing_cfg(cfg).get("apps") or {}
    if not isinstance(overrides, dict):
        return None, ""
    norm_names = {_norm_token(x) for x in names if str(x or "").strip()}
    for raw_key, raw_val in overrides.items():
        key_norm = _norm_token(raw_key)
        if key_norm and key_norm in norm_names:
            return raw_val, str(raw_key)
    return None, ""


def profile_for(plan, cfg=None):
    names = [plan.get("name"), plan.get("key")]
    targets = plan.get("targets") or []
    if isinstance(targets, str):
        targets = [targets]
    for target in targets:
        raw = str(target or "").strip('"')
        if raw and not raw.lower().startswith(("ms-settings:", "http://", "https://")):
            names.append(os.path.basename(raw.replace("\\", "/")))
    norm_names = {_norm_token(x) for x in names if str(x or "").strip()}

    base = AppProfile(id="generic")
    for item in _PROFILES:
        aliases = {_norm_token(x) for x in item.aliases}
        if norm_names & aliases:
            base = replace(item)
            break

    override, override_key = _override_for(names, cfg)
    if override is None:
        return base
    if isinstance(override, str):
        override = {"send": override}
    if not isinstance(override, dict):
        return base
    pid = "custom:" + _norm_token(override_key) if base.id == "generic" else base.id
    send_method = override.get("send", override.get("send_method", base.send_method))
    kind = override.get("kind", base.kind)
    if override.get("browser") is True:
        kind = "browser"
    chat = bool(override.get("chat", base.chat))
    if override.get("chat") is True and kind == "generic":
        kind = "chat"
    launch = bool(override.get("launch", base.launch))
    new_tab = bool(override.get("new_tab", base.new_tab))
    confirm = bool(override.get("confirm", base.confirm))
    timeout = override.get("timeout", base.timeout)
    try:
        timeout = float(timeout)
    except Exception:
        timeout = base.timeout
    return AppProfile(
        id=pid, kind=kind, aliases=base.aliases, launch=launch, new_tab=new_tab,
        chat=chat, send_method=str(send_method or "unsupported"), confirm=confirm,
        timeout=timeout,
    )


def timeout_for(profile, plan, cfg):
    tc = typing_cfg(cfg)
    waits = tc.get("wait_seconds")
    if isinstance(waits, (int, float)):
        return max(1.0, float(waits))
    if isinstance(waits, dict):
        wanted = {_norm_token(x) for x in (plan.get("name"), plan.get("key"), profile.id)}
        for k, v in waits.items():
            if _norm_token(k) in wanted:
                try:
                    return max(1.0, float(v))
                except Exception:
                    pass
    return max(1.0, float(profile.timeout or DEFAULT_TIMEOUT))


# ---------------------------------------------------------------------------
# Windows 基礎 API
# ---------------------------------------------------------------------------

if IS_WIN:
    from ctypes import wintypes
    _USER32 = ctypes.WinDLL("user32", use_last_error=True)
    _KERNEL32 = ctypes.WinDLL("kernel32", use_last_error=True)
    _ADVAPI32 = ctypes.WinDLL("advapi32", use_last_error=True)

    _ENUM_PROC = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    _USER32.EnumWindows.argtypes = [_ENUM_PROC, wintypes.LPARAM]
    _USER32.EnumWindows.restype = wintypes.BOOL
    _USER32.IsWindow.argtypes = [wintypes.HWND]
    _USER32.IsWindow.restype = wintypes.BOOL
    _USER32.IsWindowVisible.argtypes = [wintypes.HWND]
    _USER32.IsWindowVisible.restype = wintypes.BOOL
    _USER32.IsIconic.argtypes = [wintypes.HWND]
    _USER32.IsIconic.restype = wintypes.BOOL
    _USER32.GetWindow.argtypes = [wintypes.HWND, wintypes.UINT]
    _USER32.GetWindow.restype = wintypes.HWND
    _USER32.GetWindowTextW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
    _USER32.GetWindowTextW.restype = ctypes.c_int
    _USER32.GetClassNameW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
    _USER32.GetClassNameW.restype = ctypes.c_int
    _USER32.GetWindowThreadProcessId.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.DWORD)]
    _USER32.GetWindowThreadProcessId.restype = wintypes.DWORD
    _USER32.GetWindowRect.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.RECT)]
    _USER32.GetWindowRect.restype = wintypes.BOOL
    _USER32.GetForegroundWindow.restype = wintypes.HWND
    _USER32.SetForegroundWindow.argtypes = [wintypes.HWND]
    _USER32.SetForegroundWindow.restype = wintypes.BOOL
    _USER32.BringWindowToTop.argtypes = [wintypes.HWND]
    _USER32.BringWindowToTop.restype = wintypes.BOOL
    _USER32.ShowWindow.argtypes = [wintypes.HWND, ctypes.c_int]
    _USER32.ShowWindow.restype = wintypes.BOOL
    _KERNEL32.GetCurrentThreadId.restype = wintypes.DWORD
    _USER32.AttachThreadInput.argtypes = [wintypes.DWORD, wintypes.DWORD, wintypes.BOOL]
    _USER32.AttachThreadInput.restype = wintypes.BOOL
    _USER32.GetAncestor.argtypes = [wintypes.HWND, wintypes.UINT]
    _USER32.GetAncestor.restype = wintypes.HWND
    _USER32.GetSystemMetrics.argtypes = [ctypes.c_int]
    _USER32.GetSystemMetrics.restype = ctypes.c_int
    _USER32.GetAsyncKeyState.argtypes = [ctypes.c_int]
    _USER32.GetAsyncKeyState.restype = ctypes.c_short
    _USER32.keybd_event.argtypes = [wintypes.BYTE, wintypes.BYTE, wintypes.DWORD, ctypes.c_void_p]
    _USER32.keybd_event.restype = None
    _USER32.OpenClipboard.argtypes = [wintypes.HWND]
    _USER32.OpenClipboard.restype = wintypes.BOOL
    _USER32.CloseClipboard.restype = wintypes.BOOL
    _USER32.EmptyClipboard.restype = wintypes.BOOL
    _USER32.EnumClipboardFormats.argtypes = [wintypes.UINT]
    _USER32.EnumClipboardFormats.restype = wintypes.UINT
    _USER32.GetClipboardData.argtypes = [wintypes.UINT]
    _USER32.GetClipboardData.restype = ctypes.c_void_p
    _USER32.SetClipboardData.argtypes = [wintypes.UINT, ctypes.c_void_p]
    _USER32.SetClipboardData.restype = ctypes.c_void_p
    _USER32.GetClipboardSequenceNumber.restype = wintypes.DWORD
    _USER32.SendMessageTimeoutW.argtypes = [
        wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM,
        wintypes.UINT, wintypes.UINT, ctypes.POINTER(ctypes.c_size_t),
    ]
    _USER32.SendMessageTimeoutW.restype = ctypes.c_ssize_t
    _KERNEL32.GlobalAlloc.argtypes = [wintypes.UINT, ctypes.c_size_t]
    _KERNEL32.GlobalAlloc.restype = ctypes.c_void_p
    _KERNEL32.GlobalLock.argtypes = [ctypes.c_void_p]
    _KERNEL32.GlobalLock.restype = ctypes.c_void_p
    _KERNEL32.GlobalUnlock.argtypes = [ctypes.c_void_p]
    _KERNEL32.GlobalUnlock.restype = wintypes.BOOL
    _KERNEL32.GlobalFree.argtypes = [ctypes.c_void_p]
    _KERNEL32.GlobalFree.restype = ctypes.c_void_p
    _KERNEL32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
    _KERNEL32.OpenProcess.restype = wintypes.HANDLE
    _KERNEL32.CloseHandle.argtypes = [wintypes.HANDLE]
    _KERNEL32.CloseHandle.restype = wintypes.BOOL
    _KERNEL32.GetCurrentProcess.restype = wintypes.HANDLE
    _ADVAPI32.OpenProcessToken.argtypes = [wintypes.HANDLE, wintypes.DWORD, ctypes.POINTER(wintypes.HANDLE)]
    _ADVAPI32.OpenProcessToken.restype = wintypes.BOOL
    _ADVAPI32.GetTokenInformation.argtypes = [
        wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p, wintypes.DWORD, ctypes.POINTER(wintypes.DWORD),
    ]
    _ADVAPI32.GetTokenInformation.restype = wintypes.BOOL
else:  # pragma: no cover - non-Windows 僅供測試 dispatch
    _USER32 = None
    _KERNEL32 = None
    _ADVAPI32 = None


_WINDOW_AUX_WORDS = (
    "gdi+", "dwm", "ime", "msctf", "tooltip", "toast", "program manager",
    "歌词", "歌詞", "desktop lyric", "systray", "tray", "dummy", "hidden message",
    "devtools", "developer tools", "开发人员工具", "開發人員工具",
    "extension:", "chrome extension", "nvidia overlay",
)
_WINDOW_BAD_CLASSES = {
    "shell_traywnd", "progman", "workerw", "ime", "msctfime ui", "tooltips_class32",
    "#32770", "sysshadow", "foregroundstaging",
}
_CLIP_TEXT_FORMATS = {1, 7, 13, 16}
_SEARCH_WORDS = ("搜索", "搜尋", "查找", "查找框", "search", "find", "地址", "address", "网址", "網址", "url")
_SEND_BUTTON_NAMES = {"发送", "發送", "送出", "send", "提交", "submit"}

_PROC_ALIASES = {
    "计算器": ("calculatorapp.exe", "calc.exe"),
    "记事本": ("notepad.exe", "windowsnotepad.exe"),
    "記事本": ("notepad.exe", "windowsnotepad.exe"),
    "画图": ("mspaint.exe", "paintapp.exe"),
    "任务管理器": ("taskmgr.exe",),
    "资源管理器": ("explorer.exe",),
    "设置": ("systemsettings.exe",),
    "微信": ("weixin.exe", "wechat.exe"),
    "wechat": ("weixin.exe", "wechat.exe"),
    "weixin": ("weixin.exe", "wechat.exe"),
    "飞书": ("feishu.exe", "lark.exe"),
    "飛書": ("feishu.exe", "lark.exe"),
    "feishu": ("feishu.exe", "lark.exe"),
    "lark": ("feishu.exe", "lark.exe"),
    "豆包": ("doubao.exe",),
    "chrome": ("chrome.exe",),
    "edge": ("msedge.exe",),
    "vscode": ("code.exe",),
    "code": ("code.exe",),
}


def exe_names_for(plan):
    targets = plan.get("targets") or []
    if isinstance(targets, str):
        targets = [targets]
    names = set()
    for target in targets:
        raw = os.path.expandvars(str(target)).strip('"')
        if raw.lower().startswith("ms-settings:"):
            continue
        base = os.path.basename(raw.replace("\\", "/")).lower()
        if base.endswith(".exe"):
            names.add(base)
    key = _norm_token(plan.get("key") or plan.get("name") or "")
    for alias, vals in _PROC_ALIASES.items():
        if alias and len(alias) >= 2 and alias in key:
            names.update(vals)
    if not names:
        for alias, vals in _PROC_ALIASES.items():
            if alias and (alias in key or key in alias):
                names.update(vals)
                break
    return tuple(sorted(names))


def _proc_pids(exe_names):
    if not exe_names:
        return set()
    wanted = {str(n).lower() for n in exe_names}
    pids = set()
    try:
        import psutil
        for proc in psutil.process_iter(["pid", "name"]):
            try:
                name = (proc.info.get("name") or "").lower()
                if name in wanted:
                    pids.add(int(proc.info["pid"]))
            except Exception:
                continue
    except Exception:
        pass
    return pids


def _window_rect(hwnd):
    rect = wintypes.RECT()
    if not _USER32.GetWindowRect(hwnd, ctypes.byref(rect)):
        return None
    return (rect.left, rect.top, rect.right, rect.bottom)


def _list_windows(pids=None):
    """回傳可見、無 owner、非輔助的主視窗，順序即 Z-order（最上層在前）。"""
    if not IS_WIN:
        return []
    out = []
    fg = _USER32.GetForegroundWindow()
    try:
        vx = _USER32.GetSystemMetrics(76)
        vy = _USER32.GetSystemMetrics(77)
        vw = _USER32.GetSystemMetrics(78)
        vh = _USER32.GetSystemMetrics(79)
        virtual = (vx, vy, vx + max(0, vw), vy + max(0, vh))
    except Exception:
        virtual = (0, 0, 0, 0)
    z = 0

    @ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    def _cb(hwnd, _lparam):
        nonlocal z
        try:
            if not _USER32.IsWindowVisible(hwnd):
                return True
            if _USER32.GetWindow(hwnd, 4):  # GW_OWNER
                return True
            title_buf = ctypes.create_unicode_buffer(512)
            _USER32.GetWindowTextW(hwnd, title_buf, 512)
            title = title_buf.value.strip()
            if not title:
                return True
            lowered = title.casefold()
            if any(word in lowered for word in _WINDOW_AUX_WORDS):
                return True
            cls_buf = ctypes.create_unicode_buffer(256)
            _USER32.GetClassNameW(hwnd, cls_buf, 256)
            if cls_buf.value.casefold() in _WINDOW_BAD_CLASSES:
                return True
            pid = wintypes.DWORD()
            _USER32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
            if pids is not None and pid.value not in pids:
                return True
            rect = _window_rect(hwnd)
            if not rect:
                return True
            left, top, right, bottom = rect
            width, height = right - left, bottom - top
            if width < 160 or height < 100:
                return True
            iconic = bool(_USER32.IsIconic(hwnd))
            onscreen = True
            if not iconic and virtual[2] > virtual[0] and virtual[3] > virtual[1]:
                ix1, iy1 = max(left, virtual[0]), max(top, virtual[1])
                ix2, iy2 = min(right, virtual[2]), min(bottom, virtual[3])
                if ix2 <= ix1 or iy2 <= iy1:
                    onscreen = False
            out.append({
                "hwnd": int(hwnd), "title": title, "class": cls_buf.value,
                "pid": int(pid.value), "rect": rect, "area": width * height,
                "iconic": iconic, "onscreen": onscreen, "z_index": z,
                "is_foreground": int(hwnd) == int(fg or 0),
            })
            z += 1
        except Exception:
            pass
        return True

    try:
        _USER32.EnumWindows(_cb, 0)
    except Exception as exc:
        _log("window_enum_failed", error=repr(exc))
    return out


def _select_window(windows, plan):
    """從候選主視窗挑目標；回傳 (window, status)。status: ok / none / ambiguous。"""
    if not windows:
        return None, "none"
    hint = str(plan.get("window_hint") or "").strip()
    strict = bool(plan.get("window_hint_strict"))
    pool = windows
    if strict and hint:
        nh = _norm_title(hint)
        matched = [w for w in windows if nh and nh in _norm_title(w["title"])]
        if not matched:
            return None, "none"
        if len(matched) > 1:
            fg = [w for w in matched if w["is_foreground"]]
            if not fg:
                return None, "ambiguous"
            return fg[0], "ok"
        pool = matched
    fg = [w for w in pool if w["is_foreground"]]
    if fg:
        return fg[0], "ok"
    ordered = sorted(pool, key=lambda w: (
        1 if w["iconic"] else 0,
        0 if w["onscreen"] else 1,
        w["z_index"],
    ))
    return ordered[0], "ok"


def resolve_running_app(name):
    """用視窗標題找正在跑的未知 app，回傳唯一 exe 路徑；不明確回 None。"""
    if not IS_WIN or not name or len(_norm_title(name)) < 2:
        return None
    nh = _norm_title(name)
    wins = [w for w in _list_windows(None) if nh in _norm_title(w["title"])]
    if not wins:
        return None
    exes = set()
    try:
        import psutil
        for pid in {w["pid"] for w in wins}:
            try:
                exes.add(psutil.Process(pid).exe())
            except Exception:
                continue
    except Exception:
        return None
    if len(exes) == 1:
        return next(iter(exes))
    return None


def _foreground_hwnd():
    try:
        return int(_USER32.GetForegroundWindow() or 0)
    except Exception:
        return 0


def _foreground_is(hwnd):
    return bool(hwnd) and _foreground_hwnd() == int(hwnd)


def _activate_window(hwnd, timeout=2.5):
    """把指定 hwnd 切到真正前景；成功回傳 True。"""
    if not IS_WIN or not _USER32.IsWindow(hwnd):
        return False
    deadline = time.monotonic() + max(0.5, timeout)
    try:
        if _USER32.IsIconic(hwnd):
            _USER32.ShowWindow(hwnd, 9)  # SW_RESTORE
    except Exception:
        pass
    attempt = 0
    while time.monotonic() < deadline:
        if _cancelled():
            return False
        if _foreground_is(hwnd):
            return True
        try:
            _USER32.ShowWindow(hwnd, 5)  # SW_SHOW
            _USER32.BringWindowToTop(hwnd)
            _USER32.SetForegroundWindow(hwnd)
        except Exception:
            pass
        if _foreground_is(hwnd):
            return True
        # Alt 鍵解鎖 SetForegroundWindow 限制，再 AttachThreadInput 強制切換。
        try:
            fg = _foreground_hwnd()
            cur_tid = _KERNEL32.GetCurrentThreadId()
            fg_pid = wintypes.DWORD()
            fg_tid = _USER32.GetWindowThreadProcessId(fg, ctypes.byref(fg_pid)) if fg else 0
            tgt_pid = wintypes.DWORD()
            tgt_tid = _USER32.GetWindowThreadProcessId(hwnd, ctypes.byref(tgt_pid))
            attached = []
            for tid in {fg_tid, tgt_tid}:
                if tid and tid != cur_tid:
                    if _USER32.AttachThreadInput(cur_tid, tid, True):
                        attached.append(tid)
            try:
                _USER32.keybd_event(0x12, 0, 0, None)  # Alt down
                _USER32.keybd_event(0x12, 0, 2, None)  # Alt up
                _USER32.BringWindowToTop(hwnd)
                _USER32.SetForegroundWindow(hwnd)
            finally:
                for tid in attached:
                    _USER32.AttachThreadInput(cur_tid, tid, False)
        except Exception:
            pass
        if _foreground_is(hwnd):
            return True
        attempt += 1
        time.sleep(0.12)
    return _foreground_is(hwnd)


def _is_elevated(pid):
    if not IS_WIN:
        return False
    handle = None
    token = None
    try:
        handle = _KERNEL32.OpenProcess(0x1000, False, int(pid))  # PROCESS_QUERY_LIMITED_INFORMATION
        if not handle:
            return False
        token = wintypes.HANDLE()
        if not _ADVAPI32.OpenProcessToken(handle, 0x0008, ctypes.byref(token)):  # TOKEN_QUERY
            return False
        elevation = wintypes.DWORD(0)
        size = wintypes.DWORD()
        ok = _ADVAPI32.GetTokenInformation(token, 20, ctypes.byref(elevation), ctypes.sizeof(elevation), ctypes.byref(size))
        return bool(ok and elevation.value)
    except Exception:
        return False
    finally:
        try:
            if token and token.value:
                _KERNEL32.CloseHandle(token)
        except Exception:
            pass
        try:
            if handle:
                _KERNEL32.CloseHandle(handle)
        except Exception:
            pass


def _current_pid():
    return os.getpid()


def _elevation_blocked(pids):
    """目標以管理員執行、阿蜥不是管理員 → UIPI 會擋按鍵，先明確回報。"""
    if not IS_WIN:
        return False
    if _is_elevated(_current_pid()):
        return False
    return any(_is_elevated(pid) for pid in pids or ())


# ---------------------------------------------------------------------------
# UI Automation
# ---------------------------------------------------------------------------

_UIA_MODULE_LOCK = threading.Lock()
_UIA_MODULE = None


def _uia_module():
    global _UIA_MODULE
    with _UIA_MODULE_LOCK:
        if _UIA_MODULE is None:
            import comtypes
            import comtypes.client
            try:
                comtypes.CoInitialize()
            except Exception:
                pass
            comtypes.client.GetModule("UIAutomationCore.dll")
            from comtypes.gen import UIAutomationClient as UIA
            _UIA_MODULE = UIA
        return _UIA_MODULE


def _new_uia():
    UIA = _uia_module()
    import comtypes.client
    uia = comtypes.client.CreateObject(UIA.CUIAutomation, interface=UIA.IUIAutomation)
    return uia, UIA


def _pattern(el, pattern_id, iface):
    try:
        raw = el.GetCurrentPattern(pattern_id)
        if raw is None:
            return None
        return raw.QueryInterface(iface)
    except Exception:
        return None


def _rid(el):
    try:
        return tuple(el.GetRuntimeId())
    except Exception:
        return None


def _el_bounds(el):
    try:
        r = el.CurrentBoundingRectangle
        return (int(r.left), int(r.top), int(r.right), int(r.bottom))
    except Exception:
        return None


def _rect_area(rect):
    if not rect:
        return 0
    return max(0, rect[2] - rect[0]) * max(0, rect[3] - rect[1])


def _el_secure(el):
    try:
        return bool(el.CurrentIsPassword)
    except Exception:
        return False


def _el_readonly(el, UIA):
    vp = _pattern(el, 10002, UIA.IUIAutomationValuePattern)
    if vp is not None:
        try:
            return bool(vp.CurrentIsReadOnly)
        except Exception:
            return False
    return False


def _name_is_search(el):
    parts = []
    for attr in ("CurrentName", "CurrentAutomationId", "CurrentHelpText"):
        try:
            parts.append(str(getattr(el, attr) or ""))
        except Exception:
            pass
    joined = " ".join(parts).casefold()
    return any(word in joined for word in _SEARCH_WORDS)


def _belongs_to_window(uia, el, hwnd, pids):
    try:
        if int(el.CurrentProcessId) not in pids:
            return False
    except Exception:
        return False
    try:
        nh = int(el.CurrentNativeWindowHandle or 0)
    except Exception:
        nh = 0
    if nh:
        try:
            root = int(_USER32.GetAncestor(nh, 2) or nh)
        except Exception:
            root = nh
        if root == int(hwnd) or nh == int(hwnd):
            return True
    # Chromium 等 DOM 控件沒有 native hwnd：要求目標視窗正好在前景且 PID 相符。
    if _foreground_is(hwnd):
        return True
    # 往上找父元件，看是否落在目標視窗。
    try:
        walker = uia.ControlViewWalker
        cur = el
        for _ in range(12):
            cur = walker.GetParentElement(cur)
            if cur is None:
                break
            try:
                cur_h = int(cur.CurrentNativeWindowHandle or 0)
            except Exception:
                cur_h = 0
            if cur_h and int(_USER32.GetAncestor(cur_h, 2) or cur_h) == int(hwnd):
                return True
    except Exception:
        pass
    return False


def _editable_status(el, UIA, profile, win_rect, focused=False):
    """回傳 ok / search / chrome / secure / readonly / not_editable。"""
    try:
        if not el.CurrentIsEnabled or el.CurrentIsOffscreen:
            return "not_editable"
        ct = int(el.CurrentControlType)
    except Exception:
        return "not_editable"
    if _el_secure(el):
        return "secure"
    if _name_is_search(el):
        return "search"
    bounds = _el_bounds(el)
    if _rect_area(bounds) < 120:
        return "not_editable"
    if profile.kind == "browser" and bounds and win_rect:
        if bounds[1] < win_rect[1] + 100 and bounds[3] < win_rect[1] + 180:
            return "chrome"
    if _el_readonly(el, UIA):
        return "readonly"
    vp = _pattern(el, 10002, UIA.IUIAutomationValuePattern)
    if ct == 50004:  # Edit
        return "ok"
    if ct == 50030:  # Document
        if profile.kind == "browser":
            return "ok" if vp is not None else "not_editable"
        return "ok"
    if ct == 50003 and focused and vp is not None:  # ComboBox editable
        return "ok"
    if focused and vp is not None:
        return "ok"
    return "not_editable"


def _focused_control(uia, UIA, hwnd, pids, profile, win_rect):
    """檢查目前焦點元件；不在目標或不可編輯回 (None, 狀態)。"""
    try:
        fg = uia.GetFocusedElement()
    except Exception:
        return None, "focus_failed"
    if fg is None:
        return None, "focus_failed"
    if not _belongs_to_window(uia, fg, hwnd, pids):
        return None, "focus_failed"
    status = _editable_status(fg, UIA, profile, win_rect, focused=True)
    if status == "secure":
        return None, "input_secure"
    if status == "readonly":
        return None, "input_readonly"
    if status != "ok":
        return None, "input_not_found"
    return fg, None


def _find_control_candidates(uia, UIA, root, hwnd, pids, profile, win_rect):
    if root is None:
        return [], False
    if profile.kind == "browser":
        # 瀏覽器只接受「使用者目前焦點所在的輸入框」，不亂掃描、不碰網址列。
        return [], False
    candidates = []
    for control_type in (50004, 50030):
        try:
            cond = uia.CreatePropertyCondition(30003, control_type)
            found = root.FindAll(4, cond)  # Descendants
        except Exception:
            continue
        try:
            count = min(int(found.Length), 300)
        except Exception:
            continue
        for i in range(count):
            try:
                el = found.GetElement(i)
            except Exception:
                continue
            status = _editable_status(el, UIA, profile, win_rect, focused=False)
            if status in ("secure", "readonly"):
                continue
            if status != "ok":
                continue
            if not _belongs_to_window(uia, el, hwnd, pids):
                continue
            bounds = _el_bounds(el)
            area = _rect_area(bounds)
            if area < 200:
                continue
            bottom_ratio = 0.0
            if bounds and win_rect and win_rect[3] > win_rect[1]:
                bottom_ratio = max(0.0, min(1.0, (bounds[3] - win_rect[1]) / float(win_rect[3] - win_rect[1])))
            score = area * (1.0 + 0.6 * bottom_ratio if profile.kind == "chat" else 1.0)
            candidates.append({"el": el, "area": area, "bounds": bounds, "score": score})
    return candidates, True


def _choose_candidate(cands, profile):
    if not cands:
        return None, "input_not_found"
    if len(cands) == 1:
        return cands[0]["el"], None
    ordered = sorted(cands, key=lambda c: c["score"], reverse=True)
    if profile.kind in ("chat", "editor"):
        return ordered[0]["el"], None
    # 通用軟體：沒有明顯唯一的最大輸入框就停手，避免打進搜尋框/錯誤欄位。
    if ordered[0]["area"] >= ordered[1]["area"] * 2.0:
        return ordered[0]["el"], None
    return None, "input_not_found"


def _click_center(bounds):
    if not bounds:
        return False
    x = int((bounds[0] + bounds[2]) / 2)
    y = int((bounds[1] + bounds[3]) / 2)
    try:
        from pynput.mouse import Controller as MouseController
        mouse = MouseController()
        old = mouse.position
        mouse.position = (x, y)
        time.sleep(0.05)
        mouse.click(__import__("pynput.mouse", fromlist=["Button"]).Button.left)
        time.sleep(0.12)
        try:
            mouse.position = old
        except Exception:
            pass
        return True
    except Exception:
        try:
            _USER32.SetCursorPos(x, y)
            _USER32.mouse_event(0x0002, 0, 0, 0, None)
            _USER32.mouse_event(0x0004, 0, 0, 0, None)
            return True
        except Exception:
            return False


def _focus_control(uia, UIA, hwnd, pids, profile, win_rect, root=None):
    """找到可編輯控件並確認焦點在它身上；回傳 (control, error_status, detail)。"""
    fg = None
    try:
        fg = uia.GetFocusedElement()
    except Exception:
        fg = None
    fg_status = None
    if fg is not None and _belongs_to_window(uia, fg, hwnd, pids):
        fg_status = _editable_status(fg, UIA, profile, win_rect, focused=True)
        if fg_status == "secure":
            return None, "input_secure", "focused_secure"
        if fg_status == "ok":
            return fg, None, "focused"

    if root is None:
        root = _root_for(uia, hwnd)
    cands, scanned = _find_control_candidates(uia, UIA, root=root, hwnd=hwnd,
                                              pids=pids, profile=profile, win_rect=win_rect)
    el, err = _choose_candidate(cands, profile)
    if el is None:
        if fg_status == "readonly":
            return None, "input_readonly", "focused_readonly"
        detail = "browser_needs_focus" if profile.kind == "browser" else (fg_status or err or "no_candidate")
        return None, "input_not_found", detail

    rid = _rid(el)
    if not _foreground_is(hwnd):
        return None, "focus_failed", "window_not_foreground"
    try:
        el.SetFocus()
    except Exception:
        pass
    time.sleep(0.15)
    cur, cur_err = _focused_control(uia, UIA, hwnd, pids, profile, win_rect)
    if cur is not None and (rid is None or _rid(cur) == rid):
        return cur, None, "setfocus"
    # SetFocus 沒生效 → 點一下控件中心（點擊後恢復游標位置）。
    bounds = _el_bounds(el)
    if bounds and _click_center(bounds):
        time.sleep(0.15)
        cur, cur_err = _focused_control(uia, UIA, hwnd, pids, profile, win_rect)
        if cur is not None and (rid is None or _rid(cur) == rid):
            return cur, None, "click"
        if cur is not None:
            # 有些控件點擊後焦點在內層元素；只要仍是可編輯且同視窗即可。
            return cur, None, "click_inner"
    if cur_err == "input_secure":
        return None, "input_secure", "secure"
    return None, "focus_failed", "focus_verify_failed"


def _root_for(uia, hwnd):
    try:
        return uia.ElementFromHandle(hwnd)
    except Exception:
        return None


_READ_WM_LOCK = threading.Lock()


def _read_control(el, UIA, uia=None, hwnd=None):
    """讀取控件內容。回傳 dict: readable / text / method / secure / readonly。"""
    out = {"readable": False, "text": "", "method": "", "secure": False, "readonly": False}
    if el is None:
        return out
    if _el_secure(el):
        out["secure"] = True
        return out
    vp = _pattern(el, 10002, UIA.IUIAutomationValuePattern)
    if vp is not None:
        try:
            out["readonly"] = bool(vp.CurrentIsReadOnly)
            out["text"] = str(vp.CurrentValue or "")
            out["method"] = "value"
            out["readable"] = True
            return out
        except Exception:
            pass
    tp = _pattern(el, 10014, UIA.IUIAutomationTextPattern)
    if tp is not None:
        try:
            text = tp.DocumentRange.GetText(-1)
            out["text"] = str(text or "")
            out["method"] = "text"
            out["readable"] = True
            return out
        except Exception:
            pass
    try:
        nh = int(el.CurrentNativeWindowHandle or 0)
    except Exception:
        nh = 0
    if nh and IS_WIN:
        buf = ctypes.create_unicode_buffer(32768)
        result = ctypes.c_size_t(0)
        ok = _USER32.SendMessageTimeoutW(nh, 0x000D, 32768, ctypes.cast(buf, ctypes.c_void_p),
                                         0x0002, 350, ctypes.byref(result))
        if ok:
            out["text"] = buf.value
            out["method"] = "wm_gettext"
            out["readable"] = True
    return out


def _normalize_text(value):
    return str(value or "").replace("\r\n", "\n").replace("\r", "\n")


def _verify_text(before, after, expected):
    if before is None:
        return bool(after)
    nb, na, ne = _normalize_text(before), _normalize_text(after), _normalize_text(expected)
    if not ne:
        return False
    return na != nb and ne in na


# ---------------------------------------------------------------------------
# 剪貼簿與鍵盤輸入
# ---------------------------------------------------------------------------

def _open_clipboard_retry(attempts=8, delay=0.08):
    for _ in range(max(1, attempts)):
        if _USER32.OpenClipboard(None):
            return True
        time.sleep(delay)
    return False


def _win_clipboard_snapshot():
    """回傳 (saved_text, pure_text_or_empty)。含圖片/檔案等豐富格式時回 (None, False)。"""
    if not IS_WIN:
        return None, False
    try:
        if not _open_clipboard_retry():
            return None, False
        try:
            formats = []
            fmt = 0
            while True:
                fmt = _USER32.EnumClipboardFormats(fmt)
                if not fmt:
                    break
                formats.append(fmt)
            if any(f not in _CLIP_TEXT_FORMATS for f in formats):
                return None, False
            if not formats:
                return "", True
            text = ""
            if 13 in formats:
                handle = _USER32.GetClipboardData(13)
                if not handle:
                    return None, False
                ptr = _KERNEL32.GlobalLock(handle)
                if not ptr:
                    return None, False
                try:
                    text = ctypes.wstring_at(ptr)
                finally:
                    _KERNEL32.GlobalUnlock(handle)
            elif 1 in formats:
                handle = _USER32.GetClipboardData(1)
                ptr = _KERNEL32.GlobalLock(handle) if handle else None
                if not ptr:
                    return None, False
                try:
                    text = ctypes.string_at(ptr).decode("mbcs", "replace")
                finally:
                    _KERNEL32.GlobalUnlock(handle)
            return text, True
        finally:
            _USER32.CloseClipboard()
    except Exception as exc:
        _log("clipboard_snapshot_failed", error=repr(exc))
        return None, False


def _win_set_clipboard_text(text):
    if not IS_WIN:
        return False
    handle = None
    owned = True
    try:
        data = (str(text) + "\0").encode("utf-16-le")
        handle = _KERNEL32.GlobalAlloc(0x0002, len(data))
        if not handle:
            return False
        ptr = _KERNEL32.GlobalLock(handle)
        if not ptr:
            _KERNEL32.GlobalFree(handle)
            return False
        try:
            ctypes.memmove(ptr, data, len(data))
        finally:
            _KERNEL32.GlobalUnlock(handle)
        if not _open_clipboard_retry(4, 0.08):
            _KERNEL32.GlobalFree(handle)
            return False
        try:
            if not _USER32.EmptyClipboard():
                return False
            if not _USER32.SetClipboardData(13, handle):
                return False
            owned = False
            return True
        finally:
            if owned and handle:
                _KERNEL32.GlobalFree(handle)
            _USER32.CloseClipboard()
    except Exception as exc:
        _log("clipboard_set_failed", error=repr(exc))
        try:
            if owned and handle:
                _KERNEL32.GlobalFree(handle)
        except Exception:
            pass
        return False


def _restore_clipboard(saved_text, expected_seq):
    """只有在剪貼簿沒被別人改動時才還原，避免蓋掉使用者剛複製的新內容。"""
    if not IS_WIN:
        return
    try:
        if expected_seq is not None and int(_USER32.GetClipboardSequenceNumber()) != int(expected_seq):
            _log("clipboard_restore_skipped", reason="user_changed")
            return
        for _ in range(3):
            if _win_set_clipboard_text(saved_text or ""):
                return
            time.sleep(0.08)
        _log("clipboard_restore_failed")
    except Exception as exc:
        _log("clipboard_restore_failed", error=repr(exc))


def _press_combo(ctrl_key, key_char):
    from pynput.keyboard import Controller, Key
    kb = Controller()
    with kb.pressed(ctrl_key):
        kb.press(key_char)
        kb.release(key_char)


def _press_enter():
    from pynput.keyboard import Controller, Key
    kb = Controller()
    kb.press(Key.enter)
    kb.release(Key.enter)


def _press_ctrl_enter():
    from pynput.keyboard import Controller, Key
    _press_combo(Key.ctrl, Key.enter)


def _press_ctrl_v():
    from pynput.keyboard import Controller, Key
    _press_combo(Key.ctrl, "v")


def _press_ctrl_n():
    from pynput.keyboard import Controller, Key
    _press_combo(Key.ctrl, "n")


def _type_unicode(text, hwnd, newline_with_shift=False):
    """Unicode 直打備援（剪貼簿含圖片/檔案時用）；分段避免長時間卡住。"""
    from pynput.keyboard import Controller, Key
    kb = Controller()
    lines = _normalize_text(text).split("\n")
    for li, line in enumerate(lines):
        pos = 0
        while pos < len(line):
            if _cancelled():
                return False, "cancelled"
            if not _foreground_is(hwnd):
                return False, "focus_lost"
            chunk = line[pos:pos + 64]
            kb.type(chunk)
            pos += len(chunk)
            time.sleep(0.003)
        if li < len(lines) - 1:
            if not _foreground_is(hwnd):
                return False, "focus_lost"
            if newline_with_shift:
                with kb.pressed(Key.shift):
                    kb.press(Key.enter)
                    kb.release(Key.enter)
            else:
                kb.press(Key.enter)
                kb.release(Key.enter)
    return True, "unicode"


def _insert_text(uia, UIA, control, hwnd, pids, profile, win_rect, text):
    """送入文字並讀回驗證；成功才回 status=ok。"""
    before_info = _read_control(control, UIA, uia, hwnd)
    if before_info.get("secure"):
        return {"status": "input_secure", "method": ""}
    if before_info.get("readonly"):
        return {"status": "input_readonly", "method": ""}
    before = before_info["text"] if before_info.get("readable") else None
    expected = text
    # 慢 Electron/大型 app 可透過 per-app timeout 放寬讀回等待；最多 5 秒。
    verify_wait = max(2.2, min(5.0, float(profile.timeout or DEFAULT_TIMEOUT) * 0.25))

    def _verify_status():
        deadline = time.monotonic() + verify_wait
        last = None
        while time.monotonic() < deadline:
            if _cancelled():
                return "cancelled", last
            if not _foreground_is(hwnd):
                return "focus_lost", last
            cur = _read_control(control, UIA, uia, hwnd)
            last = cur
            if cur.get("secure"):
                return "input_secure", cur
            if cur.get("readable"):
                if _verify_text(before, cur.get("text"), expected):
                    return "ok", cur
            time.sleep(0.1)
        return "timeout", last

    saved, snapshot_ok = _win_clipboard_snapshot()
    if snapshot_ok:
        if not _win_set_clipboard_text(text):
            _log("type_clipboard_unavailable", name=profile.id)
        else:
            seq = None
            try:
                seq = int(_USER32.GetClipboardSequenceNumber())
            except Exception:
                pass
            try:
                if not _foreground_is(hwnd):
                    return {"status": "focus_lost", "method": "clipboard"}
                _press_ctrl_v()
                status, final = _verify_status()
                if status == "ok":
                    return {"status": "ok", "method": "clipboard"}
                if status in ("cancelled", "focus_lost", "input_secure"):
                    return {"status": status, "method": "clipboard"}
                # 可讀回但完全沒變化 → 改用 Unicode 直打一次（避免重複貼上）。
                if final is not None and final.get("readable") and _normalize_text(final.get("text")) == _normalize_text(before or ""):
                    _log("type_paste_noop", name=profile.id)
                else:
                    if final is None or not final.get("readable"):
                        # 等不到可讀回內容：無法確認就直接停手，不送出。
                        return {"status": "verify_unavailable", "method": "clipboard"}
                    return {"status": "verify_failed", "method": "clipboard"}
            finally:
                _restore_clipboard(saved, seq)

    if not _foreground_is(hwnd):
        return {"status": "focus_lost", "method": "unicode"}
    typed, detail = _type_unicode(text, hwnd, newline_with_shift=bool(profile.chat))
    if not typed:
        return {"status": detail, "method": "unicode"}
    status, final = _verify_status()
    if status == "ok":
        return {"status": "ok", "method": "unicode"}
    if status in ("cancelled", "focus_lost", "input_secure"):
        return {"status": status, "method": "unicode"}
    if final is None or not final.get("readable"):
        return {"status": "verify_unavailable", "method": "unicode"}
    return {"status": "verify_failed", "method": "unicode"}


def _find_send_button(uia, UIA, root, hwnd, pids):
    if root is None:
        return None
    try:
        cond = uia.CreatePropertyCondition(30003, 50000)  # Button
        found = root.FindAll(4, cond)
    except Exception:
        return None
    try:
        count = min(int(found.Length), 80)
    except Exception:
        return None
    for i in range(count):
        try:
            el = found.GetElement(i)
            if not el.CurrentIsEnabled or el.CurrentIsOffscreen:
                continue
            if not _belongs_to_window(uia, el, hwnd, pids):
                continue
            name = str(el.CurrentName or "").strip().casefold()
            if name in _SEND_BUTTON_NAMES:
                return el
        except Exception:
            continue
    return None


def _invoke_send_button(uia, UIA, hwnd, pids):
    root = _root_for(uia, hwnd)
    btn = _find_send_button(uia, UIA, root, hwnd, pids)
    if btn is None:
        return False
    try:
        pattern = _pattern(btn, 10000, UIA.IUIAutomationInvokePattern)
        if pattern is None:
            return False
        pattern.Invoke()
        return True
    except Exception:
        return False


def _press_send_method(uia, UIA, hwnd, pids, method):
    if method == "enter":
        _press_enter()
        return True
    if method == "ctrl_enter":
        _press_ctrl_enter()
        return True
    if method == "button":
        return _invoke_send_button(uia, UIA, hwnd, pids)
    return False


# ---------------------------------------------------------------------------
# 待確認送出
# ---------------------------------------------------------------------------

@dataclass
class PendingSend:
    app_name: str
    profile: AppProfile
    trust_key: str
    hwnd: int
    pids: tuple
    text: str
    method: str
    window_title: str
    created: float = field(default_factory=time.monotonic)


def _set_pending(pending):
    global _PENDING
    with _PENDING_LOCK:
        _PENDING = pending


def peek_pending():
    global _PENDING
    with _PENDING_LOCK:
        pending = _PENDING
    if pending is None:
        return None
    if time.monotonic() - pending.created > PENDING_TTL:
        with _PENDING_LOCK:
            if _PENDING is pending:
                _PENDING = None
        return None
    return pending


def clear_pending(reason=""):
    global _PENDING
    with _PENDING_LOCK:
        pending = _PENDING
        _PENDING = None
    if pending is not None:
        _log("pending_cleared", name=pending.app_name, reason=reason or "cleared", chars=len(pending.text))


def _norm_phrase(text):
    t = _norm_title(text)
    return re.sub(r"[，,。.!！?？~～、;；:：\"'“”「」『』]+", "", t)


def _looks_like_typing_command(t):
    return any(w in t for w in (
        "输入", "輸入", "打字", "打到", "寫到", "写到", "打入", "填入", "打上",
        "打开", "打開", "啟動", "启动", "播放", "音量", "设置", "設定", "關閉", "关闭"))


def is_confirm_phrase(text):
    t = _norm_phrase(text)
    if not t:
        return False
    exact = {"送出", "发送", "發送", "确认", "確認", "确认送出", "確認送出", "送出吧", "发送吧",
             "好送出", "是的", "对", "對", "yes", "send", "confirm", "ok"}
    if t in exact or t in {"sendit", "sendmessage"}:
        return True
    if len(t) <= 10 and any(w in t for w in ("送出", "发送", "發送", "确认", "確認")):
        if _looks_like_typing_command(t):
            return False  # 「在記事本輸入確認送出」是新指令，不是回覆待確認
        return not any(w in t for w in ("不", "别", "別", "取消", "不要", "先不"))
    return False


def is_cancel_phrase(text):
    t = _norm_phrase(text)
    if not t:
        return False
    exact = {"取消", "不要送", "不要发送", "不要發送", "别送", "別送", "不送", "不发送", "不發送",
             "算了", "停下", "停止", "cancel", "no", "nope", "stop"}
    if t in exact:
        return True
    if len(t) <= 10 and any(w in t for w in ("取消", "不要送", "不送", "別送", "别送", "算了")):
        if _looks_like_typing_command(t):
            return False  # 「在記事本輸入取消」不是取消送出
        return True
    return False


def _trusted_from_cfg(cfg, trust_key, profile):
    with _TRUSTED_LOCK:
        if trust_key in _TRUSTED_APPS:
            return True
    tc = typing_cfg(cfg)
    trusted = tc.get("trusted_apps") or []
    if isinstance(trusted, (list, tuple)):
        wanted = {_norm_token(x) for x in (profile.id, trust_key)}
        return bool(wanted & {_norm_token(x) for x in trusted})
    return False


def _mark_trusted(trust_key):
    with _TRUSTED_LOCK:
        _TRUSTED_APPS.add(trust_key)


def _confirm_policy(cfg, profile):
    tc = typing_cfg(cfg)
    raw = tc.get("confirm_send", "first")
    if raw is False or raw in ("never", "off", "no", 0):
        return "never"
    if raw in ("always", "all", "yes"):
        return "always"
    if not profile.confirm:
        return "never"
    return "first"


def _send_and_check(uia, UIA, control, hwnd, pids, method, text, expect_cleared=True):
    """按發送鍵並檢查輸入框是否清空/不含原文；回傳 status。"""
    if not _foreground_is(hwnd):
        return "send_not_foreground"
    ok = _press_send_method(uia, UIA, hwnd, pids, method)
    if not ok:
        return "send_unsupported"
    time.sleep(0.4)
    if expect_cleared:
        cur = _read_control(control, UIA, uia, hwnd)
        if cur.get("readable") and cur.get("text"):
            still = _normalize_text(text) in _normalize_text(cur.get("text"))
            if still:
                return "typed_sent_unverified"
    return "typed_sent"


def confirm_pending(cfg=None):
    """使用者說「送出」時呼叫；成功回傳結果 dict，失敗保留或清除 pending 視情況。"""
    pending = peek_pending()
    if pending is None:
        return None
    if not IS_WIN:
        clear_pending("non_windows")
        return {"status": "unavailable", "name": pending.app_name, "method": pending.method}
    if not _USER32.IsWindow(pending.hwnd):
        clear_pending("window_gone")
        return {"status": "no_window", "name": pending.app_name, "method": pending.method}
    if not _foreground_is(pending.hwnd):
        # 不前進到別人的視窗亂送；保留 pending 讓使用者切回原視窗後可再說一次。
        _log("pending_not_foreground", name=pending.app_name)
        return {"status": "send_not_foreground", "name": pending.app_name,
                "window_title": pending.window_title, "method": pending.method}
    pids = set()
    try:
        pid = wintypes.DWORD()
        _USER32.GetWindowThreadProcessId(pending.hwnd, ctypes.byref(pid))
        pids.add(int(pid.value))
    except Exception:
        pids = set(pending.pids)
    if not pids:
        pids = set(pending.pids)
    if _elevation_blocked(pids):
        return {"status": "elevated", "name": pending.app_name, "window_title": pending.window_title}
    try:
        uia, UIA = _new_uia()
    except Exception as exc:
        _log("uia_init_failed", error=repr(exc))
        return {"status": "type_failed", "name": pending.app_name, "method": pending.method}
    win_rect = _window_rect(pending.hwnd)
    control, err, detail = _focus_control(uia, UIA, pending.hwnd, pids, pending.profile, win_rect)
    if control is None:
        if err == "input_not_found":
            # 焦點不在輸入框：若輸入框裡找不到原文，就不要盲按。
            return {"status": "send_content_missing", "name": pending.app_name,
                    "window_title": pending.window_title, "method": pending.method}
        clear_pending("confirm_" + str(err))
        return {"status": err or "focus_failed", "name": pending.app_name,
                "window_title": pending.window_title, "method": pending.method}
    info = _read_control(control, UIA, uia, pending.hwnd)
    if info.get("readable"):
        if not info.get("text") or _normalize_text(pending.text) not in _normalize_text(info.get("text")):
            clear_pending("content_missing")
            return {"status": "send_content_missing", "name": pending.app_name,
                    "window_title": pending.window_title, "method": pending.method}
    else:
        clear_pending("confirm_unreadable")
        return {"status": "verify_unavailable", "name": pending.app_name,
                "window_title": pending.window_title, "method": pending.method}
    send_method = "enter" if pending.method == "send_enter_literal" else pending.method
    status = _send_and_check(uia, UIA, control, pending.hwnd, pids, send_method, pending.text)
    if status in ("typed_sent", "typed_sent_unverified"):
        clear_pending("confirmed")
        if status == "typed_sent":
            _mark_trusted(pending.trust_key)
        _log("pending_sent", name=pending.app_name, chars=len(pending.text), status=status)
    elif status == "send_not_foreground":
        pass
    else:
        clear_pending("confirm_" + status)
    return {"status": status, "name": pending.app_name, "window_title": pending.window_title,
            "method": send_method, "chars": len(pending.text)}


# ---------------------------------------------------------------------------
# Windows 主流程
# ---------------------------------------------------------------------------

def _result(status, plan, profile, **extra):
    out = {
        "status": status,
        "name": plan.get("name") or "",
        "key": plan.get("key") or "",
        "lang": plan.get("lang") or "zh",
        "profile": profile.id if profile else "",
        "chars": len(plan.get("text") or ""),
    }
    out.update(extra)
    return out


def _wait_for_window(plan, exe_names, timeout, initial_pids=None):
    deadline = time.monotonic() + max(0.5, timeout)
    pids = set(initial_pids or ())
    while True:
        if not pids:
            pids = _proc_pids(exe_names)
        wins = _list_windows(pids) if pids else []
        win, status = _select_window(wins, plan)
        if win is not None:
            return win, pids, "ok"
        if status == "ambiguous":
            return None, pids, "window_ambiguous"
        if _cancelled():
            return None, pids, "cancelled"
        if time.monotonic() >= deadline:
            return None, pids, ("no_window" if pids else "launch_failed")
        time.sleep(0.2)


def _execute_type_windows(plan, cfg, launcher=None):
    name = plan.get("name") or ""
    profile = profile_for(plan, cfg)
    if not typing_enabled(cfg):
        return _result("disabled", plan, profile)
    text = str(plan.get("text") or "")
    if len(text) > MAX_TEXT_CHARS:
        return _result("too_long", plan, profile)
    if not text:
        return _result("type_failed", plan, profile, detail="empty")
    targets = plan.get("targets") or []
    if isinstance(targets, str):
        targets = [targets]
    if not targets:
        return _result("app_not_found", plan, profile)
    exe_names = exe_names_for(plan)
    if not exe_names:
        return _result("no_window", plan, profile, detail="no_exe")

    timeout = timeout_for(profile, plan, cfg)
    initial_pids = _proc_pids(exe_names)
    wins = _list_windows(initial_pids) if initial_pids else []
    win, sel_status = _select_window(wins, plan)
    if sel_status == "ambiguous":
        return _result("window_ambiguous", plan, profile)
    launched = False
    if win is None:
        # 沒開或只剩托盤：只有安全白名單（記事本）/已運行程序允許嘗試喚出；
        # 聊天、瀏覽器、通用程式預設要求使用者先打開並選好目標視窗。
        allow_launch = profile.launch or bool(initial_pids)
        if not allow_launch or launcher is None:
            return _result("needs_open", plan, profile)
        try:
            launcher(targets)
            launched = True
        except Exception as exc:
            _log("type_launch_failed", name=name, error=repr(exc))
            return _result("launch_failed", plan, profile)
        _log("type_launch", name=name, profile=profile.id, had_pids=bool(initial_pids))
        win, pids, wait_status = _wait_for_window(plan, exe_names, timeout)
        if win is None:
            return _result(wait_status, plan, profile)
    else:
        pids = set(initial_pids)

    hwnd = int(win["hwnd"])
    title = win["title"]
    if _elevation_blocked(pids):
        return _result("elevated", plan, profile, window_title=title)

    if not _activate_window(hwnd):
        if _cancelled():
            return _result("cancelled", plan, profile, window_title=title)
        return _result("focus_failed", plan, profile, window_title=title, detail="activate")

    # 編輯器一律新分頁/新檔（含已開啟的記事本），保護原本未儲存的文件。
    if profile.new_tab:
        try:
            _press_ctrl_n()
            time.sleep(0.35)
        except Exception as exc:
            _log("new_tab_failed", name=name, error=repr(exc))
        if _cancelled():
            return _result("cancelled", plan, profile, window_title=title)
        fg = _foreground_hwnd()
        fg_pid = wintypes.DWORD()
        if fg:
            _USER32.GetWindowThreadProcessId(fg, ctypes.byref(fg_pid))
        if fg and int(fg_pid.value) in pids and _USER32.IsWindowVisible(fg):
            hwnd = int(fg)
            title_buf = ctypes.create_unicode_buffer(512)
            _USER32.GetWindowTextW(hwnd, title_buf, 512)
            title = title_buf.value.strip() or title
        else:
            new_win, sel2 = _select_window(_list_windows(pids), plan)
            if sel2 == "ambiguous":
                return _result("window_ambiguous", plan, profile)
            if new_win is None:
                return _result("no_window", plan, profile, detail="after_new_tab")
            hwnd = int(new_win["hwnd"])
            title = new_win["title"]
            if not _activate_window(hwnd):
                return _result("focus_failed", plan, profile, window_title=title, detail="new_tab_activate")

    # 再次確認真正前景是目標 hwnd。
    if not _foreground_is(hwnd):
        if _cancelled():
            return _result("cancelled", plan, profile, window_title=title)
        return _result("focus_failed", plan, profile, window_title=title, detail="foreground")

    try:
        uia, UIA = _new_uia()
        root = _root_for(uia, hwnd)
        if root is None:
            return _result("type_failed", plan, profile, window_title=title, detail="uia_root")
    except Exception as exc:
        _log("uia_init_failed", name=name, error=repr(exc))
        return _result("type_failed", plan, profile, window_title=title, detail="uia_init")

    win_rect = _window_rect(hwnd)
    control, err, detail = _focus_control(uia, UIA, hwnd, pids, profile, win_rect, root=root)
    if control is None:
        return _result(err or "focus_failed", plan, profile, window_title=title, detail=detail)

    if _cancelled():
        return _result("cancelled", plan, profile, window_title=title)
    if not _foreground_is(hwnd):
        return _result("focus_lost", plan, profile, window_title=title)
    insert = _insert_text(uia, UIA, control, hwnd, pids, profile, win_rect, text)
    _log("type_insert", name=name, chars=len(text), profile=profile.id,
         method=insert.get("method"), status=insert.get("status"))
    if insert.get("status") != "ok":
        return _result(insert.get("status") or "type_failed", plan, profile,
                       window_title=title, method=insert.get("method") or "")

    method = insert.get("method") or ""
    send_mode = plan.get("send_mode") or ("send" if plan.get("submit") else None)
    if not send_mode:
        return _result("typed", plan, profile, window_title=title, method=method)

    if not _foreground_is(hwnd):
        return _result("typed_not_sent", plan, profile, window_title=title, method=method)

    # 「發送」：聊天 app 走 per-app 發送策略；非聊天 app 不亂按 Enter。
    if send_mode == "enter":
        if profile.chat and profile.send_method == "enter":
            effective_send = True
            send_method = "enter"
        else:
            try:
                _press_enter()
            except Exception as exc:
                _log("press_enter_failed", name=name, error=repr(exc))
                return _result("typed_not_sent", plan, profile, window_title=title, method=method)
            time.sleep(0.15)
            return _result("typed_entered", plan, profile, window_title=title, method=method)
    else:
        if profile.chat and profile.send_method in ("enter", "ctrl_enter", "button"):
            effective_send = True
            send_method = profile.send_method
        else:
            return _result("typed_unsupported_send", plan, profile, window_title=title, method=method)

    if effective_send:
        trust_key = profile.id
        policy = _confirm_policy(cfg, profile)
        if policy != "never" and not _trusted_from_cfg(cfg, trust_key, profile):
            pending = PendingSend(
                app_name=name, profile=profile, trust_key=trust_key,
                hwnd=hwnd, pids=tuple(sorted(pids)), text=text,
                method=send_method if send_method != "enter" else "enter",
                window_title=title,
            )
            _set_pending(pending)
            _log("type_confirm_needed", name=name, chars=len(text), profile=profile.id)
            show_content = not bool(typing_cfg(cfg).get("hide_content_in_ui", False))
            preview = text if show_content else ""
            return _result("confirm_needed", plan, profile, window_title=title,
                           method=method, send_method=send_method, chars=len(text),
                           preview=preview[:40] if preview else "")
        status = _send_and_check(uia, UIA, control, hwnd, pids, send_method, text)
        if status == "typed_sent":
            _mark_trusted(trust_key)
        return _result(status, plan, profile, window_title=title, method=method, send_method=send_method)


# ---------------------------------------------------------------------------
# macOS / Linux 後端（能力抽象；本機 Windows 無法實測，如實標示未驗證）
# ---------------------------------------------------------------------------

def _backend_unavailable(plan, profile, detail):
    return _result("unavailable", plan, profile, detail=detail)


def _execute_type_macos(plan, cfg, launcher=None):
    profile = profile_for(plan, cfg)
    text = str(plan.get("text") or "")
    if len(text) > MAX_TEXT_CHARS:
        return _result("too_long", plan, profile)
    if not shutil.which("osascript") or not shutil.which("pbcopy"):
        return _backend_unavailable(plan, profile, "macos_tools_missing")
    name = str(plan.get("name") or plan.get("key") or "")
    esc = name.replace("\\", "\\\\").replace('"', '\\"')
    script = (
        'tell application "System Events" to set frontmost of first process whose name contains "%s" to true' % esc
    )
    try:
        proc = subprocess.run(["osascript", "-e", script], capture_output=True, text=True, timeout=4)
    except Exception as exc:
        _log("mac_focus_failed", error=repr(exc))
        return _result("focus_failed", plan, profile)
    if proc.returncode != 0:
        return _result("needs_open", plan, profile, detail="macos_process_not_found")
    saved = None
    try:
        saved_proc = subprocess.run(["pbpaste"], capture_output=True, timeout=2)
        saved = saved_proc.stdout.decode("utf-8", "replace") if saved_proc.returncode == 0 else None
    except Exception:
        saved = None
    try:
        subprocess.run(["pbcopy"], input=text.encode("utf-8"), timeout=2)
        subprocess.run(["osascript", "-e",
                        'tell application "System Events" to keystroke "v" using command down'],
                       capture_output=True, timeout=4)
    except Exception as exc:
        _log("mac_paste_failed", error=repr(exc))
        return _result("type_failed", plan, profile, method="clipboard")
    finally:
        if saved is not None:
            try:
                subprocess.run(["pbcopy"], input=saved.encode("utf-8"), timeout=2)
            except Exception:
                pass
    # 沒有可靠的跨 app 讀回方式：為安全起見不自動送出發送鍵，明確標示未驗證。
    _log("mac_type_unverified", name=name, chars=len(text))
    return _result("verify_unavailable", plan, profile, method="clipboard", detail="macos_unverified")


def _execute_type_linux(plan, cfg, launcher=None):
    profile = profile_for(plan, cfg)
    text = str(plan.get("text") or "")
    if len(text) > MAX_TEXT_CHARS:
        return _result("too_long", plan, profile)
    display = os.environ.get("DISPLAY")
    wayland = os.environ.get("WAYLAND_DISPLAY")
    name = str(plan.get("name") or plan.get("key") or "")
    if display and shutil.which("xdotool") and (shutil.which("xclip") or shutil.which("xsel")):
        search = subprocess.run(["xdotool", "search", "--onlyvisible", "--name", name],
                                capture_output=True, text=True, timeout=4)
        ids = [x.strip() for x in search.stdout.splitlines() if x.strip()]
        if not ids:
            return _result("needs_open", plan, profile, detail="linux_window_not_found")
        if len(ids) > 1:
            # 取目前作用中視窗；否則停手。
            active = subprocess.run(["xdotool", "getactivewindow"], capture_output=True, text=True, timeout=3)
            cur = active.stdout.strip()
            if cur in ids:
                ids = [cur]
            else:
                return _result("window_ambiguous", plan, profile)
        wid = ids[0]
        use_xclip = bool(shutil.which("xclip"))
        saved = None
        try:
            subprocess.run(["xdotool", "windowactivate", "--sync", wid], timeout=4)
            if use_xclip:
                saved = subprocess.run(["xclip", "-selection", "clipboard", "-o"],
                                       capture_output=True, timeout=2).stdout
                subprocess.run(["xclip", "-selection", "clipboard", "-i"],
                               input=text.encode("utf-8"), timeout=3)
            else:
                saved = subprocess.run(["xsel", "--clipboard", "--output"],
                                       capture_output=True, timeout=2).stdout
                subprocess.run(["xsel", "--clipboard", "--input"], input=text.encode("utf-8"), timeout=3)
            subprocess.run(["xdotool", "key", "--clearmodifiers", "ctrl+v"], timeout=4)
            time.sleep(0.4)
        except Exception as exc:
            _log("linux_type_failed", error=repr(exc))
            return _result("type_failed", plan, profile, method="clipboard")
        finally:
            if saved is not None:
                try:
                    if use_xclip:
                        subprocess.run(["xclip", "-selection", "clipboard", "-i"], input=saved, timeout=2)
                    else:
                        subprocess.run(["xsel", "--clipboard", "--input"], input=saved, timeout=2)
                except Exception:
                    pass
        _log("linux_type_unverified", name=name, chars=len(text))
        return _result("verify_unavailable", plan, profile, method="clipboard", detail="linux_unverified")
    if wayland and shutil.which("wtype") and shutil.which("wl-copy"):
        try:
            subprocess.run(["wl-copy", text], timeout=2)
            subprocess.run(["wtype", "-M", "ctrl", "-k", "v", "-m", "ctrl"], timeout=4)
        except Exception as exc:
            _log("linux_wtype_failed", error=repr(exc))
            return _result("type_failed", plan, profile, method="clipboard")
        _log("linux_type_unverified", name=name, chars=len(text))
        return _result("verify_unavailable", plan, profile, method="clipboard", detail="linux_unverified")
    return _backend_unavailable(plan, profile, "linux_tools_missing")


def backend_name():
    if IS_WIN:
        return "windows-uia"
    if sys.platform == "darwin":
        return "macos-applescript"
    if sys.platform.startswith("linux"):
        return "linux-xdotool-wtype"
    return "unsupported"


def capabilities():
    return {
        "backend": backend_name(),
        "window_selection": IS_WIN,
        "uia_focus_verify": IS_WIN,
        "readback_verify": IS_WIN,
        "chat_send_confirm": IS_WIN,
        "cross_platform_verified": False,
        "max_chars": MAX_TEXT_CHARS,
    }


def execute_type(plan, cfg=None, launcher=None):
    """統一入口：依平台 dispatch；回傳結果 dict（status/name/method/window_title/chars…）。"""
    clear_cancel()
    profile = profile_for(plan, cfg)
    if not typing_enabled(cfg):
        return _result("disabled", plan, profile)
    if IS_WIN:
        return _execute_type_windows(plan, cfg, launcher=launcher)
    if sys.platform == "darwin":
        return _execute_type_macos(plan, cfg, launcher=launcher)
    if sys.platform.startswith("linux"):
        return _execute_type_linux(plan, cfg, launcher=launcher)
    return _backend_unavailable(plan, profile, "unsupported_platform")


# 相容舊名稱：提供呼叫端/測試檢查剪切簿快照等工具。
win_clipboard_snapshot = _win_clipboard_snapshot
win_set_clipboard_text = _win_set_clipboard_text
list_windows = _list_windows
select_window = _select_window