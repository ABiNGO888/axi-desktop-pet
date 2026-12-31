# -*- coding: utf-8 -*-
"""Shared single-hand typing rules + mouse-hand lock (main.py controller)."""
import ast
import math
import random
import time
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import numpy as np

import animation_rig as rig
import hand_animation as ha

ROOT = Path(__file__).resolve().parent
_tree = ast.parse((ROOT / 'main.py').read_text(encoding='utf-8'))
_node = next(n for n in ast.walk(_tree)
             if isinstance(n, ast.FunctionDef) and n.name == '_update_hand_targets')
_ns = dict(time=time, math=math, random=random, np=np, ha=ha, rig=rig)
exec(compile(ast.Module(body=[_node], type_ignores=[]), 'main.py', 'exec'), _ns)
_update = _ns['_update_hand_targets']

KEY_POS = {
    'KeyA': (0.62, 0.90), 'KeyL': (0.25, 0.90), 'KeyP': (0.82, 0.90),
    'KeyF': (0.62, 0.90), 'KeyJ': (0.45, 0.90), 'Backspace': (0.30, 0.80),
}


def make_pet(ip='loonbao', mouse_active=False, mouse_x=0.14):
    return SimpleNamespace(
        arm_cfg={}, cfg={}, props_cfg={}, scale=1.0,
        _hand_clock=time.monotonic(), arm_sprite_info={},
        finger_press={'left': [0.0] * 4, 'right': [0.0] * 4},
        hand_pos={'left': None, 'right': None}, hand_target={}, hand_press={},
        dozing=False, _rest_pose=0, _next_rest_pose=1e12,
        _shift=SimpleNamespace(current=ip),
        _mouse_active=mouse_active,
        mouse_prop_pos={'x': mouse_x, 'y': 0.92},
        _content_width=lambda: 100, height=lambda: 100,
        _arm_body_anchor=lambda side, kind: (40, 45) if kind == 'rest_uv' else (40, 20),
        _key_pos=lambda code: {'x': KEY_POS[code][0], 'y': KEY_POS[code][1]},
    )


