# -*- coding: utf-8 -*-
"""desktop_typing 單元測試（純邏輯 + mock，不操作真實視窗）。

Run: python -m unittest _test_desktop_typing -v
"""
import os
import sys
import time
import unittest
from pathlib import Path
from unittest import mock

BASE = Path(__file__).resolve().parent
if str(BASE) not in sys.path:
    sys.path.insert(0, str(BASE))

import desktop_typing as dt


class _Rect:
    def __init__(self, l=0, t=0, r=200, b=40):
        self.left, self.top, self.right, self.bottom = l, t, r, b


class _FakeEl:
    def __init__(self, **kw):
        self.CurrentIsEnabled = kw.get("enabled", True)
        self.CurrentIsOffscreen = kw.get("offscreen", False)
        self.CurrentControlType = kw.get("ct", 50004)
        self.CurrentIsPassword = kw.get("password", False)
        self.CurrentName = kw.get("name", "")
        self.CurrentAutomationId = kw.get("automation_id", "")
        self.CurrentHelpText = kw.get("help_text", "")
        self.CurrentBoundingRectangle = _Rect(*kw.get("bounds", (0, 0, 200, 40)))
        self.CurrentProcessId = kw.get("pid", 100)
        self.CurrentNativeWindowHandle = kw.get("nh", 0)
        self._patterns = kw.get("patterns", {})
        self._rid = kw.get("rid", (1, 2))

    def GetCurrentPattern(self, pid):
        if pid in self._patterns:
            return self._patterns[pid]
        raise RuntimeError("unsupported pattern")

    def GetRuntimeId(self):
        return self._rid


class _FakeValuePattern:
    def __init__(self, value="", readonly=False):
        self.CurrentValue = value
        self.CurrentIsReadOnly = readonly

    def SetValue(self, v):
        self.CurrentValue = v


class _FakeRawPattern:
    def __init__(self, iface):
        self._iface = iface

    def QueryInterface(self, iface):
        return self._iface


def _uia_with_value(value="", readonly=False, supported=True):
    class _VP:
        pass
    vp = _FakeValuePattern(value, readonly)

    class _FakeUIA:
        IUIAutomationValuePattern = _VP
    el = _FakeEl()
    if supported:
        el._patterns[10002] = _FakeRawPattern(vp)
    return el, _FakeUIA


class _Clock:
    def __init__(self):
        self.t = 0.0

    def monotonic(self):
        self.t += 0.5
        return self.t

    def sleep(self, _s):
        self.t += 0.1


