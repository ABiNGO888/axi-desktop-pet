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
# round 16: mouse-grip paw (Q版握鼠小手) baked onto the reference sleeve
# ---------------------------------------------------------------------------
# User's brief: the paw resting on the mouse is seen from the pet's side with
# the hand leaning to the left — a little thumb peeks out on the inner side and
# three SHORT chubby fingers hang down to hold the mouse; it is a Q version, so
# plan the short fingers carefully. No cap arc across the palm ("手掌不会有那
# 条线"), no wrist notch, ink weight identical to the reference paw.
#
# Round 17: the user saw the r16 paw and asked for the fingers to point OUTWARD
# ("摸滑鼠的手指朝外，不要往内凹"): r16's fingertips were all shifted toward +u
# (the thumb / body-centre side), so the three fingers read as curling inward.
# Now every finger is a straight little cap whose tip leans toward -u (outer
# side): pinky fans out the most (-23 deg off the band axis), middle -15 deg,
# index -11 deg. The thumb stub on the +u side is unchanged (it still peeks).
#
# Round 18: the user saw the r17 paw: "这个大拇指好像中间有一截断掉，你大拇指
# 画清楚一点" — the r16/r17 thumb was a separate back layer, so the palm's ink rim
# cut straight across its base and it read as a detached piece. Now the thumb is
# a bigger chubby lobe drawn INSIDE the palm mask (union silhouette): one
# continuous ink outline, base seamlessly joined to the palm, clear thumb.
#
# Geometry: everything is drawn in a local (u, v) frame attached to the wrist
# band — +v runs along the band axis (the same tilt the original sleeve has at
# the cut rows), +u is across the band toward the inner/thumb side. The pupil
# is warped back to canvas pixels with an exact affine, starting at the wrist
# row where the original reference paw started (hy0 = wrist_row - 14), and the
# collar polygon is fitted to the original sleeve rows right above the cut so
# the junction is seamless.
MR_SS = 4
# Round 20 (手与手臂出现不均匀，黑描边休整): the baked grip paw's ink rim was 5.2
# src px while the reference sleeve's own stroke is ~8.1 px perpendicular (8-9 px
# horizontal runs on the 17.6 deg slanted rows) — after the shared template
# boost (mouse preset ink_boost_src 3.6 grows ink 3.6 px on each side) the paw
# rendered ~3 px thinner than the sleeve beside it. MR_INK_R now equals the
# sleeve stroke so hand and arm come out the same weight.
MR_INK_R = 9.0
# Round 20: the collar pad / rim radius that reproduced the raw sleeve band rows
# exactly in r16-r18 (band rows hy0..wr stay bit-identical so the rig still reads
# the true wrist-band slope & centre); the paw rim ramps from this to MR_INK_R
# over v = MR_RIM_V0 .. MR_RIM_V1 so the heavier stroke blends in below the wrist.
MR_BAND_INK = 5.2
MR_RIM_V0, MR_RIM_V1 = 14.0, 30.0
MR_FILL = (253, 204, 70, 255)
MR_INK = (38, 32, 25, 255)
MR_GRID = (-115, 125, -60, 165)      # u0, u1, v0, v1
MR_CUT_ROW = 228.0                   # collar polygon top row (above the cut, never copied)
MR_PAW = {
    # flare: wrist band half-width -> palm half-width (row-wise, no upward leak)
    'flare_v0': 17.0, 'flare_v1': 42.0, 'flare_start': 8.0,
    'r_wrist': 41.55, 'r_palm': 47.5,
    'palm_u': 1.5, 'palm_v': 42.0, 'palm_rv': 16.5,
    # three short fingers: root inside the palm -> tip, fill radii taper r0..r1
    # Round 17: the fingers FAN OUTWARD (tips lean toward -u, away from the
    # thumb / body centre) — straight little caps, never curling inward (+u).
    'fingers': [
        ((-27.0, 40.0), (-45.0, 82.0), 13.0, 11.0),   # outer / pinky side (fans out the most)
        ((-2.0, 43.0), (-16.0, 93.0), 13.6, 11.6),    # middle (longest, contact finger)
        ((23.0, 41.0), (14.0, 86.0), 13.2, 11.2),     # inner / index (least outward)
    ],
    # thumb (round 18): clear chubby lobe joined to the palm mask on the +u
    # (inner) side, pointing down-forward — drawn as part of the same silhouette
    # so the ink outline flows around it continuously (no broken segment).
    'th_root': 36.0, 'th_v': 34.0, 'th_tip_u': 60.0, 'th_tip_v': 54.0,
    'th_r0': 13.4, 'th_r1': 12.6,
}


