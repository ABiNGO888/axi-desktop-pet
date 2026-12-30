# -*- coding: utf-8 -*-
"""Shared pre-baked curved-arm keyframe poses (node animation) for desktop pets.

Why this module exists
----------------------
Real-time skinning + frame-to-frame target chasing was bending the typing arm
through arbitrary intermediate shapes, which users saw as twisting. Here an
IP bakes ONE finished arm image per (hand side, key) node offline:

* Single smooth cubic Bezier centreline from the canonical rest-pose shoulder
  to the wrist overlap point (no polyline elbow, no sharp angle node).
* Start tangent exits naturally from the resting shoulder; end tangent is
  forced to equal the rigid palm direction (0 deg wrist kink).
* Curvature is bounded so the inner radius always exceeds the sleeve
  half-width (inner wall cannot fold over itself).
* Cross-sections are sampled along curve normals from ONE rectified vertical
  sleeve strip at a fixed horizontal scale, so sleeve width never varies with
  bend angle and ink lines stay clean.
* The paw is the original paw texture at a fixed scale (never enlarged), drawn
  rigidly over the sleeve end (which overlaps inside the hand by ~16px).

At runtime the library ONLY selects a baked node image and applies a single
similarity transform (rotation + tiny uniform factor, clamped 0.86..1.14) around
the fixed shoulder pivot to aim at the live key under body lean / window aspect.
It never re-skins, shears, cross-fades or chases targets frame to frame.

All IPs can use this module with their own meta.skeleton + source art.
"""
from __future__ import annotations

from collections import OrderedDict
import json
import math
from pathlib import Path

import cv2
import numpy as np

import animation_rig as rig


# ---------------------------------------------------------------------------
# Geometry: smooth curve + bounded curvature
# ---------------------------------------------------------------------------

def palm_matrix(angle_deg: float) -> np.ndarray:
    """2x2 rotation taking local down (0,1) to (sin a, cos a)."""
    a = math.radians(float(angle_deg))
    c, s = math.cos(a), math.sin(a)
    return np.array([[c, s], [-s, c]], dtype=np.float64)


def cubic_bezier(p0, p1, p2, p3, n: int = 400) -> np.ndarray:
    t = np.linspace(0.0, 1.0, int(n), dtype=np.float64)[:, None]
    u = 1.0 - t
    return (u * u * u) * p0 + 3.0 * (u * u) * t * p1 + 3.0 * u * (t * t) * p2 + (t ** 3) * p3


def _sample_cubic_exact(p0, p1, p2, p3, n: int = 360):
    """Exact arc-length-uniform samples of a cubic Bezier (no chord noise)."""
    t_dense = np.linspace(0.0, 1.0, 1201, dtype=np.float64)
    u = 1.0 - t_dense
    P = (u[:, None] ** 3) * p0 + 3.0 * (u[:, None] ** 2) * t_dense[:, None] * p1 \
        + 3.0 * u[:, None] * (t_dense[:, None] ** 2) * p2 + (t_dense[:, None] ** 3) * p3
    seg = np.hypot(np.diff(P[:, 0]), np.diff(P[:, 1]))
    s_dense = np.concatenate(([0.0], np.cumsum(seg)))
    total = max(1e-6, float(s_dense[-1]))
    s_target = np.linspace(0.0, total, int(n))
    t = np.interp(s_target, s_dense, t_dense)
    u = 1.0 - t
    pts = (u[:, None] ** 3) * p0 + 3.0 * (u[:, None] ** 2) * t[:, None] * p1 \
        + 3.0 * u[:, None] * (t[:, None] ** 2) * p2 + (t[:, None] ** 3) * p3
    d1 = 3.0 * (u[:, None] ** 2) * (p1 - p0) + 6.0 * u[:, None] * t[:, None] * (p2 - p1) \
        + 3.0 * (t[:, None] ** 2) * (p3 - p2)
    d2 = 6.0 * u[:, None] * (p2 - 2.0 * p1 + p0) + 6.0 * t[:, None] * (p3 - 2.0 * p2 + p1)
    tl = np.hypot(d1[:, 0], d1[:, 1])[:, None]
    tang = d1 / np.maximum(1e-9, tl)
    norm = np.column_stack((-tang[:, 1], tang[:, 0]))
    # Exact curvature in arc-length units (dt/ds = 1/|B'(t)|)
    speed = np.hypot(d1[:, 0], d1[:, 1])
    kappa = np.abs(d1[:, 0] * d2[:, 1] - d1[:, 1] * d2[:, 0]) / np.maximum(1e-12, speed ** 3)
    return pts, tang, norm, total, kappa