class ProfileTests(unittest.TestCase):
    def test_notepad_profile_launches_new_tab(self):
        p = dt.profile_for({"name": "记事本", "key": "记事本", "targets": [r"C:\Windows\System32\notepad.exe"]})
        self.assertEqual(p.kind, "editor")
        self.assertTrue(p.launch)
        self.assertTrue(p.new_tab)
        self.assertFalse(p.chat)
        self.assertEqual(p.send_method, "unsupported")

    def test_wechat_profile_chat_enter_confirm(self):
        p = dt.profile_for({"name": "微信", "key": "微信", "targets": [r"C:\WeChat\Weixin.exe"]})
        self.assertEqual(p.kind, "chat")
        self.assertTrue(p.chat)
        self.assertEqual(p.send_method, "enter")
        self.assertTrue(p.confirm)
        self.assertFalse(p.launch)  # 聊天 app 不自動開，要求使用者先選好聊天視窗

    def test_browser_profile_no_auto_launch_no_send(self):
        p = dt.profile_for({"name": "Chrome", "key": "chrome", "targets": [r"C:\Chrome\chrome.exe"]})
        self.assertEqual(p.kind, "browser")
        self.assertFalse(p.launch)
        self.assertEqual(p.send_method, "unsupported")

    def test_config_override_chat_ctrl_enter(self):
        cfg = {"voice_actions": {"typing": {"apps": {"测试聊天": {"chat": True, "send": "ctrl_enter", "timeout": 33}}}}}
        p = dt.profile_for({"name": "测试聊天", "key": "测试聊天", "targets": [r"C:\Temp\probe.exe"]}, cfg)
        self.assertEqual(p.kind, "chat")
        self.assertEqual(p.send_method, "ctrl_enter")
        self.assertEqual(p.timeout, 33.0)
        self.assertTrue(p.id.startswith("custom:"))

    def test_config_override_launch(self):
        cfg = {"voice_actions": {"typing": {"apps": {"自定义": {"launch": True, "new_tab": True}}}}}
        p = dt.profile_for({"name": "自定义", "key": "自定义", "targets": [r"C:\Temp\x.exe"]}, cfg)
        self.assertTrue(p.launch)
        self.assertTrue(p.new_tab)

    def test_confirm_policy(self):
        p = dt.AppProfile(id="wechat", kind="chat", chat=True, send_method="enter", confirm=True)
        self.assertEqual(dt._confirm_policy({}, p), "first")
        self.assertEqual(dt._confirm_policy({"voice_actions": {"typing": {"confirm_send": "always"}}}, p), "always")
        self.assertEqual(dt._confirm_policy({"voice_actions": {"typing": {"confirm_send": "never"}}}, p), "never")
        self.assertEqual(dt._confirm_policy({"voice_actions": {"typing": {"confirm_send": False}}}, p), "never")
        p2 = dt.AppProfile(id="x", kind="chat", chat=True, send_method="enter", confirm=False)
        self.assertEqual(dt._confirm_policy({}, p2), "never")

    def test_timeout_for_app_default_and_override(self):
        plan = {"name": "测试软件", "key": "测试软件"}
        self.assertEqual(dt.timeout_for(dt.AppProfile(id="generic"), plan, {}), 10.0)
        self.assertEqual(dt.timeout_for(dt.AppProfile(id="photoshop", timeout=30), plan, {}), 30.0)
        cfg_int = {"voice_actions": {"typing": {"wait_seconds": 5}}}
        self.assertEqual(dt.timeout_for(dt.AppProfile(id="photoshop", timeout=30), plan, cfg_int), 5.0)
        cfg_map = {"voice_actions": {"typing": {"wait_seconds": {"测试软件": 17}}}}
        self.assertEqual(dt.timeout_for(dt.AppProfile(id="photoshop", timeout=30), {"name": "测试软件", "key": "测试软件"}, cfg_map), 17.0)

    def test_exe_names_aliases(self):
        names = dt.exe_names_for({"key": "微信", "targets": [r"C:\WeChat\Weixin.exe"]})
        self.assertIn("weixin.exe", names)
        self.assertIn("wechat.exe", names)
        names2 = dt.exe_names_for({"key": "记事本", "targets": [r"C:\Windows\System32\notepad.exe"]})
        self.assertIn("notepad.exe", names2)
        self.assertIn("windowsnotepad.exe", names2)

    def test_typing_enabled_switch(self):
        self.assertTrue(dt.typing_enabled({}))
        self.assertFalse(dt.typing_enabled({"voice_actions": {"allow_typing": False}}))
        self.assertFalse(dt.typing_enabled({"voice_actions": {"typing": {"enabled": False}}}))
        self.assertTrue(dt.typing_enabled({"voice_actions": {"allow_typing": False, "typing": {"enabled": True}}}))


