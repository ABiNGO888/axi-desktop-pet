"""Second IP: 龍寶 (Loon Bao) — fully layered renderer for the Axi desktop pet.

Layers (all share the original 1536x1536 canvas, see assets/ips/loonbao/meta.json):
  tail.png (behind body, random small gentle sway around a hidden root pivot)
  body.png (body with baked eyes)
  eye_base_* / iris_* / eyelid_*  — eyes follow the real cursor; single yellow
      upper eyelid closes top -> bottom with a dark lash line (not Axi's two lids)
  arm_left/right.png — continuous shoulder/elbow/wrist texture skinning following
      the same key targets as Axi's typing rig (pet._type_targets / hand_press)

render_loonbao(pet, p, stage='all'|'back'|'front') supports the shift-change stage
split so the window can keep keyboard & mouse fixed while characters slide.
"""
from __future__ import annotations

import json
import math
import random
import time
from pathlib import Path

import cv2
import numpy as np
from PIL import Image
from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import (QBrush, QColor, QCursor, QFont, QFontMetrics, QImage,
                           QPainter, QPainterPath, QPen, QPixmap)

import animation_rig as rig
import delete_visual
import loonbao_expression as lbe

_ROOT = Path(__file__).resolve().parent
_IP_DIR = _ROOT / 'assets' / 'ips' / 'loonbao'
_CACHE: dict = {}
_MAX_CACHE = 4

# Visual tuning: match the *displayed* size of Axi (drawn at person_scale 0.6
# inside a 255x386 logical window), so switching IPs keeps the same footprint.
_HEIGHT_FRAC = 0.515
_WIDTH_FRAC = 0.62
# Character sits slightly higher than Axi's leg line: the shared keyboard top
# only kisses the bottom edge of Loonbao's crossed feet (was 0.92, which hid them).
_GROUND_FRAC = 0.888
_CENTER_FRAC = 0.452  # sit slightly left of keyboard centre so the short arm can reach the mouse
_IDLE_SWAY_DEG = 1.0
_RIG_N = 24
_RIG_PALM_N = 8

# Mouse-reach bone animation (keyframes in seconds, weight 0=upright, 1=leaning
# and touching the mouse). The ground pivot (butt) never moves; only a spine
# shear leans the upper body toward the mouse side.
# Skeletal lean: hips/legs below HIPS_FIXED stay planted on the floor; the
# torso deforms between HIPS_FIXED and UPPER_RIGID; everything above
# UPPER_RIGID (head, neck, shoulders) rotates as a rigid undeformed block.
_WAIST_SRC_Y = 1125.0
_UPPER_RIGID_SRC_Y = 1000.0
_HIPS_FIXED_SRC_Y = 1190.0
_MOUSE_LEAN_DEG = 12.0  # slight lean left around the waist, butt planted
_MOUSE_WRIST_BEND_DEG = 0.0  # keep fingertips level across the mouse buttons (no diagonal twist)
_MOUSE_ENTER_KEYS = ((0.0, 0.0), (0.10, -0.06), (0.34, 1.06), (0.46, 1.0))
_MOUSE_EXIT_KEYS = ((0.0, 1.0), (0.16, 0.98), (0.46, 0.0))

# Sleep timeline (seconds since dozing starts): slow half-lid, 1.5s hold,
# then full close, head tilt + Zzz + drool.
_SLEEP_HALF_DUR = 1.25
_SLEEP_HOLD_END = 2.75
_SLEEP_CLOSE_DUR = 0.45
_SLEEP_TILT_DEG = 4.2


def _load_meta():
    with open(_IP_DIR / 'meta.json', encoding='utf-8') as f:
        return json.load(f)


def _qimage_from_premult(arr: np.ndarray) -> QImage:
    arr = np.ascontiguousarray(arr, dtype=np.uint8)
    h, w = arr.shape[:2]
    return QImage(arr.data, w, h, arr.strides[0],
                  QImage.Format_RGBA8888_Premultiplied).copy()


def _build_arm_texture(meta: dict, side: str) -> dict:
    """Load one arm layer, crop to its alpha bbox, premultiply for skinning."""
    info = meta['arms'][side]
    x0, y0, x1, y1 = info['bbox']
    rel = meta['layers']['arm_' + side]
    arr = np.array(Image.open(_IP_DIR / rel).convert('RGBA'))[y0:y1, x0:x1].copy()
    src = rig.premultiply(arr)
    centers = rig.row_centers(src)
    h = src.shape[0]
    wr = int(info.get('wrist_row', int(round(h * 0.78))))
    rows = np.concatenate((np.linspace(0, wr, _RIG_N + 1),
                           np.linspace(wr, h - 1, _RIG_PALM_N + 1)[1:]))
    return {
        'src': src,
        'centers': centers,
        'h': h,
        'w': src.shape[1],
        'wrist_row': wr,
        'hand_len_src': float(info.get('hand_len_src', h - 1 - wr)),
        'rows': rows,
        'shoulder_src': info['shoulder'],
        'rest_tip_src': info['rest_tip'],
        'hand': info.get('hand'),
    }


def _assets(window_w: int, window_h: int, content_w: float) -> dict:
    """Return cached scaled layers and layout for the current window size."""
    key = (int(window_w), int(window_h), round(float(content_w), 1))
    hit = _CACHE.get(key)
    if hit is not None:
        return hit
    meta = _load_meta()
    canvas = meta['canvas'][0]
    bx0, by0, bx1, by1 = meta['content_bbox']
    cw = bx1 - bx0
    ch = by1 - by0
    center_x = (bx0 + bx1) * 0.5
    ground_src = float(by1)
    scale = min(
        max(1.0, window_h * _HEIGHT_FRAC) / ch,
        max(1.0, content_w * _WIDTH_FRAC) / cw,
    )
    cp = max(8, int(round(canvas * scale)))
    char_cx = content_w * _CENTER_FRAC
    dx = char_cx - center_x * scale
    dy = window_h * _GROUND_FRAC - ground_src * scale

    def full_pm(name):
        rel = meta['layers'][name]
        pm = QPixmap(str(_IP_DIR / rel))
        if pm.isNull():
            raise FileNotFoundError(str(_IP_DIR / rel))
        return pm.scaled(cp, cp, Qt.IgnoreAspectRatio, Qt.SmoothTransformation)

    def raw_pm(name):
        pm = QPixmap(str(_IP_DIR / meta['layers'][name]))
        if pm.isNull():
            raise FileNotFoundError(str(_IP_DIR / meta['layers'][name]))
        return pm

    eye_pms = {}
    for side in ('left', 'right'):
        eye_pms[side] = {
            'base': raw_pm('eye_base_' + side),
            'iris': raw_pm('iris_' + side),
            'lid': raw_pm('eyelid_' + side),
        }
    anchors = meta['anchors']
    tail_pivot_src = meta['tail']['pivot']
    eye_meta = meta['eyes']
    ex_list = [(eye_meta[s]['opening_bbox'][0] + eye_meta[s]['opening_bbox'][2]) * 0.5
               for s in ('left', 'right')]
    ey_list = [(eye_meta[s]['opening_bbox'][1] + eye_meta[s]['opening_bbox'][3]) * 0.5
               for s in ('left', 'right')]

    st = {
        'meta': meta,
        'scale': scale,
        'cp': cp,
        'dx': dx,
        'dy': dy,
        'center_x': char_cx,
        'ground_y': window_h * _GROUND_FRAC,
        'waist_y': dy + _WAIST_SRC_Y * scale,
        'body': full_pm('body'),
        'tail': full_pm('tail'),
        'cheek': full_pm('cheek'),
        'char_h': ch * scale,
        'tail_pivot': (dx + tail_pivot_src[0] * scale,
                       dy + tail_pivot_src[1] * scale),
        'arm_left_pivot': (dx + anchors['arm_left_pivot'][0] * scale,
                           dy + anchors['arm_left_pivot'][1] * scale),
        'arm_right_pivot': (dx + anchors['arm_right_pivot'][0] * scale,
                            dy + anchors['arm_right_pivot'][1] * scale),
        'eyes': eye_pms,
        'arms': {'left': _build_arm_texture(meta, 'left'),
                 'right': _build_arm_texture(meta, 'right')},
        'arm_pix': {
            'left': {'rest': full_pm('arm_left'),
                     'mouse': full_pm('arm_left_mouse'),
                     'type': full_pm('arm_left_type'),
                     'sleeve': full_pm('arm_left_sleeve'),
                     'hand': full_pm('arm_left_hand')},
            'right': {'rest': full_pm('arm_right'),
                      'mouse': full_pm('arm_right_mouse'),
                      'type': full_pm('arm_right_type'),
                      'sleeve': full_pm('arm_right_sleeve'),
                      'hand': full_pm('arm_right_hand')},
        },
        'eye_mid': (dx + sum(ex_list) * 0.5 * scale,
                    dy + sum(ey_list) * 0.5 * scale),
        'top_y': dy + by0 * scale,
        'bottom_y': dy + by1 * scale,
        'left_x': dx + bx0 * scale,
        'right_x': dx + bx1 * scale,
        'expr_cache': {},
    }
    if len(_CACHE) >= _MAX_CACHE:
        _CACHE.pop(next(iter(_CACHE)))
    _CACHE[key] = st
    return st


