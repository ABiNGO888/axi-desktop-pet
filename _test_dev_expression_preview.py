# -*- coding: utf-8 -*-
"""開發者模式・右鍵表情檢查（選後循環播放 3 次、鍵盤滑鼠不打斷）測試。

1. 純時間軸：catalog / start_state / phase_at / loonbao_frame / axi_frame。
2. 表達式解析器：_dev_expr_neutral 在間隔幀強制回中性臉（不被殘留 cue 蓋掉）。
3. 真實 PetWindow（offscreen）：菜單結構、龍寶預設＋暈頭/打瞌睡/甦醒的屬性套用、
   三次循環與自動收尾、預覽中鍵盤/滑鼠輸入（frame/脈衝/左鍵按下/full tick）不打斷、
   阿蜥眼型情緒、關閉開發者模式自動停止、渲染冒煙。
"""
import json
import math
import os
import sys
import time
import unittest
from unittest.mock import patch

ROOT = os.path.dirname(os.path.abspath(__file__))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

import dev_expression_preview as dv
import loonbao_expression as lbe
import loonbao_ip as LI


class _ExprPet:
    """resolve_expression 只需要少量屬性。"""
    def __init__(self, **kw):
        self.loonbao_expr = None
        self._dev_expr_neutral = False
        self.sign_state = 'hidden'
        self._voice_status = ''
        self._loon_action = None
        self._loon_action_until = 0.0
        self._loon_spoken_text = ''
        self._loon_spoken_at = 0.0
        self._loon_heard_text = ''
        self._loon_heard_at = 0.0
        self._notice = ''
        self._notice_until = 0.0
        self._alarms = None
        self._task_event = None
        self._wake_gate = None
        self._reply_text = ''
        self._active_music_until = 0.0
        self.eye_blink_until = 0.0
        self.__dict__.update(kw)