class WindowSelectionTests(unittest.TestCase):
    def _w(self, hwnd, title, z=0, fg=False, iconic=False, onscreen=True):
        return {"hwnd": hwnd, "title": title, "z_index": z, "is_foreground": fg,
                "iconic": iconic, "onscreen": onscreen, "pid": 1, "area": 10000, "rect": (0, 0, 100, 100)}

    def test_foreground_first(self):
        ws = [self._w(1, "A", 0), self._w(2, "B", 1, fg=True)]
        win, status = dt._select_window(ws, {})
        self.assertEqual(status, "ok")
        self.assertEqual(win["hwnd"], 2)

    def test_z_order_and_minimized_penalty(self):
        ws = [self._w(1, "A", 0, iconic=True), self._w(2, "B", 1), self._w(3, "C", 2)]
        win, _ = dt._select_window(ws, {})
        self.assertEqual(win["hwnd"], 2)  # B 非最小化且 Z-order 高於 C

    def test_offscreen_penalty(self):
        ws = [self._w(1, "A", 0, onscreen=False), self._w(2, "B", 1, onscreen=True)]
        win, _ = dt._select_window(ws, {})
        self.assertEqual(win["hwnd"], 2)

    def test_strict_hint_unique(self):
        ws = [self._w(1, "微信 - 小王", 0, fg=True), self._w(2, "微信 - 小李", 1)]
        win, status = dt._select_window(ws, {"window_hint": "小王", "window_hint_strict": True})
        self.assertEqual(status, "ok")
        self.assertEqual(win["hwnd"], 1)
        ws2 = [self._w(1, "微信 - 小李", 0, fg=True), self._w(2, "微信 - 小王", 1)]
        win2, status2 = dt._select_window(ws2, {"window_hint": "小王", "window_hint_strict": True})
        self.assertEqual(status2, "ok")
        self.assertEqual(win2["hwnd"], 2)

    def test_strict_hint_multiple_without_foreground_is_ambiguous(self):
        ws = [self._w(1, "聊天 - 小王 A", 0), self._w(2, "聊天 - 小王 B", 1)]
        win, status = dt._select_window(ws, {"window_hint": "小王", "window_hint_strict": True})
        self.assertIsNone(win)
        self.assertEqual(status, "ambiguous")

    def test_strict_hint_multiple_with_foreground_picks_foreground(self):
        ws = [self._w(1, "聊天 - 小王 A", 0), self._w(2, "聊天 - 小王 B", 1, fg=True)]
        win, status = dt._select_window(ws, {"window_hint": "小王", "window_hint_strict": True})
        self.assertEqual(status, "ok")
        self.assertEqual(win["hwnd"], 2)

    def test_strict_hint_no_match(self):
        ws = [self._w(1, "微信", 0, fg=True)]
        win, status = dt._select_window(ws, {"window_hint": "小王", "window_hint_strict": True})
        self.assertIsNone(win)
        self.assertEqual(status, "none")


class TextAndPhraseTests(unittest.TestCase):
    def test_verify_text_requires_change_and_contains_expected(self):
        self.assertTrue(dt._verify_text("", "hello", "hello"))
        self.assertTrue(dt._verify_text("a", "a\r\nhello", "hello"))
        self.assertTrue(dt._verify_text("a", "a\nhello", "hello"))
        self.assertFalse(dt._verify_text("hello", "hello", "hello"))  # 沒有變化 → 不可當成功
        self.assertFalse(dt._verify_text("a", "aother", "hello"))
        self.assertFalse(dt._verify_text("", "", ""))

    def test_spoken_confirm_cancel_phrases(self):
        for s in ("送出", "送出。", "確認送出！", "好，送出", "send.", "yes"):
            self.assertTrue(dt.is_confirm_phrase(s), s)
        for s in ("取消", "取消。", "不要送", "別送", "算了", "cancel!"):
            self.assertTrue(dt.is_cancel_phrase(s), s)
        for s in ("不要送出", "先不送", "取消送出"):
            self.assertTrue(dt.is_cancel_phrase(s), s)
            self.assertFalse(dt.is_confirm_phrase(s), s)
        self.assertFalse(dt.is_confirm_phrase("打开微信"))
        self.assertFalse(dt.is_cancel_phrase("在记事本输入取消"))

    def test_pending_expiry(self):
        dt.reset_session()
        p = dt.PendingSend(app_name="微信", profile=dt.AppProfile(id="wechat"), trust_key="wechat",
                           hwnd=1, pids=(1,), text="secret", method="enter", window_title="微信")
        dt._set_pending(p)
        self.assertIsNotNone(dt.peek_pending())
        with mock.patch("desktop_typing.time.monotonic", return_value=p.created + dt.PENDING_TTL + 1):
            self.assertIsNone(dt.peek_pending())
        dt.clear_pending()
        self.assertIsNone(dt.peek_pending())

    def test_pending_clear_does_not_leak_log_text(self):
        logs = []
        dt.set_logger(lambda event, **kw: logs.append((event, kw)))
        try:
            p = dt.PendingSend(app_name="微信", profile=dt.AppProfile(id="wechat"), trust_key="wechat",
                               hwnd=1, pids=(1,), text="秘密內容", method="enter", window_title="微信")
            dt._set_pending(p)
            dt.clear_pending("test")
            dumped = repr(logs)
            self.assertNotIn("秘密內容", dumped)
            self.assertTrue(any(e == "pending_cleared" for e, _ in logs))
        finally:
            dt.set_logger(None)


