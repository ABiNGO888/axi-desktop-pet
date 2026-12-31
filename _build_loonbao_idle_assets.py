# -*- coding: utf-8 -*-
"""Build Loonbao idle / typing art layers (2026-12-30, rev 3).

Typing arms and folded arms are extracted from the user-approved reference art:
  reference/loonbao_type_hands_ref.png — two long-sleeved 3-finger typing paws
  reference/loonbao_crossed_ref.png     — full character with the folded-arm pose

Outputs (assets/ips/loonbao/):
  arm_{left,right}_type_hand.png   — 3-finger typing paw cropped at the wrist
  arm_{left,right}_type_sleeve.png — plain sleeve cropped above the wrist cut
  arm_{left,right}_type.png        — sleeve + hand composite (backward compatible layer)
  arms_crossed.png                 — folded arms extracted from the reference,
                                      scaled to the waist and tucked under the head
  expr/mouth_whistle.png           — "3"-shaped puckered whistle mouth (shared style)
  expr/idea_bulb.png               — lightbulb idea symbol

All layers use the shared 1536x1536 canvas so the renderer can paste them with
existing anchors.
"""
from __future__ import annotations

import math
from pathlib import Path

import cv2
import numpy as np
from PIL import Image, ImageDraw, ImageFilter

ROOT = Path(__file__).resolve().parent
IP = ROOT / 'assets' / 'ips' / 'loonbao'
EXPR = IP / 'expr'
REF = ROOT / 'reference'
TYPE_REF = REF / 'loonbao_type_hands_ref.png'
CROSSED_REF = REF / 'loonbao_crossed_ref.png'
C = 1536
MIRROR_SUM = 1540.0
FILL = (253, 206, 79, 255)
THUMB_FILL = (244, 186, 56, 255)
INK = (35, 29, 23, 255)
SS = 4


# ---------------------------------------------------------------------------
# common
# ---------------------------------------------------------------------------
def _dilate(mask: np.ndarray, radius: int) -> np.ndarray:
    k = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (2 * radius + 1, 2 * radius + 1))
    return cv2.dilate(mask, k)


def mirror_rgba(img: Image.Image) -> Image.Image:
    arr = np.array(img)
    xs = np.arange(C)
    src_x = np.clip(np.round(MIRROR_SUM - xs).astype(int), 0, C - 1)
    out = arr[:, src_x].copy()
    return Image.fromarray(out, 'RGBA')


def _cell_rgba_hi(mask_hi: np.ndarray, ss: int, ink_r: float, fill) -> np.ndarray:
    """Turn a hi-res uint8 mask into RGBA float [0,1] with an ink rim."""
    m = mask_hi.astype(np.float32) / 255.0
    core = (mask_hi >= 128).astype(np.uint8)
    k = cv2.getStructuringElement(cv2.MORPH_ELLIPSE,
                                  (int(round(2 * ink_r * ss + 1)),) * 2)
    ink = cv2.dilate(core, k).astype(np.float32)
    ink = np.maximum(ink, m)
    out = np.zeros((*m.shape, 4), np.float32)
    ic = np.array(INK[:3], np.float32) / 255.0
    fc = np.array(fill[:3], np.float32) / 255.0
    out[..., :3] = ic[None, None, :] * (1 - m[..., None]) + fc[None, None, :] * m[..., None]
    out[..., 3] = ink
    return out


def _curve_hi(mask: np.ndarray, pts, r0: float, r1: float,
              ox: float, oy: float, ss: int, steps: int = 54) -> None:
    """Draw a softly tapering quadratic finger into a hi-res mask."""
    p0, pc, p1 = [np.array(p, np.float32) for p in pts]
    for i in range(steps + 1):
        t = i / steps
        u = 1 - t
        p = u * u * p0 + 2 * u * t * pc + t * t * p1
        r = r0 * (1 - t) + r1 * t
        cx = int(round((float(p[0]) - ox) * ss))
        cy = int(round((float(p[1]) - oy) * ss))
        cv2.circle(mask, (cx, cy), int(round(r * ss)), 255, -1, cv2.LINE_AA)


