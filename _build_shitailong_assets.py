"""Build 史太龍 (STALLION) DJ — Phase 1 layered assets from the confirmed v4 art.

Source: assets/ips/shitailong/source_v4_rgb.png (1373x1717, white-paper bg)
Outputs (same 1373x1717 canvas, RGBA):
  base.png  — clean transparent master (matte removed, dust dropped)
  head.png  — whole head + horns (topmost layer; includes a small overlap rim)
  body.png  — torso/jacket/headphones/arms/hands/deck, with neck+headphone fill
              underneath the head and tail removed where the tail layer owns it
  tail.png  — visible tail (+ hidden overlap under the right sleeve)

Run: python _build_shitailong_assets.py
"""
from __future__ import annotations

import json
from pathlib import Path

import cv2
import numpy as np
from PIL import Image, ImageDraw

ROOT = Path(__file__).resolve().parent
IP_DIR = ROOT / "assets" / "ips" / "shitailong"
SRC = IP_DIR / "source_v4_rgb.png"

HEAD_POLY = [
    (0, 0), (1373, 0), (1373, 650), (1006, 650), (1002, 690), (998, 715),
    (986, 738), (972, 760), (956, 785), (932, 810), (905, 833), (878, 852),
    (838, 870), (802, 886), (768, 902), (735, 919), (702, 937), (668, 950),
    (630, 958), (590, 961), (540, 959), (495, 951), (455, 940), (425, 925),
    (400, 902), (378, 875), (362, 850), (345, 825), (320, 800), (292, 775),
    (262, 748), (245, 720), (238, 690), (240, 650), (0, 650),
]

# Sleeve/tail seam, derived from the white sleeve's right edge + its ink rim.
# Left of the seam stays in body.png (sleeve on top); right of it is tail.png.
TAIL_BOUNDARY_ANCHORS = [
    (900, 1118.0), (930, 1122.0), (950, 1126.0), (970, 1128.0),
    (990, 1134.0), (1010, 1140.0), (1030, 1147.0), (1050, 1156.0),
    (1070, 1168.0), (1090, 1181.0), (1110, 1192.0), (1130, 1201.0),
    (1150, 1210.0), (1170, 1215.0), (1190, 1216.0), (1210, 1214.0),
    (1230, 1209.0), (1250, 1196.0), (1268, 1175.0), (1300, 1168.0),
]


def matte_foreground(rgb: np.ndarray) -> np.ndarray:
    """Remove the off-white paper backdrop by border-connected flood and keep
    only the largest foreground component (drops paper dust / scanner specks)."""
    h, w = rgb.shape[:2]
    mn = rgb.min(axis=2).astype(np.int16)
    mx = rgb.max(axis=2).astype(np.int16)
    light = ((mn > 168) & ((mx - mn) < 58)).astype(np.uint8)
    _, labels, stats, _ = cv2.connectedComponentsWithStats(light, connectivity=4)
    border_ids = set(labels[0, :].tolist()) | set(labels[-1, :].tolist()) \
        | set(labels[:, 0].tolist()) | set(labels[:, -1].tolist())
    border_ids.discard(0)
    bg = np.zeros((h, w), bool)
    for i in border_ids:
        if stats[i, cv2.CC_STAT_AREA] > 30:
            bg |= labels == i
    fg = ~bg
    _, lab2, st2, _ = cv2.connectedComponentsWithStats(fg.astype(np.uint8), connectivity=8)
    big = 1 + int(np.argmax(st2[1:, cv2.CC_STAT_AREA]))
    keep = lab2 == big
    # Pull the matte 2px inside the thick ink outline: the raw flood leaves
    # anti-aliased grey/white paper pixels on the outer rim, which read as a
    # fuzzy white halo as soon as a layer rotates.
    keep_u8 = keep.astype(np.uint8)
    keep_u8 = cv2.erode(keep_u8, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (5, 5)))
    alpha = cv2.GaussianBlur(keep_u8.astype(np.float32) * 255.0, (0, 0), 0.8)
    out = np.dstack([rgb, np.clip(alpha, 0, 255).astype(np.uint8)])
    return out


def make_head_mask(base: np.ndarray) -> np.ndarray:
    h, w = base.shape[:2]
    m = Image.new("L", (w, h), 0)
    ImageDraw.Draw(m).polygon(HEAD_POLY, fill=255)
    pm = (np.array(m) > 0).astype(np.uint8)
    # 12px outward overlap swallows the ink rim + gives hidden seam allowance.
    pm_d = cv2.dilate(pm, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (25, 25))) > 0
    return pm_d & (base[..., 3] > 8)


