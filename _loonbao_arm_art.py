# -*- coding: utf-8 -*-
"""Loonbao v4 arms: keep the original shoulder/sleeve pixels above the wrist
(seamless shoulder, no patch) and replace only the claw-like hand below with a
freshly drawn four-short-finger + thumb hand resting naturally on the thigh.
"""
from __future__ import annotations

import numpy as np
from PIL import Image, ImageDraw, ImageFilter

CANVAS = 1536
WRIST_CUT_Y = 1118
MIRROR_SUM = 1539.0
SHOULDER_L = (588, 1030)
REST_TIP_L = (578, 1212)
HAND_FILL = (253, 206, 79, 255)
INK = (35, 29, 23, 255)
SS = 2  # supersample for the hand crop


def _render_hand_left_crop(x0, y0, x1, y1):
    """Render the left hand inside the given crop box (canvas coords)."""
    W, H = (x1 - x0) * SS, (y1 - y0) * SS
    mask = Image.new('L', (W, H), 0)
    md = ImageDraw.Draw(mask)

    def rr(ax0, ay0, ax1, ay1, r):
        md.rounded_rectangle([(ax0 - x0) * SS, (ay0 - y0) * SS,
                              (ax1 - x0) * SS, (ay1 - y0) * SS],
                             radius=r * SS, fill=255)

    # wrist connector, palm, four short rounded fingers, small thumb
    rr(535, 1092, 621, 1154, 14)
    rr(514, 1124, 640, 1180, 28)
    fingers = [(534, 1160, 1202), (562, 1162, 1210), (590, 1162, 1207), (618, 1160, 1200)]
    for cx, top, bot in fingers:
        rr(cx - 12, top - 14, cx + 12, bot, 13)
    rr(622, 1136, 652, 1172, 15)  # thumb

    # Single union outline via mask dilation.
    outline = mask.filter(ImageFilter.MaxFilter(23))
    img = Image.new('RGBA', (W, H), (0, 0, 0, 0))
    img.paste(Image.new('RGBA', (W, H), INK), (0, 0), outline)
    img.paste(Image.new('RGBA', (W, H), HAND_FILL), (0, 0), mask)
    d = ImageDraw.Draw(img)
    # short finger separation strokes (clearly a hand, not a paw/claw)
    for fx, ty, by in [(548, 1178, 1193), (576, 1180, 1199), (604, 1178, 1194)]:
        d.line([((fx - x0) * SS, (ty - y0) * SS), ((fx - x0) * SS, (by - y0) * SS)],
               fill=INK, width=7 * SS)
    d.line([((627 - x0) * SS, (1145 - y0) * SS), ((631 - x0) * SS, (1166 - y0) * SS)],
           fill=INK, width=7 * SS)
    return img.resize((x1 - x0, y1 - y0), Image.LANCZOS)


def render_hand_rgba(side: str) -> np.ndarray:
    """Full 1536x1536 RGBA hand layer, mirrored for the right arm."""
    full = Image.new('RGBA', (CANVAS, CANVAS), (0, 0, 0, 0))
    x0, y0, x1, y1 = 480, 1070, 700, 1250
    left = _render_hand_left_crop(x0, y0, x1, y1)
    if side == 'left':
        full.paste(left, (x0, y0))
    else:
        # mirror around x = MIRROR_SUM / 2 (1539): right_x = 1539 - left_x
        strip = Image.new('RGBA', (x1 - x0, y1 - y0), (0, 0, 0, 0))
        left_np = np.array(left)
        rx0 = int(round(MIRROR_SUM)) - x1
        # paste mirrored: flip horizontally, then shift so sum maps correctly
        # left x in [x0,x1) -> right x in [1539-x1, 1539-x0)
        mir = left_np[:, ::-1].copy()
        right_x0 = int(round(MIRROR_SUM)) - x1
        full.paste(Image.fromarray(mir, 'RGBA'), (right_x0, y0))
    return np.array(full)


def hybrid_arm_rgba(side: str, src_arm_rgba: np.ndarray) -> np.ndarray:
    out = src_arm_rgba.copy()
    hand = render_hand_rgba(side)
    out[WRIST_CUT_Y:, :, :] = hand[WRIST_CUT_Y:, :, :]
    return out


if __name__ == '__main__':
    import sys
    from pathlib import Path

    out = Path(sys.argv[1]) if len(sys.argv) > 1 else Path('loonbao_arm_preview')
    out.mkdir(parents=True, exist_ok=True)
    assets = Path(__file__).resolve().parent / 'assets' / 'ips' / 'loonbao'
    for side in ('left', 'right'):
        src = np.array(Image.open(assets / f'arm_{side}.png').convert('RGBA'))
        arr = hybrid_arm_rgba(side, src)
        Image.fromarray(arr, 'RGBA').save(out / f'arm_{side}.png')
        print(side, 'saved')