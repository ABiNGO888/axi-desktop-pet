# -*- coding: utf-8 -*-
"""語音接管打字回歸測試。

Run: python -m unittest _test_voice_typing -v
"""
import json
import sys
import unittest
from pathlib import Path
from unittest import mock

BASE = Path(__file__).resolve().parent
if str(BASE) not in sys.path:
    sys.path.insert(0, str(BASE))

import voice_actions as va


CFG = {
    "voice_actions": {
        "apps": {
            "记事本": r"C:\Windows\System32\notepad.exe",
            "微信": r"C:\Program Files\Tencent\WeChat\WeChat.exe",
            "Chrome 浏览器": r"C:\Program Files\Google\Chrome\Application\chrome.exe",
            "测试软件": r"C:\Temp\axi_type_test.exe",
        }
    }
}


class TypingParserTests(unittest.TestCase):
    def plan(self, text, cfg=CFG):
        with mock.patch.object(va, "_log"):
            return va.interpret(text, cfg)

    def test_basic_typing_with_enter(self):
        p = self.plan("在记事本输入你好世界然后回车")
        self.assertIsNotNone(p)
        self.assertEqual(p["kind"], "type")
        self.assertEqual(p["name"], "记事本")
        self.assertEqual(p["key"], "记事本")
        self.assertEqual(p["text"], "你好世界")
        self.assertTrue(p["submit"])
        self.assertTrue(p["targets"])

    def test_traditional_chinese_phrase(self):
        p = self.plan("在記事本裡輸入：你好世界，然後按回車")
        self.assertIsNotNone(p)
        self.assertEqual(p["kind"], "type")
        self.assertEqual(p["key"], "记事本")
        self.assertEqual(p["text"], "你好世界")
        self.assertTrue(p["submit"])

    def test_open_app_then_type_phrase(self):
        p = self.plan("打開記事本輸入你好世界然後回車")
        self.assertIsNotNone(p)
        self.assertEqual(p["kind"], "type")
        self.assertEqual(p["key"], "记事本")
        self.assertEqual(p["text"], "你好世界")
        self.assertTrue(p["submit"])

    def test_explicit_colon_preserves_trailing_punctuation(self):
        p = self.plan("在记事本输入：你好！")
        self.assertIsNotNone(p)
        self.assertEqual(p["text"], "你好！")
        self.assertFalse(p["submit"])

    def test_comma_and_spaces_preserved_inside_content(self):
        p = self.plan("在记事本里输入：你好，世界，然后按回车")
        self.assertIsNotNone(p)
        self.assertEqual(p["text"], "你好，世界")
        self.assertTrue(p["submit"])

    def test_quotes_around_content_are_stripped(self):
        p = self.plan("在记事本里，输入“你好世界”，然后回车")
        self.assertIsNotNone(p)
        self.assertEqual(p["text"], "你好世界")
        self.assertTrue(p["submit"])

    def test_app_with_input_box_suffix(self):
        for text in ("在微信的输入框里输入：测试一下，然后回车",
                     "在微信输入框输入你好",
                     "在微信的聊天窗口里输入：我到了，然后按回车"):
            with self.subTest(text=text):
                p = self.plan(text)
                self.assertIsNotNone(p)
                self.assertEqual(p["name"], "微信")
                self.assertEqual(p["key"], "微信")

    def test_submit_variants(self):
        for text, content in (
            ("在微信输入我马上到了，然后发送", "我马上到了"),
            ("在微信输入我马上到了然后送出", "我马上到了"),
            ("在微信输入你好然后回车发送", "你好"),
            ("在记事本输入你好，然后按一下回车键。", "你好"),
            ("用notepad输入abc，回车", "abc"),
        ):
            with self.subTest(text=text):
                p = self.plan(text)
                self.assertIsNotNone(p)
                self.assertEqual(p["text"], content)
                self.assertTrue(p["submit"])

    def test_send_inside_content_is_not_submit_without_connector(self):
        p = self.plan("在微信输入请发送")
        self.assertIsNotNone(p)
        self.assertEqual(p["text"], "请发送")
        self.assertFalse(p["submit"])

    def test_content_words_like_delete_or_shutdown_are_not_denied(self):
        p = self.plan("在记事本输入：删除文件")
        self.assertIsNotNone(p)
        self.assertEqual(p["text"], "删除文件")

    def test_allow_typing_switch(self):
        cfg = dict(CFG)
        cfg["voice_actions"] = dict(CFG["voice_actions"], allow_typing=False)
        self.assertIsNone(self.plan("在记事本输入你好然后回车", cfg))

    def test_non_commands_are_rejected(self):
        for text in (
            "你在干嘛",
            "我在微信输入了什么",
            "我想知道怎么在微信输入文字",
            "在微信输入法里设置",
            "不要用微信输入密码",
            "我平时用微信输入文字",
            "在记事本输入你好吗",
            "在记事本输入了吗",
            "刚刚在记事本输入你好然后回车",
            "怎么在记事本输入文字",
            "在记事本输入法怎么切换",
            "在记事本输入：",
            "在记事本输入：   ",
            "在记事本输入" + "啊" * 2100,
        ):
            with self.subTest(text=text):
                self.assertIsNone(self.plan(text))

    def test_unknown_app_returns_type_plan_without_targets(self):
        p = self.plan("在不存在软件输入你好然后回车")
        self.assertIsNotNone(p)
        self.assertEqual(p["kind"], "type")
        self.assertIsNone(p["targets"])


