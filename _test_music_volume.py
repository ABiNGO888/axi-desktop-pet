"""“放音乐”真播放 + 系统音量语音指令 + 说话/音乐区分 回归测试。

Run: python -m unittest _test_music_volume -v
"""
import os
import sys
import types
import unittest
from pathlib import Path
from unittest import mock

BASE = Path(__file__).resolve().parent
if str(BASE) not in sys.path:
    sys.path.insert(0, str(BASE))

import command_i18n as i18n
import music_mode
import voice_actions as va


class VolumeCommandTests(unittest.TestCase):
    def test_volume_phrases_are_canonicalized(self):
        cases = {
            "音量大声": "up",
            "音量小声": "down",
            "音量調大一點": "up",
            "幫我把電腦音量調小一點": "down",
            "声音大一点": "up",
            "把声音关小": "down",
            "音量太小了帮我调大": "up",
            "调大音量": "up",
            "调小声音": "down",
            "大声一点": "up",
            "小声一点": "down",
            "大声点": "up",
            "小声点": "down",
            "大点声": "up",
            "小点声": "down",
            "请帮我小声一点": "down",
            "音乐小声一点": "down",
            "把音乐调小一点": "down",
            "调大一点": "up",
        }
        for text, direction in cases.items():
            with self.subTest(text=text):
                plan = va.interpret(text, {})
                self.assertIsNotNone(plan)
                self.assertEqual(plan["kind"], "volume")
                self.assertEqual(plan["direction"], direction)

    def test_ordinary_speech_is_not_volume_command(self):
        for text in ("声音好听吗", "今天音量太大了吗", "这个歌曲旋律大一点好听",
                     "打开计算器", "放音乐。", "他大声一点说话"):
            with self.subTest(text=text):
                plan = va.interpret(text, {})
                self.assertFalse(plan and plan.get("kind") == "volume")

    def test_volume_respects_allow_volume(self):
        cfg = {"voice_actions": {"allow_volume": False}}
        self.assertIsNone(va.interpret("音量大声", cfg))
        self.assertIsNone(va.interpret("小声一点", cfg))

    def test_adjust_volume_up_down_and_bounds(self):
        class FakeEV:
            def __init__(self, cur=0.18, muted=False):
                self.cur, self.muted = cur, muted
            def GetMasterVolumeLevelScalar(self): return self.cur
            def SetMasterVolumeLevelScalar(self, v, _ctx): self.cur = float(v)
            def GetMute(self): return self.muted
            def SetMute(self, v, _ctx): self.muted = bool(v)
        ev = FakeEV()
        with mock.patch.object(va, "_audible_music_session", return_value=None), \
             mock.patch.object(va, "_system_endpoint_volume", side_effect=lambda: (ev, ev.cur, ev.muted)):
            ok, msg = va.execute("音量大声", {})
            self.assertTrue(ok)
            self.assertEqual(msg, "音量已调大（28%）")
            self.assertAlmostEqual(ev.cur, 0.28)
            ok, msg = va.execute("音量小声", {})
            self.assertTrue(ok)
            self.assertEqual(msg, "音量已调小（18%）")
            self.assertAlmostEqual(ev.cur, 0.18)
            ev.cur = 1.0
            self.assertEqual(va._adjust_system_volume("up", 0.1), (True, "max", 1.0))
            ev.cur = 0.0
            self.assertEqual(va._adjust_system_volume("down", 0.1), (True, "min", 0.0))

    def test_volume_up_unmutes(self):
        class FakeEV:
            cur, muted = 0.2, True
            def GetMasterVolumeLevelScalar(self): return self.cur
            def SetMasterVolumeLevelScalar(self, v, _ctx): self.cur = float(v)
            def GetMute(self): return self.muted
            def SetMute(self, v, _ctx): self.muted = bool(v)
        ev = FakeEV()
        with mock.patch.object(va, "_audible_music_session", return_value=None), \
             mock.patch.object(va, "_system_endpoint_volume", side_effect=lambda: (ev, ev.cur, ev.muted)):
            ok, status, level = va._adjust_system_volume("up", 0.1)
        self.assertTrue(ok)
        self.assertEqual(status, "ok")
        self.assertAlmostEqual(level, 0.3)
        self.assertFalse(ev.muted)

    def test_bare_volume_routes_to_system_when_no_music(self):
        class FakeEV:
            def __init__(self, cur=0.2, muted=False):
                self.cur, self.muted = cur, muted
            def GetMasterVolumeLevelScalar(self): return self.cur
            def SetMasterVolumeLevelScalar(self, v, _ctx): self.cur = float(v)
            def GetMute(self): return self.muted
            def SetMute(self, v, _ctx): self.muted = bool(v)
        ev = FakeEV()
        with mock.patch.object(va, "_audible_music_session", return_value=None), \
             mock.patch.object(va, "_system_endpoint_volume", side_effect=lambda: (ev, ev.cur, ev.muted)):
            ok, msg = va.execute("大声一点", {})
            self.assertTrue(ok)
            self.assertEqual(msg, "音量已调大（30%）")
            self.assertAlmostEqual(ev.cur, 0.30)
            ok, msg = va.execute("小声一点", {})
            self.assertTrue(ok)
            self.assertEqual(msg, "音量已调小（20%）")
            self.assertAlmostEqual(ev.cur, 0.20)

    def test_volume_routes_to_music_player_when_playing(self):
        class FakeVol:
            def __init__(self, cur=0.5, muted=False):
                self.cur, self.muted = cur, muted
            def GetMasterVolume(self): return self.cur
            def SetMasterVolume(self, v, _ctx): self.cur = float(v)
            def GetMute(self): return self.muted
            def SetMute(self, v, _ctx): self.muted = bool(v)
        class FakeEV:
            cur = 0.2
            def GetMasterVolumeLevelScalar(self): return self.cur
            def SetMasterVolumeLevelScalar(self, v, _ctx): self.cur = float(v)
            def GetMute(self): return False
            def SetMute(self, v, _ctx): pass
        fv, ev = FakeVol(0.5), FakeEV()
        with mock.patch.object(va, "_audible_music_session",
                               return_value=("网易云音乐", fv)), \
             mock.patch.object(va, "_system_endpoint_volume", side_effect=lambda: (ev, ev.cur, False)):
            ok, msg = va.execute("小声一点", {})
            self.assertTrue(ok)
            self.assertEqual(msg, "音量已调小（40%）")
            self.assertAlmostEqual(fv.cur, 0.40)
            self.assertAlmostEqual(ev.cur, 0.20)  # 系统主音量不动
            ok, msg = va.execute("大声一点", {})
            self.assertTrue(ok)
            self.assertEqual(msg, "音量已调大（50%）")
            self.assertAlmostEqual(fv.cur, 0.50)
            self.assertAlmostEqual(ev.cur, 0.20)
            fv.cur = 1.0
            self.assertEqual(va._adjust_session_volume(fv, "up", 0.1), (True, "max", 1.0))
            fv.cur = 0.0
            self.assertEqual(va._adjust_session_volume(fv, "down", 0.1), (True, "min", 0.0))

    def test_messages_available_in_all_languages(self):
        for lang in ("zh", "en", "ja", "ko"):
            self.assertIn("28%", i18n.msg(lang, "volume_up", level=28))
            self.assertIn("28%", i18n.msg(lang, "volume_down", level=28))
            self.assertTrue(i18n.msg(lang, "volume_failed"))


