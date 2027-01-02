"""Third IP: DJ 史太龍 (Shi Tai Long / STALLION) — Phase 1 layered renderer.

Layers (all share the 1373x1717 source canvas, see assets/ips/shitailong/meta.json):
  tail.png  — visible tail behind body, pivots at the tail root
  body.png  — jacket/torso/headphones/arms/hands/DJ deck, with the area under
              the head filled so small nods never expose holes
  head.png  — whole head + horns, ALWAYS drawn topmost (same rule as 龍寶 r47)

Current animation: DJ-01 groove idle prototype (body bounce/sway + head nod/tilt
+ tail swing + platter glow + floating notes).  Arm rigs / expressions / the
other 14 DJ actions remain Phase 2-3 work.

render_shitailong(pet, p, stage='all'|'back'|'front') mirrors render_loonbao:
the renderer owns the whole scene, so the shared Axi/Loonbao keyboard & mouse
are never drawn for this IP.
"""
from __future__ import annotations

import json
import math
import time
from pathlib import Path

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import (QColor, QFont, QLinearGradient, QPainter, QPainterPath,
                           QPen, QPixmap, QRadialGradient)

_ROOT = Path(__file__).resolve().parent
_IP_DIR = _ROOT / "assets" / "ips" / "shitailong"
_CACHE: dict = {}
_MAX_CACHE = 4

# Display footprint: the DJ booth is wider than 龍寶, so it is width-limited.
_HEIGHT_FRAC = 0.80
_WIDTH_FRAC = 0.92
_GROUND_FRAC = 0.962
_CENTER_FRAC = 0.50

# Beat clock used when no shared music beat is active (96 BPM groove).
_GROOVE_HZ = 1.60  # beats per second (96 BPM)

# Prototype groove amplitudes (window px at char height ~300).
_BOB_FRAC = 0.0095          # body dip on the beat
_SWAY_FRAC = 0.0075         # slow side-to-side drift
_HEAD_NOD_FRAC = 0.0115     # head nod travel (down on beat)
_HEAD_TILT_DEG = 1.25
_TAIL_SWING_DEG = 2.4


def _load_meta() -> dict:
    with open(_IP_DIR / "meta.json", encoding="utf-8") as f:
        return json.load(f)


def _assets(window_w: int, window_h: int, content_w: float) -> dict:
    """Return cached scaled layers + layout for the current window size."""
    key = (int(window_w), int(window_h), round(float(content_w), 1))
    hit = _CACHE.get(key)
    if hit is not None:
        return hit
    meta = _load_meta()
    cw_src, ch_src = meta["canvas"]
    bx0, by0, bx1, by1 = meta["content_bbox"]
    cw = bx1 - bx0
    ch = by1 - by0
    scale = min(
        max(1.0, window_h * _HEIGHT_FRAC) / ch,
        max(1.0, content_w * _WIDTH_FRAC) / cw,
    )
    cp_w = max(8, int(round(cw_src * scale)))
    cp_h = max(8, int(round(ch_src * scale)))
    char_cx = content_w * _CENTER_FRAC
    dx = char_cx - (bx0 + bx1) * 0.5 * scale
    ground_y = window_h * _GROUND_FRAC
    dy = ground_y - by1 * scale

    def pm(name):
        rel = meta["layers"][name]
        p = QPixmap(str(_IP_DIR / rel))
        if p.isNull():
            raise FileNotFoundError(str(_IP_DIR / rel))
        return p.scaled(cp_w, cp_h, Qt.IgnoreAspectRatio, Qt.SmoothTransformation)

    st = {
        "meta": meta,
        "scale": scale,
        "dx": dx,
        "dy": dy,
        "char_cx": char_cx,
        "ground_y": ground_y,
        "char_w": cw * scale,
        "char_h": ch * scale,
        "left_x": dx + bx0 * scale,
        "right_x": dx + bx1 * scale,
        "top_y": dy + by0 * scale,
        "bottom_y": dy + by1 * scale,
        "tail_pm": pm("tail"),
        "body_pm": pm("body"),
        "head_pm": pm("head"),
        "tail_pivot": (dx + meta["tail"]["pivot"][0] * scale,
                       dy + meta["tail"]["pivot"][1] * scale),
        "head_pivot": (dx + meta["head"]["pivot"][0] * scale,
                       dy + meta["head"]["pivot"][1] * scale),
        "root_pivot": (dx + (bx0 + bx1) * 0.5 * scale,
                       dy + by1 * scale),
        "glow_centers": [
            (dx + meta["anchors"]["jog_left"][0] * scale,
             dy + meta["anchors"]["jog_left"][1] * scale),
            (dx + meta["anchors"]["jog_right"][0] * scale,
             dy + meta["anchors"]["jog_right"][1] * scale),
        ],
        "glow_r": 190.0 * scale,
    }
    if len(_CACHE) >= _MAX_CACHE:
        _CACHE.pop(next(iter(_CACHE)))
    _CACHE[key] = st
    return st


