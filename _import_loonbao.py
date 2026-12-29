"""Import the user's final Loon Bao artwork as layered, animated IP assets.

Source:
  reference/龙宝无手_用户原图.png  -> body / tail / eye layers (alpha cut from backdrop)
  reference/龙宝坐姿_用户原图.png  -> left/right arm layers (same 1536x1536 canvas)

Layer set (all share the original 1536x1536 coordinate system):
  body.png            body without tail (original eyes stay baked underneath)
  tail.png            tail + hidden root blob (drawn BEHIND body, small pivot sway)
  arm_left/right.png  complete arm textures (reskinned along shoulder-elbow-wrist)
  eye_base_left/right.png   opaque eye patch: sclera inside opening + original rim
  iris_left/right.png       movable iris disc (clipped to opening at draw time)
  eyelid_left/right.png     yellow single upper eyelid (covers opening top -> bottom)

Run: python _import_loonbao.py
"""
from pathlib import Path
import json
import sys

import cv2
import numpy as np
from PIL import Image, ImageDraw
from scipy.ndimage import distance_transform_edt

ROOT = Path(__file__).resolve().parent
SRC = ROOT / 'reference'
OUT = ROOT / 'assets' / 'ips' / 'loonbao'

# ---------------------------------------------------------------------------
# base cutouts (unchanged approach from v1)
# ---------------------------------------------------------------------------

def cut_body(rgb):
    """Remove the flat warm-beige backdrop and its soft ground shadow."""
    h, w = rgb.shape[:2]
    rgbf = rgb.astype(np.float32)
    bg = np.array([224, 213, 198], np.float32)
    dist = np.sqrt(((rgbf - bg) ** 2).sum(axis=2))
    mx = rgbf.max(axis=2)
    mn = rgbf.min(axis=2)
    mean = rgbf.mean(axis=2)
    sat = mx - mn
    shadow_like = (mean > 115) & (mean < 217) & (sat < 70) & ((rgbf[..., 0] - rgbf[..., 2]) < 78)
    bg_like = (dist < 22) | shadow_like
    fg = (~bg_like).astype(np.uint8)
    num, lab, stats, _ = cv2.connectedComponentsWithStats(fg, 8)
    idx = 1 + int(np.argmax(stats[1:, cv2.CC_STAT_AREA]))
    mask = (lab == idx).astype(np.uint8)
    inv = (1 - mask).astype(np.uint8)
    num2, lab2, st2, _ = cv2.connectedComponentsWithStats(inv, 4)
    for i in range(1, num2):
        x, y, ww, hh, _ = st2[i]
        if not (x == 0 or y == 0 or x + ww == w or y + hh == h):
            inv[lab2 == i] = 0
    mask = 1 - inv
    alpha = cv2.GaussianBlur(mask.astype(np.float32), (3, 3), 0.7)
    alpha = np.clip(alpha, 0.0, 1.0)
    return (alpha * 255).astype(np.uint8)


