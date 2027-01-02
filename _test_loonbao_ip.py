# -*- coding: utf-8 -*-
"""Smoke test for the second IP (龍寶) assets, renderer and shift-change flow."""
import os
import sys
import unittest
from pathlib import Path

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))

from PIL import Image, ImageDraw
import numpy as np
from PySide6.QtCore import Qt
from PySide6.QtGui import QImage, QPainter, QPixmap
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
        self.sign_t = 1.0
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
        self.assertEqual(meta['version'], 11)
        full = {'body': 15000, 'tail': 12000, 'cheek': 2000, 'arm_left': 10000, 'arm_right': 10000}
        self.assertEqual(set(meta['layers'].keys()),
                         {'body', 'tail', 'cheek', 'arm_left', 'arm_right',
                          'arm_left_mouse', 'arm_right_mouse', 'arm_left_type', 'arm_right_type',
                          'arms_crossed',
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

    def test_unified_rest_pose_skeleton_single_source(self):
        """Every arm animation reads one canonical shoulder/rest-tip skeleton.

        The rest-pose art is the only authority: the top-center of each
        resting arm is the shoulder joint, and anchors, arms.* fields, sign
        pivot and dynamic skin all mirror ``meta['skeleton']`` so shoulders
        never drift between rest, typing, mouse, hold-head and sign.
        """
        d = ROOT / 'assets/ips/loonbao'
        meta = loonbao_ip._load_meta()
        sk = meta.get('skeleton') or {}
        self.assertEqual(sk.get('source'), 'rest_pose')
        self.assertIn('head_sides', sk)
        self.assertIn('spine', sk)
        st = loonbao_ip._assets(315, 386, 255)
        for side in ('left', 'right'):
            arm = sk['arms'][side]
            self.assertEqual(arm['shoulder'], meta['arms'][side]['shoulder'])
            self.assertEqual(arm['shoulder'], meta['anchors']['arm_' + side + '_pivot'])
            self.assertEqual(arm['rest_tip'], meta['arms'][side]['rest_tip'])
            self.assertEqual(loonbao_ip.rig.skeleton_arm(meta, side)['shoulder'],
                             arm['shoulder'])
            self.assertEqual(st['arms'][side]['shoulder_src'], arm['shoulder'])
            self.assertEqual(st['arms'][side]['rest_tip_src'], arm['rest_tip'])
            # Sign pivot / skin shoulders are derived from the same values.
            self.assertEqual(st['arm_' + side + '_pivot'],
                             (st['dx'] + arm['shoulder'][0] * st['scale'],
                              st['dy'] + arm['shoulder'][1] * st['scale']))
            # Rest arm top center must land on the canonical shoulder x (<=3px).
            # Round 16 (肩膀又掉太下来了、再上去一点): the canonical shoulder y is
            # the rest arm top lowered by the fixed shoulder drop (935 -> 970 =
            # +35 src px; raised 16 src px from round 15's 986) so the stretching
            # sleeve root clears the cheek without sagging.
            arr = np.array(Image.open(d / f'arm_{side}.png').convert('RGBA'))
            ys, xs = np.where(arr[..., 3] > 20)
            row = int(ys.min()) + 10
            cx = (float(xs[ys == row].min()) + float(xs[ys == row].max())) * 0.5
            cy = float(ys.min())
            self.assertLessEqual(abs(cx - arm['shoulder'][0]), 3.0, (side, cx))
            drop = float(arm['shoulder'][1]) - cy
            self.assertGreaterEqual(drop, 25.0, (side, drop))
            self.assertLessEqual(drop, 60.0, (side, drop))
        # Head-side hold targets are part of the same skeleton contract.
        self.assertEqual(loonbao_ip.rig.skeleton_head_sides(meta),
                         {'left': (482.0, 594.0), 'right': (1054.0, 594.0)})
        self.assertEqual(loonbao_ip.rig.skeleton_spine(meta),
                         (1125.0, 1000.0, 1190.0))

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
        # Round 30 doze eyes: close slowly — 80 % closed at the 1st nod peak
        # (1.30 + 0.16 = 1.46 s), fully closed at the 2nd nod peak (4.06 s),
        # then stay shut through the 3rd/4th nod and deep sleep.
        d2 = DummyPet()
        loonbao_ip.random.seed(7)
        t, deep = loonbao_ip._sleep_state(d2, 100.0, True)
        self.assertEqual((t, deep), (0.0, 0.0))
        self.assertAlmostEqual(loonbao_ip._lid_cover(d2, 100.0, True, 0.0), 0.0)
        p1 = loonbao_ip._DOZE_NOD_SLOW_S + loonbao_ip._DOZE_NOD_SNAP_S
        p2 = loonbao_ip._DOZE_NOD_PERIOD + p1
        self.assertAlmostEqual(loonbao_ip._lid_cover(d2, 100.0 + p1, True, p1), 0.80, places=3)
        self.assertAlmostEqual(loonbao_ip._lid_cover(d2, 100.0 + 2.60, True, 2.60), 0.80, places=3)
        self.assertGreater(loonbao_ip._lid_cover(d2, 100.0 + p2 - 0.3, True, p2 - 0.3), 0.80)
        self.assertAlmostEqual(loonbao_ip._lid_cover(d2, 100.0 + p2, True, p2), 1.0, places=3)
        self.assertAlmostEqual(loonbao_ip._lid_cover(d2, 100.0 + 9.5, True, 9.5), 1.0, places=3)
        # Round 30: exactly 4 nods per episode, then deep sleep (drooped head,
        # tiny tilt, slow breathing, Zzz, drool).
        nods = loonbao_ip._sleep_nods(d2)
        self.assertEqual(nods, 4)
        self.assertEqual(loonbao_ip._DOZE_NOD_COUNTS, (4,))
        self.assertEqual(d2._loonbao_sleep_state['nods'], nods)
        t_deep = nods * loonbao_ip._DOZE_NOD_PERIOD
        self.assertEqual(loonbao_ip._sleep_state(d2, 100.0 + t_deep - 0.01, True)[1], 0.0)
        self.assertAlmostEqual(loonbao_ip._sleep_state(d2, 100.0 + 1.0, True)[1], 0.0)
        _, deep = loonbao_ip._sleep_state(d2, 100.0 + t_deep + 0.60, True)
        self.assertGreater(deep, 0.9)
        # The 4-nod count stays fixed for the whole episode.
        seen = set()
        for seed in range(12):
            dx = DummyPet()
            loonbao_ip.random.seed(seed)
            loonbao_ip._sleep_state(dx, 50.0, True)
            n1 = loonbao_ip._sleep_nods(dx)
            seen.add(n1)
            loonbao_ip._sleep_state(dx, 53.4, True)
            self.assertEqual(loonbao_ip._sleep_nods(dx), n1)
        self.assertEqual(seen, {4})
        # Wake clears the sleep state.
        self.assertEqual(loonbao_ip._sleep_state(d2, 100.0 + t_deep + 1.0, False), (0.0, 0.0))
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

    def test_locked_face_cheek_and_tail_root_anchored(self):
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
        # Tail stays on its original hip and never swaps/mirrors sides (root planted).
        d0 = DummyPet()
        state = loonbao_ip._loonbao_tail_state = {}
        loonbao_ip.random.seed(3)
        st = loonbao_ip._assets(315, 386, 255)
        sides = []
        angles = []
        t = 0.1
        while t <= 12.0:
            ang, side = loonbao_ip._tail_state(d0, st, t, False, 0.0)
            sides.append(side)
            angles.append(ang)
            self.assertLessEqual(abs(ang), 12.0)
            t += 0.1
        self.assertTrue(all(s == 1.0 for s in sides))
        self.assertGreater(max(angles), 2.0)
        self.assertLess(min(angles), -2.0)
        # Tail drawing: root column fixed, only the outer tip sways.
        def tail_img(angle):
            pm = QPixmap(315, 386); pm.fill(Qt.transparent)
            p = QPainter(pm); loonbao_ip._draw_tail(p, st, angle); p.end()
            img = pm.toImage().convertToFormat(QImage.Format_RGBA8888)
            return np.frombuffer(img.constBits(), np.uint8,
                                 count=315 * 386 * 4).reshape(386, 315, 4).copy()
        ti_minus, ti_plus = tail_img(-10.0), tail_img(10.0)
        recess = float(st['meta']['tail'].get('recess_src_px', 0.0)) * st['scale']
        root_x = int(round(st['dx'] - recess + loonbao_ip._TAIL_BEND_ROOT_SRC_X * st['scale']))
        self.assertEqual(int(np.abs(ti_minus[:, root_x, 3].astype(int)
                                  - ti_plus[:, root_x, 3].astype(int)).max()), 0)
        tip_d = np.abs(ti_minus[:, 166:176, 3].astype(int) - ti_plus[:, 166:176, 3].astype(int))
        self.assertGreater(int((tip_d > 30).sum()), 20)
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
                      'daze', 'sad', 'wink_tongue', 'sleepy', 'sleep_drool', 'doze', 'dizzy'):
            self.assertTrue((d / f'expr/mouth_{mouth}.png').is_file(), mouth)
        # Dozing mouth: slightly open dark mouth with both corners drooping down.
        dozem = np.array(Image.open(d / 'expr/mouth_doze.png').convert('RGBA'))
        ys, xs = np.where(dozem[..., 3] > 80)
        self.assertGreater(len(xs), 300)
        left_corner_y = float(ys[xs <= xs.min() + 3].mean())
        right_corner_y = float(ys[xs >= xs.max() - 3].mean())
        self.assertGreater(left_corner_y, 858.0)
        self.assertGreater(right_corner_y, 858.0)
        # 打瞌睡張嘴的口腔內部為肉紅色（無另畫舌頭）。
        mouth_px = dozem[dozem[..., 3] > 120][:, :3].astype(int)
        flesh = ((mouth_px[:, 0] > 180) & (mouth_px[:, 1] > 70) & (mouth_px[:, 1] < 130)
                 & (mouth_px[:, 2] > 70) & (mouth_px[:, 2] < 130))
        self.assertGreater(int(flesh.sum()), 300)
        # Round 23 doze nod: slow accelerating sink -> sudden hard nod with a tiny
        # overshoot -> settle -> recover upright + tiny rebound -> upright rest;
        # the cycle repeats and stops after the episode's 3 or 4 nods.
        st_fake = {'char_h': 200.0}
        amp = max(4.0, 200.0 * loonbao_ip._DOZE_NOD_FRAC)
        P = loonbao_ip._DOZE_NOD_PERIOD
        S = loonbao_ip._DOZE_NOD_SLOW_S
        N = loonbao_ip._DOZE_NOD_SNAP_S
        R = loonbao_ip._DOZE_NOD_RECOVER_S
        t_settle = S + N + loonbao_ip._DOZE_NOD_SETTLE_S * 0.99
        t_rebound = S + N + loonbao_ip._DOZE_NOD_SETTLE_S + R + \
            loonbao_ip._DOZE_NOD_REBOUND_S * 0.99
        q = lambda t, n=4: loonbao_ip._doze_nod(st_fake, t, 0.0, n)
        self.assertEqual(q(0.0), 0.0)
        self.assertLess(q(0.45), q(0.90))
        self.assertLess(q(0.90), q(S - 1e-4))
        self.assertAlmostEqual(q(S - 1e-4), amp * loonbao_ip._DOZE_NOD_SLOW_LVL, places=2)
        # Sudden hard nod: most of the drop happens inside SNAP_S (~5 frames @30fps).
        self.assertAlmostEqual(q(S + N - 1e-4), amp * loonbao_ip._DOZE_NOD_SNAP_OVER, delta=0.05)
        self.assertGreater(q(S + N - 1e-4) - q(S), 0.45 * amp)
        self.assertLess(q(S + N * 0.45) - q(S), q(S + N - 1e-4) - q(S + N * 0.45))
        self.assertAlmostEqual(q(t_settle), amp, places=2)
        self.assertAlmostEqual(q(S + N + loonbao_ip._DOZE_NOD_SETTLE_S + R * 0.5), amp * 0.7071, places=2)
        self.assertAlmostEqual(q(t_rebound), amp * loonbao_ip._DOZE_NOD_REBOUND, places=2)
        self.assertEqual(q(P - 0.01), 0.0)       # upright pause before next cycle
        self.assertAlmostEqual(q(P + t_settle), amp, places=2)   # cycle repeats
        self.assertAlmostEqual(q(2 * P + t_settle), amp, places=2)
        # Nod count cap: after the last cycle nothing moves any more.
        self.assertAlmostEqual(q(3 * P + t_settle, 4), amp, places=2)
        self.assertEqual(q(4 * P + 0.05, 4), 0.0)
        self.assertGreater(q(2 * P + 0.05, 3), 0.0)
        self.assertEqual(q(3 * P + 0.05, 3), 0.0)
        self.assertAlmostEqual(q(P + 0.05, 3), q(0.05, 3), places=9)
        # Amplitude is fixed in src px (frac * content height), peak <= 68 src px,
        # which is exactly what the rigid head band (1016 -> 1060) is sized for.
        self.assertGreater(loonbao_ip._DOZE_NOD_RIGID_SRC_Y, 946.0 + 67.5)  # below chin ink + max travel
        self.assertGreater(loonbao_ip._DOZE_NOD_FIXED_SRC_Y, loonbao_ip._DOZE_NOD_RIGID_SRC_Y)
        # Dizzy bob keeps the legacy r13 band (head top only).
        self.assertEqual((loonbao_ip._DIZZY_NOD_RIGID_SRC_Y, loonbao_ip._DIZZY_NOD_FIXED_SRC_Y),
                         (780.0, 900.0))
        self.assertEqual(loonbao_ip._EXPR_PRESETS['dazed'], ('eyes_dazed', 'mouth_daze'))
        # Sleep drool = ONE small drop at the right corner (no long vertical bar).
        drool = np.array(Image.open(d / 'expr/mouth_sleep_drool.png').convert('RGBA'))
        teal = (drool[..., 3] > 180) & (drool[..., 2].astype(int) > drool[..., 0].astype(int) + 20)
        ys, xs = np.where(teal)
        self.assertGreater(len(xs), 200)
        self.assertLess(int(ys.max() - ys.min()) + 1, 60)
        self.assertLess(int(xs.max() - xs.min()) + 1, 45)
        self.assertGreater(int(xs.min()), 760)   # right mouth corner only
        # Fingertips land on the top-left mouse button (not the lower scroll wheel).
        pet = DummyPet()
        pet.mouse_prop_pos = {'x': 0.152, 'y': 0.905}
        pet.mouse_prop_size = (33, 31)
        pet.frame_data = {'buttons': []}
        touch, side, lean = loonbao_ip._mouse_target(pet, loonbao_ip._assets(315, 386, 255))
        u, v = loonbao_ip._MOUSE_TOUCH_UV
        self.assertAlmostEqual(touch[0], (0.152 * 255 - 33 // 2) + 33 * 0.5 + (u - 0.5) * 33, places=3)
        self.assertAlmostEqual(touch[1], (0.905 * 386 - 31 // 2) + 31 * 0.5 + (v - 0.5) * 31, places=3)
        self.assertTrue(0.20 <= u <= 0.36 and 0.18 <= v <= 0.36, (u, v))  # left button face, clear of wheel
        pet.frame_data = {'buttons': [1]}
        touch_down, _, _ = loonbao_ip._mouse_target(pet, loonbao_ip._assets(315, 386, 255))
        self.assertAlmostEqual(touch_down[1] - touch[1], 2.0, places=3)  # follows button click dip
        self.assertEqual(side, 'left')
        self.assertEqual(loonbao_ip._MOUSE_HAND_SCALE, 0.80)

    def test_loonbao_sign_sprites_geometry_and_yellow_paw(self):
        import json as _json
        import sign_text
        d = ROOT / 'assets/ips/loonbao/sign'
        m = _json.loads((d / 'manifest.json').read_text(encoding='utf-8'))
        self.assertEqual(len(m['frames']), 37)
        self.assertEqual(len(m['grip_frames']), 37)
        self.assertNotIn('arm_frames', m)
        self.assertEqual(len(m['poses']), 37)
        self.assertEqual(m['canvas'], [280, 350])
        self.assertEqual(m['pixel_ratio'], 3)
        self.assertEqual((m['rise_seconds'], m['hold_seconds'], m['fall_seconds']), (.78, 7., .85))
        self.assertAlmostEqual(m['board_width'], 124.2)
        self.assertAlmostEqual(m['hand_scale'], .21)  # slightly smaller Axi-shaped palm
        for name in m['frames'] + m['grip_frames']:
            with Image.open(d / name) as im:
                size, mode = im.size, im.mode
            self.assertEqual(size, (840, 1050), name)
            self.assertEqual(mode, 'RGBA', name)
        # Frame 0 / grip 0 are fully transparent (same as Axi).
        for name in ('frame_00.png', 'grip_00.png'):
            a = np.array(Image.open(d / name))
            self.assertEqual(int((a[..., 3] > 4).sum()), 0, name)
        f36 = np.array(Image.open(d / 'frame_36.png'))
        self.assertGreater(int((f36[..., 3] > 200).sum()), 100000)
        opaque = f36[..., 3] > 200
        rgb = f36[..., :3].astype(int)
        # Loonbao warm yellow sleeve/paw + dark brown outline (37,31,25).
        yellow = opaque & (rgb[..., 0] > 220) & (rgb[..., 1] > 165) & \
            (rgb[..., 2] < 150) & (rgb[..., 0] - rgb[..., 2] > 80)
        self.assertGreater(int(yellow.sum()), 800)
        # Flat Loonbao yellow matching the resting arm exactly (253,206,79);
        # no gradient/highlight sheen that made the raised hand look off-colour.
        exact_yellow = opaque & (rgb[..., 0] == 253) & (rgb[..., 1] == 206) & (rgb[..., 2] == 79)
        self.assertGreater(int(exact_yellow.sum()), 3000)
        self.assertLess(int((opaque & (rgb[..., 2] > 100) & (rgb[..., 2] < 180)
                             & (rgb[..., 0] > 245) & (rgb[..., 1] > 210)
                             & (rgb[..., 1] < 240)).sum()), 50)
        dark = opaque & (rgb[..., 0] < 70) & (rgb[..., 1] < 60) & (rgb[..., 2] < 55)
        self.assertGreater(int(dark.sum()), 800)
        # Board frame + pole are deep coffee; Axi's dark-green frame is gone.
        coffee = opaque & (rgb[..., 0] > 40) & (rgb[..., 0] < 125) & \
            (rgb[..., 1] > 25) & (rgb[..., 1] < 92) & (rgb[..., 2] > 15) & (rgb[..., 2] < 78) & \
            (rgb[..., 0] > rgb[..., 1] + 12) & (rgb[..., 1] > rgb[..., 2] + 3)
        self.assertGreater(int(coffee.sum()), 10000)
        old_green = opaque & (rgb[..., 0] <= 16) & (rgb[..., 1] >= 66) & \
            (rgb[..., 1] <= 80) & (rgb[..., 2] >= 28) & (rgb[..., 2] <= 42)
        self.assertLess(int(old_green.sum()), 50)
        # Axi approved grip hand recoloured only: exact crop + same wrist trim,
        # Loonbao flat yellow, coffee pole above the fist.
        gh = np.array(Image.open(d / 'grip_hand.png'))
        self.assertEqual(gh.shape[:2], (208, 141))
        gm = gh[..., 3] > 200
        grgb = gh[..., :3].astype(int)
        gcoffee = gm & (grgb[..., 0] > 40) & (grgb[..., 0] < 125) & \
            (grgb[..., 1] > 25) & (grgb[..., 1] < 92) & (grgb[..., 2] > 15) & \
            (grgb[..., 2] < 78) & (grgb[..., 0] > grgb[..., 1] + 12) & \
            (grgb[..., 1] > grgb[..., 2] + 3)
        self.assertGreater(int(gcoffee[:60].sum()), 300)
        ref_i = Image.open(ROOT / 'reference/approved_claw_sign.png').convert('RGBA').crop((494, 794, 635, 1002))
        rm = Image.new('L', ref_i.size, 0)
        ImageDraw.Draw(rm).polygon([(0, 0), (141, 0), (141, 190), (111, 195),
                                    (77, 205), (42, 198), (0, 197)], fill=255)
        ref_h = np.array(ref_i); ref_h[..., 3] = np.minimum(ref_h[..., 3], np.array(rm))
        ra = ref_h[..., 3] > 128
        ga = gh[..., 3] > 128
        iou = float((ra & ga).sum()) / float((ra | ga).sum())
        self.assertGreater(iou, 0.97)
        exact_yellow = int((gm & (grgb[..., 0] == 253) & (grgb[..., 1] == 206)
                            & (grgb[..., 2] == 79)).sum())
        self.assertGreater(exact_yellow, 5000)
        green_left = gm & (grgb[..., 1] > grgb[..., 0] + 20) & (grgb[..., 1] > grgb[..., 2] + 10)
        self.assertLess(int(green_left.sum()), 30)
        builder = (ROOT / '_build_loonbao_sign_frames.py').read_text(encoding='utf-8')
        self.assertIn('(14.0, 16.4, OUTLINE + (255,))', builder)
        self.assertIn('(10.8, 12.7, LOON_YELLOW + (255,))', builder)
        self.assertIn('_arm_widths(pts, w_wrist, w_root)', builder)
        self.assertNotIn('def render_arm', builder)
        self.assertNotIn('layer=\'arm\'', (ROOT / 'loonbao_ip.py').read_text(encoding='utf-8'))
        self.assertIn('src.crop((494, 794, 635, 1002))', builder)
        self.assertIn('COFFEE = (76, 48, 34)', builder)
        self.assertNotIn('cap((49, 87)', builder)
        self.assertIn('GRIP_MIN_X = 150.0', builder)
        # Full front paw is kept (Axi's 158 cut would shave off the left fingers
        # on Loonbao's wider cheek, making the raised hand look skinny).
        g36 = np.array(Image.open(d / 'grip_36.png'))
        gop = g36[..., 3] > 128
        gxs = np.where(gop.any(axis=0))[0]
        self.assertLess(int(gxs.min()), 158 * 3)
        self.assertGreater(int(gop.sum()), 2000)
        # Board uses Axi's face size / trajectory, shifted up by Loonbao's larger grip.
        axi = _json.loads((ROOT / 'assets/props/claw_sign/manifest.json').read_text(encoding='utf-8'))
        self.assertEqual(m['board_width'], axi['board_width'])
        self.assertEqual(m['pixel_ratio'], axi['pixel_ratio'])
        self.assertAlmostEqual(m['poses'][36]['wrist'][0], axi['poses'][36]['wrist'][0], places=5)
        self.assertAlmostEqual(m['poses'][36]['wrist'][1], axi['poses'][36]['wrist'][1], places=5)
        face, safe, rad = sign_text.rectangles(m, 36)
        self.assertLess(face[0], safe[0])
        self.assertLess(face[1], safe[1])
        self.assertGreater(safe[0] + safe[2], face[0] + face[2] * 0.5)
        self.assertLess(safe[1] + safe[3], face[1] + face[3])
        self.assertGreater(rad, 0)
        # Hand/pole segment lives in grip_hand.png and pole spans above the fingers.
        hand = np.array(Image.open(d / 'grip_hand.png'))
        self.assertEqual(hand.shape[:2], (208, 141))
        pole = hand[:40, 60, 3]
        self.assertGreater(int((pole > 200).sum()), 20)
        self.assertGreater(int(hand[40:190, 30:110, 3].astype(bool).sum()), 2000)
        # Renderer wiring: sign before body, grip after face, old paper board gone.
        src = (ROOT / 'loonbao_ip.py').read_text(encoding='utf-8')
        back = src[src.index('def _render_back('):src.index('def _render_front(')]
        self.assertLess(back.index('_draw_loonbao_sign(pet, p, st, front=False)'), back.index("st['body']"))
        self.assertGreater(back.index('_draw_loonbao_sign(pet, p, st, front=True)'), back.index("st['cheek']"))
        self.assertNotIn("layer='arm'", src)
        self.assertNotIn('arm_frames', m)
        self.assertNotIn('_draw_task_board', src)

    def test_loonbao_sign_render_hides_right_arm_and_paints_task_board(self):
        from unittest.mock import patch
        import json as _json
        import sign_text
        import task_notify
        pet = DummyPet()
        pet.sign_state, pet.sign_t = 'hold', 1.0
        pet._task_active = True
        pet._task_text = '整理报告'
        pet._task_sub = '已完成 3 个文件'
        pet._task_head = '豆包工作 · 任務已完成！'
        pet._task_frames = {}
        pet._task_paths = [ROOT / 'task_demo.json']
        pet._task_event = {'status': 'completed', 'verify_agent': 'WorkBuddy'}
        pet.isVisible = lambda: True
        sides, marks = [], []
        orig_arm = loonbao_ip._draw_rig_arm

        def spy_arm(pet_, painter, st, side, now, P):
            sides.append(side)
            return orig_arm(pet_, painter, st, side, now, P)

        with patch.object(loonbao_ip, '_draw_rig_arm', side_effect=spy_arm), \
                patch.object(task_notify, 'mark_verification_painted',
                             side_effect=lambda path, ev: marks.append((path, ev))):
            pm = QPixmap(315, 386)
            pm.fill(Qt.transparent)
            painter = QPainter(pm)
            render_loonbao(pet, painter)
            painter.end()
        # Right resting arm is replaced by the raised yellow sign arm; left stays.
        self.assertEqual(sides, ['left'])
        self.assertEqual(pet._task_frames, {})  # Axi's cache stays untouched
        cache = pet._loon_sign_frames
        keys36 = [k for k in cache if k[0] == 36]
        self.assertEqual(len(keys36), 1)
        self.assertEqual(keys36[0][1], '整理报告')
        m = _json.loads((ROOT / 'assets/ips/loonbao/sign/manifest.json').read_text(encoding='utf-8'))
        board36 = cache[keys36[0]]
        self.assertEqual(board36.size().width(), 840)
        face, safe, _r = sign_text.rectangles(m, 36)
        im = board36.toImage().convertToFormat(board36.toImage().Format.Format_RGBA8888)
        w, h = im.width(), im.height()
        arr = np.frombuffer(im.constBits(), np.uint8, count=w * h * 4).reshape(h, w, 4)
        x, y, sw, sh = [int(round(v)) for v in safe]
        roi = arr[y:y + sh, x:x + sw]
        white = (roi[..., 3] > 200) & (roi[..., 0] > 245) & (roi[..., 1] > 245) & (roi[..., 2] > 245)
        self.assertGreater(float(white.mean()), 0.5)  # QR covered by white board face
        # verify_agent marker recorded once the full board was painted.
        self.assertEqual(len(marks), 1)
        self.assertEqual(marks[0][1], pet._task_event)
        self.assertEqual(marks[0][0], pet._task_paths[0].parent)
        # Idle render draws both normal arms.
        sides.clear()
        idle = DummyPet()
        pm = QPixmap(315, 386)
        pm.fill(Qt.transparent)
        painter = QPainter(pm)
        with patch.object(loonbao_ip, '_draw_rig_arm', side_effect=spy_arm):
            render_loonbao(idle, painter)
        painter.end()
        self.assertEqual(sides, ['left', 'right'])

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


    def test_doze_nods_head_only_with_z_beside_head_and_untwisted_mouse_hand(self):
        from unittest.mock import patch
        def frame(sleep_t):
            pet = DummyPet(); pet.dozing = True
            def draw(now):
                with patch.object(loonbao_ip.time, 'monotonic', return_value=now):
                    pm = QPixmap(315, 386); pm.fill(Qt.transparent)
                    painter = QPainter(pm); render_loonbao(pet, painter); painter.end()
                img = pm.toImage().convertToFormat(QImage.Format_RGBA8888)
                return np.frombuffer(img.constBits(), np.uint8,
                                     count=315 * 386 * 4).reshape(386, 315, 4).copy()
            draw(200.0)
            return draw(200.0 + sleep_t)
        # Round 23 nod peak vs upright pause (same first cycle): head moves,
        # the resting arm/paw on the belly stays planted.
        S = loonbao_ip._DOZE_NOD_SLOW_S; N = loonbao_ip._DOZE_NOD_SNAP_S
        t_peak = S + N + loonbao_ip._DOZE_NOD_SETTLE_S * 0.99
        a, b = frame(t_peak), frame(loonbao_ip._DOZE_NOD_PERIOD - 0.05)
        head_d = np.abs(a[140:292, 55:175, 3].astype(int) - b[140:292, 55:175, 3].astype(int))
        arm_d = np.abs(a[295:340, 60:96, 3].astype(int) - b[295:340, 60:96, 3].astype(int))
        self.assertGreater(int((head_d > 20).sum()), 1200)
        self.assertLess(int((arm_d > 20).sum()), 5)
        st = loonbao_ip._assets(315, 386, 255)
        ox, oy = loonbao_ip._sleep_z_origin(st)
        sx = (ox - st['dx']) / st['scale']; sy = (oy - st['dy']) / st['scale']
        self.assertEqual(loonbao_ip._SLEEP_Z_SRC, (900.0, 350.0))
        self.assertTrue(433.0 <= sx <= 1084.0 and 235.0 <= sy <= 929.0)
        # Mouse hand uses shared rigid-paw BoneArmTemplate (fixed shoulder,
        # constant sleeve width, rigid original paw at 0.80 never flexed/skinned),
        # fingertips pressing left mouse button, pointing down and slightly
        # outward in WINDOW space (~14 deg outward).
        import inspect
        sig = inspect.signature(loonbao_ip._draw_mouse_arm)
        self.assertIn('lean_dir', sig.parameters)
        self.assertIn('reach', sig.parameters)
        self.assertEqual(loonbao_ip._MOUSE_HAND_SCALE, 0.80)
        u, v = loonbao_ip._MOUSE_TOUCH_UV
        self.assertTrue(0.20 <= u <= 0.45 and 0.25 <= v <= 0.50, (u, v))
        self.assertTrue(10.0 <= loonbao_ip._MOUSE_HAND_OUT_DEG <= 20.0)
        arm_src = inspect.getsource(loonbao_ip._draw_mouse_arm)
        self.assertIn('tpl.render', arm_src)
        self.assertIn('reveal_straight_arm_root', arm_src)
        self.assertNotIn('_draw_shoulder_socket', arm_src)  # round 14: socket removed (crossed the tube lines into a 十)
        self.assertIn('_clip_arm_root', arm_src)          # round 11b/14: root-only cap trim to body silhouette
        self.assertNotIn('_body_silhouette', arm_src)
        self.assertNotIn('_body_belly_mask', arm_src)
        self.assertNotIn('mask_warp', arm_src)
        rig_src = inspect.getsource(loonbao_ip._draw_rig_arm)
        self.assertIn('reveal_straight_arm_root', rig_src)
        self.assertNotIn('_draw_shoulder_socket', rig_src)  # round 14: socket removed
        self.assertIn('_clip_arm_root', rig_src)          # round 11b/14: root-only cap trim to body silhouette
        self.assertNotIn('_body_silhouette', rig_src)
        self.assertNotIn('_body_belly_mask', rig_src)
        self.assertNotIn('mask_warp', rig_src)
        # Round 11b / 14: the silhouette trim is strictly limited to the short root
        # window == the root-cap ramp (so the sleeve is opaque again before it may
        # poke outside the contour, and chest-crossing topmost arms are never cut).
        self.assertLessEqual(loonbao_ip._ARM_ROOT_CLIP_LEN_SRC, 12.0)
        self.assertEqual(loonbao_ip._ARM_ROOT_CLIP_LEN_SRC, loonbao_ip._ARM_ROOT_FADE_PX)
        self.assertLessEqual(loonbao_ip._ARM_ROOT_CLIP_FADE_PX, 0.05)
        clip_src = inspect.getsource(loonbao_ip._clip_arm_root)
        self.assertIn('clip_root_outside_silhouette', clip_src)
        # Round 44: the window now comes from _arm_root_clip_len(bones, side),
        # falling back to _ARM_ROOT_CLIP_LEN_SRC when bone info is absent.
        self.assertIn('_arm_root_clip_len(bones, side)', clip_src)
        self.assertIn('_ARM_ROOT_CLIP_LEN_SRC', clip_src)
        self.assertIn('fade_px=_ARM_ROOT_CLIP_FADE_PX', clip_src)
        self.assertNotIn('hide_limb_root_in_mask', arm_src)
        self.assertNotIn('clip_root_outside_silhouette', arm_src)
        self.assertNotIn('keyframe_bone_limb', arm_src)
        self.assertNotIn('p.rotate(theta_h)', arm_src)
        for side, lean_dir in (('left', -1.0), ('right', 1.0)):
            window_ang = lean_dir * loonbao_ip._MOUSE_HAND_OUT_DEG
            self.assertEqual(1 if window_ang > 0 else -1, int(lean_dir))
            self.assertTrue(10.0 <= abs(window_ang) <= 20.0, window_ang)
        pet = DummyPet(); pet.mouse_prop_pos = {'x': 0.152, 'y': 0.905}
        pet.mouse_prop_size = (34, 32)
        touch, _, _ = loonbao_ip._mouse_target(pet, st)
        self.assertAlmostEqual(touch[0], 0.152 * 255 + (u - 0.5) * 34, places=3)
        self.assertAlmostEqual(touch[1], 0.905 * 386 + (v - 0.5) * 32, places=3)

    def test_doze_nod_translates_whole_head_rigidly(self):
        """Round 23 (整顆頭往下): forehead, cheeks, chin and face layers move together.

        Before, the rigid nod zone stopped at src y 780 (middle of the cheeks)
        and faded out by 900, so only the top of the head moved while the lower
        cheeks / chin stayed -> the face squashed. Now every row above
        _DOZE_NOD_RIGID_SRC_Y (1016 = chin ink bottom 946 + max nod travel)
        shifts by exactly nod_px; the collar band 1016 -> 1060 absorbs it and
        the arms / paws / feet stay planted.
        """
        from unittest.mock import patch
        def render(pet, now):
            with patch.object(loonbao_ip.time, 'monotonic', return_value=now):
                pm = QPixmap(315, 386); pm.fill(Qt.transparent)
                painter = QPainter(pm); render_loonbao(pet, painter); painter.end()
            img = pm.toImage().convertToFormat(QImage.Format_RGBA8888)
            return np.frombuffer(img.constBits(), np.uint8,
                                 count=315 * 386 * 4).reshape(386, 315, 4).copy()
        pet = DummyPet(); pet.dozing = True
        loonbao_ip.random.seed(11)
        render(pet, 200.0)
        st = loonbao_ip._assets(315, 386, 255)
        P = loonbao_ip._DOZE_NOD_PERIOD
        t_peak = (loonbao_ip._DOZE_NOD_SLOW_S + loonbao_ip._DOZE_NOD_SNAP_S
                  + loonbao_ip._DOZE_NOD_SETTLE_S * 0.99)
        nod = loonbao_ip._doze_nod(st, t_peak, 0.0, loonbao_ip._sleep_nods(pet))
        self.assertGreater(nod, 8.0)
        base = render(pet, 200.0 + P - 0.05)   # upright pause, same cycle 1, no tilt yet
        peak = render(pet, 200.0 + t_peak)

        def dark_runs(arr, x):
            col = arr[130:350, x]
            m = (col[:, 3] > 200) & (col[:, :3].max(axis=1) < 90)
            ys = np.where(m)[0] + 130
            runs = []
            if len(ys):
                s = p0 = int(ys[0])
                for y in ys[1:]:
                    if y != p0 + 1:
                        runs.append((s, p0)); s = int(y)
                    p0 = int(y)
                runs.append((s, p0))
            return runs
        cx = int(round(st['center_x']))
        rb, rp = dark_runs(base, cx), dark_runs(peak, cx)
        self.assertGreaterEqual(len(rb), 5)
        self.assertEqual(len(rb), len(rp))
        shifts = [rp[i][0] - rb[i][0] for i in range(len(rb))]
        # Horn tip, horn base, cheek arc and the CHIN ink line all move by the
        # same nod; the belly / paw ink lines (trailing runs) stay put.
        # (Round 30: doze eyes are drawn procedurally at lid 0.8, so the thin
        # layer-art eye line no longer adds a centre-column run -> >= 4 runs.)
        k = len(shifts) - 1
        while k > 0 and shifts[k] == 0:
            k -= 1
        head_shifts, planted = shifts[:k + 1], shifts[k + 1:]
        for sh in head_shifts:
            self.assertLessEqual(abs(sh - nod), 1.2, (shifts, nod))
        self.assertTrue(len(planted) >= 1 and all(s == 0 for s in planted), shifts)
        self.assertGreaterEqual(len(head_shifts), 4)
        # Silhouette: top of the head drops with the nod, feet never leave the floor.
        ys_b = np.where((base[..., 3] > 128).any(axis=1))[0]
        ys_p = np.where((peak[..., 3] > 128).any(axis=1))[0]
        self.assertLessEqual(abs((int(ys_p.min()) - int(ys_b.min())) - nod), 1.2)
        self.assertEqual(int(ys_b.max()), int(ys_p.max()))
        # Face layers (eyes/cheek arc/mouth) ride along: mouth pink stays inside
        # the same face rows relative to the chin (no drift).
        # Arms / paws / belly bottom stay planted.
        arm_d = np.abs(base[295:340, 60:96, 3].astype(int) - peak[295:340, 60:96, 3].astype(int))
        self.assertLess(int((arm_d > 20).sum()), 5)
        for w, h in ((360, 450), (684, 836)):
            st2 = loonbao_ip._assets(w, h, int(w * 255 / 315))
            amp_w = max(4.0, float(st2['char_h']) * loonbao_ip._DOZE_NOD_FRAC)
            src_amp = amp_w / float(st2['scale'])
            # nod in SOURCE pixels is window-independent and fits the rigid band.
            self.assertLessEqual(src_amp * loonbao_ip._DOZE_NOD_SNAP_OVER, 68.0)
            self.assertGreaterEqual(loonbao_ip._DOZE_NOD_RIGID_SRC_Y, 946.0 + src_amp * loonbao_ip._DOZE_NOD_SNAP_OVER)

    def test_loonbao_idle_sign_has_own_caption_not_axi_minigame(self):
        from types import SimpleNamespace
        import main as _main
        class _Cap:
            def __init__(self): self.calls = []
            def sync(self, text, **kw): self.calls.append((text, kw))
        class _Gate:
            def pending(self, now): return False
        class _Playback:
            def sample(self, now): return '', None
        def _run(ip):
            self_ = SimpleNamespace(
                _sentence_playback=SimpleNamespace(sample=lambda now, speaking: ''),
                _ai_voice_level=0.0, sign_state='hold', _wake_gate=_Gate(),
                _task_active=False, cfg={'sign': {'caption': '无聊可以扫码/玩玩我的小游戏'}},
                _shift=SimpleNamespace(current=ip), _caption_window=_Cap())
            _main.PetWindow._sync_chat_caption(self_)
            return self_._caption_window.calls[-1]
        c_loon, kw_loon = _run('loonbao')
        c_axi, kw_axi = _run('axi')
        self.assertEqual(c_loon.replace('/', '\n'), '无聊可以扫码\n玩玩小游戏哦啊')
        self.assertNotIn('我的小游戏', c_loon)
        self.assertEqual(c_axi.replace('/', '\n'), '无聊可以扫码\n玩玩我的小游戏')
        self.assertTrue(kw_axi.get('fixed_lines'))
        src = (ROOT / 'main.py').read_text(encoding='utf-8')
        self.assertIn('Loonbao\'s own sign caption', src)

    def test_round27_typing_arm_stays_whole_for_every_key(self):
        """Round 27 + Round 28 (按鍵時肩膀圖層): typing arm whole/top-layer,
        shoulder NO longer allow-clipped, only the inner root ink is melted.

        Round 24/25 multiplied the WHOLE sleeve by ``_arm_allow_mask`` (hole
        over the background between torso flank and keyboard → severed far-key
        sleeves). Round 27 restricted that allow clip to the sleeve root
        (proj <= 72, fade to 104) — which left a notch / broken step on every
        key's shoulder contour, because the allow mask excludes body.png's ink
        band and the rotated sleeve's outer line sits 1-2 px outside the torso
        contour where the clip releases.

        Round 28:
        * ``_clip_arm_shoulder`` = ``_arm_melt_inner_root`` only: fades the
          INNER (chest-facing) sleeve half inside the body silhouette over the
          radial zone ``_ARM_INNER_MELT_ZONE_SRC`` from S; the OUTER edge and
          everything past the zone are untouched (no allow clip, no fade band
          → shoulder outline = the sleeve's own continuous ink contour).
        * for every tested key: pixels past the melt zone are pixel-identical
          to the pre-shoulder-step sprite; the outer side is never attenuated;
          the inner ink stub near the root IS attenuated; the limb stays ONE
          connected alpha component from shoulder to paw.
        """
        import inspect
        import math
        import cv2
        import animation_rig as rig
        rig_src = inspect.getsource(loonbao_ip._draw_rig_arm)
        rig_code = '\n'.join(l for l in rig_src.splitlines()
                             if not l.lstrip().startswith('#'))
        self.assertIn('_clip_arm_root', rig_code)
        self.assertIn('_clip_arm_shoulder', rig_code)
        self.assertNotIn('_clip_arm_sleeve', rig_code)   # round 27: retired
        # round 28: the old allow clip weights are gone from the shoulder step
        sh_src = inspect.getsource(loonbao_ip._clip_arm_shoulder)
        sh_code = '\n'.join(l for l in sh_src.splitlines()
                            if not l.lstrip().startswith('#'))
        self.assertNotIn('_ARM_SHOULDER_CLIP_SRC', sh_code)
        self.assertIn('_arm_melt_inner_root', sh_code)
        melt_src = inspect.getsource(loonbao_ip._arm_melt_inner_root)
        self.assertIn('_ARM_INNER_MELT_ZONE_SRC', melt_src)
        self.assertIn('_body_silhouette', melt_src)

        st = loonbao_ip._assets(315, 386, 255)
        st.pop('arm_allow_src', None)
        allow = loonbao_ip._arm_allow_mask(st)
        s, dx, dy = st['scale'], st['dx'], st['dy']
        kb = loonbao_ip._keyboard_prop_cfg()
        kw = max(8, int(round(255 * float(kb.get('scale_w', 0.56)))))
        kh = max(6, int(round(386 * float(kb.get('scale_h', 0.102)))))
        left = round(float(kb.get('x', 0.5)) * 255 - kw / 2.0)
        top = round(float(kb.get('y', 0.912)) * 386 - kh / 2.0)
        tpl = loonbao_ip._bone_arm_templates(st['meta'])
        # all 60 keys remain reachable (round 22: keyboard split left/right hand)
        for code, (u, v) in kb['key_centers'].items():
            side = 'right' if u >= 0.5 else 'left'
            S_src = rig.skeleton_arm(st['meta'], side)['shoulder']
            K_src = ((left + u * kw - dx) / s, (top + v * kh - dy) / s)
            self.assertLessEqual(math.hypot(K_src[0] - S_src[0], K_src[1] - S_src[1]),
                                 float(rig.TYPE_ARM_STYLE['max_reach_src']), code)
        # the 12 keys round 24/25 cut completely + near keys that used to work
        codes = ('KeyZ', 'ShiftLeft', 'ControlLeft', 'Tab', 'Backquote',
                 'CapsLock', 'KeyQ', 'KeyA', 'KeyW', 'Digit1', 'Digit2',
                 'MetaLeft', 'KeyM', 'KeyJ', 'KeyU', 'Space', 'Enter', 'KeyH')
        d0, d1 = loonbao_ip._ARM_INNER_MELT_ZONE_SRC
        sil = loonbao_ip._body_silhouette()
        for code in codes:
            u, v = kb['key_centers'][code]
            side = 'right' if u >= 0.5 else 'left'
            K_src = ((left + u * kw - dx) / s, (top + v * kh - dy) / s)
            S_src = rig.skeleton_arm(st['meta'], side)['shoulder']
            style = loonbao_ip._arm_out_style(st, rig.TYPE_ARM_STYLE, side)
            arr, (x0, y0), bones = tpl[side].render(S_src, K_src, side, press=0.0,
                                                    style=style)
            h_im, w_im = arr.shape[:2]
            pre = rig.reveal_straight_arm_root(
                arr, (x0, y0, w_im, h_im), tuple(float(q) for q in S_src),
                bones.get('pts'), pad_px=loonbao_ip._ARM_ROOT_PAD_PX,
                fade_px=loonbao_ip._ARM_ROOT_FADE_PX)
            pre = loonbao_ip._clip_arm_root(pre, (x0, y0, w_im, h_im), S_src,
                                            bones.get('pts'))
            prod = loonbao_ip._clip_arm_shoulder(pre, (x0, y0, w_im, h_im), S_src,
                                                 bones.get('pts'), allow)
            # chord frame (same frame as the melt zone)
            sx, sy = float(S_src[0]), float(S_src[1])
            ex, ey = float(bones['pts'][-1][0]), float(bones['pts'][-1][1])
            L = math.hypot(ex - sx, ey - sy)
            ux, uy = (ex - sx) / L, (ey - sy) / L
            xs = np.arange(x0, x0 + w_im, dtype=np.float32) + 0.5
            ys = np.arange(y0, y0 + h_im, dtype=np.float32) + 0.5
            px = xs[None, :] - sx
            py = ys[:, None] - sy
            d = np.sqrt(px * px + py * py)
            signed = ux * py - uy * px
            rx_ref, ry_ref = loonbao_ip._ARM_INNER_BODY_REF_SRC
            if (ex - sx) * (ry_ref - sy) - (ey - sy) * (rx_ref - sx) < 0.0:
                signed = -signed
            # (1) past the melt zone NOTHING is masked (no allow clip / fade band):
            # the sleeve is the untouched top-layer sprite.
            past = d >= d1 + 1.0
            self.assertTrue(np.array_equal(prod[past], pre[past]), code)
            # (2) the OUTER side of the sleeve is never attenuated either
            outer = signed < -2.0
            self.assertTrue(np.array_equal(prod[outer], pre[outer]), code)
            # (3) the inner ink stub near the root IS melted into the chest:
            # inner side inside the body silhouette has attenuated pixels in
            # the root zone (proj < 45), none on the outer side.
            silv = sil[y0:y0 + h_im, x0:x0 + w_im]
            inner_root = (signed > 1.0) & (d < 45.0) & (silv > 0.5) \
                & (pre[..., 3] > 40)
            self.assertTrue(inner_root.any(), code)
            self.assertTrue(bool((prod[..., 3][inner_root] < pre[..., 3][inner_root]).any()),
                            code)
            self.assertEqual(int((prod[..., 3].astype(np.int16)
                                  > pre[..., 3].astype(np.int16) + 1).sum()), 0, code)
            # (4) the limb is ONE connected alpha component, shoulder → paw
            kept = prod[..., 3] > 40
            _n, labels = cv2.connectedComponents(kept.astype(np.uint8),
                                                 connectivity=8)
            sh_lab = set(np.unique(labels[kept & (d < 40.0)])) - {0}
            paw_lab = set(np.unique(labels[kept & (d >= L)])) - {0}
            self.assertTrue(sh_lab, code)
            self.assertTrue(paw_lab, code)
            self.assertTrue(sh_lab & paw_lab, code)     # round 24/25 severed this
            self.assertGreater(int(kept.sum()), 26000, code)   # whole arm present (r44 slimmer: 0.75/1.05)

    def test_round26_doze_nod_head_stays_above_resting_arms(self):
        """Round 26 (打瞌睡時頭的圖層在上面): the whole head rides the doze nod
        straight down onto the resting arms, but the arm layer is painted after
        the body — the sleeves used to be drawn OVER the dropped chin/cheeks.

        Now, while the nod actually moves the head, the rest-arm sprites are
        multiplied by (1 - warped head mask): face + horn + the head's own ink
        outline stay on top, the arms disappear behind the head and reappear
        below the chin. Awake / deep-sleep (nod == 0) rendering is unchanged.
        """
        import inspect
        from unittest.mock import patch
        import cv2

        # -- head mask: face + horn + own outline in, torso / belly / legs out
        hm = loonbao_ip._body_head_mask()
        self.assertEqual(hm.shape, (1536, 1536))
        self.assertTrue(set(np.unique(hm).tolist()) <= {0, 1})
        self.assertEqual(int(hm[560, 758]), 1)     # face interior
        self.assertEqual(int(hm[300, 758]), 1)     # horn interior
        self.assertEqual(int(hm[942, 758]), 1)     # chin ink outline
        self.assertEqual(int(hm[1100, 758]), 0)    # belly / torso
        self.assertEqual(int(hm[1300, 758]), 0)    # lap / legs
        self.assertEqual(int(hm[100, 100]), 0)     # background

        # -- gate: only while dozing AND the nod actually moves the head
        self.assertFalse(loonbao_ip._doze_head_over_arms({'dozing': False, 'nod_px': 30.0}))
        self.assertFalse(loonbao_ip._doze_head_over_arms({'dozing': True, 'nod_px': 0.0}))
        self.assertTrue(loonbao_ip._doze_head_over_arms({'dozing': True, 'nod_px': 9.0}))
        rig_src = inspect.getsource(loonbao_ip._draw_rig_arm)
        self.assertIn('_rest_arm_under_doze_head', rig_src)
        self.assertIn('_doze_head_over_arms', rig_src)

        # -- rendered frames: peak of the first nod vs body/face-only ('back')
        def render(pet, now, stage='all'):
            with patch.object(loonbao_ip.time, 'monotonic', return_value=now):
                pm = QPixmap(315, 386); pm.fill(Qt.transparent)
                painter = QPainter(pm); render_loonbao(pet, painter, stage); painter.end()
            img = pm.toImage().convertToFormat(QImage.Format_RGBA8888)
            return np.frombuffer(img.constBits(), np.uint8,
                                 count=315 * 386 * 4).reshape(386, 315, 4).copy()

        pet = DummyPet(); pet.dozing = True
        loonbao_ip.random.seed(11)
        render(pet, 200.0)
        st = loonbao_ip._assets(315, 386, 255)
        t_peak = (loonbao_ip._DOZE_NOD_SLOW_S + loonbao_ip._DOZE_NOD_SNAP_S
                  + loonbao_ip._DOZE_NOD_SETTLE_S * 0.99)
        nod = loonbao_ip._doze_nod(st, t_peak, 0.0, loonbao_ip._sleep_nods(pet))
        self.assertGreater(nod, 8.0)
        band = (loonbao_ip._DOZE_NOD_RIGID_SRC_Y, loonbao_ip._DOZE_NOD_FIXED_SRC_Y)
        full = render(pet, 200.0 + t_peak, 'all')
        face_only = render(pet, 200.0 + t_peak, 'back')   # body + face layers, no arms
        with patch.object(loonbao_ip, '_doze_head_over_arms', lambda P: False):
            old = render(pet, 200.0 + t_peak, 'all')       # round-25 layering (bug)

        # warped head mask in cached-body coords -> window coords (drawn 1:1 at dx,dy)
        hmw = loonbao_ip._warped_head_mask(st, 0.0, nod, band)
        w = st['body'].width()
        self.assertEqual(hmw.shape, (w, w))
        self.assertGreater(float(hmw.max()), 0.999)
        ox, oy = int(round(st['dx'])), int(round(st['dy']))
        mask_win = np.zeros((386, 315), np.float32)
        ys0, xs0 = max(0, oy), max(0, ox)
        ye, xe = min(386, oy + w), min(315, ox + w)
        mask_win[ys0:ye, xs0:xe] = hmw[ys0 - oy:ye - oy, xs0 - ox:xe - ox]

        def diff(a, b):
            return np.abs(a.astype(np.int32) - b.astype(np.int32)).max(axis=2)

        core = cv2.erode((mask_win > 0.999).astype(np.uint8),
                         np.ones((5, 5), np.uint8)).astype(bool)
        self.assertGreater(int(core.sum()), 1500)
        # round 26: inside the nodded head footprint the frame is exactly the
        # body+face render — no arm / paw pixel is painted over the head.
        d_new = diff(full, face_only)
        self.assertEqual(int((d_new[core] > 6).sum()), 0)
        # round 47: the head + ALL facial layers are now ONE topmost group above
        # the arms (painted after _render_front), so even WITHOUT the round-26
        # arm-fade gate the face footprint stays exactly body+face — no arm
        # pixel can ever cover the face.  The old gate is kept as extra safety.
        d_old = diff(old, face_only)
        self.assertEqual(int((d_old[core] > 6).sum()), 0)
        # the arms are still drawn below the chin (not erased altogether)
        s, dx, dy = st['scale'], st['dx'], st['dy']
        y_a, y_b = int(dy + 1055 * s), int(dy + 1150 * s)
        x_a, x_b = int(dx + 512 * s), int(dx + 663 * s)
        below = diff(full, face_only)[y_a:y_b, x_a:x_b]
        self.assertGreater(int((below > 40).sum()), 80)
        # mask bottom sits just under the chin outline: arm cut ends above it
        ys_m = np.where((mask_win > 0.5).any(axis=1))[0]
        self.assertLess(int(ys_m.max()), int(dy + 1035 * s))
        # awake (not dozing) frame is completely untouched by the round-26 gate
        awake = DummyPet()
        loonbao_ip.random.seed(3)
        for ww, hh, cw in ((315, 386, 255), (360, 450, 291), (684, 836, 553)):
            stx = loonbao_ip._assets(ww, hh, cw)
            self.assertEqual(int(stx['body'].width()), int(stx['body'].height()))
            hm_s = loonbao_ip._body_head_mask_scaled(stx['body'].width())
            self.assertEqual(hm_s.shape, (stx['body'].width(),) * 2)
            self.assertGreater(float(hm_s.max()), 0.99)
        # Gate is purely nod driven: zero nod -> False. Round 30 deep sleep now
        # droops the head (nod > 0), so the deep-sleep pose also keeps the head
        # layer above the resting arms.
        self.assertFalse(loonbao_ip._doze_head_over_arms(
            {'dozing': True, 'nod_px': 0.0, 'sleep_deep': 1.0}))
        self.assertTrue(loonbao_ip._doze_head_over_arms(
            {'dozing': True, 'nod_px': 6.0, 'sleep_deep': 1.0}))

    def test_round30_doze_gradual_eyes_deep_sleep_breathing_and_wake(self):
        from unittest.mock import patch
        import loonbao_expression as lbe
        st = loonbao_ip._assets(315, 386, 255)
        p1 = loonbao_ip._DOZE_NOD_SLOW_S + loonbao_ip._DOZE_NOD_SNAP_S      # 1.46
        p2 = loonbao_ip._DOZE_NOD_PERIOD + p1                               # 4.06
        self.assertAlmostEqual(p1, 1.46, places=3)
        self.assertAlmostEqual(p2, 4.06, places=3)
        t_deep = loonbao_ip._DOZE_NOD_COUNTS[0] * loonbao_ip._DOZE_NOD_PERIOD
        self.assertAlmostEqual(t_deep, 10.4, places=3)
        ph = loonbao_ip._SLEEP_BREATH_PERIOD

        # --- dozing: graded procedural eyes 0 -> 80 % (nod 1) -> 100 % (nod 2) ---
        p = DummyPet(); p.dozing = True
        def params(now):
            with patch.object(loonbao_ip.time, 'monotonic', return_value=now):
                return loonbao_ip._scene_params(p, st, now)
        P0 = params(300.0)
        self.assertTrue(P0['dozing'])
        self.assertAlmostEqual(P0['expr']['eye_lid'], 0.0, places=3)
        self.assertTrue(P0['expr'].get('procedural_eyes'))
        self.assertEqual(P0['expr']['scene'], 'sleep')
        P1 = params(300.0 + p1)
        self.assertAlmostEqual(P1['expr']['eye_lid'], 0.80, places=3)
        self.assertTrue(P1['expr'].get('procedural_eyes'))
        P15 = params(300.0 + 3.0)
        self.assertAlmostEqual(P15['expr']['eye_lid'], 0.80, places=3)
        P2 = params(300.0 + p2)
        self.assertAlmostEqual(P2['expr']['eye_lid'], 1.0, places=3)
        self.assertEqual(P2['expr']['eyes'], 'eyes_sleepy')   # deep not yet
        P9 = params(300.0 + 9.5)
        self.assertAlmostEqual(P9['expr']['eye_lid'], 1.0, places=3)

        # --- deep sleep: head droops + tilted + slow breathing oscillation ---
        t0 = 300.0 + t_deep
        Pa = params(t0 + 0.25 * ph)     # breath = +1
        Pb = params(t0 + 0.75 * ph)     # breath = -1
        self.assertGreater(Pa['sleep_deep'], 0.99)
        self.assertEqual(Pa['expr']['eyes'], 'eyes_sleep')
        self.assertEqual(Pa['expr']['mouth'], 'mouth_doze')
        self.assertAlmostEqual(Pa['expr']['eye_lid'], 1.0, places=3)
        char_h = float(st['char_h'])
        droop = char_h * loonbao_ip._SLEEP_DROOP_FRAC
        breath = char_h * loonbao_ip._SLEEP_BREATH_FRAC
        self.assertGreater(Pa['nod_px'], droop + breath * 0.9)
        self.assertLess(Pb['nod_px'], droop - breath * 0.9)
        self.assertAlmostEqual(Pa['nod_px'] - Pb['nod_px'], 2.0 * breath, delta=0.2)
        self.assertAlmostEqual(Pa['sway_deg'], loonbao_ip._SLEEP_TILT_DEG + loonbao_ip._SLEEP_BREATH_DEG, delta=0.05)
        self.assertAlmostEqual(Pb['sway_deg'], loonbao_ip._SLEEP_TILT_DEG - loonbao_ip._SLEEP_BREATH_DEG, delta=0.05)
        self.assertEqual(Pa['nod_band'], (loonbao_ip._DOZE_NOD_RIGID_SRC_Y, loonbao_ip._DOZE_NOD_FIXED_SRC_Y))
        self.assertTrue(loonbao_ip._doze_head_over_arms(Pa))

        # --- wake-up clock: starts when dozing ends, runs 2 frames, then stops ---
        w = DummyPet()
        self.assertEqual(loonbao_ip._wake_state(w, 10.0, True), -1.0)
        self.assertEqual(loonbao_ip._wake_state(w, 10.5, True), -1.0)
        self.assertEqual(loonbao_ip._wake_state(w, 20.0, False), 0.0)
        self.assertAlmostEqual(loonbao_ip._wake_state(w, 20.3, False), 0.3, places=5)
        f = loonbao_ip._WAKE_FRAME_S
        self.assertAlmostEqual(loonbao_ip._wake_state(w, 20.0 + f + 0.05, False), f + 0.05, places=5)
        self.assertEqual(loonbao_ip._wake_state(w, 20.0 + loonbao_ip._WAKE_TOTAL_S + 0.01, False), -1.0)
        self.assertEqual(loonbao_ip._wake_state(w, 21.0, False), -1.0)
        # a new doze aborts the running wake animation (clock restarts on wake)
        w2 = DummyPet()
        loonbao_ip._wake_state(w2, 30.0, True)
        self.assertEqual(loonbao_ip._wake_state(w2, 31.0, False), 0.0)
        self.assertEqual(loonbao_ip._wake_state(w2, 31.2, True), -1.0)
        self.assertEqual(loonbao_ip._wake_state(w2, 31.3, False), 0.0)
        self.assertEqual(loonbao_ip._wake_state(w2, 40.0, False), -1.0)

        # --- two wake frames: barely-open eyes glance left / right + "?" ---
        args = dict(dozing=False, sleep_deep=0.0, speaking=0.0, music=0.0, dizzy=False)
        wp = DummyPet()
        ex0 = lbe.resolve_expression(wp, 50.0, wake_t=0.10, **args)
        self.assertEqual((ex0['scene'], ex0['label'], ex0['wake_frame']), ('wake', 'wake:0', 0))
        self.assertEqual((ex0['fx'], ex0['mouth']), ('question', 'mouth_sleepy'))
        self.assertTrue(ex0['procedural_eyes'])
        self.assertEqual(ex0['eye_gaze'], (-0.85, 0.0))
        self.assertGreater(ex0['eye_lid'], 0.6)
        ex1 = lbe.resolve_expression(wp, 50.0, wake_t=f + 0.10, **args)
        self.assertEqual((ex1['scene'], ex1['label'], ex1['wake_frame']), ('wake', 'wake:1', 1))
        self.assertEqual(ex1['eye_gaze'], (0.85, 0.0))
        self.assertEqual(ex1['fx'], 'question')
        self.assertLess(ex1['eye_lid'], 0.45)
        self.assertLess(ex1['eye_lid'], ex0['eye_lid'])
        exn = lbe.resolve_expression(wp, 50.0, wake_t=loonbao_ip._WAKE_TOTAL_S + 0.01, **args)
        self.assertEqual(exn['scene'], 'idle')
        self.assertFalse(exn.get('procedural_eyes', False))
        self.assertEqual(lbe._WAKE_TOTAL_S, loonbao_ip._WAKE_TOTAL_S)
        self.assertEqual(lbe._WAKE_FRAME_S, loonbao_ip._WAKE_FRAME_S)

        # --- renderer smoke: doze frames, deep-sleep breathing, wake frames ---
        def render(pet, now):
            with patch.object(loonbao_ip.time, 'monotonic', return_value=now):
                pm = QPixmap(315, 386); pm.fill(Qt.transparent)
                painter = QPainter(pm); render_loonbao(pet, painter); painter.end()
            img = pm.toImage().convertToFormat(QImage.Format_RGBA8888)
            return np.frombuffer(img.constBits(), np.uint8,
                                 count=315 * 386 * 4).reshape(386, 315, 4).copy()
        pet = DummyPet(); pet.dozing = True
        r0 = render(pet, 500.0)
        r1 = render(pet, 500.0 + p1)
        r2 = render(pet, 500.0 + p2)
        ra = render(pet, 500.0 + t_deep + 0.25 * ph)
        rb = render(pet, 500.0 + t_deep + 0.75 * ph)
        for tag, arr in (('lid0', r0), ('nod1', r1), ('nod2', r2), ('deep+', ra), ('deep-', rb)):
            self.assertGreater(int((arr[..., 3] > 100).sum()), 8000, tag)
        # nod1 (eyes 80 % closed) differs from the start frame in the eye area
        eye_d = np.abs(r1[170:235, 85:235, 3].astype(int) - r0[170:235, 85:235, 3].astype(int))
        self.assertGreater(int((eye_d > 20).sum()), 150)
        # slow breathing: the two opposite breath phases differ around the head
        br_d = np.abs(ra[..., 3].astype(int) - rb[..., 3].astype(int))
        self.assertGreater(int((br_d > 8).sum()), 200)
        # user input / timeout ends the sleep -> wake frames -> back to normal
        pet.dozing = False
        T = 500.0 + t_deep + ph
        w0 = render(pet, T)
        w1 = render(pet, T + f + 0.10)
        w2 = render(pet, T + loonbao_ip._WAKE_TOTAL_S + 0.30)
        for tag, arr in (('wake0', w0), ('wake1', w1), ('normal', w2)):
            self.assertGreater(int((arr[..., 3] > 100).sum()), 8000, tag)
        # the two wake frames differ (glance left vs right + eyelids opening)
        wd = np.abs(w0[..., 3].astype(int) - w1[..., 3].astype(int))
        self.assertGreater(int((wd > 8).sum()), 150)
        # after the wake animation the normal idle face returns (no "?" fx)
        self.assertFalse(bool((w0 - w2)[..., 3].sum() == 0))

    def test_round33_tongue_closed_smile_and_dizzy_right_arm_no_gap(self):
        """Round 33: ① 吐舌頭＝「閉嘴微笑弧線」＋大舌頭（用戶：嘴巴是微笑，不要張嘴；暗色透鏡/張口都不行）;
        ② 暈頭抱頭時畫面右邊手臂內側墨線要壓在身體剪影內（腋下不再露背景縫）."""
        from PIL import Image as _Im
        import animation_rig as rig
        # --- ① mouth_wink_tongue.png = closed-smile arc (mouth_neutral) + tongue
        #     (round 35 shortened the tongue to half & widened the root to the tongue width) ---
        d = ROOT / 'assets/ips/loonbao/expr'
        arr = np.asarray(_Im.open(d / 'mouth_wink_tongue.png').convert('RGBA')).astype(int)
        al = arr[..., 3] > 128
        ys, xs = np.nonzero(al)
        # round 35 short tongue: tip ends ~y 944 (round 33's long tongue hung to y 1024)
        self.assertGreaterEqual(int(ys.max()), 934)
        self.assertLessEqual(int(ys.max()), 952)
        # the top is the thin smile arc (~y 844), not a dark lens/open mouth (y<=820)
        self.assertGreaterEqual(int(ys.min()), 838)
        self.assertLessEqual(int(ys.min()), 850)
        # smile arc spans ~172 px at its row, but right below it only the tongue remains
        span_rows = al.sum(axis=1)
        self.assertGreaterEqual(int(span_rows[840:873].max()), 155)
        self.assertLessEqual(int(span_rows[840:873].max()), 192)
        self.assertLessEqual(int(span_rows[876:921].max()), 115)   # no open-mouth cavity
        # closed smile = thin ink line only (open-mouth art had dark ~18500, lens ~10200)
        dark = (arr[..., 0] < 70) & (arr[..., 1] < 60) & (arr[..., 2] < 50) & al
        self.assertLessEqual(int(dark.sum()), 8000)
        self.assertLessEqual(int(dark[800:876].sum()), 3500)
        self.assertLessEqual(int(dark[876:921].sum(axis=1).max()), 60)
        # pink tongue kept (round 35 short tongue: ~5100 px; round 33 long tongue was ~9000)
        pink = (arr[..., 0] > 200) & (arr[..., 1] < 170) & (arr[..., 2] < 170) & al
        self.assertGreater(int(pink.sum()), 4000)
        self.assertLess(int(pink.sum()), 6000)

        # --- ② hold-head arm arc sagitta cap -> right sleeve hugs the torso ---
        self.assertEqual(float(rig.HUG_ARM_STYLE.get('arc_bow_max_src', 0.0)), 56.0)
        self.assertEqual(float(rig.BONE_ARM_STYLE.get('arc_bow_max_src', -1.0)), 0.0)
        meta = loonbao_ip._load_meta()
        tpls = loonbao_ip._hug_arm_templates(meta)
        sil = loonbao_ip._body_silhouette() > 0.5
        right_edge = {}
        for y in range(780, 1000):
            r = 768
            while r < sil.shape[1] - 1 and sil[y, r + 1]:
                r += 1
            right_edge[y] = r
        style = rig.HUG_ARM_STYLE
        bows = {}
        for dy in (0.0, -8.0, -15.0, -22.0):
            for side in ('left', 'right'):
                S = tuple(float(v) for v in rig.hug_shoulder(meta, side, style))
                K, fdeg, eoff = rig.hug_bone_params(meta, side, 1.0, style=style,
                                                    hold_offset=(0.0, dy))
                arr_u8, (x0, y0), b = tpls[side].render(
                    S, K, side, style=style, finger_deg=fdeg, elbow_offset=eoff)
                c = b['W_sleeve'] - b['S']
                L = float(np.hypot(*c))
                uc = c / L
                no = np.array([-uc[1], uc[0]])
                if no[0] * (-1.0 if side == 'left' else 1.0) < 0:
                    no = -no
                bow = float(((b['pts'] - b['S']) @ no).max())
                bows.setdefault(side, []).append(bow)
                self.assertLessEqual(bow, 56.5, (side, dy))
                if side == 'right':
                    h_im, w_im = arr_u8.shape[:2]
                    arr_u8 = rig.reveal_straight_arm_root(
                        arr_u8, (x0, y0, w_im, h_im), S, b.get('pts'),
                        pad_px=0.0, fade_px=8.0)
                    arr_u8 = rig.hide_hug_inner_root(
                        arr_u8, (x0, y0, w_im, h_im), sil.astype(np.float32),
                        S, K, side, style['hug_inner_hide_zone_src'][side])
                    a = arr_u8[..., 3] > 128
                    for y in range(860, 961, 5):
                        ry = y - y0
                        xs_a = np.nonzero(a[ry])[0]
                        self.assertGreater(len(xs_a), 0, (dy, y))
                        inner = x0 + int(xs_a.min())
                        # right sleeve inner ink must sit INSIDE the torso edge
                        self.assertGreaterEqual(right_edge[y] - inner, 4,
                                                ('gap at right armpit', dy, y, inner, right_edge[y]))
        # both arms now bow within a few px of each other (was 53 vs 85)
        self.assertLessEqual(abs(max(bows['left']) - max(bows['right'])), 8.0)

    def test_round36_dizzy_right_arm_hugs_cheek_when_leaning(self):
        """Round 36: 暈頭抱頭＋大傾斜（摸鼠傾 12° ＋ 暈眩 5.5°＝−17.5°）＋最大點頭位移時，
        畫面右臂內緣必須貼住臉頰、不能露背景縫。
        根因：`_dizzy_hold_offset_src` 舊公式 R(-ang)·(0,nod)/scale 在軀干座標系又轉了一次；
        頭部在螢幕上是 R(ang)·(0,nod/s)，掌心卻被送成垂直向上 → 右掌相對頭偏右最多 ~14 源px，
        臉頰與右臂之間露出背景細縫。修正後掌心位移＝(0, nod/scale)（純軀干垂直），
        這裡以 684×836 窗（bob 依 scale 放大成 315 默認窗相同的源px 振幅）逐列掃描 alpha，
        要求臉頰列（源 y 572–760）在右側 src x 690–1260 內只有單一連續前景、沒有任何背景夾縫。"""
        import math
        from unittest.mock import patch
        W, H, CW = 684, 836, 553
        st = loonbao_ip._assets(W, H, CW)
        sc, dx, dy = st['scale'], st['dx'], st['dy']
        st315 = loonbao_ip._assets(315, 386, 255)
        bob = loonbao_ip._DIZZY_BOB_PX * (sc / st315['scale'])
        x0 = max(0, int(dx + 690 * sc))
        x1 = min(W, int(dx + 1260 * sc))

        def render(angle, phase):
            pet = DummyPet(W, H, CW)
            pet._loonbao_force_dizzy = True
            pet._loonbao_force_dizzy_phase = phase
            pet._loonbao_force_dizzy_raise = 1.0
            with patch.object(loonbao_ip, '_lean_angle', lambda st_, P: angle), \
                 patch.object(loonbao_ip, '_DIZZY_BOB_PX', bob):
                pm = QPixmap(W, H); pm.fill(Qt.transparent)
                painter = QPainter(pm); render_loonbao(pet, painter); painter.end()
            img = pm.toImage().convertToFormat(QImage.Format_RGBA8888)
            bpl = img.bytesPerLine()
            buf = np.frombuffer(img.constBits(), np.uint8, count=bpl * H)
            return buf.reshape(H, bpl)[:, :W * 4].reshape(H, W, 4).copy()

        for angle in (-17.5, -6.0):
            for phase in (-math.pi / 2, math.pi / 2, math.pi):
                a = render(angle, phase)
                solid = a[..., 3] > 40
                for sy in range(572, 761, 2):
                    py = int(round(dy + sy * sc))
                    if py < 0 or py >= H:
                        continue
                    xs = np.nonzero(solid[py, x0:x1])[0]
                    if len(xs) == 0:
                        continue
                    runs = []
                    s = prev = xs[0]
                    for x in xs[1:]:
                        if x - prev > 1:
                            runs.append((s, prev)); s = x
                        prev = x
                    runs.append((s, prev))
                    gaps = [runs[i + 1][0] - runs[i][1] - 1 for i in range(len(runs) - 1)]
                    self.assertFalse(any(g >= 1 for g in gaps),
                                     ('right cheek/arm gap', angle, phase, sy, gaps))

    def test_round37_hug_rig_paw_and_right_shoulder_cheek_overlap(self):
        """Round 37: ①「兩隻手掌的拇指變形、線條順一下」→ 抱頭改用專用 hug_rig 手繪爪
        （左右鏡像、三指＋朝向臉頰的圓潤拇指、單一連續墨線、tip_src 對稱 1540）；
        ②「面對畫面的右手肩膀不要有縫、稍微調高一點遮住一點點臉」→ 右臂 per-side style
        （hug_shoulder 988、reach_out −12）後，直立抱頭姿態下右袖內緣對臉頰的重疊量
        （身體輪廓邊緣 − 臂內緣）在頰列 580–880 與左臂相差 ≤14 源px 且每列 ≥22 源px
        （修正前右臂 640–760 只有 2–24、比左臂少 20–30）。"""
        meta = loonbao_ip._load_meta()
        rig_ = loonbao_ip.rig
        # ① hug_rig variant present for both sides, symmetric mirror pair
        for side in ('left', 'right'):
            hv = meta['arms'][side]['variants'].get('hug_rig')
            self.assertIsNotNone(hv, side)
            self.assertEqual(hv['file'], f'arm_{side}_hug_rig.png')
            self.assertTrue((loonbao_ip._IP_DIR / hv['file']).is_file())
        hl = meta['arms']['left']['variants']['hug_rig']
        hr = meta['arms']['right']['variants']['hug_rig']
        self.assertAlmostEqual(hl['tip_src'][0] + hr['tip_src'][0], 1540.0, delta=0.5)  # MIRROR_SUM
        self.assertAlmostEqual(hl['tip_src'][1], hr['tip_src'][1], delta=0.01)
        loonbao_ip._HUG_ARM_TEMPLATES = None
        tpls = loonbao_ip._hug_arm_templates(meta)
        for side in ('left', 'right'):
            hv = meta['arms'][side]['variants']['hug_rig']
            self.assertAlmostEqual(tpls[side].wc, float(hv['wrist_center']), places=3)
            self.assertEqual(tpls[side].wr, int(hv['wrist_row']))
        # paw_tip (canvas px relative to bbox left / hy0=wr-14): explicit tip_src honoured
        self.assertAlmostEqual(tpls['left'].paw_tip[0], 657.0 - 539, delta=0.01)
        self.assertAlmostEqual(tpls['right'].paw_tip[0], 883.0 - 828, delta=0.01)
        self.assertAlmostEqual(tpls['left'].paw_tip[1], 1320.5 - 935 - (283 - 14), delta=0.01)
        # ② per-side hold-head style: left (reference) untouched, right shoulder up 8 px & inward
        st_l = rig_.hug_side_style(rig_.HUG_ARM_STYLE, 'left')
        st_r = rig_.hug_side_style(rig_.HUG_ARM_STYLE, 'right')
        self.assertEqual(st_l['hug_anchor_drop_src'], 26.0)
        self.assertEqual(st_l['hug_reach_out_src'], 6.0)
        self.assertEqual(st_r['hug_anchor_drop_src'], 18.0)
        self.assertEqual(st_r['hug_reach_out_src'], -12.0)
        self.assertEqual(st_r['hug_reach_up_src'], 42.0)
        self.assertEqual(tuple(rig_.hug_shoulder(meta, 'left', rig_.HUG_ARM_STYLE)), (591.0, 996.0))
        self.assertEqual(tuple(rig_.hug_shoulder(meta, 'right', rig_.HUG_ARM_STYLE)), (948.0, 988.0))
        # cheek overlap: body contour edge − sleeve inner edge, upright hold pose (t=1)
        sil = loonbao_ip._body_silhouette() > 0.5
        hh, ww = sil.shape
        Ledge, Redge = {}, {}
        for y in range(400, hh):
            xs = np.nonzero(sil[y])[0]
            if len(xs):
                Ledge[y] = int(xs.min()); Redge[y] = int(xs.max())
        ov = {}
        for side in ('left', 'right'):
            S = tuple(float(v) for v in rig_.hug_shoulder(meta, side, rig_.HUG_ARM_STYLE))
            K, fdeg, eoff = rig_.hug_bone_params(meta, side, 1.0, style=rig_.HUG_ARM_STYLE)
            arr, (x0, y0), b = tpls[side].render(S, K, side, style=rig_.HUG_ARM_STYLE,
                                                 finger_deg=fdeg, elbow_offset=eoff)
            h, w = arr.shape[:2]
            arr = rig_.reveal_straight_arm_root(
                arr, (x0, y0, w, h), S, b.get('pts'),
                pad_px=loonbao_ip._ARM_ROOT_PAD_PX, fade_px=loonbao_ip._ARM_ROOT_FADE_PX)
            arr = rig_.hide_hug_inner_root(
                arr, (x0, y0, w, h), sil.astype(np.float32), S, K, side,
                rig_.HUG_ARM_STYLE['hug_inner_hide_zone_src'][side])
            solid = arr[..., 3] > 128
            ov[side] = {}
            for y in range(580, 881, 20):
                xs = np.nonzero(solid[y - y0])[0]
                self.assertGreater(len(xs), 0, (side, y))
                if side == 'right':
                    ov[side][y] = Redge[y] - (x0 + int(xs.min()))
                else:
                    ov[side][y] = (x0 + int(xs.max())) - Ledge[y]
        for y in range(580, 881, 20):
            self.assertGreaterEqual(ov['right'][y], 22, ('right sleeve cheek overlap too small', y, ov['right'][y]))
            self.assertGreaterEqual(ov['right'][y], ov['left'][y] - 14,
                                    ('right sleeve hugs cheek less than left', y, ov['left'][y], ov['right'][y]))

    def test_round35_wink_tongue_short_and_root_as_wide_as_tongue(self):
        """Round 35: 主吐舌 mouth_wink_tongue.png（wink/curious 共用）——用戶「舌頭收回去些，長度少一半」
        後再要求「這個表情舌根要寬一些，和舌頭一樣寬」：閉嘴微笑弧線（mouth_neutral）保持不變；
        舌頭自弧線下伸出的可見長度只剩一半（~76px，舌尖底 y≈944）；舌根列與舌身列同寬（直邊、
        不呈上窄下寬梯形）。"""
        from PIL import Image as _Im
        d = ROOT / 'assets/ips/loonbao/expr'
        arr = np.asarray(_Im.open(d / 'mouth_wink_tongue.png').convert('RGBA')).astype(int)
        al = arr[..., 3] > 128
        ys, xs = np.nonzero(al)
        # short tongue: same tip height as round 35 squash (old round-33 tongue hung to y 1024)
        self.assertGreaterEqual(int(ys.max()), 936)
        self.assertLessEqual(int(ys.max()), 950)
        # visible length below the smile arc centre (~y 868) is about half of the old ~156 px
        self.assertLessEqual(int(ys.max()) - 868, 80)
        # root row (right under the arc) and the straight tongue body share one width
        # (old r33 flare: root 40 px wide vs body 52 px -> trapezoid; round 35: both ~52+2*ink)
        w_root = int(al[872].sum())
        body = [int(al[y].sum()) for y in range(882, 921)]
        self.assertGreaterEqual(w_root, 95)
        self.assertLessEqual(max(body) - min(body), 2)
        self.assertLessEqual(abs(w_root - max(body)), 4)
        # straight vertical sides: root & body cover the same x extent (704..806)
        for y in (872, 885, 900, 915):
            r = np.nonzero(al[y])[0]
            self.assertGreaterEqual(int(r.min()), 698)
            self.assertLessEqual(int(r.max()), 812)
            self.assertLessEqual(int(r.max()) - int(r.min()) + 1, 108)
        # closed smile arc kept: every opaque mouth_neutral pixel is still opaque here
        # (the arc stays on top; the tongue only hangs below it)
        neutral = np.asarray(_Im.open(d / 'mouth_neutral.png').convert('RGBA')).astype(int)
        arc = neutral[..., 3] > 128
        self.assertEqual(int((arc & ~al).sum()), 0)
        # no dark mouth cavity / lens above the arc zone (round 35 dark ink only ~4300 px total)
        dark = (arr[..., 0] < 70) & (arr[..., 1] < 60) & (arr[..., 2] < 50) & al
        self.assertLessEqual(int(dark.sum()), 5000)
        self.assertLessEqual(int(dark[876:921].sum(axis=1).max()), 40)

    def test_round42_open_shoulder_and_wrist_join(self):
        """Round 42（「肩部也不是封閉線條」「肩膀部位不要出身體外」）: 封閉肩帽退休、開放式袖根回歸。

        TYPE / MOUSE 的 root_cap 全部關閉（r38–r41 的封閉膠囊肩帽下線）。打字袖管回到
        開放式管口：S 處方形起點由 reveal_straight_arm_root(pad0 / fade8) 羽化、前
        _ARM_ROOT_CLIP_LEN_SRC(=8) src 以身體剪影硬裁（肩膀不出身體外）、內側墨線由
        _clip_arm_shoulder → _arm_melt_inner_root(15→75) 融進胸口黃色；肩部沒有封閉
        弧線，S 後方（proj<0）沒有像素。手＋袖是一張連續輪廓（單一連通域）。"""
        import inspect
        import cv2
        import animation_rig as rig
        for name, base in (('TYPE', rig.TYPE_ARM_STYLE), ('MOUSE', rig.MOUSE_ARM_STYLE)):
            self.assertFalse(base.get('root_cap', False), name)
        self.assertFalse(rig.BONE_ARM_STYLE.get('root_cap', False))
        self.assertEqual(float(loonbao_ip._ARM_ROOT_CLIP_LEN_SRC), 8.0)
        for fn in (loonbao_ip._draw_rig_arm, loonbao_ip._draw_mouse_arm):
            src = inspect.getsource(fn)
            code = '\n'.join(l for l in src.splitlines() if not l.lstrip().startswith('#'))
            self.assertIn("out_style.get('root_cap')", code)
            self.assertLess(code.index("out_style.get('root_cap')"),
                            code.index('reveal_straight_arm_root'))
            self.assertIn('_clip_arm_root(', code)
        self.assertIn('_clip_arm_shoulder(', inspect.getsource(loonbao_ip._draw_rig_arm))
        self.assertIn('_arm_melt_inner_root', inspect.getsource(loonbao_ip._clip_arm_shoulder))

        st = loonbao_ip._assets(315, 386, 255)
        s, dx, dy = st['scale'], st['dx'], st['dy']
        kb = loonbao_ip._keyboard_prop_cfg()
        kw = max(8, int(round(255 * float(kb.get('scale_w', 0.56)))))
        kh = max(6, int(round(386 * float(kb.get('scale_h', 0.102)))))
        left = round(float(kb.get('x', 0.5)) * 255 - kw / 2.0)
        top = round(float(kb.get('y', 0.912)) * 386 - kh / 2.0)
        tpl = loonbao_ip._bone_arm_templates(st['meta'])
        sil = loonbao_ip._body_silhouette()
        cases = (('right', 'KeyS'), ('right', 'KeyE'), ('right', 'KeyQ'),
                 ('left', 'KeyJ'), ('left', 'Backspace'))
        for side, key in cases:
            u, v = kb['key_centers'][key]
            K_src = ((left + u * kw - dx) / s, (top + v * kh - dy) / s)
            S_src = rig.skeleton_arm(st['meta'], side)['shoulder']
            style = loonbao_ip._arm_out_style(st, rig.TYPE_ARM_STYLE, side)
            arr, (x0, y0), b = tpl[side].render(S_src, K_src, side, press=0.0, style=style,
                                               finger_deg=0.0)
            h_im, w_im = arr.shape[:2]
            rect = (x0, y0, w_im, h_im)
            a_raw = arr[..., 3].astype(np.int32).copy()
            S = np.asarray(b['S'], dtype=np.float64)
            pts = np.asarray(b['pts'], dtype=np.float64)
            arr = rig.reveal_straight_arm_root(arr, rect, tuple(float(q) for q in S), pts,
                                               pad_px=loonbao_ip._ARM_ROOT_PAD_PX,
                                               fade_px=loonbao_ip._ARM_ROOT_FADE_PX)
            arr = loonbao_ip._clip_arm_root(arr, rect, S, pts)
            arr = loonbao_ip._clip_arm_shoulder(arr, rect, S, pts, None)
            d0 = pts[-1] - pts[0]
            d0 = d0 / max(1e-9, float(np.hypot(d0[0], d0[1])))
            ys = np.arange(y0, y0 + h_im, dtype=np.float32) + 0.5
            xs = np.arange(x0, x0 + w_im, dtype=np.float32) + 0.5
            px = xs[None, :] - np.float32(S[0])
            py = ys[:, None] - np.float32(S[1])
            proj = px * np.float32(d0[0]) + py * np.float32(d0[1])
            perp = px * np.float32(-d0[1]) + py * np.float32(d0[0])
            al = arr[..., 3].astype(np.int32)
            # (1) open root: nothing behind S (no closed cap / capsule)
            self.assertEqual(int(al[proj < -1.0].max()), 0, (side, key, 'closed cap behind S'))
            # (2) soft root feather, then the sleeve is fully opaque top layer
            c2 = al[(np.abs(proj - 2.0) < 1.0) & (np.abs(perp) < 6.0)]
            c30 = al[(np.abs(proj - 30.0) < 1.5) & (np.abs(perp) < 6.0)]
            self.assertLess(int(c2.max()) if c2.size else 0, 200, (side, key, 'root not feathered'))
            self.assertGreaterEqual(int(c30.max()) if c30.size else 0, 250, (side, key, 'sleeve not opaque'))
            # (3) silhouette clip of the root window (soft multiply by body sil):
            #     outside the silhouette the root is (near) zero — 肩膀不出身體外
            silv = sil[y0:y0 + h_im, x0:x0 + w_im]
            z = (proj > 0.0) & (proj <= 8.0) & (silv < 0.05)
            self.assertLessEqual(int(al[z].max()) if z.any() else 0, 40, (side, key, 'root outside body'))
            zin = (proj > 4.0) & (proj <= 8.0) & (silv > 0.95) & (np.abs(perp) < 6.0)
            if zin.any():
                self.assertGreaterEqual(int(al[zin].max()), 150, (side, key, 'root inside body missing'))
            # (4) inner ink melts into the chest over the radial zone 15->75 from S
            #     while the outer ink stays opaque: final alpha == raw × (1 − zone×inner)
            #     inside the body (same formula contract as _arm_melt_inner_root).
            kx, ky = float(pts[-1][0] - S[0]), float(pts[-1][1] - S[1])
            klen = float(np.hypot(kx, ky))
            rx_ref, ry_ref = loonbao_ip._ARM_INNER_BODY_REF_SRC
            if kx * (ry_ref - S[1]) - ky * (rx_ref - S[0]) < 0.0:
                kx, ky = -kx, -ky
            signed = (np.float32(kx) * py - np.float32(ky) * px) * np.float32(1.0 / max(1e-6, klen))
            drad = np.sqrt(px * px + py * py)
            m0, m1 = loonbao_ip._ARM_INNER_MELT_ZONE_SRC
            soft = float(loonbao_ip._ARM_INNER_MELT_SOFT_SRC)
            inner = np.clip(signed / np.float32(soft) + 0.5, 0.0, 1.0)
            t = np.clip((drad - np.float32(m0)) / np.float32(m1 - m0), 0.0, 1.0)
            zone = 1.0 - (t * t * (np.float32(3.0) - np.float32(2.0) * t))
            keep_exp = 1.0 - zone * inner
            chk = (silv > 0.95) & (proj > 9.0) & (a_raw > 0)
            diff = np.abs(al[chk] - a_raw[chk] * keep_exp[chk])
            self.assertLessEqual(float(diff.max()), 6.0, (side, key, 'melt contract broken', float(diff.max())))
            # outer half stays fully opaque near the shoulder; inner half is visibly melted there
            ink_band = (np.abs(np.abs(perp) - np.float32(float(b['sleeve_half_root_src']) * 0.9)) < 5.0) & (silv > 0.95) & (a_raw > 0)
            outer_near = ink_band & (signed < -0.6) & (drad > 48.0) & (drad < 64.0) & (proj > 10.0) & (a_raw >= 128)
            inner_near = ink_band & (signed > 0.6) & (drad > 48.0) & (drad < 64.0) & (proj > 10.0) & (a_raw >= 128)
            if outer_near.any():
                self.assertLessEqual(float(np.abs(al[outer_near] - a_raw[outer_near]).max()), 2.0,
                                     (side, key, 'outer ink changed'))
            if inner_near.any() and outer_near.any():
                self.assertLess(float(al[inner_near].mean()), float(a_raw[inner_near].mean()) - 30.0,
                                (side, key, 'inner ink not melted near shoulder'))
            # (5) sleeve + open palm: ONE connected alpha component (手與手臂連起來)
            kept = al > 40
            n_lab, _labels = cv2.connectedComponents(kept.astype(np.uint8), connectivity=8)
            self.assertEqual(n_lab - 1, 1, (side, key, 'arm + palm severed'))

    def test_round39_typing_vertical_paw_and_long_reach_on_top(self):
        """Round 39（手指是平的往下方向＋手變長時保持圖層在上面）＋ Round 42 手袖一體:

        ① 打字爪維持 rest 原畫的「平的往下」方向（finger_deg == 0），只有袖管直線對準
           按鍵；手掌是原畫開口爪（無球節、無圓頂），袖管沿同一條弦線穿過手腕樞紐 W
           再往前延伸 wrist_join_ov（wrist_join_open）墊在爪下，彎折手腕外彎的楔形
           缺口由袖管自己補滿，手＋袖輪廓連續、沒有封閉線條。
        ② 伸長的手臂永遠畫在最上層：rest 0 < mouse 1 < 正在伸長的打字手 2。"""
        import inspect
        import math
        from unittest.mock import patch
        import animation_rig as rig

        # -- style flags ------------------------------------------------------
        T = rig.TYPE_ARM_STYLE
        self.assertTrue(T.get('force_finger_deg'), 'typing paw must keep finger_deg 0')
        self.assertFalse(T.get('wrist_ball_joint'), 'round 42: no ball-joint cap on the palm')
        self.assertTrue(T.get('wrist_join_open'), 'round 42: open wrist join')
        self.assertEqual(float(T.get('cuff_overlap_src', -1.0)), 0.0)
        self.assertFalse(T.get('root_cap'))
        self.assertFalse(rig.BONE_ARM_STYLE.get('wrist_ball_joint', False))
        self.assertFalse(rig.BONE_ARM_STYLE.get('force_finger_deg', False))
        M = rig.MOUSE_ARM_STYLE
        self.assertFalse(M.get('wrist_ball_joint'))
        self.assertFalse(M.get('force_finger_deg'))
        self.assertEqual(float(M.get('cuff_overlap_src')), 6.0)
        self.assertFalse(M.get('root_cap'))
        # -- templates are the original open type paw (no dome / no ball cap) --
        st = loonbao_ip._assets(315, 386, 255)
        tpl = loonbao_ip._bone_arm_templates(st['meta'])
        self.assertAlmostEqual(float(rig.TYPE_ARM_STYLE.get('sleeve_taper', 1.0)), 1.035, places=6)
        self.assertAlmostEqual(float(rig.TYPE_ARM_STYLE.get('hand_scale', 0.0)), 0.71, places=6,
                               msg='Round 44/45: 手臂變細 (0.88 -> 0.75 -> 0.71), taper 1.16 -> 1.05 -> 1.035')
        self.assertAlmostEqual(float(rig.TYPE_ARM_STYLE.get('outline_add_src', 0.0)), 2.1, places=6)
        self.assertAlmostEqual(float(rig.TYPE_ARM_STYLE.get('shoulder_in_src', 0.0)), 5.0, places=6)
        for side in ('left', 'right'):
            self.assertFalse(hasattr(tpl[side], 'ball_radius_src'), side)
            self.assertFalse(getattr(tpl[side], 'wrist_closed_cap', False), side)
            self.assertAlmostEqual(float(tpl[side].paw_pivot[1]), 14.0, places=6)
        # -- source contract --------------------------------------------------
        rig_src = inspect.getsource(loonbao_ip._draw_rig_arm)
        self.assertIn('_arm_mode_resolve(', rig_src)
        self.assertIn('force_finger_deg', rig_src)
        self.assertIn('finger_deg=type_fd', rig_src)
        tpl_src = inspect.getsource(loonbao_ip._bone_arm_templates)
        self.assertIn('style=rig.TYPE_ARM_STYLE', tpl_src)
        front_src = inspect.getsource(loonbao_ip._render_front)
        self.assertIn('_arm_draw_priority', front_src)
        self.assertIn('arm_order', front_src)
        j_src = inspect.getsource(rig.BoneArmTemplate.solve)
        self.assertIn('wrist_join_open', j_src)

        # -- runtime: every one of the 60 keys -> vertical paw, straight sleeve,
        #    exact tip (poke eased to the key, dt capped at 0.1s per frame) -----
        s, dx, dy = st['scale'], st['dx'], st['dy']
        kb = loonbao_ip._keyboard_prop_cfg()
        kw = max(8, int(round(255 * float(kb.get('scale_w', 0.56)))))
        kh = max(6, int(round(386 * float(kb.get('scale_h', 0.102)))))
        kb_left = round(float(kb.get('x', 0.5)) * 255 - kw / 2.0)
        kb_top = round(float(kb.get('y', 0.912)) * 386 - kh / 2.0)
        pet = DummyPet()
        pet._type_targets = {'left': {'active': False, 'target': None, 'code': None},
                             'right': {'active': False, 'target': None, 'code': None}}
        pet.hand_press = {'left': 0.0, 'right': 0.0}
        P = {'typing_pose': True, 'mouse_w': 0.0, 'sway_deg': 0.0}
        now = 500.0
        n_checked = 0
        for code, (u, v) in kb['key_centers'].items():
            side = 'right' if u >= 0.5 else 'left'
            other = 'left' if side == 'right' else 'right'
            tx, ty = kb_left + u * kw, kb_top + v * kh
            pet._type_targets[side] = {'active': True, 'target': (tx, ty), 'code': code}
            pet._type_targets[other] = {'active': False, 'target': None, 'code': None}
            pet.hand_press = {'left': 0.0, 'right': 0.0}
            im = QImage(315, 386, QImage.Format_RGBA8888)
            im.fill(0)
            p = QPainter(im)
            for _ in range(5):
                now += 0.1
                loonbao_ip._draw_rig_arm(pet, p, st, side, now, P)
            p.end()
            armst = pet.__dict__.get('_loonbao_arm_state', {}).get(side) or {}
            br = armst.get('last_bone_rig')
            self.assertTrue(br, (code, 'rig arm not drawn'))
            self.assertEqual(br['mode'], 'type', code)
            self.assertLess(abs(float(br['finger_deg'])), 1e-9, (code, br['finger_deg']))
            self.assertLess(float(br['kappa_max']), 1e-9, code)
            ksx, ksy = (tx - dx) / s, (ty - dy) / s     # key centre in src coords
            self.assertLess(math.hypot(br['tip_actual'][0] - ksx, br['tip_actual'][1] - ksy), 0.6, code)
            n_checked += 1
        self.assertEqual(n_checked, 60)

        # -- ② layer order: resting < mouse < stretching typing arm ----------
        PF = {'typing_pose': True, 'mouse_w': 0.0, 'sway_deg': 0.0,
              'music': 0.0, 'sleep_deep': 0.0, 'dozing': False, 'h': 386}
        # long cross-body reach: LEFT hand to KeyC (right of the body centre) —
        # the sleeve crosses the RESTING right arm's artwork.
        uc, vc = kb['key_centers']['KeyC']
        long_left = (kb_left + uc * kw, kb_top + vc * kh)
        petL = DummyPet()
        petL._type_targets = {'left': {'active': True, 'target': long_left, 'code': 'KeyC'},
                              'right': {'active': False, 'target': None, 'code': None}}
        petL.hand_press = {'left': 0.0, 'right': 0.0}
        self.assertEqual(loonbao_ip._arm_draw_priority(petL, st, 'left', P), 2)
        self.assertEqual(loonbao_ip._arm_draw_priority(petL, st, 'right', P), 0)
        calls = []
        with patch.object(loonbao_ip, '_draw_rig_arm',
                          lambda pet_, p_, st_, side_, now_, P_: calls.append(side_)):
            im = QImage(315, 386, QImage.Format_RGBA8888)
            im.fill(0)
            p = QPainter(im)
            loonbao_ip._render_front(petL, p, st, PF, 600.0)
            p.end()
        # long LEFT reach is painted AFTER the resting right arm (on top)
        self.assertEqual(calls, ['right', 'left'])
        # a retracting poke (tp still set) keeps the top priority until rest
        petR = DummyPet()
        petR._type_targets = {'left': {'active': False, 'target': None, 'code': None},
                              'right': {'active': False, 'target': None, 'code': None}}
        petR.hand_press = {'left': 0.0, 'right': 0.0}
        petR.__dict__['_loonbao_arm_state'] = {'left': {'tp': {'x': 0.0, 'y': 0.0, 'press': 0.0}}}
        self.assertEqual(loonbao_ip._arm_draw_priority(petR, st, 'left', P), 2)
        self.assertEqual(loonbao_ip._arm_draw_priority(petR, st, 'right', P), 0)
        # mouse hand (priority 1) sits BELOW a stretching typing arm (priority 2)
        petM = DummyPet()
        petM._type_targets = {'left': {'active': True, 'target': long_left, 'code': 'KeyC'},
                              'right': {'active': False, 'target': None, 'code': None}}
        petM.hand_press = {'left': 0.0, 'right': 0.0}
        PM = dict(PF, mouse_w=1.0, mouse_side='right', mouse_pt=(220.0, 330.0))
        calls2 = []
        with patch.object(loonbao_ip, '_draw_rig_arm',
                          lambda pet_, p_, st_, side_, now_, P_: calls2.append(side_)):
            im = QImage(315, 386, QImage.Format_RGBA8888)
            im.fill(0)
            p = QPainter(im)
            loonbao_ip._render_front(petM, p, st, PM, 600.0)
            p.end()
        self.assertEqual(calls2, ['right', 'left'])

    def test_round40_42_tapered_sleeve_open_paw_wrist_join(self):
        """Round 40/42/44（手臂變細一些些 / 手與手臂連起來、不是封閉線條）:

        ① 錐形袖保留但整體變細（Round 44：hand_scale 0.75、sleeve_taper 1.05），
           肩端半寬 = 腕端半寬 × sleeve_taper，沿臂單調收窄。
        ② 手掌是原畫開口爪（無圓頂/球節）：直臂（θ=0，弦與腕帶平行）沒有需要
           跨越的墨線交點，ov = pad（1.0），墨線直接對接（無任何封閉線條）。
        ③ 彎腕：袖管弦線穿過 W 再沿弦延伸 ov = max(t_out, t_in, 腕帶上切角 tt,
           0) + pad（clamp 到 max；_wrist_miter 的墨線交點與上切角公式，見
           animation_rig.BoneArmTemplate._wrist_miter）。全部 60 鍵 ov ∈ [0, max]。"""
        import inspect
        import math
        import animation_rig as rig

        T = rig.TYPE_ARM_STYLE
        self.assertAlmostEqual(float(T.get('sleeve_taper', 1.0)), 1.035, places=6)
        self.assertEqual(float(T.get('wrist_join_pad_src', 0.0)), 1.0)
        self.assertFalse(T.get('wrist_ball_joint'))
        self.assertFalse(T.get('root_cap'))
        rsrc = inspect.getsource(rig.BoneArmTemplate.render)
        self.assertIn('_hw_at(', rsrc)
        self.assertIn('wrist_join_open', inspect.getsource(rig.BoneArmTemplate.solve))

        st = loonbao_ip._assets(315, 386, 255)
        s, dx, dy = st['scale'], st['dx'], st['dy']
        kb = loonbao_ip._keyboard_prop_cfg()
        kw = max(8, int(round(255 * float(kb.get('scale_w', 0.56)))))
        kh = max(6, int(round(386 * float(kb.get('scale_h', 0.102)))))
        kb_left = round(float(kb.get('x', 0.5)) * 255 - kw / 2.0)
        kb_top = round(float(kb.get('y', 0.912)) * 386 - kh / 2.0)
        tpl = loonbao_ip._bone_arm_templates(st['meta'])

        # -- ① taper + ② straight-down arm: open root, no cap behind S, ov == 0 --
        S = np.asarray(rig.skeleton_arm(st['meta'], 'right')['shoulder'], dtype=np.float64)
        style = loonbao_ip._arm_out_style(st, rig.TYPE_ARM_STYLE, 'right')
        K = (float(S[0]), float(S[1]) + 520.0)
        u8, (x0, y0), b = tpl['right'].render(S, K, 'right', press=0.0, style=style, finger_deg=0.0)
        al = u8[..., 3]
        R = float(b['sleeve_half_root_src'])
        Rw = float(b['sleeve_half_width_src'])
        self.assertAlmostEqual(R, Rw * float(T.get('sleeve_taper', 1.0)), delta=0.05)
        # Round 44: straight-down chord (parallel to the band) -> tiny pad-level
        # overlap only (top-cut corner tt ≈ 0.67 + pad 1.0).
        self.assertGreaterEqual(float(b['wrist_join_ov']), float(T['wrist_join_pad_src']) - 1e-6)
        self.assertLessEqual(float(b['wrist_join_ov']), float(T['wrist_join_pad_src']) + 2.0)
        self.assertFalse(hasattr(tpl['right'], 'ball_radius_src'))
        ys, xs = np.where(al >= 128)
        top = int((ys + y0).min())
        # open root: the topmost opaque row sits a few px BELOW S (root feather),
        # never above S (no closed cap behind the shoulder).  Round 45: the
        # post-render outline dilation (outline_add_src) may grow the ink rim a
        # couple of px outward past the root cut — allow exactly that slack.
        _oa = float(T.get('outline_add_src', 0.0) or 0.0)
        self.assertGreaterEqual(top, int(S[1] - _oa) - 1, (top, S[1], _oa))
        self.assertLessEqual(top, int(S[1]) + 10, (top, S[1]))
        _cut = int(S[1] - _oa) - 2
        self.assertEqual(int(al[(ys + y0) < _cut].max()) if ((ys + y0) < _cut).any() else 0, 0)
        # widths shrink monotonically shoulder -> wrist (hand zone excluded)
        ws = []
        for dyv in (70, 110, 160, 210, 260, 310):
            row = int(round(S[1] + dyv)) - y0
            cols = np.where(al[row] >= 128)[0]
            ws.append(float(cols.max() - cols.min() + 1) if len(cols) else 0.0)
        for a, c in zip(ws[:-1], ws[1:]):
            self.assertGreaterEqual(a, c, ws)
        # Round 44/45: taper 1.035 (was 1.16 → 1.05) still gives a gentle cone.
        # At the 315px window scale the whole taper is only ~0.5 px, so integer
        # rendered widths can tie (all 78); assert it at source resolution.
        self.assertGreater(R, Rw + 0.5, (R, Rw))

        # -- ③ all 60 keys: chord through W, ov == b_half*sin − h0*cos + pad -----
        ovs = []
        n = 0
        for code, (u, v) in kb['key_centers'].items():
            side = 'right' if u >= 0.5 else 'left'
            tx, ty = kb_left + u * kw, kb_top + v * kh
            K_src = ((tx - dx) / s, (ty - dy) / s)
            Ss = np.asarray(rig.skeleton_arm(st['meta'], side)['shoulder'], dtype=np.float64)
            sty = loonbao_ip._arm_out_style(st, rig.TYPE_ARM_STYLE, side)
            arr, (ax0, ay0), bb = tpl[side].render(Ss, K_src, side, press=0.0, style=sty, finger_deg=0.0)
            W = np.asarray(bb['W'], dtype=np.float64)
            Ws = np.asarray(bb['W_sleeve'], dtype=np.float64)
            d = Ws - Ss
            d = d / max(1e-9, float(np.hypot(d[0], d[1])))
            # chord passes through the wrist pivot W
            self.assertLess(abs(float(d[0] * (W - Ss)[1] - d[1] * (W - Ss)[0])), 1e-6, code)
            ov = float(np.hypot(*(Ws - W)))
            # Round 44: ov == clamp(max(t_out, t_in, tt_corner_out, tt_corner_in,
            # 0) + pad) — same miter contract as animation_rig.BoneArmTemplate.solve.
            hw_w = float(tpl[side].strip_hw) * float(tpl[side].sleeve_scale)
            mt = tpl[side]._wrist_miter(W, float(bb['sprite_deg']), hw_w, d)
            self.assertIsNotNone(mt, code)
            Rm_s = rig.rot_from_down(float(bb['sprite_deg']))
            pv_s = np.asarray(tpl[side].paw_pivot, dtype=np.float64)
            tt_c = []
            for ln in (tpl[side].band_out_line, tpl[side].band_in_line):
                v_c = np.array([float(ln[1]) - pv_s[0], -pv_s[1]], dtype=np.float64)
                pc = Rm_s @ v_c * float(tpl[side].hand_scale)
                tt_c.append(float(pc[0] * d[0] + pc[1] * d[1]))
            _mx = float(T['wrist_join_max_src'])
            cs = [float(v) for v in mt if float(v) <= _mx]
            need = max(cs + [tt_c[0], tt_c[1], 0.0]) + float(T['wrist_join_pad_src'])
            exp = max(float(T['cuff_overlap_src']), min(need, _mx))
            self.assertAlmostEqual(ov, exp, delta=1e-3, msg=(code, ov, exp))
            self.assertAlmostEqual(ov, float(bb['wrist_join_ov']), delta=1e-6, msg=code)
            ovs.append(ov)
            # open palm: no ball cap attrs on the template or the bones dict
            self.assertNotIn('ball_radius_src', bb, code)
            n += 1
        self.assertEqual(n, 60)
        self.assertGreaterEqual(max(ovs), 15.0, 'extreme outward keys need a real wrist overlap')
        self.assertLessEqual(max(ovs), float(T['wrist_join_max_src']) + 1e-6)
        self.assertGreaterEqual(min(ovs), 0.0)

    def test_round44_slim_arm_and_wrist_miter_closed(self):
        """Round 44/45（「手臂按鈕時依然肩膀出框…手臂再收進來一點點，然後手的線
        要跟外面的黑框線一樣粗，現在太細了」）:

        ① 打字袖整體變細：hand_scale 0.71、sleeve_taper 1.035（模板腕半寬 36.6、
           根半寬 37.9）；肩錨點再向身體內收 shoulder_in_src=5（_type_shoulder_src，
           只作用於打字袖），肩根外緣因此落在軀幹輪廓內側。
        ② 手腕斜接（miter）：band_out_line / band_in_line 由原畫腕帶墨線量出，
           ov 覆蓋到袖/爪墨線交點與腕帶上切角（_wrist_miter / tt_c）。
        ③ 描邊粗細：outline_add_src=2.1 於 render 尾端以 thicken_outline_premult
           對已合成的袖＋爪＋斜接輪廓做等比外擴（與 hand_scale 無關）：實測模板墨線
           9.3/9.8 src px → 13.5/14.0，對齊身體外框 12–14 src px；且 thicken 後
           的墨線像素數明顯多於 outline_add_src=0。
        ④ 全 60 鍵實畫：袖＋爪為單一連通域（無斷開白縫）、miter 記錄存在。
        ⑤ _arm_root_clip_len 60px 上限：左臂 KeyO 這類「探針一路在體內」的鍵
           不會把根剪裁視窗拉到手腕（曾把整條袖乘上柔化剪影、在腕部撕出半透明縫），
           探針半寬並加上 outline_add_src 以追到真實墨線外緣。"""
        import inspect
        import cv2
        import animation_rig as rig
        T = rig.TYPE_ARM_STYLE
        self.assertAlmostEqual(float(T['hand_scale']), 0.71, places=6)
        self.assertAlmostEqual(float(T['sleeve_taper']), 1.035, places=6)
        self.assertAlmostEqual(float(T['outline_add_src']), 2.1, places=6)
        self.assertAlmostEqual(float(T['shoulder_in_src']), 5.0, places=6)
        src = inspect.getsource(rig.BoneArmTemplate.render)
        self.assertIn('wrist_miter_t', src)
        self.assertIn('band_out_line', src)
        self.assertIn('in_band', src)
        self.assertIn('thicken_outline_premult', src)
        self.assertIn('band_out_line', inspect.getsource(rig.BoneArmTemplate.__init__))
        self.assertIn('_wrist_miter', inspect.getsource(rig.BoneArmTemplate.solve))
        clip_len_src = inspect.getsource(loonbao_ip._arm_root_clip_len)
        self.assertIn('60.0', clip_len_src)
        self.assertIn('outline_add_src', clip_len_src)
        self.assertIn('_type_shoulder_src', inspect.getsource(loonbao_ip._draw_rig_arm))

        st = loonbao_ip._assets(315, 386, 255)
        s, dx, dy = st['scale'], st['dx'], st['dy']
        kb = loonbao_ip._keyboard_prop_cfg()
        kw = max(8, int(round(255 * float(kb.get('scale_w', 0.56)))))
        kh = max(6, int(round(386 * float(kb.get('scale_h', 0.102)))))
        kb_left = round(float(kb.get('x', 0.5)) * 255 - kw / 2.0)
        kb_top = round(float(kb.get('y', 0.912)) * 386 - kh / 2.0)
        tpl = loonbao_ip._bone_arm_templates(st['meta'])
        for side in ('left', 'right'):
            for line_name in ('band_out_line', 'band_in_line'):
                self.assertIsNotNone(getattr(tpl[side], line_name), (side, line_name))
        n = 0
        for side in ('left', 'right'):
            S = np.asarray(loonbao_ip._type_shoulder_src(st, side, rig.TYPE_ARM_STYLE), dtype=np.float64)
            sty = loonbao_ip._arm_out_style(st, rig.TYPE_ARM_STYLE, side)
            for code, (u, v) in kb['key_centers'].items():
                if ('right' if u >= 0.5 else 'left') != side:
                    continue
                tx, ty = kb_left + u * kw, kb_top + v * kh
                K = ((tx - dx) / s, (ty - dy) / s)
                arr, (ax0, ay0), b = tpl[side].render(S, K, side, press=0.0, style=sty,
                                                      finger_deg=0.0)
                self.assertIsNotNone(b.get('wrist_miter_t'), code)
                self.assertLess(float(b['sleeve_half_root_src']), 43.0, code)
                self.assertAlmostEqual(float(b.get('outline_add_src', 0.0)), 2.1, places=6)
                al = arr[..., 3] > 40
                nlab, _ = cv2.connectedComponents(al.astype(np.uint8), connectivity=8)
                self.assertEqual(nlab - 1, 1, (side, code, 'sleeve + paw severed at wrist'))
                n += 1
        self.assertEqual(n, 60)
        # ③ functional: post-render outline dilation really thickens the ink band
        # (compare alpha>40 pixel count at outline_add 0 vs 2.1 on a vertical key).
        S = np.asarray(loonbao_ip._type_shoulder_src(st, 'right', T), dtype=np.float64)
        sty0 = loonbao_ip._arm_out_style(st, T, 'right')
        sty0['outline_add_src'] = 0.0
        K = (float(S[0]), float(S[1]) + 420.0)
        a0, _, b0 = tpl['right'].render(S, K, 'right', press=0.0, style=sty0, finger_deg=0.0)
        a1, _, b1 = tpl['right'].render(S, K, 'right', press=0.0,
                                        style=loonbao_ip._arm_out_style(st, T, 'right'),
                                        finger_deg=0.0)
        px0 = int((a0[..., 3] > 40).sum())
        px1 = int((a1[..., 3] > 40).sum())
        self.assertGreater(px1, px0 + 1000, (px0, px1))
        # outline weight: template ink (~9-10 px) + 2k -> body contour 12-14 px.
        self.assertGreaterEqual(2.0 * float(T['outline_add_src']) + 9.0, 13.0)

    def test_round46_redrawn_round_type_paw(self):
        """Round 46 (v2.6.55): typing paw redrawn as rounded downward fingers
        (type_rig variant) with declared middle-fingertip anchor so the paw
        stands upright (band vertical) instead of twisting onto the outer pinky."""
        import json
        meta = json.loads((ROOT / 'assets' / 'ips' / 'loonbao' / 'meta.json').read_text(encoding='utf-8'))
        st = loonbao_ip._assets(315, 386, 255)
        tpl = loonbao_ip._bone_arm_templates(st['meta'])
        for side in ('left', 'right'):
            tv = meta['arms'][side]['variants'].get('type_rig')
            self.assertIsNotNone(tv, side)
            self.assertTrue((ROOT / 'assets' / 'ips' / 'loonbao' / tv['file']).exists(), side)
            bx0, by0 = tv['bbox'][0], tv['bbox'][1]
            self.assertAlmostEqual(float(tpl[side].paw_tip[0]), float(tv['tip_src'][0]) - bx0, places=3)
            hy0 = int(tv['wrist_row']) - 14          # template paw crop excludes hy0 rows
            self.assertAlmostEqual(float(tpl[side].paw_tip[1]), float(tv['tip_src'][1]) - by0 - hy0, places=3)
            # r50: the pasted user paw is upright (tip directly under the wrist
            # pivot) instead of being tilted along the slanted sleeve band, so
            # wrist_axis_off_deg == wrist_band_deg by design (sprite_deg == -base_deg).
            self.assertLess(abs(float(tpl[side].paw_tip[0]) - float(tpl[side].paw_pivot[0])), 1.0, side)
            self.assertAlmostEqual(float(tpl[side].wrist_axis_off_deg), float(tpl[side].wrist_band_deg), delta=0.5, msg=side)
            self.assertLess(abs(float(tpl[side].wrist_band_half_src) - 51.2), 1.5, side)
        import animation_rig as rig
        import cv2
        T = rig.TYPE_ARM_STYLE
        for side in ('left', 'right'):
            S = np.asarray(loonbao_ip._type_shoulder_src(st, side, T), dtype=np.float64)
            sty = loonbao_ip._arm_out_style(st, T, side)
            for dx in (0.0, 120.0 if side == 'right' else -120.0):
                K = (float(S[0]) + dx, float(S[1]) + 500.0)
                arr, _, b = tpl[side].render(S, K, side, press=0.0, style=sty, finger_deg=0.0)
                self.assertLess(float(b['tip_error']), 0.05, side)
                # paw sprite rotation cancels the band tilt -> fingers point straight down
                self.assertLess(abs(float(b['sprite_deg']) + float(b['base_deg'])), 0.05, side)
                al = arr[..., 3] > 40
                nlab, _ = cv2.connectedComponents(al.astype(np.uint8), connectivity=8)
                self.assertEqual(nlab - 1, 1, (side, dx, 'paw + sleeve severed'))


    # ---------------------------------------------------- round 47: head top group + sleep
    def test_round47_head_face_single_top_group_and_sleep_until_double_wake(self):
        """Round 47 (v2.6.56):
        1) 頭與面部表情全部同一個最上層圖層，永遠比手高一層（打瞌睡時肩膀/袖子
           不可蓋到臉）；2) 打瞌睡不計時自動醒來、只叫一次不提示不回話，只有
           連續兩次叫名（double wake）才喚醒回話。
        """
        import inspect
        import cv2
        from unittest.mock import patch
        from types import SimpleNamespace
        src = (ROOT / 'loonbao_ip.py').read_text(encoding='utf-8')
        # face tokens stay in _render_back slice (source contract) AND every
        # facial layer appears in the topmost _render_top_head group.
        top = src[src.index('def _render_top_head('):src.index('def render_loonbao(')]
        for tok in ("_expr_pm(st, ex['eyes'])", "st['cheek']", "ex.get('mouth')",
                    "_draw_drool", "ex['stars']", '_draw_expression_fx', '_draw_idle_bulb',
                    "_draw_eyes"):
            self.assertIn(tok, top, tok)
        self.assertLess(top.index('_head_top_patch'), top.index("_expr_pm(st, ex['eyes'])"))
        self.assertLess(top.index("_expr_pm(st, ex['eyes'])"), top.index("st['cheek']"))
        self.assertLess(top.index("st['cheek']"), top.index("ex.get('mouth')"))
        body = src[src.index('def render_loonbao('):]
        self.assertLess(body.index('_render_front('), body.index('_render_top_head('))
        self.assertIn("P['_head_on_top'] = True", body)
        self.assertIn("if not P.get('_head_on_top'):", src)

        # arbitrary magenta arm painted across the whole window BEFORE the top
        # head group -> inside the head footprint the frame still equals the
        # face-only 'back' render; outside the head the arm is still on top.
        pet = DummyPet()
        pet.dozing = True
        loonbao_ip.random.seed(11)
        t_peak = (loonbao_ip._DOZE_NOD_SLOW_S + loonbao_ip._DOZE_NOD_SNAP_S
                  + loonbao_ip._DOZE_NOD_SETTLE_S * 0.99)

        def render(now, stage='all', fake_arm=False):
            def magenta_front(pet_, p, st_, P_, now_):
                p.fillRect(0, 0, 315, 386, Qt.magenta)
            with patch.object(loonbao_ip.time, 'monotonic', return_value=now):
                pm = QPixmap(315, 386); pm.fill(Qt.transparent)
                painter = QPainter(pm)
                if fake_arm:
                    with patch.object(loonbao_ip, '_render_front', magenta_front):
                        render_loonbao(pet, painter, stage)
                else:
                    render_loonbao(pet, painter, stage)
                painter.end()
            img = pm.toImage().convertToFormat(QImage.Format_RGBA8888)
            return np.frombuffer(img.constBits(), np.uint8,
                                 count=315 * 386 * 4).reshape(386, 315, 4).copy()

        render(200.0)                 # seed the doze start clock (as in round 26)
        full = render(200.0 + t_peak, 'all', fake_arm=True)
        face_only = render(200.0 + t_peak, 'back')
        st = loonbao_ip._assets(315, 386, 255)
        nod = loonbao_ip._doze_nod(st, t_peak, 0.0, loonbao_ip._sleep_nods(pet))
        hmw = loonbao_ip._warped_head_mask(
            st, 0.0, nod, (loonbao_ip._DOZE_NOD_RIGID_SRC_Y, loonbao_ip._DOZE_NOD_FIXED_SRC_Y))
        ox, oy = int(round(st['dx'])), int(round(st['dy']))
        mask_win = np.zeros((386, 315), np.float32)
        ys0, xs0 = max(0, oy), max(0, ox)
        ye, xe = min(386, oy + st['body'].width()), min(315, ox + st['body'].width())
        mask_win[ys0:ye, xs0:xe] = hmw[ys0 - oy:ye - oy, xs0 - ox:xe - ox]
        core = cv2.erode((mask_win > 0.999).astype(np.uint8),
                         np.ones((5, 5), np.uint8)).astype(bool)
        # compare opaque face pixels (anti-aliased silhouette ring is naturally
        # alpha-blended with whatever is behind it)
        opaque = core & (face_only[..., 3] >= 254)
        self.assertGreater(int(opaque.sum()), 1500)
        diff = np.abs(full.astype(np.int32) - face_only.astype(np.int32)).max(axis=2)
        self.assertEqual(int((diff[opaque] > 6).sum()), 0, 'arm leaked over head/face')
        # stomach area (outside head) really shows the fake top arm
        belly = np.zeros((386, 315), bool)
        belly[292:320, 90:130] = True
        self.assertGreater(int((full[belly][:, :3] == np.array([255, 0, 255])).all(axis=1).sum()), 200)

        # 2) sleep never ends by timer; only external pause (double wake etc.)
        lidle = __import__('loonbao_idle')
        cfg = {'enabled': True, 'actions': ['sleep'], 'wait_seconds': (0.1, 0.1),
               'sleep_seconds': (1.0, 1.0)}
        cyc = lidle.LoonbaoIdleCycle(cfg, rng=__import__('random').Random(1))
        got = [cyc.step(0.0, True), cyc.step(1.0, True), cyc.step(5.0, True),
               cyc.step(60.0, True), cyc.step(600.0, True)]
        self.assertEqual(got[-1], 'sleep')
        self.assertEqual(cyc.mode, 'sleep')
        self.assertEqual(cyc.step(601.0, False), 'rest')   # eligible False = external wake
        self.assertEqual(cyc.mode, 'rest')

        # 3) while dozing a single call neither prompts nor starts voice; double does.
        import ast, queue
        clicks = []
        starts = []
        fake = SimpleNamespace(
            cfg={'local_wake': {'enabled': True, 'single_phrase': False}},
            dozing=True, idle_action='sleep', _voice_session=None, _ai_open=False,
            _hidden_to_tray=False, _queued_eating=False, _queued_wake=False,
            _eating_ask_until=0.0, _task_active=False,
            _task_event=None, _local_wake_failed=False, _local_wake_retry_at=0.0,
            _alarms=SimpleNamespace(ringing=False),
            _wake_gate=SimpleNamespace(reset=lambda: None,
                                       click=lambda t: clicks.append(t)),
            _local_wake=SimpleNamespace(
                events=queue.Queue(),
                thread=SimpleNamespace(is_alive=lambda: True), start=lambda: None),
            tray=None, _notice_until=0.0,
            _start_head_voice=lambda: starts.append('voice'),
            _interrupt_sign_for_voice=lambda: None,
            _sentence_playback=SimpleNamespace(reset=lambda: None),
            _playback=SimpleNamespace(reset=lambda: None),
            update=lambda: None,
        )
        _clock = [10.0]
        _ns = {'time': SimpleNamespace(monotonic=lambda: _clock[0]), 'queue': queue,
               'VERSION_LABEL': 'test'}
        _cls = next(x for x in ast.parse((ROOT / 'main.py').read_text(encoding='utf-8')).body
                    if isinstance(x, ast.ClassDef) and x.name == 'PetWindow')
        _fn = next(x for x in _cls.body
                   if isinstance(x, ast.FunctionDef) and x.name == '_tick_local_wake')
        exec(compile(ast.Module(body=[_fn], type_ignores=[]), 'main.py', 'exec'), _ns)
        _tick = _ns['_tick_local_wake']
        for kind in ('single', 'silent'):
            fake._local_wake.events.put((kind, 10.0))
            _tick(fake)
        self.assertEqual(clicks, [], 'single call while asleep must not prompt')
        self.assertEqual(starts, [], 'single call while asleep must not wake/speak')
        fake._local_wake.events.put(('double', 11.0))
        _tick(fake)
        self.assertEqual(starts, ['voice'], 'double call must wake and speak')
        msrc = (ROOT / 'main.py').read_text(encoding='utf-8')
        self.assertIn('if _sleeping:', msrc)
        self.assertIn("and not _chat_busy", msrc)
        self.assertIn("not _sleeping and self._wake_gate.pending(mono)", msrc)

    # ---------------------------------------------------- round 49: user-drawn paw
    def test_round49_user_drawn_paw_seamless_wrist_and_compact_paw(self):
        """Round 49 (v2.6.58): user drew the key-pressing fingers (手指.png) and
        gave the original whole arm as shape reference (龙宝打字.png).  The
        type_rig arm keeps that original arm silhouette, flares into a compact
        rounded palm with three stubby downward fingers + a small inner thumb,
        and — unlike r46 — its ink outline is carved from one continuous outer
        mask so there is no seam/crack at the wrist."""
        import json
        d = ROOT / 'assets' / 'ips' / 'loonbao'
        meta = json.loads((d / 'meta.json').read_text(encoding='utf-8'))
        st = loonbao_ip._assets(315, 386, 255)
        tpl = loonbao_ip._bone_arm_templates(st['meta'])
        for side in ('left', 'right'):
            tv = meta['arms'][side]['variants']['type_rig']
            bx0, by0, bx1, by1 = tv['bbox']
            self.assertLessEqual(bx1 - bx0, 270, (side, 'r51 enlarged paw: still compact, no giant redraw'))
            self.assertLessEqual(by1 - by0, 450, side)
            # r50 keeps the wrist geometry of the original type arm exactly
            # (band tilt unchanged); the user's paw is pasted upright in the
            # sleeve axis, so axis_off == band_deg and the tip sits under the pivot.
            self.assertLess(abs(float(tpl[side].paw_tip[0]) - float(tpl[side].paw_pivot[0])), 1.0, side)
            self.assertAlmostEqual(float(tpl[side].wrist_axis_off_deg), float(tpl[side].wrist_band_deg), delta=0.5, msg=side)
            # silhouette at the wrist seam matches the original arm art (`type`)
            # within 1px on every band row: no step between arm and palm.
            new = np.array(Image.open(d / tv['file']).convert('RGBA'))
            orig = np.array(Image.open(d / f'arm_{side}_type.png').convert('RGBA'))
            wr = int(tv['wrist_row']); hy0 = wr - 14
            for ly in range(hy0, wr + 1):
                y = by0 + ly
                nx = np.where(new[y, :, 3] > 128)[0]
                ox = np.where(orig[y, :, 3] > 128)[0]
                self.assertLessEqual(abs(int(nx.min()) - int(ox.min())), 1, (side, ly))
                self.assertLessEqual(abs(int(nx.max()) - int(ox.max())), 1, (side, ly))
            # the wrist outline is one unbroken ink stroke across the join row
            # (dark pixels on both outer edges for every row around hy0+1)
            rgb = new[..., :3].astype(float)
            lum = rgb @ np.array([0.299, 0.587, 0.114])
            for ly in range(hy0 - 3, wr + 1):
                y = by0 + ly
                xs = np.where(new[y, :, 3] > 128)[0]
                L, R = int(xs.min()), int(xs.max())
                for xx in (L + 2, R - 2):
                    self.assertTrue(new[y, xx, 3] > 128 and lum[y, xx] < 120, (side, ly, xx))
            # r52: the FULL user-drawn paw is kept — its rounded crown starts
            # near sleeve width right under the wrist and then flares out
            # gradually.  (r50/r51 clipped the top rows flat, leaving a
            # full-width brim at the first paw row — that was the wrong hand.)
            def _w_at_local(ly):
                xs = np.where(new[by0 + ly, :, 3] > 128)[0]
                return int(xs.max() - xs.min() + 1) if len(xs) else 0
            self.assertLess(_w_at_local(294), 132, (side, 'crown must not jump to full palm width'))
            self.assertGreater(_w_at_local(306), 145, (side, 'paw crown must flare out below wrist'))
            # palm bottom is genuinely wider than the sleeve wrist (ref 圖1 fan):
            # 3 fingers + thumb fan out below the wrist band.
            paw_a = new[by0 + wr + 10:by1, :, 3] > 128
            paw_w = int(np.where(paw_a.any(axis=0))[0].max() - np.where(paw_a.any(axis=0))[0].min() + 1)
            self.assertGreater(paw_w, 190, (side, paw_w))

    # ---------------------------------------------------- round 53: stroke parity + seamless wrist
    def test_round53_typing_paw_stroke_matches_sleeve_and_seamless_wrist(self):
        """Round 53: the key-pressing paw's black outline must be the same
        weight as the sleeve (no extra paw ink boost) and the wrist join must
        be a clean yellow flow with no dark double-premult seam band."""
        import cv2
        import _build_loonbao_idle_assets as B
        import animation_rig as rig
        T = rig.TYPE_ARM_STYLE
        self.assertEqual(int(T.get('paw_ink_from_row', -1)), 286)
        self.assertAlmostEqual(float(T.get('hand_ink_extra_src', 0.0)), 0.0)
        d = ROOT / 'assets' / 'ips' / 'loonbao'
        par = dict(B.TYPE_RIG)
        src = Image.open(d / par['source_file']).convert('RGBA')

        def _med_stroke(p):
            a = p[..., 3] / 255.0
            rgb = p[..., :3] / np.maximum(a[..., None], 1e-4)
            lum = rgb @ np.array([0.299, 0.587, 0.114])
            ink = ((lum < 105.0) & (a > 0.5)).astype(np.uint8)
            dt = cv2.distanceTransform(ink, cv2.DIST_L2, 5)
            ridge = (dt >= cv2.dilate(dt, np.ones((3, 3), np.float32)))
            v = 2.0 * dt[ridge & (dt >= 1.0) & (a > 0.5)]
            return float(np.median(v))

        for side in ('left', 'right'):
            c0 = par['crops'][side]
            sub = np.array(src.crop((c0[0], c0[1], c0[2], c0[3])))
            paw = B._tr_scale_prem(sub, float(par['scale']))
            # LANCZOS ringing must be clamped: premultiplied RGB in [0, alpha],
            # otherwise the soft yellow crown paints a dark line on the sleeve.
            self.assertGreaterEqual(float(paw[..., :3].min()), -1e-4)
            self.assertTrue(np.all(paw[..., :3] <= paw[..., 3:4] + 1e-3), side)
            tr = B._tr_trim_ink_inner(paw, float(par['ink_inner_trim']))
            self.assertTrue(np.array_equal(tr[..., 3], paw[..., 3]),
                            'inner trim must not move the outer silhouette/alpha')
            m0, m1 = _med_stroke(paw), _med_stroke(tr)
            self.assertLess(m1, m0 - 0.2, (side, m0, m1))
            self.assertLessEqual(abs(m1 - 12.81), 0.6, (side, m1))
            # seam composite: soft yellow crown on yellow sleeve stays pure yellow
            base = np.zeros((70, 70, 4), np.uint8)
            base[..., 0] = 253; base[..., 1] = 204; base[..., 2] = 70; base[..., 3] = 255
            cen = paw[:, paw.shape[1] // 2 - 15:paw.shape[1] // 2 + 15]
            ph = min(40, cen.shape[0])
            comp = B._tr_composite(base, cen[:ph], 20, 0)[:ph, 20:50]
            self.assertTrue(np.all(comp[..., 3] == 255), side)
            self.assertTrue(np.all(comp[..., 0] >= 246) and np.all(comp[..., 1] >= 198)
                            and np.all(comp[..., 2] >= 67),
                            (side, comp[..., :3].min(axis=(0, 1))))

        # real built asset: yellow flow across the wrist center is unbroken
        import json
        meta = json.loads((d / 'meta.json').read_text(encoding='utf-8'))
        for side in ('left', 'right'):
            tv = meta['arms'][side]['variants']['type_rig']
            bx0, by0, bx1, by1 = tv['bbox']
            im = np.array(Image.open(d / tv['file']).convert('RGBA'))
            cx = int(round(bx0 + float(tv['wrist_center'])))
            strip = im[by0 + 286:by0 + 296, cx - 6:cx + 7]
            self.assertTrue(np.all(strip[..., 3] == 255), side)
            self.assertTrue(np.all(strip[..., 0] >= 250) and np.all(strip[..., 1] >= 200)
                            and np.all(strip[..., 2] >= 65),
                            (side, strip[..., :3].min(axis=(0, 1))))


if __name__ == '__main__':
    unittest.main(verbosity=2)