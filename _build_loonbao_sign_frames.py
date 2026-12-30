# -*- coding: utf-8 -*-
"""Build Loonbao's own 37-frame hand-held sign animation.

The sign face layout, QR code, hand shape, wrist trajectory, timing and canvas
geometry follow Axi's ``assets/props/claw_sign`` (so ``sign_text`` lays out
task text on the same board face).  Loonbao's version is the approved Axi sign
recoloured: green hand + arm -> Loonbao flat yellow with the original dark
outline, board frame + pole -> deep coffee; white face and QR (green frog)
unchanged.  The sleeve keeps the original behind-body layering (dark outline
intact) and tapers from a slightly thicker armpit (16.4 outline / 12.7 fill)
to a slimmer wrist (14.0 / 10.8) matching the smaller 0.21-scale palm.

Run:  python _build_loonbao_sign_frames.py
Out:  assets/ips/loonbao/sign/frame_00..36.png, grip_00..36.png, manifest.json
"""
from pathlib import Path
import json
import cv2
import numpy as np
from PIL import Image, ImageDraw, ImageChops

R = Path(__file__).resolve().parent
D = R / 'assets' / 'ips' / 'loonbao' / 'sign'
D.mkdir(parents=True, exist_ok=True)

W, H, Q, N = 280, 350, 3, 37
PIVOT = np.array([130.746, 226.94])
BOARD_WIDTH = 124.2
# Slightly smaller than the previous .235 palm (≈0.9x) with the Axi hand shape
# kept intact; sign_text reads this from the manifest.
HAND_SCALE = .21
BOARD_SCALE = BOARD_WIDTH / 683
# Displayed Loonbao height (px) at the default 315x386 window; lets the
# renderer scale the sign proportionally if the pet window changes size.
REFERENCE_BODY_HEIGHT = 198.79
PATH = np.array([[-8., 23.], [38., 30.], [65., -3.], [39., -38.]])
OUTLINE = (37, 31, 25)
LOON_YELLOW = (253, 206, 79)       # exact resting-arm/body yellow
LOON_OUTLINE = (37, 31, 25)        # exact resting-arm/body outline
# Deep coffee board frame / pole (user-chosen 2026-12-30).
COFFEE = (76, 48, 34)
COFFEE_TOP = (86, 56, 40)
COFFEE_BOTTOM = (66, 40, 28)
COFFEE_DARK = (46, 30, 22)
COFFEE_LIGHT = (98, 66, 48)

src = Image.open(R / 'reference' / 'approved_claw_sign.png').convert('RGBA')

# --- board: recolour Axi's green frame to deep coffee, keep face layout ---
board = src.crop((183, 152, 866, 794))
ba = np.array(board).astype(np.float32)
brgb = ba[..., :3]
# Border is the only dark green ring in the board crop (QR is composited later).
green = ((ba[..., 3] > 0) & (brgb[..., 1] > brgb[..., 0] + 18)
         & (brgb[..., 1] > brgb[..., 2] + 10) & (brgb[..., 1] < 130))