class SingleHandTypingTests(unittest.TestCase):
    def _step(self, pet, state, frame, now):
        with patch.object(ha, 'contact_wrist', return_value=(50.0, 90.0)):
            _update(pet, state, frame, now)

    def test_one_key_uses_only_one_hand(self):
        now = time.time()
        for code, owner in (('KeyA', 'right'), ('KeyL', 'left')):
            p = make_pet()
            frame = {'keys': [code], 'pulses': []}
            for i in range(3):
                self._step(p, 'type', frame, now + i * 0.033)
            self.assertTrue(p._type_targets[owner]['active'])
            self.assertEqual(p._type_targets[owner]['code'], code)
            other = 'left' if owner == 'right' else 'right'
            self.assertFalse(p._type_targets[other]['active'])
            self.assertEqual(p.hand_press[other], 0.0)
            self.assertGreater(p.hand_press[owner], 0.0)

    def test_single_key_pulse_never_routes_to_both_hands(self):
        now = time.time()
        p = make_pet()
        frame = {'keys': [], 'pulses': [{'id': 7, 'code': 'KeyA', 'atMs': now * 1000 - 10}]}
        self._step(p, 'type', frame, now)
        self.assertEqual(sum(1 for s in ('left', 'right') if p._type_targets[s]['active']), 1)
        self.assertTrue(p._type_targets['right']['active'])
        self.assertFalse(p._type_targets['left']['active'])

    def test_mouse_left_hand_continues_and_right_hand_types_whole_keyboard(self):
        now = time.time()
        for code in ('KeyL', 'KeyP'):  # left-half and right-half keys
            p = make_pet(mouse_active=True, mouse_x=0.14)
            frame = {'keys': [code], 'pulses': []}
            for i in range(3):
                self._step(p, 'type', frame, now + i * 0.033)
            self.assertTrue(p._type_targets['right']['active'], code)
            self.assertEqual(p._type_targets['right']['code'], code)
            self.assertFalse(p._type_targets['left']['active'], code)
            tx = KEY_POS[code][0] * 100.0
            self.assertAlmostEqual(p._type_targets['right']['target'][0], tx, places=4)
            self.assertEqual(p.hand_press['left'], 0.0)
            self.assertGreater(p.hand_press['right'], 0.0)

    def test_mouse_right_hand_continues_and_left_hand_types_whole_keyboard(self):
        now = time.time()
        for code in ('KeyP', 'KeyL'):
            p = make_pet(mouse_active=True, mouse_x=0.80)
            frame = {'keys': [code], 'pulses': []}
            for i in range(3):
                self._step(p, 'type', frame, now + i * 0.033)
            self.assertTrue(p._type_targets['left']['active'], code)
            self.assertEqual(p._type_targets['left']['code'], code)
            self.assertFalse(p._type_targets['right']['active'], code)
            self.assertEqual(p.hand_press['right'], 0.0)
            self.assertGreater(p.hand_press['left'], 0.0)

    def test_mouse_inactive_keeps_normal_keyboard_half_assignment(self):
        now = time.time()
        p = make_pet(mouse_active=False, mouse_x=0.14)
        self._step(p, 'type', {'keys': ['KeyL'], 'pulses': []}, now)
        self.assertTrue(p._type_targets['left']['active'])
        self.assertFalse(p._type_targets['right']['active'])
        self.assertEqual(p._type_targets['left']['code'], 'KeyL')

    def test_unmapped_system_key_still_uses_exactly_one_hand(self):
        now = time.time()
        for code in ('PrintScreen', 'F5', 'ArrowRight'):
            p = make_pet()
            frame = {'keys': [], 'pulses': [{'id': 11, 'code': code, 'atMs': now * 1000 - 10}]}
            self._step(p, 'type', frame, now)
            active = [s for s in ('left', 'right') if p._type_targets[s]['active']]
            self.assertEqual(len(active), 1, code)
            self.assertEqual(p._type_targets[active[0]]['code'], 'Backspace'
                             if code in ('PrintScreen', 'Delete') else 'KeyJ')

    def test_mouse_button_pulse_never_triggers_typing_hands(self):
        now = time.time()
        p = make_pet()
        frame = {'keys': [], 'pulses': [{'id': 12, 'code': 'MouseLeft', 'atMs': now * 1000 - 10}]}
        self._step(p, 'type', frame, now)
        self.assertFalse(p._type_targets['left']['active'])
        self.assertFalse(p._type_targets['right']['active'])

    def test_loonbao_tap_is_quick_poke_not_parked_on_keyboard(self):
        """Round 7: 鍵盤是點一下就伸一次手 — a single tap pokes out and releases fast."""
        def step(p, frame, t):
            # Fake a real 40 ms frame so finger flex reaches contact in one step.
            p._hand_clock = time.monotonic() - 0.04
            self._step(p, 'type', frame, t)
        now = time.time()
        p = make_pet(ip='loonbao')
        tap = {'keys': [], 'pulses': [{'id': 21, 'code': 'KeyJ', 'atMs': now * 1000 - 5}]}
        step(p, tap, now)
        self.assertTrue(p._type_targets['left']['active'])
        step(p, {'keys': [], 'pulses': []}, now + 0.033)
        step(p, {'keys': [], 'pulses': []}, now + 0.066)
        self.assertTrue(p._type_targets['left']['active'])
        self.assertTrue(p._hand_channels['left'].contacted)
        # Well before the old 0.55s hold the hand is released -> retracts to rest.
        step(p, {'keys': [], 'pulses': []}, now + 0.20)
        self.assertFalse(p._type_targets['left']['active'])
        # A physically HELD key still keeps the hand on that key.
        p2 = make_pet(ip='loonbao')
        held = {'keys': ['KeyL'], 'pulses': []}
        step(p2, held, now)
        step(p2, held, now + 0.20)
        step(p2, held, now + 0.40)
        self.assertTrue(p2._type_targets['left']['active'])
        self.assertEqual(p2._type_targets['left']['code'], 'KeyL')
        # Axi (shared controller default) keeps its longer visible-keycap hold.
        p3 = make_pet(ip='axi')
        step(p3, {'keys': [], 'pulses': [{'id': 22, 'code': 'KeyJ', 'atMs': now * 1000 - 5}]}, now)
        step(p3, {'keys': [], 'pulses': []}, now + 0.033)
        step(p3, {'keys': [], 'pulses': []}, now + 0.20)
        self.assertTrue(p3._type_targets['left']['active'])


if __name__ == '__main__':
    unittest.main(verbosity=2)
