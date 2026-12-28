# -*- coding: utf-8 -*-
"""回归测试：暂停音乐/回答不压乐/当前歌曲资料查询/启动默认语音唤醒。"""
import inspect
import json
import os
import queue
import re
import threading
import unittest
from types import SimpleNamespace
from unittest import mock

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import daily_lookup
import local_ai
import main as axi_main
import music_mode
import song_lookup
import voice_actions as va


CFG = {"voice_actions": {"enabled": True, "music_app": "qq音乐"},
       "music_dance": {"apps": []}}


class PauseAndRaceTests(unittest.TestCase):
    def _execute(self, phrase):
        with mock.patch.object(va, "_detect_audible_player", return_value="qq音乐"), \
             mock.patch.object(va, "_get_active_player", return_value="qq音乐"), \
             mock.patch.object(va, "_player_is_playing", return_value=True), \
             mock.patch.object(va, "_send_media_key") as send:
            result = va.execute(phrase, CFG)
        return result, send.call_args_list

    def test_pause_music_and_music_pause_both_pause(self):
        for phrase in ("暂停音乐", "音乐暂停", "暂停音乐。", "音樂暫停", "音乐暂停一下", "把音乐暂停"):
            with self.subTest(phrase=phrase):
                result, calls = self._execute(phrase)
                self.assertEqual(result, (True, "暂停音乐"))
                self.assertEqual(calls, [mock.call("pause", "qq音乐")])

    def test_pause_before_delayed_play_cancels_pending_play(self):
        captured = {}

        class FakeTimer:
            def __init__(self, delay, fn):
                self.fn = fn
                self.daemon = False
                captured["fn"] = fn

            def start(self):
                pass

        with mock.patch.object(va, "_player_running", return_value=True), \
             mock.patch.object(va.threading, "Timer", FakeTimer), \
             mock.patch.object(va, "_send_media_key") as send, \
             mock.patch.object(va, "_send_player_key") as send_key, \
             mock.patch.object(va, "_detect_audible_player", return_value="qq音乐"), \
             mock.patch.object(va, "_get_active_player", return_value="qq音乐"):
            self.assertEqual(va.execute("放音乐", CFG), (True, "正在播放音乐"))
            self.assertEqual(va.execute("暂停音乐", CFG), (True, "暂停音乐"))
            self.assertEqual(send.call_args_list, [mock.call("pause", "qq音乐")])
            # 旧的「放音乐」延迟任务到点后必须发现令牌已作废，不能把歌又播起来。
            captured["fn"]()
            self.assertEqual(send_key.call_args_list, [])

    def test_cancelled_token_does_not_send_play(self):
        token = va._new_play_token()
        va._cancel_pending_play()
        with mock.patch.object(va, "_send_player_key") as send_key:
            va._play_routine("qq音乐", token)
        send_key.assert_not_called()


class NoMusicDuckingTests(unittest.TestCase):
    def test_live_run_never_ducks_or_pauses_music(self):
        events = queue.Queue()
        stop = threading.Event()
        said = []
        calls = {"n": 0}

        def fake_capture(*_args, **_kwargs):
            calls["n"] += 1
            if calls["n"] == 1:
                return local_ai.np.zeros(1600, dtype="float32"), 16000
            return None, 16000

        with mock.patch.object(local_ai, "synthesizer", lambda *a, **k: None), \
             mock.patch.object(local_ai, "recognizer", lambda *a, **k: None), \
             mock.patch.object(local_ai, "speak", lambda text, stop, ev: said.append(text)), \
             mock.patch.object(local_ai, "capture", side_effect=fake_capture), \
             mock.patch.object(local_ai, "transcribe", return_value="这首歌是谁唱的？"), \
             mock.patch.object(local_ai, "chat", return_value="好的。"), \
             mock.patch.object(local_ai, "_background_music_playing", return_value=True), \
             mock.patch.object(music_mode, "duck_begin", side_effect=AssertionError("不得压低音乐")), \
             mock.patch.object(music_mode, "duck_end", side_effect=AssertionError("不得恢复压低")), \
             mock.patch.object(local_ai, "_idle_cfg", return_value=(5, "嗯，先待着。")):
            local_ai.live_run("k", "p", "v", 5, stop, events, idle_seconds=0.2, greeting="我在呀")
        self.assertEqual(said, ["我在呀", "好的。"])
        errs = [e for e in list(events.queue) if e[0] == "error"]
        self.assertEqual(errs, [])

    def test_live_run_source_has_no_duck_calls(self):
        source = inspect.getsource(local_ai.live_run)
        self.assertNotIn("_duck_begin", source)
        self.assertNotIn("_duck_end", source)
        self.assertNotIn("duck_begin", source)
        self.assertNotIn("duck_end", source)