class MusicPlaybackStateTests(unittest.TestCase):
    def test_stale_state_never_overrides_unknown_probe(self):
        now = 1_800_000_000.0
        stale = {"qq音乐": True}
        self.assertFalse(va._effective_music_playing("qq音乐", None, stale, now=now))
        self.assertTrue(va._effective_music_playing(
            "qq音乐", None, {"qq音乐": True, "_updated_at": now - 30}, now=now))
        self.assertFalse(va._effective_music_playing(
            "qq音乐", None, {"qq音乐": True, "_updated_at": now - 1000}, now=now))

    def test_real_probe_overrides_state_file(self):
        fresh = {"qq音乐": True, "_updated_at": 1_800_000_000.0}
        self.assertFalse(va._effective_music_playing("qq音乐", False, fresh, now=1_800_000_010.0))
        self.assertTrue(va._effective_music_playing("qq音乐", True, {"qq音乐": False}, now=1_800_000_010.0))

    def test_no_session_returns_false_not_none(self):
        class EmptyAU:
            @staticmethod
            def GetAllSessions():
                return []
        import pycaw.pycaw as pc
        with mock.patch.object(pc, "AudioUtilities", EmptyAU):
            self.assertIs(va._player_is_playing("qq音乐", samples=1, gap=0), False)

    def test_music_without_targets_is_not_reported_as_playing(self):
        cfg = {"voice_actions": {"allow_music": True}}
        plan = va.interpret("放音乐", cfg)
        self.assertEqual(plan["kind"], "music")
        plan["targets"] = None
        with mock.patch.object(va, "_player_running", return_value=False):
            ok, msg = va._play_music(plan, dry_run=False)
        self.assertFalse(ok)
        self.assertEqual(msg, i18n.msg("zh", "no_player"))


class _FakeProc:
    def __init__(self, name):
        self._n = name
    def name(self):
        return self._n


class _FakeMeter:
    def __init__(self, peak):
        self.peak = peak
    def GetPeakValue(self):
        return self.peak