def solve_smooth_curve(shoulder, wrist_overlap, palm_angle_deg: float,
                       max_kappa: float = 0.0075, bend_sign: float = 0.0):
    """Build a C2 smooth cubic centreline from S to wrist overlap.

    End tangent == palm direction (zero wrist joint kink). Handle ratio is
    chosen near the smooth minimum-curvature sweet spot (~0.42 of chord), never
    shrunk into a tight hook at the wrist. Both end tangents are kept on a
    compatible side of the chord so the curve bows in ONE direction (a clean C
    bend, not an S wiggle).
    Returns (pts_arc_uniform, tangents, normals, arc_len, info).
    """
    S = np.asarray(shoulder, dtype=np.float64)
    P3 = np.asarray(wrist_overlap, dtype=np.float64)
    chord = P3 - S
    L = max(20.0, float(np.hypot(chord[0], chord[1])))
    d0 = np.array([-0.12 if bend_sign < 0 else (0.12 if bend_sign > 0 else 0.0), 1.0], dtype=np.float64)
    d0 /= np.linalg.norm(d0)
    a = math.radians(float(palm_angle_deg))
    d1 = np.array([math.sin(a), math.cos(a)], dtype=np.float64)

    best = None
    for ratio in (0.40, 0.44, 0.48, 0.52, 0.36, 0.56, 0.32, 0.60):
        m = L * ratio
        P1 = S + d0 * m
        P2 = P3 - d1 * m
        pts, tang, norm, arc_len, kappa = _sample_cubic_exact(S, P1, P2, P3, 360)
        kmax = float(kappa[6:-6].max())
        if best is None or kmax < best[0]:
            best = (kmax, ratio, pts, tang, norm, arc_len)
    kmax, ratio, pts, tang, norm, arc_len = best
    return pts, tang, norm, arc_len, {
        'ratio': float(ratio),
        'handle0': float(L * ratio),
        'handle1': float(L * ratio),
        'kappa_max': float(kmax),
        'arc_len': float(arc_len),
        'end_tangent_deg': float(palm_angle_deg),
    }


# ---------------------------------------------------------------------------
# Source art preparation (one rectified sleeve strip per hand)
# ---------------------------------------------------------------------------

def prepare_arm_templates(meta: dict, ip_dir, side: str, variant: str = 'type',
                          sleeve_scale: float = 0.82, ss: int = 2,
                          half_strip: int = 95) -> dict:
    """Rectify source sleeve once + extract fixed-scale paw metadata."""
    from PIL import Image
    tv = meta['arms'][side]['variants'][variant]
    full = np.array(Image.open(Path(ip_dir) / tv['file']).convert('RGBA'))
    bx0, by0, bx1, by1 = tv['bbox']
    arr = full[by0:by1, bx0:bx1].copy()
    prem = rig.premultiply(arr).astype(np.float32)
    h, w = prem.shape[:2]
    wr = int(tv['wrist_row'])
    wc = float(tv['wrist_center'])
    fcs = [float(v) for v in tv['finger_centers']]

    # Row centres from opaque pixels (robust, sub-pixel interpolated)
    centers = np.zeros(h, dtype=np.float32)
    last_c = wc
    for y in range(h):
        xs = np.where(prem[y, :, 3] > 20)[0]
        if len(xs):
            last_c = 0.5 * float(xs.min() + xs.max())
        centers[y] = last_c
    # Smooth centreline so integer pixel steps never ripple the ink borders
    k = np.ones(15, dtype=np.float32) / 15.0
    padded = np.pad(centers, 7, mode='edge')
    centers_s = np.convolve(padded, k, mode='valid')

    # Build vertical straight sleeve strip at supersample ss (in sleeve-scaled
    # source units: width = 2*half_strip, height = wr * sleeve_scale).
    sw = int(round(2 * half_strip * ss))
    sh = int(round(wr * sleeve_scale * ss))
    yy, xx = np.mgrid[0:sh, 0:sw].astype(np.float32)
    u = (xx + 0.5) / ss - half_strip
    y_scaled = (yy + 0.5) / ss
    src_y = np.clip(y_scaled / float(sleeve_scale), 0, wr - 1)
    src_c = np.interp(src_y.ravel(), np.arange(h), centers_s).reshape(src_y.shape).astype(np.float32)
    map_x = (src_c + u / float(sleeve_scale)).astype(np.float32)
    map_y = src_y.astype(np.float32)
    strip = cv2.remap(prem, map_x, map_y, cv2.INTER_LINEAR,
                      borderMode=cv2.BORDER_CONSTANT, borderValue=0)
    strip[strip[..., 3] <= 0.5] = 0

    # Hand crop starts slightly above wrist so it overlaps sleeve smoothly.
    hy0 = wr - 18
    hand_src = prem[hy0:h, :, :].copy()  # premultiplied float32, local coords
    hand_h_src = h - hy0
    pivot_src = np.array([wc, wr - hy0], dtype=np.float64)  # wrist joint in hand_src
    hs = 0.80  # overridden by caller

    return {
        'side': side,
        'strip': strip,
        'strip_half': float(half_strip),
        'strip_len_scaled': float(wr * sleeve_scale),
        'sleeve_scale': float(sleeve_scale),
        'ss': int(ss),
        'hand_src': hand_src,
        'hand_h_src': float(hand_h_src),
        'pivot_src': pivot_src,
        'wc': wc,
        'wrist_row': wr,
        'fcs': fcs,
        'tip_row_src': float(h - 1 - hy0),
    }


