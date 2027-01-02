# -*- coding: utf-8 -*-
"""语义音乐频道（music_channels + voice_actions 语音点歌）回归测试。

覆盖：
- 自然语言「放点早晨的音乐 / 能不能播放点爵士乐 / 来点周杰伦的歌」→ 频道关键词
- 普通说话（来点水 / 放轻松 / 来杯咖啡）与纯「放音乐」不误触
- 歌单打分挑选、orpheus:// 播放协议串、标题缩短
- voice_actions.interpret 把语义点歌接到支持频道的播放器（网易云），点名不支持的播放器退回普通放音乐
- dry_run 提示、找不到歌单退回 _play_music、频道指令校验（标题变化 + 真实出声）
- 令牌作废 / 其它播放器暂停等后台流程

Run: python -m unittest _test_music_channel -v
"""
import base64
import json
import sys
import unittest
from pathlib import Path
from unittest import mock

BASE = Path(__file__).resolve().parent
if str(BASE) not in sys.path:
    sys.path.insert(0, str(BASE))

import command_i18n as i18n
import music_channels as mc
import voice_actions as va


class ParsePlayCommandTests(unittest.TestCase):
    def test_scene_and_genre_phrases(self):
        cases = {
            "放点早晨的音乐": ("清晨", "清晨"),
            "放点适合早上的音乐": ("清晨", "清晨"),
            "播放适合早上的音乐": ("清晨", "清晨"),
            "來點早晨的音樂": ("清晨", "清晨"),
            "能不能播放点爵士乐": ("爵士", "爵士"),
            "来点爵士乐": ("爵士", "爵士"),
            "放首爵士": ("爵士", "爵士"),
            "放点轻音乐": ("轻音乐", "轻音乐"),
            "放点周杰伦的歌": ("周杰伦", "周杰伦"),
            "我想听点轻松的歌": ("放松", "放松"),
            "换点适合睡觉的音乐": ("助眠", "助眠"),
            "来点睡觉听的音乐": ("助眠", "助眠"),
            "播放一下工作听的音乐": ("专注", "专注"),
            "放点儿适合下雨天的歌": ("雨天", "雨天"),
            "帮我放点适合下午茶的歌": ("下午茶", "下午茶"),
            "放点适合开车听的歌": ("驾驶", "驾驶"),
            "来点摇滚": ("摇滚", "摇滚"),
            "放点古风歌": ("古风", "古风"),
            "放点好听的音乐吧": ("好听", "好听"),
            "放点适合早上听的时候听的音乐": ("清晨", "清晨"),
            "放点早晨的": ("清晨", "清晨"),
        }
        for text, (query, label) in cases.items():
            with self.subTest(text=text):
                got = mc.parse_play_command(text)
                self.assertIsNotNone(got, text)
                self.assertEqual(got["query"], query)
                self.assertEqual(got["label"], label)

    def test_plain_play_and_chitchat_not_matched(self):
        for text in ("放音乐", "播放音乐", "来首歌", "放首歌", "来一点音乐", "能不能播放音乐",
                     "播放歌曲", "放点音乐", "放点随便的音乐", "来点水", "放轻松", "来杯咖啡",
                     "听我说", "来一首", "听一下", "放点盐", "这首歌是谁唱的", "我喜欢听歌",
                     "听歌", "换一首", "下一首", "暂停音乐", "停止播放", "关掉音乐", ""):
            with self.subTest(text=text):
                self.assertIsNone(mc.parse_play_command(text), text)