ys = np.linspace(0, 1, ba.shape[0], dtype=np.float32)[:, None, None]
coffee_col = np.array(COFFEE_TOP, np.float32) * (1 - ys) + np.array(COFFEE_BOTTOM, np.float32) * ys
ba[..., :3] = np.where(green[..., None], coffee_col, ba[..., :3])
board = Image.fromarray(np.clip(ba, 0, 255).astype(np.uint8), 'RGBA')
bd = ImageDraw.Draw(board)
bd.rounded_rectangle((31, 30, 651, 611), radius=100, fill=(255, 255, 255, 255))
qr = Image.open(R / 'reference' / '小程序二维码-圆形.png').convert('RGBA')
qr = qr.crop(qr.getbbox()).resize((550, 550), Image.Resampling.LANCZOS)
board.alpha_composite(qr, ((board.width - 550) // 2, (board.height - 550) // 2))


def build_hand():
    """Axi's approved gripping hand, recoloured for Loonbao.

    Uses the exact 141x208 grip crop (494,794,635,1002) from
    approved_claw_sign.png with the same wrist-edge trim as Axi's builder, so
    fingers, creases, hand/pole geometry are identical to the approved image.
    Green hand -> Loonbao flat yellow + dark brown outline; green pole ->
    deep coffee.  White face and QR are untouched.
    """
    hw, hh = 141, 208
    hand = src.crop((494, 794, 635, 1002)).convert('RGBA')
    mask = Image.new('L', hand.size, 0)
    ImageDraw.Draw(mask).polygon([(0, 0), (141, 0), (141, 190), (111, 195),
                                  (77, 205), (42, 198), (0, 197)], fill=255)
    hand.putalpha(ImageChops.multiply(hand.getchannel('A'), mask))
    a = np.array(hand).astype(np.float32)
    alpha = a[..., 3]
    rgb = a[..., :3]
    g = rgb[..., 1]
    yy, xx = np.mgrid[0:hh, 0:hw]
    pole_zone = (yy <= 60) & (xx >= 34) & (xx <= 85)

    # Hand: dark outline -> LOON_OUTLINE, green fill -> flat LOON_YELLOW.
    t_hand = np.clip((g - 38.0) / (112.0 - 38.0), 0.0, 1.0)
    out = (np.array(OUTLINE, np.float32)[None, None, :] * (1 - t_hand[..., None])
           + np.array(LOON_YELLOW, np.float32)[None, None, :] * t_hand[..., None])

    # Pole: Axi dark-green outline -> COFFEE_DARK, green shaft -> deep coffee.
    lum = np.clip(g / 90.0, .78, 1.08)
    fill = np.array(COFFEE, np.float32)[None, None, :] * lum[..., None]
    hl = (xx >= 50) & (xx <= 58)
    hl_col = 0.5 * np.array(COFFEE, np.float32) + 0.5 * np.array(COFFEE_LIGHT, np.float32)
    fill[hl] = hl_col * lum[hl][..., None]
    t_pole = np.clip((g - 33.0) / (90.0 - 33.0), 0.0, 1.0)
    pole_rgb = (np.array(COFFEE_DARK, np.float32)[None, None, :] * (1 - t_pole[..., None])
                + fill * t_pole[..., None])
    out[pole_zone] = pole_rgb[pole_zone]

    res = np.dstack([np.clip(out, 0, 255), alpha]).astype(np.uint8)
    return Image.fromarray(res, 'RGBA')


hand = build_hand()
hand.save(D / 'grip_hand.png', optimize=True)


def smooth(t):
    t = max(0., min(1., float(t)))
    return t * t * (3. - 2. * t)


def pose(t):
    u = smooth(t)
    v = 1 - u
    delta = v ** 3 * PATH[0] + 3 * v * v * u * PATH[1] + 3 * v * u * u * PATH[2] + u ** 3 * PATH[3]
    wrist = PIVOT + delta
    control = PIVOT + np.array([max(-4., delta[0] * .72), delta[1] * .30 - 1.5])
    return control, wrist


hi = 6


def _arm_widths(pts, w_wrist, w_root, power=1.35):
    """Sleeve is slightly thicker at the armpit and thins toward the wrist."""
    q = np.linspace(0., 1., len(pts))
    return w_wrist + (w_root - w_wrist) * ((1. - q) ** power)


def put(im, piece, xy, scale):
    tile = piece.resize((round(piece.width * scale * hi), round(piece.height * scale * hi)),
                        Image.Resampling.LANCZOS)
    im.alpha_composite(tile, tuple(round(x * hi) for x in xy))


def render(t):
    out = Image.new('RGBA', (W * hi, H * hi))
    front = out.copy()
    control, wrist = pose(t)
    ts = np.linspace(0, 1, 110)
    pts = (1 - ts[:, None]) ** 2 * PIVOT + 2 * ts[:, None] * (1 - ts[:, None]) * control + ts[:, None] ** 2 * wrist
    for _ in range(4):
        pts[1:-1] = (pts[:-2] + 2 * pts[1:-1] + pts[2:]) / 4
    draw = ImageDraw.Draw(out)
    tangent = np.gradient(pts, axis=0)
    tangent /= np.maximum(np.linalg.norm(tangent, axis=1)[:, None], 1e-8)
    normal = np.column_stack([-tangent[:, 1], tangent[:, 0]])
    # Restored previous layering (arm behind body with its dark outline intact):
    # sleeve tapers from slightly thicker armpit to a slimmer wrist that matches
    # the smaller 0.21 palm (Axi 13/10 layers x 0.21/0.195 = 14.0/10.77).
    for w_wrist, w_root, col in [(14.0, 16.4, OUTLINE + (255,)),
                                  (10.8, 12.7, LOON_YELLOW + (255,))]:
        widths = _arm_widths(pts, w_wrist, w_root)
        half = (widths * .5 * hi)[:, None]
        c = pts * hi
        poly = np.vstack([c + normal * half, (c - normal * half)[::-1]])
        draw.polygon([tuple(v) for v in poly], fill=col)
        for idx in (0, len(pts) - 1):
            x, y = c[idx]
            rr = half[idx, 0]
            draw.ellipse((x - rr, y - rr, x + rr, y + rr), fill=col)

    hand_xy = wrist - np.array([76., 193.]) * HAND_SCALE
    pole_x = hand_xy[0] + 59.5 * HAND_SCALE
    joint_y = wrist[1] - 193 * HAND_SCALE + .6
    bx = pole_x - BOARD_WIDTH / 2
    by = joint_y - board.height * BOARD_SCALE
    put(out, board, (bx, by), BOARD_SCALE)
    put(out, hand, hand_xy, HAND_SCALE)
    put(front, hand, hand_xy, HAND_SCALE)
    # grip layer = front hand only; cutoff keeps the whole palm in front of the
    # cheek at full raise while hiding it inside the body during early rise.
    GRIP_MIN_X = 150.0
    ImageDraw.Draw(front).rectangle((0, 0, round(GRIP_MIN_X * hi), H * hi), fill=(0, 0, 0, 0))
    reveal = smooth(t / .55)
    clip_x = 151 * (1 - reveal) - 30 * reveal
    if clip_x > 0:
        for img in (out, front):
            ImageDraw.Draw(img).rectangle((0, 0, round(clip_x * hi), H * hi), fill=(0, 0, 0, 0))
    if t <= .001:
        out = Image.new('RGBA', out.size)
        front = Image.new('RGBA', front.size)
    if 0 < t < .22:
        for img in (out, front):
            img.putalpha(img.getchannel('A').point(lambda a: round(a * smooth(t / .22))))
    return (out.resize((W * Q, H * Q), Image.Resampling.LANCZOS),
            front.resize((W * Q, H * Q), Image.Resampling.LANCZOS))


frames, grips, poses = [], [], []
for i in range(N):
    t = i / (N - 1)
    a, b = render(t)
    fn, gn = f'frame_{i:02d}.png', f'grip_{i:02d}.png'
    a.save(D / fn, optimize=True)
    b.save(D / gn, optimize=True)
    frames.append(fn)
    grips.append(gn)
    control, wrist = pose(t)
    poses.append({'root': PIVOT.tolist(), 'control': control.tolist(), 'wrist': wrist.tolist()})

manifest = dict(
    version=1,
    board_mount_u=.5,
    content_width=231,
    animation='xy_fixed_shoulder_bezier_no_joint_no_roll',
    board_scale_multiplier=1.15,
    board_width=BOARD_WIDTH,
    hand_scale=HAND_SCALE,
    pivot=PIVOT.tolist(),
    root_anchor='arms.loonbao.arm_right_pivot',
    reference_body_height=REFERENCE_BODY_HEIGHT,
    reference_person_scale=1.0,
    canvas=[W, H],
    pixel_ratio=Q,
    frames=frames,
    grip_frames=grips,
    poses=poses,
    rise_seconds=.78,
    hold_seconds=7.,
    fall_seconds=.85,
    side='right',
    source='reference/approved_claw_sign.png',
    qr_source='reference/小程序二维码-圆形.png',
    hand_source='Axi approved grip recoloured Loonbao yellow + deep coffee pole',
    arm_source='behind-body sleeve with dark outline, armpit 16.4 -> wrist 14.0 taper',
)
(D / 'manifest.json').write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding='utf-8')
print(f'built {N} frames + {N} grip frames -> {D}')
