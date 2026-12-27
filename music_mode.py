# -*- coding: utf-8 -*-
"""音乐播放检测。

优先用 Windows 音频会话（系统混音器的每进程输出电平）判断「现在真的有声音在放」：
- 读的是程序输出电平，不是麦克风，不需要录音权限；
- 音乐暂停 / 停止后电平归零，动画会立刻退出；
- 桌宠自己的 TTS 语音按 PID 排除，不会误触发。

音频会话不可用时退化为进程 CPU + 窗口标题判断。
"""
import os
import subprocess
import threading
import time
from collections import deque
from pathlib import Path

try:
    import psutil
except ImportError:
    psutil = None

try:
    from pycaw.pycaw import AudioUtilities, IAudioMeterInformation
except Exception:
    AudioUtilities = None
    IAudioMeterInformation = None

# 默认只认「专门放音乐」的播放器进程。浏览器、微信、会议、豆包、游戏、
# PotPlayer/VLC 等也会出声（视频说话/语音通话），不再因为有声音就触发听音乐动画。
# 若确实想让其它程序触发，把进程名加进 config.json 的 music_dance.apps。
PLAYER_NAMES = (
    "qqmusic", "qqmusichd", "cloudmusic", "neteasecloudmusic",
    "spotify", "itunes", "applemusic", "foobar2000", "foobar",
    "winamp", "aimp", "kugou", "kuwo", "qishui", "qishuimusic",
    "tidal", "deezer", "pandora",
)
BROWSER_NAMES = ("chrome.exe", "msedge.exe", "firefox.exe", "brave.exe", "opera.exe")
TITLE_HINTS = (
    "youtube", "bilibili", "b站", "网易云音乐", "qq音乐", "spotify",
    "music", "音乐", "歌曲", "播放", "player", "soundcloud", "podcast",
)
TITLE_MUTE = ("暂停", "已暂停", "paused", "stopped")


def _norm(text):
    return str(text or "").lower().replace(" ", "")


def _process_allowed(name, extra_apps=()):
    """进程名是否属于音乐播放器白名单；空名/未知进程一律不认。"""
    n = _norm(name)
    if not n:
        return False
    keys = PLAYER_NAMES + tuple(_norm(x) for x in (extra_apps or ()) if x)
    return any(k and k in n for k in keys)


def _own_pids():
    """桌宠自己 + 自己启动的非音乐子进程（TTS 等）的 PID；不排除阿蜥用语音启动的播放器子进程。"""
    pids = {os.getpid()}
    if psutil is not None:
        try:
            for child in psutil.Process().children(recursive=True):
                try:
                    cname = child.name()
                except Exception:
                    cname = ""
                if not _process_allowed(cname):
                    pids.add(child.pid)
        except Exception:
            pass
    return pids


def _window_titles():
    """用 tasklist /V 取窗口标题；频率低（默认 2 秒一次），开销可接受。"""
    if os.name != "nt":
        return ()
    try:
        out = subprocess.run(["tasklist", "/V", "/FO", "CSV", "/NH"],
                             capture_output=True, timeout=2)
        text = out.stdout.decode("gbk", "ignore")
        titles = []
        for line in text.splitlines():
            parts = [p.strip('"') for p in line.split('","')]
            if len(parts) >= 2:
                titles.append(parts[-1])
        return tuple(titles)
    except Exception:
        return ()