class ControlStatusTests(unittest.TestCase):
    def test_address_bar_named_control_rejected_for_browser(self):
        el, UIA = _uia_with_value("", supported=True)
        el.CurrentName = "地址和搜索栏"
        status = dt._editable_status(el, UIA, dt.AppProfile(id="chrome", kind="browser"), (0, 0, 1000, 800), focused=True)
        self.assertEqual(status, "search")

    def test_top_chrome_browser_edit_rejected(self):
        el, UIA = _uia_with_value("", supported=True)
        el.CurrentBoundingRectangle = _Rect(50, 20, 600, 60)
        status = dt._editable_status(el, UIA, dt.AppProfile(id="chrome", kind="browser"), (0, 0, 1000, 800), focused=True)
        self.assertEqual(status, "chrome")

    def test_browser_page_edit_accepted_when_lower(self):
        el, UIA = _uia_with_value("", supported=True)
        el.CurrentBoundingRectangle = _Rect(100, 300, 600, 340)
        status = dt._editable_status(el, UIA, dt.AppProfile(id="chrome", kind="browser"), (0, 0, 1000, 800), focused=True)
        self.assertEqual(status, "ok")

    def test_password_and_readonly_rejected(self):
        el, UIA = _uia_with_value("", readonly=False)
        el.CurrentIsPassword = True
        self.assertEqual(dt._editable_status(el, UIA, dt.AppProfile(id="x"), (0, 0, 500, 500), focused=True), "secure")
        el2, UIA2 = _uia_with_value("abc", readonly=True)
        self.assertEqual(dt._editable_status(el2, UIA2, dt.AppProfile(id="x"), (0, 0, 500, 500), focused=True), "readonly")

    def test_browser_scan_disabled(self):
        class _Root:
            def FindAll(self, *a, **k):
                raise AssertionError("browser 不應掃描控件樹")
        cands, scanned = dt._find_control_candidates(None, None, _Root(), 1, {1},
                                                     dt.AppProfile(id="chrome", kind="browser"), (0, 0, 500, 500))
        self.assertEqual(cands, [])
        self.assertFalse(scanned)  # browser 不掃描控件樹，只認目前焦點控件

    def test_choose_candidate_generic_requires_dominant(self):
        a = {"el": "a", "area": 100, "score": 100}
        b = {"el": "b", "area": 100, "score": 90}
        el, err = dt._choose_candidate([a, b], dt.AppProfile(id="x", kind="generic"))
        self.assertIsNone(el)
        self.assertEqual(err, "input_not_found")
        c = {"el": "c", "area": 500, "score": 500}
        el2, err2 = dt._choose_candidate([c, b], dt.AppProfile(id="x", kind="generic"))
        self.assertEqual(el2, "c")
        self.assertIsNone(err2)

    def test_chat_prefers_lower_dominant(self):
        top = {"el": "top", "area": 500, "score": 500}
        bottom = {"el": "bottom", "area": 500, "score": 800}
        el, err = dt._choose_candidate([top, bottom], dt.AppProfile(id="wechat", kind="chat"))
        self.assertEqual(el, "bottom")


