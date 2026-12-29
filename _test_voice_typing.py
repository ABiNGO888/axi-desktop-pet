# -*- coding: utf-8 -*-
"""語音接管打字回歸測試（對應 13 項優化後的新流程）。

Run: python -m unittest _test_voice_typing -v
"""
import sys
import unittest
from pathlib import Path
from unittest import mock

BASE = Path(__file__).resolve().parent
if str(BASE) not in sys.path:
    sys.path.insert(0, str(BASE))

import desktop_typing as dt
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
        self.assertEqual(p["send_mode"], "enter")
        self.assertTrue(p["submit"])
        self.assertTrue(p["targets"])

    def test_traditional_chinese_phrase(self):
        p = self.plan("在記事本裡輸入：你好世界，然後按回車")
        self.assertIsNotNone(p)
        self.assertEqual(p["key"], "记事本")
        self.assertEqual(p["text"], "你好世界")
        self.assertEqual(p["send_mode"], "enter")

    def test_open_app_then_type_phrase(self):
        p = self.plan("打開記事本輸入你好世界然後回車")
        self.assertIsNotNone(p)
        self.assertEqual(p["key"], "记事本")
        self.assertEqual(p["text"], "你好世界")
        self.assertEqual(p["send_mode"], "enter")

    def test_explicit_colon_preserves_trailing_punctuation(self):
        p = self.plan("在记事本输入：你好！")
        self.assertEqual(p["text"], "你好！")
        self.assertFalse(p["submit"])
        self.assertIsNone(p["send_mode"])

    def test_comma_and_spaces_preserved_inside_content(self):
        p = self.plan("在记事本里输入：你好，世界，然后按回车")
        self.assertEqual(p["text"], "你好，世界")
        self.assertEqual(p["send_mode"], "enter")

    def test_explicit_content_punctuation_before_enter_connector_is_kept(self):
        p = self.plan("在记事本输入：你好世界ABC！，然后回车")
        self.assertEqual(p["text"], "你好世界ABC！")
        self.assertEqual(p["send_mode"], "enter")
        p2 = self.plan("在记事本输入：你好。然后回车")
        self.assertEqual(p2["text"], "你好。")
        self.assertEqual(p2["send_mode"], "enter")
        p2b = self.plan("在记事本输入你好。然后回车")
        self.assertEqual(p2b["text"], "你好")
        self.assertEqual(p2b["send_mode"], "enter")
        p3 = self.plan("在记事本输入：你好！回车")
        self.assertEqual(p3["text"], "你好！回车")
        self.assertIsNone(p3["send_mode"])

    def test_quotes_around_content_are_stripped(self):
        p = self.plan("在记事本里，输入“你好世界”，然后回车")
        self.assertEqual(p["text"], "你好世界")
        self.assertEqual(p["send_mode"], "enter")

    def test_app_with_input_box_suffix(self):
        for text in ("在微信的输入框里输入：测试一下，然后回车",
                     "在微信输入框输入你好",
                     "在微信的聊天窗口里输入：我到了，然后按回车"):
            with self.subTest(text=text):
                p = self.plan(text)
                self.assertIsNotNone(p)
                self.assertEqual(p["name"], "微信")
                self.assertEqual(p["key"], "微信")

    def test_enter_vs_send_modes(self):
        cases = (
            ("在记事本输入你好，然后按一下回车键。", "你好", "enter"),
            ("用notepad输入abc，回车", "abc", "enter"),
            ("在微信输入我马上到了，然后回车发送", "我马上到了", "send"),
            ("在微信输入我马上到了，然后发送", "我马上到了", "send"),
            ("在微信输入我马上到了然后送出", "我马上到了", "send"),
        )
        for text, content, mode in cases:
            with self.subTest(text=text):
                p = self.plan(text)
                self.assertIsNotNone(p)
                self.assertEqual(p["text"], content)
                self.assertEqual(p["send_mode"], mode)
                self.assertTrue(p["submit"])

    def test_send_inside_content_is_not_submit_without_connector(self):
        p = self.plan("在微信输入请发送")
        self.assertEqual(p["text"], "请发送")
        self.assertFalse(p["submit"])
        self.assertIsNone(p["send_mode"])

    def test_content_words_like_delete_or_shutdown_are_not_denied(self):
        p = self.plan("在记事本输入：删除文件")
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
        ):
            with self.subTest(text=text):
                self.assertIsNone(self.plan(text))

    def test_long_content_boundary_and_too_long_reply(self):
        p2100 = self.plan("在记事本输入" + "啊" * 2100)
        self.assertIsNotNone(p2100)
        self.assertEqual(len(p2100["text"]), 2100)
        self.assertFalse(p2100.get("too_long"))
        p5000 = self.plan("在记事本输入：" + "啊" * 5000)
        self.assertIsNotNone(p5000)
        self.assertFalse(p5000.get("too_long"))
        p5001 = self.plan("在记事本输入：" + "啊" * 5001)
        self.assertIsNotNone(p5001)
        self.assertTrue(p5001.get("too_long"))
        self.assertIsNone(p5001.get("targets"))
        with mock.patch.object(va, "_log"):
            ok, msg = va.execute("在记事本输入：" + "啊" * 5001, CFG, dry_run=True)
        self.assertFalse(ok)
        self.assertIn("内容太长", msg)
        self.assertIn("5000", msg)

    def test_unknown_app_returns_type_plan_without_targets(self):
        p = self.plan("在不存在软件输入你好然后回车")
        self.assertIsNotNone(p)
        self.assertEqual(p["kind"], "type")
        self.assertIsNone(p["targets"])

    def test_put_phrase(self):
        p = self.plan("帮我把你好世界打到记事本")
        self.assertIsNotNone(p)
        self.assertEqual(p["kind"], "type")
        self.assertEqual(p["name"], "记事本")
        self.assertEqual(p["text"], "你好世界")
        self.assertIsNone(p["send_mode"])
        p2 = self.plan("幫我把你好世界打到記事本，然後回車")
        self.assertIsNotNone(p2)
        self.assertEqual(p2["text"], "你好世界")
        self.assertEqual(p2["send_mode"], "enter")

    def test_recipient_phrase_sets_strict_window_hint(self):
        p = self.plan("在微信跟小王说：我马上到，然后发送")
        self.assertIsNotNone(p)
        self.assertEqual(p["name"], "微信")
        self.assertEqual(p["text"], "我马上到")
        self.assertEqual(p["send_mode"], "send")
        self.assertEqual(p["recipient"], "小王")
        self.assertEqual(p["window_hint"], "小王")
        self.assertTrue(p["window_hint_strict"])

    def test_spoken_punctuation(self):
        p = self.plan("在记事本输入：你好逗号世界句号换行第二行感叹号")
        self.assertEqual(p["text"], "你好，世界。\n第二行！")

    def test_literal_then_enter_as_content(self):
        p = self.plan("在记事本输入：然后回车")
        self.assertIsNotNone(p)
        self.assertEqual(p["text"], "然后回车")
        self.assertIsNone(p["send_mode"])

    def test_typing_log_text_redacts_even_when_disabled(self):
        safe = va._typing_log_text("在记事本输入秘密内容123，然后发送", CFG)
        self.assertNotIn("秘密内容", safe)
        self.assertIn("<typing 记事本 chars=7 send=send>", safe)
        cfg_off = {"voice_actions": {"allow_typing": False}}
        safe2 = va._typing_log_text("在记事本输入秘密内容123，然后发送", cfg_off)
        self.assertNotIn("秘密内容", safe2)
        self.assertIn("typing-like", safe2)