class _MrGrid:
    def __init__(self, u0, u1, v0, v1, ss=MR_SS):
        self.u0, self.v0, self.ss = u0, v0, ss
        self.w = int(round((u1 - u0) * ss))
        self.h = int(round((v1 - v0) * ss))

    def px(self, u, v):
        return (int(round((u - self.u0) * self.ss)), int(round((v - self.v0) * self.ss)))

    def new(self):
        return np.zeros((self.h, self.w), np.uint8)

    def circ(self, m, u, v, r):
        cv2.circle(m, self.px(u, v), int(round(r * self.ss)), 255, -1, cv2.LINE_AA)

    def ell(self, m, u, v, ru, rv):
        cv2.ellipse(m, self.px(u, v), (int(round(ru * self.ss)), int(round(rv * self.ss))),
                    0, 0, 360, 255, -1, cv2.LINE_AA)

    def cap(self, m, p0, p1, r0, r1, steps=48):
        p0 = np.array(p0, np.float64); p1 = np.array(p1, np.float64)
        for i in range(steps + 1):
            t = i / steps
            p = p0 + (p1 - p0) * t
            self.circ(m, p[0], p[1], r0 + (r1 - r0) * t)

    def profile(self, m, vs, uLs, uRs):
        """Exact per-row fill between interpolated [uL(v), uR(v)]."""
        vs = np.asarray(vs, np.float64); uLs = np.asarray(uLs, np.float64); uRs = np.asarray(uRs, np.float64)
        yy = self.v0 + (np.arange(self.h, dtype=np.float64) + 0.5) / self.ss
        uL = np.interp(yy, vs, uLs, left=np.nan, right=np.nan)
        uR = np.interp(yy, vs, uRs, left=np.nan, right=np.nan)
        for iy in range(self.h):
            if np.isnan(uL[iy]):
                continue
            x0 = max(0, int(round((uL[iy] - self.u0) * self.ss)))
            x1 = min(self.w, int(round((uR[iy] - self.u0) * self.ss)))
            if x1 > x0:
                m[iy, x0:x1] = 255


def _mr_cell_rgba(mask, ss, ink_r, fill, ink, ink_r_rows=None):
    """Hi-res mask -> premultiplied float RGBA with an ink rim (same rim model as _cell_rgba_hi)."""
    m = mask.astype(np.float32) / 255.0
    core = (mask >= 128).astype(np.uint8)
    if ink_r_rows is None:
        k = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (int(round(2 * ink_r * ss + 1)),) * 2)
        ink_a = np.maximum(cv2.dilate(core, k).astype(np.float32), m)
    else:
        # Round 20: per-row rim radius (hi-res px). Distance transform gives the
        # exact radial distance to the core mask, so the rim stays round and its
        # thickness can ramp smoothly row by row (band rows = MR_BAND_INK,
        # paw/hand rows = MR_INK_R) without any kernel staircase.
        dist = cv2.distanceTransform((1 - core).astype(np.uint8), cv2.DIST_L2, 5)
        rad = np.asarray(ink_r_rows, dtype=np.float32).reshape(-1, 1)
        rim = np.clip(rad + 0.5 - dist, 0.0, 1.0)
        # keep r16-r18's exact band rim (dilate radius MR_BAND_INK) as the
        # floor so wrist-band rows stay bit-identical to the ratified r18 asset
        k = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (int(round(2 * MR_BAND_INK * ss + 1)),) * 2)
        base = cv2.dilate(core, k).astype(np.float32)
        ink_a = np.maximum(np.maximum(base, rim), m)
    out = np.zeros((*m.shape, 4), np.float32)
    ic = np.array(ink[:3], np.float32) / 255.0
    fc = np.array(fill[:3], np.float32) / 255.0
    out[..., :3] = ic[None, None, :] * (1 - m[..., None]) + fc[None, None, :] * m[..., None]
    out[..., 3] = ink_a
    out[..., :3] *= out[..., 3:4]
    return out


def _mr_frame(slope, wc, wr):
    """Local (u, v) <-> bbox pixel frame at the wrist band."""
    ev_y = 1.0 / math.sqrt(1.0 + slope * slope)
    ev_x = slope * ev_y
    eu_x, eu_y = ev_y, -ev_x
    return (eu_x, eu_y), (ev_x, ev_y)


def _mr_collar_poly(al, wc, wr, slope, row_top, row_bot=306.0):
    """Band-stub polygon in local (u, v) fitted to the original sleeve rows above the cut."""
    rows, ls, rs = [], [], []
    for r in range(256, 269):
        xs = np.where(al[r] > 128)[0]
        rows.append(float(r)); ls.append(float(xs.min())); rs.append(float(xs.max()))
    b_l, a_l = np.polyfit(rows, ls, 1)
    b_r, a_r = np.polyfit(rows, rs, 1)
    (eu_x, eu_y), (ev_x, ev_y) = _mr_frame(slope, wc, wr)

    def inv(x, y):
        dx, dy = x - wc, y - wr
        return dx * eu_x + dy * eu_y, dx * ev_x + dy * ev_y

    pts = []
    for x, y, sgn in ((a_l + b_l * row_top, row_top, +1), (a_r + b_r * row_top, row_top, -1),
                      (a_r + b_r * row_bot, row_bot, -1), (a_l + b_l * row_bot, row_bot, +1)):
        u, v = inv(x, y)
        pts.append((u + sgn * MR_BAND_INK, v))
    return pts


def _mr_tip_bbox(paw, wc, wr, slope):
    """Middle fingertip contact point (outer tip along the finger axis), bbox coords."""
    (bx, by), (tx, ty), _, r1 = paw['fingers'][1]
    length = math.hypot(tx - bx, ty - by)
    du, dv = (tx - bx) / length, (ty - by) / length
    rr = r1 + MR_INK_R
    u, v = tx + du * rr, ty + dv * rr
    (eu_x, eu_y), (ev_x, ev_y) = _mr_frame(slope, wc, wr)
    return (wc + u * eu_x + v * ev_x, wr + u * eu_y + v * ev_y)