class SongLookupTests(unittest.TestCase):
    INFO = {
        "title": "鲜花", "artist": "回春丹乐队", "artists": ["回春丹"], "album": "鲜花",
        "release": {"year": 2023, "month": 9, "day": 30},
        "lyricist": ["刘西蒙"], "composer": ["刘西蒙"],
        "url": "https://music.163.com/song?id=2086327879", "source": "网易云音乐 / QQ音乐",
    }

    def test_parse_window_title(self):
        self.assertEqual(song_lookup._parse_window_title("鲜花 - 回春丹乐队   ", "qq音乐"),
                         {"song": "鲜花", "artist": "回春丹乐队", "player": "qq音乐"})
        self.assertEqual(song_lookup._parse_window_title("静止 - 花儿乐队", "qq音乐")["song"], "静止")
        self.assertIsNone(song_lookup._parse_window_title("QQ音乐", "qq音乐"))
        self.assertIsNone(song_lookup._parse_window_title("网易云音乐", "网易云音乐"))
        best = song_lookup._best_from_titles([("鲜花 - 回春丹乐队", True, 1), ("设置", True, 2)])
        self.assertEqual(best["artist"], "回春丹乐队")

    def test_studio_version_scores_higher_than_live(self):
        studio = song_lookup._score_candidate("鲜花", ["回春丹乐队"], "鲜花", "鲜花", "回春丹乐队")
        live = song_lookup._score_candidate("鲜花 (Live)", ["回春丹乐队"], "乐队的夏天3 第9期",
                                            "鲜花", "回春丹乐队")
        self.assertGreater(studio, live)

    def test_wrong_artist_cover_is_rejected(self):
        cover = song_lookup._score_candidate("晴天", ["Lucky小爱"], "晴天", "晴天", "周杰伦")
        self.assertLess(cover, 0)
        wrong = song_lookup._score_candidate("夜曲", ["提米FM"], "夜曲", "夜曲", "周杰伦")
        self.assertLess(wrong, 0)

    def test_parse_credits(self):
        qq = "[00:00.48]作曲：刘西蒙\n[00:00.98]作词：刘西蒙\n[00:01.48]编曲：回春丹\n\n[00:02.23]我的心"
        self.assertEqual(song_lookup._parse_credits(qq),
                         {"lyricist": ["刘西蒙"], "composer": ["刘西蒙"]})
        ne = "[00:00.00] 作词 : 大张伟\n[00:00.30] 作曲 : 大张伟\n[00:10.00] 歌词"
        self.assertEqual(song_lookup._parse_credits(ne),
                         {"lyricist": ["大张伟"], "composer": ["大张伟"]})
        bilingual = "[00:03.63]词 Lyricist：刘嘉星 Jiaxing Liu\n[00:06.18]曲 Composer：刘嘉星 Jiaxing Liu"
        self.assertEqual(song_lookup._parse_credits(bilingual),
                         {"lyricist": ["刘嘉星"], "composer": ["刘嘉星"]})

    def test_date_and_era(self):
        dt1 = song_lookup._date_from_ts(1696003200)
        self.assertEqual((dt1.year, dt1.month, dt1.day), (2023, 9, 30))
        dt2 = song_lookup._date_from_ts(916588800)
        self.assertEqual((dt2.year, dt2.month, dt2.day), (1999, 1, 18))
        self.assertEqual(song_lookup._era_text(2023), "2020年代")
        self.assertEqual(song_lookup._era_text(1999), "90年代")

    def test_format_answer_two_sentences_with_all_fields(self):
        answer = song_lookup.format_answer(self.INFO, "zh")
        self.assertIn("回春丹乐队", answer)
        self.assertIn("刘西蒙", answer)
        self.assertIn("2023年9月30日", answer)
        self.assertIn("2020年代", answer)
        self.assertIn("乐队", answer)
        self.assertEqual(len(re.findall(r"[。！？]", answer)), 2)
        self.assertEqual(len(re.findall(r"[.!?]", song_lookup.format_answer(self.INFO, "en"))), 2)

    def test_song_queries_recognized(self):
        for q in ("这首是谁唱的？", "这首歌是谁写的？", "這首歌是誰寫的？", "这首歌是什么年代的？",
                  "这是哪个乐队唱的？", "这是哪个乐团唱的？", "什么时候出的片？",
                  "哪年的歌？", "谁写的？", "这首歌哪一年发行的？"):
            with self.subTest(q=q):
                self.assertTrue(song_lookup.is_song_query(q))
        for q in ("放音乐", "暂停音乐", "打开计算器", "今天天气怎么样", "帮我写一封邮件"):
            with self.subTest(q=q):
                self.assertFalse(song_lookup.is_song_query(q))

    def test_lookup_song_merges_qq_metadata_offline(self):
        qq = [{"mid": "m1", "name": "鲜花", "artists": ["回春丹乐队"], "album": "鲜花",
               "pubtime": 1696003200, "score": 15}]
        with mock.patch.object(song_lookup, "_qq_search", return_value=qq), \
             mock.patch.object(song_lookup, "_qq_lyric",
                               return_value="[00:00.48]作曲：刘西蒙\n[00:00.98]作词：刘西蒙"), \
             mock.patch.object(song_lookup, "_netease_search", return_value=[]):
            info = song_lookup.lookup_song("鲜花", "回春丹乐队")
        self.assertEqual(info["artist"], "回春丹乐队")
        self.assertEqual(info["release"], {"year": 2023, "month": 9, "day": 30})
        self.assertEqual(info["lyricist"], ["刘西蒙"])
        self.assertEqual(info["composer"], ["刘西蒙"])

    def test_chat_returns_two_sentence_song_info_without_llm(self):
        sources = {"clear": 0, "hits": []}

        def cb(hits):
            sources["hits"] = list(hits)

        def clear():
            sources["clear"] += 1

        settings = {"enabled": True, "sources_callback": cb, "sources_clear": clear}
        with mock.patch.object(song_lookup, "current_song",
                               return_value={"title": "鲜花", "artist": "回春丹乐队", "player": "qq音乐"}), \
             mock.patch.object(song_lookup, "lookup_song", return_value=dict(self.INFO)), \
             mock.patch.object(local_ai, "request", side_effect=AssertionError("不应调用大模型")):
            answer = local_ai.chat([], "这首歌是谁写的？", model="qwen3.5:4b",
                                   lookup_settings=settings, language="zh", language_locale="zh_CN")
        self.assertEqual(answer, "这首《鲜花》是回春丹乐队唱的。由刘西蒙作词作曲，在2023年9月30日发行，是2020年代的歌。")
        self.assertEqual(len(re.findall(r"[。！？]", answer)), 2)
        self.assertEqual(sources["clear"], 1)
        self.assertEqual(len(sources["hits"]), 1)
        self.assertEqual(sources["hits"][0].url, self.INFO["url"])

    def test_no_song_playing_is_reported_truthfully(self):
        with mock.patch.object(song_lookup, "current_song", return_value=None):
            answer = daily_lookup.reply("这首歌是谁唱的？", settings={})
        self.assertIn("没认出正在播放哪首歌", answer)
        with mock.patch.object(song_lookup, "current_song", return_value=None):
            answer_en = daily_lookup.reply("who sings this song?", settings={}, language="en")
        self.assertIn("can't tell which song", answer_en)