class PlaylistPickTests(unittest.TestCase):
    def test_score_prefers_matching_official_popular(self):
        items = [
            {"id": "1", "name": "随便一个歌单", "play_count": 1000, "track_count": 50, "creator": "路人"},
            {"id": "2", "name": "爵士小情歌 | 同慵懒爵士缠绵悱恻", "play_count": 23000000,
             "track_count": 100, "creator": "云音乐官方歌单"},
            {"id": "3", "name": "爵士 DJ 串烧", "play_count": 99999999, "track_count": 40,
             "creator": "路人"},
            {"id": "4", "name": "爵士入门", "play_count": 8000000, "track_count": 2, "creator": "路人"},
        ]
        best = mc.pick_best_playlist(items, "爵士")
        self.assertEqual(best["id"], "2")
        # 垃圾词（DJ/串烧）、曲目太少的会被压低
        self.assertLess(mc._playlist_score(items[2], "爵士", 2), mc._playlist_score(items[1], "爵士", 1))
        self.assertLess(mc._playlist_score(items[3], "爵士", 3), mc._playlist_score(items[1], "爵士", 1))
        # 搜「儿歌」时儿歌歌单不再被扣分
        kids = {"id": "5", "name": "热门哄娃儿歌", "play_count": 68000000, "track_count": 300, "creator": "x"}
        self.assertGreater(mc._playlist_score(kids, "儿歌", 0), mc._playlist_score(kids, "好听", 0))
        self.assertIsNone(mc.pick_best_playlist([], "爵士"))
        self.assertIsNone(mc.pick_best_playlist([{"id": "", "name": "x"}], "爵士"))

    def test_unsupported_app_returns_none_without_network(self):
        with mock.patch.object(mc, "_netease_search_playlists", side_effect=AssertionError("no net")):
            self.assertIsNone(mc.find_playlist("qq音乐", "爵士"))
            self.assertIsNone(mc.find_playlist("酷狗音乐", "清晨"))

    def test_find_playlist_retries_then_picks(self):
        items = [{"id": "9", "name": "爵士小情歌", "play_count": 100, "track_count": 40,
                  "creator": "云音乐官方歌单"}]
        with mock.patch.object(mc, "_netease_search_playlists", side_effect=[[], items]) as m, \
             mock.patch.object(mc.time, "sleep", return_value=None):
            got = mc.find_playlist("网易云音乐", "爵士", attempts=2)
        self.assertEqual(got["id"], "9")
        self.assertEqual(m.call_count, 2)


class ChannelUriTests(unittest.TestCase):
    def test_orpheus_payload_matches_verified_format(self):
        uri = mc.channel_uri("网易云音乐", {"id": "2829895462"})
        self.assertTrue(uri.startswith("orpheus://"))
        raw = base64.b64decode(uri[len("orpheus://"):]).decode("utf-8")
        self.assertEqual(raw, '{"type":"playlist","id":"2829895462","cmd":"play"}')
        # 与实测可用的串完全一致（固定回归）
        self.assertEqual(uri, "orpheus://eyJ0eXBlIjoicGxheWxpc3QiLCJpZCI6IjI4Mjk4OTU0NjIiLCJjbWQiOiJwbGF5In0=")
        self.assertEqual(json.loads(raw)["cmd"], "play")

    def test_invalid_inputs(self):
        self.assertIsNone(mc.channel_uri("qq音乐", {"id": "1"}))
        self.assertIsNone(mc.channel_uri("网易云音乐", {"id": ""}))
        self.assertIsNone(mc.channel_uri("网易云音乐", None))

    def test_short_title(self):
        self.assertEqual(mc.short_title("爵士小情歌 | 同慵懒爵士缠绵悱恻"), "爵士小情歌")
        self.assertEqual(mc.short_title("早安，世界☀️洗漱必备清晨小调✨"), "早安，世界☀️洗漱必备清晨小调✨")
        self.assertEqual(mc.short_title("「来杯下午茶」"), "来杯下午茶")
        self.assertTrue(mc.short_title("这是一个非常非常非常非常非常长的歌单名称").endswith("…"))
        self.assertEqual(mc.short_title(""), "")