class TypingExecuteTests(unittest.TestCase):
    def test_dry_run_reports_without_side_effects(self):
        with mock.patch.object(va, "_log"), mock.patch.object(va, "_type_into_app") as run:
            ok, msg = va.execute("在记事本输入你好世界然后回车", CFG, dry_run=True)
        self.assertTrue(ok)
        self.assertEqual(msg, "已在「记事本」输入，并按回车送出了")
        run.assert_not_called()
        self.assertEqual(va.LAST_KIND, "type")

    def test_unknown_app_message(self):
        with mock.patch.object(va, "_log"):
            ok, msg = va.execute("在不存在软件输入你好然后回车", CFG, dry_run=True)
        self.assertFalse(ok)
        self.assertIn("没找到", msg)

    def test_status_messages(self):
        cases = {
            "typed": "已在「记事本」输入好了",
            "typed_sent": "已在「记事本」输入，并按回车送出了",
            "typed_not_sent": "已在「记事本」输入好了，但窗口失去焦点，没按回车",
            "no_window": "没找到「记事本」可以输入的主窗口",
            "focus_failed": "无法把「记事本」切到前台",
            "focus_lost": "「记事本」失去焦点",
            "unavailable": "自动打字目前只支持 Windows 桌面窗口",
            "type_failed": "在「记事本」自动打字失败",
        }
        for status, expected in cases.items():
            with self.subTest(status=status):
                ok = status.startswith("typed")
                with mock.patch.object(va, "_log"), \
                     mock.patch.object(va, "_type_into_app", return_value=(ok, status, "")):
                    got_ok, msg = va.execute("在记事本输入你好世界", CFG)
                self.assertEqual(got_ok, ok)
                self.assertIn(expected, msg)

    def test_typing_plan_log_does_not_record_content(self):
        with mock.patch.object(va, "_log") as log, \
             mock.patch.object(va, "_type_into_app", return_value=(True, "typed", "clipboard")):
            va.execute("在记事本输入秘密内容123", CFG)
        dumped = repr([c.args for c in log.call_args_list]) + repr([c.kwargs for c in log.call_args_list])
        self.assertNotIn("秘密内容", dumped)

    def test_execute_type_into_app_sends_enter_only_when_requested(self):
        events = []

        class FakeController:
            def pressed(self, key):
                events.append(("down", str(key)))
                return _Ctx(self, key)

            def press(self, key):
                events.append(("press", str(key)))

            def release(self, key):
                events.append(("release", str(key)))

        class _Ctx:
            def __init__(self, kb, key):
                self.kb, self.key = kb, key

            def __enter__(self):
                return self

            def __exit__(self, *exc):
                events.append(("up", str(self.key)))

        plan = {"kind": "type", "name": "记事本", "key": "记事本",
                "targets": [r"C:\Windows\System32\notepad.exe"],
                "text": "你好世界", "submit": True, "lang": "zh"}
        with mock.patch.object(va, "_log"), \
             mock.patch.object(va, "_proc_pids", return_value={100}), \
             mock.patch.object(va, "_focus_app_for_typing", return_value=(True, {100}, "記事本")), \
             mock.patch.object(va, "_enter_text", return_value=(True, "clipboard")), \
             mock.patch.object(va, "_is_foreground_pid", return_value=True), \
             mock.patch("pynput.keyboard.Controller", FakeController):
            ok, status, method = va._type_into_app(plan)
        self.assertEqual((ok, status, method), (True, "typed_sent", "clipboard"))
        self.assertTrue(any("enter" in k.lower() for _e, k in events), events)

        events.clear()
        plan2 = dict(plan, submit=False)
        with mock.patch.object(va, "_log"), \
             mock.patch.object(va, "_proc_pids", return_value={100}), \
             mock.patch.object(va, "_focus_app_for_typing", return_value=(True, {100}, "記事本")), \
             mock.patch.object(va, "_enter_text", return_value=(True, "clipboard")), \
             mock.patch.object(va, "_is_foreground_pid", return_value=True), \
             mock.patch("pynput.keyboard.Controller", FakeController):
            ok, status, method = va._type_into_app(plan2)
        self.assertEqual((ok, status), (True, "typed"))
        self.assertFalse(any("enter" in k.lower() for _e, k in events), events)

    def test_fresh_notepad_launch_opens_new_tab_first(self):
        events = []

        class FakeController:
            def pressed(self, key):
                return _Ctx(self, key)

            def press(self, key):
                events.append(("press", str(key)))

            def release(self, key):
                events.append(("release", str(key)))

        class _Ctx:
            def __init__(self, kb, key):
                self.key = key

            def __enter__(self):
                events.append(("down", str(self.key)))
                return self

            def __exit__(self, *exc):
                events.append(("up", str(self.key)))

        plan = {"kind": "type", "name": "记事本", "key": "记事本",
                "targets": [r"C:\Windows\System32\notepad.exe"],
                "text": "你好", "submit": False, "lang": "zh"}
        with mock.patch.object(va, "_log"), \
             mock.patch.object(va, "_proc_pids", return_value=set()), \
             mock.patch.object(va, "_focus_app_for_typing", return_value=(True, {200}, "記事本")), \
             mock.patch.object(va, "_enter_text", return_value=(True, "clipboard")), \
             mock.patch.object(va, "_is_foreground_pid", return_value=True), \
             mock.patch("pynput.keyboard.Controller", FakeController):
            ok, status, _method = va._type_into_app(plan)
        self.assertEqual((ok, status), (True, "typed"))
        self.assertIn(("press", "n"), events, events)
        self.assertTrue(any(e[0] == "down" and "ctrl" in e[1].lower() for e in events), events)

    def test_alias_names_are_merged(self):
        names = va._typing_exe_names([r"C:\Program Files\Tencent\WeChat\WeChat.exe"], "微信")
        self.assertIn("weixin.exe", names)
        names2 = va._typing_exe_names([r"C:\Windows\System32\notepad.exe"], "记事本")
        self.assertIn("windowsnotepad.exe", names2)


if __name__ == "__main__":
    unittest.main()