# ---------------------------------------------------------------------------
# task board & notes
# ---------------------------------------------------------------------------

def _draw_task_board(pet, p: QPainter, st: dict, w: int, h: int):
    """Compact board so task notifications remain visible on the second IP."""
    if getattr(pet, 'sign_state', 'hidden') == 'hidden':
        return
    raw = (getattr(pet, '_task_text', '') or '龍寶').strip()
    lines = [ln.strip() for ln in raw.replace('\r', '').split('\n') if ln.strip()]
    if not lines:
        lines = ['龍寶']
    sub = (getattr(pet, '_task_sub', '') or '').strip()
    if sub:
        lines = lines[:2] + [sub]
    st_name = getattr(pet, 'sign_state', 'hold')
    t = float(getattr(pet, 'sign_t', 0.0) or 0.0)
    slide = 0.0
    if st_name == 'rise':
        slide = (1.0 - min(1.0, max(0.0, t / 0.52))) * 10.0
    elif st_name == 'fall':
        slide = min(1.0, max(0.0, t / 0.55)) * 10.0
    x0 = max(st['center_x'] * 0.98, w * 0.52)
    x1 = max(x0 + 96.0, w - 5.0)
    by0 = max(8.0, st['top_y'] + 2.0 + slide)
    by1 = by0 + max(42.0, h * 0.135)
    rect = QRectF(x0, by0, x1 - x0, by1 - by0)
    path = QPainterPath()
    path.addRoundedRect(rect, 9.0, 9.0)
    p.save()
    p.setPen(QPen(QColor('#3c2c1b'), 2.0))
    p.setBrush(QBrush(QColor(255, 249, 232, 246)))
    p.drawPath(path)
    p.setPen(QPen(QColor('#3c2c1b'), 2.6))
    p.drawLine(QPointF(x0 + 4.0, (by0 + by1) * 0.5), QPointF(x0 - 6.0, (by0 + by1) * 0.5))
    p.setPen(QPen(QColor('#2b2118')))
    font = QFont('Microsoft YaHei')
    font.setBold(True)
    font.setPixelSize(max(9, int(round(h * 0.031))))
    p.setFont(font)
    fm = QFontMetrics(font)
    line_h = fm.height() + 1
    max_lines = 3
    y = by0 + 5.0
    for ln in lines[:max_lines]:
        txt = fm.elidedText(ln, Qt.ElideRight, int(rect.width() - 10.0))
        p.drawText(QRectF(rect.left() + 5.0, y, rect.width() - 10.0, line_h), Qt.AlignCenter, txt)
        y += line_h
        if y > by1 - 2.0:
            break
    p.restore()


def _draw_sleep_z(p: QPainter, st: dict, now: float, deep: float, h: int, origin=None):
    """Floating Z-shaped sleep symbols above the tilted head (after full closure)."""
    if deep <= 0.04:
        return
    p.save()
    p.setRenderHint(QPainter.Antialiasing, True)
    base_x, base_y = origin or (st['right_x'] - 24.0, st['top_y'] + 2.0)
    base_phase = (now * 0.42) % 1.0
    color = QColor('#2E2A24')
    halo = QColor('#FFF6D8')
    for i in range(3):
        ph = (base_phase + i * 0.31) % 1.0
        if ph > 0.94:
            continue
        env = math.sin(math.pi * min(1.0, ph / 0.88))
        alpha = deep * max(0.0, min(1.0, env * 1.35))
        if alpha <= 0.03:
            continue
        s = 9.0 + 7.0 * ph
        x = base_x + 5.0 + ph * 10.0 + 1.2 * math.sin(now * 1.3 + i)
        y = base_y - 16.0 - ph * 19.0 - i * 1.2
        zpath = QPainterPath()
        zpath.moveTo(x, y)
        zpath.lineTo(x + s, y)
        zpath.lineTo(x, y + s)
        zpath.lineTo(x + s, y + s)
        lw = max(1.7, s * 0.17)
        col = QColor(color); col.setAlphaF(alpha)
        hcol = QColor(halo); hcol.setAlphaF(alpha * 0.55)
        pen = QPen(hcol); pen.setWidthF(lw + 2.0)
        pen.setCapStyle(Qt.RoundCap); pen.setJoinStyle(Qt.RoundJoin)
        p.setPen(pen); p.setBrush(Qt.NoBrush)
        p.drawPath(zpath)
        pen = QPen(col); pen.setWidthF(lw)
        pen.setCapStyle(Qt.RoundCap); pen.setJoinStyle(Qt.RoundJoin)
        p.setPen(pen)
        p.drawPath(zpath)
    p.restore()


def _draw_notes(pet, p: QPainter, st: dict, now: float, P: dict):
    music = P['music']
    deep = P['sleep_deep']
    if music > 0.05 and not P['dozing']:
        p.save()
        p.setPen(QPen(QColor('#c47b16')))
        f = QFont('Arial')
        f.setBold(True)
        f.setPixelSize(max(10, int(round(P['h'] * 0.038))))
        p.setFont(f)
        p.drawText(QPointF(st['right_x'] - 15.0,
                           st['top_y'] + 18.0 + math.sin(now * 3.1) * 3.0), '♪')
        p.restore()
    if P['dozing']:
        ox, oy = _waist_point(st, _lean_angle(st, P),
                              (st['right_x'] - 24.0, st['top_y'] + 2.0))
        _draw_sleep_z(p, st, now, deep, P['h'], (ox, oy))


# ---------------------------------------------------------------------------
# per-pet animation state
# ---------------------------------------------------------------------------

def _dt_state(pet, key: str, now: float) -> tuple[dict, float]:
    state = pet.__dict__.setdefault(key, {})
    last = state.get('t')
    dt = 0.001 if last is None else min(0.1, max(0.001, now - last))
    state['t'] = now
    return state, dt


def _tail_state(pet, st: dict, now: float, typing: bool, music: float) -> tuple[float, float]:
    """Random tail wag that periodically swaps hip side (right <-> left).

    Original tail art rests on the right hip (side=+1). Every 2.4-4.8 s it
    mostly flips to the other hip: ``side`` eases +1 -> 0 -> -1, sliding behind
    the body while mirrored, then keeps gently wagging around the new side.
    """
    state, dt = _dt_state(pet, '_loonbao_tail_state', now)
    cfg = st['meta'].get('tail', {})
    amp = float(cfg.get('sway_deg', 10.0))
    rmin = float(cfg.get('random_min_s', 2.4))
    rmax = float(cfg.get('random_max_s', 4.8))
    if 'side_target' not in state:
        state['side_target'] = 1.0      # match the original 龙宝坐姿 right-side tail
        state['side_cur'] = 1.0
        state['next_switch'] = now + random.uniform(rmin * 0.8, rmax)
        state['phase'] = random.uniform(0.0, 6.283)
    if now >= state['next_switch']:
        old = float(state['side_target'])
        state['side_target'] = (-old) if random.random() < 0.88 else old
        state['next_switch'] = now + random.uniform(rmin, rmax)
        state['phase'] = random.uniform(0.0, 6.283)
    k = min(1.0, rig.ease(2.6, dt))
    state['side_cur'] = state.get('side_cur', 1.0) + (
        float(state['side_target']) - state.get('side_cur', 1.0)) * k
    side = max(-1.0, min(1.0, float(state['side_cur'])))
    env = 1.0 + 0.25 * (1.0 if (typing or music > 0.05) else 0.0)
    micro = float(cfg.get('micro_deg', 0.6))
    angle = (math.sin(now * 2.3 + state['phase']) * amp * 0.55
             + math.sin(now * 7.1 + 0.4) * amp * 0.20
             + math.sin(now * 16.0) * micro * 0.4) * env
    lim = amp * 1.05
    return max(-lim, min(lim, angle)), side