class InsertAndSendTests(unittest.TestCase):
    def _ok_control_sequence(self, before, after):
        seq = [{"readable": True, "text": before, "method": "value"},
               {"readable": True, "text": after, "method": "value"}]
        return seq + [{"readable": True, "text": after, "method": "value"}] * 20

    def test_rich_clipboard_falls_back_to_unicode_without_overwrite(self):
        UIA = mock.Mock()
        profile = dt.AppProfile(id="generic", kind="generic", timeout=10)
        with mock.patch.object(dt, "_read_control", side_effect=self._ok_control_sequence("", "你好")), \
             mock.patch.object(dt, "_win_clipboard_snapshot", return_value=(None, False)), \
             mock.patch.object(dt, "_win_set_clipboard_text") as set_clip, \
             mock.patch.object(dt, "_foreground_is", return_value=True), \
             mock.patch.object(dt, "_cancelled", return_value=False), \
             mock.patch.object(dt, "_type_unicode", return_value=(True, "unicode")) as uni, \
             mock.patch.object(dt.time, "sleep"):
            res = dt._insert_text(None, UIA, object(), 1, {1}, profile, (0, 0, 500, 500), "你好")
        self.assertEqual(res, {"status": "ok", "method": "unicode"})
        set_clip.assert_not_called()
        uni.assert_called_once()

    def test_clipboard_paste_restores_after_verify(self):
        UIA = mock.Mock()
        profile = dt.AppProfile(id="generic", kind="generic", timeout=10)
        seq = self._ok_control_sequence("", "hello")
        with mock.patch.object(dt, "_read_control", side_effect=seq), \
             mock.patch.object(dt, "_win_clipboard_snapshot", return_value=("KEEP", True)), \
             mock.patch.object(dt, "_win_set_clipboard_text", return_value=True), \
             mock.patch.object(dt, "_press_ctrl_v") as ctrl_v, \
             mock.patch.object(dt, "_restore_clipboard") as restore, \
             mock.patch.object(dt, "_foreground_is", return_value=True), \
             mock.patch.object(dt, "_cancelled", return_value=False), \
             mock.patch.object(dt, "_USER32") as u32, \
             mock.patch.object(dt.time, "sleep"):
            u32.GetClipboardSequenceNumber.return_value = 42
            res = dt._insert_text(None, UIA, object(), 1, {1}, profile, (0, 0, 500, 500), "hello")
        self.assertEqual(res, {"status": "ok", "method": "clipboard"})
        ctrl_v.assert_called_once()
        restore.assert_called_once_with("KEEP", 42)

    def test_focus_lost_before_paste_stops_without_keys(self):
        UIA = mock.Mock()
        with mock.patch.object(dt, "_read_control", return_value={"readable": True, "text": ""}), \
             mock.patch.object(dt, "_win_clipboard_snapshot", return_value=("KEEP", True)), \
             mock.patch.object(dt, "_win_set_clipboard_text", return_value=True), \
             mock.patch.object(dt, "_foreground_is", return_value=False), \
             mock.patch.object(dt, "_press_ctrl_v") as ctrl_v, \
             mock.patch.object(dt, "_restore_clipboard") as restore, \
             mock.patch.object(dt, "_USER32"), \
             mock.patch.object(dt.time, "sleep"):
            res = dt._insert_text(None, UIA, object(), 1, {1}, dt.AppProfile(id="x"), (0, 0, 500, 500), "hi")
        self.assertEqual(res["status"], "focus_lost")
        ctrl_v.assert_not_called()
        restore.assert_called_once()

    def test_unreadable_control_returns_verify_unavailable(self):
        clock = _Clock()
        UIA = mock.Mock()
        profile = dt.AppProfile(id="x", timeout=10)
        with mock.patch.object(dt, "_read_control", return_value={"readable": False, "text": ""}), \
             mock.patch.object(dt, "_win_clipboard_snapshot", return_value=("", True)), \
             mock.patch.object(dt, "_win_set_clipboard_text", return_value=True), \
             mock.patch.object(dt, "_press_ctrl_v"), \
             mock.patch.object(dt, "_restore_clipboard"), \
             mock.patch.object(dt, "_foreground_is", return_value=True), \
             mock.patch.object(dt, "_cancelled", return_value=False), \
             mock.patch.object(dt, "_USER32"), \
             mock.patch("desktop_typing.time.monotonic", side_effect=clock.monotonic), \
             mock.patch("desktop_typing.time.sleep", side_effect=clock.sleep):
            res = dt._insert_text(None, UIA, object(), 1, {1}, profile, (0, 0, 500, 500), "hello")
        self.assertEqual(res["status"], "verify_unavailable")

    def test_readback_mismatch_returns_verify_failed(self):
        clock = _Clock()
        UIA = mock.Mock()
        profile = dt.AppProfile(id="x", timeout=10)
        seq = [{"readable": True, "text": "before"}] + [{"readable": True, "text": "changed-other"}] * 30
        with mock.patch.object(dt, "_read_control", side_effect=seq), \
             mock.patch.object(dt, "_win_clipboard_snapshot", return_value=("", True)), \
             mock.patch.object(dt, "_win_set_clipboard_text", return_value=True), \
             mock.patch.object(dt, "_press_ctrl_v"), \
             mock.patch.object(dt, "_restore_clipboard"), \
             mock.patch.object(dt, "_foreground_is", return_value=True), \
             mock.patch.object(dt, "_cancelled", return_value=False), \
             mock.patch.object(dt, "_USER32"), \
             mock.patch("desktop_typing.time.monotonic", side_effect=clock.monotonic), \
             mock.patch("desktop_typing.time.sleep", side_effect=clock.sleep):
            res = dt._insert_text(None, UIA, object(), 1, {1}, profile, (0, 0, 500, 500), "hello")
        self.assertEqual(res["status"], "verify_failed")

    def test_send_and_check_detects_uncleared_vs_cleared(self):
        UIA = mock.Mock()
        with mock.patch.object(dt, "_foreground_is", return_value=True), \
             mock.patch.object(dt, "_cancelled", return_value=False), \
             mock.patch.object(dt, "_press_send_method", return_value=True), \
             mock.patch.object(dt.time, "sleep"), \
             mock.patch.object(dt, "_read_control", return_value={"readable": True, "text": "我马上到"}):
            self.assertEqual(dt._send_and_check(None, UIA, object(), 1, {1}, "enter", "我马上到"), "typed_sent_unverified")
        with mock.patch.object(dt, "_foreground_is", return_value=True), \
             mock.patch.object(dt, "_cancelled", return_value=False), \
             mock.patch.object(dt, "_press_send_method", return_value=True), \
             mock.patch.object(dt.time, "sleep"), \
             mock.patch.object(dt, "_read_control", return_value={"readable": True, "text": ""}):
            self.assertEqual(dt._send_and_check(None, UIA, object(), 1, {1}, "enter", "我马上到"), "typed_sent")
        with mock.patch.object(dt, "_foreground_is", return_value=False):
            self.assertEqual(dt._send_and_check(None, UIA, object(), 1, {1}, "enter", "x"), "send_not_foreground")

    def test_send_method_dispatch(self):
        with mock.patch.object(dt, "_press_enter") as en:
            self.assertTrue(dt._press_send_method(None, None, 1, {1}, "enter"))
            en.assert_called_once()
        with mock.patch.object(dt, "_press_ctrl_enter") as ce:
            self.assertTrue(dt._press_send_method(None, None, 1, {1}, "ctrl_enter"))
            ce.assert_called_once()
        with mock.patch.object(dt, "_invoke_send_button", return_value=True) as btn:
            self.assertTrue(dt._press_send_method(None, None, 1, {1}, "button"))
            btn.assert_called_once()
        self.assertFalse(dt._press_send_method(None, None, 1, {1}, "unsupported"))