# ---------------------------------------------------------------------------
# typing hands (3 front fingers + tucked thumb behind)
# ---------------------------------------------------------------------------
def build_type_hand_left() -> Image.Image:
    x0, y0, x1, y1 = 480, 1320, 710, 1520
    W, H = x1 - x0, y1 - y0
    ss = SS
    Ws, Hs = W * ss, H * ss
    ink_r = 11.0
    cx = 580.5

    # Thumb drawn first: a plump curved stub on the inner (right) side. The
    # palm silhouette covers its root, leaving only a soft darker crescent.
    tm = np.zeros((Hs, Ws), np.uint8)
    _curve_hi(tm, [(622, 1399), (660, 1412), (656, 1452)], 17.5, 16.0, x0, y0, ss)
    thumb = _cell_rgba_hi(tm, ss, ink_r, THUMB_FILL)

    # Front paw: wrist plug hidden inside the sleeve -> soft shoulder -> round
    # palm -> three fanned finger lobes (Axi-style fan paw).
    fm = np.zeros((Hs, Ws), np.uint8)
    _curve_hi(fm, [(cx, 1372), (cx, 1380), (cx, 1390)], 34.0, 34.0, x0, y0, ss, steps=24)
    cv2.ellipse(fm, (int(round((cx - x0) * ss)), int(round((1408 - y0) * ss))),
                (int(round(59 * ss)), int(round(26 * ss))), 0, 0, 360, 255, -1, cv2.LINE_AA)
    _curve_hi(fm, [(536, 1404), (516, 1430), (524, 1452)], 20.5, 17.0, x0, y0, ss)
    _curve_hi(fm, [(cx, 1404), (582, 1448), (cx, 1469.5)], 22.0, 18.5, x0, y0, ss)
    _curve_hi(fm, [(625, 1404), (644, 1430), (635, 1454)], 20.5, 17.0, x0, y0, ss)

    # Nothing above the sleeve cut; below it a smooth cuff-to-palm envelope
    # continues the sleeve outline without bulging beside the cuff.
    y_hi = np.arange(Hs, dtype=np.float32) / ss + y0
    x_hi = np.arange(Ws, dtype=np.float32) / ss + x0
    below = y_hi >= 1380.0
    env = np.full(Hs, 1e3, np.float32)
    t = np.clip((y_hi - 1380.0) / 16.0, 0.0, 1.0)
    flare = 34.0 + 25.0 * (1.0 - np.cos(0.5 * np.pi * t))
    mid = below & (y_hi < 1396.0)
    env[mid] = flare[mid]
    outside = np.abs(x_hi[None, :] - cx) > env[:, None]
    fm[outside | (~below)[:, None]] = 0
    tm[~below[:, None].repeat(Ws, axis=1)] = 0

    front = _cell_rgba_hi(fm, ss, ink_r, FILL)
    comp_hi = Image.fromarray((thumb * 255).astype(np.uint8), 'RGBA')
    comp_hi = Image.alpha_composite(comp_hi, Image.fromarray((front * 255).astype(np.uint8), 'RGBA'))
    comp = comp_hi.resize((W, H), Image.BOX)
    canvas = Image.new('RGBA', (C, C), (0, 0, 0, 0))
    canvas.paste(comp, (x0, y0))
    return canvas


# Placement of the two reference arms onto the 1536 canvas (native scale, 1:1):
# left/right top centers land on the existing shoulder pivots (591.5 / 948.5)
# and the sleeve tops line up with the original shoulder cut at y=935.
TYPE_PLACE = {
    'left': {'src': (280, 880, 500, 1290), 'dx': 243, 'dy': 40},
    'right': {'src': (570, 880, 795, 1290), 'dx': 220, 'dy': 40},
}
TYPE_CUT_Y = 1218       # original wrist seam (source y=1178 + 40)
TYPE_FINGER_ROW = 1300  # row where the three front finger lobes separate