def _gaze_target(pet, st: dict, w: int, h: int, dozing: bool, signing: bool) -> tuple[float, float]:
    if dozing:
        return 0.0, 0.55
    if signing:
        return 0.0, 0.0
    if getattr(pet, 'idle_action', '') in ('look', 'curious'):
        ig = getattr(pet, '_idle_gaze', (0.0, 0.0)) or (0.0, 0.0)
        return float(ig[0]), float(ig[1])
    if getattr(pet, 'frame_data', None):
        gp = QCursor.pos()
        gx = gp.x() - pet.x()
        gy = gp.y() - pet.y()
        ex, ey = st['eye_mid']
        vx, vy = gx - ex, gy - ey
        dist = math.hypot(vx, vy)
        if dist > 1e-3:
            reach = min(1.0, dist / max(1.0, h * 0.92))
            return vx / dist * reach, vy / dist * reach
    return 0.0, 0.0


def _gaze_state(pet, st: dict, now: float, w: int, h: int,
                dozing: bool, signing: bool) -> tuple[float, float]:
    state, dt = _dt_state(pet, '_loonbao_gaze_state', now)
    tx, ty = _gaze_target(pet, st, w, h, dozing, signing)
    k = rig.ease(10.0, dt)
    state['x'] = state.get('x', 0.0) + (tx - state.get('x', 0.0)) * k
    state['y'] = state.get('y', 0.0) + (ty - state.get('y', 0.0)) * k
    state['x'] = max(-1.0, min(1.0, state['x']))
    state['y'] = max(-1.0, min(1.0, state['y']))
    return state['x'], state['y']


def _keyed(keys, t: float) -> float:
    """Smoothstep-interpolate a (time, value) keyframe list."""
    if t <= keys[0][0]:
        return keys[0][1]
    for (t0, v0), (t1, v1) in zip(keys, keys[1:]):
        if t <= t1:
            u = float(rig.smoothstep(max(0.0, min(1.0, (t - t0) / max(1e-6, t1 - t0)))))
            return v0 + (v1 - v0) * u
    return keys[-1][1]


def _sleep_state(pet, now: float, dozing: bool) -> tuple[float, float]:
    """(seconds since sleep began, deep-sleep weight after eyes fully close)."""
    state = pet.__dict__.setdefault('_loonbao_sleep_state', {})
    if not dozing:
        state.clear()
        return 0.0, 0.0
    if 't0' not in state:
        state['t0'] = now
    t = max(0.0, now - state['t0'])
    deep = float(rig.smoothstep(max(0.0, min(1.0, (t - 3.05) / 0.55))))
    return t, deep


def _lid_cover(pet, now: float, dozing: bool, sleep_t: float = 0.0) -> float:
    """0 = open, 1 = fully closed.

    Awake: ONLY quick full blinks (never a lingering half-lidded look).
    Dozing: slowly half-close over 1.25s -> hold 1.5s -> close fully, then the
    sleep pose (head tilt, Zzz, drool) comes from ``_sleep_state``.
    """
    state = pet.__dict__.setdefault('_loonbao_eye_state', {})
    if dozing:
        state['blink_start'] = None
        if sleep_t < _SLEEP_HALF_DUR:
            return 0.5 * float(rig.smoothstep(sleep_t / _SLEEP_HALF_DUR))
        if sleep_t < _SLEEP_HOLD_END:
            return 0.5
        return 0.5 + 0.5 * float(rig.smoothstep(
            min(1.0, (sleep_t - _SLEEP_HOLD_END) / _SLEEP_CLOSE_DUR)))
    if 'next_blink' not in state:
        state['next_blink'] = now + random.uniform(1.8, 4.0)
        state['blink_start'] = None
    if now >= state['next_blink']:
        state['blink_start'] = now
        state['next_blink'] = now + random.uniform(2.6, 6.2)
    cover = 0.0
    bs = state.get('blink_start')
    if bs is not None:
        t = now - bs
        close_d = 0.095
        open_d = 0.165
        if t < close_d:
            cover = float(rig.smoothstep(t / close_d))
        elif t < close_d + open_d:
            u = (t - close_d) / open_d
            cover = 1.0 - float(rig.smoothstep(u))
        else:
            state['blink_start'] = None
            cover = 0.0
    return cover


def _mouse_target(pet, st: dict):
    """Fixed mouse prop touch point (window coords), arm side and lean sign."""
    h = float(pet.height())
    cw = (float(pet._content_width()) if hasattr(pet, '_content_width')
          else float(pet.width()))
    if cw <= 8:
        cw = float(pet.width())
    mp = getattr(pet, 'mouse_prop_pos', None)
    if not isinstance(mp, dict):
        mp = {}
    mx = float(mp.get('x', 0.152)) * cw
    my = float(mp.get('y', 0.905)) * h
    mw, mh = getattr(pet, 'mouse_prop_size', None) or (0, 0)
    if not mh:
        mh = h * 0.0825
    if not mw:
        mw = mh * 30.0 / 28.0
    # middle fingertip lands on the centre/scroll button zone so the three front
    # fingers straddle the left button, scroll and right button (not the right rim)
    touch = (mx + (0.44 - 0.5) * mw, my + (0.66 - 0.5) * mh)
    center = st['center_x']
    side = 'left' if mx < center else 'right'
    lean_dir = -1.0 if mx < center else 1.0   # screen-left mouse = Loonbao's right side
    return touch, side, lean_dir


def _mouse_pose(pet, now: float, active: bool) -> float:
    """Keyframed lean/reach weight (0 upright, 1 leaning + touching mouse)."""
    state = pet.__dict__.setdefault('_loonbao_mouse_state', {})
    was = bool(state.get('on'))
    if active != was:
        state['on'] = active
        state['t0'] = now
        state['from'] = float(state.get('w', 0.0))
        state['phase'] = 'enter' if active else 'exit'
    if active:
        t = max(0.0, now - float(state.get('t0', now)))
        key = _keyed(_MOUSE_ENTER_KEYS, t)
        frm = float(state.get('from', 0.0))
        w = key if frm <= 0.01 else frm + (1.0 - frm) * key
        state['w'] = w
        return w
    if state.get('phase') == 'exit':
        t = max(0.0, now - float(state.get('t0', now)))
        w = float(state.get('from', 1.0)) * _keyed(_MOUSE_EXIT_KEYS, t)
        state['w'] = w
        if t >= _MOUSE_EXIT_KEYS[-1][0]:
            state['phase'] = None
            state['w'] = 0.0
        return float(state.get('w', 0.0))
    state['w'] = 0.0
    return 0.0


# ---------------------------------------------------------------------------
# eyes / tail / arms
# ---------------------------------------------------------------------------

def _eye_path(dx: float, dy: float, scale: float, polygon) -> QPainterPath:
    path = QPainterPath()
    if not polygon:
        return path
    x, y = polygon[0]
    path.moveTo(dx + x * scale, dy + y * scale)
    for x, y in polygon[1:]:
        path.lineTo(dx + x * scale, dy + y * scale)
    path.closeSubpath()
    return path