def cut_arm(rgb_no_hands, rgb_hands, diff, side):
    """Extract one complete outlined arm via sealed flood-fill + source outline."""
    h, w = rgb_hands.shape[:2]
    if side == 'left':
        x0, x1, y0, y1 = 500, 675, 895, 1245
        seed = (585, 1050)
        barrier = [((520, 902), (650, 902)), ((634, 902), (619, 958))]
    else:
        x0, x1, y0, y1 = 860, 1050, 895, 1245
        seed = (950, 1050)
        barrier = [((885, 905), (1000, 905)), ((886, 904), (914, 960))]

    rgb = rgb_hands[y0:y1, x0:x1].astype(np.float32)
    mean = rgb.mean(axis=2)
    sat = rgb.max(axis=2) - rgb.min(axis=2)
    dark = (mean < 100) & (sat < 95)
    local_diff = diff[y0:y1, x0:x1]

    passable = (~dark).astype(np.uint8)
    for p, q in barrier:
        cv2.line(passable, (p[0] - x0, p[1] - y0), (q[0] - x0, q[1] - y0), 0, 8)
    pm = passable.copy()
    ff = np.zeros((pm.shape[0] + 2, pm.shape[1] + 2), np.uint8)
    cv2.floodFill(pm, ff, (seed[0] - x0, seed[1] - y0), 2)
    interior = pm == 2
    dist = cv2.distanceTransform((~interior).astype(np.uint8), cv2.DIST_L2, 5)
    include = (interior | (dark & (dist < 16)) | ((local_diff > 14) & (dist < 24))).astype(np.uint8)
    include[:108] = cv2.morphologyEx(
        include[:108], cv2.MORPH_CLOSE,
        cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (25, 25)))
    num, lab, _, _ = cv2.connectedComponentsWithStats(include, 8)
    keep = lab[seed[1] - y0, seed[0] - x0]
    include = (lab == keep).astype(np.uint8)
    inv = (1 - include).astype(np.uint8)
    num, lab, st, _ = cv2.connectedComponentsWithStats(inv, 4)
    H, W = include.shape
    for i in range(1, num):
        x, y, ww, hh, _ = st[i]
        if not (x == 0 or y == 0 or x + ww == W or y + hh == H):
            inv[lab == i] = 0
    include = 1 - inv
    alpha = cv2.GaussianBlur(include.astype(np.float32), (3, 3), 0.55)
    full = np.zeros((h, w), np.float32)
    full[y0:y1, x0:x1] = np.clip(alpha, 0.0, 1.0)
    # Drop the under-chin shoulder wedge (dark neck shadow + horizontal cut
    # line) so the skinned arm starts as a clean yellow limb tucked behind the
    # body-coloured shoulder cover patch drawn by the renderer.
    trim0, trim1 = (930.0, 956.0) if side == 'left' else (934.0, 960.0)
    yy = np.arange(h, dtype=np.float32)[:, None]
    ramp = np.clip((yy - trim0) / (trim1 - trim0), 0.0, 1.0)
    ramp = ramp * ramp * (3.0 - 2.0 * ramp)
    full *= ramp
    return (full * 255).astype(np.uint8)


def shoulder_patch(rgb_body, body_alpha, center, rx, ry):
    """Body-coloured soft cover patch (full canvas) that hides the arm root seam.

    It copies the original torso pixels (shading, belly edge, outline) around
    the shoulder and keeps a feathered elliptical alpha, so drawing it over the
    skinned arm root makes the limb grow out of the body smoothly.
    """
    h, w = body_alpha.shape
    yy, xx = np.mgrid[:h, :w].astype(np.float32)
    cx, cy = center
    d = ((xx - cx) / rx) ** 2 + ((yy - cy) / ry) ** 2
    mask = np.clip((1.0 - d) * 3.2, 0.0, 1.0)
    mask = cv2.GaussianBlur(mask, (0, 0), 5.5)
    mask = np.minimum(mask, body_alpha.astype(np.float32) / 255.0)
    rgb_clean = bleed_rgb(rgb_body.copy(), body_alpha >= 200)
    rgba = np.dstack([rgb_clean, np.clip(mask * 255.0, 0, 255).astype(np.uint8)])
    return rgba


# ---------------------------------------------------------------------------
# helpers
# ---------------------------------------------------------------------------

def bleed_rgb(rgb, solid, radius=10.0):
    """Extend solid interior colors into transparent/edge pixels (no beige halo)."""
    solid = solid.astype(bool)
    if not solid.any():
        return rgb.copy()
    idx = distance_transform_edt(~solid, return_distances=False, return_indices=True)
    out = rgb[idx[0], idx[1]].copy()
    if radius and np.issubdtype(out.dtype, np.floating):
        pass
    return out.astype(rgb.dtype)


def fill_holes(mask):
    m = mask.astype(np.uint8)
    inv = (1 - m).astype(np.uint8)
    ff = inv.copy()
    h, w = inv.shape
    mf = np.zeros((h + 2, w + 2), np.uint8)
    cv2.floodFill(ff, mf, (0, 0), 2)
    return (mask.astype(bool) | (ff == 0)).astype(np.uint8)