def build_type_arms():
    """Keep the two reference arms as ONE unbroken texture for Axi-style skinning.

    No upper/forearm/hand cuts: a single premultiplied texture row-mapped along
    the shoulder->elbow->wrist chain at runtime (same continuous skinning as
    Axi's ``skin_user_limb``), plus wrist/finger metadata for palm control.
    """
    import json
    src = Image.open(TYPE_REF).convert('RGBA')
    body_arr = np.array(Image.open(IP / 'body.png').convert('RGBA'))
    body_a = cv2.GaussianBlur(body_arr[..., 3].astype(np.float32) / 255.0, (0, 0), 1.2)
    yy = np.arange(C, dtype=np.float32)[:, None]
    tuck = np.clip((970.0 - yy) / (970.0 - 935.0), 0.0, 1.0)
    tuck = tuck * tuck * (3.0 - 2.0 * tuck)
    shoulder_clip = (1.0 - tuck) + tuck * body_a
    meta_path = IP / 'meta.json'
    meta = json.loads(meta_path.read_text(encoding='utf-8'))
    for k in ('arm_left_type_upper', 'arm_right_type_upper',
              'arm_left_type_sleeve', 'arm_left_type_hand',
              'arm_right_type_sleeve', 'arm_right_type_hand'):
        meta['layers'].pop(k, None)
    for side in ('left', 'right'):
        spec = TYPE_PLACE[side]
        arm = Image.new('RGBA', (C, C), (0, 0, 0, 0))
        x0, y0, x1, y1 = spec['src']
        arm.paste(src.crop((x0, y0, x1, y1)), (x0 + spec['dx'], y0 + spec['dy']))
        arr = np.array(arm)
        arr[arr[..., 3] < 6] = 0
        arr[..., 3] = (arr[..., 3].astype(np.float32) * shoulder_clip).astype(np.uint8)
        Image.fromarray(arr, 'RGBA').save(IP / f'arm_{side}_type.png')
        # Tight skin texture metadata (relative to alpha bbox).
        ys, xs = np.where(arr[..., 3] > 8)
        bx0, by0, bx1, by1 = int(xs.min()), int(ys.min()), int(xs.max()) + 1, int(ys.max()) + 1
        wr = int(TYPE_CUT_Y - by0)
        wc_rows = []
        for ry in range(max(0, wr - 6), min(by1 - by0, wr + 3)):
            nz = np.where(arr[by0 + ry, :, 3] > 60)[0]
            if len(nz):
                wc_rows.append((float(nz.min()) + float(nz.max())) * 0.5 - bx0)
        wc = float(np.mean(wc_rows)) if wc_rows else (bx1 - bx0) * 0.5
        nz = np.where(arr[TYPE_FINGER_ROW, :, 3] > 60)[0]
        runs, st, pr = [], int(nz[0]), int(nz[0])
        for rx in nz[1:]:
            rx = int(rx)
            if rx > pr + 1:
                runs.append((st, pr))
                st = rx
            pr = rx
        runs.append((st, pr))
        lobes = sorted(runs, key=lambda r: r[1] - r[0], reverse=True)[:3]
        lobes.sort(key=lambda r: r[0])
        fcs = [round((r[0] + r[1]) * 0.5 - bx0, 2) for r in lobes]
        assert len(fcs) == 3, (side, runs)
        meta['arms'][side]['variants']['type'] = {
            'file': f'arm_{side}_type.png',
            'extend_src': 80,
            'bbox': [bx0, by0, bx1, by1],
            'wrist_row': wr,
            'wrist_center': round(wc, 2),
            'finger_centers': fcs,
        }
    meta_path.write_text(json.dumps(meta, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')


# ---------------------------------------------------------------------------
# folded arms / hugging chest pose
# ---------------------------------------------------------------------------
def _catmull(points, radii, steps=56):
    pts = [np.array(p, np.float32) for p in points]
    rad = [float(r) for r in radii]
    P = [pts[0]] + pts + [pts[-1]]
    R = [rad[0]] + rad + [rad[-1]]
    out_p, out_r = [], []
    for i in range(1, len(P) - 2):
        p0, p1, p2, p3 = P[i - 1], P[i], P[i + 1], P[i + 2]
        r0, r1, r2, r3 = R[i - 1], R[i], R[i + 1], R[i + 2]
        for j in range(steps):
            t = j / steps
            t2, t3 = t * t, t * t * t
            p = 0.5 * ((2 * p1) + (-p0 + p2) * t + (2 * p0 - 5 * p1 + 4 * p2 - p3) * t2
                       + (-p0 + 3 * p1 - 3 * p2 + p3) * t3)
            r = 0.5 * ((2 * r1) + (-r0 + r2) * t + (2 * r0 - 5 * r1 + 4 * r2 - r3) * t2
                       + (-r0 + 3 * r1 - 3 * r2 + r3) * t3)
            out_p.append(p)
            out_r.append(r)
    out_p.append(pts[-1])
    out_r.append(rad[-1])
    return out_p, out_r


def _draw_tube(mask, pts, radii, ox, oy, ss, steps=64):
    P, R = _catmull(pts, radii, steps)
    for p, r in zip(P, R):
        cx = int(round((float(p[0]) - ox) * ss))
        cy = int(round((float(p[1]) - oy) * ss))
        cv2.circle(mask, (cx, cy), int(round(r * ss)), 255, -1, cv2.LINE_AA)


def _load_axi_paws():
    paws = {}
    for side in ('left', 'right'):
        arr = np.array(Image.open(ROOT / f'assets/props/hand_sprite_{side}.png').convert('RGBA'))
        r, g, b, a = arr[..., 0].astype(int), arr[..., 1].astype(int), arr[..., 2].astype(int), arr[..., 3]
        m = ((g > r + 15) & (g > b + 15) & (a > 120)).astype(np.uint8) * 255
        ys, xs = np.where(m > 0)
        paws[side] = (m, (int(xs.min()), int(ys.min()), int(xs.max()), int(ys.max())))
    return paws


def _add_axi_paw(mask, paws, side, wrist, angle, scale, ox, oy, ss):
    """Stamp Axi's rounded paw silhouette (repainted later) at Loonbao's wrist."""
    m, bb = paws[side]
    x0, y0, x1, y1 = bb
    ax = (x0 + x1) * 0.5
    ay = y0 + 5.0
    a = math.radians(angle)
    ca, sa = math.cos(a), math.sin(a)
    k = scale * ss
    dst_w = int(round((wrist[0] - ox) * ss))
    dst_h = int(round((wrist[1] - oy) * ss))
    M = np.array([
        [k * ca, -k * sa, dst_w - k * (ca * ax - sa * ay)],
        [k * sa, k * ca, dst_h - k * (sa * ax + ca * ay)],
    ], np.float32)
    warped = cv2.warpAffine(m, M, (mask.shape[1], mask.shape[0]),
                            flags=cv2.INTER_LINEAR, borderValue=0)
    np.maximum(mask, warped, out=mask)


def _head_alpha_mask(body: Image.Image) -> np.ndarray:
    """Soft occlusion alpha for the head silhouette incl. horn (C,C)."""
    im = np.array(body.convert('RGBA'))
    a = im[:, :, 3]
    lum = im[:, :, :3].astype(np.int16).max(axis=2)
    passable = (a > 20) & (lum > 85)
    _, labels = cv2.connectedComponents(passable.astype(np.uint8), connectivity=4)
    interior = labels == labels[600, 760]
    interior = cv2.morphologyEx(interior.astype(np.uint8), cv2.MORPH_CLOSE,
                                np.ones((5, 5), np.uint8), iterations=2) > 0
    near = cv2.dilate(interior.astype(np.uint8),
                      cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (27, 27))) > 0
    head = (interior & (a > 10)) | (near & (a > 10) & (lum <= 120)) | \
           (cv2.dilate(interior.astype(np.uint8), np.ones((5, 5), np.uint8)) > 0)
    yy = np.arange(C)[:, None]
    head |= (a > 10) & (yy <= 360)
    head &= a > 10
    return cv2.GaussianBlur(head.astype(np.float32), (0, 0), 1.2)


def _shift_blur(alpha, dx, dy, sigma):
    M = np.float32([[1, 0, dx], [0, 1, dy]])
    sh = cv2.warpAffine(alpha, M, (alpha.shape[1], alpha.shape[0]), borderValue=0)
    return cv2.GaussianBlur(sh, (0, 0), sigma)


def _extract_crossed_ref() -> Image.Image:
    """Cut the folded arms out of the approved full-body reference cleanly.

    Only the yellow arm fills and the dark ink lines hugging them are kept, so
    the belly, torso and legs of the reference never leak into the layer.
    """
    ref = np.array(Image.open(CROSSED_REF).convert('RGBA'))
    r, g, b, al = [ref[..., i].astype(np.int16) for i in range(4)]
    lum = 0.299 * r + 0.587 * g + 0.114 * b
    ink = (lum < 95) & (al > 60)
    yellow = (r - b > 70) & (r > 120) & (al > 60) & (~ink)
    n, labels, stats, _ = cv2.connectedComponentsWithStats(yellow.astype(np.uint8), 8)
    fill = np.zeros_like(yellow)
    for i in range(1, n):
        x, y, w, h, area = stats[i]
        if area > 1000 and 500 < y < 650 and y + h < 710 and x < 560:
            fill |= (labels == i)
    near = cv2.dilate(fill.astype(np.uint8),
                      cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (17, 17))) > 0
    soft = (fill | (ink & near)).astype(np.float32)
    alpha = cv2.GaussianBlur(soft, (0, 0), 0.55)
    ys, xs = np.where(alpha > 0.02)
    x0, x1 = max(0, int(xs.min()) - 2), int(xs.max()) + 3
    y0, y1 = max(0, int(ys.min()) - 2), int(ys.max()) + 3
    rgba = np.zeros((y1 - y0, x1 - x0, 4), np.uint8)
    rgba[..., :3] = ref[y0:y1, x0:x1, :3]
    rgba[..., 3] = (np.clip(alpha[y0:y1, x0:x1], 0.0, 1.0) * 255).astype(np.uint8)
    return Image.fromarray(rgba, 'RGBA')


