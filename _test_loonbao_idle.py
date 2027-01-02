# -*- coding: utf-8 -*-
"""Tests for Loonbao idle choreography, redrawn typing hand, and wiring."""
import json
import math
import os
import random
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))

import numpy as np
from PIL import Image
from PySide6.QtCore import Qt
from PySide6.QtGui import QImage, QPainter, QPixmap
from PySide6.QtWidgets import QApplication

import hand_animation as ha
import loonbao_idle as lidle
import loonbao_ip
import loonbao_expression as lbe
from _test_loonbao_expression import base_pet, resolve


class IdleLogicTests(unittest.TestCase):
    def test_scheduler_bag_no_immediate_repeat_and_pause(self):
        cfg = {'wait_seconds': [0.0, 0.0], 'actions': ['hug', 'look', 'whistle', 'think']}
        cyc = lidle.LoonbaoIdleCycle(cfg, rng=random.Random(7))
        now = 100.0
        seq = []
        for _ in range(80):
            got = cyc.step(now, True, False)
            if got != 'rest':
                seq.append(got)
                now += lidle.action_duration(got, cyc.cfg) + 0.02
            else:
                now += 0.02
            if len(seq) >= 12:
                break
        self.assertGreaterEqual(len(seq), 12)
        for a in seq:
            self.assertIn(a, ('hug', 'look', 'whistle', 'think'))
        for a, b in zip(seq, seq[1:]):
            self.assertNotEqual(a, b, seq)
        # Every action should appear within a reasonable window (bag fairness).
        for act in cfg['actions']:
            self.assertIn(act, seq[:12])
        # Pausing clears the countdown; next eligible tick starts a fresh wait.
        cyc2 = lidle.LoonbaoIdleCycle({'wait_seconds': [2.0, 2.0], 'actions': ['hug']})
        self.assertEqual(cyc2.step(200.01, False, False), 'rest')
        self.assertIsNone(cyc2.deadline)
        self.assertEqual(cyc2.step(200.02, True, False), 'rest')
        self.assertAlmostEqual(cyc2.deadline, 202.02, places=2)
        self.assertEqual(cyc2.step(201.5, True, False), 'rest')
        self.assertEqual(cyc2.step(202.5, True, False), 'hug')
        # Sign active suppresses everything.
        self.assertEqual(cyc2.step(203.0, True, True), 'rest')
        self.assertIsNone(cyc2.deadline)

    def test_think_timeline_phases(self):
        cfg = lidle.DEFAULT_CONFIG
        p = cfg['ponder_seconds']; idea = cfg['idea_seconds']; ty = cfg['type_seconds']
        s = lidle.state_for('think', 1.2, cfg)
        self.assertEqual(s['phase'], 'ponder')
        self.assertGreater(s['crossed_w'], 0.9)
        self.assertIsNone(s['bulb'])
        self.assertIsNone(s['typing'])
        self.assertGreater(abs(s['gaze'][0]), 0.05)

        s = lidle.state_for('think', p + 0.40, cfg)
        self.assertEqual(s['phase'], 'idea')
        self.assertIsNotNone(s['bulb'])
        self.assertAlmostEqual(s['bulb']['age'], 0.40, places=3)
        self.assertLess(s['crossed_w'], 0.2)

        # Lightbulb fades after idea + bulb_hold while typing has started.
        s = lidle.state_for('think', p + idea + cfg['bulb_hold_seconds'] + 0.05, cfg)
        self.assertEqual(s['phase'], 'type')
        self.assertIsNone(s['bulb'])

        # Settle phase clears typing and bulb.
        s = lidle.state_for('think', p + idea + ty + 0.05, cfg)
        self.assertEqual(s['phase'], 'settle')
        self.assertIsNone(s['typing'])
        self.assertIsNone(s['bulb'])

    def test_typing_keys_follow_keyboard_halves_and_enter_press(self):
        cfg = lidle.DEFAULT_CONFIG
        events, enter_t = lidle.typing_events(cfg)
        self.assertGreaterEqual(len(events), 4)
        # Every key is owned by the hand of its physical keycap half.
        self.assertEqual([s for _t, s, _c in events],
                         ['left', 'right', 'left', 'right', 'right', 'right'])
        for t, side, code in events:
            self.assertEqual(side, lidle._key_half(code))
            self.assertTrue(code)
            self.assertGreater(t, 0.0)
        # Only one hand is active at a time; the other hand rests.
        pose = lidle.typing_pose(events[0][0], cfg)
        self.assertEqual(pose['left']['code'], events[0][2])
        self.assertGreater(pose['left']['press'], 0.95)
        self.assertTrue(pose['left']['active'])
        self.assertFalse(pose['right']['active'])
        self.assertLess(pose['right']['press'], 0.05)
        # Second tap is right hand; left hand rests.
        pose = lidle.typing_pose(events[1][0], cfg)
        self.assertEqual(pose['right']['code'], events[1][2])
        self.assertGreater(pose['right']['press'], 0.95)
        self.assertTrue(pose['right']['active'])
        self.assertFalse(pose['left']['active'])
        # Left hand moves to Enter before pressing; right hand rests.
        pose = lidle.typing_pose(enter_t - 0.10, cfg)
        self.assertEqual(pose['left']['code'], cfg['enter_key'])
        self.assertTrue(pose['left']['active'])
        self.assertFalse(pose['right']['active'])
        self.assertLess(pose['left']['press'], 0.5)
        pose = lidle.typing_pose(enter_t, cfg)
        self.assertEqual(pose['left']['code'], cfg['enter_key'])
        self.assertGreater(pose['left']['press'], 0.95)
        self.assertTrue(pose['left']['active'])
        self.assertFalse(pose['right']['active'])
        self.assertLess(pose['right']['press'], 0.05)

    def test_hug_look_whistle_states(self):
        cfg = lidle.DEFAULT_CONFIG
        hug = lidle.state_for('hug', 2.0, cfg)
        self.assertEqual(hug['action'], 'hug')
        self.assertGreater(hug['crossed_w'], 0.95)
        look_a = lidle.state_for('look', 1.0, cfg)['gaze']
        look_b = lidle.state_for('look', 2.8, cfg)['gaze']
        self.assertLess(look_a[0], -0.5)
        self.assertGreater(look_b[0], 0.5)
        wh_a = lidle.state_for('whistle', 0.0, cfg)['mouth_scale']
        wh_b = lidle.state_for('whistle', 0.2625, cfg)['mouth_scale']
        self.assertNotAlmostEqual(wh_a, wh_b, places=2)
        self.assertTrue(0.9 <= wh_a <= 1.1 and 0.9 <= wh_b <= 1.1)
        rest = lidle.state_for('rest', 1.0, cfg)
        self.assertEqual(rest['crossed_w'], 0.0)
        self.assertIsNone(rest['typing'])

    def test_typing_arm_geometry_keeps_hand_rigid_and_hits_key(self):
        import json
        from unittest.mock import patch
        dx, dy, scale = -28.3, 103.6, 0.1718
        meta = json.loads((ROOT / 'assets/ips/loonbao/meta.json').read_text(encoding='utf-8'))
        st = loonbao_ip._assets(315, 386, 255)
        # Keyframe two-bone skin: fixed lowered shoulder -> straight arm bone
        # -> rigid hand bone (no elbow / middle joint node), one resample call.
        for side, T in [('left', (73.0, 347.0)), ('right', (137.0, 347.0)),
                        ('left', (121.0, 347.0)), ('right', (180.0, 352.0))]:
            tv = meta['arms'][side]['variants']['type']
            self.assertIn('wrist_row', tv)
            self.assertIn('finger_centers', tv)
            self.assertEqual(len(tv['finger_centers']), 3)
            for gone in ('hand_anchor', 'hand_tip', 'elbow', 'forearm_anchor', 'sleeve'):
                self.assertNotIn(gone, tv)
            sk = st['type_skin'][side]
            hand_len = (sk['h'] - 1 - int(tv['wrist_row'])) * scale * loonbao_ip._TYPE_HAND_SCALE
            self.assertAlmostEqual(hand_len, 101.0 * scale * loonbao_ip._TYPE_HAND_SCALE, places=5)
            S = (dx + meta['arms'][side]['shoulder'][0] * scale,
                 dy + meta['arms'][side]['shoulder'][1] * scale)
            angle = max(-8.0, min(8.0, (T[0] - S[0]) * 0.18))
            g = loonbao_ip._type_arm_pose(S, T, hand_len, angle)
            self.assertEqual(g['S'], S)  # shoulder anchor never moves
            self.assertAlmostEqual(g['wrist'][0], T[0] - math.sin(math.radians(angle)) * hand_len, places=6)
            self.assertAlmostEqual(g['wrist'][1], T[1] - math.cos(math.radians(angle)) * hand_len, places=6)
            calls = []
            def fake_bone(src, centers, m, shoulder, wrist, side_sign, presses, kx,
                          hand_scale, ang, quality, flex, sleeve_scale=1.0):
                calls.append((shoulder, wrist, side_sign, presses, ang, hand_scale, kx,
                              sleeve_scale))
                return np.zeros((8, 8, 4), dtype=np.uint8), (0.0, 0.0, 8.0, 8.0)
            with patch.object(loonbao_ip.rig, 'keyframe_bone_limb', side_effect=fake_bone):
                pm = QPixmap(315, 386)
                p = QPainter(pm)
                loonbao_ip._draw_type_arm(p, st, st['arms'][side], side, dx, dy, scale, S, T,
                                          press=0.8, code=('KeyJ' if side == 'left' else 'KeyF'))
                p.end()
            self.assertEqual(len(calls), 1)
            cs, cw, side_sign, presses, ang, hsc, kx, ssc = calls[0]
            self.assertEqual(cs, S)
            self.assertAlmostEqual(hsc, loonbao_ip._TYPE_HAND_SCALE)
            self.assertAlmostEqual(ssc, loonbao_ip._TYPE_SLEEVE_SCALE)
            self.assertAlmostEqual(cw[0], g['wrist'][0], places=5)
            self.assertAlmostEqual(cw[1], g['wrist'][1], places=5)
            self.assertEqual(side_sign, 1 if side == 'left' else -1)
            self.assertEqual(len(presses), 3)
            self.assertEqual(sum(1 for x in presses if x > 0.79), 1)
            self.assertAlmostEqual(ang, angle, places=5)
            self.assertAlmostEqual(kx, scale)
        # Unified rest-pose skeleton: shoulders sit on the resting arm top center,
        # lowered from y 946 to y 970 (round 16: 肩膀又掉太下来了、再上去一点 —
        # 986 raised 16 src px) so the stretching arm root clears the cheek without
        # sagging; shared by rest, typing, mouse, hold-head and sign layers.
        for side in ('left', 'right'):
            sh = meta['arms'][side]['shoulder']
            self.assertEqual(sh, meta['skeleton']['arms'][side]['shoulder'])
            self.assertEqual(sh, st['arms'][side]['shoulder_src'])
            self.assertGreaterEqual(sh[1], 935)
            self.assertLessEqual(sh[1], 990)
        self.assertEqual(meta['skeleton']['arms']['left']['shoulder'], [591, 970])
        self.assertEqual(meta['skeleton']['arms']['right']['shoulder'], [948, 970])
        # Round 16 hold-head anchor: canonical 970 + hug drop 26 = 996 on the left;
        # Round 37 raises ONLY the on-screen right shoulder 8 src px (drop 18 -> 988,
        # style override ``hug_style_by_side['right']``) so the right hold-head
        # sleeve overlaps the cheek exactly like the left arm.
        self.assertEqual(loonbao_ip.rig.hug_shoulder(meta, 'left', loonbao_ip.rig.HUG_ARM_STYLE)[1], 996.0)
        self.assertEqual(loonbao_ip.rig.hug_shoulder(meta, 'right', loonbao_ip.rig.HUG_ARM_STYLE)[1], 988.0)

    def test_assets_exist_with_three_finger_hand_and_thumb(self):
        base = ROOT / 'assets/ips/loonbao'
        meta = json.loads((base / 'meta.json').read_text(encoding='utf-8'))
        for side in ('left', 'right'):
            tv = meta['arms'][side]['variants']['type']
            with Image.open(base / f'arm_{side}_type.png') as im:
                self.assertEqual(im.mode, 'RGBA')
                self.assertEqual(im.size, (1536, 1536))
                arr = np.array(im)
            a = arr[..., 3]
            ys, xs = np.where(a > 20)
            self.assertEqual(tv['bbox'], [int(xs.min()), int(ys.min()),
                                          int(xs.max()) + 1, int(ys.max()) + 1])
            self.assertEqual(tv['wrist_row'], 283)
            self.assertGreaterEqual(tv['extend_src'], 0)
            # Reference-extracted 3-lobe typing paw: three separate fingertip lobes
            # with ink notches between them near the bottom of the unbroken arm.
            row = np.where(a[int(ys.max()) - 25, :] > 20)[0]
            runs, st0, pr = [], int(row[0]), int(row[0])
            for x in row[1:]:
                x = int(x)
                if x > pr + 1:
                    runs.append((st0, pr))
                    st0 = x
                pr = x
            runs.append((st0, pr))
            self.assertEqual(len(runs), 3, (side, runs))
            # No old segmented typing layers remain on disk.
            for gone in ('type_upper', 'type_sleeve', 'type_hand'):
                self.assertFalse((base / f'arm_{side}_{gone}.png').exists(), (side, gone))
        # Round 16/17: dedicated Q-style mouse grip paw (three short fingers
        # fanning OUTWARD onto the mouse + thumb peeking on the inner side, wrist
        # band collinear with the sleeve, no palm line); declared tip_src is the
        # contact point.
        for side in ('left', 'right'):
            mv = meta['arms'][side]['variants']['mouse_rig']
            self.assertEqual(mv['file'], f'arm_{side}_mouse_rig.png')
            with Image.open(base / mv['file']) as im:
                self.assertEqual(im.mode, 'RGBA')
                self.assertEqual(im.size, (1536, 1536))
                arr = np.array(im)[..., 3]
            ys, xs = np.where(arr > 20)
            self.assertEqual(mv['bbox'], [int(xs.min()), int(ys.min()),
                                          int(xs.max()) + 1, int(ys.max()) + 1])
            self.assertEqual(mv['wrist_row'], 283)
            self.assertGreaterEqual(mv['extend_src'], 0)
        lmv = meta['arms']['left']['variants']['mouse_rig']
        rmv = meta['arms']['right']['variants']['mouse_rig']
        self.assertAlmostEqual(lmv['tip_src'][0] + rmv['tip_src'][0], 1540.0, places=2)
        self.assertAlmostEqual(lmv['tip_src'][1], rmv['tip_src'][1], places=2)
        with Image.open(base / 'arms_crossed.png') as im:
            crossed = im.convert('RGBA')
        self.assertEqual(crossed.mode, 'RGBA')
        self.assertEqual(crossed.size, (1536, 1536))
        ca = np.array(crossed)[..., 3]
        ys, xs = np.where(ca > 10)
        self.assertGreater(int((ca > 200).sum()), 5000)
        self.assertLess(int(xs.min()), 700)
        self.assertGreater(int(xs.max()), 850)
        self.assertGreater(int(ys.min()), 850)
        # Round 15: the crossed-arms layer carries only the arms - the reference
        # chin outline has been stripped, so the layer's top boundary is a soft
        # shadow with no ink (otherwise a second face line shows under the chin).
        _carr = np.array(crossed)
        _clum = (0.299 * _carr[..., 0].astype(np.float32) + 0.587 * _carr[..., 1].astype(np.float32)
                 + 0.114 * _carr[..., 2].astype(np.float32))
        _ink_top = []
        for _x in range(600, 941, 4):
            _nz = np.where(_carr[:, _x, 3] > 128)[0]
            if len(_nz) == 0:
                continue
            _t = int(_nz.min())
            if bool(((_carr[_t:_t + 8, _x, 3] > 128) & (_clum[_t:_t + 8, _x] < 105)).any()):
                _ink_top.append(_x)
        self.assertEqual(_ink_top, [], 'round 15: crossed arms must not draw a second chin ink line')
        # Folded arms use the same butter-yellow fill as the body (not darker
        # orange reference tone).
        ca = np.array(crossed)
        cm = ((ca[..., 3] > 128) & (ca[..., 0] > 200)
              & (ca[..., 0].astype(int) - ca[..., 2].astype(int) > 80))
        body_arr = np.array(Image.open(base / 'body.png').convert('RGBA'))
        bm = ((body_arr[..., 3] > 128) & (body_arr[..., 0] > 200)
              & (body_arr[..., 0].astype(int) - body_arr[..., 2].astype(int) > 80))
        cmed = np.median(ca[cm][:, :3], axis=0)
        bmed = np.median(body_arr[bm][:, :3], axis=0)
        for ch in range(3):
            self.assertLessEqual(abs(float(cmed[ch]) - float(bmed[ch])), 6.0,
                                 (ch, cmed, bmed))
        for name in ('mouth_whistle.png', 'idea_bulb.png'):
            p = base / 'expr' / name
            self.assertTrue(p.is_file(), name)
            with Image.open(p) as im:
                self.assertEqual(im.mode, 'RGBA')
                self.assertEqual(im.size, (1536, 1536))
                self.assertGreater(int((np.array(im)[..., 3] > 100).sum()), 300, name)

    def test_whistle_mouth_digit_three_shared_style(self):
        import math as _math
        import animation_rig as rig
        self.assertEqual(rig.WHISTLE_MOUTH_STYLE['shape'], 'digit_3')
        pts = rig.whistle_three_points(756.0, 858.0)
        self.assertGreater(len(pts), 200)
        # Catmull-Rom polyline has rounded curvature, never sharp kinks
        turns = []
        for a, b, c in zip(pts, pts[1:], pts[2:]):
            v1 = (b[0] - a[0], b[1] - a[1])
            v2 = (c[0] - b[0], c[1] - b[1])
            a1 = _math.degrees(_math.atan2(v1[1], v1[0]))
            a2 = _math.degrees(_math.atan2(v2[1], v2[0]))
            d = (a2 - a1 + 180.0) % 360.0 - 180.0
            turns.append(abs(d))
        self.assertLess(max(turns), 14.0, max(turns))
        # Two right-facing lobes around an inner waist pinch ("3", not "o")
        top_lobe_x = max(x for x, y in pts if y < 858.0 - 8.0)
        bot_lobe_x = max(x for x, y in pts if y > 858.0 + 8.0)
        waist_x = min(x for x, y in pts if abs(y - 858.0) < 1.5)
        self.assertGreater(min(top_lobe_x, bot_lobe_x) - waist_x, 15.0)
        # Asset is a clean stroked "3" centred on the natural mouth slot (756, 858):
        # both lobe interiors stay transparent (no filled donut covering face).
        arr = np.array(Image.open(base := Path(__file__).resolve().parent /
                                  'assets/ips/loonbao/expr/mouth_whistle.png'))
        alpha = arr[..., 3]
        ys, xs = np.where(alpha > 128)
        self.assertLess(abs((xs.min() + xs.max()) * 0.5 - 756.0), 3.0)
        self.assertLess(abs((ys.min() + ys.max()) * 0.5 - 858.0), 5.0)
        self.assertEqual(int(alpha[845, 756]), 0)
        self.assertEqual(int(alpha[870, 756]), 0)
        self.assertEqual(int(alpha[858, 735]), 0)


class IdleSceneTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def _idle_pet(self, action, elapsed, now=1000.0):
        p = base_pet(now)
        info = lidle.state_for(action, elapsed, lidle.DEFAULT_CONFIG)
        info['action'] = action
        p.idle_action = action
        p._loonbao_idle_info = info
        p._loonbao_idle_elapsed = elapsed
        p._loonbao_idle_cfg = lidle.DEFAULT_CONFIG
        return p

    def test_expression_scenes_for_idle_actions(self):
        now = 1000.0
        ex = resolve(self._idle_pet('hug', 1.5, now), now)
        self.assertEqual((ex['scene'], ex['eyes'], ex['mouth']), ('idle_hug', 'eyes_open', 'mouth_neutral'))
        ex = resolve(self._idle_pet('look', 1.5, now), now)
        self.assertEqual(ex['scene'], 'idle_look')
        ex = resolve(self._idle_pet('curious', 1.5, now), now)
        self.assertEqual((ex['scene'], ex['eyes'], ex['mouth']), ('idle_curious', 'eyes_open', 'mouth_wink_tongue'))
        ex = resolve(self._idle_pet('whistle', 1.5, now), now)
        self.assertEqual((ex['scene'], ex['eyes'], ex['mouth']), ('idle_whistle', 'eyes_sleep', 'mouth_whistle'))
        ex = resolve(self._idle_pet('think', 1.5, now), now)
        self.assertEqual((ex['scene'], ex['eyes'], ex['fx']), ('idle_think', 'eyes_confused', 'question'))
        p = 3.0
        ex = resolve(self._idle_pet('think', p + 0.4, now), now)
        self.assertEqual((ex['scene'], ex['eyes'], ex['mouth']), ('idle_idea', 'eyes_surprised', 'mouth_laugh'))
        ex = resolve(self._idle_pet('think', p + 0.95 + 1.0, now), now)
        self.assertEqual((ex['scene'], ex['eyes'], ex['mouth']), ('idle_type', 'eyes_angry', 'mouth_neutral'))
        # Real typing always outranks the idle think scene.
        p2 = self._idle_pet('think', p + 1.0, now)
        p2._typing_active = True
        outer_t = now
        p2._type_targets = {'left': {'active': True, 'target': (100, 340)}}
        # Force a typing state by setting current + active flag used by _pick_scene.
        p2.current = 'type'
        self.assertEqual(resolve(p2, outer_t)['scene'], 'typing')

    def _render(self, pet, now):
        with patch.object(loonbao_ip.time, 'monotonic', return_value=now):
            pm = QPixmap(pet.width(), pet.height())
            pm.fill(Qt.transparent)
            painter = QPainter(pm)
            loonbao_ip.render_loonbao(pet, painter)
            painter.end()
        img = pm.toImage().convertToFormat(QImage.Format_RGBA8888)
        w, h = pet.width(), pet.height()
        arr = np.frombuffer(img.constBits(), np.uint8, count=w * h * 4).reshape(h, w, 4).copy()
        return arr

    def _warm_idle(self, action, elapsed, frames=8):
        p = self._idle_pet(action, elapsed)
        arr = None
        for i in range(frames):
            arr = self._render(p, 1000.0 + i * 0.05)
        return arr

    def test_render_idle_actions_smoke_and_key_features(self):
        idle = self._warm_idle('rest', 0.0)
        self.assertGreater(int((idle[..., 3] > 50).sum()), 5000)
        hug = self._warm_idle('hug', 2.0)
        self.assertGreater(int((hug[..., 3] > 50).sum()), 5000)
        # Folded arms change a meaningful patch of the torso/arm region.
        y0, y1, x0, x1 = 235, 330, 90, 230
        diff = np.abs(hug[y0:y1, x0:x1, :3].astype(int) - idle[y0:y1, x0:x1, :3].astype(int)).sum(-1)
        self.assertGreater(int((diff > 24).sum()), 150)
        whistle = self._warm_idle('whistle', 1.9)
        self.assertGreater(int((whistle[..., 3] > 50).sum()), 5000)
        think = self._warm_idle('think', 1.5)
        idea = self._warm_idle('think', 3.0 + 0.5)
        # Bulb sits above-right of the head: bright yellow there only during idea.
        st = loonbao_ip._assets(315, 386, 255)
        bx = int(round(st['dx'] + 1036 * st['scale']))
        by = int(round(st['dy'] + 382 * st['scale']))
        patch = idea[by - 3:by + 4, bx - 3:bx + 4]
        yellow = ((patch[..., 3] > 100) & (patch[..., 0] > 225) & (patch[..., 1] > 185)
                  & (patch[..., 2] < 170))
        self.assertGreater(int(yellow.sum()), 5)
        # Idle typing reaches a visible hand-on-key pose.
        typ = self._warm_idle('think', 3.0 + 0.95 + 0.60)
        self.assertGreater(int((typ[..., 3] > 50).sum()), 5000)
        self.assertGreater(int(np.abs(typ.astype(int) - idle.astype(int)).sum()), 1000)

    def test_real_typing_still_renders_with_new_hands(self):
        p = base_pet(1000.0)
        p.idle_action = 'rest'
        p.current = 'type'
        p._typing_active = True
        p._type_targets = {'left': {'active': True, 'target': (116.0, 345.0)},
                           'right': {'active': True, 'target': (147.0, 345.0)}}
        p.hand_press = {'left': 0.8, 'right': 0.0}
        arr = None
        for i in range(10):
            arr = self._render(p, 1000.0 + i * 0.05)
        self.assertGreater(int((arr[..., 3] > 50).sum()), 5000)
        self.assertEqual(resolve(p, 1000.5)['scene'], 'typing')

    def test_typing_prebaked_nodes_fixed_shoulder_no_realtime_skin(self):
        """Typing draws pre-baked smooth-curve nodes: fixed shoulder, small paw."""
        from unittest.mock import patch
        st = loonbao_ip._assets(315, 386, 255)
        dx, dy, scale = st['dx'], st['dy'], st['scale']
        pet = type('P', (), {})()
        pet.hand_press = {'left': 0.8, 'right': 0.8}
        P = {'typing_pose': True, 'mouse_w': 0.0, 'sway_deg': 0.0, 'lean_deg': 0.0}
        for side, cases in [('left', [('KeyJ', (121.2, 346.6)), ('Backspace', (69.0, 358.0)), ('KeyZ', (125.0, 341.0))]),
                            ('right', [('KeyF', (147.3, 346.6)), ('KeyQ', (180.6, 351.9)), ('KeyU', (108.0, 345.0))])]:
            A = st['arms'][side]
            S = (dx + A['shoulder_src'][0] * scale, dy + A['shoulder_src'][1] * scale)
            anchors = []
            for code, T in cases:
                pet._type_targets = {side: {'active': True, 'target': T, 'code': code},
                                     ('right' if side == 'left' else 'left'):
                                     {'active': False, 'target': None, 'code': None}}
                im = QImage(315, 386, QImage.Format_RGBA8888)
                im.fill(0)
                p = QPainter(im)
                with patch.object(loonbao_ip.rig, 'keyframe_bone_limb',
                                  side_effect=AssertionError('typing must not skin at runtime')):
                    loonbao_ip._draw_rig_arm(pet, p, st, side, 500.0, P)
                p.end()
                stt = pet.__dict__.get('_loonbao_arm_state', {}).get(side, {})
                anchors.append(S)
                self.assertEqual(stt.get('mode'), 'type')
                self.assertEqual(stt.get('last_pose_node'), code)
                arr = np.frombuffer(im.constBits(), dtype=np.uint8).reshape(386, 315, 4).copy()
                # Sleeve exists down along the mid forearm (root zone near the fixed
                # shoulder is clipped to the body silhouette, so probe mid-arm).
                br = stt.get('last_bone_rig') or {}
                Wsrc = br.get('W') or (A['rest_tip_src'][0], A['rest_tip_src'][1])
                Wwin = (dx + float(Wsrc[0]) * scale, dy + float(Wsrc[1]) * scale)
                mx, my = (S[0] + Wwin[0]) * 0.5, (S[1] + Wwin[1]) * 0.5
                x1, y1 = int(mx) - 14, int(my) - 14
                mid = arr[y1:y1 + 28, x1:x1 + 28, 3]
                self.assertGreater(int((mid > 50).sum()), 60, (side, code))
            self.assertTrue(all(a == anchors[0] for a in anchors), side)
        self.assertLessEqual(loonbao_ip._TYPE_HAND_SCALE, 0.9)
        self.assertGreaterEqual(loonbao_ip._TYPE_HAND_SCALE, 0.8)

    def test_dizzy_inner_skin_mirrors_paws_toward_head(self):
        st = loonbao_ip._assets(315, 386, 255)
        meta = loonbao_ip._load_meta()
        for side in ('left', 'right'):
            outer = st['type_skin'][side]
            inner = st['type_skin_inner'][side]
            hug_raw = loonbao_ip._build_type_skin(meta, side, variant='hug')
            hug_mir = loonbao_ip._build_type_skin(meta, side, mirror=True,
                                                  variant='hug')
            # Inner hold uses the compact little-palm art, flipped palm-in.
            self.assertEqual(inner['src'].shape, hug_mir['src'].shape)
            self.assertTrue(np.array_equal(inner['src'], hug_mir['src']))
            self.assertTrue(np.array_equal(inner['src'][:, ::-1], hug_raw['src']))
            self.assertLess(inner['h'], outer['h'])  # no long spread fingers
            self.assertEqual(inner['meta']['wrist_row'], 283)
            w = hug_raw['w']
            self.assertAlmostEqual(inner['meta']['wrist_center'],
                                   w - 1 - hug_raw['meta']['wrist_center'], places=4)
        # Hold angles turn inward: left 158 deg (+22 past up), right 202 deg.
        _, _, a0 = loonbao_ip._dizzy_arm_keyframe('left', 0.0)
        _, _, ah = loonbao_ip._dizzy_arm_keyframe('left', 1.0)
        _, _, rh = loonbao_ip._dizzy_arm_keyframe('right', 1.0)
        self.assertEqual(a0, 0.0)
        self.assertAlmostEqual(abs(ah), 180.0 + loonbao_ip._DIZZY_INWARD_DEG, places=4)
        self.assertAlmostEqual(rh, 180.0 + loonbao_ip._DIZZY_INWARD_DEG, places=4)

    def test_dizzy_arms_share_canonical_shoulder_and_curved_rig(self):
        """Hold-head arms share one fixed hug shoulder anchor and C1 BoneArmTemplate rig.

        Round 12 (手圖層在上，連接處注意，手可以稍微長些): arms are the TOPMOST
        layer drawn straight onto the painter — no merge_root_behind_torso masking,
        no shoulder socket, and no _clip_arm_root silhouette trim; root handled
        by the shared root-cap ramp reveal_straight_arm_root + hold tip =
        head_sides + reach.
        Round 14 (手臂與身體連接處下移些，固定錨點): the fixed anchor is
        hug_shoulder = canonical meta.skeleton shoulder dropped by
        HUG_ARM_STYLE['hug_anchor_drop_src'] (never moves between frames);
        hide_hug_inner_root melts the sleeve's inner half into the chest.
        """
        from unittest.mock import patch
        import animation_rig as rig
        st = loonbao_ip._assets(315, 386, 255)
        meta = loonbao_ip._load_meta()
        orig_render = rig.BoneArmTemplate.render
        orig_hide = rig.hide_hug_inner_root
        for u in (0.0, 0.25, 0.5, 0.75, 1.0):
            seen = []
            merge_calls = []
            reveal_calls = []
            clip_calls = []
            hide_calls = []

            def spy_render(tpl, S_src, K_src, side, *args, **kwargs):
                arr_u8, rect, bones = orig_render(tpl, S_src, K_src, side, *args, **kwargs)
                seen.append((side, tuple(float(v) for v in S_src), tuple(float(v) for v in K_src), bones))
                return arr_u8, rect, bones

            orig_merge = rig.merge_root_behind_torso

            def spy_merge(out, rect, cover_mask, mdx, mdy, mkx, sh, wr, mmp, fp=24.0):
                merge_calls.append((tuple(float(v) for v in sh), tuple(float(v) for v in wr)))
                return orig_merge(out, rect, cover_mask, mdx, mdy, mkx, sh, wr, mmp, fp)

            orig_reveal = rig.reveal_straight_arm_root

            def spy_reveal(out, rect, S_src, pts, **kwargs):
                reveal_calls.append((tuple(float(v) for v in S_src), kwargs))
                return orig_reveal(out, rect, S_src, pts, **kwargs)

            orig_clip = loonbao_ip._clip_arm_root

            def spy_clip(out, rect, S_src, pts, **kwargs):
                clip_calls.append((tuple(float(v) for v in S_src), tuple(rect)))
                return orig_clip(out, rect, S_src, pts, **kwargs)

            def spy_hide(out, rect, sil, shoulder, target, side, zone_src, **kwargs):
                hide_calls.append((side, tuple(float(v) for v in shoulder),
                                   tuple(float(v) for v in target), tuple(zone_src)))
                return orig_hide(out, rect, sil, shoulder, target, side, zone_src, **kwargs)

            with patch.object(rig.BoneArmTemplate, 'render', spy_render), \
                 patch.object(rig, 'merge_root_behind_torso', spy_merge), \
                 patch.object(rig, 'reveal_straight_arm_root', spy_reveal), \
                 patch.object(rig, 'hide_hug_inner_root', spy_hide), \
                 patch.object(loonbao_ip, '_clip_arm_root', spy_clip):
                pm = QPixmap(315, 386)
                p = QPainter(pm)
                loonbao_ip._draw_dizzy_arms(p, st, 1.0, {'dizzy_raise': u})
                p.end()
            self.assertEqual(len(seen), 2)
            self.assertEqual(len(merge_calls), 0)   # top layer, no hiding behind torso/cheek
            self.assertEqual(len(reveal_calls), 2)  # root-cap ramp (pad 0, fade 8) like typing/mouse
            self.assertEqual(len(clip_calls), 0)    # no silhouette trim
            self.assertEqual(len(hide_calls), 2)    # round 14: inner-half cheat melt near root
            import ast, inspect, textwrap
            fn_node = ast.parse(textwrap.dedent(inspect.getsource(loonbao_ip._draw_dizzy_arms))).body[0]
            fn_node.body = [n for n in fn_node.body if not (
                isinstance(n, ast.Expr) and isinstance(n.value, ast.Constant)
                and isinstance(n.value.value, str))]
            code_only = ast.unparse(fn_node)
            self.assertNotIn('merge_root_behind_torso(', code_only)
            self.assertNotIn('merge_root_behind_torso\n', code_only + '\n')
            self.assertNotIn('_draw_shoulder_socket', code_only)
            self.assertNotIn('_clip_arm_root', code_only)
            self.assertIn('reveal_straight_arm_root', code_only)
            self.assertIn('hug_shoulder', code_only)
            self.assertIn('hide_hug_inner_root', code_only)
            self.assertIn('drawImage', code_only)  # blitted straight onto the top layer
            for side, S, K, b in seen:
                sh = meta['skeleton']['arms'][side]['shoulder']
                # Round 14: fixed hug anchor = canonical shoulder dropped by the style drop
                # (Round 37: per-side merged style — right shoulder sits 8 src px higher).
                drop = float(rig.hug_side_style(rig.HUG_ARM_STYLE, side)['hug_anchor_drop_src'])
                self.assertAlmostEqual(S[0], float(sh[0]), places=5)
                self.assertAlmostEqual(S[1], float(sh[1]) + drop, places=5)
                self.assertAlmostEqual(float(b['S'][0]), float(sh[0]), places=4)
                self.assertAlmostEqual(float(b['S'][1]), float(sh[1]) + drop, places=4)
                # Rigid paw: constant 0.80 scale, never enlarged or shrunk during raise.
                self.assertAlmostEqual(float(b['hand_scale_effective']), float(rig.HUG_ARM_STYLE['hand_scale']), places=6)
                # C1 smooth rounded elbow: bounded curvature (radius > 40 source px -> no sharp joint).
                self.assertLess(float(b['kappa_max']), 1.0 / 40.0)
                # Fingertip lands on the hug target.
                self.assertLess(math.hypot(b['tip_actual'][0] - K[0], b['tip_actual'][1] - K[1]), 0.05)
                # Radius from fixed shoulder never collapses into the chest.
                self.assertGreater(math.hypot(K[0] - S[0], K[1] - S[1]), 10.0)
                if u == 1.0:
                    hs = meta['skeleton']['head_sides'][side]
                    sgn = -1.0 if side == 'left' else 1.0
                    # Round 12: hold tip reaches slightly longer/higher than raw head_sides.
                    # (Round 37: per-side style overrides — right paw reaches 18 src px inward.)
                    sst = rig.hug_side_style(rig.HUG_ARM_STYLE, side)
                    self.assertAlmostEqual(K[0], float(hs[0]) + sgn * sst['hug_reach_out_src'], places=4)
                    self.assertAlmostEqual(K[1], float(hs[1]) - sst['hug_reach_up_src'], places=4)
            for S_r, kw in reveal_calls:
                self.assertEqual(kw.get('pad_px'), loonbao_ip._ARM_ROOT_PAD_PX)
                self.assertEqual(kw.get('fade_px'), loonbao_ip._ARM_ROOT_FADE_PX)
                self.assertEqual(kw.get('pad_px'), 0.0)
            for side, sh, tg, zone in hide_calls:
                self.assertEqual(zone, tuple(rig.HUG_ARM_STYLE['hug_inner_hide_zone_src'][side]))
                self.assertGreater(zone[1], zone[0])
                self.assertEqual(sh[0], next(s[1][0] for s in seen if s[0] == side))
                self.assertEqual(sh[1], next(s[1][1] for s in seen if s[0] == side))
                self.assertEqual(tg[0], next(s[2][0] for s in seen if s[0] == side))
                self.assertEqual(tg[1], next(s[2][1] for s in seen if s[0] == side))

    def test_dizzy_shoulder_stays_on_torso_and_paw_follows_head_nod(self):
        """Round 13: two-anchor skeleton — shoulder/armpit welded to torso, paw welded to head.

        Body warp (``_warp_body_image``) nods ONLY the head (src rows <= 780:
        head_sides + hold target) by ``nod_px`` (torso-frame / src y axis)
        after the waist rotation; the shoulders (y 946) do not move. So the
        dizzy arms must be painted in the torso frame (nod=0) with the hold
        target shifted by (0, nod/scale) in src px — never translate the whole
        arm layer, and (round 36) never rotate the offset again by -ang: the
        painter's own waist rotation already carries it on screen.
        """
        from unittest.mock import patch
        import animation_rig as rig
        st = loonbao_ip._assets(315, 386, 255)
        meta = loonbao_ip._load_meta()
        scale = st['scale']
        ang_max = loonbao_ip._DIZZY_SWAY_DEG
        nod_max = 2.0 * loonbao_ip._DIZZY_BOB_PX   # (cos(phase)-1)*bob at phase=pi -> -8 px
        orig_render = rig.BoneArmTemplate.render
        orig_apply = loonbao_ip._apply_waist_rigid
        sgn = {'left': -1.0, 'right': 1.0}
        for ang, nod in ((0.0, 0.0), (0.0, -nod_max), (ang_max, -nod_max),
                         (-ang_max, -nod_max), (2.0, -3.0)):
            seen = []
            applied = []

            def spy_render(tpl, S_src, K_src, side, *args, **kwargs):
                arr_u8, rect, bones = orig_render(tpl, S_src, K_src, side, *args, **kwargs)
                seen.append((side, tuple(float(v) for v in S_src), tuple(float(v) for v in K_src), bones))
                return arr_u8, rect, bones

            def spy_apply(painter, stt, ang_, nod_=0.0):
                applied.append((float(ang_), float(nod_)))
                return orig_apply(painter, stt, ang_, nod_)

            with patch.object(rig.BoneArmTemplate, 'render', spy_render), \
                 patch.object(loonbao_ip, '_apply_waist_rigid', spy_apply):
                pm = QPixmap(315, 386)
                pnt = QPainter(pm)
                loonbao_ip._draw_dizzy_arms(pnt, st, 1.0,
                                            {'dizzy_raise': 1.0, 'sway_deg': ang, 'nod_px': nod})
                pnt.end()
            self.assertEqual(len(seen), 2)
            # 1) painter runs in the torso frame: the head nod is NOT applied to the arm layer
            #    (before round 13 the whole arm layer was translated by nod -> root slid off the armpit).
            self.assertEqual(len(applied), 1)
            self.assertAlmostEqual(applied[0][0], ang, places=6)
            self.assertEqual(applied[0][1], 0.0)
            # 2) per-frame hold offset in torso-frame src px = (0, nod / scale)
            #    (round 36: no extra R(-ang) — see _dizzy_hold_offset_src docstring).
            exp_off = np.array([0.0, nod / scale], dtype=float)
            for side, S, K, b in seen:
                sh = meta['skeleton']['arms'][side]['shoulder']
                hs = meta['skeleton']['head_sides'][side]
                # Round 14: fixed hug anchor (canonical shoulder + style drop) NEVER moves with the nod.
                # (Round 37: per-side style override — right shoulder raised 8 src px.)
                sst = rig.hug_side_style(rig.HUG_ARM_STYLE, side)
                drop = float(sst['hug_anchor_drop_src'])
                self.assertAlmostEqual(S[0], float(sh[0]), places=5)
                self.assertAlmostEqual(S[1], float(sh[1]) + drop, places=5)
                self.assertAlmostEqual(float(b['S'][0]), float(sh[0]), places=4)
                self.assertAlmostEqual(float(b['S'][1]), float(sh[1]) + drop, places=4)
                # Paw target = hold target + head-nod offset; the rigid paw tip lands on it.
                expK = np.array([float(hs[0]) + sgn[side] * sst['hug_reach_out_src'],
                                 float(hs[1]) - sst['hug_reach_up_src']], dtype=float) + exp_off
                self.assertLess(float(np.hypot(K[0] - expK[0], K[1] - expK[1])), 1e-3, (side, K, expK))
                self.assertLess(math.hypot(b['tip_actual'][0] - expK[0], b['tip_actual'][1] - expK[1]), 0.05)
                # Still a single smooth C1 arc, rigid paw 0.80, when the target moves under the nod.
                self.assertLess(float(b['kappa_max']), 1.0 / 40.0)
                self.assertAlmostEqual(float(b['hand_scale_effective']),
                                       float(rig.HUG_ARM_STYLE['hand_scale']), places=6)
            # 3) the offset is expressed in the torso frame: pure vertical nod/scale at ANY ang.
            if abs(nod) > 1e-6:
                self.assertAlmostEqual(exp_off[0], 0.0, places=9)
                self.assertLess(exp_off[1], 0.0)   # nod<0 (head bobs up) -> paw target moves up (src y decreases)
                self.assertAlmostEqual(exp_off[1] * scale, nod, places=6)
        # Round 36: big sway/lean (-17.5° = mouse lean 12° + dizzy sway 5.5°) must NOT
        # rotate the offset sideways (the old R(-ang) pushed the right paw ~14 src px
        # out, opening a background sliver between the right arm and the cheek).
        off = loonbao_ip._dizzy_hold_offset_src(st, -17.5, -nod_max)
        self.assertAlmostEqual(off[0], 0.0, places=9)
        self.assertAlmostEqual(off[1], -nod_max / scale, places=9)

    def test_dizzy_holds_both_head_sides_and_sways_with_body(self):
        st = loonbao_ip._assets(315, 386, 255)
        sx0, sy0, sx1, sy1 = 420, 520, 1120, 880
        x0 = max(0, int(st['dx'] + sx0 * st['scale']))
        x1 = min(315, int(st['dx'] + sx1 * st['scale']))
        y0 = max(0, int(st['dy'] + sy0 * st['scale']))
        y1 = min(386, int(st['dy'] + sy1 * st['scale']))
        base_t = 1000.374
        p = base_pet(base_t)
        p.idle_action = 'rest'
        p._loonbao_force_dizzy = True
        p._loonbao_force_dizzy_raise = 1.0
        p._loonbao_force_dizzy_phase = 0.0
        left = self._render(p, base_t)
        p2 = base_pet(base_t)
        p2.idle_action = 'rest'
        p2._loonbao_force_dizzy = True
        p2._loonbao_force_dizzy_raise = 1.0
        p2._loonbao_force_dizzy_phase = math.pi
        right = self._render(p2, base_t)
        calm = base_pet(base_t)
        calm.idle_action = 'rest'
        rest = self._render(calm, base_t)
        # Both head-side patches gain the holding paws/arms over rest pose.
        for px0, px1 in ((x0, int((x0 + x1) * 0.30)), (int((x0 + x1) * 0.70), x1)):
            d = np.abs(left[y0:y1, px0:px1, :3].astype(int)
                       - rest[y0:y1, px0:px1, :3].astype(int)).sum(-1)
            self.assertGreater(int((d > 24).sum()), 80, (px0, px1))
        # Between opposite sway phases the head/hands/body visibly shift.
        ds = np.abs(left[y0:y1, x0:x1, :3].astype(int)
                    - right[y0:y1, x0:x1, :3].astype(int)).sum(-1)
        self.assertGreater(int((ds > 24).sum()), 300)
        self.assertIn('_draw_dizzy_arms(', (ROOT / 'loonbao_ip.py').read_text(encoding='utf-8'))

    def test_single_hand_typing_keeps_other_arm_at_rest(self):
        p = base_pet(1000.0)
        p.idle_action = 'rest'
        p.current = 'type'
        p._typing_active = True
        p._mouse_active = False
        p.mouse_prop_pos = {'x': 0.14, 'y': 0.92}
        p._type_targets = {
            'left': {'active': False, 'target': None, 'code': None},
            'right': {'active': True, 'target': (180.0, 352.0), 'code': 'KeyP'},
        }
        p.hand_press = {'left': 0.0, 'right': 0.8}
        for i in range(10):
            self._render(p, 1000.0 + i * 0.05)
        modes = p.__dict__.get('_loonbao_arm_state', {})
        self.assertEqual(modes.get('right', {}).get('mode'), 'type')
        self.assertIsNone(modes.get('left', {}).get('mode'))

    def test_mouse_hand_continues_while_other_hand_types(self):
        p = base_pet(1000.0)
        p.idle_action = 'rest'
        p.current = 'type'
        p._typing_active = True
        p._mouse_active = True
        p.mouse_prop_pos = {'x': 0.14, 'y': 0.92}
        p._type_targets = {
            'left': {'active': False, 'target': None, 'code': None},
            # Round 16 reach cap: target within max_reach_src (here ~500 src from
            # the right shoulder at y=970) so the other hand still types.
            'right': {'active': True, 'target': (110.0, 352.0), 'code': 'KeyL'},
        }
        p.hand_press = {'left': 0.0, 'right': 0.8}
        for i in range(14):
            self._render(p, 1000.0 + i * 0.05)
        modes = p.__dict__.get('_loonbao_arm_state', {})
        self.assertEqual(modes.get('left', {}).get('mode'), 'mouse')
        self.assertEqual(modes.get('right', {}).get('mode'), 'type')

    def test_far_key_beyond_reach_cap_is_not_pressed(self):
        """Round 15 (手的长度要有限制，按不到的就不按了): a key farther than
        TYPE_ARM_STYLE['max_reach_src'] from the fixed shoulder is skipped (rest
        arm stays untouched, no stretched poke); a reachable key still pokes.
        Round 22: cap raised to 610 so ALL 60 calibrated keys (farthest
        Backquote ~603) are reachable — only off-keyboard targets are skipped."""
        cap = loonbao_ip.rig.TYPE_ARM_STYLE['max_reach_src']
        self.assertGreaterEqual(cap, 610.0)
        self.assertLess(cap, 640.0)
        p = base_pet(1000.0)
        p.idle_action = 'rest'
        p.current = 'type'
        p._typing_active = True
        p._mouse_active = False
        # (10, 352) in the 315 window -> src (~213, 1446): ~772 src from the right
        # shoulder, far beyond the cap (was the old PrintScreen cross-body slam).
        p._type_targets = {
            'left': {'active': False, 'target': None, 'code': None},
            'right': {'active': True, 'target': (10.0, 352.0), 'code': 'PrintScreen'},
        }
        p.hand_press = {'left': 0.0, 'right': 0.8}
        for i in range(10):
            self._render(p, 1000.0 + i * 0.05)
        modes = p.__dict__.get('_loonbao_arm_state', {})
        self.assertIsNone(modes.get('right', {}).get('mode'))
        self.assertIsNone(modes.get('right', {}).get('last_bone_rig'))
        # Same hand, reachable target -> pokes.
        p._type_targets['right'] = {'active': True, 'target': (180.0, 352.0), 'code': 'KeyK'}
        for i in range(10):
            self._render(p, 1000.0 + 0.5 + i * 0.05)
        modes = p.__dict__.get('_loonbao_arm_state', {})
        self.assertEqual(modes.get('right', {}).get('mode'), 'type')
        self.assertEqual(modes.get('right', {}).get('last_bone_rig', {}).get('mode'), 'type')

    def test_all_calibrated_keys_within_reach_cap(self):
        """Round 22 (左半边按钮都要按得到，键盘一分为二 左手左手右手右手):
        every one of the 60 calibrated keys must be within
        TYPE_ARM_STYLE['max_reach_src'] of the fixed shoulder of the hand that
        owns its half — no key is skipped for leaving the body outline."""
        import math
        import animation_rig as rig
        import hand_animation as ha
        cfg = json.loads((ROOT / 'config.json').read_text(encoding='utf-8'))
        kb = cfg['props']['keyboard']
        kc = kb.get('key_centers') or ha.KEYS
        self.assertEqual(len(kc), 60)
        st = loonbao_ip._assets(315, 386, 255)
        sc, dx, dy = st['scale'], st['dx'], st['dy']
        W, H, CW = 315, 386, 255.0
        kw = round(CW * kb.get('scale_w', .56)); kh = round(H * kb.get('scale_h', .102))
        left = round(kb.get('x', .5) * CW - kw / 2); top = round(kb.get('y', .912) * H - kh / 2)
        cap = rig.TYPE_ARM_STYLE['max_reach_src']
        S = {s: rig.skeleton_arm(st['meta'], s)['shoulder'] for s in ('left', 'right')}
        far = []
        halves = {'left': 0, 'right': 0}
        for code in kc:
            uv = ha.key_uv(code, kb); side = ha.hand_for(code, kb)
            self.assertIsNotNone(side)
            halves[side] += 1
            kx = left + uv[0] * kw; ky = top + uv[1] * kh
            d = math.hypot((kx - dx) / sc - S[side][0], (ky - dy) / sc - S[side][1])
            if d > cap:
                far.append((code, round(d, 1)))
        self.assertEqual(far, [], 'keys beyond reach cap: %s' % far)
        # keyboard split in two halves: left hand = viewer-left keys (uv<0.5),
        # right hand = viewer-right keys (uv>=0.5), Space to the right hand.
        self.assertEqual(halves['left'] + halves['right'], 60)
        self.assertGreater(halves['left'], 20)
        self.assertGreater(halves['right'], 20)

    def test_dizzy_spins_two_circles_then_recovers(self):
        class _Stub:
            pass
        d = _Stub()
        t0 = 50.0
        d._loonbao_dizzy_state = {
            'hold_start': t0,
            'hold_until': t0 + loonbao_ip._DIZZY_HOLD_SEC,
        }
        r = loonbao_ip._DIZZY_RAISE_SEC
        per = loonbao_ip._DIZZY_TURN_PERIOD
        p0 = loonbao_ip._dizzy_spin_phase(d, t0)
        p_lift = loonbao_ip._dizzy_spin_phase(d, t0 + r)
        p_one = loonbao_ip._dizzy_spin_phase(d, t0 + r + per)
        p_end = loonbao_ip._dizzy_spin_phase(d, t0 + r + 2 * per)
        p_after = loonbao_ip._dizzy_spin_phase(d, t0 + r + 3 * per)
        self.assertAlmostEqual(p0, 0.0, places=6)
        self.assertAlmostEqual(p_lift, 0.0, places=6)
        self.assertAlmostEqual(p_one, 2 * math.pi, places=6)
        self.assertAlmostEqual(p_end, 4 * math.pi, places=6)  # exactly two loops
        self.assertAlmostEqual(p_after, 4 * math.pi, places=6)  # no endless spin
        # Hold is finite and ends after both loops finish.
        self.assertLess(r + 2 * per, loonbao_ip._DIZZY_HOLD_SEC)
        self.assertGreater(loonbao_ip._DIZZY_HOLD_SEC, 1.5)
        self.assertLess(loonbao_ip._DIZZY_HOLD_SEC, 2.2)

    def test_main_and_config_are_wired(self):
        main_src = (ROOT / 'main.py').read_text(encoding='utf-8')
        self.assertIn('from loonbao_idle import LoonbaoIdleCycle', main_src)
        self.assertIn('self._loonbao_idle=LoonbaoIdleCycle(', main_src)
        self.assertIn('self._loonbao_idle.step(mono,eligible and not music_busy,self.sign_state!="hidden")', main_src)
        self.assertIn('self._loonbao_idle_info=self._loonbao_idle.state(mono)', main_src)
        ip_src = (ROOT / 'loonbao_ip.py').read_text(encoding='utf-8')
        self.assertIn('_draw_crossed_arms(', ip_src)
        self.assertIn('_draw_idle_bulb(', ip_src)
        self.assertIn('_draw_type_arm(', ip_src)
        cfg = json.loads((ROOT / 'config.json').read_text(encoding='utf-8'))
        lc = cfg['idle_actions']['loonbao']
        self.assertTrue(lc['enabled'])
        # r29: 'curious' (Axi's look-around) joined the shared bag; older configs
        # are migrated at load time by loonbao_idle.ensure_shared_actions.
        self.assertEqual(set(lc['actions']) - {'curious'}, {'hug', 'look', 'whistle', 'think', 'sleep'})
        self.assertIn('curious', lidle.ensure_shared_actions(lc)['actions'])
        self.assertEqual(lc['enter_key'], 'Enter')
        self.assertEqual(len(lc['type_keys']), 6)
        self.assertIn('ensure_shared_actions', main_src)


if __name__ == '__main__':
    unittest.main()