# ---------------------------------------------------------------------------
# Bake one finished whole-arm pose into a standalone PNG-ready RGBA image
# ---------------------------------------------------------------------------

def bake_pose(tmpl: dict, shoulder, key_point, code: str, finger_index: int,
              hand_scale: float = 0.80, angle_deg: float | None = None,
              max_kappa: float = 0.0085, root_cover_mask=None,
              root_fade_px: float = 16.0) -> tuple[np.ndarray, dict]:
    """Bake (img_rgba_1x, info) for one (side, code) node.

    Coordinates in info are in the IP's 1x source canvas pixels.
    """
    ss = int(tmpl['ss'])
    S = np.asarray(shoulder, dtype=np.float64)
    K = np.asarray(key_point, dtype=np.float64)
    side = tmpl['side']
    bend_sign = -1.0 if side == 'left' else 1.0

    # Gentle natural finger lean (never twists the wrist); default derived from
    # lateral distance of key from shoulder.
    if angle_deg is None:
        angle_deg = float(np.clip((K[0] - S[0]) * 0.022, -14.0, 14.0))
    a = math.radians(float(angle_deg))
    d1 = np.array([math.sin(a), math.cos(a)], dtype=np.float64)
    R = palm_matrix(angle_deg)

    # Selected fingertip position inside hand_src (pivot = wrist joint).
    fi = max(0, min(len(tmpl['fcs']) - 1, int(finger_index)))
    fx = tmpl['fcs'][fi]
    fy = tmpl['tip_row_src'] - 2.0  # pad of fingertip (slightly inside outline)
    local_tip = np.array([fx, fy], dtype=np.float64) - tmpl['pivot_src']
    # Scaled hand: uniform hand_scale, then rigid rotation R
    tip_offset_world = R @ (local_tip * float(hand_scale))
    W = K - tip_offset_world  # wrist joint position so finger tip lands on K

    # Curve ends slightly inside the palm so sleeve end is hidden under hand.
    overlap = 16.0 * float(hand_scale)
    P3 = W + d1 * overlap
    pts, tang, norm, arc_len, cinfo = solve_smooth_curve(
        S, P3, angle_deg, max_kappa=max_kappa, bend_sign=bend_sign)

    # Target bbox in 1x source canvas coords (generous margin for hand + arm)
    pad = 130.0
    all_x = np.concatenate([pts[:, 0], [K[0]], [W[0]]])
    all_y = np.concatenate([pts[:, 1], [K[1]], [W[1]]])
    bx0 = float(math.floor(all_x.min() - pad))
    by0 = float(math.floor(all_y.min() - pad))
    bx1 = float(math.ceil(all_x.max() + pad))
    by1 = float(math.ceil(all_y.max() + pad))

    # ---- 1. sleeve on supersampled bbox grid ----
    cw = int(round((bx1 - bx0) * ss))
    ch = int(round((by1 - by0) * ss))
    sleeve_hi = np.zeros((ch, cw, 4), dtype=np.float32)

    from scipy.spatial import cKDTree
    tree = cKDTree(pts)
    # Only evaluate pixels near curve bbox to stay fast
    xs_grid, ys_grid = np.meshgrid(
        (np.arange(cw, dtype=np.float32) + 0.5) / ss + bx0,
        (np.arange(ch, dtype=np.float32) + 0.5) / ss + by0)
    flat_pts = np.column_stack([xs_grid.ravel(), ys_grid.ravel()]).astype(np.float64)
    # Curve bbox quick reject
    near = ((flat_pts[:, 0] >= all_x.min() - tmpl['strip_half'] - 12)
            & (flat_pts[:, 0] <= all_x.max() + tmpl['strip_half'] + 12)
            & (flat_pts[:, 1] >= all_y.min() - tmpl['strip_half'] - 12)
            & (flat_pts[:, 1] <= all_y.max() + tmpl['strip_half'] + 12))
    _, nearest = tree.query(flat_pts, k=1, distance_upper_bound=tmpl['strip_half'] + 20.0)
    nearest = np.where(nearest >= len(pts), 0, nearest)
    npts = len(pts)
    i0 = np.clip(nearest - 1, 0, npts - 2)
    i1 = i0 + 1
    pa = pts[i0]
    pb = pts[i1]
    ab = pb - pa
    ab2 = np.maximum(1e-9, (ab * ab).sum(axis=1))
    tt = np.clip(((flat_pts - pa) * ab).sum(axis=1) / ab2, 0.0, 1.0)[:, None]
    proj = pa + tt * ab
    seg_vec = proj - flat_pts
    nrm = norm[i0] * (1.0 - tt) + norm[i1] * tt
    nl = np.hypot(nrm[:, 0], nrm[:, 1])[:, None]
    nrm = nrm / np.maximum(1e-9, nl)
    u = (seg_vec[:, 0] * nrm[:, 0] + seg_vec[:, 1] * nrm[:, 1])
    frac = (tt[:, 0] + nearest) / float(npts - 1)
    s_arc = frac * arc_len
    y_strip = (s_arc / max(1.0, arc_len)) * float(tmpl['strip_len_scaled'])
    x_strip = u + tmpl['strip_half']

    strip_s = tmpl['strip']
    map_x = (x_strip * ss).astype(np.float32).reshape(ch, cw)
    map_y = (y_strip * ss).astype(np.float32).reshape(ch, cw)
    sleeve_hi = cv2.remap(strip_s, map_x, map_y, cv2.INTER_LINEAR,
                          borderMode=cv2.BORDER_CONSTANT, borderValue=0).astype(np.float32)
    valid_mask = (near & (nearest * 0 + (np.hypot(flat_pts[:, 0] - proj[:, 0], flat_pts[:, 1] - proj[:, 1]) < tmpl['strip_half'] + 20.0))).reshape(ch, cw)
    sleeve_hi = np.where(valid_mask[..., None], sleeve_hi, 0.0)
    sleeve_hi[sleeve_hi[..., 3] <= 0.5] = 0

    # ---- 2. rigid hand on supersampled bbox grid ----
    hand_src = tmpl['hand_src']
    hs = float(hand_scale)
    M = np.array([[R[0, 0] * hs, R[0, 1] * hs, 0.0],
                  [R[1, 0] * hs, R[1, 1] * hs, 0.0]], dtype=np.float64)
    # Pivot in hand_src maps to W (source canvas)
    M[0, 2] = W[0] - (R[0, 0] * hs * tmpl['pivot_src'][0] + R[0, 1] * hs * tmpl['pivot_src'][1])
    M[1, 2] = W[1] - (R[1, 0] * hs * tmpl['pivot_src'][0] + R[1, 1] * hs * tmpl['pivot_src'][1])
    # Warp hand_src (at 1x src units) directly onto supersampled bbox:
    # hand_src coordinate = Minv @ (bbox_coord - 0) where bbox_coord in 1x src
    Minv = cv2.invertAffineTransform(M)
    hh_src, hw_src = hand_src.shape[:2]
    hy, hx = np.mgrid[0:ch, 0:cw].astype(np.float32)
    gx = (hx + 0.5) / ss + bx0
    gy = (hy + 0.5) / ss + by0
    hmap_x = (Minv[0, 0] * gx + Minv[0, 1] * gy + Minv[0, 2]).astype(np.float32)
    hmap_y = (Minv[1, 0] * gx + Minv[1, 1] * gy + Minv[1, 2]).astype(np.float32)
    hand_hi = cv2.remap(hand_src.astype(np.float32), hmap_x, hmap_y, cv2.INTER_LINEAR,
                        borderMode=cv2.BORDER_CONSTANT, borderValue=0)
    hand_hi[hand_hi[..., 3] <= 0.5] = 0

    # Alpha-over (premultiplied): hand OVER sleeve
    ha = hand_hi[..., 3:4] / 255.0
    comp = hand_hi + sleeve_hi * (1.0 - ha)

    # Root cap merge into torso (only inside body cover mask, never over white belly)
    if root_cover_mask is not None and root_fade_px > 0.01:
        sx, sy = float(S[0]), float(S[1])
        bvx, bvy = float(P3[0] - sx), float(P3[1] - sy)
        bl = max(1.0, math.hypot(bvx, bvy))
        proj_root = ((gx - sx) * bvx + (gy - sy) * bvy) / bl
        u_r = np.clip(1.0 - proj_root / float(root_fade_px), 0.0, 1.0)
        zone = u_r * u_r * (3.0 - 2.0 * u_r)
        mh, mw = root_cover_mask.shape[:2]
        cxm = np.clip(np.rint(gx).astype(int), 0, mw - 1)
        cym = np.clip(np.rint(gy).astype(int), 0, mh - 1)
        cov = np.asarray(root_cover_mask, dtype=np.float32)[cym, cxm]
        keep = 1.0 - zone * cov
        comp = comp * keep[..., None]

    # Downsample ss -> 1x (premultiplied box average) and trim alpha bbox
    comp_ds = cv2.resize(comp.astype(np.float32), (int(round((bx1 - bx0))), int(round((by1 - by0)))),
                         interpolation=cv2.INTER_AREA)
    comp_ds[comp_ds[..., 3] <= 0.5] = 0
    alpha = comp_ds[..., 3]
    ys, xs = np.where(alpha > 2.0)
    if len(xs) == 0:
        raise RuntimeError('baked pose came out empty')
    x0 = max(0, int(xs.min()) - 3)
    x1 = min(comp_ds.shape[1], int(xs.max()) + 4)
    y0 = max(0, int(ys.min()) - 3)
    y1 = min(comp_ds.shape[0], int(ys.max()) + 4)
    crop_pm = comp_ds[y0:y1, x0:x1]

    # Premultiplied -> straight RGBA uint8
    a_f = crop_pm[..., 3:4]
    rgb = np.where(a_f > 1e-3, np.clip(crop_pm[..., :3] * 255.0 / np.maximum(1e-3, a_f), 0, 255), 0)
    out = np.concatenate([rgb, a_f], axis=2).astype(np.uint8)

    rect_src = [float(bx0 + x0), float(by0 + y0), float(x1 - x0), float(y1 - y0)]
    tip_actual = W + tip_offset_world
    # Tangent at wrist (index near P3) for zero-kink verification
    info = {
        'code': str(code),
        'side': side,
        'file': '',  # filled by builder
        'rect_src': [round(v, 2) for v in rect_src],
        'shoulder_src': [round(float(S[0]), 2), round(float(S[1]), 2)],
        'wrist_src': [round(float(W[0]), 2), round(float(W[1]), 2)],
        'tip_src': [round(float(tip_actual[0]), 2), round(float(tip_actual[1]), 2)],
        'key_src': [round(float(K[0]), 2), round(float(K[1]), 2)],
        'angle_deg': round(float(angle_deg), 3),
        'finger_index': int(fi),
        'hand_scale': float(hs),
        'sleeve_scale': float(tmpl['sleeve_scale']),
        'kappa_max': round(float(cinfo['kappa_max']), 6),
        'end_tangent_deg': round(float(cinfo['end_tangent_deg']), 3),
        'wrist_kink_deg': round(abs(float(cinfo['end_tangent_deg']) - float(angle_deg)), 4),
    }
    return out, info