def _warp_rgba_premult(src: Image.Image, scale: float, tx: float, ty: float) -> Image.Image:
    """Scale/translate RGBA with premultiplied alpha (no dark halo on edges)."""
    f = np.array(src, np.float32) / 255.0
    pm = f[..., :3] * f[..., 3:4]
    M = np.float32([[scale, 0.0, tx], [0.0, scale, ty]])
    out = np.zeros((C, C, 4), np.float32)
    for c in range(3):
        out[..., c] = cv2.warpAffine(pm[..., c], M, (C, C),
                                     flags=cv2.INTER_LANCZOS4, borderValue=0)
    out[..., 3] = cv2.warpAffine(f[..., 3], M, (C, C),
                                 flags=cv2.INTER_LANCZOS4, borderValue=0)
    a = np.clip(out[..., 3], 0.0, 1.0)
    rgb = np.clip(out[..., :3] / np.maximum(a[..., None], 1e-4), 0.0, 1.0)
    res = np.dstack([rgb, a])
    res[..., 3] = a
    return Image.fromarray((res * 255.0 + 0.5).astype(np.uint8), 'RGBA')


def _smoothstep01(t: float) -> float:
    t = max(0.0, min(1.0, float(t)))
    return t * t * (3.0 - 2.0 * t)


def _strip_crossed_chin_arc(arr: np.ndarray, x_core=(592, 942), x_out=(576, 958),
                            feather_rows: float = 12.0, max_ink: int = 24,
                            contour_win: int = 6) -> np.ndarray:
    """Round 15: erase the residual chin outline of the crossed-arms reference.

    The reference crop's top ink arc is actually the character's chin line; once
    the layer sits on body.png (which draws its own chin outline) it shows up as
    a second face line ("两个脸的线").  The ink band is repainted as a soft
    shadow gradient: colour sampled from the arm shading right below the ink,
    alpha feathering 0 -> 1 downwards along the horizontally smoothed top
    contour, so the layer's top boundary melts into the body instead of
    opening a hole or a hard cut.  Furthest left/right corners (where the arc
    merges into the arm's outer silhouette) keep their ink via the x_out taper.
    """
    out = arr.copy()
    H, W = out.shape[:2]
    rgb = out[..., :3].astype(np.float32)
    lum = rgb[..., 0] * 0.299 + rgb[..., 1] * 0.587 + rgb[..., 2] * 0.114
    ink = (out[..., 3] > 100) & (lum < 105)
    cols = {}
    for x in range(max(0, x_out[0] + 1), min(W, x_out[1])):
        col = out[:, x]
        nz = np.where(col[:, 3] > 20)[0]
        if len(nz) == 0:
            continue
        top = int(nz.min())
        y = top
        while y < H and not ink[y, x] and y - top < 6:
            y += 1
        if y >= H or not ink[y, x]:
            continue
        y0 = y
        while y < H and ink[y, x]:
            y += 1
        y1 = y - 1
        if (y1 - y0 + 1) > max_ink:
            continue
        cols[x] = (top, y1)
    if not cols:
        return out
    ys_s = {}
    for x in cols:
        num = 0.0
        den = 0.0
        for dx in range(-contour_win, contour_win + 1):
            if x + dx in cols:
                k = 1.0 - abs(dx) / float(contour_win + 1)
                num += cols[x + dx][0] * k
                den += k
        ys_s[x] = num / den
    for x, (top, y1) in cols.items():
        w = 0.0
        if x_core[0] <= x <= x_core[1]:
            w = 1.0
        elif x_out[0] < x < x_core[0]:
            w = _smoothstep01((x - x_out[0]) / float(x_core[0] - x_out[0]))
        elif x_core[1] < x < x_out[1]:
            w = _smoothstep01((x_out[1] - x) / float(x_out[1] - x_core[1]))
        if w <= 0.0:
            continue
        ys = ys_s[x]
        yb = min(H - 1, y1 + 4)
        if ink[yb, x] or out[yb, x, 3] < 200:
            yb = min(H - 1, y1 + 1)
        if ink[yb, x] or out[yb, x, 3] < 200:
            continue
        c = out[yb, x, :3].astype(np.float32)
        yend = min(H - 1, y1 + 2)
        ystart = max(0, int(math.floor(ys)) - 2)
        for yy in range(ystart, yend + 1):
            if yy > y1 and ink[yy, x]:
                break
            t = _smoothstep01((yy - ys + 2.0) / feather_rows)
            new_a = 255.0 * t
            oa = float(out[yy, x, 3])
            na = oa * (1.0 - w) + new_a * w
            if na <= 0.5:
                out[yy, x] = (int(c[0]), int(c[1]), int(c[2]), 0)
                continue
            nc = (out[yy, x, :3].astype(np.float32) * (oa * (1.0 - w)) + c * (new_a * w)) / na
            out[yy, x] = (int(round(nc[0])), int(round(nc[1])), int(round(nc[2])), int(round(na)))
    return out