class PureTimelineTests(unittest.TestCase):
    def test_catalog_loonbao_covers_all_presets_plus_specials(self):
        cat = dv.catalog('loonbao')
        keys = [c['key'] for c in cat]
        for k in lbe.EXPR_PRESETS:
            self.assertIn(k, keys)
        self.assertEqual(keys[-3:], ['dizzy', 'doze', 'wake'])
        self.assertEqual(len(keys), len(lbe.EXPR_PRESETS) + 3)
        labels = [c['label'] for c in cat]
        self.assertEqual(len(labels), len(set(labels)))
        for c in cat:
            self.assertGreater(c['show'], 0.2)
            self.assertGreater(c['gap'], 0.05)
        by = {c['key']: c for c in cat}
        self.assertEqual(by['dizzy']['show'], LI._DIZZY_HOLD_SEC)
        self.assertEqual(by['doze']['show'], dv.DOZE_NODS * LI._DOZE_NOD_PERIOD)
        self.assertEqual(by['doze']['nods'], 2)
        self.assertEqual(by['wake']['show'], LI._WAKE_TOTAL_S)
        # 大小寫 / 未知 IP
        self.assertEqual([c['key'] for c in dv.catalog('LoonBao')], keys)
        self.assertEqual(dv.catalog('stallion'), [])
        self.assertEqual(dv.catalog(None), [])

    def test_catalog_axi(self):
        cat = dv.catalog('axi')
        self.assertEqual([c['key'] for c in cat], ['normal', 'happy', 'angry', 'focus', 'lid', 'doze'])
        by = {c['key']: c for c in cat}
        self.assertEqual(by['happy']['eye_mode'], 'happy')
        self.assertEqual(by['happy']['mood'], 'happy')
        self.assertEqual(by['angry']['mood'], 'angry')
        self.assertTrue(by['doze']['dozing'])
        self.assertFalse(by['normal']['dozing'])

    def test_start_state_and_three_loops(self):
        st = dv.start_state('loonbao', 'happy', 100.0)
        self.assertIsNotNone(st)
        self.assertEqual(st['loops'], 3)
        show, gap = dv.PRESET_SHOW_S, dv.PRESET_GAP_S
        cyc = show + gap
        self.assertAlmostEqual(st['cycle'], cyc)
        self.assertAlmostEqual(st['total'], 3 * cyc)
        self.assertIsNone(dv.start_state('loonbao', 'no-such-expr', 0.0))
        self.assertIsNone(dv.start_state('stallion', 'happy', 0.0))
        p = dv.phase_at(st, 100.0)
        self.assertEqual((p['done'], p['loop'], p['showing']), (False, 0, True))
        p = dv.phase_at(st, 100.0 + show + 0.01)
        self.assertEqual((p['loop'], p['showing']), (0, False))
        p = dv.phase_at(st, 100.0 + cyc + 0.2)
        self.assertEqual((p['loop'], p['showing']), (1, True))
        self.assertAlmostEqual(p['t'], 0.2)
        p = dv.phase_at(st, 100.0 + 2 * cyc + 0.4)
        self.assertEqual((p['loop'], p['showing']), (2, True))
        p = dv.phase_at(st, 100.0 + 2 * cyc + show + 0.1)
        self.assertEqual((p['loop'], p['showing']), (2, False))
        p = dv.phase_at(st, 100.0 + 3 * cyc)
        self.assertTrue(p['done'])
        p = dv.phase_at(st, 100.0 + 9 * cyc)
        self.assertTrue(p['done'])
        # elapsed before t0 is clamped to 0
        p = dv.phase_at(st, 99.0)
        self.assertEqual((p['done'], p['loop'], p['showing'], p['t']), (False, 0, True, 0.0))

    def test_loonbao_frame_preset(self):
        st = dv.start_state('loonbao', 'happy', 0.0)
        fr = dv.loonbao_frame(st, True, 0.2, True, 0.2)
        self.assertEqual(fr['expr'], 'happy')
        self.assertFalse(fr['neutral'])
        self.assertFalse(fr['force_dizzy'] or fr['dozing'] or fr['wake_restart'])
        fr = dv.loonbao_frame(st, False, dv.PRESET_SHOW_S + 0.05, False, 0.0)
        self.assertIsNone(fr['expr'])
        self.assertTrue(fr['neutral'])

    def test_loonbao_frame_dizzy_doze_wake(self):
        r, spin, hold, turns = LI._DIZZY_RAISE_SEC, LI._DIZZY_SPIN_SEC, LI._DIZZY_HOLD_SEC, LI._DIZZY_TURNS
        st = dv.start_state('loonbao', 'dizzy', 0.0)
        fr = dv.loonbao_frame(st, True, 0.0, True, 0.0)
        self.assertTrue(fr['force_dizzy'])
        self.assertAlmostEqual(fr['raise'], 0.0)
        self.assertAlmostEqual(fr['phase'], 0.0)
        fr = dv.loonbao_frame(st, True, r * 0.5, False, 0.0)
        self.assertTrue(0.0 < fr['raise'] < 1.0)
        fr = dv.loonbao_frame(st, True, r, False, 0.0)
        self.assertAlmostEqual(fr['raise'], 1.0)
        fr = dv.loonbao_frame(st, True, r + spin * 0.25, False, 0.0)
        self.assertAlmostEqual(fr['raise'], 1.0)
        self.assertAlmostEqual(fr['phase'], 0.25 * 2.0 * math.pi * turns, places=6)
        fr = dv.loonbao_frame(st, True, r + spin + (hold - r - spin) * 0.5, False, 0.0)
        self.assertTrue(0.0 < fr['raise'] < 1.0)
        self.assertAlmostEqual(fr['phase'], 2.0 * math.pi * turns, places=6)
        fr = dv.loonbao_frame(st, False, 0.05, False, 0.0)
        self.assertFalse(fr['force_dizzy'])

        st = dv.start_state('loonbao', 'doze', 0.0)
        fr = dv.loonbao_frame(st, True, 0.1, True, 0.0)
        self.assertTrue(fr['dozing'])
        self.assertEqual(fr['nods'], 2)
        fr = dv.loonbao_frame(st, False, 0.1, False, 0.0)
        self.assertFalse(fr['dozing'])

        st = dv.start_state('loonbao', 'wake', 0.0)
        fr = dv.loonbao_frame(st, True, 0.0, True, 0.0)
        self.assertTrue(fr['wake_restart'])
        fr = dv.loonbao_frame(st, True, 0.5, False, 0.0)
        self.assertFalse(fr['wake_restart'])
        fr = dv.loonbao_frame(st, False, 0.1, False, 0.0)
        self.assertFalse(fr['wake_restart'])

    def test_axi_frame(self):
        st = dv.start_state('axi', 'happy', 0.0)
        self.assertEqual(dv.axi_frame(st, True), {'eye_mode': 'happy', 'mood': 'happy', 'dozing': False})
        self.assertEqual(dv.axi_frame(st, False), {'eye_mode': 'normal', 'mood': None, 'dozing': False})
        st = dv.start_state('axi', 'doze', 0.0)
        self.assertEqual(dv.axi_frame(st, True), {'eye_mode': 'doze', 'mood': None, 'dozing': True})

    def test_expression_resolver_neutral_gap_hook(self):
        now = 1000.0
        pet = _ExprPet(_voice_status='正在聆听…', _dev_expr_neutral=True)
        ex = lbe.resolve_expression(pet, now, dozing=False, sleep_deep=0.0,
                                    speaking=0.0, music=0.0, dizzy=False)
        self.assertEqual(ex['eyes'], 'eyes_open')
        self.assertEqual(ex['mouth'], 'mouth_neutral')
        self.assertEqual(ex['scene'], 'idle')
        self.assertEqual(ex['mood'], 'neutral')
        self.assertIsNone(ex['fx'])
        self.assertEqual(float(ex['fx_power']), 0.0)
        # 沒有 neutral 時同一 cue 照常播放（不影響正常行為）
        pet2 = _ExprPet(_voice_status='正在聆听…')
        ex2 = lbe.resolve_expression(pet2, now, dozing=False, sleep_deep=0.0,
                                     speaking=0.0, music=0.0, dizzy=False)
        self.assertEqual(ex2['scene'], 'listening')
        # 預覽中的預設表情仍走 override
        pet3 = _ExprPet(loonbao_expr='angry', _voice_status='正在聆听…')
        ex3 = lbe.resolve_expression(pet3, now, dozing=False, sleep_deep=0.0,
                                     speaking=0.0, music=0.0, dizzy=False)
        self.assertEqual((ex3['eyes'], ex3['mouth'], ex3['scene']), ('eyes_angry', 'mouth_pout', 'override'))


class WindowIntegrationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
        import main as M
        cls.M = M
        cls._save_patch = patch.object(M, 'save_config', lambda cfg: None)
        cls._save_patch.start()
        cfg = json.loads(json.dumps(M.load_config()))
        cfg['auto_follow'] = False
        cfg['debug'] = False
        cfg.setdefault('dev_mode', {})['enabled'] = True
        cls.w = M.PetWindow(cfg)
        from PySide6.QtCore import QTimer
        for tm in cls.w.findChildren(QTimer):
            tm.stop()
        cls.w.register_character('loonbao', '龍寶', M.render_loonbao)
        cls.w._shift.current = 'loonbao'
        cls.w._shift.start = None

    @classmethod
    def tearDownClass(cls):
        cls._save_patch.stop()
        try:
            cls.w.close()
        except Exception:
            pass

    def setUp(self):
        w = self.w
        if getattr(w, '_dev_preview', None) is not None:
            w._dev_preview_stop()
        w._shift.current = 'loonbao'
        w.cfg.setdefault('dev_mode', {})['enabled'] = True
        w._dev_preview_cleanup()

    def _advance_to(self, st, elapsed):
        st['t0'] = time.monotonic() - float(elapsed)
        self.w._tick_dev_preview()

    # -- 1) 菜單 -----------------------------------------------------------
    def test_menu_dev_mode_and_expression_submenu(self):
        M, w = self.M, self.w
        menu = w._common_menu(w)
        dev = next((a for a in menu.actions() if a.text() == '開發者模式'), None)
        self.assertIsNotNone(dev, 'menu must contain 開發者模式 submenu')
        dm = dev.menu()
        texts = [a.text() for a in dm.actions() if a.text()]
        self.assertIn('啟用開發者模式（右鍵表情檢查）', texts)
        self.assertIn('表情檢查（選後循環播放 3 次）', texts)
        toggle = next(a for a in dm.actions() if a.text() == '啟用開發者模式（右鍵表情檢查）')
        self.assertTrue(toggle.isCheckable())
        self.assertTrue(toggle.isChecked())
        sub = next(a for a in dm.actions() if a.text() == '表情檢查（選後循環播放 3 次）').menu()
        sub_texts = [a.text() for a in sub.actions() if a.text()]
        cat = dv.catalog('loonbao')
        for it in cat:
            self.assertIn(it['label'], sub_texts)
        self.assertEqual(sub_texts[0], cat[0]['label'])
        self.assertIn('停止預覽', sub_texts)
        self.assertTrue(any('不會打斷' in t for t in sub_texts))
        # 關閉開發者模式 → 菜單只剩開關，不列出表情
        w.cfg['dev_mode']['enabled'] = False
        menu2 = w._common_menu(w)
        dev2 = next(a for a in menu2.actions() if a.text() == '開發者模式').menu()
        texts2 = [a.text() for a in dev2.actions() if a.text()]
        self.assertNotIn('表情檢查（選後循環播放 3 次）', texts2)
        self.assertFalse(next(a for a in dev2.actions() if a.text().startswith('啟用開發者模式')).isChecked())
        w.cfg['dev_mode']['enabled'] = True
        # 開發者模式未開時 _dev_preview_start 不動作
        w.cfg['dev_mode']['enabled'] = False
        w._dev_preview_start('happy')
        self.assertIsNone(w._dev_preview)
        w.cfg['dev_mode']['enabled'] = True

    # -- 2) 龍寶預設表情：3 次循環 + 自動收尾 --------------------------------
    def test_loonbao_preset_loops_three_times_then_stops(self):
        w = self.w
        w._dev_preview_start('happy')
        st = w._dev_preview
        self.assertIsNotNone(st)
        self.assertEqual(st['loops'], 3)
        self.assertEqual(st['key'], 'happy')
        self.assertEqual(w.loonbao_expr, 'happy')
        self.assertFalse(w._dev_expr_neutral)
        show, cyc = dv.PRESET_SHOW_S, st['cycle']
        # 第 1 次間隔：中性臉
        self._advance_to(st, show + 0.05)
        self.assertIsNone(w.loonbao_expr)
        self.assertTrue(w._dev_expr_neutral)
        # 第 2 次顯示
        self._advance_to(st, cyc + 0.2)
        self.assertEqual(st['_last_show_loop'], 1)
        self.assertEqual(w.loonbao_expr, 'happy')
        self.assertFalse(w._dev_expr_neutral)
        # 第 2 次間隔
        self._advance_to(st, cyc + show + 0.05)
        self.assertIsNone(w.loonbao_expr)
        self.assertTrue(w._dev_expr_neutral)
        # 第 3 次顯示
        self._advance_to(st, 2 * cyc + 0.2)
        self.assertEqual(st['_last_show_loop'], 2)
        self.assertEqual(w.loonbao_expr, 'happy')
        # 第 3 次間隔（仍在預覽內）
        self._advance_to(st, 2 * cyc + show + 0.05)
        self.assertIsNone(w.loonbao_expr)
        self.assertTrue(w._dev_expr_neutral)
        self.assertIs(w._dev_preview, st)
        # 第三次循環結束 → 自動停止並還原
        self._advance_to(st, 3 * cyc + 0.05)
        self.assertIsNone(w._dev_preview)
        self.assertIsNone(w.loonbao_expr)
        self.assertFalse(w._dev_expr_neutral)
        self.assertEqual(w.current, 'idle')

    # -- 3) 暈頭 / 打瞌睡 / 甦醒 ------------------------------------------
    def test_loonbao_special_previews(self):
        w = self.w
        # dizzy
        w._dev_preview_start('dizzy')
        st = w._dev_preview
        self.assertTrue(w._loonbao_force_dizzy)
        self.assertLess(w._loonbao_force_dizzy_raise, 0.05)
        self._advance_to(st, LI._DIZZY_RAISE_SEC + LI._DIZZY_SPIN_SEC * 0.25)
        self.assertAlmostEqual(w._loonbao_force_dizzy_raise, 1.0, places=3)
        self.assertAlmostEqual(w._loonbao_force_dizzy_phase, math.pi, places=2)
        self.assertTrue(w._loonbao_force_dizzy)
        self._advance_to(st, LI._DIZZY_HOLD_SEC + 0.1)     # 間隔
        self.assertFalse(w._loonbao_force_dizzy)
        self._advance_to(st, st['cycle'] + LI._DIZZY_RAISE_SEC + 0.01)  # 第 2 次舉手
        self.assertTrue(w._loonbao_force_dizzy)

        # doze
        w._dev_preview_start('doze')
        st = w._dev_preview
        self.assertTrue(w.dozing)
        self.assertEqual(w._loonbao_sleep_state.get('nods'), 2)
        t0_first = w._loonbao_sleep_state.get('t0')
        state_first = w._loonbao_sleep_state
        self.assertIsNotNone(t0_first)
        self._advance_to(st, 4.0)                           # 同一次顯示中：不能重設睡眠計時
        self.assertTrue(w.dozing)
        self.assertIs(w._loonbao_sleep_state, state_first)
        self.assertEqual(w._loonbao_sleep_state.get('t0'), t0_first)
        self._advance_to(st, st['show'] + 0.1)              # 間隔 → 醒來（甦醒由渲染端接手）
        self.assertFalse(w.dozing)
        self._advance_to(st, st['cycle'] + 0.05)            # 第 2 次顯示：重新開始睡眠計時（新狀態）
        self.assertTrue(w.dozing)
        self.assertEqual(w._loonbao_sleep_state.get('nods'), 2)
        self.assertIsNot(w._loonbao_sleep_state, state_first)
        self.assertGreaterEqual(w._loonbao_sleep_state.get('t0'), t0_first)

        # wake
        w._dev_preview_start('wake')
        st = w._dev_preview
        wt0 = w._loonbao_wake_state.get('t0')
        wake_first = w._loonbao_wake_state
        self.assertIsNotNone(wt0)
        w._tick_dev_preview()                               # 同一次顯示：不重啟
        self.assertIs(w._loonbao_wake_state, wake_first)
        self.assertEqual(w._loonbao_wake_state.get('t0'), wt0)
        self._advance_to(st, st['cycle'] + 0.02)            # 第 2 次顯示：重新觸發甦醒動畫
        self.assertIsNot(w._loonbao_wake_state, wake_first)
        self.assertGreaterEqual(w._loonbao_wake_state.get('t0'), wt0)
        # 結束後狀態清乾淨
        self._advance_to(st, st['total'] + 0.01)
        self.assertIsNone(w._dev_preview)
        self.assertIsNone(w._loonbao_wake_state.get('t0'))
        self.assertFalse(w._loonbao_force_dizzy)
        self.assertFalse(w.dozing)
        self.assertEqual(w._loonbao_sleep_state, {})

    # -- 4) 鍵盤滑鼠不打斷 -------------------------------------------------
    def test_keyboard_mouse_do_not_interrupt_preview(self):
        from PySide6.QtCore import QEvent, QPointF, Qt
        from PySide6.QtGui import QMouseEvent
        w = self.w
        w._dev_preview_start('surprised')
        st = w._dev_preview
        self.assertEqual(w.loonbao_expr, 'surprised')

        class FakeMon:
            def __init__(self):
                self.served = 0
            def frame(self):
                self.served += 1
                return {'keys': ['KeyA', 'KeyB'], 'buttons': ['MouseLeft'],
                        'cursor': {'x': 120, 'y': 80}, 'pulses': [
                            {'id': 201, 'code': 'KeyA', 'atMs': 1e12},
                            {'id': 202, 'code': 'MouseLeft', 'atMs': 1e12}]}
        old_mon, old_follow = w.monitor, w.auto_follow
        fm = FakeMon()
        w.monitor = fm
        w.auto_follow = True
        w.last_pulse_id = 10
        w.tiles = [{'x': 0}]
        try:
            w._poll_state()
            self.assertEqual(w.last_pulse_id, 202)        # 脈衝被消耗，結束後不會補彈字母方塊
            self.assertEqual(w.tiles, [{'x': 0}])          # 預覽中不新增/不清現有(此處由 _tick 不處理)
            self.assertIsNone(w.frame_data)                # 輸入幀不進渲染（滑鼠道具不跟著按壓）
            self.assertEqual(w.current, 'idle')
            self.assertFalse(w._typing_active)
            self.assertFalse(w._mouse_active)
            self.assertEqual(w._type_targets, {})
            self.assertEqual(w.hand_press, {'left': 0.0, 'right': 0.0})
            self.assertIs(w._dev_preview, st)
            self.assertEqual(w.loonbao_expr, 'surprised')

            # 左鍵點擊（原本會戳頭／點鍵盤區觸發舉牌／重置待機）：預覽中只允許拖動
            ev = QMouseEvent(QEvent.Type.MouseButtonPress, QPointF(10.0, 10.0),
                             QPointF(10.0, 10.0), Qt.LeftButton, Qt.LeftButton, Qt.NoModifier)
            w._head_press = None
            w.drag_pos = None
            w.mousePressEvent(ev)
            self.assertIsNone(w._head_press)
            self.assertIsNotNone(w.drag_pos)
            self.assertIs(w._dev_preview, st)
            self.assertEqual(st['key'], 'surprised')
            self.assertEqual(w.sign_state, 'hidden')
            w.drag_pos = None

            # 走一次完整 _tick（fx_timer 的真实入口）：只推進預覽，不跑輸入/語音/待機
            w._tick()
            self.assertIs(w._dev_preview, st)
            self.assertEqual(w.loonbao_expr, 'surprised')
            self.assertEqual(w.tiles, [{'x': 0}])
        finally:
            w.monitor = old_mon
            w.auto_follow = old_follow
            w.tiles = []

        # 預覽正常收尾後才恢復
        self._advance_to(st, st['total'] + 0.01)
        self.assertIsNone(w._dev_preview)

    # -- 5) 阿蜥眼型情緒 + 關閉開發者模式自動停 ------------------------------
    def test_axi_preview_and_toggle_off_stops(self):
        w = self.w
        w._shift.current = 'axi'
        w._dev_preview_start('happy')
        self.assertIsNotNone(w._dev_preview)
        st = w._dev_preview
        self.assertEqual(w.eye_mode, 'happy')
        self.assertEqual(w.mood, 'happy')
        self.assertGreater(w.mood_until, time.time())
        self._advance_to(st, dv.PRESET_SHOW_S + 0.1)       # 間隔
        self.assertEqual(w.eye_mode, 'normal')
        self.assertIsNone(w.mood)
        self.assertEqual(w.mood_until, 0.0)
        w._dev_preview_start('doze')
        self.assertEqual(w.eye_mode, 'doze')
        self.assertTrue(w.dozing)
        self.assertIsNotNone(w.doze_start)
        self.assertGreater(w.body_bob, -1.0)
        w._dev_preview_start('angry')
        self.assertEqual(w.eye_mode, 'angry')
        self.assertEqual(w.mood, 'angry')
        # 關閉開發者模式 → 立刻停止預覽並還原
        w._toggle_dev_mode(False)
        self.assertIsNone(w._dev_preview)
        self.assertFalse(w.cfg['dev_mode']['enabled'])
        self.assertIsNone(w.mood)
        self.assertEqual(w.eye_mode, 'normal')
        self.assertFalse(w.dozing)
        w.cfg['dev_mode']['enabled'] = True
        w._shift.current = 'loonbao'

    # -- 6) 渲染冒煙：預覽幀真的能畫出來 -------------------------------------
    def test_preview_render_smoke(self):
        from PySide6.QtCore import Qt
        from PySide6.QtGui import QPixmap, QPainter, QImage

        def alpha_count(w):
            pm = QPixmap(w.size())
            pm.fill(Qt.transparent)
            p = QPainter(pm)
            self.M.render_loonbao(w, p)
            p.end()
            img = pm.toImage().convertToFormat(QImage.Format_RGBA8888)
            if img.isNull():
                return 0
            ptr = img.constBits()
            b = bytes(ptr)
            a = b[3::4]
            return sum(1 for v in a if v > 40)

        w = self.w
        w._dev_preview_start('angry')
        st = w._dev_preview
        n_expr = alpha_count(w)
        self.assertGreater(n_expr, 2000, 'preview expression frame rendered nothing')
        self._advance_to(st, dv.PRESET_SHOW_S + 0.05)       # 間隔中性臉
        self.assertIsNone(w.loonbao_expr)
        n_gap = alpha_count(w)
        self.assertGreater(n_gap, 2000, 'neutral gap frame rendered nothing')
        w._dev_preview_stop()


if __name__ == '__main__':
    unittest.main(verbosity=2)