# ---------------------------------------------------------------------------
# tail split
# ---------------------------------------------------------------------------

TAIL_YS = [1090, 1110, 1122, 1130, 1150, 1170, 1190, 1210, 1230, 1250,
           1270, 1290, 1306, 1320, 1332, 1345]
TAIL_XS = [1024, 1028, 1030, 1033, 1041, 1048, 1055, 1062, 1069, 1075,
           1076, 1073, 1068, 1058, 1050, 1045]
TAIL_PIVOT = [1018, 1220]
TAIL_ROOT_CENTER = (1015, 1222)
TAIL_ROOT_AXES = (70, 95)
TAIL_ROOT_COLOR = (218, 150, 62)


def split_tail(rgb, body_a):
    """Return (body_no_tail_rgba, tail_rgba). Tail layer includes a hidden root blob."""
    h, w = body_a.shape
    yy, xx = np.mgrid[:h, :w].astype(np.float32)
    rows = np.arange(h, dtype=np.float32)
    bx = np.interp(rows, TAIL_YS, TAIL_XS).astype(np.float32)[:, None]
    # Soft vertical window and soft boundary just outside the body silhouette.
    y_in = np.clip((yy - 1122.0) / 9.0, 0.0, 1.0) * np.clip((1324.0 - yy) / 9.0, 0.0, 1.0)
    x_in = np.clip((xx - bx) / 3.5, 0.0, 1.0)
    tail_fac = (y_in * x_in).astype(np.float32)

    a = body_a.astype(np.float32) / 255.0
    tail_alpha_f = a * tail_fac
    body_alpha_f = a * (1.0 - tail_fac)

    # Body without tail: keep original RGB, alpha minus tail region.
    body_nt = np.dstack([rgb.copy(), np.clip(body_alpha_f * 255.0, 0, 255).astype(np.uint8)])

    # Tail layer RGB: color-bleed from solid tail pixels so scaled edges stay warm.
    tail_core = (tail_alpha_f >= 0.78)
    tail_rgb_clean = bleed_rgb(rgb, tail_core)
    ta = tail_alpha_f.copy()

    # Hidden root blob (behind body when composited): fills any seam while tail rotates.
    cx, cy = TAIL_ROOT_CENTER
    rx, ry = TAIL_ROOT_AXES
    dist = ((xx - cx) / rx) ** 2 + ((yy - cy) / ry) ** 2
    blob = np.clip((1.0 - dist) * 9.0 + 0.5, 0.0, 1.0).astype(np.float32)

    # Composite blob under tail (straight alpha).
    out_a = ta + blob * (1.0 - ta)
    safe = np.maximum(out_a, 1e-5)
    blob_rgb = np.array(TAIL_ROOT_COLOR, np.float32)
    out_rgb = (tail_rgb_clean.astype(np.float32) * ta[..., None] +
               blob_rgb[None, None, :] * (blob * (1.0 - ta))[..., None]) / safe[..., None]
    tail_rgba = np.dstack([np.clip(out_rgb, 0, 255).astype(np.uint8),
                           np.clip(out_a * 255.0, 0, 255).astype(np.uint8)])
    return body_nt, tail_rgba


# ---------------------------------------------------------------------------
# eye split
# ---------------------------------------------------------------------------

EYE_ROIS = {
    'left': (512, 470, 692, 712),
    'right': (812, 468, 1002, 712),
}