def build_crossed_arms():
    """Folded arms from the approved reference, fitted to Loonbao's waist.

    The reference art is slightly more orange than Loonbao's butter-yellow
    body fill (median 253/193/56 vs body 252/203/79). Lift only the yellow
    fill channels (G +11, B +25) weighted by yellowness/brightness so ink
    lines, shading and antialias stay intact; the finished pose then matches
    the body palette instead of looking dark.

    Round 15: afterwards _strip_crossed_chin_arc() repaints the reference's
    chin ink arc (the layer's top edge) into a soft shadow so the folded arms
    draw only the arms, no second face line.
    """
    body = Image.open(IP / 'body.png').convert('RGBA')
    ext = _extract_crossed_ref()
    scale = 1.32
    w2, h2 = round(ext.width * scale), round(ext.height * scale)
    layer = _warp_rgba_premult(ext, scale, 768.0 - w2 / 2.0, 930.0)
    hm = _head_alpha_mask(body)
    arr = np.array(layer)
    rgb = arr[..., :3].astype(np.float32)
    r, g, b = rgb[..., 0], rgb[..., 1], rgb[..., 2]
    w = (np.clip((r - b - 50.0) / 40.0, 0.0, 1.0)
         * np.clip((r - 150.0) / 60.0, 0.0, 1.0))
    w *= (arr[..., 3] > 0).astype(np.float32)
    rgb[..., 1] = np.clip(g + 11.0 * w, 0.0, 255.0)
    rgb[..., 2] = np.clip(b + 25.0 * w, 0.0, 255.0)
    arr[..., :3] = np.round(rgb).astype(np.uint8)
    arr[..., 3] = (arr[..., 3].astype(np.float32) * (1.0 - hm)).astype(np.uint8)
    arr = _strip_crossed_chin_arc(arr)
    Image.fromarray(arr, 'RGBA').save(IP / 'arms_crossed.png')