class InterpretChannelTests(unittest.TestCase):
    def _interpret(self, text, cfg=None, fav="qq音乐"):
        with mock.patch.object(va, "_set_active_player") as _set, \
             mock.patch.object(va, "_detect_favorite_player", return_value=fav), \
             mock.patch.object(va, "_builtin_targets", return_value=["C:/fake/cloudmusic.exe"]):
            plan = va.interpret(text, cfg or {})
        return plan, _set

    def test_morning_music_uses_channel_player_even_if_favorite_is_qq(self):
        plan, _set = self._interpret("放点早晨的音乐", fav="qq音乐")
        self.assertIsNotNone(plan)
        self.assertEqual(plan["kind"], "music")
        self.assertEqual(plan["name"], "网易云音乐")
        self.assertEqual(plan["channel"], {"query": "清晨", "label": "清晨"})
        self.assertTrue(plan.get("targets"))
        _set.assert_called_with("网易云音乐")

    def test_jazz_question(self):
        plan, _set = self._interpret("能不能播放点爵士乐", fav="qq音乐")
        self.assertEqual(plan["kind"], "music")
        self.assertEqual(plan["channel"]["query"], "爵士")
        self.assertEqual(plan["name"], "网易云音乐")

    def test_named_unsupported_player_falls_back_to_generic(self):
        plan, _set = self._interpret("播放qq音乐的爵士乐")
        self.assertEqual(plan["kind"], "music")
        self.assertEqual(plan["name"], "qq音乐")
        self.assertIsNone(plan.get("channel"))
        _set.assert_called_with("qq音乐")

    def test_named_channel_player_kept(self):
        plan, _ = self._interpret("播放网易云的爵士乐")
        self.assertEqual(plan["name"], "网易云音乐")
        self.assertEqual(plan["channel"]["query"], "爵士")

    def test_plain_play_still_generic(self):
        plan, _set = self._interpret("放音乐。", fav="qq音乐")
        self.assertEqual(plan["kind"], "music")
        self.assertEqual(plan["name"], "qq音乐")
        self.assertIsNone(plan.get("channel"))

    def test_chitchat_and_pause_next_untouched(self):
        for text in ("放轻松", "来杯咖啡", "来点水"):
            with self.subTest(text=text):
                plan, _ = self._interpret(text)
                self.assertIsNone(plan)
        plan, _ = self._interpret("下一首", fav="网易云音乐")
        self.assertEqual(plan["kind"], "media")
        self.assertEqual(plan["media"], "next")
        plan, _ = self._interpret("暂停音乐", fav="网易云音乐")
        self.assertEqual(plan["kind"], "media")
        plan, _ = self._interpret("暂停音乐", fav="网易云音乐")
        self.assertEqual(plan["media"], "pause")

    def test_channel_respects_allow_music(self):
        plan, _ = self._interpret("放点早晨的音乐", cfg={"voice_actions": {"allow_music": False}})
        self.assertIsNone(plan)

    def test_dry_run_message(self):
        with mock.patch.object(va, "_set_active_player"), \
             mock.patch.object(va, "_detect_favorite_player", return_value="qq音乐"), \
             mock.patch.object(va, "_builtin_targets", return_value=["C:/fake/cloudmusic.exe"]):
            ok, message = va.execute("放点早晨的音乐", {}, dry_run=True)
        self.assertTrue(ok)
        self.assertEqual(message, "会打开网易云音乐并播放「清晨」歌单")

    def test_i18n_messages(self):
        self.assertEqual(i18n.msg("zh", "m_channel_playing", name="爵士小情歌"), "正在播放「爵士小情歌」")
        self.assertEqual(i18n.msg("en", "m_channel_playing", name="Jazz"), "Playing “Jazz”")
        self.assertIn("재즈", i18n.msg("ko", "m_channel_playing", name="재즈"))
        self.assertIn("ジャズ", i18n.msg("ja", "m_channel_playing", name="ジャズ"))
        self.assertIn("清晨", i18n.msg("zh", "m_channel_dry", app="网易云音乐", channel="清晨"))


