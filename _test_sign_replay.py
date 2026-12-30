# -*- coding: utf-8 -*-
"""Shared voice sign recall: "刚才举牌是什么 / 刚才提醒我什么" replays last board."""
import ast
import re
import unittest
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parent
SRC = (ROOT / 'main.py').read_text(encoding='utf-8')
CLS = next(n for n in ast.parse(SRC).body if isinstance(n, ast.ClassDef) and n.name == 'PetWindow')
METHODS = {n.name: n for n in CLS.body if isinstance(n, ast.FunctionDef)}
ATTRS = {}
for n in CLS.body:
    if isinstance(n, ast.Assign) and len(n.targets) == 1 and isinstance(n.targets[0], ast.Name):
        if n.targets[0].id.startswith(('_SIGN_RECALL', '_CANCEL_', '_NOT_ALARM')):
            ATTRS[n.targets[0].id] = n
import sign_animation as sr
NAMES = ['_remember_sign', '_replay_last_sign', '_is_sign_recall', '_voice_intent',
         '_tick_sign', '_ack_task', '_interrupt_sign_for_voice']
clock = [100.0]
ns = {
    're': re,
    'time': SimpleNamespace(monotonic=lambda: clock[0]),
    'sign_animation': sr,
}
exec(compile(ast.Module(body=list(ATTRS.values()) + [METHODS[n] for n in NAMES],
                        type_ignores=[]), 'main.py', 'exec'), ns)


class Pet:
    _SIGN_RECALL = ns['_SIGN_RECALL']
    _SIGN_RECALL_NEG = ns['_SIGN_RECALL_NEG']
    _CANCEL_YES = ns['_CANCEL_YES']
    _CANCEL_NO = ns['_CANCEL_NO']
    _CANCEL_SUBJECT = ns['_CANCEL_SUBJECT']
    _NOT_ALARM = ns['_NOT_ALARM']

    def _alarm_enabled(self):
        return bool(self.cfg.get('alarm_clock', {}).get('enabled', False))

    def __init__(self):
        self._sign_texture = True
        self._sign_cycle = sr.SignCycle(rise=.85, hold=7.0, fall=.85)
        self.sign_state = 'hidden'
        self.sign_t = 0.0
        self._task_active = False
        self._task_paths = []
        self._task_event = None
        self._task_text = ''
        self._task_head = None
        self._task_sub = None
        self._task_frames = {}
        self._task_pixmap = None
        self._task_index = -1
        self._task_hold_at = None
        self._task_spoken = set()
        self._task_poll_at = 9999.0
        self._last_sign = None
        self.cfg = {'alarm_clock': {'enabled': False},
                    'agent_notifications': {'voice': False, 'hold_seconds': 0}}
        self._alarm_cancel_pending = None
        self._queued_wake = False
        self._ai_open = False
        self.drag_pos = None
        self._shift = SimpleNamespace(start=None)
        self._delete_pose = None
        self._chat_focus = lambda: False
        self.update = lambda: None
        self._alarm_voice = False
        self._alarm_close_hit = False
        self._alarms = SimpleNamespace(ringing=False, pending=lambda: [],
                                       _due=lambda now: None)


for _n in NAMES:
    setattr(Pet, _n, ns[_n])


class SignReplayTests(unittest.TestCase):
    def setUp(self):
        clock[0] = 100.0

    def test_task_board_replays_and_reports_content(self):
        p = Pet()
        p._remember_sign('task', '重做龙宝骨骼动画', '豆包工作', '')
        clock[0] = 101.0
        reply = p._voice_intent('刚才举牌是什么？')
        self.assertIn('豆包工作', reply)
        self.assertIn('重做龙宝骨骼动画', reply)
        self.assertTrue(p._task_active)
        self.assertEqual(p._task_text, '重做龙宝骨骼动画')
        self.assertEqual(p._task_head, '豆包工作')
        self.assertEqual(p._task_paths, [])
        self.assertTrue(p._task_event.get('replay'))
        self.assertEqual(p.sign_state, 'rise')
        self.assertIsNotNone(p._sign_cycle.start)

    def test_alarm_board_repeats_reminder_label(self):
        p = Pet()
        p._remember_sign('alarm', '⏰ 收衣服', None, '用鼠標點我一下', '收衣服')
        reply = p._voice_intent('刚才提醒我什么')
        self.assertEqual(reply, '刚才提醒你的是：收衣服。')
        self.assertTrue(p._task_active)
        self.assertEqual(p._task_text, '⏰ 收衣服')
        self.assertEqual(p._task_event['kind'], 'alarm')

    def test_repeat_variants_and_no_false_trigger(self):
        p = Pet()
        p._remember_sign('task', '整理报告', '', '')
        for phrase in ('再说一遍刚才的提醒', '再举一次牌子', '重复上一次举牌', '刚才举的牌子写的是什么',
                       '你刚才举什么牌子?', '你刚才举什么牌？', '刚才举啥牌子'):
            clock[0] += 1.0
            p._sign_cycle.interrupt(); p._task_active = False
            reply = p._voice_intent(phrase)
            self.assertTrue(reply and '整理报告' in reply, phrase)
            self.assertEqual(p._task_text, '整理报告', phrase)
        # "我刚才设的提醒是什么" asks about a configured alarm, not board recall.
        self.assertIsNone(p._voice_intent('我刚才设的提醒是什么'))

    def test_no_previous_sign_says_so(self):
        p = Pet()
        reply = p._voice_intent('刚才举牌是什么')
        self.assertIn('没有举过牌', reply)
        self.assertFalse(p._task_active)

    def test_replay_auto_lowers_after_hold_without_touching_real_queue(self):
        p = Pet()
        p._remember_sign('task', '整理报告', '豆包工作', '')
        clock[0] = 100.0
        p._voice_intent('刚才举牌是什么')
        p._task_poll_at = 9999.0
        clock[0] = 100.9
        p._tick_sign(clock[0])
        self.assertEqual(p.sign_state, 'hold')
        self.assertEqual(p._task_hold_at, 100.9)
        clock[0] = 107.0
        p._tick_sign(clock[0])
        self.assertIsNotNone(p._sign_cycle.released)
        self.assertIn(p.sign_state, ('hold', 'fall'))
        clock[0] = 108.0
        p._tick_sign(clock[0])
        self.assertEqual(p.sign_state, 'hidden')
        self.assertFalse(p._task_active)
        self.assertEqual(p._task_paths, [])

    def test_recall_is_ip_agnostic_shared_core(self):
        for name in NAMES:
            src = ast.unparse(METHODS[name]).lower()
            for token in ('_loonbao', '_draw_loonbao', '_axi', 'axi_ip'):
                self.assertNotIn(token, src, name)

    def test_remember_reflects_latest_board(self):
        p = Pet()
        p._remember_sign('task', '第一次', '豆包', '')
        p._remember_sign('alarm', '⏰ 喝水', '', 'sub', '喝水')
        self.assertEqual(p._last_sign['kind'], 'alarm')
        self.assertEqual(p._last_sign['label'], '喝水')


if __name__ == '__main__':
    unittest.main(verbosity=2)