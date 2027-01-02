# -*- coding: utf-8 -*-
"""Tests for the third IP: DJ 史太龍 (STALLION) Phase 1 assets + renderer."""
import json
import os
import sys
import unittest
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))

import numpy as np
from PIL import Image
from PySide6.QtCore import Qt
from PySide6.QtGui import QImage, QPainter
from PySide6.QtWidgets import QApplication

import shitailong_ip
from shitailong_ip import render_shitailong, groove_pose
from pet_actions import CharacterRegistry, ShiftChange

IP_DIR = ROOT / "assets" / "ips" / "shitailong"
LAYERS = ("base", "tail", "body", "head")


class DummyPet:
    def __init__(self, w=255, h=386, content_w=255.0):
        self._w, self._h, self._cw = w, h, content_w
        self.current = "idle"
        self.music_t = 0.0
        self._delete_pose = None
        self._props_called = False

    def width(self):
        return self._w

    def height(self):
        return self._h

    def _content_width(self):
        return self._cw

    def _draw_props(self, *a, **k):
        self._props_called = True
        raise AssertionError("DJ 史太龍 must own the full scene; shared keyboard/mouse must not draw")


class ShitailongTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])
        cls.meta = json.loads((IP_DIR / "meta.json").read_text(encoding="utf-8"))

    def _render(self, now, stage="all", pet=None):
        pet = pet or DummyPet()
        pet._shitailong_force_now = now
        img = QImage(255, 386, QImage.Format_ARGB32_Premultiplied)
        img.fill(Qt.transparent)
        p = QPainter(img)
        render_shitailong(pet, p, stage=stage)
        p.end()
        return img, pet

    def _arr(self, img):
        img = img.convertToFormat(QImage.Format_RGBA8888)
        w, h = img.width(), img.height()
        buf = bytes(img.constBits())
        return np.frombuffer(buf, np.uint8).reshape(h, w, 4).copy()

    def test_layers_rgba_full_canvas_and_alpha(self):
        w, h = self.meta["canvas"]
        self.assertEqual((w, h), (1373, 1717))
        for name in LAYERS:
            path = IP_DIR / self.meta["layers"][name]
            self.assertTrue(path.is_file(), name)
            im = Image.open(path)
            self.assertEqual(im.mode, "RGBA", name)
            self.assertEqual(im.size, (w, h), name)
            alpha = np.array(im)[..., 3]
            if name == "base":
                self.assertLess((alpha < 10).mean(), 0.45)
                self.assertGreater((alpha > 200).sum(), 1_300_000)
            else:
                self.assertGreater((alpha > 200).sum(), 5_000, name)
                self.assertGreater((alpha < 10).sum(), 500_000, name)

    def test_rest_composite_matches_base_no_lost_opaque(self):
        base = np.array(Image.open(IP_DIR / "base.png").convert("RGBA")).astype(np.int16)
        comp = None
        for name in self.meta["layer_order_back_to_front"]:
            im = Image.open(IP_DIR / self.meta["layers"][name]).convert("RGBA")
            comp = im if comp is None else Image.alpha_composite(comp, im)
        c = np.array(comp).astype(np.int16)
        lost = (base[..., 3] > 128) & (c[..., 3] < 80)
        self.assertEqual(int(lost.sum()), 0)
        opaque = base[..., 3] > 200
        diff = np.abs(c[..., :3][opaque] - base[..., :3][opaque]).mean()
        self.assertLess(float(diff), 1.0)

    def test_head_topmost_and_skeleton(self):
        self.assertEqual(self.meta["layer_order_back_to_front"], ["tail", "body", "head"])
        self.assertTrue(self.meta["head"]["topmost"])
        for key in ("root", "waist", "neck", "head", "tail1", "shoulder_L", "shoulder_R",
                    "paw_L", "paw_R", "deck_root", "jogL_spin", "jogR_spin", "x_fader"):
            self.assertIn(key, self.meta["skeleton"])
        for key, v in self.meta["skeleton"].items():
            self.assertEqual(len(v["pos"]), 2, key)
            self.assertIsInstance(v["parent"], (str, type(None)), key)
        self.assertEqual(self.meta["animations_done"][0].split()[0], "DJ-01")

    def test_renderer_owns_scene_and_stays_in_window(self):
        img, pet = self._render(0.12)
        self.assertFalse(pet._props_called)
        arr = self._arr(img)
        alpha = arr[..., 3]
        self.assertGreater(int((alpha > 200).sum()), 12_000)
        # every window edge stays transparent -> character, tail and notes are
        # never clipped by the 255x386 logical window
        for edge in (alpha[0, :], alpha[-1, :], alpha[:, 0], alpha[:, -1]):
            self.assertLess(int((edge > 40).sum()), 3)
        ys, xs = np.where(alpha > 40)
        self.assertGreaterEqual(xs.min(), 2)
        self.assertLessEqual(xs.max(), 252)
        self.assertGreaterEqual(ys.min(), 20)
        self.assertLessEqual(ys.max(), 384)

    def test_stages_and_motion(self):
        a0, _ = self._render(0.0, stage="all")
        a1, _ = self._render(0.0, stage="back")
        a2, _ = self._render(0.31, stage="all")
        n0, n1, n2 = self._arr(a0), self._arr(a1), self._arr(a2)
        # back stage already draws the whole character; front stage draws nothing
        self.assertGreater(int((n1[..., 3] > 200).sum()), 12_000)
        front, _ = self._render(0.0, stage="front")
        self.assertEqual(int((self._arr(front)[..., 3] > 10).sum()), 0)
        # motion actually changes pixels between beat and off-beat
        self.assertGreater(int(np.abs(n0.astype(np.int16) - n2.astype(np.int16)).sum()), 500_000)

    def test_groove_pose_bounds_and_period(self):
        p0 = groove_pose(0.0)
        p_half = groove_pose(0.5 / shitailong_ip._GROOVE_HZ)
        p_period = groove_pose(2.0 / shitailong_ip._GROOVE_HZ)
        self.assertAlmostEqual(p0["head_nod"], 300.0 * shitailong_ip._HEAD_NOD_FRAC, places=4)
        self.assertAlmostEqual(p_half["head_nod"], 0.0, places=4)
        for k in ("body_dx", "head_deg", "tail_deg"):
            self.assertAlmostEqual(p0[k], p_period[k], places=4)
        self.assertLessEqual(abs(p0["tail_deg"]), shitailong_ip._TAIL_SWING_DEG + 0.71)
        self.assertLessEqual(abs(p0["head_deg"]), shitailong_ip._HEAD_TILT_DEG + 0.29)

    def test_registry_has_three_ips_and_no_shared_props_during_shift(self):
        reg = CharacterRegistry()
        reg.register("loonbao", "龍寶", lambda *a, **k: None)
        reg.register("shitailong", "DJ 史太龍", lambda *a, **k: None)
        self.assertEqual(len(reg.entries), 3)
        sh = ShiftChange("loonbao")
        self.assertTrue(sh.request("shitailong", reg))
        self.assertEqual(sh.target, "shitailong")
        self.assertEqual(sh.SIDES["shitailong"], 1.0)
        src = (ROOT / "main.py").read_text(encoding="utf-8")
        self.assertIn("win.register_character('shitailong','DJ 史太龍',render_shitailong)", src)
        self.assertIn("old_key in ('axi','loonbao') and new_key in ('axi','loonbao')", src)


if __name__ == "__main__":
    unittest.main(verbosity=2)