class AuxTitleTests(unittest.TestCase):
    def test_auxiliary_windows_filtered_but_song_titles_kept(self):
        for title in ("Default IME", "MSCTFIME UI", "GDI+ Window (cloudmusic.exe)",
                      "桌面歌词", "迷你播放器", "", "   ", "CloudMusic_Wnd", "com_wnd"):
            with self.subTest(title=title):
                self.assertTrue(va._is_aux_window_title(title))
        # 歌名里含 ime / dum / tray 等字母组合不能被当成辅助窗口（否则主窗口标题被整条滤掉）
        for title in ("Love Drunk - Faime", "Dumb Ways to Die", "Traylor - Rain",
                      "Night of the Wolf - Esperanto"):
            with self.subTest(title=title):
                self.assertFalse(va._is_aux_window_title(title))


class PlayChannelFlowTests(unittest.TestCase):
    PLAN = {"kind": "music", "name": "网易云音乐", "targets": ["C:/fake/cloudmusic.exe"],
            "channel": {"query": "爵士", "label": "爵士"}, "lang": "zh", "message": "正在播放音乐"}
    LIST = {"id": "2829895462", "name": "爵士小情歌 | 同慵懒爵士缠绵悱恻", "play_count": 23000000,
            "track_count": 100, "creator": "云音乐官方歌单"}

    def test_no_result_falls_back_to_generic_music(self):
        with mock.patch.object(mc, "find_playlist", return_value=None), \
             mock.patch.object(va, "_play_music", return_value=(True, "正在播放音乐")) as pm:
            ok, message = va._play_channel_music(self.PLAN, dry_run=False)
        self.assertEqual((ok, message), (True, "正在播放音乐"))
        pm.assert_called_once()

    def test_search_exception_falls_back_to_generic_music(self):
        with mock.patch.object(mc, "find_playlist", side_effect=RuntimeError("net down")), \
             mock.patch.object(va, "_play_music", return_value=(True, "正在播放音乐")) as pm:
            ok, message = va._play_channel_music(self.PLAN, dry_run=False)
        self.assertTrue(ok)
        pm.assert_called_once()

    def test_launch_and_spawn_routine_when_not_running(self):
        with mock.patch.object(mc, "find_playlist", return_value=self.LIST), \
             mock.patch.object(va, "_player_running", return_value=False), \
             mock.patch.object(va, "_launch") as launch, \
             mock.patch.object(va.threading, "Thread") as thread_cls, \
             mock.patch.object(va, "_new_play_token", return_value=7):
            ok, message = va._play_channel_music(self.PLAN, dry_run=False)
        self.assertTrue(ok)
        self.assertEqual(message, "正在播放「爵士小情歌」")
        launch.assert_called_once_with(["C:/fake/cloudmusic.exe"])
        thread_cls.assert_called_once()
        args = thread_cls.call_args.kwargs["args"]
        self.assertEqual(args[0], "网易云音乐")
        self.assertEqual(args[2]["id"], "2829895462")
        self.assertEqual(args[3], 7)
        thread_cls.return_value.start.assert_called_once()

    def test_running_player_does_not_launch_again(self):
        with mock.patch.object(mc, "find_playlist", return_value=self.LIST), \
             mock.patch.object(va, "_player_running", return_value=True), \
             mock.patch.object(va, "_launch") as launch, \
             mock.patch.object(va.threading, "Thread"):
            ok, _ = va._play_channel_music(self.PLAN, dry_run=False)
        self.assertTrue(ok)
        launch.assert_not_called()

    def test_no_targets_reports_no_player(self):
        plan = dict(self.PLAN, targets=None)
        with mock.patch.object(mc, "find_playlist", return_value=self.LIST), \
             mock.patch.object(va, "_builtin_targets", return_value=None):
            ok, message = va._play_channel_music(plan, dry_run=False)
        self.assertFalse(ok)
        self.assertEqual(message, i18n.msg("zh", "no_player"))

    def test_send_channel_uri_verifies_title_and_audio(self):
        titles = iter(["旧歌 - 某人", "新歌 - 某人", "新歌 - 某人", "新歌 - 某人"])
        with mock.patch.object(va, "_launch") as launch, \
             mock.patch.object(va, "_builtin_targets", return_value=["C:/fake/cloudmusic.exe"]), \
             mock.patch.object(va, "_play_token_live", return_value=True), \
             mock.patch.object(va, "_player_main_title", side_effect=lambda app: next(titles, "新歌 - 某人")), \
             mock.patch.object(va, "_player_is_playing", return_value=True), \
             mock.patch.object(va.time, "sleep", return_value=None), \
             mock.patch.object(va, "_write_music_state") as wstate:
            ok = va._send_channel_uri("网易云音乐", self.LIST, token=1)
        self.assertTrue(ok)
        self.assertEqual(launch.call_count, 1)
        cmd = launch.call_args[0][0]
        self.assertEqual(cmd[0], "C:/fake/cloudmusic.exe")
        self.assertTrue(cmd[1].startswith("--webcmd=orpheus://"))
        wstate.assert_called_once_with("网易云音乐", True)

    def test_send_channel_uri_fails_when_title_never_changes(self):
        with mock.patch.object(va, "_launch") as launch, \
             mock.patch.object(va, "_builtin_targets", return_value=["C:/fake/cloudmusic.exe"]), \
             mock.patch.object(va, "_play_token_live", return_value=True), \
             mock.patch.object(va, "_player_main_title", return_value="一直没变"), \
             mock.patch.object(va.time, "sleep", return_value=None), \
             mock.patch.object(va.time, "time", side_effect=[0, 100, 200, 300, 400, 500]):
            ok = va._send_channel_uri("网易云音乐", self.LIST, token=1)
        self.assertFalse(ok)
        self.assertEqual(launch.call_count, 2)   # 重试一次

    def test_send_channel_uri_aborts_when_token_superseded(self):
        with mock.patch.object(va, "_launch") as launch, \
             mock.patch.object(va, "_builtin_targets", return_value=["C:/fake/cloudmusic.exe"]), \
             mock.patch.object(va, "_player_main_title", return_value="旧歌"), \
             mock.patch.object(va, "_play_token_live", return_value=False):
            ok = va._send_channel_uri("网易云音乐", self.LIST, token=1)
        self.assertFalse(ok)
        launch.assert_not_called()

    def test_routine_cancelled_before_ready(self):
        with mock.patch.object(va, "_play_token_live", return_value=False):
            va._channel_routine("网易云音乐", {"query": "爵士"}, self.LIST, token=1)
        # 没有调用任何发送动作即返回（不抛异常）

    def test_routine_falls_back_to_play_key(self):
        calls = []

        def fake_send_key(action, app):
            calls.append((action, app))

        def fake_send_uri(app, playlist, token):
            calls.append(("uri", app))
            return False

        with mock.patch.object(va, "_play_token_live", return_value=True), \
             mock.patch.object(va, "_player_running", return_value=True), \
             mock.patch.object(va, "_player_main_title", return_value="歌名 - 歌手"), \
             mock.patch.object(va, "_player_is_playing", return_value=False), \
             mock.patch.object(va, "_send_channel_uri", side_effect=fake_send_uri), \
             mock.patch.object(va, "_send_player_key", side_effect=fake_send_key):
            va._channel_routine("网易云音乐", {"query": "爵士"}, self.LIST, token=1)
        self.assertIn(("uri", "网易云音乐"), calls)
        self.assertEqual(calls[-1], ("play", "网易云音乐"))

    def test_routine_pauses_other_audible_player_first(self):
        calls = []

        def fake_send_key(action, app):
            calls.append((action, app))

        with mock.patch.object(va, "_play_token_live", return_value=True), \
             mock.patch.object(va, "_player_running", return_value=True), \
             mock.patch.object(va, "_player_main_title", return_value="歌名 - 歌手"), \
             mock.patch.object(va, "_player_is_playing",
                               side_effect=lambda app, **kw: app == "qq音乐"), \
             mock.patch.object(va, "_send_channel_uri", return_value=True), \
             mock.patch.object(va, "_send_player_key", side_effect=fake_send_key):
            va._channel_routine("网易云音乐", {"query": "爵士"}, self.LIST, token=1)
        self.assertEqual(calls, [("pause", "qq音乐")])


if __name__ == "__main__":
    unittest.main(verbosity=2)