def _draw_eyes(pet, p: QPainter, st: dict, gaze: tuple[float, float], lid_cover: float):
    meta = st['meta']['eyes']
    scale = st['scale']
    dx, dy = st['dx'], st['dy']
    shift_max = meta.get('gaze_shift_src', [16.0, 9.0])
    gx, gy = gaze
    for side in ('left', 'right'):
        info = meta[side]
        x0, y0, x1, y1 = info['roi']
        rw, rh = x1 - x0, y1 - y0
        pms = st['eyes'][side]
        dest = QRectF(dx + x0 * scale, dy + y0 * scale, rw * scale, rh * scale)
        p.drawPixmap(dest, pms['base'], QRectF(pms['base'].rect()))

        path = _eye_path(dx, dy, scale, info.get('opening_polygon') or [])
        if path.isEmpty():
            continue

        # Iris disc: clipped to the eye opening; translates with cursor gaze.
        p.save()
        p.setClipPath(path, Qt.IntersectClip)
        idest = QRectF(dest.x() + gx * shift_max[0] * scale,
                       dest.y() + gy * shift_max[1] * scale,
                       dest.width(), dest.height())
        p.drawPixmap(idest, pms['iris'], QRectF(pms['iris'].rect()))
        p.restore()

        # Single upper eyelid (yellow) sweeps top -> bottom + dark lash arc.
        if lid_cover > 0.004:
            p.save()
            p.setClipPath(path, Qt.IntersectClip)
            ob = info['opening_bbox']
            top, bottom = float(ob[1]), float(ob[3])
            oh = max(1.0, bottom - top)
            cut_y = top + lid_cover * oh
            src_frac = max(0.0, min(1.0, (cut_y - y0) / rh))
            lid_pm = pms['lid']
            if src_frac > 0.001:
                sr = QRectF(0, 0, lid_pm.width(), lid_pm.height() * src_frac)
                dr = QRectF(dest.x(), dest.y(), dest.width(), dest.height() * src_frac)
                p.drawPixmap(dr, lid_pm, sr)

            lf = info.get('lash_y_frac', 0.74)
            # Lash rides the lower edge of the descending lid; once the lid has
            # passed lf it settles there while the last yellow strip fills in.
            lash_frac = min(lid_cover, lf)
            ly = dy + (top + lash_frac * oh) * scale
            lx0 = dx + (ob[0] - 10.0) * scale
            lx1 = dx + (ob[2] + 10.0) * scale
            sag = float(info.get('lash_sag_frac', 0.055)) * oh * scale
            cx = (lx0 + lx1) * 0.5
            pen = QPen(QColor(*info.get('lash_color', [34, 28, 22])))
            pen.setWidthF(max(1.3, float(info.get('lash_width_src', 10.0)) * scale))
            pen.setCapStyle(Qt.RoundCap)
            p.setPen(pen)
            p.setBrush(Qt.NoBrush)
            arc = QPainterPath()
            arc.moveTo(lx0, ly)
            arc.quadTo(cx, ly + 2.0 * sag, lx1, ly)
            p.drawPath(arc)
            p.restore()


def _draw_tail(p: QPainter, st: dict, angle_deg: float, side: float = 1.0):
    """Draw original tail behind the body; side sweeps +1 -> 0 -> -1 to swap hips."""
    if abs(side) < 0.03:
        return
    px, py = st['tail_pivot']
    # tuck the tail further behind the hip so only its tip peeks out
    recess = float(st.get('meta', {}).get('tail', {}).get('recess_src_px', 0.0)) * st['scale']
    # mirror line = actual body/hip centre (source x=762), not the content bbox centre
    cx = st['dx'] + 762.0 * st['scale']
    p.save()
    if side < -0.001:
        # mirror about the body centre line so the tail pokes out the left hip
        p.translate(cx, 0.0)
        p.scale(side, 1.0)
        p.translate(-cx, 0.0)
    elif side < 0.999:
        p.translate(cx, 0.0)
        p.scale(max(0.03, side), 1.0)
        p.translate(-cx, 0.0)
    p.translate(px, py)
    if abs(angle_deg) > 1e-3:
        p.rotate(angle_deg)
    p.translate(-px, -py)
    p.drawPixmap(QPointF(st['dx'] - recess, st['dy']), st['tail'])
    p.restore()


def _lean_deg(P: dict) -> float:
    """Signed rigid lean angle (deg) around the seated butt pivot."""
    return float(P.get('lean_deg', 0.0))


def _lean_angle(st: dict, P: dict) -> float:
    return float(P.get('sway_deg', 0.0)) + _lean_deg(P)


def _body_xform(st: dict, P: dict) -> QTransform:
    """Rigid transform of the undeformed upper body (head/neck/shoulders).

    The full body is rendered with ``_warp_body_image``: below the hips nothing
    moves, the torso bends smoothly, and everything above the shoulders follows
    exactly this rigid rotation around ``waist_y`` (so the head cannot warp).
    """
    from PySide6.QtGui import QTransform
    wx, wy = st['center_x'], st['waist_y']
    t = QTransform()
    t.translate(wx, wy)
    ang = _lean_angle(st, P)
    if abs(ang) > 1e-4:
        t.rotate(ang)
    t.translate(-wx, -wy)
    return t


def _apply_waist_rigid(p: QPainter, st: dict, ang: float):
    """Apply the same rigid upper-body rotation used for the head region."""
    if abs(ang) <= 1e-4:
        return
    wx, wy = st['center_x'], st['waist_y']
    p.translate(wx, wy)
    p.rotate(ang)
    p.translate(-wx, -wy)


def _waist_point(st: dict, ang: float, pt):
    wx, wy = st['center_x'], st['waist_y']
    a = math.radians(ang)
    ca, sa = math.cos(a), math.sin(a)
    dx, dy = pt[0] - wx, pt[1] - wy
    return wx + ca * dx - sa * dy, wy + sa * dx + ca * dy


def _warp_body_image(st: dict, ang: float):
    """Render the body with planted hips + deforming torso + rigid head.

    Inverse-warp of the cached scaled body layer: displacement grows smoothly
    from 0 at HIPS_FIXED to a full rigid rotation above UPPER_RIGID, so only
    the torso skin between those rows bends/stretches; the head keeps its
    exact original silhouette (no shear, squash or stretch).
    """
    pm = st['body']
    img = pm.toImage().convertToFormat(QImage.Format_RGBA8888_Premultiplied)
    w, h = img.width(), img.height()
    bpl = img.bytesPerLine()
    buf = np.frombuffer(img.constBits(), np.uint8, count=bpl * h)
    arr = buf.reshape(h, bpl)[:, :w * 4].reshape(h, w, 4).copy()
    canvas = float(st['meta']['canvas'][0])
    k = w / canvas
    wx = ((st['center_x'] - st['dx']) / st['scale']) * k
    wy = _WAIST_SRC_Y * k
    y_rigid = _UPPER_RIGID_SRC_Y * k
    y_fixed = _HIPS_FIXED_SRC_Y * k
    yy, xx = np.mgrid[0:h, 0:w].astype(np.float32)
    px, py = xx.copy(), yy.copy()
    a0 = -math.radians(ang)
    for _ in range(3):
        tt = np.clip((y_fixed - py) / max(1.0, y_fixed - y_rigid), 0.0, 1.0)
        wgt = tt * tt * (3.0 - 2.0 * tt)
        a = a0 * wgt
        ca, sa = np.cos(a), np.sin(a)
        dx, dy = xx - wx, yy - wy
        px = wx + ca * dx - sa * dy
        py = wy + sa * dx + ca * dy
    out = cv2.remap(arr, px.astype(np.float32), py.astype(np.float32),
                    cv2.INTER_LINEAR, borderMode=cv2.BORDER_CONSTANT,
                    borderValue=(0, 0, 0, 0))
    return QImage(out.data, w, h, w * 4, QImage.Format_RGBA8888_Premultiplied).copy()


def _win_to_local(xf: QTransform, pt) -> tuple[float, float]:
    inv, ok = xf.inverted()
    if not ok:
        return float(pt[0]), float(pt[1])
    q = inv.map(QPointF(float(pt[0]), float(pt[1])))
    return q.x(), q.y()


def _home_key_target(pet, st: dict, side: str):
    """Typing home-row key position (logical content coords) for one hand."""
    # Viewer-left arm owns the physically left keyboard half (uv x < .5), where
    # the reversed keyboard art puts J/K keys; the right arm owns F/D keys.
    code = 'KeyJ' if side == 'left' else 'KeyF'
    fn = getattr(pet, '_key_pos', None)
    if callable(fn):
        try:
            kp = fn(code)
            if kp:
                w = float(pet._content_width()) if hasattr(pet, '_content_width') else float(pet.width())
                return float(kp['x']) * w, float(kp['y']) * float(pet.height())
        except Exception:
            pass
    w = float(pet._content_width()) if hasattr(pet, '_content_width') else float(pet.width())
    return (w * (0.36 if side == 'left' else 0.60), float(pet.height()) * 0.895)