class MusicDetector:
    """每调用 update() 做一次采样；playing 表示当前检测到音乐。"""

    def __init__(self, cfg=None):
        cfg = cfg or {}
        self.enabled = bool(cfg.get("enabled", True))
        self.mode = str(cfg.get("mode", "auto")).lower()
        self.hold = max(0.2, float(cfg.get("hold_seconds", 1.0)))
        self.release = max(0.2, float(cfg.get("release_seconds", 1.5)))
        self.audio_enabled = bool(cfg.get("audio_enabled", True))
        self.audio_threshold = max(0.0005, float(cfg.get("audio_threshold", 0.004)))
        self.audio_source = str(cfg.get("audio_source", "music_players")).lower()
        self.only_music_players = bool(cfg.get(
            "only_music_players", self.audio_source not in ("any", "all")))
        self._audio_failed = False
        self.cpu_threshold = max(0.0, float(cfg.get("cpu_threshold", 0.002)))
        self.require_cpu = bool(cfg.get("require_cpu", True))
        self.extra_apps = tuple(_norm(x) for x in (cfg.get("apps") or []) if x)
        self.extra_titles = tuple(_norm(x) for x in (cfg.get("title_keywords") or []) if x)
        self._last = 0.0
        self._cpu_base = {}
        self._on_since = None
        self._off_since = None
        self.playing = False
        self.reason = "idle"
        self.last_peak = 0.0
        self.last_source = ""

    def _audio_levels(self):
        """返回 [(pid, 进程名, 输出电平), ...]；只读系统混音器，不录音。失败返回 None。

        默认只统计音乐播放器白名单进程（PLAYER_NAMES + music_dance.apps），
        所以微信/浏览器/会议/豆包/游戏里有人说话不会被当成音乐；
        桌宠自身及其子进程（TTS）按 PID 排除。
        """
        if AudioUtilities is None or self._audio_failed:
            return None
        try:
            out = []
            own = _own_pids()
            for sess in AudioUtilities.GetAllSessions():
                pid = int(getattr(sess, "ProcessId", 0) or 0)
                if not pid or pid in own:
                    continue
                try:
                    if int(getattr(sess, "State", 0)) != 1:   # ACTIVE
                        continue
                except Exception:
                    continue
                name = ""
                try:
                    proc = getattr(sess, "Process", None)
                    if proc is not None:
                        name = proc.name() or ""
                except Exception:
                    name = ""
                if not name and psutil is not None:
                    try:
                        name = psutil.Process(pid).name()
                    except Exception:
                        name = ""
                if self.only_music_players and not _process_allowed(name, self.extra_apps):
                    continue
                try:
                    meter = sess._ctl.QueryInterface(IAudioMeterInformation)
                    peak = float(meter.GetPeakValue())
                except Exception:
                    continue
                if peak > 0.0:
                    out.append((pid, name, peak))
            return out
        except Exception:
            self._audio_failed = True
            return None

    def reset(self):
        self._cpu_base.clear()
        self._on_since = None
        self._off_since = None
        self.playing = False
        self.reason = "idle"
        self.last_peak = 0.0
        self.last_source = ""

    def update(self, now=None):
        now = time.monotonic() if now is None else now
        if not self.enabled or self.mode == "off":
            self.playing = False
            self.last_peak = 0.0
            self.reason = "disabled"
            return False
        # 采样间隔：CPU 增量需要至少 0.7 秒才有意义；窗口标题也不要每帧拉。
        if now - self._last < 0.8:
            return self.playing
        elapsed = max(0.05, now - self._last)
        self._last = now

        active = False
        reason = "idle"

        # 首选：系统音频会话电平。只统计音乐播放器进程，说话类程序不会被当成音乐；
        # 音乐一停，电平归零，动画马上退出。
        levels = None
        if self.audio_enabled and self.mode not in ("apps", "off"):
            levels = self._audio_levels()
        if levels is not None:
            self.last_peak = max([peak for _, _, peak in levels] or [0.0])
            loud = [(pid, name, peak) for pid, name, peak in levels
                    if peak >= self.audio_threshold]
            if loud:
                pid, pname, peak = max(loud, key=lambda item: item[2])
                active = True
                self.last_source = pname or "?"
                reason = "audio %s(pid=%s) peak=%.4f" % (self.last_source, pid, peak)
            else:
                self.last_source = ""
                reason = "audio silent peak=%.4f" % self.last_peak
        else:
            # 回退：没有音频会话接口时，只认真实音乐播放器进程的 CPU（不再看全局窗口标题，
            # 避免浏览器里出现 "music/音乐" 标题但正在放说话视频时误触发）。
            candidates = {}
            if psutil is not None:
                try:
                    for proc in psutil.process_iter(["pid", "name"]):
                        name = _norm(proc.info.get("name"))
                        if self._hit_name(name):
                            candidates[proc.info["pid"]] = proc
                except Exception:
                    candidates = {}
            else:
                try:
                    out = subprocess.run(["tasklist", "/FO", "CSV", "/NH"],
                                         capture_output=True, timeout=2)
                    text = out.stdout.decode("gbk", "ignore")
                    for line in text.splitlines():
                        name = _norm(line.split('","')[0].strip('"'))
                        if self._hit_name(name):
                            candidates[hash(name)] = name
                except Exception:
                    pass

            cpu = 0.0
            if psutil is not None and candidates:
                current = {}
                for pid, proc in candidates.items():
                    try:
                        t = proc.cpu_times()
                        current[pid] = t.user + t.system
                    except Exception:
                        continue
                for pid, value in current.items():
                    if pid in self._cpu_base:
                        cpu += max(0.0, value - self._cpu_base[pid]) / elapsed
                self._cpu_base = current

            if candidates:
                if not self.require_cpu or self.mode == "apps" or cpu >= self.cpu_threshold:
                    active = True
                    reason = "app cpu=%.4f" % cpu
                else:
                    reason = "app idle cpu=%.4f" % cpu

            # 仅显式 mode=title 时才做全局标题匹配；默认 auto 不靠标题猜。
            if self.mode == "title" and not active:
                for title in _window_titles():
                    low = _norm(title)
                    if any(k in low for k in TITLE_MUTE):
                        continue
                    if any(k in low for k in self.extra_titles) or any(k in low for k in TITLE_HINTS):
                        active = True
                        reason = "title " + title[:40]
                        break

        # 防抖：开/关都要持续一小段时间，避免切歌瞬间动画抽搐。
        if active:
            self._off_since = None
            if self._on_since is None:
                self._on_since = now
            if now - self._on_since >= self.hold:
                self.playing = True
        else:
            self._on_since = None
            if self._off_since is None:
                self._off_since = now
            if now - self._off_since >= self.release:
                self.playing = False
        self.reason = reason + (" playing" if self.playing else "")
        return self.playing

    def _hit_name(self, name):
        return _process_allowed(name, self.extra_apps)

    def beat_level(self):
        """给节拍器用的即时峰值（只算音乐播放器进程）；会话对象做短路缓存，每帧调用开销很低。"""
        return beat_peak(self.audio_enabled and self.mode not in ("apps", "off"),
                         extra_apps=self.extra_apps,
                         only_music_players=self.only_music_players)