def build_eye(rgb, body_a, side):
    """Build eye_base / iris / eyelid patches + opening polygon for one eye."""
    x0, y0, x1, y1 = EYE_ROIS[side]
    r = rgb[y0:y1, x0:x1].astype(np.float32)
    al = body_a[y0:y1, x0:x1]
    hsv = cv2.cvtColor(rgb[y0:y1, x0:x1], cv2.COLOR_RGB2HSV)
    H, S, V = hsv[..., 0], hsv[..., 1], hsv[..., 2]

    # 1) iris disc = convex hull of the largest blue region (fills pupil + highlights).
    blue = ((H > 85) & (H < 130) & (S > 70) & (V > 50) & (al > 200)).astype(np.uint8)
    blue = cv2.morphologyEx(blue, cv2.MORPH_CLOSE, np.ones((5, 5), np.uint8))
    num, lab, st, _ = cv2.connectedComponentsWithStats(blue, 8)
    idx = 1 + int(np.argmax(st[1:, cv2.CC_STAT_AREA]))
    bmask = (lab == idx).astype(np.uint8)
    pts = np.column_stack(np.where(bmask > 0))[:, ::-1].astype(np.int32)
    hull_iris = cv2.convexHull(pts)
    iris_fill = np.zeros_like(blue)
    cv2.fillPoly(iris_fill, [hull_iris], 1)

    # 2) full inner-eye opening = convex hull of iris + nearby bright sclera, 1px inset.
    mn = r.min(axis=2)
    mx = r.max(axis=2)
    white = (mn > 160) & ((mx - mn) < 55) & (al > 200)
    dist = cv2.distanceTransform((1 - iris_fill).astype(np.uint8), cv2.DIST_L2, 5)
    near = ((dist <= 32) & white).astype(np.uint8)
    num, lab, st, _ = cv2.connectedComponentsWithStats(near, 8)
    keep = np.zeros_like(near)
    for i in range(1, num):
        if st[i, cv2.CC_STAT_AREA] >= 12:
            keep[lab == i] = 1
    comb = ((iris_fill > 0) | (keep > 0)).astype(np.uint8)
    pts = np.column_stack(np.where(comb > 0))[:, ::-1].astype(np.int32)
    hull = cv2.convexHull(pts)
    openm = np.zeros_like(blue)
    cv2.fillPoly(openm, [hull], 1)
    openm = cv2.erode(openm, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (3, 3)), iterations=1)
    oy, ox = np.where(openm > 0)
    obox = [int(x0 + ox.min()), int(y0 + oy.min()), int(x0 + ox.max()) + 1, int(y0 + oy.max()) + 1]
    soft = np.clip(cv2.GaussianBlur(openm.astype(np.float32), (0, 0), 0.9), 0.0, 1.0)

    # opening polygon (full canvas coords, approx)
    cont, _ = cv2.findContours(openm, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_NONE)
    cont = max(cont, key=cv2.contourArea)
    approx = cv2.approxPolyDP(cont, 1.0, True).reshape(-1, 2).astype(np.float32)
    approx[:, 0] += x0
    approx[:, 1] += y0
    polygon = [[round(float(px), 1), round(float(py), 1)] for px, py in approx]

    # 3) sclera gradient + opaque base patch.
    grad = np.linspace(0.0, 1.0, soft.shape[0], dtype=np.float32)[:, None, None]
    sclera = np.array([252, 248, 240], np.float32) * (1 - grad) + \
             np.array([245, 241, 233], np.float32) * grad
    m = soft[..., None]
    base_rgb = r * (1 - m) + sclera * m
    base_rgba = np.dstack([np.clip(base_rgb, 0, 255).astype(np.uint8), al.copy()])
    # Keep RGB under transparent border solid (avoid scaling fringe on rim).
    base_rgba[..., :3] = bleed_rgb(base_rgba[..., :3], al >= 220)

    # 4) iris layer: original pixels inside dilated iris disc ∩ opening.
    dil = cv2.dilate(iris_fill, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (25, 25)))
    iris_mask = ((dil > 0) & (openm > 0)).astype(np.float32)
    iris_soft = np.clip(cv2.GaussianBlur(iris_mask, (0, 0), 0.7), 0.0, 1.0)
    iris_rgb = bleed_rgb(rgb[y0:y1, x0:x1], iris_mask > 0.5)
    iris_rgba = np.dstack([iris_rgb, np.clip(iris_soft * 255.0, 0, 255).astype(np.uint8)])
    iy, ix = np.where(iris_mask > 0.5)
    iris_bbox = [int(x0 + ix.min()), int(y0 + iy.min()), int(x0 + ix.max()) + 1, int(y0 + iy.max()) + 1]

    # 5) single upper eyelid: full opening covered with face yellow gradient.
    lid_rgb = np.array([255, 211, 92], np.float32) * (1 - grad) + \
              np.array([250, 193, 72], np.float32) * grad
    lid_rgb_full = np.broadcast_to(lid_rgb, r.shape).copy()
    lid_rgba = np.dstack([np.clip(lid_rgb_full, 0, 255).astype(np.uint8),
                          np.clip(soft * 255.0, 0, 255).astype(np.uint8)])

    info = {
        'roi': [x0, y0, x1, y1],
        'opening_bbox': obox,
        'opening_polygon': polygon,
        'iris_bbox': iris_bbox,
        'iris_center': [round((iris_bbox[0] + iris_bbox[2]) / 2.0, 1),
                        round((iris_bbox[1] + iris_bbox[3]) / 2.0, 1)],
        'lash_y_frac': 0.74,
        'lash_sag_frac': 0.055,
        'lash_width_src': 10.0,
        'lash_color': [34, 28, 22],
    }
    return base_rgba, iris_rgba, lid_rgba, info