def _mr_build_paw_local(paw, band_poly, g, ink_r=None):
    """Draw the grip paw in the local (u, v) grid -> premultiplied float RGBA clip.

    Round 18: the thumb is drawn INSIDE the same mask as the palm (union
    silhouette, one continuous ink outline) — the r16/r17 separate back thumb
    got crossed by the palm's ink rim and read as a broken-off segment
    ("大拇指中间有一截断掉"). Now it is a clear chubby thumb lobe sticking out
    on the +u (inner) side, seamlessly joined to the palm.

    ``ink_r`` overrides the full paw rim radius (default MR_INK_R) so other
    hand-drawn paws (hug, round-46 typing paw) share the same toolkit.
    """
    if ink_r is None:
        ink_r = MR_INK_R
    fm = g.new()
    cv2.fillPoly(fm, [np.array([g.px(u, v) for (u, v) in band_poly], np.int32)], 255, cv2.LINE_AA)
    v0, v1 = paw['flare_v0'], paw['flare_v1']
    r_w, r_p = paw['r_wrist'], paw['r_palm']
    cu_p = paw['palm_u']
    vs = np.linspace(paw['flare_start'], v1, 49)
    tt = np.clip((vs - v0) / max(1e-6, v1 - v0), 0.0, 1.0)
    tt = tt * tt * (3.0 - 2.0 * tt)
    rr = r_w + (r_p - r_w) * tt
    cc = cu_p * tt
    g.profile(fm, vs, cc - rr, cc + rr)
    g.ell(fm, cu_p, paw['palm_v'], r_p, paw['palm_rv'])
    g.cap(fm, (paw['th_root'], paw['th_v']), (paw['th_tip_u'], paw['th_tip_v']),
          paw['th_r0'], paw['th_r1'])
    for (b, t, r0, r1) in paw['fingers']:
        g.cap(fm, b, t, r0, r1)
    # Round 20: ink rim radius per grid row — MR_BAND_INK on the wrist band /
    # collar (keeps the r18 band geometry & silhouette) ramping to MR_INK_R
    # (== sleeve stroke) over the palm and fingers so hand and sleeve match.
    vv = g.v0 + (np.arange(g.h, dtype=np.float64) + 0.5) / g.ss
    t = np.clip((vv - MR_RIM_V0) / max(1e-6, MR_RIM_V1 - MR_RIM_V0), 0.0, 1.0)
    t = t * t * (3.0 - 2.0 * t)
    ink_rows = (MR_BAND_INK + (ink_r - MR_BAND_INK) * t) * g.ss
    return _mr_cell_rgba(fm, MR_SS, ink_r, MR_FILL, MR_INK, ink_r_rows=ink_rows)