# ---------------- 节拍检测（驱动点头） ----------------
# 读数来源与 MusicDetector 相同：系统混音器里每个程序的输出电平，不是麦克风。
# 鼓点会让电平出现快速上升沿；对短时间窗内的上升量做自适应阈值即可抓到拍点。
_METERS = None          # [(pid, name, meter), ...]
_METERS_AT = 0.0
_METERS_FAILED = False


def beat_peak(enabled=True, extra_apps=(), only_music_players=True):
    """返回当前最大输出电平（0..1）；默认只统计音乐播放器进程；失败/禁用返回 0.0。"""
    global _METERS, _METERS_AT, _METERS_FAILED
    if not enabled or AudioUtilities is None or _METERS_FAILED:
        return 0.0
    now = time.monotonic()
    if _METERS is None or now - _METERS_AT > 2.0:
        _METERS_AT = now
        try:
            own = _own_pids()
            meters = []
            for sess in AudioUtilities.GetAllSessions():
                pid = int(getattr(sess, "ProcessId", 0) or 0)
                if not pid or pid in own:
                    continue
                try:
                    if int(getattr(sess, "State", 0)) != 1:
                        continue
                except Exception:
                    continue
                name = ""
                try:
                    proc = getattr(sess, "Process", None)
                    if proc is not None:
                        name = proc.name() or ""
                except Exception:
                    name = ""
                if not name and psutil is not None:
                    try:
                        name = psutil.Process(pid).name()
                    except Exception:
                        name = ""
                try:
                    meter = sess._ctl.QueryInterface(IAudioMeterInformation)
                    meters.append((pid, name, meter))
                except Exception:
                    continue
            _METERS = meters
        except Exception:
            _METERS_FAILED = True
            return 0.0
    peak = 0.0
    for _pid, name, meter in _METERS or ():
        if only_music_players and not _process_allowed(name, extra_apps):
            continue
        try:
            peak = max(peak, float(meter.GetPeakValue()))
        except Exception:
            continue
    return peak