class EnvironmentAndFlowTests(unittest.TestCase):
    def test_elevation_blocked_logic(self):
        with mock.patch.object(dt, "_is_elevated", side_effect=lambda pid: pid == 42):
            with mock.patch.object(dt, "_current_pid", return_value=1):
                self.assertTrue(dt._elevation_blocked({42}))
                self.assertFalse(dt._elevation_blocked({7}))
            with mock.patch.object(dt, "_current_pid", return_value=42):
                self.assertFalse(dt._elevation_blocked({42}))

    def test_execute_type_needs_open_for_chat(self):
        cfg = {"voice_actions": {"typing": {"apps": {"测试聊天": {"chat": True, "send": "enter"}}}}}
        plan = {"kind": "type", "name": "测试聊天", "key": "测试聊天", "targets": [r"C:\Temp\probe_chat.exe"],
                "text": "hi", "send_mode": None}
        launcher = mock.Mock()
        with mock.patch.object(dt, "_proc_pids", return_value=set()), \
             mock.patch.object(dt, "_list_windows", return_value=[]):
            res = dt._execute_type_windows(plan, cfg, launcher=launcher)
        self.assertEqual(res["status"], "needs_open")
        launcher.assert_not_called()

    def test_execute_type_disabled_and_too_long(self):
        plan = {"kind": "type", "name": "x", "key": "x", "targets": [r"C:\Temp\x.exe"], "text": "hi", "send_mode": None}
        with mock.patch.object(dt, "_proc_pids") as pp:
            self.assertEqual(dt.execute_type(plan, {"voice_actions": {"typing": {"enabled": False}}})["status"], "disabled")
            pp.assert_not_called()
        long_plan = dict(plan, text="a" * (dt.MAX_TEXT_CHARS + 1))
        with mock.patch.object(dt, "_proc_pids") as pp:
            self.assertEqual(dt.execute_type(long_plan, {})["status"], "too_long")
            pp.assert_not_called()

    def test_window_ambiguous_status(self):
        cfg = {"voice_actions": {"typing": {"apps": {"测试聊天": {"chat": True, "send": "enter"}}}}}
        plan = {"kind": "type", "name": "测试聊天", "key": "测试聊天", "targets": [r"C:\Temp\probe_chat.exe"],
                "text": "hi", "send_mode": None, "window_hint": "小王", "window_hint_strict": True}
        windows = [
            {"hwnd": 1, "title": "聊天 - 小王 A", "pid": 9, "z_index": 0, "is_foreground": False,
             "iconic": False, "onscreen": True, "area": 10000, "rect": (0, 0, 100, 100)},
            {"hwnd": 2, "title": "聊天 - 小王 B", "pid": 9, "z_index": 1, "is_foreground": False,
             "iconic": False, "onscreen": True, "area": 10000, "rect": (0, 0, 100, 100)},
        ]
        with mock.patch.object(dt, "_proc_pids", return_value={9}), \
             mock.patch.object(dt, "_list_windows", return_value=windows):
            res = dt._execute_type_windows(plan, cfg, launcher=mock.Mock())
        self.assertEqual(res["status"], "window_ambiguous")

    def test_wait_for_window_cancel(self):
        with mock.patch.object(dt, "_proc_pids", return_value=set()), \
             mock.patch.object(dt, "_list_windows", return_value=[]), \
             mock.patch.object(dt, "_cancelled", return_value=True):
            win, pids, status = dt._wait_for_window({"name": "x"}, ("x.exe",), 5.0)
        self.assertIsNone(win)
        self.assertEqual(status, "cancelled")

    def test_elevated_status_before_activation(self):
        cfg = {"voice_actions": {"typing": {"apps": {"测试软件": {"launch": False}}}}}
        plan = {"kind": "type", "name": "测试软件", "key": "測試軟件", "targets": [r"C:\Temp\probe.exe"],
                "text": "hi", "send_mode": None}
        windows = [{"hwnd": 3, "title": "Probe", "pid": 9, "z_index": 0, "is_foreground": True,
                    "iconic": False, "onscreen": True, "area": 10000, "rect": (0, 0, 100, 100)}]
        with mock.patch.object(dt, "_proc_pids", return_value={9}), \
             mock.patch.object(dt, "_list_windows", return_value=windows), \
             mock.patch.object(dt, "_elevation_blocked", return_value=True), \
             mock.patch.object(dt, "_activate_window") as act:
            res = dt._execute_type_windows(plan, cfg, launcher=mock.Mock())
        self.assertEqual(res["status"], "elevated")
        act.assert_not_called()

    def test_macos_linux_backend_unavailable_when_tools_missing(self):
        plan = {"kind": "type", "name": "TextEdit", "key": "textedit", "targets": ["TextEdit"],
                "text": "hi", "send_mode": None, "lang": "zh"}
        with mock.patch.object(dt.shutil, "which", return_value=None):
            res_mac = dt._execute_type_macos(plan, {})
            res_linux = dt._execute_type_linux(plan, {})
        self.assertEqual(res_mac["status"], "unavailable")
        self.assertEqual(res_mac["detail"], "macos_tools_missing")
        self.assertEqual(res_linux["status"], "unavailable")
        self.assertEqual(res_linux["detail"], "linux_tools_missing")

    def test_capabilities_reports_unverified_cross_platform(self):
        caps = dt.capabilities()
        self.assertIn(caps["backend"], ("windows-uia", "macos-applescript", "linux-xdotool-wtype", "unsupported"))
        self.assertFalse(caps["cross_platform_verified"])


if __name__ == "__main__":
    unittest.main(verbosity=2)