def groove_pose(now: float, char_h: float = 300.0, char_w: float = 240.0) -> dict:
    """Pure DJ-01 prototype pose (deterministic time -> offsets)."""
    ph = 2.0 * math.pi * _GROOVE_HZ * now
    slow = ph * 0.5
    beat = 0.5 + 0.5 * math.cos(ph)          # 1 on the beat, 0 off-beat
    return {
        "body_dy": float(char_h * _BOB_FRAC * beat),
        "body_dx": float(char_w * _SWAY_FRAC * math.sin(slow)),
        "body_sy": 1.0 - 0.005 * beat,
        "body_sx": 1.0 + 0.004 * beat,
        "head_nod": float(char_h * _HEAD_NOD_FRAC * beat),
        "head_deg": float(_HEAD_TILT_DEG * math.sin(slow + 0.35)
                          + 0.28 * math.sin(ph + 0.6)),
        "tail_deg": float(_TAIL_SWING_DEG * math.sin(slow - 0.8)
                          + 0.7 * math.sin(ph + 0.3)),
        "pulse": beat,
        "ph": ph,
    }


def _apply_root(p: QPainter, st: dict, pose: dict) -> None:
    px, py = st["root_pivot"]
    p.translate(px + pose["body_dx"], py + pose["body_dy"])
    p.scale(pose["body_sx"], pose["body_sy"])
    p.translate(-px, -py)


def _draw_deck_glow(p: QPainter, st: dict, pose: dict) -> None:
    pulse = float(pose["pulse"])
    r0 = st["glow_r"]
    for cx, cy in st["glow_centers"]:
        # Soft cyan rim pulse around each platter (kept subtle: the raster
        # deck art must stay readable, not washed out blue).
        r = r0 * (1.0 + 0.025 * pulse)
        g = QRadialGradient(QPointF(cx, cy), r)
        g.setColorAt(0.0, QColor(90, 235, 255, 0))
        g.setColorAt(0.68, QColor(90, 235, 255, 0))
        g.setColorAt(0.86, QColor(110, 238, 255, int(10 + 16 * pulse)))
        g.setColorAt(1.0, QColor(110, 238, 255, 0))
        p.save()
        p.setPen(Qt.NoPen)
        p.setBrush(g)
        p.drawEllipse(QPointF(cx, cy), r, r * 0.80)
        ring = QColor(150, 245, 255, int(28 + 46 * pulse))
        p.setBrush(Qt.NoBrush)
        p.setPen(QPen(ring, max(1.0, r0 * 0.045)))
        p.drawEllipse(QPointF(cx, cy), r0 * 0.965, r0 * 0.775)
        p.restore()
    # Warm gold sparkle at the mixer center, opposite phase.
    mx = (st["glow_centers"][0][0] + st["glow_centers"][1][0]) * 0.5
    my = (st["glow_centers"][0][1] + st["glow_centers"][1][1]) * 0.5 - 6.0
    gr = QRadialGradient(QPointF(mx, my), max(8.0, r0 * 0.42))
    a = int(8 + 22 * (1.0 - pulse))
    gr.setColorAt(0.0, QColor(255, 218, 96, a))
    gr.setColorAt(1.0, QColor(255, 218, 96, 0))
    p.save()
    p.setPen(Qt.NoPen)
    p.setBrush(gr)
    p.drawEllipse(QPointF(mx, my), r0 * 0.42, r0 * 0.24)
    p.restore()