# ---------------- 语音对话时自动压低其它程序音量（ducking） ----------------
# 播音乐时麦克风会混入喇叭声，识别和语种判断容易被歌词带偏。
# 阿蜥聆听/说话期间把其它正在出声的程序音量临时压低，结束后精确恢复原值。
_DUCK_LOCK = threading.Lock()
_DUCKED = []          # [(AudioSession, SimpleAudioVolume, 原音量), ...]
_DUCK_DEPTH = 0
_DUCK_LOG = Path(__file__).with_name("voice_duck.log")


def _duck_log(event, **fields):
    try:
        line = time.strftime("[%Y-%m-%d %H:%M:%S] ") + event + " " + \
               " ".join("%s=%r" % (k, v) for k, v in fields.items()) + "\n"
        with open(_DUCK_LOG, "a", encoding="utf-8") as fh:
            fh.write(line)
            if fh.tell() > 256 * 1024:
                fh.seek(0)
                data = fh.read()
                fh.seek(0)
                fh.truncate()
                fh.write(data[-128 * 1024:])
    except Exception:
        pass


def duck_begin(level=0.06):
    """把其它正在出声的程序音量临时压低到 level 倍；返回是否压低了任何程序。
    可嵌套：同一时间只有第一层真正改音量，最后一层 duck_end 才恢复原值。"""
    global _DUCK_DEPTH
    if os.name != "nt" or AudioUtilities is None:
        return False
    try:
        import comtypes
        try:
            comtypes.CoInitializeEx(comtypes.COINIT_MULTITHREADED)
        except Exception:
            pass
    except Exception:
        pass
    try:
        level = max(0.02, min(0.8, float(level)))
    except Exception:
        level = 0.06
    with _DUCK_LOCK:
        if _DUCK_DEPTH > 0:
            _DUCK_DEPTH += 1
            return True
        lowered = []
        try:
            me = os.getpid()
            for sess in AudioUtilities.GetAllSessions():
                try:
                    pid = int(getattr(sess, "ProcessId", 0) or 0)
                    if not pid or pid == me:
                        continue
                    if int(getattr(sess, "State", 0)) != 1:   # 只压正在出声的会话
                        continue
                    vol = sess.SimpleAudioVolume
                    if vol is None:
                        continue
                    orig = float(vol.GetMasterVolume())
                    if orig <= 0.02:
                        continue
                    vol.SetMasterVolume(orig * level, None)
                    lowered.append((sess, vol, orig, pid))
                except Exception:
                    continue
        except Exception as exc:
            _duck_log("duck_begin_failed", error=repr(exc))
        if not lowered:
            return False
        _DUCKED[:] = [(s, v, o) for s, v, o, _ in lowered]
        _DUCK_DEPTH = 1
        _duck_log("duck_begin", level=level,
                  sessions=[(p, round(o, 3)) for _, _, o, p in lowered])
        return True