def build_mouse_rig_arms():
    """Round 16: bake the Q grip paw onto the reference sleeve -> arm_{side}_mouse_rig.png."""
    import json
    meta_path = IP / 'meta.json'
    meta = json.loads(meta_path.read_text(encoding='utf-8'))
    tv_l = meta['arms']['left']['variants']['type']
    bx0, by0, bx1, by1 = tv_l['bbox']
    wr, wc = int(tv_l['wrist_row']), float(tv_l['wrist_center'])
    hy0 = wr - 14                                     # paw crop top (same seam the rig uses)
    full = np.array(Image.open(IP / tv_l['file']).convert('RGBA'))
    arr = full[by0:by1, bx0:bx1]
    al = arr[..., 3]
    rows = np.arange(hy0, wr, dtype=np.float64)
    cents = [(np.where(al[r] > 128)[0].min() + np.where(al[r] > 128)[0].max()) * 0.5 for r in range(hy0, wr)]
    slope = float(np.polyfit(rows, np.asarray(cents), 1)[0])
    band_poly = _mr_collar_poly(al, wc, wr, slope, MR_CUT_ROW)
    (eu_x, eu_y), (ev_x, ev_y) = _mr_frame(slope, wc, wr)
    tip_rel = _mr_tip_bbox(MR_PAW, wc, wr, slope)

    g = _MrGrid(*MR_GRID)
    local = _mr_build_paw_local(MR_PAW, band_poly, g)

    # affine local px -> bbox px, warped with the inverse map
    fwd = np.array([[eu_x / g.ss, ev_x / g.ss, wc + eu_x * g.u0 + ev_x * g.v0],
                    [eu_y / g.ss, ev_y / g.ss, wr + eu_y * g.u0 + ev_y * g.v0],
                    [0.0, 0.0, 1.0]], dtype=np.float64)
    inv = np.linalg.inv(fwd)[:2].astype(np.float64)
    arm = arr.astype(np.float32) / 255.0
    arm[..., :3] *= arm[..., 3:4]
    h0, w0 = arm.shape[:2]
    h_new = max(h0, wr + int(140 * ev_y) + 8)
    # Round 18: the chubby thumb reaches past the type-arm bbox right edge
    # (w0) — without extra columns the warp clipped its tip flat, which read
    # as "thumb cut off mid-way". Give the warp canvas extra room on the right.
    w_new = w0 + 36
    pad = np.zeros((h_new, w_new, 4), dtype=np.float32)
    pad[:h0, :w0] = arm
    arm = pad
    warped = cv2.warpAffine(local, inv, (w_new, h_new), flags=cv2.INTER_LINEAR | cv2.WARP_INVERSE_MAP,
                            borderMode=cv2.BORDER_CONSTANT, borderValue=0)
    arm[hy0:] = warped[hy0:]                          # replace the old type paw below the seam
    out = np.clip(np.rint(arm * 255.0), 0, 255)
    alpha = out[..., 3:4] / 255.0
    rgba = np.zeros_like(out, dtype=np.uint8)
    nz = alpha[..., 0] > 0
    rgba[..., :3][nz] = np.clip(np.rint(out[..., :3][nz] / alpha[nz]), 0, 255).astype(np.uint8)
    rgba[..., 3] = out[..., 3]
    canvas = Image.new('RGBA', (C, C), (0, 0, 0, 0))
    canvas.paste(Image.fromarray(rgba, 'RGBA'), (bx0, by0))
    canvas.save(IP / 'arm_left_mouse_rig.png')
    mirror_rgba(canvas).save(IP / 'arm_right_mouse_rig.png')

    for side in ('left', 'right'):
        im = np.array(Image.open(IP / f'arm_{side}_mouse_rig.png').convert('RGBA'))
        ys, xs = np.where(im[..., 3] > 8)
        sbx0, sby0, sbx1, sby1 = int(xs.min()), int(ys.min()), int(xs.max()) + 1, int(ys.max()) + 1
        swr = int(by0 + wr - sby0)
        wc_rows = []
        for ry in range(max(0, swr - 6), min(sby1 - sby0, swr)):
            nzr = np.where(im[sby0 + ry, :, 3] > 60)[0]
            if len(nzr):
                wc_rows.append((float(nzr.min()) + float(nzr.max())) * 0.5 - sbx0)
        swc = float(np.mean(wc_rows)) if wc_rows else (sbx1 - sbx0) * 0.5
        tip_x = bx0 + float(tip_rel[0])
        if side == 'right':
            tip_x = MIRROR_SUM - tip_x
        tip_y = by0 + float(tip_rel[1])
        meta['arms'][side]['variants']['mouse_rig'] = {
            'file': f'arm_{side}_mouse_rig.png',
            'extend_src': 80,
            'bbox': [sbx0, sby0, sbx1, sby1],
            'wrist_row': swr,
            'wrist_center': round(swc, 2),
            'tip_src': [round(tip_x, 2), round(tip_y, 2)],
        }
    meta_path.write_text(json.dumps(meta, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')


# ---------------------------------------------------------------------------
# round 52: use the user's OWN drawn paws directly (手指.png), never redraw
# ---------------------------------------------------------------------------
# User's brief (r50): "你不能直接用我給的圖嗎?不要自己畫了，你畫得很扭曲"
# User's brief (r51): "手掌與手指放大些，不要扭曲，你在調整一次"
# User's brief (r52): "這手不對啊!!!!!!!!!...你覺得哪裡不對自己改好"
#                     "你直接用這個圖配置上去行嗎? 按鍵用的手" (updated 手指.png)
# The typing paw is NO LONGER generated by code.  The exact pixels of the
# user's two drawn paws in 手指.png (copied verbatim to type_paw_source.png)
# are cropped out, upscaled with premultiplied-alpha LANCZOS, and
# alpha-composited onto the original type arm's sleeve.
#  * Round 51 enlarged the paw from x6.8 to x9.5 (too small at x6.8).
#  * Round 52 uses the user's updated 手指.png (both paws 24x16, at the same
#    height) and places each FULL paw at the sleeve end (top row 286) with
#    NO upper rows chopped off.  Rounds 50/51 suppressed the paw's top 3
#    source rows so the wrist template band stayed clean, which cut away the
#    rounded palm dome and left a flat full-width "comb" brim; that was the
#    wrong-looking hand.  The whole drawn paw now shows its rounded shoulders
#    and open yellow crown, so the sleeve flows straight into the palm.
#  * rows 269..282 (the template's wrist band measurement rows) still hold
#    only the untouched original sleeve, because the paw's topmost ink starts
#    at row 286 (ink-boost dilation 2.9px reaches only row ~283).
#  * the sleeve's last row (cut_row 288) is continued downward as an opaque
#    yellow underlay (underlay_rows) behind the paw's soft semi-transparent
#    top edge, so the premultiplied crown blends into sleeve yellow instead
#    of showing a pale cut line.
#  * the paw's own bottom centre sits on the original sleeve axis
#    (wrist_row 283), so wrist_to_tip stays vertical and the rig does not
#    rotate the user's art at all.
#  * a bigger paw overhangs the old bbox on both sides, so
#    build_type_rig_arms pads the local canvas with (offx, offy).
TYPE_RIG = {
    'source_file': 'type_paw_source.png',
    # source pixel boxes (x0, y0, x1, y1) of the two paws in the updated 手指.png
    'crops': {
        'left': (38, 63, 62, 79),    # 24 x 16  (r52 revised left paw)
        'right': (122, 63, 146, 79), # 24 x 16
    },
    'scale': 9.5,           # r51: enlarged palm + fingers (x6.8 was too small)
    'cut_row': 288,         # last clean original sleeve row (old paw starts 289)
    'paw_top_row': 286,     # full paw top (local row); two rows above cut_row
    'underlay_rows': 28,    # continue sleeve row 288 downward behind paw crown
    'axis_rows': (269, 288),  # untouched straight sleeve rows used to fit wrist axis
    # r53: the user's paw outline is natively a bit heavier than the sleeve
    # (14 vs 8 src px before boosts; 14 vs 13 after sleeve-only ink boost).
    # Trim only the INNER (yellow-side) edge of the paw ink by this many scaled
    # asset px so its visible stroke equals the sleeve without moving the
    # outer silhouette or deforming any finger.
    'ink_inner_trim': 1.0,
}


def _tr_trim_ink_inner(paw_prem, d):
    """Narrow the paw's ink ring from its inner (yellow fill) side only.

    Outer silhouette / alpha is untouched (user art stays the same shape and
    position); only dark pixels within ``d`` scaled px of the yellow fill are
    blended back toward the fill colour, thinning the visible black stroke.
    """
    if d <= 0.0:
        return paw_prem
    a = paw_prem[..., 3] / 255.0
    rgb = paw_prem[..., :3] / np.maximum(a[..., None], 1e-4)
    lum = rgb[..., 0] * 0.299 + rgb[..., 1] * 0.587 + rgb[..., 2] * 0.114
    ink = (lum < 105.0) & (a > 0.5)
    # Opaque non-ink pixels are the inner fill (yellow + its 1-2px AA ramp).
    # Outer edge AA is dark (lum<105) or semi-transparent (a<0.85), so it is
    # never in this mask: trimming stays strictly on the inner ink boundary.
    inner = (a > 0.85) & (~ink)
    if not ink.any() or not inner.any():
        return paw_prem
    dist = cv2.distanceTransform((~inner).astype(np.uint8), cv2.DIST_L2, 5)
    trim = ink & (dist <= float(d))
    if not trim.any():
        return paw_prem
    # Shift the existing inner AA gradient outward by one pixel: every trimmed
    # ink pixel takes the average colour of its adjacent inner fill pixels, so
    # the yellow->brown->ink ramp stays monotonic (no bright yellow halo).
    padded_inner = np.pad(inner, 1, mode='constant', constant_values=False)
    padded_rgb = np.pad(rgb, ((1, 1), (1, 1), (0, 0)), mode='constant')
    acc = np.zeros_like(rgb)
    cnt = np.zeros(a.shape, dtype=np.float32)
    for dy, dx in ((1, 0), (-1, 0), (0, 1), (0, -1)):
        nm = padded_inner[1 + dy:1 + dy + a.shape[0], 1 + dx:1 + dx + a.shape[1]]
        nc = padded_rgb[1 + dy:1 + dy + a.shape[0], 1 + dx:1 + dx + a.shape[1]]
        acc += nc * nm[..., None]
        cnt += nm
    trim = trim & (cnt > 0)
    if not trim.any():
        return paw_prem
    out = paw_prem.copy()
    new_rgb = acc / np.maximum(cnt[..., None], 1.0)
    out[..., :3] = np.where(trim[..., None], new_rgb * a[..., None], paw_prem[..., :3])
    return out.astype(np.float32)


def _tr_scale_prem(rgba, scale):
    """Upscale RGBA with premultiplied alpha (no dark/light edge fringes)."""
    h, w = rgba.shape[:2]
    W, H = int(round(w * scale)), int(round(h * scale))
    pm = np.zeros((h, w, 4), np.float32)
    al = rgba[..., 3:4].astype(np.float32) / 255.0
    pm[..., :3] = rgba[..., :3].astype(np.float32) * al
    pm[..., 3] = al[..., 0] * 255.0
    ch = [Image.fromarray(pm[..., i]).resize((W, H), Image.LANCZOS) for i in range(4)]
    r = np.stack([np.array(c) for c in ch], axis=-1)
    r[..., 3] = np.clip(r[..., 3], 0.0, 255.0)
    # r53: LANCZOS ringing leaves negative / alpha-exceeding premultiplied RGB
    # in the fully transparent rows around the soft paw top edge; un-premultiplying
    # it painted a dark olive line across the yellow wrist.  Keep premult RGB
    # a valid 0..alpha*255 range.
    r[..., :3] = np.clip(r[..., :3], 0.0, r[..., 3:4])
    return r.astype(np.float32)


def _tr_composite(base_rgba, paw_prem, px, py):
    """Alpha-over premultiplied paw onto straight-alpha base at integer (px, py).

    The full user-drawn paw is overlaid (no rows suppressed).  Below cut_row
    the base carries only the short continued sleeve underlay, so the paw's
    soft top edge blends into sleeve yellow.
    """
    H, W = base_rgba.shape[:2]
    out = np.zeros((H, W, 4), np.float32)
    ba = base_rgba[..., 3:4].astype(np.float32) / 255.0
    out[..., :3] = base_rgba[..., :3].astype(np.float32) * ba
    out[..., 3:4] = ba * 255.0
    ph, pw = paw_prem.shape[:2]
    reg = out[py:py + ph, px:px + pw]
    pa = paw_prem[..., 3:4] / 255.0
    # Premultiplied-alpha "over": paw_prem[..., :3] is ALREADY rgb*alpha
    # (from _tr_scale_prem), so it must NOT be multiplied by pa a second time
    # (r53 bug fix: double premultiplication turned the soft yellow crown edge
    # over the yellow underlay into a dark olive seam band).
    reg[..., :3] = paw_prem[..., :3] + reg[..., :3] * (1.0 - pa)
    reg[..., 3:4] = paw_prem[..., 3:4] + reg[..., 3:4] * (1.0 - pa)
    a = out[..., 3:4] / 255.0
    rgb = out[..., :3] / np.maximum(a, 1e-6)
    rgba = np.zeros((H, W, 4), np.uint8)
    rgba[..., :3] = np.clip(np.rint(rgb), 0, 255).astype(np.uint8)
    rgba[..., 3] = np.clip(np.rint(out[..., 3]), 0, 255).astype(np.uint8)
    return rgba


def build_type_rig_arms():
    """Round 52: user's own full drawn paws (updated 手指.png) directly on the original type arms."""
    import json
    par = dict(TYPE_RIG)
    meta_path = IP / 'meta.json'
    meta = json.loads(meta_path.read_text(encoding='utf-8'))
    paw_src = Image.open(IP / par['source_file']).convert('RGBA')
    S = float(par['scale'])
    cut = int(par['cut_row'])
    a0, a1 = par['axis_rows']
    rows = np.arange(a0, a1, dtype=np.float64)

    for side in ('left', 'right'):
        tv = meta['arms'][side]['variants']['type']
        bx0, by0, bx1, by1 = tv['bbox']
        wr = int(tv['wrist_row'])
        full = np.array(Image.open(IP / tv['file']).convert('RGBA'))
        arr = full[by0:by1, bx0:bx1].copy()
        # fit the untouched straight sleeve centre axis
        cents = []
        for r in range(a0, a1):
            xs = np.where(arr[r, :, 3] > 128)[0]
            cents.append((float(xs.min()) + float(xs.max())) * 0.5)
        slope, inter = np.polyfit(rows, np.asarray(cents), 1)
        # exact user-drawn paw pixels -> premultiplied LANCZOS upscale
        c0 = par['crops'][side]
        sub = np.array(paw_src.crop((c0[0], c0[1], c0[2], c0[3])))
        paw = _tr_scale_prem(sub, S)
        paw = _tr_trim_ink_inner(paw, float(par.get('ink_inner_trim', 0.0)))
        ph, pw = paw.shape[:2]
        # paw's own bottom silhouette centre for axis alignment
        ys_p = np.where((paw[..., 3] > 128).any(axis=1))[0]
        ty = int(ys_p.max())
        tx = np.where(paw[ty, :, 3] > 128)[0]
        tcx = (float(tx.min()) + float(tx.max())) * 0.5
        # align the paw's own bottom centre under the original sleeve wrist centre axis
        px = int(round(float(tv['wrist_center']) - tcx))
        py = int(par['paw_top_row'])
        # keep original sleeve rows <= cut; below comes only from the user's paw
        # plus a short continued-sleeve yellow underlay that sits BEHIND the
        # paw's soft top edge (so the crown blends into yellow, not white).
        # The scaled user's paw can be wider than the original arm bbox, so pad
        # the local output canvas to contain it.
        # A bigger paw can extend past the original arm bbox on either side
        # (the right paw overhangs left of the original x0 when scaled up), so
        # shift the local compositing canvas by (offx, offy) and paste it back
        # at the matching global origin; all bbox/meta math stays in the same
        # global source coordinates.
        offx = max(0, -int(px))
        offy = max(0, -int(py))
        out_w = max(offx + int(arr.shape[1]), int(px + offx + pw + 4))
        out_h = max(offy + int(arr.shape[0]), int(py + offy + ph + 4))
        base = np.zeros((out_h, out_w, 4), np.uint8)
        base[offy:offy + arr.shape[0], offx:offx + arr.shape[1]] = arr
        base[offy + cut + 1:, :, 3] = 0
        n_under = int(par.get('underlay_rows', 0))
        if n_under > 0:
            under_row = base[offy + cut].copy()
            rows_u = base[offy + cut + 1:offy + cut + 1 + n_under]
            rows_u[:] = under_row[None, :, :]
        out = _tr_composite(base, paw, int(px + offx), int(py + offy))
        canvas = Image.new('RGBA', (C, C), (0, 0, 0, 0))
        canvas.paste(Image.fromarray(out, 'RGBA'), (bx0 - offx, by0 - offy))
        canvas.save(IP / f'arm_{side}_type_rig.png')

        im = np.array(canvas)
        ys, xs = np.where(im[..., 3] > 8)
        sbx0, sby0, sbx1, sby1 = int(xs.min()), int(ys.min()), int(xs.max()) + 1, int(ys.max()) + 1
        swr = int(by0 + wr - sby0)
        wc_rows = []
        for ry in range(max(0, swr - 6), min(sby1 - sby0, swr)):
            nzr = np.where(im[sby0 + ry, :, 3] > 60)[0]
            if len(nzr):
                wc_rows.append((float(nzr.min()) + float(nzr.max())) * 0.5 - sbx0)
        swc = float(np.mean(wc_rows)) if wc_rows else (sbx1 - sbx0) * 0.5
        # contact anchor = visible middle-finger tip (bottom-most opaque pixel of user's paw)
        tip_x = tip_y = None
        for yy in range(sby1 - 1, sby0, -1):
            xs_t = np.where(im[yy, :, 3] > 128)[0]
            if len(xs_t):
                tip_x = float((xs_t.min() + xs_t.max()) * 0.5)
                tip_y = float(yy)
                break
        meta['arms'][side]['variants']['type_rig'] = {
            'file': f'arm_{side}_type_rig.png',
            'extend_src': 80,
            'bbox': [sbx0, sby0, sbx1, sby1],
            'wrist_row': swr,
            'wrist_center': round(swc, 2),
            'tip_src': [round(float(tip_x), 2), round(float(tip_y), 2)],
        }
    meta_path.write_text(json.dumps(meta, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')


# ---------------------------------------------------------------------------
# round 37: hold-head / dizzy hug paw (抱頭手掌) baked onto the reference sleeve
# ---------------------------------------------------------------------------
# User's brief: "兩隻手掌的拇指的地方好像變形了，你把它順一下線條". The shared
# ``type`` paw carries a tucked thumb (a nub + an interior curl stroke on the
# wrist side). Rotated ~204 deg into the hold-head pose that curl turns into a
# hook-shaped blob and the nub reads as a squashed dark wedge — both hands.
# The hug arm now gets its OWN hand-drawn paw (same toolkit as the round-18
# grip paw): chubby palm, three short fingers fanning toward the head, and a
# clean rounded thumb lobe on the face side (one continuous ink outline, no
# inner curl stroke), wrist band drawn identical to the sleeve cut rows.
#
# Frame: local (u, v) attached to the wrist band of the LEFT reference sleeve
# (+v away from the wrist along the band axis, +u across the band toward the
# outer side in the hold-head render; -u = face side, where the thumb sits).
# The right arm art is the mirror image (mirror_rgba), so both arms end up
# exactly symmetric in the hug pose.
HUG_INK_R = 8.2
HUG_PAW = {
    # flare: wrist band half-width -> palm half-width
    'flare_v0': 15.0, 'flare_v1': 40.0, 'flare_start': 8.0,
    'r_wrist': 41.55, 'r_palm': 50.0,
    'palm_u': 0.0, 'palm_v': 41.0, 'palm_rv': 18.5,
    # three short chubby fingers, tips leaning toward the head (-u)
    'fingers': [
        ((28.0, 38.0), (19.0, 72.0), 15.5, 14.5),     # outer (+u) finger
        ((0.0, 40.0), (-11.0, 80.0), 16.0, 15.0),     # middle (longest, = paw_tip)
        ((-24.0, 38.0), (-32.0, 68.0), 15.0, 14.0),   # face-side finger
    ],
    # thumb: clear chubby lobe on the face side (-u), part of the same mask
    # (union silhouette -> the ink outline flows around it continuously)
    'th_root': -40.0, 'th_v': 32.0, 'th_tip_u': -68.0, 'th_tip_v': 46.0,
    'th_r0': 15.5, 'th_r1': 15.0,
}


def _hug_build_paw_local(paw, band_poly, g):
    """Draw the hug paw in the local (u, v) grid -> premultiplied float RGBA clip."""
    fm = g.new()
    cv2.fillPoly(fm, [np.array([g.px(u, v) for (u, v) in band_poly], np.int32)], 255, cv2.LINE_AA)
    v0, v1 = paw['flare_v0'], paw['flare_v1']
    r_w, r_p = paw['r_wrist'], paw['r_palm']
    cu_p = paw['palm_u']
    vs = np.linspace(paw['flare_start'], v1, 49)
    tt = np.clip((vs - v0) / max(1e-6, v1 - v0), 0.0, 1.0)
    tt = tt * tt * (3.0 - 2.0 * tt)
    rr = r_w + (r_p - r_w) * tt
    cc = cu_p * tt
    g.profile(fm, vs, cc - rr, cc + rr)
    g.ell(fm, cu_p, paw['palm_v'], r_p, paw['palm_rv'])
    g.cap(fm, (paw['th_root'], paw['th_v']), (paw['th_tip_u'], paw['th_tip_v']),
          paw['th_r0'], paw['th_r1'])
    for (b, t, r0, r1) in paw['fingers']:
        g.cap(fm, b, t, r0, r1)
    # ink rim per grid row: sleeve-band ink on the cut rows ramping to the
    # paw stroke below the wrist (same rim model as the grip paw).
    vv = g.v0 + (np.arange(g.h, dtype=np.float64) + 0.5) / g.ss
    t = np.clip((vv - MR_RIM_V0) / max(1e-6, MR_RIM_V1 - MR_RIM_V0), 0.0, 1.0)
    t = t * t * (3.0 - 2.0 * t)
    ink_rows = (MR_BAND_INK + (HUG_INK_R - MR_BAND_INK) * t) * g.ss
    return _mr_cell_rgba(fm, MR_SS, HUG_INK_R, MR_FILL, MR_INK, ink_r_rows=ink_rows)


def _canvas_tip(canvas):
    """Bottom-most fingertip contact point of a baked arm canvas (canvas px)."""
    a = np.asarray(canvas)[..., 3]
    ys, xs = np.where(a > 128)
    ymax = int(ys.max())
    sel = ys >= ymax - 3
    return float(xs[sel].mean()), float(ymax) + 0.5


def build_hug_rig_arms():
    """Round 37: bake the drawn hug paw onto the reference sleeve -> arm_{side}_hug_rig.png."""
    import json
    meta_path = IP / 'meta.json'
    meta = json.loads(meta_path.read_text(encoding='utf-8'))
    tv_l = meta['arms']['left']['variants']['type']
    bx0, by0, bx1, by1 = tv_l['bbox']
    wr, wc = int(tv_l['wrist_row']), float(tv_l['wrist_center'])
    hy0 = wr - 14
    full = np.array(Image.open(IP / tv_l['file']).convert('RGBA'))
    arr = full[by0:by1, bx0:bx1].copy()
    al = arr[..., 3]
    rows = np.arange(hy0, wr, dtype=np.float64)
    cents = [(np.where(al[r] > 128)[0].min() + np.where(al[r] > 128)[0].max()) * 0.5 for r in range(hy0, wr)]
    slope = float(np.polyfit(rows, np.asarray(cents), 1)[0])
    band_poly = _mr_collar_poly(al, wc, wr, slope, MR_CUT_ROW)
    (eu_x, eu_y), (ev_x, ev_y) = _mr_frame(slope, wc, wr)

    g = _MrGrid(*MR_GRID)
    local = _hug_build_paw_local(HUG_PAW, band_poly, g)

    fwd = np.array([[eu_x / g.ss, ev_x / g.ss, wc + eu_x * g.u0 + ev_x * g.v0],
                    [eu_y / g.ss, ev_y / g.ss, wr + eu_y * g.u0 + ev_y * g.v0],
                    [0.0, 0.0, 1.0]], dtype=np.float64)
    inv = np.linalg.inv(fwd)[:2].astype(np.float64)
    arm = arr.astype(np.float32) / 255.0
    arm[..., :3] *= arm[..., 3:4]
    h0, w0 = arm.shape[:2]
    h_new = max(h0, wr + int(140 * ev_y) + 8)
    w_new = w0 + 60                                     # thumb side room past the old paw bbox
    pad = np.zeros((h_new, w_new, 4), dtype=np.float32)
    pad[:h0, :w0] = arm
    arm = pad
    warped = cv2.warpAffine(local, inv, (w_new, h_new), flags=cv2.INTER_LINEAR | cv2.WARP_INVERSE_MAP,
                            borderMode=cv2.BORDER_CONSTANT, borderValue=0)
    arm[hy0:] = warped[hy0:]                            # replace the old type paw below the seam
    out = np.clip(np.rint(arm * 255.0), 0, 255)
    alpha = out[..., 3:4] / 255.0
    rgba = np.zeros_like(out, dtype=np.uint8)
    nz = alpha[..., 0] > 0
    rgba[..., :3][nz] = np.clip(np.rint(out[..., :3][nz] / alpha[nz]), 0, 255).astype(np.uint8)
    rgba[..., 3] = out[..., 3]
    canvas = Image.new('RGBA', (C, C), (0, 0, 0, 0))
    canvas.paste(Image.fromarray(rgba, 'RGBA'), (bx0, by0))
    canvas.save(IP / 'arm_left_hug_rig.png')
    canvas_r = mirror_rgba(canvas)
    canvas_r.save(IP / 'arm_right_hug_rig.png')

    for side, cv in (('left', canvas), ('right', canvas_r)):
        im = np.array(cv)
        ys, xs = np.where(im[..., 3] > 8)
        sbx0, sby0, sbx1, sby1 = int(xs.min()), int(ys.min()), int(xs.max()) + 1, int(ys.max()) + 1
        swr = int(by0 + wr - sby0)
        wc_rows = []
        for ry in range(max(0, swr - 6), min(sby1 - sby0, swr)):
            nzr = np.where(im[sby0 + ry, :, 3] > 60)[0]
            if len(nzr):
                wc_rows.append((float(nzr.min()) + float(nzr.max())) * 0.5 - sbx0)
        swc = float(np.mean(wc_rows)) if wc_rows else (sbx1 - sbx0) * 0.5
        tx, ty = _canvas_tip(cv)
        meta['arms'][side]['variants']['hug_rig'] = {
            'file': f'arm_{side}_hug_rig.png',
            'extend_src': 80,
            'bbox': [sbx0, sby0, sbx1, sby1],
            'wrist_row': swr,
            'wrist_center': round(swc, 2),
            'tip_src': [round(tx, 2), round(ty, 2)],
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
    build_type_rig_arms()
    build_mouse_rig_arms()
    build_hug_rig_arms()
    build_crossed_arms()
    build_mouth_whistle()
    build_idea_bulb()
    print('Loonbao idle assets built under', IP)


if __name__ == '__main__':
    main()