def _note_path(size: float, double: bool) -> QPainterPath:
    """Hand-drawn eighth note (or beamed pair), origin = left note head."""
    s = float(size)

    def head(cx: float) -> QPainterPath:
        h = QPainterPath()
        h.addEllipse(QPointF(cx, 0.0), 0.27 * s, 0.185 * s)
        return h

    if not double:
        stem = QPainterPath()
        stem.addRect(QRectF(0.22 * s, -1.82 * s, 0.10 * s, 1.76 * s))
        flag = QPainterPath()
        flag.moveTo(0.22 * s, -1.82 * s)
        flag.cubicTo(0.56 * s, -1.70 * s, 0.92 * s, -1.50 * s, 0.78 * s, -0.98 * s)
        flag.cubicTo(0.76 * s, -1.28 * s, 0.56 * s, -1.44 * s, 0.22 * s, -1.40 * s)
        flag.closeSubpath()
        return head(0.0).united(stem).united(flag)
    stem1 = QPainterPath()
    stem1.addRect(QRectF(0.22 * s, -1.82 * s, 0.10 * s, 1.76 * s))
    stem2 = QPainterPath()
    stem2.addRect(QRectF(0.96 * s, -1.90 * s, 0.10 * s, 1.76 * s))
    beam = QPainterPath()
    beam.moveTo(0.22 * s, -1.84 * s)
    beam.lineTo(1.06 * s, -1.92 * s)
    beam.lineTo(1.06 * s, -1.68 * s)
    beam.lineTo(0.22 * s, -1.60 * s)
    beam.closeSubpath()
    return head(0.0).united(head(0.95 * s)).united(stem1).united(stem2).united(beam)


def _draw_notes(p: QPainter, st: dict, now: float) -> None:
    """Three lazy floating music notes (gold / violet / cyan) around the head."""
    ch = st["char_h"]
    cw = st["char_w"]
    specs = [
        # side, double, period, phase, rise frac, drift frac, colour, swing
        (1.0, False, 2.6, 0.22, 0.30, 0.10, QColor(255, 208, 74), 14.0),
        (1.0, True, 3.1, 0.70, 0.24, 0.13, QColor(206, 150, 255), -10.0),
        (-1.0, False, 2.9, 0.46, 0.25, 0.08, QColor(126, 232, 255), -12.0),
    ]
    for side, double, period, phase, rise, drift, col, swing in specs:
        u = ((now / period) + phase) % 1.0
        env = math.sin(math.pi * u)
        alpha = env ** 0.8
        if alpha <= 0.03:
            continue
        size = ch * 0.078
        x = st["char_cx"] + side * cw * (0.355 + drift * u * 0.55 + 0.012 * math.sin(u * 5.0))
        y = st["top_y"] + ch * (0.40 - rise * u) + 4.0 * math.sin(u * 4.2 + phase * 6.0)
        path = _note_path(size, double)
        p.save()
        p.translate(x, y)
        p.rotate(swing + 6.0 * math.sin(u * 5.0 + phase * 4.0))
        p.setPen(QPen(QColor(34, 20, 48, int(225 * alpha)), max(1.5, ch * 0.0085)))
        c = QColor(col)
        c.setAlphaF(0.94 * alpha)
        p.setBrush(c)
        p.drawPath(path)
        p.restore()


def render_shitailong(pet, p: QPainter, stage: str = "all"):
    """Draw DJ 史太龍 onto the pet window (owns the full scene)."""
    if stage == "front":
        return
    w, h = pet.width(), pet.height()
    if w <= 8 or h <= 8:
        return
    content_w = float(pet._content_width()) if hasattr(pet, "_content_width") else float(w)
    if content_w <= 8:
        content_w = float(w)
    try:
        st = _assets(w, h, content_w)
    except Exception:
        return

    force_t = getattr(pet, "_shitailong_force_now", None)
    now = float(force_t) if force_t is not None else time.monotonic()
    pose = groove_pose(now, st["char_h"], st["char_w"])

    p.save()
    p.setRenderHint(QPainter.Antialiasing, True)
    p.setRenderHint(QPainter.SmoothPixmapTransform, True)

    # ---- tail + body (fixed DJ booth base, gentle groove bounce) ----------
    p.save()
    _apply_root(p, st, pose)
    tx, ty = st["tail_pivot"]
    p.save()
    p.translate(tx, ty)
    p.rotate(pose["tail_deg"])
    p.translate(-tx, -ty)
    p.drawPixmap(QPointF(st["dx"], st["dy"]), st["tail_pm"])
    p.restore()
    p.drawPixmap(QPointF(st["dx"], st["dy"]), st["body_pm"])
    _draw_deck_glow(p, st, pose)
    p.restore()

    # ---- head = single topmost layer (never under arms / props) -----------
    p.save()
    _apply_root(p, st, pose)
    hx, hy = st["head_pivot"]
    p.translate(hx, hy + pose["head_nod"])
    p.rotate(pose["head_deg"])
    p.translate(-hx, -hy)
    p.drawPixmap(QPointF(st["dx"], st["dy"]), st["head_pm"])
    p.restore()

    _draw_notes(p, st, now)

    p.restore()

    if stage == "all":
        pose_del = getattr(pet, "_delete_pose", None)
        if pose_del is not None:
            try:
                import delete_visual
                delete_visual.draw(p, pose_del, content_w, h)
            except Exception:
                pass
