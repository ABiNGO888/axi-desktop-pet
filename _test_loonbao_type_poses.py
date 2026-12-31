# -*- coding: utf-8 -*-
"""Tests for pre-baked smooth-curve whole-arm typing keyframe nodes."""
import json
import math
import os
import unittest
from pathlib import Path
from unittest.mock import patch

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

ROOT = Path(__file__).resolve().parent
import sys
sys.path.insert(0, str(ROOT))

import numpy as np
from PIL import Image
from scipy.ndimage import map_coordinates
from PySide6.QtWidgets import QApplication
from PySide6.QtGui import QImage, QPainter

app = QApplication.instance() or QApplication([])

import arm_keyframe_poses as akp
import hand_animation as ha
import loonbao_ip as loonbao_ip


class LoonbaoTypePoseTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.ip_dir = ROOT / 'assets' / 'ips' / 'loonbao'
        cls.meta = json.loads((cls.ip_dir / 'meta.json').read_text(encoding='utf-8'))
        cls.lib = akp.KeyframePoseLibrary(cls.ip_dir / 'poses_type')

    def test_all_keys_have_baked_nodes_on_both_hands(self):
        self.assertTrue(bool(self.lib), 'poses_type manifest missing')
        self.assertEqual(len(self.lib.poses), 2 * len(ha.KEYS))
        for side in ('left', 'right'):
            for code in ha.KEYS:
                self.assertIsNotNone(self.lib.resolve(side, code), (side, code))

    def test_shared_skeleton_shoulder_small_hand_and_zero_wrist_kink(self):
        skel_sh = {s: self.meta['skeleton']['arms'][s]['shoulder'] for s in ('left', 'right')}
        for key, p in self.lib.poses.items():
            side = p['side']
            # Legacy baked pose library (runtime no longer references poses_type):
            # x stays on the canonical shoulder, y was baked before round 15 lowered
            # the canonical shoulder (946 -> 986) and is kept only for compat tests.
            self.assertEqual(p['shoulder_src'][0], float(skel_sh[side][0]), key)
            self.assertIn(p['shoulder_src'][1], (946.0, float(skel_sh[side][1])), key)
            # Paw fixed at 0.80 (never enlarged); sleeve width scale fixed 0.82
            self.assertAlmostEqual(p['hand_scale'], 0.80, places=6)
            self.assertAlmostEqual(p['sleeve_scale'], 0.82, places=6)
            # Curve end tangent equals palm direction -> no angle joint at wrist
            self.assertLessEqual(p['wrist_kink_deg'], 0.05, key)
            # Curvature bounded -> inner radius far exceeds sleeve half width (~42px)
            self.assertLessEqual(p['kappa_max'], 0.0105, key)
            # Selected finger pad lands on its key centre (2px inside tip pad)
            d = math.hypot(p['tip_src'][0] - p['key_src'][0],
                           p['tip_src'][1] - p['key_src'][1])
            self.assertLessEqual(d, 2.5, (key, d))

    def test_cross_section_width_is_uniform_and_never_twisted(self):
        """Actual PNG alpha tube: narrow width variance, tiny step, centred."""
        for key in ('left:KeyJ', 'left:KeyQ', 'left:Backspace', 'left:KeyU',
                    'right:KeyF', 'right:KeyP', 'right:KeyZ', 'right:KeyJ'):
            p = self.lib.poses[key]
            arr = np.array(Image.open(self.ip_dir / 'poses_type' / p['file']).convert('RGBA'))[..., 3].astype(np.float32)
            rx, ry = p['rect_src'][0], p['rect_src'][1]
            S = np.array(p['shoulder_src'], dtype=float)
            a = math.radians(p['angle_deg'])
            d1 = np.array([math.sin(a), math.cos(a)])
            P3 = np.array(p['wrist_src'], dtype=float) + d1 * (16.0 * 0.80)
            pts, _, norm, _, _ = akp.solve_smooth_curve(
                S, P3, p['angle_deg'], bend_sign=(-1.0 if p['side'] == 'left' else 1.0))
            us = np.arange(-70.0, 70.1, 0.5)
            widths, shifts = [], []
            for f in np.linspace(0.15, 0.78, 26):
                idx = min(len(pts) - 1, int(f * (len(pts) - 1)))
                pos = pts[idx][None, :] + us[:, None] * norm[idx][None, :]
                al = map_coordinates(arr, [pos[:, 1] - ry, pos[:, 0] - rx], order=1)
                m = al > 128
                self.assertGreater(int(m.sum()), 2, (key, f))
                uu = us[m]
                widths.append(uu.max() - uu.min())
                shifts.append(abs(0.5 * (uu.max() + uu.min())))
            self.assertTrue(74.0 <= float(np.median(widths)) <= 92.0, (key, np.median(widths)))
            self.assertLessEqual(max(widths) - min(widths), 10.0, (key, widths))
            self.assertLessEqual(float(np.max(np.abs(np.diff(widths)))), 3.0, key)
            self.assertLessEqual(max(shifts), 5.0, (key, shifts))

    def test_runtime_does_no_realtime_skinning_and_switches_immediately(self):
        pet = type('P', (), {})()
        pet._type_targets = {'left': {'active': True, 'target': (121.2, 346.6), 'code': 'KeyJ'},
                             'right': {'active': False, 'target': None, 'code': None}}
        pet.hand_press = {'left': 0.8, 'right': 0.0}
        pet.current = 'type'
        st = loonbao_ip._assets(315, 386, 255)
        P = {'typing_pose': True, 'mouse_w': 0.0, 'sway_deg': 0.0}
        with patch.object(loonbao_ip.rig, 'keyframe_bone_limb', side_effect=AssertionError('no runtime skin')) as m1, \
             patch.object(loonbao_ip.rig, 'skin_user_limb', side_effect=AssertionError('no runtime skin')) as m2:
            im = QImage(315, 386, QImage.Format_RGBA8888)
            im.fill(0)
            p = QPainter(im)
            loonbao_ip._draw_rig_arm(pet, p, st, 'left', 100.0, P)
            p.end()
        self.assertEqual(m1.call_count, 0)
        self.assertEqual(m2.call_count, 0)
        st_arm = pet.__dict__['_loonbao_arm_state']['left']
        self.assertEqual(st_arm['last_pose_node'], 'KeyJ')

        # Switching to a distant key picks that node on the FIRST frame (no chase lag)
        pet._type_targets['left'] = {'active': True, 'target': (69.0, 358.0), 'code': 'Backspace'}
        im2 = QImage(315, 386, QImage.Format_RGBA8888)
        im2.fill(0)
        p2 = QPainter(im2)
        loonbao_ip._draw_rig_arm(pet, p2, st, 'left', 100.016, P)
        p2.end()
        self.assertEqual(st_arm['last_pose_node'], 'Backspace')

    def test_shared_node_engine_is_ip_agnostic(self):
        """Curve solver + node player work for any IP skeleton/codes (not loonbao-only)."""
        # Generic future IP shoulder / arbitrary key codes
        pts, tang, norm, arc_len, info = akp.solve_smooth_curve(
            [1800.0, 1200.0], [1520.0, 1780.0], -9.0, bend_sign=1.0)
        self.assertGreater(arc_len, 400.0)
        self.assertLess(abs(info['end_tangent_deg'] - (-9.0)), 1e-6)
        self.assertEqual(len(pts), len(tang))
        # Spatial fallback works for unknown codes on custom code space
        lib = akp.KeyframePoseLibrary.__new__(akp.KeyframePoseLibrary)
        lib.folder = ROOT
        lib.manifest = {'poses': {
            'left:KeyW': {'code': 'KeyW', 'key_src': [100.0, 500.0], 'rect_src': [0, 0, 10, 10],
                          'shoulder_src': [90, 450], 'tip_src': [100, 500], 'file': 'none.png'},
            'left:KeyO': {'code': 'KeyO', 'key_src': [400.0, 500.0], 'rect_src': [0, 0, 10, 10],
                          'shoulder_src': [90, 450], 'tip_src': [400, 500], 'file': 'none2.png'},
        }}
        lib.poses = lib.manifest['poses']
        lib._img_cache = {}
        lib._max_imgs = 4
        self.assertEqual(lib.resolve('left', 'KeyF18', (390.0, 505.0))['code'], 'KeyO')
        self.assertEqual(lib.resolve('left', 'KeyW')['code'], 'KeyW')


if __name__ == '__main__':
    unittest.main()