def _rot_vec(v, deg):
    a = math.radians(deg)
    c, sn = math.cos(a), math.sin(a)
    return v[0] * c - v[1] * sn, v[0] * sn + v[1] * c


def _draw_mouse_arm(p: QPainter, st: dict, A: dict, side: str, dx: float, dy: float,
                    scale: float, S: tuple, T: tuple, lean_dir: float) -> None:
    """Reach with an intact original hand + sleeve-only length adjustment.

    The four-finger original hand is never stretched: it rotates rigidly so its
    three front fingers + tucked thumb press on the mouse top (extra wrist bend
    lays the palm flat on the mouse). Only the plain sleeve tube between the
    shoulder and the wrist is lengthened/shortened to reach the moving mouse.
    """
    hand = A['hand']
    Wsrc, Fsrc = hand['anchor'], hand['tip']
    W0 = (dx + Wsrc[0] * scale, dy + Wsrc[1] * scale)
    F0 = (dx + Fsrc[0] * scale, dy + Fsrc[1] * scale)
    hvec = (F0[0] - W0[0], F0[1] - W0[1])
    Lh = max(1e-3, math.hypot(*hvec))
    tv = (T[0] - S[0], T[1] - S[1])
    dist = max(1e-3, math.hypot(*tv))
    # unit direction from shoulder to fingertip target
    u = (tv[0] / dist, tv[1] / dist)
    # extra wrist bend: lay fingers flatter across the mouse top
    bend = -lean_dir * _MOUSE_WRIST_BEND_DEG
    # overall hand rotation: original hand axis -> u, plus bend
    dot_h = hvec[0] * u[0] + hvec[1] * u[1]
    cross_h = hvec[0] * u[1] - hvec[1] * u[0]
    theta_h = math.degrees(math.atan2(cross_h, dot_h)) + bend
    hv_rot = _rot_vec(hvec, theta_h)
    Wp = (T[0] - hv_rot[0], T[1] - hv_rot[1])

    # 1) intact original hand rotated about its wrist anchor onto the mouse top
    p.save()
    p.translate(Wp[0], Wp[1])
    p.rotate(theta_h)
    p.translate(-W0[0], -W0[1])
    p.drawPixmap(QPointF(dx, dy), st['arm_pix'][side]['hand'])
    p.restore()

    # 2) plain sleeve tube: only its length between shoulder and wrist changes
    svec = (W0[0] - S[0], W0[1] - S[1])
    Ls = max(1e-3, math.hypot(*svec))
    tilt = math.degrees(math.atan2(-svec[0], svec[1]))  # Qt angle: 0 = straight down, + leans left
    wv = (Wp[0] - S[0], Wp[1] - S[1])
    Lw = max(1e-3, math.hypot(*wv))
    tgt_ang = math.degrees(math.atan2(-wv[0], wv[1]))
    k_len = max(0.45, min(2.55, Lw / Ls))
    p.save()
    p.translate(S[0], S[1])
    p.rotate(tgt_ang)
    p.scale(1.0, k_len)
    p.rotate(-tilt)
    p.translate(-S[0], -S[1])
    p.drawPixmap(QPointF(dx, dy), st['arm_pix'][side]['sleeve'])
    p.restore()


def _draw_rig_arm(pet, p: QPainter, st: dict, side: str, now: float, P: dict) -> None:
    """One Loonbao arm pivoting at the shoulder.

    * Rest: original arm artwork drawn untouched (three fingers in front +
      thumb tucked behind the palm).
    * Mouse: body leans slightly from the waist (hips planted, head rigid);
      the original four-finger hand is kept intact and laid on the moving mouse
      top, only the plain sleeve tube adjusts length between shoulder and wrist.
    * Typing: original hand reattached to a longer sleeve variant, aimed at
      the real key target (pet._type_targets) / home-row key.
    """
    A = st['arms'][side]
    scale = st['scale']
    dx, dy = st['dx'], st['dy']
    xf = P.get('xform') or _body_xform(st, P)
    ang_body = _lean_angle(st, P)
    typing_pose = bool(P.get('typing_pose'))
    mouse_w = float(P.get('mouse_w', 0.0))
    mouse_side = P.get('mouse_side')
    mouse_pt = P.get('mouse_pt')
    lean_dir = float(P.get('mouse_lean_dir', -1.0))

    S = (dx + A['shoulder_src'][0] * scale, dy + A['shoulder_src'][1] * scale)
    rest_src = A['rest_tip_src']
    rest_win = (dx + rest_src[0] * scale, dy + rest_src[1] * scale)

    mode = None
    target = None
    press = 0.0
    if typing_pose:
        mode = 'type'
        tinfo = (getattr(pet, '_type_targets', None) or {}).get(side)
        if tinfo and tinfo.get('active') and tinfo.get('target'):
            target = tinfo['target']
        else:
            target = _home_key_target(pet, st, side)
        hp = getattr(pet, 'hand_press', None)
        if isinstance(hp, dict):
            try:
                press = max(0.0, min(1.0, float(hp.get(side, 0.0) or 0.0)))
            except Exception:
                press = 0.0
        if press <= 0.001 and tinfo:
            try:
                press = max(0.0, min(1.0, float(tinfo.get('press', 0.0) or 0.0)))
            except Exception:
                press = 0.0
    elif mouse_side == side and mouse_pt is not None and mouse_w > 0.02:
        mode = 'mouse'
        target = mouse_pt

    p.save()
    _apply_waist_rigid(p, st, ang_body)
    if mode is None:
        p.drawPixmap(QPointF(dx, dy), st['arm_pix'][side]['rest'])
        p.restore()
        return

    state = pet.__dict__.setdefault('_loonbao_arm_state', {}).setdefault(
        side, {'w': 0.0, 'x': rest_win[0], 'y': rest_win[1], 't': now, 'mode': None})
    dt = min(0.1, max(0.001, now - state.get('t', now)))
    state['t'] = now
    if state.get('mode') != mode:
        state['mode'] = mode
        state['w'] = 0.0
    kp = rig.ease(24.0 if mode == 'type' else 16.0, dt)
    state['x'] += (float(target[0]) - state['x']) * kp
    state['y'] += (float(target[1]) - state['y']) * kp
    state['w'] = state.get('w', 0.0) + (1.0 - state.get('w', 0.0)) * rig.ease(20.0, dt)
    wgt = max(0.0, min(1.0, state.get('w', 0.0)))

    if mode == 'mouse':
        wgt *= max(0.0, min(1.0, mouse_w))
        # target is fixed window coords; undo the rigid upper-body lean
        T = _win_to_local(xf, (state['x'], state['y']))
        # blend target from natural fingertip toward mouse until the reach settles
        nat = (dx + rest_src[0] * scale, dy + rest_src[1] * scale)
        T = (nat[0] + (T[0] - nat[0]) * wgt, nat[1] + (T[1] - nat[1]) * wgt)
        _draw_mouse_arm(p, st, A, side, dx, dy, scale, S, T, lean_dir)
        p.restore()
        return

    variant = 'type'
    ext = float(A.get('variants', {}).get(variant, {}).get('extend_src', 0.0))
    T = _win_to_local(xf, (state['x'], state['y']))
    natural_tip = (dx + rest_src[0] * scale, dy + (rest_src[1] + ext) * scale)
    rvx, rvy = natural_tip[0] - S[0], natural_tip[1] - S[1]
    tvx, tvy = T[0] - S[0], T[1] - S[1]
    cross = rvx * tvy - rvy * tvx
    dot = rvx * tvx + rvy * tvy
    ang = math.degrees(math.atan2(cross, dot))
    ang = max(-58.0, min(58.0, ang))
    dip = 1.4 * press
    p.translate(S[0], S[1])
    p.rotate(ang * wgt)
    if dip > 0.01:
        p.translate(0.0, dip * wgt)
    p.translate(-S[0], -S[1])
    p.drawPixmap(QPointF(dx, dy), st['arm_pix'][side][variant])
    p.restore()


