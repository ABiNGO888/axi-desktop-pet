# -*- coding: utf-8 -*-
"""Smoke test for the second IP (龍寶) assets, renderer and shift-change flow."""
import os
import sys
import unittest
from pathlib import Path

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))

from PIL import Image
import numpy as np
from PySide6.QtCore import Qt
from PySide6.QtGui import QPainter, QPixmap
from PySide6.QtWidgets import QApplication

import loonbao_ip
from loonbao_ip import render_loonbao
from pet_actions import CharacterRegistry, ShiftChange


class DummyPet:
    def __init__(self, w=315, h=386, content_w=255):
        self._w, self._h, self._cw = w, h, content_w
        self.current = 'idle'
        self._typing_active = False
        self._mouse_active = False
        self._ai_voice_level = 0.0
        self.music_t = 0.0
        self.dozing = False
        self.sign_state = 'hidden'
        self._task_text = ''
        self._task_sub = ''
        self._delete_pose = None
        self.hand_press = {'left': 0.0, 'right': 0.0}

    def width(self):
        return self._w

    def height(self):
        return self._h

    def _content_width(self):
        return self._cw


class LoonbaoTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def test_layers_are_transparent_and_complete(self):
        d = ROOT / 'assets/ips/loonbao'
        meta = loonbao_ip._load_meta()
        self.assertEqual(meta['version'], 9)
        full = {'body': 15000, 'tail': 12000, 'cheek': 2000, 'arm_left': 10000, 'arm_right': 10000}
        self.assertEqual(set(meta['layers'].keys()),
                         {'body', 'tail', 'cheek', 'arm_left', 'arm_right',
                          'arm_left_mouse', 'arm_right_mouse', 'arm_left_type', 'arm_right_type',
                          'arm_left_sleeve', 'arm_left_hand', 'arm_right_sleeve', 'arm_right_hand',
                          'eye_base_left', 'eye_base_right', 'iris_left', 'iris_right',
                          'eyelid_left', 'eyelid_right'})
        for name, min_opaque in full.items():
            self.assertEqual(meta['layers'][name], name + '.png')
            im = Image.open(d / (name + '.png'))
            self.assertEqual(im.mode, 'RGBA', name)
            self.assertEqual(im.size, (1536, 1536), name)
            alpha = np.array(im)[..., 3]
            self.assertGreater(int((alpha > 200).sum()), min_opaque, name)
            self.assertGreater(int((alpha < 10).sum()), 500000, name)
        for side in ('left', 'right'):
            x0, y0, x1, y1 = meta['eyes'][side]['roi']
            size = (x1 - x0, y1 - y0)
            for base in ('eye_base', 'iris', 'eyelid'):
                name = base + '_' + side
                self.assertEqual(meta['layers'][name], name + '.png')
                im = Image.open(d / (name + '.png'))
                self.assertEqual(im.mode, 'RGBA', name)
                self.assertEqual(im.size, size, name)
                alpha = np.array(im)[..., 3]
                if base == 'eye_base':
                    self.assertEqual(int((alpha > 200).sum()), size[0] * size[1], name)
                else:
                    self.assertGreater(int((alpha > 200).sum()), 10000, name)
                    self.assertGreater(int((alpha < 10).sum()), 5000, name)
        for key in ('tail_pivot', 'arm_left_pivot', 'arm_right_pivot'):
            self.assertIn(key, meta['anchors'])
        for side in ('left', 'right'):
            self.assertIn('opening_polygon', meta['eyes'][side])
            self.assertIn('iris_bbox', meta['eyes'][side])
            self.assertIn('shoulder', meta['arms'][side])

    def test_v4_hands_and_blank_body(self):
        d = ROOT / 'assets/ips/loonbao'
        meta = loonbao_ip._load_meta()
        # Original shoulder/sleeve kept, hand redrawn below the wrist (4 fingers + thumb).
        for side in ('left', 'right'):
            for var in ('mouse', 'type'):
                imv = Image.open(d / f'arm_{side}_{var}.png').convert('RGBA')
                self.assertEqual(imv.size, (1536, 1536), (side, var))
                av = np.array(imv)[..., 3]
                ys, xs = np.where(av > 8)
                ext = meta['arms'][side]['variants'][var]['extend_src']
                self.assertGreater(int(ys.max()) + 1, int(meta['arms'][side]['bbox'][3]) + ext - 6)
                self.assertEqual(meta['arms'][side]['variants'][var]['file'], f'arm_{side}_{var}.png')
            im = Image.open(d / f'arm_{side}.png').convert('RGBA')
            a = np.array(im)
            self.assertGreater(int((a[:, :, 3] > 200).sum()), 10000, side)
            ys, xs = np.where(a[:, :, 3] > 8)
            self.assertEqual(meta['arms'][side]['bbox'],
                             [int(xs.min()), int(ys.min()), int(xs.max()) + 1, int(ys.max()) + 1])
            self.assertLess(meta['arms'][side]['wrist_row'], 220)
        # Body has no baked eyes/mouth: neutral expression layers supply them.
        body = np.array(Image.open(d / 'body.png').convert('RGBA'))
        self.assertEqual(body.shape, (1536, 1536, 4))
        self.assertTrue((d / 'expr/eyes_open.png').is_file())
        self.assertTrue((d / 'expr/mouth_neutral.png').is_file())
        self.assertTrue((d / 'expr/dizzy_eyes_f00.png').is_file())
        self.assertTrue((d / 'expr/stars_f00.png').is_file())
        # New body should not contain the old big blue eye patches (blue channel dominance).
        face = body[430:650, 500:1030, :3].astype(int)
        blue = (face[..., 2] > face[..., 0] + 25) & (face[..., 3] > 200 if face.shape[-1] > 3 else True)
        self.assertLess(int(blue.sum()), 500)

    def test_renderer_draws_all_states(self):
        d = DummyPet()
        states = [
            ('idle', lambda: None),
            ('type', lambda: (setattr(d, '_typing_active', True), setattr(d, 'current', 'type'))),
            ('sign', lambda: (setattr(d, 'sign_state', 'hold'), setattr(d, '_task_text', '任务完成'))),
            ('music', lambda: setattr(d, 'music_t', 0.8)),
            ('mouse', lambda: setattr(d, '_mouse_active', True)),
            ('sleep', lambda: setattr(d, 'dozing', True)),
            ('delete', lambda: setattr(d, '_delete_pose', {'wrist': (0.65, 0.65), 'paper': (0.68, 0.69), 'paper_visible': True, 'rotation': 20, 'bin_alpha': 0.8, 'focus': True})),
        ]
        for name, setup in states:
            d.current, d._typing_active, d._mouse_active = 'idle', False, False
            d._ai_voice_level, d.music_t, d.sign_state, d._task_text = 0.0, 0.0, 'hidden', ''
            d._delete_pose = None
            d.dozing = False
            setup()
            pm = QPixmap(315, 386)
            pm.fill(Qt.transparent)
            p = QPainter(pm)
            render_loonbao(d, p)
            p.end()
            img = pm.toImage()
            self.assertFalse(img.isNull(), name)
            # Sample centre body alpha via pixel color count (non-transparent pixels).
            b = pm.toImage().convertToFormat(pm.toImage().Format.Format_RGBA8888)
            ptr = b.constBits()
            a = np.frombuffer(ptr, np.uint8, count=315 * 386 * 4).reshape(386, 315, 4)[..., 3]
            self.assertGreater(int((a > 100).sum()), 8000, name)

    def test_sleep_timeline_and_mouse_keyframes(self):
        d = DummyPet()
        # Awake: no lingering half-lid; only discrete full blinks.
        d._loonbao_eye_state = {'next_blink': 10.0, 'blink_start': None}
        self.assertEqual(loonbao_ip._lid_cover(d, 5.0, False), 0.0)
        self.assertEqual(loonbao_ip._lid_cover(d, 10.0, False), 0.0)  # blink starts
        self.assertAlmostEqual(loonbao_ip._lid_cover(d, 10.095, False), 1.0, places=2)
        self.assertEqual(loonbao_ip._lid_cover(d, 10.45, False), 0.0)
        # Dozing: 0->0.5 over 1.25s, hold ~1.5s, then 0.5->1.0.
        d2 = DummyPet()
        t, deep = loonbao_ip._sleep_state(d2, 100.0, True)
        self.assertEqual((t, deep), (0.0, 0.0))
        self.assertAlmostEqual(loonbao_ip._lid_cover(d2, 100.0, True, 0.0), 0.0)
        half = loonbao_ip._lid_cover(d2, 101.25, True, 1.25)
        self.assertAlmostEqual(half, 0.5, places=3)
        self.assertAlmostEqual(loonbao_ip._lid_cover(d2, 102.60, True, 2.60), 0.5, places=3)
        self.assertAlmostEqual(loonbao_ip._lid_cover(d2, 103.20, True, 3.20), 1.0, places=3)
        _, deep = loonbao_ip._sleep_state(d2, 104.2, True)
        self.assertGreater(deep, 0.9)
        # Wake clears the sleep state.
        self.assertEqual(loonbao_ip._sleep_state(d2, 104.3, False), (0.0, 0.0))
        # Mouse-reach keyframes: anticipation -> overshoot -> settle -> ease out.
        d3 = DummyPet()
        w = loonbao_ip._mouse_pose(d3, 0.0, True)
        self.assertAlmostEqual(w, 0.0, places=3)
        self.assertAlmostEqual(loonbao_ip._mouse_pose(d3, 0.10, True), -0.06, places=3)
        self.assertAlmostEqual(loonbao_ip._mouse_pose(d3, 0.34, True), 1.06, places=3)
        self.assertAlmostEqual(loonbao_ip._mouse_pose(d3, 0.46, True), 1.0, places=3)
        self.assertAlmostEqual(loonbao_ip._mouse_pose(d3, 1.0, True), 1.0, places=3)
        self.assertGreater(loonbao_ip._mouse_pose(d3, 2.10, False), 0.95)
        self.assertLess(loonbao_ip._mouse_pose(d3, 2.46, False), 0.3)
        self.assertAlmostEqual(loonbao_ip._mouse_pose(d3, 2.60, False), 0.0, places=3)

    def test_locked_face_cheek_and_tail_swap(self):
        d = ROOT / 'assets/ips/loonbao'
        # Locked open eyes are opaque over both original eye rois; cheek arc is its own layer.
        eyes = np.array(Image.open(d / 'expr/eyes_open.png').convert('RGBA'))
        self.assertGreater(int((eyes[470:712, 505:1010, 3] > 200).sum()), 45000)
        cheek = np.array(Image.open(d / 'cheek.png').convert('RGBA'))
        self.assertGreater(int((cheek[665:715, 560:950, 3] > 200).sum()), 2000)
        self.assertEqual(int((cheek[:640, :, 3] > 10).sum()), 0)  # never baked into upper face
        # Tail is the original multi-spike tail with dark outline (not blurred blob).
        tail = np.array(Image.open(d / 'tail.png').convert('RGBA'))
        self.assertGreater(int((tail[..., 3] > 200).sum()), 12000)
        rgb = tail[..., :3].astype(int)
        self.assertGreater(int(((rgb.max(axis=2) < 60) & (tail[..., 3] > 200)).sum()), 400)
        # Tail state alternates hip sides over time and stays bounded.
        d0 = DummyPet()
        state = loonbao_ip._loonbao_tail_state = {}
        loonbao_ip.random.seed(3)
        st = loonbao_ip._assets(315, 386, 255)
        sides = []
        t = 0.1
        while t <= 12.0:
            ang, side = loonbao_ip._tail_state(d0, st, t, False, 0.0)
            sides.append(side)
            self.assertLessEqual(abs(ang), 12.0)
            t += 0.1
        self.assertGreater(max(sides), 0.8)
        self.assertLess(min(sides), -0.8)
        # main.py: Loonbao follows the real cursor while in mouse state.
        src = (ROOT / 'main.py').read_text(encoding='utf-8')
        self.assertIn('cur_ip == "loonbao"', src)
        self.assertIn('loonbao_area', src)

    def test_v8_face_states_drool_tail_and_button_touch(self):
        d = ROOT / 'assets/ips/loonbao'
        meta = loonbao_ip._load_meta()
        # Tail is tucked further behind the hip (only tip peeks out).
        self.assertGreater(float(meta['tail'].get('recess_src_px', 0)), 20.0)
        # Body no longer carries the ground-shadow spur right of the hip.
        body = np.array(Image.open(d / 'body.png').convert('RGBA'))
        self.assertEqual(int((body[1316:1330, 1070:1160, 3] > 10).sum()), 0)
        # Expression eyes derive from the original tall eye painting (blue iris pixels kept),
        # not plain circles; new dazed state and all mouth animation layers exist.
        for state in ('surprised', 'angry', 'sad', 'confused', 'wink', 'sleepy', 'dazed'):
            im = np.array(Image.open(d / f'expr/eyes_{state}.png').convert('RGBA')).astype(int)
            blue = (im[..., 3] > 120) & (im[..., 2] > im[..., 0] + 25) & (im[..., 2] > im[..., 1] + 5)
            self.assertGreater(int(blue.sum()), 8000, state)
        for state in ('star', 'dizzy', 'happy', 'sleep', 'open'):
            self.assertTrue((d / f'expr/eyes_{state}.png').is_file(), state)
        for mouth in ('neutral', 'talk_a', 'talk_b', 'talk_c', 'laugh', 'pout', 'surprise',
                      'daze', 'sad', 'wink_tongue', 'sleepy', 'sleep_drool', 'dizzy'):
            self.assertTrue((d / f'expr/mouth_{mouth}.png').is_file(), mouth)
        self.assertEqual(loonbao_ip._EXPR_PRESETS['dazed'], ('eyes_dazed', 'mouth_daze'))
        # Sleep drool = ONE small drop at the right corner (no long vertical bar).
        drool = np.array(Image.open(d / 'expr/mouth_sleep_drool.png').convert('RGBA'))
        teal = (drool[..., 3] > 180) & (drool[..., 2].astype(int) > drool[..., 0].astype(int) + 20)
        ys, xs = np.where(teal)
        self.assertGreater(len(xs), 200)
        self.assertLess(int(ys.max() - ys.min()) + 1, 60)
        self.assertLess(int(xs.max() - xs.min()) + 1, 45)
        self.assertGreater(int(xs.min()), 760)   # right mouth corner only
        # Middle fingertip target is the centre/scroll button zone so all three
        # front fingers land on the buttons instead of the mouse's right rim.
        pet = DummyPet()
        pet.mouse_prop_pos = {'x': 0.152, 'y': 0.905}
        pet.mouse_prop_size = (33, 31)
        touch, side, lean = loonbao_ip._mouse_target(pet, loonbao_ip._assets(315, 386, 255))
        self.assertAlmostEqual(touch[0], 0.152 * 255 - 0.06 * 33, places=3)
        self.assertAlmostEqual(touch[1], 0.905 * 386 + 0.16 * 31, places=3)
        self.assertEqual(side, 'left')
        self.assertEqual(loonbao_ip._MOUSE_WRIST_BEND_DEG, 0.0)

    def test_shift_change_round_trip(self):
        reg = CharacterRegistry()
        reg.register('loonbao', '龍寶', render_loonbao)
        self.assertEqual(list(reg.entries), ['axi', 'loonbao'])
        sc = ShiftChange()
        self.assertTrue(sc.request('loonbao', reg))
        sc.step(10.0, False)
        self.assertEqual(sc.current, 'axi')
        sc.step(10.0, True)
        sc.step(10.56, True)
        self.assertEqual(sc.current, 'loonbao')
        sc.step(11.2, True)
        self.assertIsNone(sc.start)
        self.assertTrue(sc.request('axi', reg))
        sc.step(12.0, True)
        sc.step(12.56, True)
        self.assertEqual(sc.current, 'axi')
        sc.step(13.2, True)
        self.assertIsNone(sc.start)

    def test_main_registers_loonbao(self):
        src = (ROOT / 'main.py').read_text(encoding='utf-8')
        self.assertIn("win.register_character('loonbao','龍寶',render_loonbao)", src)
        self.assertIn('partial(self._request_character,key)', src)
        self.assertIn("self._shift.current in (\"axi\",\"loonbao\")", src)


if __name__ == '__main__':
    unittest.main(verbosity=2)