def duck_end():
    """恢复 duck_begin 压低的音量。"""
    global _DUCK_DEPTH
    with _DUCK_LOCK:
        if _DUCK_DEPTH <= 0:
            return
        _DUCK_DEPTH -= 1
        if _DUCK_DEPTH > 0:
            return
        items = list(_DUCKED)
        _DUCKED.clear()
        for _sess, vol, orig in items:
            try:
                vol.SetMasterVolume(orig, None)
            except Exception:
                pass
        if items:
            _duck_log("duck_end", restored=len(items))


class BeatTracker:
    """从输出电平的上升沿检测节拍；每帧 sample()，命中返回 True。

    只依赖系统混音器电平（非麦克风、非录音），音频接口不可用时安静退化。
    bpm 为最近若干次拍间隔的中位数换算，供点头幅度/时长自适应。
    """

    def __init__(self, cfg=None):
        cfg = cfg or {}
        self.enabled = bool(cfg.get("enabled", True)) and bool(cfg.get("beat_sync", True))
        self.window = min(4.0, max(0.6, float(cfg.get("beat_window", 2.2))))
        self.factor = min(4.0, max(1.05, float(cfg.get("beat_factor", 1.35))))
        self.min_gap = min(0.9, max(0.18, float(cfg.get("beat_min_gap", 0.30))))
        self.max_gap = min(2.5, max(0.5, float(cfg.get("beat_max_gap", 1.40))))
        self.floor = max(0.0005, float(cfg.get("beat_floor", 0.006)))
        self._samples = deque()          # (monotonic, peak)
        self._last_peak = 0.0
        self._last_beat = 0.0
        self._intervals = deque(maxlen=8)
        self.bpm = 0.0
        self.last_peak = 0.0
        self.beat_count = 0
        self.reason = "idle"

    def reset(self):
        self._samples.clear()
        self._last_peak = 0.0
        self._last_beat = 0.0
        self._intervals.clear()
        self.bpm = 0.0
        self.beat_count = 0
        self.reason = "reset"

    def sample(self, now=None, peak=None):
        now = time.monotonic() if now is None else now
        if not self.enabled:
            self.reason = "disabled"
            return False
        level = beat_peak(True) if peak is None else float(peak)
        self.last_peak = level
        rise = max(0.0, level - self._last_peak)
        self._last_peak = level
        self._samples.append((now, max(0.0, level)))
        cutoff = now - self.window
        while self._samples and self._samples[0][0] < cutoff:
            self._samples.popleft()
        if len(self._samples) < 6:
            self.reason = "warmup"
            return False
        # 静音段不出拍
        if level < self.floor:
            self.reason = "silent"
            return False
        # 自适应阈值：当前电平明显高于窗口内较低的背景电平（25 百分位），且处于上升沿。
        # 用背景分位而不是均值，避免持续响的段落把阈值抬到永远触发不了。
        levels = sorted(p for _, p in list(self._samples)[:-1])
        background = levels[len(levels) // 4] if levels else 0.0
        threshold = max(self.floor * 2.0, background * self.factor)
        if level < threshold or rise <= 0.0 or rise < self.floor * 0.2:
            self.reason = "below"
            return False
        gap = now - self._last_beat
        if gap < self.min_gap:
            self.reason = "too soon"
            return False
        if self._last_beat and gap <= self.max_gap:
            self._intervals.append(gap)
            odd = sorted(self._intervals)
            self.bpm = 60.0 / odd[len(odd) // 2]
        self._last_beat = now
        self.beat_count += 1
        self.reason = "beat bpm=%.0f rise=%.4f" % (self.bpm, rise)
        return True

    def interval(self, fallback=0.68):
        """估计的拍间隔；不可信时用 fallback。"""
        if 50.0 <= self.bpm <= 200.0:
            return 60.0 / self.bpm
        return float(fallback)

    def since_beat(self, now=None):
        now = time.monotonic() if now is None else now
        return (now - self._last_beat) if self._last_beat else 999.0