# ---------------------------------------------------------------------------
# whole scene / staged rendering
# ---------------------------------------------------------------------------

_MOUTH_TALK = ('mouth_talk_a', 'mouth_talk_b', 'mouth_talk_c', 'mouth_talk_b')
_EXPR_PRESETS = {
    'happy': ('eyes_happy', 'mouth_laugh'),
    'surprised': ('eyes_surprised', 'mouth_surprise'),
    'angry': ('eyes_angry', 'mouth_pout'),
    'sad': ('eyes_sad', 'mouth_sad'),
    'confused': ('eyes_confused', 'mouth_confused'),
    'wink': ('eyes_wink', 'mouth_wink_tongue'),
    'star': ('eyes_star', 'mouth_laugh'),
    'cheer': ('eyes_happy', 'mouth_cheer'),
    'sleepy': ('eyes_sleepy', 'mouth_sleepy'),
    'dazed': ('eyes_dazed', 'mouth_daze'),
}


def _expr_pm(st: dict, name: str):
    """Lazily load & scale one expression layer (full 1536 canvas)."""
    cache = st['expr_cache']
    pm = cache.get(name)
    if pm is None:
        path = _IP_DIR / 'expr' / (name + '.png')
        if not path.is_file():
            return None
        raw = QPixmap(str(path))
        if raw.isNull():
            return None
        cp = st['cp']
        pm = raw.scaled(cp, cp, Qt.IgnoreAspectRatio, Qt.SmoothTransformation)
        cache[name] = pm
    return pm


def _dizzy_state(pet, now: float) -> tuple[bool, float]:
    """Mouse shaken continuously for >3s -> spun-out expression for a while."""
    state, dt = _dt_state(pet, '_loonbao_dizzy_state', now)
    if getattr(pet, '_loonbao_force_dizzy', False):
        state['shake_t'] = 3.2
        state['hold_until'] = now + 1.0
        return True, 1.0
    cur = QCursor.pos()
    pos = (float(cur.x()), float(cur.y()))
    last = state.get('pos')
    state['pos'] = pos
    moving = False
    if last is not None:
        moving = math.hypot(pos[0] - last[0], pos[1] - last[1]) > 1.2
    if moving:
        state['shake_t'] = state.get('shake_t', 0.0) + dt
        state['last_move'] = now
        if state['shake_t'] >= 3.0:
            state['hold_until'] = now + 1.6
    elif now - state.get('last_move', now) > 0.30:
        state['shake_t'] = 0.0
    on = now < state.get('hold_until', 0.0)
    if not on and state.get('shake_t', 0.0) >= 3.0:
        # hold expired -> reset so it needs another full 3s shake
        state['shake_t'] = 0.0
    return bool(on), float(rig.smoothstep(max(0.0, min(1.0, (state.get('hold_until', 0.0) - now) / 0.25))))


def _expression_state(pet, st: dict, now: float, dozing: bool, sleep_deep: float,
                      speaking: float, music: float, dizzy: bool,
                      lid: float = 0.0) -> dict:
    """Expression layers authored on the original 龙宝坐姿 face grid.

    Selection is delegated to :mod:`loonbao_expression` (text moods + work
    scenes + text-driven visemes). Awake eyes stay fully open except for a
    quick blink; half-lids appear only during the doze-off timeline.
    """
    return lbe.resolve_expression(
        pet, now, dozing=dozing, sleep_deep=sleep_deep, speaking=speaking,
        music=music, dizzy=dizzy, lid=lid)


def _scene_params(pet, st: dict, now: float):
    w, h = pet.width(), pet.height()
    content_w = float(pet._content_width()) if hasattr(pet, '_content_width') else float(w)
    speaking = max(0.0, float(getattr(pet, '_ai_voice_level', 0.0) or 0.0))
    current = getattr(pet, 'current', 'idle') or 'idle'
    typing = bool(getattr(pet, '_typing_active', False) or current == 'type')
    mouse = bool(getattr(pet, '_mouse_active', False) or current == 'mouse')
    music = max(0.0, min(1.0, float(getattr(pet, 'music_t', 0.0) or 0.0)))
    signing = getattr(pet, 'sign_state', 'hidden') != 'hidden'
    dozing = bool(getattr(pet, 'dozing', False) and not signing)

    targets = getattr(pet, '_type_targets', None) or {}
    typing_pose = bool(typing and any(
        (targets.get(s) or {}).get('active') for s in ('left', 'right')))
    pressed = 0.0
    hp = getattr(pet, 'hand_press', None)
    if isinstance(hp, dict) and hp:
        try:
            pressed = max(0.0, min(1.0, float(max(hp.values()))))
        except Exception:
            pressed = 0.0

    # No vertical bobbing/floating: Loonbao sits planted on the floor.
    bob = 0.0
    sway_deg = 0.0
    if music > 0.04 and not dozing:
        sway_deg += math.sin(now * 3.1) * 1.5 * music

    # Sleep progression (dozing only): half-lid -> hold 1.5s -> close -> deep.
    sleep_t, sleep_deep = _sleep_state(pet, now, dozing)
    if dozing:
        sway_deg += _SLEEP_TILT_DEG * sleep_deep

    # Reach-to-mouse keyframes: only while mouse moves and hands aren't typing.
    mouse_pt, mouse_side, lean_dir = _mouse_target(pet, st)
    mouse_ok = bool(mouse and not typing_pose and not signing and not dozing)
    mouse_w = _mouse_pose(pet, now, mouse_ok)
    lean_px = 0.0
    if mouse_w > 0.01:
        lean_px = lean_dir * mouse_w
    lean_deg = lean_px * _MOUSE_LEAN_DEG

    gaze = _gaze_state(pet, st, now, w, h, dozing, signing)
    lid = _lid_cover(pet, now, dozing, sleep_t)
    tail_angle, tail_side = _tail_state(pet, st, now, typing_pose, music)
    P = {
        'w': w, 'h': h, 'content_w': content_w,
        'speaking': speaking, 'current': current,
        'typing': typing, 'typing_pose': typing_pose, 'mouse': mouse,
        'mouse_active': mouse_ok, 'mouse_w': mouse_w, 'mouse_pt': mouse_pt,
        'mouse_side': mouse_side, 'mouse_lean_dir': lean_dir,
        'music': music, 'signing': signing, 'dozing': dozing,
        'sleep_t': sleep_t, 'sleep_deep': sleep_deep,
        'bob': bob, 'sway_deg': sway_deg, 'lean_px': lean_px, 'lean_deg': lean_deg,
        'gaze': gaze, 'lid': lid, 'tail_angle': tail_angle, 'tail_side': tail_side,
    }
    dizzy, dizzy_w = _dizzy_state(pet, now)
    if dizzy_w > 0.01 and not dozing:
        sway_deg += math.sin(now * 7.0) * 2.2 * dizzy_w
    P['dizzy'] = dizzy
    P['dizzy_w'] = dizzy_w
    P['expr'] = _expression_state(pet, st, now, dozing, sleep_deep, speaking, music, dizzy, lid)
    ex = P['expr']
    ex_amp = float(ex.get('sway_amp') or 0.0)
    if ex_amp > 0.001 and not dozing:
        # Tiny torso-only emphasis around the planted hips (head stays rigid).
        sway_deg += math.sin(now * float(ex.get('sway_rate') or 2.0)) * ex_amp
        P['sway_deg'] = sway_deg
    P['now'] = now
    P['xform'] = _body_xform(st, P)
    return P


def _body_transform(p: QPainter, st: dict, P: dict):
    """Apply the same ground-anchored rigid transform as ``_body_xform``."""
    gx, gy = st['center_x'], st['ground_y']
    p.translate(gx, gy)
    ang = float(P.get('sway_deg', 0.0)) + float(P.get('lean_deg', 0.0))
    if abs(ang) > 1e-4:
        p.rotate(ang)
    p.translate(-gx, -gy)