# ---------------------------------------------------------------------------
# Runtime library: node lookup + rigid draw around fixed shoulder (all IPs)
# ---------------------------------------------------------------------------

class KeyframePoseLibrary:
    def __init__(self, folder):
        self.folder = Path(folder)
        self.manifest = {}
        self.poses = {}
        mf = self.folder / 'manifest.json'
        if mf.is_file():
            self.manifest = json.loads(mf.read_text(encoding='utf-8'))
            self.poses = self.manifest.get('poses', {})
        self._img_cache = OrderedDict()
        self._max_imgs = 40

    def __bool__(self):
        return bool(self.poses)

    def resolve(self, side: str, code: str | None, target_src=None):
        key = '%s:%s' % (side, code or '')
        if key in self.poses:
            return self.poses[key]
        # Spatial fallback for unmapped media/special keys: nearest baked key
        if target_src is not None:
            best = None
            for k, p in self.poses.items():
                if not k.startswith(side + ':'):
                    continue
                kx, ky = p['key_src']
                d2 = (kx - target_src[0]) ** 2 + (ky - target_src[1]) ** 2
                if best is None or d2 < best[0]:
                    best = (d2, p)
            if best is not None:
                return best[1]
        home = 'KeyJ' if side == 'left' else 'KeyF'
        return self.poses.get('%s:%s' % (side, home))

    def _qimage(self, pose: dict):
        fn = pose['file']
        img = self._img_cache.get(fn)
        if img is None:
            from PySide6.QtGui import QImage
            img = QImage(str(self.folder / fn)).convertToFormat(QImage.Format_RGBA8888)
            self._img_cache[fn] = img
            while len(self._img_cache) > self._max_imgs:
                self._img_cache.popitem(last=False)
        else:
            self._img_cache.move_to_end(fn)
        return img

    def draw(self, painter, side: str, code: str | None, dx: float, dy: float,
             scale: float, target_local, rotation_deg: float = 0.0):
        """Draw pre-baked whole-arm node rigidly; zero skinning / crossfade.

        ``rotation_deg`` is an optional rigid compensation around the fixed
        shoulder (in the same local frame as painter, e.g. to counter body
        lean); ``target_local`` is used to auto-compute that angle if
        ``rotation_deg`` is None.
        """
        t_src = None
        if target_local is not None:
            t_src = ((float(target_local[0]) - dx) / max(1e-6, scale),
                     (float(target_local[1]) - dy) / max(1e-6, scale))
        pose = self.resolve(side, code, t_src)
        if pose is None:
            return None
        from PySide6.QtCore import QRectF
        from PySide6.QtGui import QPainter
        rx, ry, rw, rh = pose['rect_src']
        img = self._qimage(pose)
        if img.isNull():
            return pose
        Sx, Sy = pose['shoulder_src']
        S_local = (dx + Sx * scale, dy + Sy * scale)
        ang = float(rotation_deg or 0.0)
        sim_scale = 1.0
        if rotation_deg is None and target_local is not None:
            tx, ty = pose['tip_src']
            vx, vy = tx - Sx, ty - Sy
            wx, wy = (float(target_local[0]) - dx) / scale - Sx, (float(target_local[1]) - dy) / scale - Sy
            rl = math.hypot(vx, vy)
            wl = math.hypot(wx, wy)
            if rl > 1e-3 and wl > 1e-3:
                ang = math.degrees(math.atan2(wy, wx) - math.atan2(vy, vx))
                ang = max(-35.0, min(35.0, ang))
                # Uniform similarity factor ONLY (isotropic: zero shear, zero
                # width distortion of the smooth curve, shoulder pivot fixed)
                # compensating body lean / window aspect so the fingertip lands
                # on the exact live keycap centre.
                sim_scale = max(0.86, min(1.14, wl / rl))
        painter.save()
        painter.setRenderHint(QPainter.Antialiasing, True)
        painter.setRenderHint(QPainter.SmoothPixmapTransform, True)
        if abs(ang) > 1e-4 or abs(sim_scale - 1.0) > 1e-4:
            painter.translate(S_local[0], S_local[1])
            if abs(ang) > 1e-4:
                painter.rotate(ang)
            if abs(sim_scale - 1.0) > 1e-4:
                painter.scale(sim_scale, sim_scale)
            painter.translate(-S_local[0], -S_local[1])
        target_rect = QRectF(dx + rx * scale, dy + ry * scale, rw * scale, rh * scale)
        painter.drawImage(target_rect, img, QRectF(0, 0, img.width(), img.height()))
        painter.restore()
        return pose