def make_tail_masks(base: np.ndarray):
    h, w = base.shape[:2]
    ys, xs = np.mgrid[0:h, 0:w]
    ay = np.array([p[0] for p in TAIL_BOUNDARY_ANCHORS], np.float32)
    ax = np.array([p[1] for p in TAIL_BOUNDARY_ANCHORS], np.float32)
    bound = np.interp(np.arange(h), ay, ax).astype(np.float32)[:, None]
    fg = base[..., 3] > 8
    band_y = (ys >= 905) & (ys <= 1268)
    # tail layer: everything right of the sleeve/tail seam (+4px hidden overlap
    # to the left; body stays in front and covers it).
    tail_mask = fg & band_y & (xs >= bound - 5)
    # body seam sits 2px left of the boundary (inside the shared ink rim), so
    # no tail-outline whisker is left poking out when the tail swings.
    body_remove = fg & band_y & (xs >= bound - 2)
    return tail_mask, body_remove, tail_mask


def build():
    rgb = np.array(Image.open(SRC).convert("RGB"))
    base = matte_foreground(rgb)
    h, w = base.shape[:2]
    Image.fromarray(base, "RGBA").save(IP_DIR / "base.png")

    # ---- head + body ------------------------------------------------------
    head_mask = make_head_mask(base)
    head_alpha = cv2.GaussianBlur(head_mask.astype(np.float32), (0, 0), 0.6)
    head = base.copy()
    head[..., 3] = np.clip(base[..., 3].astype(np.float32) * head_alpha, 0, 255).astype(np.uint8)

    body = base.copy()
    body[..., 3] = np.where(head_mask, 0, base[..., 3]).astype(np.uint8)
    # fill band hidden under the head near the neck/headphones: exposed slivers
    # during small nods/tilts show neck + cup continuation instead of holes.
    body_fg = ((base[..., 3] > 128) & (~head_mask)).astype(np.uint8)
    near = cv2.dilate(body_fg, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (45, 45))) > 0
    band = head_mask & near
    band[:610] = False
    # also grow the band 5px outside the cut so the seam has zero alpha dip
    band_d = cv2.dilate(band.astype(np.uint8),
                        cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (11, 11))) > 0
    # stay strictly INSIDE the head mask: painting outward would leave a smear
    # halo visible beside the head when it tilts.
    band_fill = band_d & near & head_mask
    band_fill[:605] = False
    inp_mask = (head_mask & near).astype(np.uint8) * 255
    inp = cv2.inpaint(cv2.cvtColor(base[..., :3], cv2.COLOR_RGB2BGR), inp_mask, 7,
                      cv2.INPAINT_TELEA)
    inp = cv2.cvtColor(inp, cv2.COLOR_BGR2RGB)
    fill_w = cv2.GaussianBlur(band_fill.astype(np.float32), (0, 0), 1.2)
    fill_w = np.clip(fill_w, 0.0, 1.0)
    body[..., :3] = np.clip(inp * fill_w[..., None] + body[..., :3] * (1 - fill_w[..., None]),
                            0, 255).astype(np.uint8)
    # fill is opaque wherever the band is solid (hidden under head at rest)
    body[..., 3] = np.maximum(body[..., 3], (band_fill.astype(np.uint8) * 255))

    # ---- tail -------------------------------------------------------------
    tail_mask, body_remove, tail_core = make_tail_masks(base)
    tail = base.copy()
    tail[..., 3] = np.where(tail_mask, tail[..., 3], 0).astype(np.uint8)
    # tail already sits behind body; remove its visible pixels from body so
    # moving the tail never leaves a duplicate behind.
    body[..., 3] = np.where(body_remove, 0, body[..., 3]).astype(np.uint8)
    Image.fromarray(head, "RGBA").save(IP_DIR / "head.png")
    Image.fromarray(body, "RGBA").save(IP_DIR / "body.png")
    Image.fromarray(tail, "RGBA").save(IP_DIR / "tail.png")

    # ---- validation: composite in z-order reproduces base at rest ---------
    comp = Image.alpha_composite(Image.fromarray(tail, "RGBA"), Image.fromarray(body, "RGBA"))
    comp = Image.alpha_composite(comp, Image.fromarray(head, "RGBA"))
    ca = np.array(comp).astype(np.int16)
    ba = base.astype(np.int16)
    # compare premultiplied colours so transparent RGB noise is ignored
    def premul(arr):
        a = arr[..., 3:4].astype(np.float32) / 255.0
        return np.concatenate([arr[..., :3].astype(np.float32) * a, arr[..., 3:4].astype(np.float32)], axis=2)
    d = np.abs(premul(ca) - premul(ba))
    opaque = (base[..., 3] > 200)
    print("composite diff (opaque): mean=%.3f p99=%.3f max=%.1f" % (
        d[opaque][:, :3].mean(), np.percentile(d[opaque][:, :3], 99), d[opaque][:, :3].max()))
    print("alpha diff: mean=%.3f max=%.1f" % (d[..., 3].mean(), d[..., 3].max()))
    # visible seam check: count composite pixels whose alpha dropped >24 vs base
    lost = (ba[..., 3] > 128) & (ca[..., 3] < 80)
    print("lost-opaque pixels:", int(lost.sum()), "of", int((ba[..., 3] > 128).sum()))

    # ---- meta -------------------------------------------------------------
    fg_y, fg_x = np.where(base[..., 3] > 8)
    bbox = [int(fg_x.min()), int(fg_y.min()), int(fg_x.max()) + 1, int(fg_y.max()) + 1]
    meta = {
        "id": "shitailong",
        "name": "DJ 史太龍",
        "english_name": "STALLION",
        "canvas": [w, h],
        "content_bbox": bbox,
        "source": "assets/ips/shitailong/source_v4_rgb.png",
        "version": "0.1.0",
        "phase": "phase1_layers_ready",
        "layers": {
            "base": "base.png",
            "tail": "tail.png",
            "body": "body.png",
            "head": "head.png",
        },
        "layer_order_back_to_front": ["tail", "body", "head"],
        "tail": {"pivot": [1188, 1120], "tip": [1326, 975], "file": "tail.png", "layer": "tail"},
        "head": {"pivot": [642, 900], "file": "head.png", "topmost": True},
        "anchors": {
            "root": [687, 1682],
            "waist": [650, 1160],
            "neck": [642, 900],
            "head_center": [640, 520],
            "shoulder_left": [360, 1010],
            "shoulder_right": [1010, 990],
            "paw_left_rest": [285, 1265],
            "paw_right_rest": [1040, 1265],
            "headphone_left": [420, 960],
            "headphone_right": [860, 980],
            "tail_root": [1188, 1120],
            "deck_root": [687, 1500],
            "jog_left": [305, 1440],
            "jog_right": [1045, 1440],
            "x_fader": [690, 1405],
            "vol_left": [605, 1360],
            "vol_right": [765, 1360],
            "knob_1": [600, 1455],
            "knob_2": [680, 1455],
            "knob_3": [765, 1455],
            "knob_4": [840, 1455],
        },
        "skeleton": {
            "root": {"parent": None, "pos": [687, 1682]},
            "waist": {"parent": "root", "pos": [650, 1160]},
            "torso": {"parent": "waist", "pos": [650, 1100]},
            "neck": {"parent": "torso", "pos": [642, 900]},
            "head": {"parent": "neck", "pos": [642, 900]},
            "tail1": {"parent": "waist", "pos": [1188, 1120]},
            "tail2": {"parent": "tail1", "pos": [1262, 1085]},
            "tail3": {"parent": "tail2", "pos": [1308, 1015]},
            "shoulder_L": {"parent": "torso", "pos": [360, 1010]},
            "shoulder_R": {"parent": "torso", "pos": [1010, 990]},
            "paw_L": {"parent": "shoulder_L", "pos": [285, 1265]},
            "paw_R": {"parent": "shoulder_R", "pos": [1040, 1265]},
            "deck_root": {"parent": "root", "pos": [687, 1500]},
            "jogL_spin": {"parent": "deck_root", "pos": [305, 1440]},
            "jogR_spin": {"parent": "deck_root", "pos": [1045, 1440]},
            "x_fader": {"parent": "deck_root", "pos": [690, 1405]},
            "vol_L": {"parent": "deck_root", "pos": [605, 1360]},
            "vol_R": {"parent": "deck_root", "pos": [765, 1360]},
            "knob1": {"parent": "deck_root", "pos": [600, 1455]},
            "knob2": {"parent": "deck_root", "pos": [680, 1455]},
            "knob3": {"parent": "deck_root", "pos": [765, 1455]},
            "knob4": {"parent": "deck_root", "pos": [840, 1455]},
        },
        "animations_done": ["DJ-01 groove_idle (prototype)"],
        "animations_pending": [
            "DJ-02 nod", "DJ-03 clamp_adjust", "DJ-04 scratch", "DJ-05 crossover",
            "DJ-06 palm_up", "DJ-07 both_hands_up", "DJ-08 point", "DJ-09 clap",
            "DJ-10 headphones_on_off", "DJ-11 sway_bliss", "DJ-12 brag",
            "DJ-13 doze", "DJ-14 glance", "DJ-15 money_rain",
        ],
    }
    (IP_DIR / "meta.json").write_text(json.dumps(meta, ensure_ascii=False, indent=2),
                                      encoding="utf-8")
    print("wrote", IP_DIR, "bbox", bbox)


if __name__ == "__main__":
    build()