def _draw_drool(p: QPainter, st: dict, deep: float):
    """Sleep drool from the right mouth corner, growing once eyes are shut."""
    if deep <= 0.04:
        return
    scale = st['scale']
    dx, dy = st['dx'], st['dy']
    # Right mouth corner (src coords from the mouth grid of 龙宝坐姿.png).
    x0 = dx + 832.0 * scale
    y0 = dy + 853.0 * scale
    g = float(rig.smoothstep(max(0.0, min(1.0, deep))))
    length = (46.0 + 30.0 * g) * scale
    width = max(2.0, 7.0 * scale)
    p.save()
    p.setRenderHint(QPainter.Antialiasing, True)
    p.setOpacity(max(0.0, min(1.0, g)))
    path = QPainterPath()
    path.moveTo(x0, y0)
    path.cubicTo(x0 + 0.3 * scale, y0 + length * 0.45,
                 x0 + 2.2 * scale, y0 + length * 0.80,
                 x0 + 1.6 * scale, y0 + length)
    edge = QColor(96, 168, 190, 235)
    body = QColor(188, 232, 240, 240)
    hi = QColor(250, 255, 255, 235)
    for pen, wd in ((edge, width + 1.2), (body, width), (hi, max(0.7, width * 0.32))):
        pen_obj = QPen(pen)
        pen_obj.setWidthF(wd)
        pen_obj.setCapStyle(Qt.RoundCap)
        pen_obj.setJoinStyle(Qt.RoundJoin)
        p.setPen(pen_obj)
        p.setBrush(Qt.NoBrush)
        if pen is hi:
            hp = QPainterPath()
            hp.moveTo(x0 - width * 0.22, y0 + length * 0.18)
            hp.lineTo(x0 + 0.5 * scale - width * 0.22, y0 + length * 0.78)
            p.drawPath(hp)
        else:
            p.drawPath(path)
    # Droplet at the tip.
    tipx = x0 + 1.6 * scale
    tipy = y0 + length + width * 0.25
    p.setPen(QPen(edge, max(0.8, 0.9)))
    p.setBrush(body)
    p.drawEllipse(QPointF(tipx, tipy), width * 0.72, width * 0.86)
    p.setPen(Qt.NoPen)
    p.setBrush(hi)
    p.drawEllipse(QPointF(tipx - width * 0.18, tipy - width * 0.20),
                  max(0.4, width * 0.18), max(0.5, width * 0.22))
    p.restore()


def _fx_star_path(cx: float, cy: float, r: float, inner: float = 0.34) -> QPainterPath:
    path = QPainterPath()
    for i in range(8):
        ang = -math.pi * 0.5 + i * math.pi * 0.25
        rr = r if (i % 2 == 0) else r * inner
        x, y = cx + math.cos(ang) * rr, cy + math.sin(ang) * rr
        if i == 0:
            path.moveTo(x, y)
        else:
            path.lineTo(x, y)
    path.closeSubpath()
    return path


def _fx_heart_path(cx: float, cy: float, r: float) -> QPainterPath:
    path = QPainterPath()
    path.moveTo(cx, cy + r * 0.92)
    path.cubicTo(cx - r * 1.35, cy + r * 0.10, cx - r * 0.92, cy - r * 0.95,
                 cx, cy - r * 0.32)
    path.cubicTo(cx + r * 0.92, cy - r * 0.95, cx + r * 1.35, cy + r * 0.10,
                 cx, cy + r * 0.92)
    path.closeSubpath()
    return path


def _fx_tear_path(cx: float, cy: float, r: float) -> QPainterPath:
    path = QPainterPath()
    path.moveTo(cx, cy - r * 1.15)
    path.cubicTo(cx + r * 0.95, cy - r * 0.05, cx + r * 0.82, cy + r * 0.78,
                 cx, cy + r * 0.95)
    path.cubicTo(cx - r * 0.82, cy + r * 0.78, cx - r * 0.95, cy - r * 0.05,
                 cx, cy - r * 1.15)
    path.closeSubpath()
    return path


def _draw_expression_fx(p: QPainter, st: dict, ex: dict, now: float):
    """Procedural expression effects drawn in source-canvas coordinates.

    Called while the painter already carries the rigid waist/head transform,
    so effects track the head without deforming it. Locked eyes and cheek
    layers stay underneath; effects sit beside / above the head, never on the
    eyes or the cheek arc.
    """
    fx = ex.get('fx')
    power = max(0.0, min(1.0, float(ex.get('fx_power') or 0.0)))
    if not fx or power <= 0.02:
        return
    p.save()
    p.translate(st['dx'], st['dy'])
    p.scale(st['scale'], st['scale'])
    p.setRenderHint(QPainter.Antialiasing, True)

    def a(v: float) -> int:
        return int(max(0, min(255, round(255.0 * power * v))))

    if fx == 'sparkle':
        spots = ((538, 402, 0.0, 56), (1040, 380, 1.3, 62), (1070, 704, 2.4, 46),
                 (470, 724, 3.3, 42), (892, 292, 4.1, 38), (462, 560, 5.2, 34))
        p.setPen(Qt.NoPen)
        for x, y, ph, r in spots:
            tw = 0.5 + 0.5 * math.sin(now * 5.0 + ph)
            if tw < 0.12:
                continue
            rr = r * (0.62 + 0.38 * tw)
            p.setPen(QPen(QColor(212, 144, 42, a(0.88 * tw)), 5.0, Qt.SolidLine,
                          Qt.RoundCap, Qt.RoundJoin))
            p.setBrush(QColor(255, 222, 112, a(0.96 * tw)))
            p.drawPath(_fx_star_path(x, y, rr))
            p.setPen(Qt.NoPen)
            p.setBrush(QColor(255, 253, 240, a(tw)))
            p.drawEllipse(QPointF(x, y), rr * 0.20, rr * 0.20)
    elif fx == 'heart':
        ph = (now * 0.55) % 1.0
        cy = 452 - ph * 54 + math.sin(now * 3.0) * 6
        cx = 1016 + math.sin(now * 2.1) * 8
        r = 54 * (1.0 + 0.08 * math.sin(now * 4.4))
        p.setPen(QPen(QColor(196, 58, 92, a(0.9 * (1.0 - 0.35 * ph))), 5.0))
        p.setBrush(QColor(255, 118, 150, a(0.94 * (1.0 - 0.35 * ph))))
        p.drawPath(_fx_heart_path(cx, cy, r))
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(255, 238, 244, a(0.8 * (1.0 - ph))))
        p.drawEllipse(QPointF(cx - r * 0.34, cy - r * 0.28), r * 0.19, r * 0.13)
    elif fx == 'steam':
        p.setBrush(Qt.NoBrush)
        for side, (bx, by) in enumerate(((1014, 354), (638, 334))):
            for k in range(2):
                ph = (now * 0.95 + side * 0.37 + k * 0.5) % 1.0
                rise = ph * 56.0
                x = bx + (k * 2 - 1) * 22 + math.sin(now * 2.4 + side + k) * 9
                y = by - rise
                path = QPainterPath()
                path.moveTo(x, y)
                path.cubicTo(x - 18, y - 20, x + 18, y - 38, x - 2, y - 58)
                alpha = 0.88 * (1.0 - ph) + 0.12
                p.setPen(QPen(QColor(255, 255, 250, a(0.55 * alpha)), 22.0,
                              Qt.SolidLine, Qt.RoundCap))
                p.drawPath(path)
                p.setPen(QPen(QColor(232, 86, 66, a(alpha)), 14.0,
                              Qt.SolidLine, Qt.RoundCap))
                p.drawPath(path)
    elif fx == 'tear':
        ph = (now * 0.8) % 1.0
        cx = 1030 + ph * 6
        cy = 646 + ph * 76
        fade = 1.0 - ph * 0.3
        p.setPen(QPen(QColor(64, 132, 184, a(0.9 * fade)), 4.0))
        p.setBrush(QColor(142, 216, 248, a(0.95 * fade)))
        p.drawPath(_fx_tear_path(cx, cy, 25.0 + 4.0 * ph))
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(250, 255, 255, a(0.85 * fade)))
        p.drawEllipse(QPointF(cx - 8.0, cy + 2.0), 5.2, 6.8)
    elif fx in ('question', 'exclaim'):
        # Chunky hand-drawn symbol (procedural strokes, independent of fonts).
        bob = math.sin(now * 3.4) * 9.0 - 4.0
        pop = 1.0 + 0.08 * math.sin(now * 5.0)
        base_col = QColor(255, 204, 72) if fx == 'question' else QColor(240, 96, 80)
        outline = QColor(74, 48, 32, a(0.92))
        fill_col = QColor(base_col.red(), base_col.green(), base_col.blue(), a(0.99))
        p.save()
        p.translate(1046.0, 466.0 + bob)
        p.rotate(8.0 + math.sin(now * 2.8) * 4.0)
        p.scale(pop * 1.25, pop * 1.25)
        if fx == 'exclaim':
            stroke = QPainterPath()
            stroke.moveTo(0.0, -92.0)
            stroke.lineTo(0.0, -2.0)
        else:
            stroke = QPainterPath()
            stroke.moveTo(-30.0, -52.0)
            stroke.cubicTo(-36.0, -98.0, 36.0, -108.0, 34.0, -58.0)
            stroke.cubicTo(33.0, -26.0, 4.0, -20.0, 0.0, 6.0)
        p.setBrush(Qt.NoBrush)
        for pen_col, wd in ((outline, 44.0), (fill_col, 27.0)):
            pen = QPen(pen_col, wd, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin)
            p.setPen(pen)
            p.strokePath(stroke, pen)
        # Dot under the hook / stem.
        p.setPen(QPen(outline, 10.0))
        p.setBrush(fill_col)
        p.drawEllipse(QPointF(0.0, 64.0), 20.0, 20.0)
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(255, 255, 255, a(0.6)))
        p.drawEllipse(QPointF(-5.0, 58.0), 5.0, 4.0)
        p.restore()
    elif fx == 'sweat':
        ph = (now * 0.55) % 1.0
        cx = 1024
        cy = 462 + ph * 42
        fade = 1.0 - 0.35 * ph
        p.setPen(QPen(QColor(64, 132, 184, a(0.9 * fade)), 4.0))
        p.setBrush(QColor(142, 216, 248, a(0.94 * fade)))
        p.drawPath(_fx_tear_path(cx, cy, 25.0))
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(250, 255, 255, a(0.8 * fade)))
        p.drawEllipse(QPointF(cx - 7.5, cy + 2.0), 4.8, 6.2)
    elif fx == 'thinking':
        p.setPen(Qt.NoPen)
        for i in range(3):
            ph = 0.5 + 0.5 * math.sin(now * 5.2 - i * 0.95)
            cy = 432 - ph * 18.0
            p.setBrush(QColor(74, 130, 188, a(0.60 + 0.40 * ph)))
            p.drawEllipse(QPointF(1002 + i * 35, cy), 15.0, 15.0)
            p.setPen(QPen(QColor(255, 255, 255, a(0.55 * ph)), 3.0))
            p.setBrush(Qt.NoBrush)
            p.drawEllipse(QPointF(1002 + i * 35, cy), 15.0, 15.0)
            p.setPen(Qt.NoPen)
    elif fx == 'listen':
        p.setBrush(Qt.NoBrush)
        for i, rad in enumerate((40.0, 68.0, 96.0)):
            ph = 0.5 + 0.5 * math.sin(now * 3.4 - i * 0.9)
            if ph < 0.12:
                continue
            rect = QRectF(1042.0 - rad, 590.0 - rad, rad * 2, rad * 2)
            p.setPen(QPen(QColor(255, 255, 252, a(0.6 * ph)), 22.0,
                          Qt.SolidLine, Qt.RoundCap))
            p.drawArc(rect, -36 * 16, 72 * 16)
            p.setPen(QPen(QColor(70, 182, 214, a(0.65 + 0.35 * ph)), 14.0,
                          Qt.SolidLine, Qt.RoundCap))
            p.drawArc(rect, -36 * 16, 72 * 16)
    p.restore()