# ---------------------------------------------------------------------------
# small expression assets
# ---------------------------------------------------------------------------
def build_mouth_whistle():
    """Whistling mouth = clean rounded "3" digit (shared rig.whistle_three_points)."""
    import animation_rig as rig
    style = rig.WHISTLE_MOUTH_STYLE
    cx, cy = 756.0, 858.0
    pts = rig.whistle_three_points(cx, cy, 1.0, samples_per_seg=32)
    xs = [p[0] for p in pts]
    ys = [p[1] for p in pts]
    half = float(style['stroke_width']) * 0.5 + 3.0
    x0 = int(math.floor(min(xs) - half))
    y0 = int(math.floor(min(ys) - half))
    x1 = int(math.ceil(max(xs) + half))
    y1 = int(math.ceil(max(ys) + half))
    ss = 4
    im = Image.new('RGBA', ((x1 - x0) * ss, (y1 - y0) * ss), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    ink = tuple(style['stroke_rgb']) + (255,)
    w_px = int(round(float(style['stroke_width']) * ss))
    local = [((x - x0) * ss, (y - y0) * ss) for x, y in pts]
    d.line(local, fill=ink, width=w_px, joint='curve')
    # Round end caps so the "3" terminals look like soft cartoon line art
    r = w_px * 0.5
    for ex, ey in (local[0], local[-1]):
        d.ellipse([ex - r, ey - r, ex + r, ey + r], fill=ink)
    im = im.resize((x1 - x0, y1 - y0), Image.LANCZOS)
    canvas = Image.new('RGBA', (C, C), (0, 0, 0, 0))
    canvas.paste(im, (x0, y0))
    canvas.save(EXPR / 'mouth_whistle.png')


def build_idea_bulb():
    ss = 3
    cx, cy = 1036.0, 380.0
    box = (900, 245, 1175, 520)
    x0, y0, x1, y1 = box
    W, H = (x1 - x0) * ss, (y1 - y0) * ss
    im = Image.new('RGBA', (W, H), (0, 0, 0, 0))
    halo = Image.new('RGBA', (W, H), (0, 0, 0, 0))
    hd = ImageDraw.Draw(halo)
    hd.ellipse([((cx - 104 - x0) * ss, (cy - 104 - y0) * ss),
                ((cx + 104 - x0) * ss, (cy + 104 - y0) * ss)], fill=(255, 224, 104, 85))
    halo = halo.filter(ImageFilter.GaussianBlur(14 * ss))
    im = Image.alpha_composite(im, halo)
    d = ImageDraw.Draw(im)

    def P(x, y):
        return ((x - x0) * ss, (y - y0) * ss)

    ray_color = (247, 170, 38, 255)
    for adeg in (-90, -52, -128, -15, -165, 22, 158, 56, 124):
        a = math.radians(adeg)
        r0 = 86 + (3 if abs(adeg + 90) < 10 else 0)
        r1 = 117
        p0 = (cx + r0 * math.cos(a), cy + r0 * math.sin(a))
        p1 = (cx + r1 * math.cos(a), cy + r1 * math.sin(a))
        d.line([P(*p0), P(*p1)], fill=ray_color, width=int(13 * ss))
        for pp in (p0, p1):
            r = 6.5 * ss
            x, y = P(*pp)
            d.ellipse([x - r, y - r, x + r, y + r], fill=ray_color)

    d.rounded_rectangle([*P(cx - 27, 434), *P(cx + 27, 476)], radius=12 * ss, fill=INK)
    d.rounded_rectangle([*P(cx - 20, 438), *P(cx + 20, 471)], radius=8 * ss,
                        fill=(168, 154, 134, 255))
    for yy in (449, 461):
        d.line([P(cx - 21, yy), P(cx + 21, yy)], fill=INK, width=int(5 * ss))
    d.ellipse([*P(cx - 14, 470), *P(cx + 14, 490)], fill=INK)
    d.ellipse([*P(cx - 7, 472), *P(cx + 7, 483)], fill=(92, 83, 72, 255))

    d.ellipse([*P(cx - 66, cy - 66), *P(cx + 66, cy + 66)], fill=INK)
    d.polygon([P(cx - 34, cy + 36), P(cx - 24, cy + 58),
               P(cx + 24, cy + 58), P(cx + 34, cy + 36)], fill=INK)
    d.ellipse([*P(cx - 56, cy - 56), *P(cx + 56, cy + 56)], fill=(255, 224, 102, 255))
    d.polygon([P(cx - 26, cy + 34), P(cx - 17, cy + 50),
               P(cx + 17, cy + 50), P(cx + 26, cy + 34)], fill=(255, 224, 102, 255))
    d.ellipse([*P(cx - 26, cy + 28), *P(cx + 26, cy + 56)], fill=(255, 224, 102, 255))
    d.ellipse([*P(cx - 39, cy - 41), *P(cx - 4, cy - 10)], fill=(255, 248, 196, 255))
    d.ellipse([*P(cx - 30, cy - 32), *P(cx - 15, cy - 17)], fill=(255, 255, 230, 255))
    d.arc([*P(cx - 53, cy - 53), *P(cx + 53, cy + 55)], 25, 155,
          fill=(238, 156, 49, 255), width=int(6 * ss))
    im = im.resize((x1 - x0, y1 - y0), Image.LANCZOS)
    canvas = Image.new('RGBA', (C, C), (0, 0, 0, 0))
    canvas.paste(im, (x0, y0))
    canvas.save(EXPR / 'idea_bulb.png')


def main():
    EXPR.mkdir(parents=True, exist_ok=True)
    build_type_arms()
    build_crossed_arms()
    build_mouth_whistle()
    build_idea_bulb()
    print('Loonbao idle assets built under', IP)


if __name__ == '__main__':
    main()