class TypingExecuteTests(unittest.TestCase):
    def test_dry_run_reports_without_side_effects(self):
        with mock.patch.object(va, "_log"), mock.patch.object(dt, "execute_type") as run:
            ok, msg = va.execute("在记事本输入你好世界然后回车", CFG, dry_run=True)
        self.assertTrue(ok)
        self.assertIn("演练模式", msg)
        self.assertIn("记事本", msg)
        self.assertIn("4 字", msg)
        run.assert_not_called()
        self.assertEqual(va.LAST_KIND, "type")

    def test_unknown_app_message(self):
        with mock.patch.object(va, "_log"):
            ok, msg = va.execute("在不存在软件输入你好然后回车", CFG, dry_run=True)
        self.assertFalse(ok)
        self.assertIn("没找到", msg)

    def test_status_messages(self):
        cases = {
            "typed": (True, "已在「记事本」输入好了"),
            "typed_entered": (True, "已在「记事本」输入，并按了回车"),
            "typed_sent": (True, "已在「记事本」送出（4 字）"),
            "typed_sent_unverified": (True, "输入框里还有文字"),
            "confirm_needed": (True, "要送出请说「送出」"),
            "needs_open": (False, "请先打开「记事本」"),
            "window_ambiguous": (False, "同时有好几个窗口"),
            "elevated": (False, "管理员权限"),
            "input_not_found": (False, "找不到可输入的文字框"),
            "input_secure": (False, "密码栏"),
            "input_readonly": (False, "只读"),
            "verify_failed": (False, "读回的內容不符"),
            "verify_unavailable": (False, "无法读取控件确认结果"),
            "focus_lost": (False, "失去焦点"),
            "send_not_foreground": (False, "不在前台"),
            "cancelled": (True, "已取消"),
            "unavailable": (False, "还没有经过验证"),
            "type_failed": (False, "自动打字失败"),
        }
        for status, (want_ok, expected) in cases.items():
            with self.subTest(status=status):
                res = {"status": status, "name": "记事本", "chars": 4, "preview": "你好世界"}
                with mock.patch.object(va, "_log"), mock.patch.object(dt, "execute_type", return_value=res):
                    ok, msg = va.execute("在记事本输入你好世界", CFG)
                self.assertEqual(ok, want_ok)
                self.assertIn(expected, msg)

    def test_confirm_needed_hidden_never_leaks_preview(self):
        res = {"status": "confirm_needed", "name": "微信", "chars": 4, "preview": ""}
        msg = va._type_result_message(res, "zh", "微信")
        self.assertIn("输入 4 字", msg)
        self.assertNotIn("你好世界", msg)
        res2 = {"status": "confirm_needed", "name": "微信", "chars": 4, "preview": "你好世界"}
        msg2 = va._type_result_message(res2, "zh", "微信")
        self.assertIn("你好世界", msg2)

    def test_typing_plan_log_does_not_record_content(self):
        res = {"status": "typed_entered", "name": "记事本", "chars": 6, "method": "clipboard"}
        with mock.patch.object(va, "_log") as log, mock.patch.object(dt, "execute_type", return_value=res):
            va.execute("在记事本输入秘密内容123，然后回车", CFG)
        dumped = repr([c.args for c in log.call_args_list]) + repr([c.kwargs for c in log.call_args_list])
        self.assertNotIn("秘密内容", dumped)
        self.assertIn("'chars': 7", dumped)
        self.assertIn("'status': 'typed_entered'", dumped)

    def test_type_into_app_wrapper_returns_dict(self):
        fake = {"status": "typed", "name": "记事本", "chars": 2, "method": "clipboard"}
        with mock.patch.object(va, "_log"), mock.patch.object(dt, "execute_type", return_value=fake) as ex:
            ok, status, res = va._type_into_app({"name": "记事本", "text": "你好"}, CFG)
        self.assertEqual((ok, status), (True, "typed"))
        self.assertIs(res, fake)
        self.assertIs(ex.call_args.kwargs.get("launcher"), va._launch)

    def test_pending_confirm_and_cancel_via_execute(self):
        pending = dt.PendingSend(app_name="微信", profile=dt.AppProfile(id="wechat"), trust_key="wechat",
                                 hwnd=1, pids=(1,), text="你好", method="enter", window_title="微信")
        with mock.patch.object(va, "_log"), \
             mock.patch.object(dt, "peek_pending", return_value=pending), \
             mock.patch.object(dt, "is_cancel_phrase", return_value=False), \
             mock.patch.object(dt, "is_confirm_phrase", return_value=True), \
             mock.patch.object(dt, "confirm_pending", return_value={"status": "typed_sent", "name": "微信", "chars": 2}):
            ok, msg = va.execute("送出", CFG)
        self.assertTrue(ok)
        self.assertIn("送出（2 字）", msg)
        self.assertEqual(va.LAST_KIND, "type_confirm")

        with mock.patch.object(va, "_log"), \
             mock.patch.object(dt, "peek_pending", return_value=pending), \
             mock.patch.object(dt, "is_cancel_phrase", return_value=True), \
             mock.patch.object(dt, "clear_pending") as clear:
            ok, msg = va.execute("取消", CFG)
        self.assertTrue(ok)
        self.assertIn("已取消送出", msg)
        self.assertIn("记事本" if False else "微信", msg)
        clear.assert_called_once()
        self.assertEqual(va.LAST_KIND, "type_confirm")


if __name__ == "__main__":
    unittest.main()