def _render_back(pet, p: QPainter, st: dict, P: dict):
    _draw_task_board(pet, p, st, P['w'], P['h'])
    ang = _lean_angle(st, P)
    # Tail and hips stay planted; only the torso/upper body leans.
    _draw_tail(p, st, P['tail_angle'], P.get('tail_side', 1.0))
    if abs(ang) > 0.04:
        warped = _warp_body_image(st, ang)
        p.drawImage(QPointF(st['dx'], st['dy']), warped)
    else:
        p.drawPixmap(QPointF(st['dx'], st['dy']), st['body'])
    ex = P.get('expr') or {'eyes': 'eyes_open', 'mouth': 'mouth_neutral', 'stars': None}
    # Face layers follow the same rigid waist rotation as the undeformed head.
    p.save()
    _apply_waist_rigid(p, st, ang)
    eyepm = _expr_pm(st, ex['eyes']) if ex.get('eyes') else None
    if eyepm is not None:
        eye_scale = max(0.85, min(1.18, float(ex.get('eye_scale') or 1.0)))
        eye_dx = float(ex.get('eye_dx') or 0.0) * st['scale']
        eye_dy = float(ex.get('eye_dy') or 0.0) * st['scale']
        if abs(eye_scale - 1.0) > 1e-3 or abs(eye_dx) > 1e-3 or abs(eye_dy) > 1e-3:
            ecx, ecy = st['eye_mid']
            p.save()
            p.translate(ecx + eye_dx, ecy + eye_dy)
            p.scale(eye_scale, eye_scale)
            p.translate(-ecx, -ecy)
            p.drawPixmap(QPointF(st['dx'], st['dy']), eyepm)
            p.restore()
        else:
            p.drawPixmap(QPointF(st['dx'], st['dy']), eyepm)
    # 眼下弧形黑线屬於臉頰（鎖定特徵），獨立於眼睛/表情，永遠繪製在眼睛之上。
    p.drawPixmap(QPointF(st['dx'], st['dy']), st['cheek'])
    mouthpm = _expr_pm(st, ex.get('mouth') or 'mouth_neutral')
    if mouthpm is not None:
        p.drawPixmap(QPointF(st['dx'], st['dy']), mouthpm)
    starpm = _expr_pm(st, ex['stars']) if ex.get('stars') else None
    if starpm is not None:
        p.drawPixmap(QPointF(st['dx'], st['dy']), starpm)
    _draw_expression_fx(p, st, ex, float(P.get('now') or 0.0))
    p.restore()


def _render_front(pet, p: QPainter, st: dict, P: dict, now: float):
    # Arms apply the same waist rigid transform themselves; hips stay fixed.
    for side in ('left', 'right'):
        _draw_rig_arm(pet, p, st, side, now, P)
    _draw_notes(pet, p, st, now, P)


def render_loonbao(pet, p: QPainter, stage: str = 'all'):
    """Draw 龍寶 (transparent scene) in the pet window's logical coordinates.

    stage='all'   full render: back -> keyboard/mouse props -> front arms/notes.
    stage='back'  body/tail/eyes/board only (shift-change staging).
    stage='front' arms/notes only (drawn after the window's fixed props).
    """
    w, h = pet.width(), pet.height()
    if w <= 8 or h <= 8:
        return
    content_w = float(pet._content_width()) if hasattr(pet, '_content_width') else float(w)
    if content_w <= 8:
        content_w = float(w)
    try:
        st = _assets(w, h, content_w)
    except Exception:
        return

    now = time.monotonic()
    P = _scene_params(pet, st, now)

    p.save()
    p.setRenderHint(QPainter.Antialiasing, True)
    p.setRenderHint(QPainter.SmoothPixmapTransform, True)

    if stage in ('all', 'back'):
        _render_back(pet, p, st, P)

    if stage == 'all':
        # Keyboard & mouse are shared props in window coordinates. Loonbao uses
        # the exact same widget-level prop layer as Axi (no person-scaling).
        draw_props = getattr(pet, '_draw_props', None)
        if callable(draw_props):
            try:
                draw_props(p, compensate_scale=False)
            except TypeError:
                draw_props(p)

    if stage in ('all', 'front'):
        _render_front(pet, p, st, P, now)

    p.restore()

    if stage == 'all':
        pose = getattr(pet, '_delete_pose', None)
        if pose is not None:
            delete_visual.draw(p, pose, content_w, h)