class _FakeCtl:
    def __init__(self, peak):
        self.meter = _FakeMeter(peak)
    def QueryInterface(self, _iface):
        return self.meter


class _FakeSession:
    def __init__(self, pid, name, state, peak):
        self.ProcessId = pid
        self.State = state
        self.Process = _FakeProc(name)
        self._ctl = _FakeCtl(peak)


class _FakeAudioUtilities:
    sessions = []
    @classmethod
    def GetAllSessions(cls):
        return cls.sessions


def _feed(detector, times=(100.0, 100.9, 101.8, 102.7, 105.0)):
    for t in times:
        detector.update(t)
    return detector.playing


class SpeechVsMusicTests(unittest.TestCase):
    def setUp(self):
        self._old_au = music_mode.AudioUtilities
        self._old_iface = getattr(music_mode, "IAudioMeterInformation", None)
        music_mode.AudioUtilities = _FakeAudioUtilities
        music_mode.IAudioMeterInformation = object
        music_mode._METERS = None
        music_mode._METERS_AT = 0.0
        music_mode._METERS_FAILED = False

    def tearDown(self):
        music_mode.AudioUtilities = self._old_au
        music_mode.IAudioMeterInformation = self._old_iface
        music_mode._METERS = None
        music_mode._METERS_AT = 0.0
        music_mode._METERS_FAILED = False

    def test_speech_from_wechat_or_browser_does_not_trigger_dance(self):
        for name in ("WeChat.exe", "msedge.exe", "chrome.exe", "Doubao.exe", "Zoom.exe"):
            with self.subTest(app=name):
                _FakeAudioUtilities.sessions = [_FakeSession(9100, name, 1, 0.3)]
                d = music_mode.MusicDetector({})
                self.assertFalse(_feed(d))
                self.assertEqual(d.last_peak, 0.0)

    def test_qqmusic_audio_triggers_dance(self):
        _FakeAudioUtilities.sessions = [_FakeSession(9101, "QQMusic.exe", 1, 0.2)]
        d = music_mode.MusicDetector({})
        self.assertTrue(_feed(d))
        self.assertEqual(d.last_source, "QQMusic.exe")
        self.assertAlmostEqual(d.last_peak, 0.2)

    def test_paused_audio_session_does_not_trigger(self):
        _FakeAudioUtilities.sessions = [_FakeSession(9101, "QQMusic.exe", 0, 0.0)]
        d = music_mode.MusicDetector({})
        self.assertFalse(_feed(d))

    def test_only_music_player_peak_is_used_for_beat_and_source(self):
        _FakeAudioUtilities.sessions = [
            _FakeSession(9101, "QQMusic.exe", 1, 0.08),
            _FakeSession(9102, "WeChat.exe", 1, 0.5),
        ]
        d = music_mode.MusicDetector({})
        self.assertTrue(_feed(d))
        self.assertAlmostEqual(d.last_peak, 0.08)
        self.assertAlmostEqual(d.beat_level(), 0.08)
        self.assertAlmostEqual(music_mode.beat_peak(), 0.08)

    def test_extra_apps_can_opt_in_browser(self):
        _FakeAudioUtilities.sessions = [_FakeSession(9103, "chrome.exe", 1, 0.4)]
        d = music_mode.MusicDetector({"apps": ["chrome.exe"]})
        self.assertTrue(_feed(d))
        self.assertEqual(d.last_source, "chrome.exe")

    def test_only_music_players_false_keeps_old_any_audio_mode(self):
        _FakeAudioUtilities.sessions = [_FakeSession(9104, "WeChat.exe", 1, 0.3)]
        d = music_mode.MusicDetector({"only_music_players": False})
        self.assertTrue(_feed(d))
        self.assertEqual(d.last_source, "WeChat.exe")

    def test_own_pids_excludes_tts_children_but_keeps_music_player_child(self):
        class FakeChild:
            def __init__(self, pid, name):
                self.pid, self._name = pid, name
            def name(self):
                return self._name
        class FakeProc:
            def children(self, recursive=True):
                return [FakeChild(9901, "QQMusic.exe"), FakeChild(9902, "ffplay.exe")]
        old = music_mode.psutil
        try:
            music_mode.psutil = types.SimpleNamespace(Process=lambda: FakeProc())
            pids = music_mode._own_pids()
        finally:
            music_mode.psutil = old
        self.assertIn(os.getpid(), pids)
        self.assertNotIn(9901, pids)   # 阿蜥用语音冷启动的 QQ 音乐是子进程，也必须算音乐
        self.assertIn(9902, pids)      # TTS 子进程不计入音乐


if __name__ == "__main__":
    unittest.main(verbosity=2)