# ---------------------------------------------------------------------------
# main
# ---------------------------------------------------------------------------

def main():
    body_src = Path(sys.argv[1]) if len(sys.argv) > 1 else SRC / '龙宝无手_用户原图.png'
    hands_src = Path(sys.argv[2]) if len(sys.argv) > 2 else SRC / '龙宝坐姿_用户原图.png'
    OUT.mkdir(parents=True, exist_ok=True)
    rgb_body = np.array(Image.open(body_src).convert('RGB'))
    rgb_hands = np.array(Image.open(hands_src).convert('RGB'))
    assert rgb_body.shape == (1536, 1536, 3) and rgb_hands.shape == (1536, 1536, 3)
    diff = np.abs(rgb_hands.astype(np.int16) - rgb_body.astype(np.int16)).max(axis=2)

    body_a = cut_body(rgb_body)
    left_a = cut_arm(rgb_body, rgb_hands, diff, 'left')
    right_a = cut_arm(rgb_body, rgb_hands, diff, 'right')

    def save_rgba(name, arr):
        Image.fromarray(arr, 'RGBA').save(OUT / name, optimize=True)

    # --- tail split --------------------------------------------------------
    body_nt, tail_rgba = split_tail(rgb_body, body_a)
    save_rgba('body.png', body_nt)
    save_rgba('tail.png', tail_rgba)
    body_a_nt = body_nt[..., 3]

    # --- arm layers (solid interior RGB kept; outer transparent bled) -----
    arm_layers = {}
    arm_infos = {}
    for side, alpha in (('left', left_a), ('right', right_a)):
        rgba = np.dstack([rgb_hands.copy(), alpha])
        solid = alpha >= 220
        rgba[..., :3] = bleed_rgb(rgba[..., :3], solid)
        save_rgba(f'arm_{side}.png', rgba)
        arm_layers[side] = rgba
        ys, xs = np.where(alpha > 20)
        x0, y0, x1, y1 = int(xs.min()), int(ys.min()), int(xs.max()) + 1, int(ys.max()) + 1
        h = y1 - y0
        # Wrist row is fixed in canvas coordinates so trimming the shoulder
        # wedge does not shrink the palm texture rows.
        wrist_global = 1160
        wr = int(min(h - 2, max(1, wrist_global - y0)))
        arm_infos[side] = {
            'bbox': [x0, y0, x1, y1],
            'shoulder': [590, 958] if side == 'left' else [945, 961],
            'rest_tip': [583, 1227] if side == 'left' else [961, 1227],
            'wrist_row': wr,
            'hand_len_src': h - 1 - wr,
        }

    # --- shoulder cover patches (hide the skinned arm root seam) -----------
    sh_l = shoulder_patch(rgb_body, body_a_nt, (600, 982), 58.0, 46.0)
    sh_r = shoulder_patch(rgb_body, body_a_nt, (940, 986), 56.0, 46.0)
    save_rgba('shoulder_left.png', sh_l)
    save_rgba('shoulder_right.png', sh_r)

    # --- eyes --------------------------------------------------------------
    eye_infos = {}
    for side in ('left', 'right'):
        base_rgba, iris_rgba, lid_rgba, info = build_eye(rgb_body, body_a, side)
        save_rgba(f'eye_base_{side}.png', base_rgba)
        save_rgba(f'iris_{side}.png', iris_rgba)
        save_rgba(f'eyelid_{side}.png', lid_rgba)
        eye_infos[side] = info

    # --- bbox / meta -------------------------------------------------------
    union = (body_a > 20) | (left_a > 20) | (right_a > 20)
    ys, xs = np.where(union)
    bbox = [int(xs.min()), int(ys.min()), int(xs.max()) + 1, int(ys.max()) + 1]

    meta = {
        'id': 'loonbao',
        'name': '龍寶',
        'canvas': [1536, 1536],
        'content_bbox': bbox,
        'source': {
            'body': body_src.name,
            'arms': hands_src.name,
        },
        'layers': {
            'body': 'body.png',
            'tail': 'tail.png',
            'arm_left': 'arm_left.png',
            'arm_right': 'arm_right.png',
            'shoulder_left': 'shoulder_left.png',
            'shoulder_right': 'shoulder_right.png',
            'eye_base_left': 'eye_base_left.png',
            'eye_base_right': 'eye_base_right.png',
            'iris_left': 'iris_left.png',
            'iris_right': 'iris_right.png',
            'eyelid_left': 'eyelid_left.png',
            'eyelid_right': 'eyelid_right.png',
        },
        'anchors': {
            'center_x': (bbox[0] + bbox[2]) / 2.0,
            'ground_y': bbox[3],
            'arm_left_pivot': [590, 948],
            'arm_right_pivot': [946, 950],
            'tail_pivot': TAIL_PIVOT,
        },
        'tail': {
            'pivot': TAIL_PIVOT,
            'sway_deg': 3.2,
            'micro_deg': 0.35,
            'random_min_s': 1.2,
            'random_max_s': 3.0,
            'root_color': list(TAIL_ROOT_COLOR),
        },
        'eyes': {
            'left': eye_infos['left'],
            'right': eye_infos['right'],
            'gaze_shift_src': [16.0, 9.0],
            'lid_top_color': [255, 211, 92],
            'lid_bottom_color': [250, 193, 72],
        },
        'arms': arm_infos,
        'style': {
            'outline': '粗黑描边',
            'pose': '纯正面盘腿坐姿，膝盖微抬',
            'tail_underside': '黄色',
            'shoulder_cover': '身体原位肤色补片，盖住手臂根部接缝',
        },
        'version': 3,
    }
    (OUT / 'meta.json').write_text(json.dumps(meta, ensure_ascii=False, indent=2), encoding='utf-8')

    # --- proof sheet (2x2: body sans tail, tail, eyes closed, arms) -------
    W = 512
    sheet = Image.new('RGB', (W * 2, W * 2), (248, 246, 242))
    draw = ImageDraw.Draw(sheet)
    try:
        from PIL import ImageFont
        font_path = Path('C:/Windows/Fonts/msyh.ttc')
        font = ImageFont.truetype(str(font_path), 20) if font_path.exists() else None
    except Exception:
        font = None

    def checker(cw, ch):
        base = Image.new('RGBA', (cw, ch), (245, 243, 239, 255))
        bd = ImageDraw.Draw(base)
        s = 16
        for yy in range(0, ch, s):
            for xx in range(0, cw, s):
                if ((xx // s) + (yy // s)) % 2:
                    bd.rectangle([xx, yy, xx + s - 1, yy + s - 1], fill=(226, 222, 216, 255))
        return base

    def put(i, label, img_rgba, tight=True, pad=34):
        cell = img_rgba
        if tight:
            bb = cell.getbbox()
            if bb:
                cell = cell.crop((max(0, bb[0] - pad), max(0, bb[1] - pad),
                                  min(cell.width, bb[2] + pad), min(cell.height, bb[3] + pad)))
        cell.thumbnail((W - 46, W - 70), Image.LANCZOS)
        bg = checker(W, W)
        bg.alpha_composite(cell, ((W - cell.width) // 2, (W - cell.height) // 2 + 16))
        sheet.paste(bg.convert('RGB'), ((i % 2) * W, (i // 2) * W))
        draw.rectangle([(i % 2) * W, (i // 2) * W, (i % 2) * W + W - 1, (i // 2) * W + W - 1],
                       outline=(200, 196, 190))
        draw.rectangle([(i % 2) * W + 12, (i // 2) * W + 10, (i % 2) * W + 330, (i // 2) * W + 42],
                       fill=(255, 255, 255))
        draw.text(((i % 2) * W + 20, (i // 2) * W + 15), label, fill=(40, 36, 30), font=font)

    # compose proof: body + tail behind + arms + eye base/iris/lid closed
    proof = Image.new('RGBA', (1536, 1536), (0, 0, 0, 0))
    proof.alpha_composite(Image.fromarray(tail_rgba, 'RGBA'))
    proof.alpha_composite(Image.fromarray(body_nt, 'RGBA'))
    for side in ('left', 'right'):
        info = eye_infos[side]
        x0, y0, x1, y1 = info['roi']
        base_img = Image.open(OUT / f'eye_base_{side}.png')
        iris_img = Image.open(OUT / f'iris_{side}.png')
        lid_img = Image.open(OUT / f'eyelid_{side}.png')
        proof.alpha_composite(base_img, (x0, y0))
        proof.alpha_composite(iris_img, (x0, y0))
        proof.alpha_composite(lid_img, (x0, y0))
    # lash arcs for closed proof
    dr = ImageDraw.Draw(proof)
    for side in ('left', 'right'):
        info = eye_infos[side]
        bx0, by0, bx1, by1 = info['opening_bbox']
        ly = by0 + (by1 - by0) * info['lash_y_frac']
        sag = (by1 - by0) * info['lash_sag_frac']
        xs_l = np.linspace(bx0 - 8, bx1 + 8, 30)
        cxm = (bx0 + bx1) / 2.0
        halfw = (bx1 - bx0) / 2.0 + 8
        pts_l = [(float(xx), float(ly + sag * (1 - ((xx - cxm) / halfw) ** 2))) for xx in xs_l]
        dr.line(pts_l, fill=(45, 38, 30, 255), width=9)
    for side in ('left', 'right'):
        proof.alpha_composite(Image.fromarray(arm_layers[side], 'RGBA'))

    put(0, '身体层（无尾）  body.png', Image.fromarray(body_nt, 'RGBA'))
    put(1, '尾巴分层  tail.png（含隐藏根部）', Image.fromarray(tail_rgba, 'RGBA'))
    put(2, '闭眼：黄色单上眼皮  eyelid.png', proof)
    put(3, '完整合成（闭眼示意）', proof)
    sheet.save(OUT / 'preview.png', optimize=True)
    print('saved', OUT)
    print('content_bbox', bbox, 'body_bbox', [int(x) for x in Image.fromarray(body_a).getbbox()])
    print('arm_left bbox', arm_infos['left']['bbox'], 'arm_right bbox', arm_infos['right']['bbox'])
    for side in ('left', 'right'):
        print(side, 'opening', eye_infos[side]['opening_bbox'], 'iris', eye_infos[side]['iris_bbox'])


if __name__ == '__main__':
    main()