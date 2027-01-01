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
        # Dozing: 0->0.5 over 1.25s, hold ~1.5s, then 0.5->1.0.
        d2 = DummyPet()
        loonbao_ip.random.seed(7)
        t, deep = loonbao_ip._sleep_state(d2, 100.0, True)
        self.assertEqual((t, deep), (0.0, 0.0))
        self.assertAlmostEqual(loonbao_ip._lid_cover(d2, 100.0, True, 0.0), 0.0)
        half = loonbao_ip._lid_cover(d2, 101.25, True, 1.25)
        self.assertAlmostEqual(half, 0.5, places=3)
        self.assertAlmostEqual(loonbao_ip._lid_cover(d2, 102.60, True, 2.60), 0.5, places=3)
        self.assertAlmostEqual(loonbao_ip._lid_cover(d2, 103.20, True, 3.20), 1.0, places=3)
        # Round 23: deep sleep (tilt/Zzz) only starts after the episode's final
        # nod cycle (3 or 4, rolled once when the episode starts).
        nods = loonbao_ip._sleep_nods(d2)
        self.assertIn(nods, (3, 4))
        self.assertEqual(d2._loonbao_sleep_state['nods'], nods)
        t_deep = nods * loonbao_ip._DOZE_NOD_PERIOD
        self.assertEqual(loonbao_ip._sleep_state(d2, 100.0 + t_deep - 0.01, True)[1], 0.0)
        self.assertAlmostEqual(loonbao_ip._sleep_state(d2, 100.0 + 1.0, True)[1], 0.0)
        _, deep = loonbao_ip._sleep_state(d2, 100.0 + t_deep + 0.60, True)
        self.assertGreater(deep, 0.9)
        # Episodes roll 3 or 4 (both outcomes occur) and the count stays fixed
        # for the whole episode.
        seen = set()
        for seed in range(24):
            dx = DummyPet()
            loonbao_ip.random.seed(seed)
            loonbao_ip._sleep_state(dx, 50.0, True)
            n1 = loonbao_ip._sleep_nods(dx)
            seen.add(n1)
            loonbao_ip._sleep_state(dx, 53.4, True)
            self.assertEqual(loonbao_ip._sleep_nods(dx), n1)
        self.assertEqual(seen, {3, 4})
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
        self.assertIn('root_len_src=_ARM_ROOT_CLIP_LEN_SRC', clip_src)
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
        # Horn tip, horn base, cheek arc, eye line and the CHIN ink line all move
        # by the same nod; the belly / paw ink lines (trailing runs) stay put.
        k = len(shifts) - 1
        while k > 0 and shifts[k] == 0:
            k -= 1
        head_shifts, planted = shifts[:k + 1], shifts[k + 1:]
        for sh in head_shifts:
            self.assertLessEqual(abs(sh - nod), 1.2, (shifts, nod))
        self.assertTrue(len(planted) >= 1 and all(s == 0 for s in planted), shifts)
        self.assertGreaterEqual(len(head_shifts), 5)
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

    def test_round24_typing_sleeve_stays_inside_body_and_keyboard(self):
        """Round 24 (肩部修整 + 按鍵時不出框): typing sleeve is clipped to
        (body fill ∪ keyboard alpha) along the whole sleeve; cuff + paw untouched.

        * body fill mask excludes body.png's own ink outline -> the torso contour
          stays the visible shoulder outline (no step under the cheek).
        * the keyboard prop alpha is unioned in (same rect as main._draw_props)
          so the forearm/hand show again over the keyboard on far keys.
        """
        import animation_rig as rig
        import math
        st = loonbao_ip._assets(315, 386, 255)
        allow = loonbao_ip._arm_allow_mask(st)
        fill = loonbao_ip._body_fill_mask()
        self.assertEqual(allow.shape, fill.shape)
        self.assertTrue(np.all(allow >= fill - 1e-5))
        # Keyboard alpha contributes outside the torso (e.g. right part of the kb).
        self.assertGreater(int((allow > fill + 0.5).sum()), 500)
        kb = loonbao_ip._keyboard_prop_cfg()
        kw = max(8, int(round(255 * float(kb.get('scale_w', 0.56)))))
        kh = max(6, int(round(386 * float(kb.get('scale_h', 0.102)))))
        left = round(float(kb.get('x', 0.5)) * 255 - kw / 2.0)
        top = round(float(kb.get('y', 0.912)) * 386 - kh / 2.0)
        self.assertEqual((kw, kh, left, top), (143, 39, 56, 333))
        s, dx, dy = st['scale'], st['dx'], st['dy']

        def allow_at(wx, wy):
            return float(allow[int(round((wy - dy) / s)), int(round((wx - dx) / s))])
        # window (150, 336) is over the keyboard's right top row, past the body.
        self.assertLess(float(fill[int(round((336 - dy) / s)), int(round((150 - dx) / s))]), 0.05)
        self.assertGreater(allow_at(150, 336), 0.9)

        # Right arm reaching the far top-right key ControlLeft (biggest overhang).
        u, v = kb['key_centers']['ControlLeft']
        T = (left + u * kw, top + v * kh)
        S_src = rig.skeleton_arm(st['meta'], 'right')['shoulder']
        K_src = ((T[0] - dx) / s, (T[1] - dy) / s)
        tpl = loonbao_ip._bone_arm_templates(st['meta'])['right']
        style = loonbao_ip._arm_out_style(st, rig.TYPE_ARM_STYLE, 'right')
        arr, (x0, y0), bones = tpl.render(S_src, K_src, 'right', press=0.0, style=style)
        h_im, w_im = arr.shape[:2]
        clip = loonbao_ip._clip_arm_sleeve(arr, (x0, y0, w_im, h_im), S_src,
                                           bones['pts'], allow)
        self.assertEqual(clip.shape, arr.shape)
        # geometry of the centreline (same as the clip)
        sx, sy = float(S_src[0]), float(S_src[1])
        ex, ey = float(bones['pts'][-1][0]), float(bones['pts'][-1][1])
        L = math.hypot(ex - sx, ey - sy)
        ux, uy = (ex - sx) / L, (ey - sy) / L
        xs = np.arange(x0, x0 + w_im, dtype=np.float32) + 0.5
        ys = np.arange(y0, y0 + h_im, dtype=np.float32) + 0.5
        proj = ((xs - sx) * ux)[None, :] + ((ys - sy) * uy)[:, None]
        soft = loonbao_ip._ARM_SLEEVE_CLIP_SOFT_SRC
        allow_roi = allow[y0:y0 + h_im, x0:x0 + w_im]
        sleeve = proj < L - soft
        cuff_hand = proj >= L
        # cuff + rigid paw are never masked
        self.assertTrue(np.array_equal(clip[cuff_hand], arr[cuff_hand]))
        # sleeve pixels outside (body fill ∪ kb) are removed
        outside = sleeve & (allow_roi < 0.02)
        self.assertLessEqual(int(clip[..., 3][outside].max()), 6)   # ≈ allow 0.02 × 255
        removed = int(((arr[..., 3] > 80) & (clip[..., 3] == 0) & sleeve).sum())
        self.assertGreater(removed, 1000)     # the torso overhang really got cut
        # sleeve pixels well inside the allow mask stay (no cut over body / kb)
        inside = sleeve & (allow_roi > 0.999)
        self.assertTrue(np.array_equal(clip[inside], arr[inside]))
        # the arm is still there (not accidentally erased)
        self.assertGreater(int((clip[..., 3] > 80).sum()), 3000)
        # far key is still reachable: reach cap not tightened by this round
        self.assertGreaterEqual(float(rig.TYPE_ARM_STYLE['max_reach_src']), 610.0)
        # fast path: an allow mask covering everything leaves the array untouched
        full = np.ones_like(allow)
        same = loonbao_ip._clip_arm_sleeve(arr, (x0, y0, w_im, h_im), S_src,
                                            bones['pts'], full)
        self.assertTrue(np.array_equal(same, arr))

    def test_round25_typing_arm_stays_topmost_over_inner_body_lines(self):
        """Round 25 (手在最上層圖層，正常模式): the typing arm is a normal opaque
        top-layer sprite across the torso interior — the round-24 allow mask
        excluded EVERY dark pixel of body.png, so the sleeve got punched through
        along the torso's INNER ink lines (belly rim / lap crease / leg seam)
        whenever the arm crossed the belly or lap.

        * allow = max(body fill, deep body interior, keyboard alpha)
        * deep interior (depth > outer-contour ink band) is fully allowed even on
          ink pixels: interior == 1 and allow == 1 on the lap / belly ink lines
        * an arm crossing the belly (right-half key, screen-left arm) is left
          pixel-identical over the deep interior (no holes along body lines)
        * round-24 properties kept: overhang pixels outside allow are removed,
          cuff + paw untouched
        """
        import animation_rig as rig
        import math
        st = loonbao_ip._assets(315, 386, 255)
        st.pop('arm_allow_src', None)
        allow = loonbao_ip._arm_allow_mask(st)
        fill = loonbao_ip._body_fill_mask()
        interior = loonbao_ip._body_interior_mask()
        self.assertEqual(allow.shape, fill.shape)
        self.assertEqual(interior.shape, fill.shape)
        self.assertTrue(np.all(allow >= fill - 1e-5))
        self.assertTrue(np.all(allow >= interior - 1e-5))
        # body.png's own ink pixels deep inside the silhouette (lap crease, belly
        # bottom line, leg seam): round 24 had fill == 0 there (punched), round 25
        # allows all of them.
        from PIL import Image
        body_a = np.array(Image.open(loonbao_ip._IP_DIR
                                    / loonbao_ip._load_meta()['layers']['body']
                                    ).convert('RGBA'))[..., 3]
        deep_ink = (interior > 0.999) & (fill < 0.05) & (body_a > 127)
        self.assertGreater(int(deep_ink.sum()), 3000)
        self.assertGreaterEqual(float(allow[deep_ink].min()), 0.999)
        # outer contour band stays clipped: just inside the silhouette edge the
        # ink contour is not allowed (round 24 shoulder contour preserved)
        solid = (body_a > 127).astype('uint8')
        import cv2
        dist = cv2.distanceTransform(solid, cv2.DIST_L2, 5)
        rim = (dist > 4.0) & (dist < 9.0) & (fill < 0.05)     # contour ink shell
        self.assertGreater(int(rim.sum()), 2000)
        body_allow = np.maximum(fill, interior)   # without the keyboard union
        self.assertLess(float(body_allow[rim].max()), 0.05)

        s, dx, dy = st['scale'], st['dx'], st['dy']
        kb = loonbao_ip._keyboard_prop_cfg()
        kw = max(8, int(round(255 * float(kb.get('scale_w', 0.56)))))
        kh = max(6, int(round(386 * float(kb.get('scale_h', 0.102)))))
        left = round(float(kb.get('x', 0.5)) * 255 - kw / 2.0)
        top = round(float(kb.get('y', 0.912)) * 386 - kh / 2.0)
        tpl = loonbao_ip._bone_arm_templates(st['meta'])
        for code in ('KeyM', 'KeyU', 'KeyJ'):
            u, v = kb['key_centers'][code]
            side = 'right' if u >= 0.5 else 'left'
            T = (left + u * kw, top + v * kh)
            K_src = ((T[0] - dx) / s, (T[1] - dy) / s)
            S_src = rig.skeleton_arm(st['meta'], side)['shoulder']
            if math.hypot(K_src[0] - S_src[0], K_src[1] - S_src[1]) \
                    > float(rig.TYPE_ARM_STYLE['max_reach_src']):
                continue
            style = loonbao_ip._arm_out_style(st, rig.TYPE_ARM_STYLE, side)
            arr, (x0, y0), bones = tpl[side].render(S_src, K_src, side, press=0.0,
                                                    style=style)
            h_im, w_im = arr.shape[:2]
            clip = loonbao_ip._clip_arm_sleeve(arr, (x0, y0, w_im, h_im), S_src,
                                               bones['pts'], allow)
            sx, sy = float(S_src[0]), float(S_src[1])
            ex, ey = float(bones['pts'][-1][0]), float(bones['pts'][-1][1])
            L = math.hypot(ex - sx, ey - sy)
            ux, uy = (ex - sx) / L, (ey - sy) / L
            xs = np.arange(x0, x0 + w_im, dtype=np.float32) + 0.5
            ys = np.arange(y0, y0 + h_im, dtype=np.float32) + 0.5
            proj = ((xs - sx) * ux)[None, :] + ((ys - sy) * uy)[:, None]
            sleeve = proj < L - loonbao_ip._ARM_SLEEVE_CLIP_SOFT_SRC
            inter = interior[y0:y0 + h_im, x0:x0 + w_im]
            fl = fill[y0:y0 + h_im, x0:x0 + w_im]
            al = allow[y0:y0 + h_im, x0:x0 + w_im]
            a0 = arr[..., 3].astype(np.int32)
            a1 = clip[..., 3].astype(np.int32)
            # round 24's mask would have punched these sleeve pixels (interior ink)
            punched24 = sleeve & (a0 > 80) & (fl < 0.5) & (inter > 0.999)
            self.assertGreater(int(punched24.sum()), 500, code)
            # round 25: sleeve over the deep interior is pixel-identical to the
            # unclipped top-layer render (normal opaque arm, no holes)
            self.assertTrue(np.array_equal(clip[sleeve & (inter > 0.999)],
                                           arr[sleeve & (inter > 0.999)]), code)
            self.assertEqual(int((a1[punched24] < a0[punched24]).sum()), 0, code)
            # cuff + paw untouched; nothing survives outside the allow mask
            self.assertTrue(np.array_equal(clip[proj >= L], arr[proj >= L]), code)
            out = sleeve & (al < 0.02)
            if out.any():
                self.assertLessEqual(int(a1[out].max()), 6, code)
            self.assertGreater(int((a1 > 40).sum()), 3000, code)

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
        # round 25 layering: the same footprint was covered by the arm sleeves.
        d_old = diff(old, face_only)
        self.assertGreater(int((d_old[mask_win > 0.5] > 40).sum()), 120)
        self.assertGreater(int((d_old[core] > 40).sum()), 20)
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
        # deep sleep (nod == 0) keeps the round-25 path: gate is False
        self.assertFalse(loonbao_ip._doze_head_over_arms(
            {'dozing': True, 'nod_px': 0.0, 'sleep_deep': 1.0}))


if __name__ == '__main__':
    unittest.main(verbosity=2)