class StartupWakeTests(unittest.TestCase):
    def test_force_startup_wake(self):
        cfg = {"local_wake": {"enabled": False}}
        self.assertTrue(axi_main._force_startup_voice_wake(cfg))
        self.assertTrue(cfg["local_wake"]["enabled"])
        self.assertFalse(axi_main._force_startup_voice_wake(cfg))
        self.assertTrue(axi_main._force_startup_voice_wake({}))

    def test_main_forces_wake_and_saves(self):
        source = inspect.getsource(axi_main.main)
        self.assertIn("_force_startup_voice_wake(cfg)", source)
        self.assertIn("save_config(cfg)", source)

    def test_dismiss_keeps_wake_setting_and_restore_reenables(self):
        class Tray:
            def __init__(self):
                self.tips = []

            def setToolTip(self, text):
                self.tips.append(text)

            def setContextMenu(self, *_a):
                pass

            def showMessage(self, *_a):
                pass

        class Gate:
            def reset(self):
                pass

        class Voice:
            def cancel(self):
                pass

        class LW:
            def __init__(self):
                self.events = queue.Queue()
                self.thread = None
                self.started = 0

            def pause(self):
                pass

            def start(self):
                self.started += 1

        fake = SimpleNamespace(
            cfg={"local_wake": {"enabled": True}}, tray=Tray(), _hidden_to_tray=False,
            _local_wake_failed=False, _local_wake_retry_at=0.0, _queued_wake=False,
            _wake_gate=Gate(), _voice_session=Voice(), _local_wake=LW(), _voice_status="",
            _voice_caption_cancelled=False, _alarms=SimpleNamespace(ringing=False),
            _queued_eating=False, hide=lambda: None, show=lambda: None, raise_=lambda: None,
            activateWindow=lambda: None, _tray_menu=lambda: None)
        fake._tick_local_wake = lambda: axi_main.PetWindow._tick_local_wake(fake)
        with mock.patch.object(axi_main, "save_config") as save:
            axi_main.PetWindow._dismiss_to_background(fake, "退下")
        self.assertTrue(fake._hidden_to_tray)
        self.assertTrue(fake.cfg["local_wake"]["enabled"])
        save.assert_not_called()
        # 隐藏期间不启动监听
        axi_main.PetWindow._tick_local_wake(fake)
        self.assertEqual(fake._local_wake.started, 0)
        # 从托盘唤回：开启语音唤醒并立刻启动监听
        fake._voice_session = None
        with mock.patch.object(axi_main, "save_config") as save:
            axi_main.PetWindow._restore_from_tray(fake)
        self.assertFalse(fake._hidden_to_tray)
        self.assertTrue(fake.cfg["local_wake"]["enabled"])
        self.assertEqual(fake._local_wake.started, 1)
        save.assert_called_once()

    def test_live_config_wake_enabled(self):
        with open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "config.json"),
                  encoding="utf-8") as fh:
            cfg = json.load(fh)
        self.assertTrue(cfg["local_wake"]["enabled"])


if __name__ == "__main__":
    unittest.main(verbosity=2)