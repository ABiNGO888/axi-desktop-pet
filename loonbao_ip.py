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
                           QPainter, QPainterPath, QPen, QPixmap, QTransform)

import animation_rig as rig
import arm_keyframe_poses as akp
import delete_visual
import loonbao_expression as lbe
import loonbao_idle as lidle
import sign_animation as sr
import sign_text

_ROOT = Path(__file__).resolve().parent
_IP_DIR = _ROOT / 'assets' / 'ips' / 'loonbao'
_SIGN_DIR = _IP_DIR / 'sign'
_SIGN_CACHE = None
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
# Mouse hand placement: the bottom-most fingertip lands on the upper-left
# mouse button (normalized top-left UV inside the mouse prop), the original
# hand is scaled to the same 0.80 as the typing hand so it fits the mouse
# silhouette. Round 7 (摸滑鼠的手要伸直): the sleeve is ONE straight line from the
# fixed shoulder to the paw and the paw rotation is SOLVED so its cuff axis
# continues that line (zero wrist kink) — the fingers therefore land slightly
# outward on the mouse button (screen-left for a left mouse hand, right mirror).
# Round 18 (手指头要摸到滑鼠的按键上): moved the touch point from the upper-left
# rim (0.23, 0.29) further onto the left-button face (0.30, 0.34) so the three
# finger pads press down on the button instead of only grazing the mouse edge.
# The mouse prop is also drawn a bit smaller for Loonbao only (props.mouse.
# loonbao_scale, default 0.85) in main._draw_props.
_MOUSE_TOUCH_UV = (0.30, 0.34)
_MOUSE_HAND_SCALE = 0.80
# Round 15 (手掌朝下，两个手指按在滑鼠键上): the mouse paw is turned palm-down
# away from the chord direction by this many degrees toward the mouse side
# (left mouse hand -> fingers rotate down/left by -20 deg from straight down),
# and the wrist bends through the ball-joint cap (MOUSE_ARM_STYLE). The rigid
# paw pivot stays on the fingertip contact K so the buttons still get pressed.
_MOUSE_HAND_OUT_DEG = 20.0
_MOUSE_ENTER_KEYS = ((0.0, 0.0), (0.10, -0.06), (0.34, 1.06), (0.46, 1.0))
_MOUSE_EXIT_KEYS = ((0.0, 1.0), (0.16, 0.98), (0.46, 0.0))

# Sleep timeline (round 30: 打瞌睡眼神慢慢閉上 -> 4 次點頭 -> 深睡垂頭歪一邊緩慢呼吸).
# 眼閉曲線 (seconds since dozing starts):
#   0 .. 1.46s  (第 1 次點頭峰值 1.30+0.16)  慢慢閉上 -> 0.80
#   1.46 .. 3.30                             停在 0.80
#   3.30 .. 4.06 (第 2 次點頭峰值 2.60+1.46)  閉合到 1.00 (全閉)
#   4.06 ..                                  維持 1.00 (之後第 3、4 次點頭都是閉眼)
_SLEEP_LID_KEYS = ((0.0, 0.0), (1.46, 0.80), (3.30, 0.80), (4.06, 1.0))
_SLEEP_TILT_DEG = 4.2
# Round 30 深睡 (第 4 次點頭結束 t_deep = 4 * 2.6 = 10.4s): 頭再垂下去一點點、
# 微微歪一邊 (上面 _SLEEP_TILT_DEG)，加上緩慢呼吸起伏 (頭部上下 + 身體微幅)。
_SLEEP_DROOP_FRAC = 0.042        # extra head drop in deep sleep (fraction of char_h)
_SLEEP_BREATH_FRAC = 0.015       # slow breathing rise/fall of the head (char_h)
_SLEEP_BREATH_DEG = 1.1          # slow breathing micro tilt (deg)
_SLEEP_BREATH_PERIOD = 3.8       # seconds per breath
# Round 30 甦醒動畫 (醒來後、恢復正常動作前): 兩幀，每幀 0.62s —
#   frame 0: 微微張開眼、往左看 + 頭頂問號
#   frame 1: 微微張開眼、往右看 + 頭頂問號
# 之後才回到平常的表情/動作 (loonbao_expression.resolve_expression 同用此值)。
_WAKE_FRAME_S = 0.62
_WAKE_FRAMES = 2
_WAKE_TOTAL_S = _WAKE_FRAME_S * _WAKE_FRAMES

# Round 23 (打瞌睡：整顆頭往下 + 慢慢下沉→突然用力點頭→恢復，重複隨機 3 或 4 次):
# One nod cycle (seconds):
#   0 .. SLOW_S                慢慢慢慢往下: drowsy accelerating sink 0 -> SLOW_LVL
#   .. +SNAP_S                 突然用力的往下點一下: 4-5 frames snap -> SNAP_OVER
#   .. +SETTLE_S               tiny settle hold at full drop (1.0)
#   .. +RECOVER_S              恢復正常: ease-out lift back upright 1.0 -> 0
#   .. +REBOUND_S/+SETTLE_BACK_S  tiny rebound above upright (-REBOUND) and settle
#   .. PERIOD                  upright pause before the next cycle
# A doze episode repeats the cycle a fixed 4 times (_DOZE_NOD_COUNTS = (4,))
# and then falls into the steady deep-sleep pose (head drooped + tiny tilt +
# slow breathing + Zzz + drool, no more nodding).
# Round 30: 第 1 次點頭眼閉 80%、第 2 次點頭全閉、再點第 3、4 次後進入深睡。
_DOZE_NOD_PERIOD = 2.6
_DOZE_NOD_SLOW_S = 1.30
_DOZE_NOD_SLOW_LVL = 0.42
_DOZE_NOD_SNAP_S = 0.16
_DOZE_NOD_SNAP_OVER = 1.06
_DOZE_NOD_SETTLE_S = 0.07
_DOZE_NOD_RECOVER_S = 0.48
_DOZE_NOD_REBOUND = -0.035
_DOZE_NOD_REBOUND_S = 0.11
_DOZE_NOD_SETTLE_BACK_S = 0.12
_DOZE_NOD_COUNTS = (4,)
_DOZE_NOD_DEEP_FADE_S = 0.55
_DOZE_NOD_FRAC = 0.055
_DOZE_DROOL_PERIOD = 2.2
_TAIL_BEND_ROOT_SRC_X = 1085.0  # visible tail base exits body here; shear pivot
# Round 23 (整顆頭一起往下，臉頰/下巴不能留在原地): the rigid head block is no
# longer cut at y=780 (which sat in the middle of the cheeks and squashed the
# lower face). Rows above NOD_RIGID are the WHOLE head (forehead -> cheek
# bottom -> chin ink line, lowest ink row 946); the rigid zone must also cover
# the head's own downward travel (nod <= 0.055*1156*1.06 = 67.4 src px), so it
# reaches 1016. The offset is absorbed only by the collar / upper-belly band
# 1016 -> 1060 (squeezed under the chin), below that the body is untouched.
_DOZE_NOD_RIGID_SRC_Y = 1016.0
_DOZE_NOD_FIXED_SRC_Y = 1060.0
# Dizzy bob keeps the legacy r13 band (top of the head / hold target only,
# fading out before the shoulders) so the accepted dizzy animation is unchanged
# bit-for-bit (nod there is an UPWARD bob [-8, 0] px, see _DIZZY_BOB_PX).
_DIZZY_NOD_RIGID_SRC_Y = 780.0
_DIZZY_NOD_FIXED_SRC_Y = 900.0
# Floating Z anchor (source-canvas coords): just beside the upper-right of the head.
_SLEEP_Z_SRC = (900.0, 350.0)


def _load_meta():
    with open(_IP_DIR / 'meta.json', encoding='utf-8') as f:
        return json.load(f)


def _qimage_from_premult(arr: np.ndarray) -> QImage:
    arr = np.ascontiguousarray(arr, dtype=np.uint8)
    h, w = arr.shape[:2]
    return QImage(arr.data, w, h, arr.strides[0],
                  QImage.Format_RGBA8888_Premultiplied).copy()


def _build_type_skin(meta: dict, side: str, mirror: bool = False,
                     variant: str = 'type') -> dict:
    """Load the unbroken typing-arm reference texture for Axi-style skinning.

    One RGBA texture from shoulder to paw; no cut layers. ``centers`` are the
    measured row centers used to straighten the reference arm along its bone
    chain at runtime. ``mirror`` builds the inner-facing hold-head variant:
    the same paw flipped so the palm curls toward the head instead of outward.
    ``variant='hug'`` uses the compact little-palm art (no spread fingers).
    """
    tv = meta['arms'][side]['variants'][variant]
    full = np.array(Image.open(_IP_DIR / tv['file']).convert('RGBA'))
    bx0, by0, bx1, by1 = tv['bbox']
    arr = full[by0:by1, bx0:bx1].copy()
    if mirror:
        arr = np.ascontiguousarray(arr[:, ::-1])
    src = rig.premultiply(arr)
    centers = rig.row_centers(src)
    h, w = src.shape[:2]
    wr = int(tv['wrist_row'])
    wc = float(tv['wrist_center'])
    fingers = [float(v) for v in tv['finger_centers']]
    if mirror:
        wc = (w - 1.0) - wc
        fingers = sorted((w - 1.0) - v for v in fingers)
    return {
        'src': src,
        'centers': centers,
        'h': h,
        'w': w,
        'meta': {
            'w': w,
            'h': h,
            'wrist_row': wr,
            'wrist_center': wc,
            'finger_centers': fingers,
        },
    }


def _build_mouse_skin(meta: dict, side: str) -> dict:
    """Original sleeve + intact four-finger mouse hand as one skinned limb.

    Uses the same shared keyframe straight-bone deformation as typing: the
    sleeve only stretches in length (width stays original), the hand is a rigid
    second bone (never stretched or enlarged), and the fixed shoulder root can
    merge into the torso fill without a cut cap.
    """
    info = meta['arms'][side]
    sleeve = np.array(Image.open(_IP_DIR / meta['layers']['arm_' + side + '_sleeve']).convert('RGBA'))
    hand = np.array(Image.open(_IP_DIR / meta['layers']['arm_' + side + '_hand']).convert('RGBA'))
    use = (sleeve[..., 3] > 0) | (hand[..., 3] > 0)
    ys, xs = np.where(use)
    bx0, by0, bx1, by1 = int(xs.min()), int(ys.min()), int(xs.max()) + 1, int(ys.max()) + 1
    sc = sleeve[by0:by1, bx0:bx1].astype(np.float32)
    hc = hand[by0:by1, bx0:bx1].astype(np.float32)
    ha = hc[..., 3:4] / 255.0
    rgb = hc[..., :3] * ha + sc[..., :3] * (1.0 - ha)
    alpha = hc[..., 3:4] + sc[..., 3:4] * (1.0 - ha)
    arr = np.clip(np.concatenate((rgb, alpha), axis=2), 0, 255).astype(np.uint8)
    arr[arr[..., 3] == 0] = 0
    src = rig.premultiply(arr)
    h, w = src.shape[:2]
    hi = info.get('hand') or {}
    anchor = hi.get('anchor') or [w * 0.5, h * 0.75]
    tip = hi.get('tip') or anchor
    wr = int(round(float(anchor[1]) - by0))
    wc = float(anchor[0]) - bx0
    hand_angle = math.degrees(math.atan2(float(tip[0]) - float(anchor[0]),
                                         max(1.0, float(tip[1]) - float(anchor[1]))))
    fingers = [w * 0.32, w * 0.50, w * 0.68]
    return {
        'src': src,
        'centers': rig.row_centers(src),
        'h': h,
        'w': w,
        'hand_angle': hand_angle,
        'meta': {
            'w': w, 'h': h, 'wrist_row': wr, 'wrist_center': wc,
            'finger_centers': fingers,
        },
    }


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
    canon = rig.skeleton_arm(meta, side)
    return {
        'src': src,
        'centers': centers,
        'h': h,
        'w': src.shape[1],
        'wrist_row': wr,
        'hand_len_src': float(info.get('hand_len_src', h - 1 - wr)),
        'rows': rows,
        'shoulder_src': canon['shoulder'],
        'rest_tip_src': canon.get('rest_tip', info['rest_tip']),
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
    canon_left = rig.skeleton_arm(meta, 'left')['shoulder']
    canon_right = rig.skeleton_arm(meta, 'right')['shoulder']
    tail_pivot_src = meta['tail']['pivot']
    eye_meta = meta['eyes']
    ex_list = [(eye_meta[s]['opening_bbox'][0] + eye_meta[s]['opening_bbox'][2]) * 0.5
               for s in ('left', 'right')]
    ey_list = [(eye_meta[s]['opening_bbox'][1] + eye_meta[s]['opening_bbox'][3]) * 0.5
               for s in ('left', 'right')]

    spine = rig.skeleton_spine(meta, _WAIST_SRC_Y, _UPPER_RIGID_SRC_Y, _HIPS_FIXED_SRC_Y)
    st = {
        'meta': meta,
        'scale': scale,
        'cp': cp,
        'dx': dx,
        'dy': dy,
        'center_x': char_cx,
        'ground_y': window_h * _GROUND_FRAC,
        'waist_y': dy + spine[0] * scale,
        'body': full_pm('body'),
        'tail': full_pm('tail'),
        'cheek': full_pm('cheek'),
        'char_h': ch * scale,
        'tail_pivot': (dx + tail_pivot_src[0] * scale,
                       dy + tail_pivot_src[1] * scale),
        'arm_left_pivot': (dx + canon_left[0] * scale,
                           dy + canon_left[1] * scale),
        'arm_right_pivot': (dx + canon_right[0] * scale,
                            dy + canon_right[1] * scale),
        'eyes': eye_pms,
        'arms': {'left': _build_arm_texture(meta, 'left'),
                 'right': _build_arm_texture(meta, 'right')},
        'type_skin': {'left': _build_type_skin(meta, 'left'),
                      'right': _build_type_skin(meta, 'right')},
        'type_skin_inner': {'left': _build_type_skin(meta, 'left', mirror=True, variant='hug'),
                            'right': _build_type_skin(meta, 'right', mirror=True, variant='hug')},
        'mouse_skin': {'left': _build_mouse_skin(meta, 'left'),
                       'right': _build_mouse_skin(meta, 'right')},
        'arm_pix': {
            'left': {'rest': full_pm('arm_left'),
                     'mouse': full_pm('arm_left_mouse'),
                     'sleeve': full_pm('arm_left_sleeve'),
                     'hand': full_pm('arm_left_hand')},
            'right': {'rest': full_pm('arm_right'),
                      'mouse': full_pm('arm_right_mouse'),
                      'sleeve': full_pm('arm_right_sleeve'),
                      'hand': full_pm('arm_right_hand')},
            'crossed': full_pm('arms_crossed'),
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
# hand-held sign board (same pipeline as Axi, Loonbao yellow arm/paw)
# ---------------------------------------------------------------------------

def _sign_assets():
    """Lazy-load Loonbao's 37 frame + grip sprites and manifest (once)."""
    global _SIGN_CACHE
    if _SIGN_CACHE is not None:
        return _SIGN_CACHE
    mf = _SIGN_DIR / 'manifest.json'
    if not mf.is_file():
        return None
    try:
        m = json.loads(mf.read_text(encoding='utf-8'))
        frames = [QPixmap(str(_SIGN_DIR / n)) for n in m['frames']]
        grips = [QPixmap(str(_SIGN_DIR / n)) for n in m['grip_frames']]
        if not frames or len(grips) != len(frames) or any(p.isNull() for p in frames + grips):
            return None
        _SIGN_CACHE = {
            'manifest': m, 'frames': frames, 'grips': grips,
            'pivot': tuple(m['pivot']), 'canvas': tuple(m['canvas']),
            'ref_body_h': float(m.get('reference_body_height') or 198.79),
        }
    except Exception:
        return None
    return _SIGN_CACHE


def _draw_loonbao_sign(pet, p: QPainter, st: dict, front: bool = False):
    """Draw Loonbao holding the sign: board/arm behind body, paw in front.

    Mirrors Axi's ``_draw_claw_sign``: identical canvas, shoulder pivot, frame
    playback and ``sign_text`` board layout; only the arc/paw art is Loonbao's
    yellow sleeve and paw.  ``front=True`` draws the grip (paw) layer after the
    face/body.  Task text is re-rendered into the board face and cached in the
    pet's own ``_loon_sign_frames`` (keyed by index + text), separate from
    Axi's ``_task_frames`` so switching characters mid-sign never mixes arms.
    """
    if getattr(pet, 'sign_state', 'hidden') == 'hidden':
        return
    sa = _sign_assets()
    if sa is None:
        return
    seq = sa['grips'] if front else sa['frames']
    try:
        index = sr.frame_index(float(getattr(pet, 'sign_t', 0.0) or 0.0), len(seq))
    except Exception:
        index = 0
    im = seq[index]
    if getattr(pet, '_task_active', False) and not front:
        # Own cache (never share Axi's ``_task_frames``: frames include the arm
        # pixels, so switching characters mid-sign must not swap yellow/green).
        cache = getattr(pet, '_loon_sign_frames', None)
        if not isinstance(cache, dict):
            cache = {}
            try:
                pet._loon_sign_frames = cache
            except Exception:
                pass
        txt = str(getattr(pet, '_task_text', '') or '')
        sub = getattr(pet, '_task_sub', None)
        head = getattr(pet, '_task_head', None)
        key = (index, txt, sub or '', head or '')
        if key not in cache:
            if len(cache) > 96:
                cache.clear()
            try:
                cache[key] = sign_text.render(im, sa['manifest'], index, txt, sub, head)
            except Exception:
                cache[key] = im
        im = cache[key]
    if im is None or im.isNull():
        return
    k = max(0.2, float(st['char_h']) / sa['ref_body_h'])
    sx, sy = st['arm_right_pivot']
    px, py = sa['pivot']
    cw, ch = sa['canvas']
    p.save()
    p.setRenderHint(QPainter.SmoothPixmapTransform, True)
    p.drawPixmap(QRectF(sx - px * k, sy - py * k, cw * k, ch * k), im, QRectF(im.rect()))
    p.restore()
    if (not front and getattr(pet, '_task_active', False)
            and getattr(pet, 'sign_state', '') == 'hold'
            and getattr(pet, '_task_paths', None)
            and isinstance(getattr(pet, '_task_event', None), dict)
            and pet._task_event.get('verify_agent')):
        # Only record once the full board is actually painted on a visible pet.
        vis = getattr(pet, 'isVisible', None)
        try:
            if callable(vis) and vis():
                import task_notify
                task_notify.mark_verification_painted(Path(pet._task_paths[0]).parent, pet._task_event)
        except Exception:
            pass


def _sleep_z_origin(st: dict):
    """Window coords of the Z cluster anchor, tucked beside the head (not far top-right)."""
    return (st['dx'] + _SLEEP_Z_SRC[0] * st['scale'],
            st['dy'] + _SLEEP_Z_SRC[1] * st['scale'])


def _draw_sleep_z(p: QPainter, st: dict, now: float, deep: float, h: int, origin=None):
    """Floating Z-shaped sleep symbols above the tilted head (after full closure)."""
    if deep <= 0.04:
        return
    p.save()
    p.setRenderHint(QPainter.Antialiasing, True)
    base_x, base_y = origin or _sleep_z_origin(st)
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
        s = 8.0 + 6.0 * ph
        x = base_x + 2.0 + ph * 7.0 + 1.0 * math.sin(now * 1.3 + i)
        y = base_y - 4.0 - ph * 14.0 - i * 1.0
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


def _draw_note_glyph(p: QPainter, x: float, y: float, s: float, alpha: float,
                     double: bool = False):
    """Hand-drawn eighth note (or beamed pair) in local source coordinates."""
    a = max(0.0, min(1.0, float(alpha)))
    if a <= 0.01:
        return
    col = QColor('#b56812')
    col.setAlphaF(a)
    pen = QPen(col, max(2.4, s * 0.085))
    pen.setCapStyle(Qt.RoundCap); pen.setJoinStyle(Qt.RoundJoin)
    p.save()
    p.setPen(pen)
    p.setBrush(col)

    def head(cx, cy):
        p.save(); p.translate(cx, cy); p.rotate(-20.0)
        p.drawEllipse(QPointF(0.0, 0.0), s * 0.25, s * 0.185)
        p.restore()

    head(x, y)
    p.drawLine(QPointF(x + s * 0.22, y - s * 0.04),
               QPointF(x + s * 0.22, y - s * 0.95))
    if double:
        x2, y2 = x + s * 0.62, y - s * 0.12
        head(x2, y2)
        p.drawLine(QPointF(x2 + s * 0.22, y2 - s * 0.04),
                   QPointF(x2 + s * 0.22, y2 - s * 0.83))
        beam = QPainterPath()
        beam.moveTo(x + s * 0.22, y - s * 0.95)
        beam.lineTo(x2 + s * 0.22, y2 - s * 0.83)
        beam.lineTo(x2 + s * 0.22, y2 - s * 0.68)
        beam.lineTo(x + s * 0.22, y - s * 0.80)
        beam.closeSubpath()
        p.setPen(Qt.NoPen)
        p.drawPath(beam)
    else:
        flag = QPainterPath()
        flag.moveTo(x + s * 0.22, y - s * 0.95)
        flag.cubicTo(x + s * 0.56, y - s * 0.78,
                     x + s * 0.64, y - s * 0.50,
                     x + s * 0.46, y - s * 0.34)
        p.setBrush(Qt.NoBrush)
        p.drawPath(flag)
    p.restore()


def _draw_notes(pet, p: QPainter, st: dict, now: float, P: dict):
    music = P['music']
    deep = P['sleep_deep']
    # 聽音樂的音符（與阿蜥同一套規則）：main._tick_music 每 note_interval 開一次
    # music_note_until = now + note_hold；音符自頭頂右側上浮、淡入淡出，隨 music_phase 擺動。
    if music > 0.01 and not P['dozing']:
        try:
            left = float(getattr(pet, 'music_note_until', 0.0) or 0.0) - time.time()
        except Exception:
            left = 0.0
        if left > 0.0:
            cfg = pet.cfg.get('music_dance', {}) if isinstance(getattr(pet, 'cfg', None), dict) else {}
            hold = max(0.4, float(cfg.get('note_hold', 2.4)))
            age = hold - left
            fade = min(1.0, age / 0.35) * min(1.0, left / 0.55) * music
            if fade > 0.01:
                char_h = float(st.get('char_h', 199.0))
                m_phase = float(getattr(pet, 'music_phase', 0.0) or 0.0)
                lift = min(1.0, age / 0.5) * char_h * 0.10
                x = st['right_x'] - char_h * 0.03 + math.sin(m_phase * 0.75) * char_h * 0.028
                y = st['top_y'] + char_h * 0.055 - lift
                s = char_h * 0.16
                p.save()
                p.translate(x, y)
                p.rotate(-8.0 + 6.0 * math.sin(m_phase * 1.2))
                _draw_note_glyph(p, 0.0, 0.0, s, min(1.0, fade) * 0.95, double=True)
                p.restore()
    # Idle whistle: three hand-drawn notes drift up-right from the pursed mouth.
    info = P.get('idle_info')
    if isinstance(info, dict) and info.get('action') == 'whistle':
        t = float(info.get('elapsed') or 0.0)
        p.save()
        _apply_waist_rigid(p, st, _lean_angle(st, P), 0.0)
        p.translate(st['dx'], st['dy'])
        p.scale(st['scale'], st['scale'])
        for i in range(3):
            ph = (t * 0.50 + i / 3.0) % 1.0
            if ph > 0.94:
                continue
            env = math.sin(math.pi * min(1.0, ph / 0.92))
            alpha = min(1.0, env * 1.25) * 0.95
            # Start at the right corner of the pursed mouth and bob up-right
            # clear of the face so the notes read at the real 315px window.
            x = 830.0 + 168.0 * ph + 8.0 * math.sin(ph * 7.0 + i * 2.1)
            y = 830.0 - 200.0 * ph + 9.0 * math.sin(ph * 5.0 + i * 1.7)
            s = 58.0 + 18.0 * ph
            _draw_note_glyph(p, x, y, s, alpha, double=(i == 1))
        p.restore()
    if P['dozing']:
        ox, oy = _sleep_z_origin(st)
        ox, oy = _waist_point(st, _lean_angle(st, P), (ox, oy))
        oy += float(P.get('nod_px') or 0.0)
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
    """Gentle tail sway anchored at the hip; only the tail tip bends.

    The root stays planted on the original right hip (no side swaps / mirror
    slides), so the visible base never floats across the body. The returned
    ``side`` is kept as 1.0 for API compatibility.
    """
    state, _ = _dt_state(pet, '_loonbao_tail_state', now)
    cfg = st['meta'].get('tail', {})
    amp = float(cfg.get('sway_deg', 10.0))
    if 'phase' not in state:
        state['phase'] = random.uniform(0.0, 6.283)
    env = 1.0 + 0.25 * (1.0 if (typing or music > 0.05) else 0.0)
    micro = float(cfg.get('micro_deg', 0.6))
    angle = (math.sin(now * 2.3 + state['phase']) * amp * 0.55
             + math.sin(now * 7.1 + 0.4) * amp * 0.20
             + math.sin(now * 16.0) * micro * 0.4) * env
    lim = amp * 1.05
    return max(-lim, min(lim, angle)), 1.0


def _gaze_target(pet, st: dict, w: int, h: int, dozing: bool, signing: bool) -> tuple[float, float]:
    if dozing:
        return 0.0, 0.55
    if signing:
        return 0.0, 0.0
    action = str(getattr(pet, 'idle_action', '') or '')
    if action in lidle.IDLE_ACTIONS:
        info = getattr(pet, '_loonbao_idle_info', None)
        if isinstance(info, dict):
            gz = info.get('gaze') or (0.0, 0.0)
            return float(gz[0]), float(gz[1])
    if action in ('look', 'curious'):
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
    """(seconds since sleep began, deep-sleep weight after the last nod cycle).

    Round 30: every doze-off episode repeats the nod cycle exactly 4 times
    (_DOZE_NOD_COUNTS = (4,)). Deep sleep (head drooped + tiny tilt + slow
    breathing + Zzz + drool) only begins after the 4th nod has recovered.
    """
    state = pet.__dict__.setdefault('_loonbao_sleep_state', {})
    if not dozing:
        state.clear()
        return 0.0, 0.0
    if 't0' not in state:
        state['t0'] = now
        state['nods'] = _DOZE_NOD_COUNTS[0]
    t = max(0.0, now - float(state['t0']))
    t_deep = float(state.get('nods', _DOZE_NOD_COUNTS[0])) * _DOZE_NOD_PERIOD
    deep = float(rig.smoothstep(max(0.0, min(1.0, (t - t_deep) / _DOZE_NOD_DEEP_FADE_S))))
    return t, deep


def _wake_state(pet, now: float, dozing: bool) -> float:
    """Round 30: wake-up animation clock (seconds since a doze episode ended).

    Returns -1.0 when no wake animation is running. The moment dozing turns
    False (natural sleep timeout, or any real user input waking the pet) the
    clock starts at 0.0 and runs for ``_WAKE_TOTAL_S``; the expression layer
    plays two wake frames (barely open eyes glancing left / right + "?" over
    the head) before the normal expression takes over again.
    """
    state = pet.__dict__.setdefault('_loonbao_wake_state', {})
    prev = bool(pet.__dict__.get('_loonbao_doze_active', False))
    if dozing:
        pet.__dict__['_loonbao_doze_active'] = True
        state['t0'] = None
        return -1.0
    if prev:
        pet.__dict__['_loonbao_doze_active'] = False
        state['t0'] = float(now)
        return 0.0
    t0 = state.get('t0')
    if t0 is None:
        return -1.0
    t = float(now) - float(t0)
    if t < 0.0 or t >= _WAKE_TOTAL_S:
        state['t0'] = None
        return -1.0
    return t


def _sleep_nods(pet) -> int:
    """Number of nod cycles rolled for the current doze episode (3 or 4)."""
    state = pet.__dict__.get('_loonbao_sleep_state') or {}
    try:
        n = int(state.get('nods') or _DOZE_NOD_COUNTS[0])
    except Exception:
        n = _DOZE_NOD_COUNTS[0]
    return n if n in _DOZE_NOD_COUNTS else _DOZE_NOD_COUNTS[0]


def _doze_cycle_w(cyc: float) -> float:
    """Normalised head-drop amount (0 .. SNAP_OVER) inside one nod cycle."""
    t = float(cyc)
    if t <= 0.0:
        return 0.0
    if t < _DOZE_NOD_SLOW_S:
        # 慢慢慢慢往下: drowsy sink that keeps accelerating (u^2.6).
        return _DOZE_NOD_SLOW_LVL * (t / _DOZE_NOD_SLOW_S) ** 2.6
    t -= _DOZE_NOD_SLOW_S
    if t < _DOZE_NOD_SNAP_S:
        # 突然用力往下點一下: accelerating snap with a tiny overshoot.
        u = t / _DOZE_NOD_SNAP_S
        return _DOZE_NOD_SLOW_LVL + (_DOZE_NOD_SNAP_OVER - _DOZE_NOD_SLOW_LVL) * (u ** 2.3)
    t -= _DOZE_NOD_SNAP_S
    if t < _DOZE_NOD_SETTLE_S:
        u = t / _DOZE_NOD_SETTLE_S
        return _DOZE_NOD_SNAP_OVER + (1.0 - _DOZE_NOD_SNAP_OVER) * float(rig.smoothstep(u))
    t -= _DOZE_NOD_SETTLE_S
    if t < _DOZE_NOD_RECOVER_S:
        # 恢復正常: spring back upright, decelerating into rest.
        u = t / _DOZE_NOD_RECOVER_S
        return math.sin((1.0 - u) * math.pi * 0.5)
    t -= _DOZE_NOD_RECOVER_S
    if t < _DOZE_NOD_REBOUND_S:
        u = t / _DOZE_NOD_REBOUND_S
        return _DOZE_NOD_REBOUND * float(rig.smoothstep(u))
    t -= _DOZE_NOD_REBOUND_S
    if t < _DOZE_NOD_SETTLE_BACK_S:
        u = t / _DOZE_NOD_SETTLE_BACK_S
        return _DOZE_NOD_REBOUND * (1.0 - float(rig.smoothstep(u)))
    return 0.0


def _doze_nod(st: dict, sleep_t: float, deep: float = 0.0, nods=None) -> float:
    """Downward WHOLE-HEAD offset (window px) for the dozing nod cycle.

    Round 23 (整顆頭往下 + 慢慢沉→突然用力點一下→恢復): each cycle slowly sinks
    the head, then snaps it hard down, then lifts back upright with a tiny
    rebound and rests. ``nods`` (3 or 4 for the episode) caps how many cycles
    run: once the last one has recovered the offset is 0 and the deep-sleep
    pose takes over. ``deep`` is kept for API compatibility (no amplitude
    scaling any more). Every row of the head is translated by the same
    offset in ``_warp_body_image`` — face layers ride the same rigid nod.
    """
    t = float(sleep_t)
    if t <= 0.0:
        return 0.0
    count = int(nods) if nods is not None else _DOZE_NOD_COUNTS[0]
    if count > 0 and t >= count * _DOZE_NOD_PERIOD:
        return 0.0
    w = _doze_cycle_w(t % _DOZE_NOD_PERIOD)
    amp = max(4.0, float(st.get('char_h', 200.0)) * _DOZE_NOD_FRAC)
    return amp * w


def _lid_cover(pet, now: float, dozing: bool, sleep_t: float = 0.0) -> float:
    """0 = open, 1 = fully closed.

    Awake: ONLY quick full blinks (never a lingering half-lidded look).
    Dozing (round 30): eyes close slowly — 80 % closed at the 1st nod peak,
    fully closed at the 2nd nod peak, then stay shut (3rd/4th nod + deep
    sleep). The closed eyes during dozing are drawn procedurally with
    ``_draw_eyes`` at this exact cover value (expression flag
    ``procedural_eyes``), so the gradual closing is visible frame by frame.
    """
    state = pet.__dict__.setdefault('_loonbao_eye_state', {})
    if dozing:
        state['blink_start'] = None
        return max(0.0, min(1.0, _keyed(_SLEEP_LID_KEYS, float(sleep_t))))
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
    mw, mh = float(mw), float(mh)
    # Match main.py's exact mouse draw rect (integer //2 origin and +2px click
    # shift) so the fingertip lands on the drawn left button itself.
    fr = getattr(pet, 'frame_data', None)
    down = bool(isinstance(fr, dict) and fr.get('buttons'))
    bx = mx - mw // 2.0 + mw * 0.5
    by = my - mh // 2.0 + (2.0 if down else 0.0) + mh * 0.5
    # Bottom-most fingertip lands on the left mouse button face (clear of the
    # scroll wheel at v>=0.48); mirrored if the mouse ever sits on the right.
    center = st['center_x']
    side = 'left' if mx < center else 'right'
    lean_dir = -1.0 if mx < center else 1.0
    u, v = _MOUSE_TOUCH_UV
    if side == 'right':
        u = 1.0 - u
    touch = (bx + (u - 0.5) * mw, by + (v - 0.5) * mh)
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
    """Draw original tail behind the body; root stays planted, only tip sways.

    A vertical shear around the visible tail base keeps every pixel near the
    hip fixed while the displacement grows toward the tip (no mirroring, no
    whole-tail rigid rotation, so the root cannot float).
    """
    px, _py = st['tail_pivot']
    # tuck the tail further behind the hip so only its tip peeks out
    recess = float(st.get('meta', {}).get('tail', {}).get('recess_src_px', 0.0)) * st['scale']
    # Body hides the tail up to about source x=1085; shear anchored there keeps
    # the exposed base completely still and bends only the visible tail.
    root_x = st['dx'] - recess + _TAIL_BEND_ROOT_SRC_X * st['scale']
    k = max(-0.25, min(0.25, math.tan(math.radians(float(angle_deg or 0.0)))))
    p.save()
    if abs(k) > 1e-4:
        p.translate(root_x, 0.0)
        p.shear(0.0, k)
        p.translate(-root_x, 0.0)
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
    nod = float(P.get('nod_px') or 0.0)
    if abs(nod) > 1e-4:
        t.translate(0.0, nod)
    return t


def _apply_waist_rigid(p: QPainter, st: dict, ang: float, nod: float = 0.0):
    """Apply the same rigid upper-body rotation/nod used for the head region."""
    wx, wy = st['center_x'], st['waist_y']
    if abs(ang) > 1e-4:
        p.translate(wx, wy)
        p.rotate(ang)
        p.translate(-wx, -wy)
    if abs(nod) > 1e-4:
        p.translate(0.0, nod)


def _waist_point(st: dict, ang: float, pt):
    wx, wy = st['center_x'], st['waist_y']
    a = math.radians(ang)
    ca, sa = math.cos(a), math.sin(a)
    dx, dy = pt[0] - wx, pt[1] - wy
    return wx + ca * dx - sa * dy, wy + sa * dx + ca * dy


def _body_warp_map(st: dict, ang: float, nod: float, nod_band, w: int, h: int):
    """Inverse map (px, py) of the cached body layer (w x h) for lean/nod.

    Shared by ``_warp_body_image`` and ``_warped_head_mask`` so the head mask
    rides the exact same pixels as the warped body (round 26).
    """
    canvas = float(st['meta']['canvas'][0])
    k = w / canvas
    waist_src, upper_rigid_src, hips_fixed_src = rig.skeleton_spine(
        st['meta'], _WAIST_SRC_Y, _UPPER_RIGID_SRC_Y, _HIPS_FIXED_SRC_Y)
    wx = ((st['center_x'] - st['dx']) / st['scale']) * k
    wy = waist_src * k
    y_rigid = upper_rigid_src * k
    y_fixed = hips_fixed_src * k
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
    if abs(nod) > 1e-4:
        # Round 23 (整顆頭往下): the rigid block covers the WHOLE head (down to
        # and including its own travel) so forehead, cheeks, chin and every face
        # layer move down together; only the collar / upper-belly band
        # (y_nod_top -> y_nod_bot) is squeezed under the chin; the arms and the
        # floor stay planted. Dizzy bob keeps its legacy band (top of head only).
        band = nod_band or (_DIZZY_NOD_RIGID_SRC_Y, _DIZZY_NOD_FIXED_SRC_Y)
        y_nod_top = float(band[0]) * k
        y_nod_bot = float(band[1]) * k
        tn = np.clip((y_nod_bot - py) / max(1.0, y_nod_bot - y_nod_top), 0.0, 1.0)
        wn = tn * tn * (3.0 - 2.0 * tn)
        py = py - float(nod) * wn
    return px.astype(np.float32), py.astype(np.float32)


def _warp_body_image(st: dict, ang: float, nod: float = 0.0, nod_band=None):
    """Render the body with planted hips + deforming torso + rigid head.

    Inverse-warp of the cached scaled body layer: displacement grows smoothly
    from 0 at HIPS_FIXED to a full rigid rotation above UPPER_RIGID, so only
    the torso skin between those rows bends/stretches; the head keeps its
    exact original silhouette (no shear, squash or stretch). ``nod`` shifts
    the rigid upper body straight down by that many window pixels; ``nod_band``
    = (rigid_src_y, fixed_src_y) selects which rows ride the nod (doze: whole
    head, round 23) and where the offset is absorbed again.
    """
    pm = st['body']
    img = pm.toImage().convertToFormat(QImage.Format_RGBA8888_Premultiplied)
    w, h = img.width(), img.height()
    bpl = img.bytesPerLine()
    buf = np.frombuffer(img.constBits(), np.uint8, count=bpl * h)
    arr = buf.reshape(h, bpl)[:, :w * 4].reshape(h, w, 4).copy()
    px, py = _body_warp_map(st, ang, nod, nod_band, w, h)
    out = cv2.remap(arr, px, py, cv2.INTER_LINEAR, borderMode=cv2.BORDER_CONSTANT,
                    borderValue=(0, 0, 0, 0))
    return QImage(out.data, w, h, w * 4, QImage.Format_RGBA8888_Premultiplied).copy()


def _warped_head_mask(st: dict, ang: float, nod: float, nod_band=None) -> np.ndarray:
    """Round 26: the head mask in the same warped space as ``_warp_body_image``.

    Soft 0..1 array (cached body-layer size): 1 = pixel belongs to the nodded
    head (face + horn + outline), 0 = torso / background.
    """
    w, h = st['body'].width(), st['body'].height()
    base = _body_head_mask_scaled(w)
    px, py = _body_warp_map(st, ang, nod, nod_band, w, h)
    return cv2.remap(base, px, py, cv2.INTER_LINEAR, borderMode=cv2.BORDER_CONSTANT,
                     borderValue=0.0)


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


# Fallback keyboard uv (matches props.keyboard config when pet._key_pos is absent).
_KEY_UV_FALLBACK = {
    'KeyJ': (0.45584, 0.35), 'KeyK': (0.39391, 0.35),
    'KeyF': (0.63858, 0.35), 'KeyG': (0.57767, 0.35),
    'KeyH': (0.51574, 0.35), 'KeyD': (0.70051, 0.35),
    'Enter': (0.11777, 0.35),
}


def _idle_key_target(pet, st: dict, side: str, code: str):
    """Logical coords of a real keyboard key for idle typing."""
    fn = getattr(pet, '_key_pos', None)
    if callable(fn):
        try:
            kp = fn(code)
            if kp:
                w = float(pet._content_width()) if hasattr(pet, '_content_width') else float(pet.width())
                return float(kp['x']) * w, float(kp['y']) * float(pet.height())
        except Exception:
            pass
    code = str(code or '')
    uv = _KEY_UV_FALLBACK.get(code)
    if uv is None:
        code = 'KeyJ' if side == 'left' else 'KeyF'
        uv = _KEY_UV_FALLBACK[code]
    w = float(pet._content_width()) if hasattr(pet, '_content_width') else float(pet.width())
    return ((0.22 + 0.56 * uv[0]) * w, (0.861 + 0.102 * uv[1]) * float(pet.height()))


def _rot_vec(v, deg):
    a = math.radians(deg)
    c, sn = math.cos(a), math.sin(a)
    return v[0] * c - v[1] * sn, v[0] * sn + v[1] * c


_TYPE_ELBOW_OUT_PX = 16.0   # dizzy hold-head elbow bend (rounded, not typing)
_TYPE_SKIN_QUALITY = 2
_TYPE_HAND_SCALE = 0.80     # paw matches the original rest hand, never enlarged
_TYPE_SLEEVE_SCALE = 0.82   # sleeve keeps original rest-arm thickness (stretch length only)
_TYPE_SHOULDER_FADE_PX = 24.0  # legacy skin root fade (non-keyboard _draw_type_arm only)
# Round 14 (胳肢窩線條收一些，不要十字線): the round-11 static shoulder socket is
# NO LONGER drawn under the typing / mouse sleeve. Its rest-arm ink lines stayed
# visible beside the rotated tube and crossed the tube's own outlines right at
# the armpit (the weird 十 / X strokes the user marked). The body artwork already
# has a complete rounded shoulder corner, so the sleeve alone is enough.
# * The rig sleeve is drawn fully opaque on top; its squared cap at S only gets a
#   short _ARM_ROOT_FADE_PX ramp so the two ink edges start crisply under the
#   chin shadow (no long washed-out ghost lines).
_ARM_ROOT_PAD_PX = 0.0
_ARM_ROOT_FADE_PX = 8.0
# * Round 11b / 14 (肩部不要出身体，固定錨點): the rotated sleeve's squared root
#   cap is wider (half width ~41 src px) than the distance from S to the torso
#   contour, so its corner can poke THROUGH the torso outline into the
#   background. Only the first _ARM_ROOT_CLIP_LEN_SRC px from S are clipped to
#   the body silhouette, and the clip is HARD (no long fade): the root ramp
#   already keeps those px semi-transparent, and hiding their out-of-body half
#   exactly along the silhouette leaves the torso contour crisp with no pale
#   wedge. The clip window equals the ramp (8 px) so the sleeve is fully opaque
#   again by the time it is allowed to poke outside the contour. Past that short
#   root window the topmost sleeve is never masked, so arms crossing the chest /
#   belly are never cut.
# Round 42 (「肩部也不是封閉線條」「肩膀部位不要出身體外」): the r38-r41 closed
# capsule shoulder cap is retired — the sleeve again starts OPEN at S: root
# alpha feather (_ARM_ROOT_PAD_PX 0 / _ARM_ROOT_FADE_PX 8) + the 8 px silhouette
# clip above + `_clip_arm_shoulder` (= _arm_melt_inner_root, inner ink dissolves
# into the chest).  So the sleeve's own outer ink line flows out of the torso
# shoulder contour and the inner line grows out of the chest yellow under the
# chin shadow exactly like the rest artwork: no closed arc / capsule ball at
# the shoulder.  (Tried widening the silhouette clip to the whole shoulder
# zone: it hid the sleeve ink outside the contour while the in-body sleeve
# covered the torso's own outline → long outline-less gap; allow-mask clip
# zone → notch/ghost at the fade band.  The r28 8 px window is the clean look.)
_ARM_ROOT_CLIP_LEN_SRC = 8.0
_ARM_ROOT_CLIP_FADE_PX = 0.0
# * Round 24 (肩部修整 + 按鍵時不出框): the typing sleeve was clipped along its
#   WHOLE length to (body fill mask ∪ keyboard alpha), not only the 8 px root
#   window. The body fill mask excludes body.png's own ink outline, so the sleeve
#   stops at the inner edge of the torso contour and the torso contour itself
#   remains the visible shoulder outline — exactly the rest-pose silhouette
#   (under-cheek neck line flows into the shoulder in ONE line, no step/shelf).
#   Far keys on the right (sleeve overhang up to ~137 src px beyond the torso)
#   would otherwise drag the sleeve out past the body silhouette into the empty
#   background. The keyboard prop alpha is unioned in so the forearm / hand
#   reappear over the keyboard (no cut-off hand in mid-air). Only pixels before
#   the cuff (centreline travel < |S→W_sleeve| − 6 src px) are masked: the cuff
#   and the rigid paw are never touched. The mouse arm and the hug arms do NOT
#   use this clip (their hands legitimately leave the torso silhouette).
_ARM_SLEEVE_CLIP_SOFT_SRC = 6.0
# * Round 25 (手在最上層圖層、正常模式): round 24's allow mask excluded EVERY dark
#   pixel of body.png, so the sleeve was punched through along the torso's
#   INNER ink lines (belly rim, lap crease, leg seam) whenever a typing arm
#   crossed the belly/lap — the body lines showed through the arm and the fill
#   looked blended (abnormal composite). The allow mask is now
#   max(body fill, deep interior, keyboard): deeper than the outer-contour ink
#   band (`_BODY_CONTOUR_DEEP_SRC` src px inside the silhouette; contour ink is
#   <= 17 src px thick) everything is allowed, so the intra-torso arm stays a
#   normal opaque top-layer sprite exactly like the rest pose. Only the outer
#   contour band still clips (round 24: sleeve never leaves the silhouette, the
#   torso contour stays the shoulder outline).
# * Round 27 (按鍵時動作破面 + 肩部收進來): the whole-sleeve allow-mask clip is
#   RETIRED from the render path. The allow mask has a hole over the background
#   between the torso's right flank and the keyboard's right half, so far
#   right-hand keys lost their entire sleeve (paw floating on the key) and ~15
#   more lost a strip of it. `_clip_arm_sleeve` below is kept only as a tooling
#   helper (tests / probes). Instead `_draw_rig_arm` now calls
#   `_clip_arm_shoulder` (same allow mask, same fill∪interior∪keyboard terms),
#   which applies the clip ONLY to the sleeve root / shoulder zone: full weight
#   for centreline travel proj <= _ARM_SHOULDER_CLIP_SRC (72 src px) so the
#   rotated sleeve's square root corner cannot poke out past the torso's
#   shoulder outline (the torso's own ink contour stays the shoulder outline,
#   round-24 look), smoothstep-faded to 0 over _ARM_SHOULDER_CLIP_FADE_SRC
#   (32 px) so the rest of the limb is drawn whole (round-27 connectivity).
_ARM_SHOULDER_CLIP_SRC = 72.0
_ARM_SHOULDER_CLIP_FADE_SRC = 32.0
# * Round 28 (按鍵時肩膀圖層又破了): round 27's shoulder allow-clip is RETIRED.
#   The allow mask excludes body.png's outer ink band, so on the shoulder flank
#   the sleeve was cut to the torso silhouette for proj <= 72 and then faded
#   back in over 32 px — where the rotated sleeve's own outer line sits 1-2 px
#   outside the torso contour, the fade band showed up as a notch / broken step
#   in the shoulder outline (and a faint double line on every key). The typing
#   sleeve is now drawn whole as the normal top-layer sprite again (round-10 /
#   round-25 look: outer shoulder contour = the sleeve's own continuous ink
#   line, no allow clip, no fade band), and the armpit is fixed instead by
#   melting ONLY the inner (chest-facing) ink edge into the chest:
#   `_arm_melt_inner_root` fades the inner half of the sleeve inside the body
#   silhouette over the radial zone `_ARM_INNER_MELT_ZONE_SRC` measured from S,
#   so the inner outline no longer starts as a floating stub in mid-chest but
#   dissolves under the chin shadow like the original rest artwork.
_ARM_INNER_MELT_ZONE_SRC = (15.0, 75.0)
_ARM_INNER_MELT_SOFT_SRC = 1.2
_ARM_INNER_BODY_REF_SRC = (768.0, 1100.0)
_BODY_CONTOUR_DEEP_SRC = 20.0
_BODY_CONTOUR_DEEP_SOFT_SRC = 3.0
_KB_PROP_DEFAULTS = {'file': 'assets/props/keyboard_km.png', 'x': 0.5,
                     'y': 0.912, 'scale_w': 0.56, 'scale_h': 0.102}
_SHOULDER_SOCKET_Y_TOP = 925.0
_SHOULDER_SOCKET_Y_FADE0 = 978.0
_SHOULDER_SOCKET_Y_FADE1 = 1016.0
_SHOULDER_SOCKET_HALF_W = 78.0
_SHOULDER_SOCKET_CACHE = {}
# Round 7 typing poke (鍵盤是點一下就伸一次手): one tap = reach out, tap, retract.
_TYPE_POKE_IN_K = 26.0        # eased reach speed (1/s): rest tip -> key in ~0.10s
_TYPE_POKE_OUT_K = 19.0       # eased retract speed (1/s): key -> rest tip in ~0.16s
_TYPE_POKE_PRESS_K = 30.0     # finger-press dip follow speed (1/s)
_TYPE_POKE_REST_EPS = 0.8     # px: closer than this to rest tip -> rest artwork resumes

_TYPE_POSE_LIB = None


def _type_pose_library():
    """Pre-baked smooth-curve whole-arm keyframe node library (shared runtime)."""
    global _TYPE_POSE_LIB
    if _TYPE_POSE_LIB is None:
        _TYPE_POSE_LIB = akp.KeyframePoseLibrary(_IP_DIR / 'poses_type')
    return _TYPE_POSE_LIB


_BONE_ARM_TEMPLATES = None


def _bone_arm_templates(meta: dict) -> dict:
    """Shared two-bone arm templates built once from original reference arm art.

    Round 46 (打字手指很奇怪、重新畫圓潤往下按的手): typing now uses the
    hand-drawn ``type_rig`` paw (baked by
    ``_build_loonbao_idle_assets.build_type_rig_arms``): round chubby palm,
    three round capsule fingers all pointing straight down the band axis
    (pressing the key) and a little round thumb lobe peeking on the inner side.
    Falls back to the shared ``type`` art for old meta files without the variant.
    """
    global _BONE_ARM_TEMPLATES
    if _BONE_ARM_TEMPLATES is None:
        out = {}
        for side in ('left', 'right'):
            variants = meta['arms'][side]['variants']
            tv = variants.get('type_rig') or variants['type']
            full = Image.open(_IP_DIR / tv['file']).convert('RGBA')
            bx0, by0, bx1, by1 = tv['bbox']
            arr = np.array(full.crop((bx0, by0, bx1, by1)).convert('RGBA'))
            tip = tv.get('tip_src')
            tip_xy = (float(tip[0]) - bx0, float(tip[1]) - by0) if tip else None
            out[side] = rig.BoneArmTemplate(
                arr, int(tv['wrist_row']), float(tv['wrist_center']),
                style=rig.TYPE_ARM_STYLE, tip_xy=tip_xy)
        _BONE_ARM_TEMPLATES = out
    return _BONE_ARM_TEMPLATES


_HUG_ARM_TEMPLATES = None


def _hug_arm_templates(meta: dict) -> dict:
    """Curved hold-head templates: hand-drawn ``hug_rig`` paw at 0.80, shared style.

    Round 37 (兩隻手掌的拇指變形、線條順一下): the hold-head arm now uses its OWN
    hand-drawn hug paw (meta variant ``hug_rig``, baked by
    ``_build_loonbao_idle_assets.build_hug_rig_arms``): chubby palm, three short
    fingers fanning toward the head and a clean rounded thumb lobe on the face
    side — one continuous ink outline, no tucked-thumb curl stroke / no squashed
    wedge, wrist band identical to the reference sleeve cut. Falls back to the
    shared ``type`` sleeve for old meta files that do not ship the variant yet.
    """
    global _HUG_ARM_TEMPLATES
    if _HUG_ARM_TEMPLATES is None:
        out = {}
        for side in ('left', 'right'):
            variants = meta['arms'][side]['variants']
            tv = variants.get('hug_rig') or variants['type']
            full = Image.open(_IP_DIR / tv['file']).convert('RGBA')
            bx0, by0, bx1, by1 = tv['bbox']
            arr = np.array(full.crop((bx0, by0, bx1, by1)).convert('RGBA'))
            tip = tv.get('tip_src')
            tip_xy = (float(tip[0]) - bx0, float(tip[1]) - by0) if tip else None
            out[side] = rig.BoneArmTemplate(
                arr, int(tv['wrist_row']), float(tv['wrist_center']),
                style=rig.HUG_ARM_STYLE, tip_xy=tip_xy)
        _HUG_ARM_TEMPLATES = out
    return _HUG_ARM_TEMPLATES


_MOUSE_ARM_TEMPLATES = None


def _mouse_arm_templates(meta: dict) -> dict:
    """Straight mouse-control templates: shared two-bone rig on the drawn Q grip paw.

    Round 16: the paw comes from the dedicated ``mouse_rig`` variant art (built
    by ``_build_loonbao_idle_assets.build_mouse_rig_arms``): the original
    reference sleeve with a hand-drawn Q grip paw baked onto the wrist — wrist
    band collinear with the sleeve, three short fingers fanning OUTWARD of the
    cuff axis (round 17: away from the thumb / body centre, never curling in),
    thumb peeking out on the inner side, NO cap arc across the palm. The
    declared ``tip_src`` (middle fingertip contact point, canvas coords) keeps
    the fingertip exactly on the mouse button. Falls back to the shared ``type``
    sleeve for old meta files that do not ship the variant yet.
    """
    global _MOUSE_ARM_TEMPLATES
    if _MOUSE_ARM_TEMPLATES is None:
        out = {}
        for side in ('left', 'right'):
            variants = meta['arms'][side]['variants']
            tv = variants.get('mouse_rig') or variants['type']
            full = Image.open(_IP_DIR / tv['file']).convert('RGBA')
            bx0, by0, bx1, by1 = tv['bbox']
            arr = np.array(full.crop((bx0, by0, bx1, by1)).convert('RGBA'))
            tip = tv.get('tip_src')
            tip_xy = (float(tip[0]) - bx0, float(tip[1]) - by0) if tip else None
            out[side] = rig.BoneArmTemplate(
                arr, int(tv['wrist_row']), float(tv['wrist_center']),
                style=rig.MOUSE_ARM_STYLE, tip_xy=tip_xy)
        _MOUSE_ARM_TEMPLATES = out
    return _MOUSE_ARM_TEMPLATES


def _local_finger_deg_for_window(xf: QTransform, finger_win_deg: float) -> float:
    """Local angle-from-down (deg) that maps through rotation transform ``xf`` to ``finger_win_deg``."""
    q0 = xf.map(QPointF(0.0, 0.0))
    q1 = xf.map(QPointF(0.0, 1.0))
    a0 = math.degrees(math.atan2(q1.x() - q0.x(), q1.y() - q0.y()))
    q2 = xf.map(QPointF(math.sin(math.radians(10.0)), math.cos(math.radians(10.0))))
    a10 = math.degrees(math.atan2(q2.x() - q0.x(), q2.y() - q0.y()))
    k = (a10 - a0) / 10.0
    return float(finger_win_deg - a0) / (k if abs(k) > 1e-6 else 1.0)


def _window_finger_deg_for_local(xf: QTransform, finger_local_deg: float) -> float:
    """Inverse of ``_local_finger_deg_for_window``: window-space finger angle from local."""
    rad = math.radians(float(finger_local_deg))
    q0 = xf.map(QPointF(0.0, 0.0))
    q1 = xf.map(QPointF(math.sin(rad), math.cos(rad)))
    return math.degrees(math.atan2(q1.x() - q0.x(), q1.y() - q0.y()))

def _arm_out_style(st: dict, base: dict, side: str) -> dict:
    """Copy of a straight-arm style with the round-8 finger-splay anchors filled.

    * ``finger_out_center_x``: source-canvas x of the keyboard centre (prop is
      centred on the content box: 0.5*content_w), same space as the key target.
    * ``finger_out_rest_x``: source-canvas x of this side's resting fingertip so
      the outward splay fades out before the poke retract hands over to the rest
      artwork (no finger pop).
    """
    style = dict(base)
    style['arm_side'] = side   # Round 43: wrist miter clip needs the outer side
    cw = float(st['center_x']) / max(1e-6, float(_CENTER_FRAC))
    style['finger_out_center_x'] = ((0.5 * cw) - float(st['dx'])) / max(1e-6, float(st['scale']))
    try:
        style['finger_out_rest_x'] = float(st['arms'][side]['rest_tip_src'][0])
    except Exception:
        pass
    return style


def _type_shoulder_src(st: dict, side: str, style=None) -> list:
    """Round 45 (手臂再收進來一點點): typing shoulder anchor.

    The canonical skeleton shoulder stays the single source of truth for rest /
    mouse / hug; for the typing sleeve only, ``style['shoulder_in_src']`` tucks
    the anchor horizontally toward the body centre (left +x, right -x) so the
    sleeve root sits visibly INSIDE the torso contour instead of riding along
    it.  The paw target is unchanged, so the arm simply leans a hair more.
    """
    S = rig.skeleton_arm(st['meta'], side)['shoulder']
    sty = style if style is not None else rig.TYPE_ARM_STYLE
    try:
        sh = float(sty.get('shoulder_in_src', 0.0) or 0.0)
    except Exception:
        sh = 0.0
    if abs(sh) > 1e-6:
        S = [float(S[0]) + (sh if side == 'left' else -sh), float(S[1])]
    return S


def _shoulder_socket(st: dict, side: str):
    """Static original shoulder-root patch from the rest arm layer (round 11).

    Returns ``(QImage premultiplied, x0, y0, w, h)`` in full-canvas source
    pixels. Built from ``arm_left.png`` / ``arm_right.png`` (the untouched rest
    arm artwork that already blends under the chin shadow in rest pose): the
    top of the rest arm down to ~70 src px below the fixed shoulder S, with a
    smooth alpha fade over the last ~38 rows so it dissolves into the rig
    sleeve drawn on top of it.
    """
    S = rig.skeleton_arm(st['meta'], side)['shoulder']
    sx = float(S[0])
    rel = st['meta'].get('layers', {}).get('arm_left' if side == 'left' else 'arm_right')
    if not rel:
        rel = 'arm_left.png' if side == 'left' else 'arm_right.png'
    path = _IP_DIR / rel
    try:
        mtime = path.stat().st_mtime_ns
    except OSError:
        mtime = 0
    hit = _SHOULDER_SOCKET_CACHE.get(side)
    if hit is not None and hit[0] == mtime:
        return hit[1]
    arr = np.array(Image.open(path).convert('RGBA'))
    x0 = max(0, int(math.floor(sx - _SHOULDER_SOCKET_HALF_W)))
    x1 = min(arr.shape[1], int(math.ceil(sx + _SHOULDER_SOCKET_HALF_W)))
    y0 = max(0, int(round(_SHOULDER_SOCKET_Y_TOP)))
    y1 = min(arr.shape[0], int(round(_SHOULDER_SOCKET_Y_FADE1)) + 2)
    sub = arr[y0:y1, x0:x1].astype(np.float32) / 255.0
    yy = np.arange(y0, y1, dtype=np.float32)
    t = np.clip((yy - _SHOULDER_SOCKET_Y_FADE0)
                / max(1.0, float(_SHOULDER_SOCKET_Y_FADE1 - _SHOULDER_SOCKET_Y_FADE0)), 0.0, 1.0)
    keep = 1.0 - t * t * (3.0 - 2.0 * t)
    a = sub[..., 3:4] * keep[:, None, None]
    pm = np.concatenate([sub[..., :3] * a, a], axis=2)   # premultiplied
    u8 = np.clip(np.rint(pm * 255.0), 0, 255).astype(np.uint8)
    h, w = u8.shape[:2]
    img = QImage(u8.data, w, h, w * 4, QImage.Format_RGBA8888_Premultiplied).copy()
    entry = (mtime, (img, x0, y0, w, h))
    _SHOULDER_SOCKET_CACHE[side] = entry
    return entry[1]


def _draw_shoulder_socket(p: QPainter, st: dict, side: str) -> None:
    """Draw the static rest-arm shoulder root in the current arm painter space.

    Called BEFORE the rig sleeve image so the sleeve covers it: the socket fills
    the shoulder corner under the chin shadow (covering the torso's brown saddle
    at every arm angle) and its ink lines hand over to the sleeve outlines.
    """
    img, x0, y0, w, h = _shoulder_socket(st, side)
    scale = st['scale']
    dx, dy = st['dx'], st['dy']
    p.setRenderHint(QPainter.SmoothPixmapTransform, True)
    p.drawImage(QRectF(dx + x0 * scale, dy + y0 * scale, w * scale, h * scale), img)


def _arm_root_clip_len(bones, side):
    """Round 43 (肩膀不出身體外): centreline travel to clip, from the OUTER edge.

    The r42 window clipped only the first 8 src px from S to the body
    silhouette.  Whenever the sleeve's OUTER ink edge crosses the torso contour
    further than 8 px from S (every tilted key: the root corner sits 3-8 px
    outside the flank and the tube leaves the silhouette obliquely), the r42
    window left the outer line / corner poking out of the body contour
    (「手臂按鈕時依然肩膀出框」).

    Here the outer ink edge itself is traced from S outwards:
      * P0 outside the body (slimmer root corner pokes out) -> clip until the
        edge re-enters the silhouette (contour widens below the shoulder);
      * P0 inside (edge starts in the body) -> clip until the edge first
        leaves the silhouette.
    At that station the trim depth shrinks to zero continuously (two straight
    lines crossing), so the hard silhouette clip hands the outline over to the
    sleeve's own edge with no notch and no fade band.  Beyond it the arm is the
    normal topmost sprite.  Returns None when the outer edge never changes
    side (no clip needed).
    """
    try:
        if not bones or not side:
            return None
        pts = bones.get('pts')
        nrm = bones.get('normals')
        s_arc = bones.get('s_arc')
        if pts is None or nrm is None or s_arc is None:
            return None
        pts = np.asarray(pts, dtype=np.float64)
        nrm = np.asarray(nrm, dtype=np.float64)
        s_arc = np.asarray(s_arc, dtype=np.float64)
        if pts.ndim != 2 or s_arc.shape[0] != pts.shape[0] or pts.shape[0] < 3:
            return None
        hw0 = bones.get('sleeve_half_root_src')
        hw1 = bones.get('sleeve_half_width_src')
        if hw0 is None or hw1 is None:
            return None
        stot = max(1e-6, float(s_arc[-1]))
        t = np.clip(s_arc / stot, 0.0, 1.0)
        hw = float(hw0) + (float(hw1) - float(hw0)) * t
        sgn = 1.0 if side == 'right' else -1.0
        # Round 45: the rendered arm carries `outline_add_src` px of post-render
        # outline dilation beyond the template ink edge — probe the REAL outer
        # edge so the clip window releases exactly where the thick outline
        # re-enters the silhouette.
        oadd = float(bones.get('outline_add_src', 0.0) or 0.0)
        probe = pts + nrm * ((hw + 1.5 + oadd) * sgn)[:, None]
        sil = _body_silhouette()
        mh, mw = sil.shape[:2]
        xs = np.clip(np.rint(probe[:, 0]).astype(np.int32), 0, mw - 1)
        ys = np.clip(np.rint(probe[:, 1]).astype(np.int32), 0, mh - 1)
        ins = sil[ys, xs] >= 0.5
        first = bool(ins[0])
        flip = np.nonzero(ins != first)[0]
        if flip.size == 0:
            return None
        val = float(s_arc[int(flip[0])])
        # Round 43b: the root clip window must stay near the shoulder.  Keys
        # whose outer edge stays inside the torso all the way down (left KeyO
        # 441.8, KeyU 491.7, Digit0 424 …; right KeyR 102.4, KeyC 252.8 …) hit
        # their flip at/below the belly contour — using that as the window made
        # clip_root_outside_silhouette multiply the WHOLE arm by the soft body
        # silhouette and tore a translucent slit into the sleeve at the wrist.
        # A flip beyond ~60 src px means the root corner never pokes out -> the
        # plain 8 px fallback window is enough.
        if val > 60.0:
            return None
        return val
    except Exception:
        return None


def _clip_arm_root(arr_u8, rect, S_src, pts, bones=None, side=None):
    """Round 11b / 43: keep the sleeve root inside the body silhouette.

    Clips the sleeve to the body alpha along the centreline up to the station
    where its OUTER ink edge crosses the torso contour (round 43, see
    ``_arm_root_clip_len``; falls back to ``_ARM_ROOT_CLIP_LEN_SRC`` when the
    bone info is absent). Outside-body pixels in that window are cut to the
    silhouette (no long fade: the crossing itself releases the clip smoothly);
    the rest of the topmost sleeve keeps its full premultiplied RGBA at every
    angle. The body is rigidly rotated about the waist above _UPPER_RIGID_SRC_Y
    (=1000) together with the arm painter, so the source-space silhouette lines
    up with the warped torso in mouse-lean frames.
    """
    if arr_u8 is None or pts is None:
        return arr_u8
    root_len = _arm_root_clip_len(bones, side)
    if root_len is None:
        root_len = _ARM_ROOT_CLIP_LEN_SRC
    if root_len <= 1.0:
        return arr_u8
    return rig.clip_root_outside_silhouette(
        arr_u8, rect, _body_silhouette(), 0.0, 0.0, 1.0,
        (float(S_src[0]), float(S_src[1])), pts,
        fade_px=_ARM_ROOT_CLIP_FADE_PX, root_len_src=root_len)


_BODY_YELLOW_CACHE = None


def _body_yellow_mask() -> np.ndarray:
    """Source-canvas cover mask of the torso's yellow/orange chest fill.

    Excludes the white belly and dark line art. The mask is dilated + softly
    blurred so antialiased fill edge pixels are covered too, leaving no
    isolated dark outline specks at the shoulder root.
    """
    global _BODY_YELLOW_CACHE
    if _BODY_YELLOW_CACHE is None:
        rel = _load_meta()['layers']['body']
        arr = np.array(Image.open(_IP_DIR / rel).convert('RGBA'))
        r = arr[..., 0].astype(np.int16)
        g = arr[..., 1]
        b = arr[..., 2].astype(np.int16)
        # Everything opaque except the white belly / pale belly rim (shading,
        # orange shadow and dark line art all merge the root cleanly).
        whiteish = (r > 185) & (g > 175) & (b > 150) & ((r - b) < 45)
        cover = (arr[..., 3] > 180) & ~whiteish
        cover = cv2.dilate(cover.astype(np.uint8), np.ones((5, 5), np.uint8), iterations=1)
        _BODY_YELLOW_CACHE = cv2.GaussianBlur(cover.astype(np.float32), (0, 0), 1.2)
    return _BODY_YELLOW_CACHE


_BODY_BELLY_CACHE = None


def _body_belly_mask() -> np.ndarray:
    """Soft 0..1 source-canvas mask of the white belly.

    Round 10: NOT used by the straight arms anymore — hands/arms are always the
    topmost layer (see ``animation_rig.reveal_straight_arm_root``). Kept for
    tooling/tests that inspect the body art.
    """
    global _BODY_BELLY_CACHE
    if _BODY_BELLY_CACHE is None:
        rel = _load_meta()['layers']['body']
        arr = np.array(Image.open(_IP_DIR / rel).convert('RGBA'))
        r = arr[..., 0].astype(np.int16)
        g = arr[..., 1]
        b = arr[..., 2].astype(np.int16)
        whiteish = ((arr[..., 3] > 180) & (r > 185) & (g > 175) & (b > 150)
                    & ((r - b) < 45))
        _BODY_BELLY_CACHE = cv2.GaussianBlur(
            whiteish.astype(np.float32), (0, 0), 1.6).astype(np.float32)
    return _BODY_BELLY_CACHE


_BODY_SILHOUETTE_CACHE = None


def _body_silhouette() -> np.ndarray:
    """Soft 0..1 body silhouette (alpha incl. outline) in source-canvas coords.

    Round 10: NOT used by the straight arms anymore (tops layer always); kept
    for tooling/tests that inspect the body art.
    """
    global _BODY_SILHOUETTE_CACHE
    if _BODY_SILHOUETTE_CACHE is None:
        rel = _load_meta()['layers']['body']
        arr = np.array(Image.open(_IP_DIR / rel).convert('RGBA'))
        a = arr[..., 3].astype(np.float32) / 255.0
        _BODY_SILHOUETTE_CACHE = cv2.GaussianBlur(a, (0, 0), 1.0)
    return _BODY_SILHOUETTE_CACHE


_BODY_FILL_CACHE = None


def _body_fill_mask() -> np.ndarray:
    """Soft 0..1 body *fill* mask in source-canvas coords (ink outline excluded).

    Round 24: like ``_body_silhouette`` but without the body's own dark outline
    (lum < 110), so clipping a sleeve to it keeps the torso's ~12 px contour
    intact (the contour stays the visible shoulder line) instead of painting
    over the outline with yellow.
    """
    global _BODY_FILL_CACHE
    if _BODY_FILL_CACHE is None:
        rel = _load_meta()['layers']['body']
        arr = np.array(Image.open(_IP_DIR / rel).convert('RGBA')).astype(np.float32)
        a = arr[..., 3] / 255.0
        lum = 0.299 * arr[..., 0] + 0.587 * arr[..., 1] + 0.114 * arr[..., 2]
        ink = np.clip((110.0 - lum) / 40.0, 0.0, 1.0)
        _BODY_FILL_CACHE = cv2.GaussianBlur(
            (a * (1.0 - ink)).astype(np.float32), (0, 0), 1.0)
    return _BODY_FILL_CACHE


_BODY_INTERIOR_CACHE = None


def _body_interior_mask() -> np.ndarray:
    """Round 25: deep body-interior mask (0..1, source-canvas coords).

    1 everywhere deeper than the outer-contour ink band (``_BODY_CONTOUR_DEEP_SRC``
    src px inside the silhouette), 0 outside. Unioned with ``_body_fill_mask``
    in ``_arm_allow_mask`` it keeps the topmost typing arm opaque over the
    torso's INNER ink lines (belly rim, lap crease, leg seam) — the arm is a
    normal top-layer sprite there — while the outer contour band still clips
    the sleeve (round 24: no overhang, torso ink line = shoulder contour).
    """
    global _BODY_INTERIOR_CACHE
    if _BODY_INTERIOR_CACHE is None:
        rel = _load_meta()['layers']['body']
        arr = np.array(Image.open(_IP_DIR / rel).convert('RGBA'))
        solid = (arr[..., 3] > 127).astype(np.uint8)
        dist = cv2.distanceTransform(solid, cv2.DIST_L2, 5)
        m = np.clip((dist - _BODY_CONTOUR_DEEP_SRC) / _BODY_CONTOUR_DEEP_SOFT_SRC,
                    0.0, 1.0)
        _BODY_INTERIOR_CACHE = m.astype(np.float32)
    return _BODY_INTERIOR_CACHE


_BODY_HEAD_MASK_CACHE = None
_BODY_HEAD_MASK_SCALED: dict = {}
_BODY_HEAD_MASK_DILATE_SRC = 18


def _body_head_mask() -> np.ndarray:
    """Round 26: 0/1 mask of the HEAD (face + horn + the head's own ink outline).

    In ``body.png`` the head is its own ink-enclosed island: the shared fill
    component seeded inside the face (758, 560) and the horn (758, 300) stops
    at the chin/collar outline. Dilating it by ``_BODY_HEAD_MASK_DILATE_SRC``
    (18 src px > the 17 px ink line) and clipping to the body alpha adds the
    head's whole outline plus a hair of neck below the chin. Everything below
    that (torso, belly, lap, legs) stays out. Source-canvas coords.
    """
    global _BODY_HEAD_MASK_CACHE
    if _BODY_HEAD_MASK_CACHE is None:
        rel = _load_meta()['layers']['body']
        arr = np.array(Image.open(_IP_DIR / rel).convert('RGBA')).astype(np.float32)
        lum = 0.299 * arr[..., 0] + 0.587 * arr[..., 1] + 0.114 * arr[..., 2]
        solid = arr[..., 3] > 127
        fill = (solid & (lum >= 110.0)).astype(np.uint8)
        _n, labels = cv2.connectedComponents(fill, connectivity=4)
        head = ((labels == labels[560, 758])
                | (labels == labels[300, 758])).astype(np.uint8)
        r = int(_BODY_HEAD_MASK_DILATE_SRC)
        kern = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (2 * r + 1, 2 * r + 1))
        _BODY_HEAD_MASK_CACHE = cv2.dilate(head, kern) & solid.astype(np.uint8)
    return _BODY_HEAD_MASK_CACHE


def _body_head_mask_scaled(size: int) -> np.ndarray:
    """Cached soft 0..1 head mask resized to the scaled body layer (cp x cp)."""
    hit = _BODY_HEAD_MASK_SCALED.get(size)
    if hit is None:
        m = _body_head_mask().astype(np.float32)
        interp = cv2.INTER_AREA if size < m.shape[0] else cv2.INTER_LINEAR
        m = cv2.resize(m, (size, size), interpolation=interp)
        hit = cv2.GaussianBlur(m.astype(np.float32), (0, 0), 0.8)
        _BODY_HEAD_MASK_SCALED[size] = hit
    return hit


_KB_PROP_CFG_CACHE: dict = {}


def _keyboard_prop_cfg() -> dict:
    """props.keyboard from config.json (mtime-cached; defaults = stock layout)."""
    try:
        p = _ROOT / 'config.json'
        mt = p.stat().st_mtime
        hit = _KB_PROP_CFG_CACHE.get('cfg')
        if hit is not None and hit[0] == mt:
            return hit[1]
        raw = json.loads(p.read_text(encoding='utf-8'))
        kb = dict(_KB_PROP_DEFAULTS)
        kb.update(((raw.get('props') or {}).get('keyboard') or {}))
        _KB_PROP_CFG_CACHE['cfg'] = (mt, kb)
        return kb
    except Exception:
        return dict(_KB_PROP_DEFAULTS)


def _keyboard_alpha_src(st: dict) -> np.ndarray | None:
    """Keyboard prop alpha (0..1) resampled onto the source canvas.

    Mirrors main._draw_props (compensate_scale=False), the exact rect the shared
    prop layer draws: kw = round(content_w * scale_w), kh = round(window_h *
    scale_h), top-left = (round(x * content_w − kw/2), round(y * window_h − kh/2)).
    """
    kb = _keyboard_prop_cfg()
    try:
        path = _ROOT / str(kb.get('file', _KB_PROP_DEFAULTS['file']))
        alpha = Image.open(path).convert('RGBA').getchannel('A')
    except Exception:
        return None
    cw = float(st['center_x']) / _CENTER_FRAC
    wh = float(st['ground_y']) / _GROUND_FRAC
    kw = max(8, int(round(cw * float(kb.get('scale_w', 0.56)))))
    kh = max(6, int(round(wh * float(kb.get('scale_h', 0.102)))))
    left = round(float(kb.get('x', 0.5)) * cw - kw / 2.0)
    top = round(float(kb.get('y', 0.912)) * wh - kh / 2.0)
    ka = np.asarray(alpha.resize((kw, kh), Image.LANCZOS), dtype=np.float32) / 255.0
    h, w = _body_fill_mask().shape[:2]
    xs = (np.arange(w, dtype=np.float32) + 0.5) * st['scale'] + st['dx'] - left
    ys = (np.arange(h, dtype=np.float32) + 0.5) * st['scale'] + st['dy'] - top
    xi = np.rint(xs).astype(np.int32)
    yi = np.rint(ys).astype(np.int32)
    okx = (xi >= 0) & (xi < kw)
    oky = (yi >= 0) & (yi < kh)
    out = np.zeros((h, w), np.float32)
    if okx.any() and oky.any():
        out[np.ix_(oky, okx)] = ka[np.ix_(yi[oky], xi[okx])]
    return out


def _arm_allow_mask(st: dict) -> np.ndarray | None:
    """Source-canvas 0..1 allow mask for the typing sleeve:
    body fill ∪ deep body interior ∪ keyboard alpha.

    Round 25: the deep-interior term keeps the arm opaque over the torso's inner
    ink lines (belly rim / lap crease / leg seam) so the arm is a normal
    top-layer sprite across the belly & lap; the fill term (ink-excluded) keeps
    round 24's outer-contour clip so the sleeve never pokes past the silhouette.

    Round 27: used again — but ONLY by `_clip_arm_shoulder` for the sleeve ROOT
    / shoulder zone (the whole-sleeve clip `_clip_arm_sleeve` stays retired: the
    mask has a hole over the background between the torso and the keyboard's
    right half, which severed far-key arms).
    """
    hit = st.get('arm_allow_src')
    if hit is not None:
        return hit
    try:
        allow = np.maximum(_body_fill_mask(), _body_interior_mask())
        ka = _keyboard_alpha_src(st)
        if ka is not None:
            allow = np.maximum(allow, ka)
    except Exception:
        return None
    st['arm_allow_src'] = allow
    return allow


def _clip_arm_sleeve(arr_u8, rect, S_src, pts, allow):
    """Round 24 (肩部修整 + 按鍵時不出框): clip the typing sleeve to ``allow``.

    Pixels before the cuff (centreline travel proj < |S→pts[-1]| − 6 src px) are
    multiplied by the allow mask with a soft 6 px ramp; the cuff and the rigid
    paw (proj ≥ L − 6) stay untouched, so hands are never clipped.

    Round 27: RETIRED from the render path. Kept for tooling / tests only — it
    severed the sleeve on far keys (see `_draw_rig_arm`).
    """
    if arr_u8 is None or pts is None or allow is None:
        return arr_u8
    cp = np.asarray(pts, dtype=np.float64)
    sx, sy = float(S_src[0]), float(S_src[1])
    vx, vy = float(cp[-1][0]) - sx, float(cp[-1][1]) - sy
    L = float(math.hypot(vx, vy))
    if L < 1e-3:
        return arr_u8
    ux, uy = vx / L, vy / L
    x0, y0, w, h = [int(v) for v in rect]
    xs = np.arange(x0, x0 + w, dtype=np.float32) + 0.5
    ys = np.arange(y0, y0 + h, dtype=np.float32) + 0.5
    proj = ((xs - sx) * ux)[None, :] + ((ys - sy) * uy)[:, None]
    soft = max(1.0, float(_ARM_SLEEVE_CLIP_SOFT_SRC))
    wgt = np.clip((L - proj) / soft, 0.0, 1.0).astype(np.float32)
    mask = np.zeros((h, w), np.float32)
    H, W = allow.shape[:2]
    sx0, sy0 = max(0, x0), max(0, y0)
    sx1, sy1 = min(W, x0 + w), min(H, y0 + h)
    if sx1 > sx0 and sy1 > sy0:
        mask[sy0 - y0:sy1 - y0, sx0 - x0:sx1 - x0] = allow[sy0:sy1, sx0:sx1]
    keep = 1.0 - wgt * (1.0 - np.clip(mask, 0.0, 1.0))
    k8 = np.rint(keep * 255.0).astype(np.uint8)
    # Fast path: the whole pre-cuff half-plane is inside the allow mask (near /
    # middle keys whose sleeve stays on the torso) -> sleeve is untouched.
    if int(k8.min()) >= 255:
        return arr_u8
    # OpenCV SIMD uint8 multiply (0.1 ms vs 3.5 ms for the float32 round-trip);
    # per-channel rounding differs from float by at most 1 code value.
    k3 = np.ascontiguousarray(np.repeat(k8[:, :, None], 4, axis=2))
    return cv2.multiply(arr_u8, k3, scale=1.0 / 255.0)


def _arm_melt_inner_root(arr_u8, rect, S_src, pts):
    """Round 28: dissolve the typing sleeve's INNER (chest-facing) root edge.

    The rotated straight sleeve's squared root cap at S leaves its inner ink
    outline starting as a floating stub in the middle of the chest (the rest
    artwork's armpit line starts under the chin shadow instead). Here the
    inner half of the sleeve — the side of the chord S->pts[-1] that faces the
    body centre ``_ARM_INNER_BODY_REF_SRC`` — is faded out inside the body
    silhouette over the radial zone ``_ARM_INNER_MELT_ZONE_SRC`` = (d0, d1)
    from S (1 at d0, 0 at d1). Fill pixels are the same yellow as the chest so
    only the ink edge visibly softens: the line grows out of the yellow chest
    instead of starting with a hard cut. The OUTER ink edge and everything
    past d1 stay 100 % opaque (arm is the normal top-layer sprite, no mask,
    no fade band — the round-27 allow clip that notched the shoulder contour
    is gone).

    ``rect`` = (x0, y0, w, h) 1:1 source px of ``out``; ``pts`` = centreline;
    ``out`` is premultiplied RGBA uint8.
    """
    if arr_u8 is None or pts is None:
        return arr_u8
    cp = np.asarray(pts, dtype=np.float64)
    if cp.ndim != 2 or cp.shape[0] < 2:
        return arr_u8
    sx, sy = float(S_src[0]), float(S_src[1])
    kx, ky = float(cp[-1][0]) - sx, float(cp[-1][1]) - sy
    klen = math.hypot(kx, ky)
    if klen < 1e-3:
        return arr_u8
    rx_ref, ry_ref = _ARM_INNER_BODY_REF_SRC
    ref_cross = kx * (ry_ref - sy) - ky * (rx_ref - sx)
    if ref_cross < 0.0:
        kx, ky = -kx, -ky
    d0, d1 = _ARM_INNER_MELT_ZONE_SRC
    if d1 <= d0:
        return arr_u8
    sil = _body_silhouette()
    if sil is None:
        return arr_u8
    x0, y0, w, h = [int(v) for v in rect]
    xs = np.arange(x0, x0 + w, dtype=np.float32) + 0.5
    ys = np.arange(y0, y0 + h, dtype=np.float32) + 0.5
    px = xs[None, :] - np.float32(sx)
    py = ys[:, None] - np.float32(sy)
    d = np.sqrt(px * px + py * py).astype(np.float32)
    if float(d.min()) >= float(d1):
        return arr_u8
    signed = (np.float32(kx) * py - np.float32(ky) * px) * np.float32(1.0 / klen)
    inner = np.clip(signed / np.float32(max(1e-3, _ARM_INNER_MELT_SOFT_SRC)) + 0.5,
                    0.0, 1.0).astype(np.float32)
    t = np.clip((d - np.float32(d0)) / np.float32(max(1e-3, d1 - d0)),
                0.0, 1.0).astype(np.float32)
    zone = 1.0 - (t * t * (np.float32(3.0) - np.float32(2.0) * t))
    mh, mw = sil.shape[:2]
    fx = np.broadcast_to((xs - 0.5)[None, :], (h, w)).astype(np.float32)
    fy = np.broadcast_to((ys - 0.5)[:, None], (h, w)).astype(np.float32)
    x0i = np.floor(fx).astype(np.int32); y0i = np.floor(fy).astype(np.int32)
    ax = (fx - x0i).astype(np.float32); ay = (fy - y0i).astype(np.float32)
    x0c = np.clip(x0i, 0, mw - 1); x1c = np.clip(x0i + 1, 0, mw - 1)
    y0c = np.clip(y0i, 0, mh - 1); y1c = np.clip(y0i + 1, 0, mh - 1)
    s00 = sil[y0c, x0c]; s01 = sil[y0c, x1c]; s10 = sil[y1c, x0c]; s11 = sil[y1c, x1c]
    silv = (s00 * (1 - ax) + s01 * ax) * (1 - ay) + (s10 * (1 - ax) + s11 * ax) * ay
    keep = (1.0 - zone * inner * silv).astype(np.float32)
    k8 = np.rint(keep * 255.0).astype(np.uint8)
    if int(k8.min()) >= 255:
        return arr_u8
    k3 = np.ascontiguousarray(np.repeat(k8[:, :, None], 4, axis=2))
    return cv2.multiply(arr_u8, k3, scale=1.0 / 255.0)


def _clip_arm_shoulder(arr_u8, rect, S_src, pts, allow=None):
    """Round 28 (按鍵時肩膀圖層): shoulder step for the typing sleeve.

    Round 27's allow-mask clip (proj <= 72 × allow, fade over 32 px) notched
    the shoulder outline wherever the rotated sleeve's outer line sits 1-2 px
    outside the torso contour (the allow mask excludes body.png's own ink
    band). The typing sleeve is now drawn WHOLE as the normal top-layer sprite
    again — no allow clip, no proj fade band — and only the armpit is melted:
    ``_arm_melt_inner_root`` dissolves the inner ink edge inside the chest so
    the inner outline flows out from under the chin shadow. ``allow`` is kept
    in the signature for callers / tooling and is intentionally unused.
    """
    return _arm_melt_inner_root(arr_u8, rect, S_src, pts)


def _type_arm_pose(S, T, hand_len, angle_deg):
    """Axi-style continuous limb: fixed shoulder, palm ends exactly at T."""
    a = math.radians(angle_deg)
    return {
        'S': (float(S[0]), float(S[1])),
        'wrist': (float(T[0] - math.sin(a) * hand_len),
                  float(T[1] - math.cos(a) * hand_len)),
        'angle': float(angle_deg),
    }


def _type_contact_offset(st: dict, side: str, code: str | None,
                         angle_deg: float, scale: float,
                         hand_scale: float | None = None) -> tuple[float, float]:
    """Lateral offset from palm-tip centre to the selected digit's real tip.

    The palm texture's three finger lobes sit at different x positions, so
    aiming the palm centre at a keycap would let the chosen finger land beside
    it. Subtracting this offset from the palm target (``K - offset``) puts the
    pressing finger tip exactly on the key centre.
    """
    if not code:
        return 0.0, 0.0
    sk = (st.get('type_skin') or {}).get(side) or {}
    meta = sk.get('meta') or {}
    fcs = meta.get('finger_centers') or []
    if not fcs:
        return 0.0, 0.0
    fi = _type_finger_index(code, side, len(fcs))
    hs = _TYPE_HAND_SCALE if hand_scale is None else float(hand_scale)
    off = (float(fcs[fi]) - float(meta.get('wrist_center', 0.0))) * float(scale) * hs
    a = math.radians(float(angle_deg))
    return off * math.cos(a), -off * math.sin(a)


def _type_finger_index(code, side, n):
    """Map a real key to one of the n front finger lobes (Axi finger rules)."""
    try:
        import hand_animation as ha
        fi = int(ha.finger_for(str(code or ''), side))
    except Exception:
        fi = 1
    if side == 'right':
        fi -= 1
    return max(0, min(n - 1, fi))


def _draw_type_arm(p: QPainter, st: dict, A: dict, side: str, dx: float, dy: float,
                   scale: float, S: tuple, T: tuple, press: float = 0.0,
                   code: str | None = None, angle_deg: float | None = None,
                   bend_px: float | None = None, finger_flex: float = 0.20,
                   hand_scale: float | None = None, pin_root: bool = True,
                   skin: dict | None = None, keyframe_bone: bool = True) -> None:
    """Draw a reference sleeve arm on the shared straight-bone rig.

    Keyboard typing and dizzy hold-head do NOT call this anymore: both use
    ``animation_rig.BoneArmTemplate`` (fixed shoulder S, C1 curved elbow path,
    rigid wrist/paw inverse solve). Kept for non-keyboard straight-bone callers.
    """
    sk = skin if skin is not None else (st.get('type_skin') or {}).get(side)
    if not sk:
        return
    meta = sk['meta']
    h = int(sk['h'])
    wr = int(meta['wrist_row'])
    kx = float(scale)
    hand_scale = _TYPE_HAND_SCALE if hand_scale is None else float(hand_scale)
    hand_len = (h - 1 - wr) * kx * hand_scale
    if angle_deg is None:
        # Small natural wrist tilt toward the key, clamped like Axi.
        angle_deg = max(-8.0, min(8.0, (float(T[0]) - float(S[0])) * 0.18))
    pose = _type_arm_pose(S, T, hand_len, angle_deg)
    fcs = meta['finger_centers']
    presses = [0.0] * len(fcs)
    pr = max(0.0, min(1.0, float(press or 0.0)))
    if pr > 0.001 and code:
        presses[_type_finger_index(code, side, len(fcs))] = pr
    if bend_px is None:
        bend_px = -_TYPE_ELBOW_OUT_PX
    side_sign = 1 if side == 'left' else -1
    if keyframe_bone:
        out, rect = rig.keyframe_bone_limb(
            sk['src'], sk['centers'], meta, pose['S'], pose['wrist'],
            side_sign, presses, kx, hand_scale, pose['angle'],
            _TYPE_SKIN_QUALITY, float(finger_flex),
            sleeve_scale=_TYPE_SLEEVE_SCALE)
    else:
        out, rect = rig.skin_user_limb(
            sk['src'], sk['centers'], meta, pose['S'], pose['wrist'], side_sign,
            presses, kx, hand_scale, float(bend_px), pose['angle'],
            _TYPE_SKIN_QUALITY, float(finger_flex), 1.0 if pin_root else 0.0)
    if keyframe_bone and _TYPE_SHOULDER_FADE_PX > 0.01:
        # Seamless shoulder: root over flat yellow torso fill merges into torso;
        # over white belly / background the arm stays fully opaque.
        out = rig.hide_limb_root_in_mask(
            out, rect, pose['S'], pose['wrist'], _body_yellow_mask(),
            dx, dy, scale, _TYPE_SHOULDER_FADE_PX)
    rx, ry, rw, rh = rect
    img = _qimage_from_premult(out)
    p.drawImage(QRectF(float(rx), float(ry), float(rw), float(rh)),
                img, QRectF(img.rect()))


def _draw_mouse_arm(p: QPainter, st: dict, A: dict, side: str, dx: float, dy: float,
                    scale: float, S: tuple, T: tuple, lean_dir: float,
                    reach: float = 1.0, ang_body: float = 0.0, xf_arm=None,
                    state: dict | None = None) -> None:
    """Straight mouse arm with rigid original paw via shared BoneArmTemplate.

    Same bone-anchor contract as typing (meta.skeleton fixed shoulder, ONE
    ruler-straight sleeve whose length stretches without thickening, rigid
    original paw at fixed 0.80 scale that NEVER flexes or skins). ``T`` is the
    fingertip target in local unleaned canvas pixels; the paw rotation is solved
    so its cuff axis continues the straight arm (fingers land slightly outward on
    the mouse button; ``lean_dir`` only feeds the legacy hint / lean compensation).
    """
    tpl = _mouse_arm_templates(st['meta'])[side]
    S_src = rig.skeleton_arm(st['meta'], side)['shoulder']
    K_src = ((float(T[0]) - float(dx)) / scale, (float(T[1]) - float(dy)) / scale)
    if xf_arm is None:
        xf_local = QTransform()
        wx, wy = st['center_x'], st['waist_y']
        xf_local.translate(wx, wy)
        if abs(ang_body) > 1e-4:
            xf_local.rotate(ang_body)
        xf_local.translate(-wx, -wy)
    else:
        xf_local = xf_arm
    out_style = _arm_out_style(st, rig.MOUSE_ARM_STYLE, side)
    # Round 16: the Q grip paw has its wrist bend baked in, so the shared rig
    # aligns the cuff to the straight chord itself (no forced finger angle).
    arr_u8, (x0, y0), bones = tpl.render(
        S_src, K_src, side, press=0.0, style=out_style)
    # Straight sleeve: the paw rotation (hence the real window finger angle) is
    # solved from the chord so the cuff continues the arm with zero kink; log
    # the ACTUAL angle instead of the old fixed-outward hint.
    finger_win = _window_finger_deg_for_local(xf_local, bones['finger_deg'])
    h_im, w_im = arr_u8.shape[:2]
    # Round 14 (胳肢窩線條收一些): draw ONLY the topmost rig arm — no static
    # shoulder socket any more (its rest-arm ink lines crossed the tube's own
    # outlines into a 十/X right at the armpit). Short root-cap ramp + hard
    # silhouette clip of the ramp window keep the root inside the torso contour.
    if out_style.get('root_cap'):
        # Round 38: closed capsule shoulder root already built into the
        # template render — draw it as-is on the topmost layer.
        pass
    else:
        arr_u8 = rig.reveal_straight_arm_root(
            arr_u8, (x0, y0, w_im, h_im), tuple(float(v) for v in S_src),
            bones.get('pts'), pad_px=_ARM_ROOT_PAD_PX, fade_px=_ARM_ROOT_FADE_PX)
        arr_u8 = _clip_arm_root(arr_u8, (x0, y0, w_im, h_im), S_src, bones.get('pts'), bones, side)
    img = QImage(arr_u8.data, w_im, h_im, w_im * 4,
                 QImage.Format_RGBA8888_Premultiplied).copy()
    p.setRenderHint(QPainter.SmoothPixmapTransform, True)
    p.drawImage(QRectF(dx + x0 * scale, dy + y0 * scale,
                       w_im * scale, h_im * scale), img)
    if isinstance(state, dict):
        state['last_bone_rig'] = {
            'S': tuple(float(v) for v in bones['S']),
            'E': tuple(float(v) for v in bones['E']),
            'W': tuple(float(v) for v in bones['W']),
            'K': tuple(float(v) for v in bones['K']),
            'tip_actual': tuple(float(v) for v in bones['tip_actual']),
            'target_effective': tuple(float(v) for v in bones['target_effective']),
            'finger_deg': float(bones['finger_deg']),
            'window_finger_deg': float(finger_win),
            'hand_scale': float(bones['hand_scale_effective']),
            'kappa_max': float(bones['kappa_max']),
            'mode': 'mouse',
            'roi': (int(x0), int(y0), int(w_im), int(h_im)),
            'rgba_premult': arr_u8.copy(),
        }


def _doze_head_over_arms(P: dict) -> bool:
    """Round 26: is the doze nod dropping the head onto the resting arms?

    User: 「龙包打瞌睡的时候头的图层在上面，现在他头点下去的时候被手遮住了」.
    Once the nod offset actually moves the head (same |nod| > 0.05 threshold as
    the body warp in ``_render_back``) the resting arm sprites must yield to
    the head instead of covering the chin / cheeks.
    """
    if not P.get('dozing'):
        return False
    return abs(float(P.get('nod_px') or 0.0)) > 0.05


def _rest_arm_under_doze_head(st: dict, side: str, P: dict):
    """Rest-arm QImage with the pixels under the nodded head faded out.

    The body (whole head riding the nod) is already painted in ``_render_back``;
    the resting arms are painted later in ``_render_front``. During the doze nod
    the head comes down over the arm tops, so the arm sprite is multiplied by
    (1 - warped head mask), using the very same inverse map as the body warp:
    head + its own ink outline stay on top of the hands, the arm disappears
    behind the head and reappears below the chin. ``None`` when nothing has to
    be cut (mask empty / shape mismatch).
    """
    pm = st['arm_pix'][side]['rest']
    ang = _lean_angle(st, P)
    nod = float(P.get('nod_px') or 0.0)
    hm = _warped_head_mask(st, ang, nod, P.get('nod_band'))
    if hm is None or hm.size == 0 or float(hm.max()) <= 0.0:
        return None
    img = pm.toImage().convertToFormat(QImage.Format_RGBA8888_Premultiplied)
    w, h = img.width(), img.height()
    bpl = img.bytesPerLine()
    buf = np.frombuffer(img.constBits(), np.uint8, count=bpl * h)
    arr = buf.reshape(h, bpl)[:, :w * 4].reshape(h, w, 4).astype(np.float32)
    if hm.shape != (h, w):
        hm = cv2.resize(hm.astype(np.float32), (w, h), interpolation=cv2.INTER_LINEAR)
    keep = np.clip(1.0 - hm, 0.0, 1.0)[..., None]
    out = np.clip(arr * keep + 0.5, 0.0, 255.0).astype(np.uint8)
    return QImage(out.data, w, h, w * 4, QImage.Format_RGBA8888_Premultiplied).copy()


def _arm_mode_resolve(pet, st: dict, side: str, P: dict) -> dict:
    """Round 39: one arm's mode/target resolution (typing poke / mouse / rest).

    Shared by ``_draw_rig_arm`` (the painter) and ``_arm_draw_priority`` (the
    round-39 draw-order sort) so both always agree on which arm is active.
    """
    typing_pose = bool(P.get('typing_pose'))
    mouse_w = float(P.get('mouse_w', 0.0))
    mouse_side = P.get('mouse_side')
    mouse_pt = P.get('mouse_pt')
    mode = None
    target = None
    press = 0.0
    type_code = None
    idle_tinfo = None
    if typing_pose:
        tinfo = (getattr(pet, '_type_targets', None) or {}).get(side)
        if tinfo and tinfo.get('active') and tinfo.get('target'):
            mode = 'type'
            target = tinfo['target']
            type_code = tinfo.get('code')
            hp = getattr(pet, 'hand_press', None)
            if isinstance(hp, dict):
                try:
                    press = max(0.0, min(1.0, float(hp.get(side, 0.0) or 0.0)))
                except Exception:
                    press = 0.0
            if press <= 0.001:
                try:
                    press = max(0.0, min(1.0, float(tinfo.get('press', 0.0) or 0.0)))
                except Exception:
                    press = 0.0
    if mode is None and not P.get('typing') and not typing_pose \
            and (P.get('idle_type_targets') or {}).get(side):
        idle_tinfo = P['idle_type_targets'][side]
        if idle_tinfo.get('active') and idle_tinfo.get('target'):
            mode = 'type'
            target = idle_tinfo['target']
            type_code = idle_tinfo.get('code')
            try:
                press = max(0.0, min(1.0, float(idle_tinfo.get('press', 0.0) or 0.0)))
            except Exception:
                press = 0.0
    if (mode is None and mouse_side == side and mouse_pt is not None
            and mouse_w > 0.02):
        mode = 'mouse'
        target = mouse_pt

    # Round 15 (手的长度要有限制，按不到的就不按了): a typing key farther than
    # TYPE_ARM_STYLE['max_reach_src'] from this arm's fixed shoulder is simply not
    # pressed — the arm stays at rest (or keeps retracting an earlier poke) instead
    # of stretching across the whole body to slam a far key.
    if mode == 'type' and target is not None:
        _cap = float(rig.TYPE_ARM_STYLE.get('max_reach_src', 0.0) or 0.0)
        if _cap > 0.0:
            _s0 = _type_shoulder_src(st, side, rig.TYPE_ARM_STYLE)
            _kx = (float(target[0]) - float(st['dx'])) / float(st['scale'])
            _ky = (float(target[1]) - float(st['dy'])) / float(st['scale'])
            if math.hypot(_kx - float(_s0[0]), _ky - float(_s0[1])) > _cap:
                mode = None
                target = None
                type_code = None
                idle_tinfo = None
                press = 0.0
    return {'mode': mode, 'target': target, 'press': press,
            'code': type_code, 'idle': idle_tinfo}


def _arm_draw_priority(pet, st: dict, side: str, P: dict) -> int:
    """Round 39 (手變長時請保持圖層在上面，不然會破面): arm layer order.

    resting arm = 0, mouse arm = 1, stretching typing arm = 2.  The active
    reaching arm is always painted AFTER the resting arm, so a long poke that
    crosses the body is never tucked under the other (resting) arm's artwork.
    A retracting poke (``tp`` still set) keeps priority 2 until it reaches rest.
    """
    r = _arm_mode_resolve(pet, st, side, P)
    if r['mode'] == 'type':
        return 2
    states = pet.__dict__.get('_loonbao_arm_state') or {}
    state = states.get(side)
    if isinstance(state, dict) and isinstance(state.get('tp'), dict):
        return 2
    if r['mode'] == 'mouse':
        return 1
    return 0


def _draw_rig_arm(pet, p: QPainter, st: dict, side: str, now: float, P: dict) -> None:
    """One Loonbao arm pivoting at the shoulder.

    * Rest: original arm artwork drawn untouched (three fingers in front +
      thumb tucked behind the palm).
    * Mouse: body leans slightly from the waist (hips planted, head rigid);
      the original four-finger hand is kept intact and laid on the moving mouse
      top, only the plain sleeve tube adjusts length between shoulder and wrist.
    * Typing: shared skeletal anchors + straight sleeve centreline
      (animation_rig.BoneArmTemplate, TYPE_ARM_STYLE): fixed canonical shoulder
      S from meta.skeleton, ONE ruler-straight sleeve S -> W_sleeve (手都不要弯曲),
      wrist anchor W solved rigidly so the original paw fingertip lands on the
      target keycap K, paw rotation solved so the cuff continues the arm (zero
      wrist kink). One key -> one hand; mouse + typing -> mouse arm keeps working
      while the other hand reaches any key. One tap = ONE poke: the paw darts to
      the key and retracts to the rest fingertip (see the poke block below).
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

    _res = _arm_mode_resolve(pet, st, side, P)
    mode = _res['mode']
    target = _res['target']
    press = _res['press']
    type_code = _res['code']
    idle_tinfo = _res['idle']

    p.save()
    # Arms follow body lean/tilt but never the doze nod: only the head nods.
    _apply_waist_rigid(p, st, ang_body, 0.0)

    # Shared local painter transform matching _apply_waist_rigid(p, st, ang_body, 0.0).
    xf_arm = QTransform()
    wx, wy = st['center_x'], st['waist_y']
    xf_arm.translate(wx, wy)
    if abs(ang_body) > 1e-4:
        xf_arm.rotate(ang_body)
    xf_arm.translate(-wx, -wy)

    states = pet.__dict__.setdefault('_loonbao_arm_state', {})
    state = states.get(side)
    if not isinstance(state, dict):
        state = states[side] = {'w': 0.0, 'x': rest_win[0], 'y': rest_win[1],
                                't': now, 'mode': None}
    dt = min(0.1, max(0.001, now - state.get('t', now)))
    state['t'] = now

    # ---- Typing poke (round 7: 鍵盤是點一下就伸一次手) ------------------------
    # One key tap = ONE quick reach out to the keycap, tap, then retract back to
    # the original rest fingertip (the paw never parks on the keyboard).  The
    # paw tip K is animated with eased follow in the unleaned LOCAL canvas space:
    # rest tip -> key while the channel is active, key -> rest tip after release.
    rest_local = (dx + rest_src[0] * scale, dy + rest_src[1] * scale)
    tp = state.get('tp')
    K_local_override = None
    if mode == 'type' and target is not None:
        if not isinstance(tp, dict):
            tp = {'x': rest_local[0], 'y': rest_local[1], 'press': 0.0}
            state['tp'] = tp
        tgt_local = _win_to_local(xf_arm, (float(target[0]), float(target[1])))
        kin = rig.ease(_TYPE_POKE_IN_K, dt)
        tp['x'] += (tgt_local[0] - tp['x']) * kin
        tp['y'] += (tgt_local[1] - tp['y']) * kin
        tp['press'] += (float(press) - tp['press']) * rig.ease(_TYPE_POKE_PRESS_K, dt)
        K_local_override = (tp['x'], tp['y'])
        press = tp['press']
    elif mode is None and isinstance(tp, dict):
        kout = rig.ease(_TYPE_POKE_OUT_K, dt)
        tp['x'] += (rest_local[0] - tp['x']) * kout
        tp['y'] += (rest_local[1] - tp['y']) * kout
        tp['press'] += (0.0 - tp['press']) * rig.ease(_TYPE_POKE_PRESS_K, dt)
        if math.hypot(tp['x'] - rest_local[0],
                      tp['y'] - rest_local[1]) <= _TYPE_POKE_REST_EPS:
            state['tp'] = None      # fully retracted -> rest artwork takes over
        else:
            mode = 'type'
            target = (tp['x'], tp['y'])
            K_local_override = (tp['x'], tp['y'])
            press = tp['press']

    if mode is None:
        state['mode'] = None
        state['w'] = 0.0
        state['last_bone_rig'] = None
        state['last_pose_node'] = None
        # Round 26: while the doze nod drops the head onto the resting arms the
        # head stays on top — cut the arm sprite under the nodded head mask.
        arm_img = (_rest_arm_under_doze_head(st, side, P)
                   if _doze_head_over_arms(P) else None)
        if arm_img is None:
            p.drawPixmap(QPointF(dx, dy), st['arm_pix'][side]['rest'])
        else:
            p.drawImage(QPointF(dx, dy), arm_img)
        p.restore()
        return

    if state.get('mode') != mode:
        state['mode'] = mode
        state['w'] = 0.0
    kp = rig.ease(24.0 if mode == 'type' else 16.0, dt)
    state['x'] += (float(target[0]) - state['x']) * kp
    state['y'] += (float(target[1]) - state['y']) * kp
    state['w'] = state.get('w', 0.0) + (1.0 - state.get('w', 0.0)) * rig.ease(20.0, dt)
    wgt = max(0.0, min(1.0, state.get('w', 0.0)))

    if mode == 'mouse':
        state['last_pose_node'] = None
        state['tp'] = None
        wgt = max(0.0, min(1.0, state.get('w', 0.0)))
        wgt *= max(0.0, min(1.0, mouse_w))
        # Mouse prop is drawn by main.py in unleaned window coords; invert the exact
        # waist-lean transform so fingertip lands on the drawn left mouse button.
        T = _win_to_local(xf_arm, (state['x'], state['y']))
        nat = (dx + rest_src[0] * scale, dy + rest_src[1] * scale)
        T = (nat[0] + (T[0] - nat[0]) * wgt, nat[1] + (T[1] - nat[1]) * wgt)
        _draw_mouse_arm(p, st, A, side, dx, dy, scale, S, T, lean_dir, wgt,
                        ang_body=ang_body, xf_arm=xf_arm, state=state)
        p.restore()
        return

    # Typing: straight-sleeve skeletal rig (animation_rig.BoneArmTemplate).
    # Fixed canonical shoulder S (meta.skeleton), ONE ruler-straight sleeve
    # S -> W_sleeve (手都不要弯曲, kappa == 0), rigid original paw scaled 0.88 whose
    # fingertip lands on target keycap K.  Round 39 (手指是平的往下方向): the paw
    # keeps the rest artwork's flat downward orientation (finger_deg == 0.0) at
    # every key; only the sleeve aims at the key and the bent wrist is closed by
    # the ball-joint cap (no wrist kink / no broken face at any reach length).
    if K_local_override is not None:
        K_local = K_local_override
    else:
        K_local = _win_to_local(xf_arm, (float(target[0]), float(target[1])))
    K_src = ((K_local[0] - dx) / scale, (K_local[1] - dy) / scale)
    S_src = _type_shoulder_src(st, side, rig.TYPE_ARM_STYLE)
    tpl = _bone_arm_templates(st['meta'])[side]
    out_style = _arm_out_style(st, rig.TYPE_ARM_STYLE, side)
    type_fd = 0.0 if out_style.get('force_finger_deg') else None
    arr_u8, (x0, y0), bones = tpl.render(S_src, K_src, side, press=press,
                                         style=out_style, finger_deg=type_fd)
    finger_win = _window_finger_deg_for_local(xf_arm, bones['finger_deg'])
    h_im, w_im = arr_u8.shape[:2]
    # Round 14 (胳肢窩線條收一些): the topmost rig arm is drawn alone — the
    # round-11 shoulder socket is gone (its rest-arm ink lines crossed the
    # tube's outlines into a 十/X at the armpit) — with the short root-cap ramp
    # and the hard silhouette clip of that ramp window.
    if out_style.get('root_cap'):
        # Round 38 (手要在圖層最上面): the template now carries a closed
        # capsule shoulder root (rounded cap + ink rim). It is drawn EXACTLY
        # as rendered on the topmost layer — no root alpha ramp, no
        # silhouette clip, no inner-ink melt — so the arm visibly overlaps
        # the chin / body outline instead of looking tucked behind the head.
        pass
    else:
        arr_u8 = rig.reveal_straight_arm_root(
            arr_u8, (x0, y0, w_im, h_im), tuple(float(v) for v in S_src),
            bones.get('pts'), pad_px=_ARM_ROOT_PAD_PX, fade_px=_ARM_ROOT_FADE_PX)
        arr_u8 = _clip_arm_root(arr_u8, (x0, y0, w_im, h_im), S_src, bones.get('pts'), bones, side)
        arr_u8 = _clip_arm_shoulder(arr_u8, (x0, y0, w_im, h_im), S_src,
                                    bones.get('pts'), _arm_allow_mask(st))
    img = QImage(arr_u8.data, w_im, h_im, w_im * 4,
                 QImage.Format_RGBA8888_Premultiplied).copy()
    p.setRenderHint(QPainter.SmoothPixmapTransform, True)
    p.drawImage(QRectF(dx + x0 * scale, dy + y0 * scale,
                       w_im * scale, h_im * scale), img)
    state['last_pose_node'] = type_code
    state['last_bone_rig'] = {
        'S': tuple(float(v) for v in bones['S']),
        'E': tuple(float(v) for v in bones['E']),
        'W': tuple(float(v) for v in bones['W']),
        'K': tuple(float(v) for v in bones['K']),
        'tip_actual': tuple(float(v) for v in bones['tip_actual']),
        'target_effective': tuple(float(v) for v in bones['target_effective']),
        'finger_deg': float(bones['finger_deg']),
        'window_finger_deg': float(finger_win),
        'hand_scale': float(bones['hand_scale_effective']),
        'upper_len': float(bones['upper_len']),
        'forearm_len': float(bones['forearm_len']),
        'kappa_max': float(bones['kappa_max']),
        'mode': mode,
        'roi': (int(x0), int(y0), int(w_im), int(h_im)),
        'rgba_premult': arr_u8,
    }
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
    'yummy': ('eyes_happy', 'mouth_yummy_tongue'),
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


_DIZZY_RAISE_SEC = 0.42
_DIZZY_TURN_PERIOD = 0.58
_DIZZY_TURNS = 2.0
_DIZZY_SPIN_SEC = _DIZZY_TURN_PERIOD * _DIZZY_TURNS
_DIZZY_HOLD_SEC = _DIZZY_RAISE_SEC + _DIZZY_SPIN_SEC + 0.28
_DIZZY_SWAY_DEG = 5.5
_DIZZY_BOB_PX = 4.0


def _dizzy_state(pet, now: float) -> tuple[bool, float]:
    """Mouse shaken continuously for >3s -> two-loop spun-out episode."""
    state, dt = _dt_state(pet, '_loonbao_dizzy_state', now)
    if getattr(pet, '_loonbao_force_dizzy', False):
        state['shake_t'] = 3.2
        state['hold_until'] = now + 1.0
        return True, 1.0
    hold_until = state.get('hold_until', 0.0)
    if hold_until and now >= hold_until and state.get('shake_t', 0.0) >= 3.0:
        # One finite episode = raise + two full loops + settle. Afterwards the
        # pet returns to normal and needs another full 3s shake to trigger.
        state['shake_t'] = 0.0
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
        if state['shake_t'] >= 3.0 and now >= state.get('hold_until', 0.0):
            state['hold_start'] = now  # keyframe 0 of the raised-arms hold
            state['hold_until'] = now + _DIZZY_HOLD_SEC
    elif now - state.get('last_move', now) > 0.30:
        state['shake_t'] = 0.0
    on = now < state.get('hold_until', 0.0)
    return bool(on), float(rig.smoothstep(max(0.0, min(1.0, (state.get('hold_until', 0.0) - now) / 0.25))))


def _dizzy_spin_phase(pet, now: float) -> float:
    """0..4π: two full circular wobbles after the arms finish raising."""
    if getattr(pet, '_loonbao_force_dizzy', False):
        return float(getattr(pet, '_loonbao_force_dizzy_phase', 0.0))
    state = pet.__dict__.get('_loonbao_dizzy_state') or {}
    start = state.get('hold_start')
    if start is None:
        return 0.0
    u = max(0.0, min(1.0, (now - float(start) - _DIZZY_RAISE_SEC) / _DIZZY_SPIN_SEC))
    return u * _DIZZY_TURNS * 2.0 * math.pi


def _expression_state(pet, st: dict, now: float, dozing: bool, sleep_deep: float,
                      speaking: float, music: float, dizzy: bool,
                      lid: float = 0.0, wake_t: float = -1.0) -> dict:
    """Expression layers authored on the original 龙宝坐姿 face grid.

    Selection is delegated to :mod:`loonbao_expression` (text moods + work
    scenes + text-driven visemes). Awake eyes stay fully open except for a
    quick blink; doze (round 30: gradual lid 80 % -> 100 %) and the two-frame
    wake-up animation use the procedural eyes via ``procedural_eyes``.
    """
    return lbe.resolve_expression(
        pet, now, dozing=dozing, sleep_deep=sleep_deep, speaking=speaking,
        music=music, dizzy=dizzy, lid=lid, wake_t=wake_t)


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

    # Loonbao-only idle choreography info (hug / look / whistle / think).
    idle_action = str(getattr(pet, 'idle_action', 'rest') or 'rest')
    idle_info = getattr(pet, '_loonbao_idle_info', None)
    if idle_action in lidle.IDLE_ACTIONS and not signing and not dozing:
        if not isinstance(idle_info, dict) or idle_info.get('action') != idle_action:
            try:
                idle_elapsed = max(0.0, float(getattr(pet, '_loonbao_idle_elapsed', 0.0) or 0.0))
            except Exception:
                idle_elapsed = 0.0
            idle_info = lidle.state_for(idle_action, idle_elapsed,
                                        getattr(pet, '_loonbao_idle_cfg', None))
            try:
                pet._loonbao_idle_info = idle_info
            except Exception:
                pass
    else:
        idle_info = None
    idle_typing_raw = None
    # Idle 'think' pantomime typing is ONLY for pure idle moments. Real typing
    # (even a single key) or active mouse operation must never have a second
    # fake hand pulled onto the keyboard / stolen from the mouse.
    if isinstance(idle_info, dict) and idle_info.get('action') == 'think' \
            and idle_info.get('phase') == 'type' \
            and not typing and not mouse and not getattr(pet, '_typing_active', False):
        idle_typing_raw = idle_info.get('typing')
    idle_typing_active = bool(idle_typing_raw and any(
        (idle_typing_raw.get(s) or {}).get('active') for s in ('left', 'right')))
    idle_crossed_w = float(idle_info.get('crossed_w') or 0.0) if isinstance(idle_info, dict) else 0.0
    idle_crossed_w = max(0.0, min(1.0, idle_crossed_w))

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
    # 聽音樂（與阿蜥共用同一套規則 animation_rig.music_sway_degrees /
    # music_nod_wave）：身體左右搖擺＋節拍點頭；振幅按顯示身高比例換算；
    # 龍寶坐在地上，搖擺換算成繞腳底支點的小角度旋轉（頭部位移與阿蜥一致）。
    music_nod = 0.0
    if music > 0.04 and not dozing:
        mc = pet.cfg.get('music_dance', {}) if isinstance(getattr(pet, 'cfg', None), dict) else {}
        char_h = float(st.get('char_h', 199.0))
        radius = max(40.0, st['ground_y'] - st['eye_mid'][1])
        m_phase = float(getattr(pet, 'music_phase', 0.0) or 0.0)
        sway_deg += rig.music_sway_degrees(float(mc.get('sway_px', 7.0)), char_h, radius, m_phase) * music
        nod_amp = float(mc.get('nod_px', 9.0)) * char_h / float(rig.AXI_REF_BODY_H)
        music_nod = rig.music_nod_wave(
            now, music_t=music,
            beat_sync=bool(mc.get('beat_sync', True)),
            beat_tracker=bool(getattr(pet, 'beat_tracker', None)),
            nod_hit_at=float(getattr(pet, 'nod_hit_at', -999.0) or -999.0),
            nod_beat_interval=float(getattr(pet, 'nod_beat_interval', 0.68) or 0.68),
            nod_phase=float(getattr(pet, 'music_nod_phase', 0.0) or 0.0),
            nod_px=nod_amp, nod_up_ratio=float(mc.get('nod_up_ratio', 1.0)), px_scale=1.0)

    # Sleep progression (dozing only): round 30 — eyes slowly close
    # (80 % at 1st nod peak -> 100 % at 2nd nod peak), after the 4th nod the
    # deep-sleep pose takes over: head drooped + slightly tilted + slow breathing.
    sleep_t, sleep_deep = _sleep_state(pet, now, dozing)
    nod_px = (_doze_nod(st, sleep_t, sleep_deep, _sleep_nods(pet)) if dozing else 0.0) + music_nod
    if dozing:
        sway_deg += _SLEEP_TILT_DEG * sleep_deep
        if sleep_deep > 0.0:
            char_h = float(st.get('char_h', 199.0))
            t_deep = _sleep_nods(pet) * _DOZE_NOD_PERIOD
            breath_ph = max(0.0, sleep_t - t_deep) * (2.0 * math.pi / _SLEEP_BREATH_PERIOD)
            breath = math.sin(breath_ph)
            nod_px += char_h * (_SLEEP_DROOP_FRAC + _SLEEP_BREATH_FRAC * breath) * sleep_deep
            sway_deg += _SLEEP_BREATH_DEG * sleep_deep * breath
    # Round 30: wake-up animation clock (two frames then back to normal).
    wake_t = _wake_state(pet, now, dozing)

    # Reach-to-mouse keyframes: mouse hand stays on the moving mouse even
    # while the other single hand is typing the whole keyboard.
    mouse_pt, mouse_side, lean_dir = _mouse_target(pet, st)
    mouse_ok = bool(mouse and not idle_typing_active
                    and idle_crossed_w < 0.5 and not signing and not dozing)
    mouse_w = _mouse_pose(pet, now, mouse_ok)
    lean_px = 0.0
    if mouse_w > 0.01:
        lean_px = lean_dir * mouse_w
    lean_deg = lean_px * _MOUSE_LEAN_DEG

    idle_type_targets = {}
    if idle_typing_raw:
        for side in ('left', 'right'):
            ti = idle_typing_raw.get(side) or {}
            if not ti.get('active'):
                continue
            code = str(ti.get('code') or ('KeyJ' if side == 'left' else 'KeyF'))
            target = _idle_key_target(pet, st, side, code)
            try:
                press = max(0.0, min(1.0, float(ti.get('press', 0.0) or 0.0)))
            except Exception:
                press = 0.0
            idle_type_targets[side] = {'active': True, 'target': target,
                                       'press': press, 'code': code}
    idle_type_active = bool(idle_type_targets)

    gaze = _gaze_state(pet, st, now, w, h, dozing, signing)
    # Round 30 wake-up animation: frame 0 looks left, frame 1 looks right
    # (same left/right glance amount as the idle look sweep).
    wake_frame = -1
    if 0.0 <= wake_t < _WAKE_TOTAL_S and not signing:
        wake_frame = min(_WAKE_FRAMES - 1, int(wake_t / _WAKE_FRAME_S))
        gaze = ((-0.85, 0.0) if wake_frame == 0 else (0.85, 0.0))
    lid = _lid_cover(pet, now, dozing, sleep_t)
    tail_angle, tail_side = _tail_state(pet, st, now, typing_pose, music)
    P = {
        'w': w, 'h': h, 'content_w': content_w,
        'speaking': speaking, 'current': current,
        'typing': typing, 'typing_pose': typing_pose, 'mouse': mouse,
        'mouse_active': mouse_ok, 'mouse_w': mouse_w, 'mouse_pt': mouse_pt,
        'mouse_side': mouse_side, 'mouse_lean_dir': lean_dir,
        'music': music, 'signing': signing, 'dozing': dozing,
        'sleep_t': sleep_t, 'sleep_deep': sleep_deep, 'nod_px': nod_px,
        'wake_t': wake_t, 'wake_frame': wake_frame,
        'bob': bob, 'sway_deg': sway_deg, 'lean_px': lean_px, 'lean_deg': lean_deg,
        'gaze': gaze, 'lid': lid, 'tail_angle': tail_angle, 'tail_side': tail_side,
        'idle_action': idle_action, 'idle_info': idle_info,
        'idle_crossed_w': idle_crossed_w,
        'idle_type_targets': idle_type_targets,
        'idle_type_active': idle_type_active,
        'mouth_scale': (float(idle_info.get('mouth_scale') or 1.0)
                        if isinstance(idle_info, dict) else 1.0),
        'bulb': (idle_info.get('bulb') if isinstance(idle_info, dict) else None),
    }
    dizzy, dizzy_w = _dizzy_state(pet, now)
    dizzy_raise = 1.0
    if dizzy_w > 0.01 and not dozing:
        # Two full circular wobbles of body + head together, then settle upright.
        phase = _dizzy_spin_phase(pet, now)
        sway_deg += math.sin(phase) * _DIZZY_SWAY_DEG * dizzy_w
        nod_px += (math.cos(phase) - 1.0) * _DIZZY_BOB_PX * dizzy_w
        if getattr(pet, '_loonbao_force_dizzy', False):
            dizzy_raise = max(0.0, min(1.0, float(
                getattr(pet, '_loonbao_force_dizzy_raise', 1.0))))
        else:
            stt = pet.__dict__.get('_loonbao_dizzy_state') or {}
            start = stt.get('hold_start')
            if start is not None:
                dizzy_raise = float(rig.smoothstep(max(0.0, min(
                    1.0, (now - float(start)) / _DIZZY_RAISE_SEC))))
    P['dizzy'] = dizzy
    P['dizzy_w'] = dizzy_w
    P['sway_deg'] = sway_deg
    P['nod_px'] = nod_px
    # Round 23: doze nods move the WHOLE head (band 1016 -> 1060); the dizzy
    # bob keeps its legacy r13 band so that animation is untouched.
    # 聽音樂的節拍點頭同樣整顆頭一起上下（與打瞌睡同一條整頭帶，不能只動半張臉）。
    P['nod_band'] = ((_DOZE_NOD_RIGID_SRC_Y, _DOZE_NOD_FIXED_SRC_Y) if (dozing or (music_nod > 0.01 and dizzy_w <= 0.01))
                     else (_DIZZY_NOD_RIGID_SRC_Y, _DIZZY_NOD_FIXED_SRC_Y))
    # Exit fades dw 1->0; fold it into raise so the same keyframe rig lowers
    # the paws smoothly back to rest instead of freezing then popping.
    P['dizzy_raise'] = dizzy_raise * dizzy_w
    P['expr'] = _expression_state(pet, st, now, dozing, sleep_deep, speaking, music,
                                  dizzy, lid, wake_t)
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
    nod = float(P.get('nod_px') or 0.0)
    if abs(nod) > 1e-4:
        p.translate(0.0, nod)


def _draw_drool(p: QPainter, st: dict, weight: float, now: float):
    """Doze drool from the right mouth corner, looping bigger <-> smaller.

    Drawn inside the rigid head transform (painter already in window coords),
    so the drool follows the dozing head nod and tilt. ``weight`` fades it in
    as dozing begins; ``now`` drives a smooth 0..1..0 size pulse so the stream
    and tip droplet continuously swell and shrink.
    """
    if weight <= 0.04:
        return
    scale = st['scale']
    dx, dy = st['dx'], st['dy']
    pulse = 0.5 - 0.5 * math.cos(now * (2.0 * math.pi / _DOZE_DROOL_PERIOD))
    length = (18.0 + 58.0 * pulse) * scale
    width = max(2.0, (4.6 + 4.6 * pulse) * scale)
    # Right mouth corner of mouth_doze.png (src coords on the 1536 grid).
    x0 = dx + 812.0 * scale
    y0 = dy + 867.0 * scale
    p.save()
    p.setRenderHint(QPainter.Antialiasing, True)
    p.setOpacity(max(0.0, min(1.0, weight)))
    path = QPainterPath()
    path.moveTo(x0, y0)
    path.cubicTo(x0 + 0.6 * scale, y0 + length * 0.42,
                 x0 + 2.4 * scale, y0 + length * 0.78,
                 x0 + 1.2 * scale, y0 + length)
    edge = QColor(96, 168, 190, 235)
    body = QColor(188, 232, 240, 240)
    hi = QColor(250, 255, 255, 235)
    for pen, wd in ((edge, width + 1.6), (body, width), (hi, max(0.7, width * 0.30))):
        pen_obj = QPen(pen)
        pen_obj.setWidthF(wd)
        pen_obj.setCapStyle(Qt.RoundCap)
        pen_obj.setJoinStyle(Qt.RoundJoin)
        p.setPen(pen_obj)
        p.setBrush(Qt.NoBrush)
        if pen is hi:
            hp = QPainterPath()
            hp.moveTo(x0 - width * 0.20, y0 + length * 0.14)
            hp.lineTo(x0 + 0.6 * scale - width * 0.20, y0 + length * 0.78)
            p.drawPath(hp)
        else:
            p.drawPath(path)
    # Growing / shrinking droplet at the tip.
    tipx = x0 + 1.2 * scale
    tipy = y0 + length + width * 0.30
    p.setPen(QPen(edge, max(0.8, width * 0.24)))
    p.setBrush(body)
    p.drawEllipse(QPointF(tipx, tipy), width * 0.92, width * 1.05)
    p.setPen(Qt.NoPen)
    p.setBrush(hi)
    p.drawEllipse(QPointF(tipx - width * 0.22, tipy - width * 0.24),
                  max(0.4, width * 0.22), max(0.5, width * 0.26))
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


def _draw_idle_bulb(p: QPainter, st: dict, bulb: dict) -> None:
    """Pop-in / settle / gentle bob / fade-out for the think-idea lightbulb.

    Called inside the rigid head transform (window coords), so it follows the
    head rotation but keeps its own elastic pop scale and small bob.
    """
    pm = _expr_pm(st, 'idea_bulb')
    if pm is None or not isinstance(bulb, dict):
        return
    try:
        age = float(bulb.get('age', 0.0))
        life = float(bulb.get('life', 1.5))
    except Exception:
        return
    if age < 0.0 or age > life:
        return
    if age < 0.13:
        u = max(0.0, age) / 0.13
        alpha = min(1.0, u * 1.4)
        sc = 0.45 + 0.55 * rig.smoothstep(u)
    elif age < 0.26:
        u = (age - 0.13) / 0.13
        alpha = 1.0
        sc = 1.0 + 0.16 * math.sin(math.pi * u)
    elif age < 0.44:
        u = (age - 0.26) / 0.18
        alpha = 1.0
        sc = 1.0 + 0.035 * (1.0 - rig.smoothstep(u))
    else:
        alpha = 1.0
        sc = 1.0 + 0.016 * math.sin(age * 6.2)
    if age > life - 0.32:
        alpha *= max(0.0, min(1.0, (life - age) / 0.32))
    alpha = max(0.0, min(1.0, alpha))
    if alpha <= 0.01:
        return
    dx, dy, scale = st['dx'], st['dy'], st['scale']
    cx = dx + 1036.0 * scale
    bob = 5.0 * math.sin(age * 4.6)
    cy = dy + (382.0 + bob) * scale
    wobble = 3.0 * math.sin(age * 3.0)
    p.save()
    p.setRenderHint(QPainter.SmoothPixmapTransform, True)
    p.translate(cx, cy)
    p.rotate(wobble)
    p.scale(sc, sc)
    p.translate(-cx, -cy)
    p.setOpacity(alpha)
    p.drawPixmap(QPointF(dx, dy), pm)
    p.restore()


def _draw_crossed_arms(p: QPainter, st: dict, alpha: float, P: dict) -> None:
    """Folded-arms idle layer, following the same waist rigid transform as arms."""
    a = max(0.0, min(1.0, float(alpha)))
    if a <= 0.005:
        return
    p.save()
    _apply_waist_rigid(p, st, _lean_angle(st, P), 0.0)
    p.setOpacity(a)
    p.drawPixmap(QPointF(st['dx'], st['dy']), st['arm_pix']['crossed'])
    p.restore()


def _render_back(pet, p: QPainter, st: dict, P: dict):
    ang = _lean_angle(st, P)
    nod = float(P.get('nod_px') or 0.0)
    # Tail and hips stay planted; only the torso/upper body leans or nods.
    _draw_tail(p, st, P['tail_angle'], P.get('tail_side', 1.0))
    # Hand-held sign (board + raised yellow arm) sits behind the body; the
    # grip paw is drawn in front after the face layers below.
    _draw_loonbao_sign(pet, p, st, front=False)
    if abs(ang) > 0.04 or abs(nod) > 0.05:
        warped = _warp_body_image(st, ang, nod, P.get('nod_band'))
        p.drawImage(QPointF(st['dx'], st['dy']), warped)
    else:
        p.drawPixmap(QPointF(st['dx'], st['dy']), st['body'])
    ex = P.get('expr') or {'eyes': 'eyes_open', 'mouth': 'mouth_neutral', 'stars': None}
    # Round 47 (頭與面部表情同一個最上層圖層，永遠比手高一層): in the full scene
    # the whole head group (head pixels of body.png + eyes + cheek + mouth +
    # drool + stars + fx + bulb) is deferred to `_render_top_head`, which is
    # painted AFTER arms / props by render_loonbao.  stage='back' still draws
    # the face here so shift-change staging frames stay unchanged.
    if not P.get('_head_on_top'):
        # Face layers follow the same rigid waist rotation/nod as the undeformed head.
        p.save()
        _apply_waist_rigid(p, st, ang, nod)
        if ex.get('procedural_eyes'):
            # Round 30: doze-off (gradual lid 0 -> 0.8 -> 1.0) and the two-frame
            # wake-up animation use the procedural eyes (base + iris + sweeping
            # eyelid + lash arc) at the exact eye_lid of this frame.
            gz = P.get('gaze') or (0.0, 0.0)
            _draw_eyes(pet, p, st, (float(gz[0]), float(gz[1])),
                       float(ex.get('eye_lid', 0.0)))
        else:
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
            msc = float(P.get('mouth_scale') or 1.0)
            if abs(msc - 1.0) > 1e-3:
                mcx = st['dx'] + 778.0 * st['scale']
                mcy = st['dy'] + 858.0 * st['scale']
                p.save()
                p.translate(mcx, mcy)
                p.scale(msc, msc)
                p.translate(-mcx, -mcy)
                p.drawPixmap(QPointF(st['dx'], st['dy']), mouthpm)
                p.restore()
            else:
                p.drawPixmap(QPointF(st['dx'], st['dy']), mouthpm)
        if P.get('dozing'):
            drool_w = float(rig.smoothstep(min(1.0, max(0.0, float(P.get('sleep_t') or 0.0) / 0.6))))
            _draw_drool(p, st, drool_w, float(P.get('now') or 0.0))
        starpm = _expr_pm(st, ex['stars']) if ex.get('stars') else None
        if starpm is not None:
            p.drawPixmap(QPointF(st['dx'], st['dy']), starpm)
        _draw_expression_fx(p, st, ex, float(P.get('now') or 0.0))
        if P.get('bulb'):
            _draw_idle_bulb(p, st, P['bulb'])
        p.restore()
    # Sign grip (yellow paw on the pole) in front of the face/body, fixed in
    # window coordinates exactly like Axi's front claw-sign layer.
    _draw_loonbao_sign(pet, p, st, front=True)


# Legacy skinned-arm keyframe tips; round 12 mirrors HUG_ARM_STYLE's extra reach
# (head_sides 482/1054,594 + 6 px outward, 42 px up) so both codepaths agree.
_DIZZY_TIP_SRC = {'left': (476.0, 552.0), 'right': (1060.0, 552.0)}
_DIZZY_INWARD_DEG = 22.0
_DIZZY_PALM_TAIL = 67.0


def _dizzy_arm_keyframe(side, t, tail=_DIZZY_PALM_TAIL,
                        rest_tip=None, hold_tip=None, shoulder=None):
    """Wrist path + wrist angle keyframes for raising both paws to the head.

    The wrist swings outward around the FIXED canonical shoulder while the
    palm rotates the SAME direction, so the continuous skin mesh cannot crease
    mid-raise. At hold the wrists turn inward so the compact little palms cup
    the head sides. ``rest_tip`` / ``hold_tip`` come from the IP's unified
    skeleton metadata, not from per-animation anchors.
    Returns (wrist_x, wrist_y, angle_deg) in canvas source pixels.
    """
    u = max(0.0, min(1.0, float(t)))
    sign = -1.0 if side == 'left' else 1.0
    if rest_tip is None:
        rest_tip = (578.0, 1231.0) if side == 'left' else (965.0, 1230.0)
    if hold_tip is None:
        hold_tip = _DIZZY_TIP_SRC[side]
    tail = float(tail)  # sleeve wrist -> palm tip, reference canvas px
    hold_ang = sign * (180.0 + _DIZZY_INWARD_DEG)
    ha_rad = math.radians(hold_ang)
    hold_wrist = (hold_tip[0] - math.sin(ha_rad) * tail,
                  hold_tip[1] - math.cos(ha_rad) * tail)
    # Rest: palm hangs down (angle 0), so wrist is tail px above rest tip.
    rest_wrist = (rest_tip[0], rest_tip[1] - tail)
    # Sweep the wrist around the FIXED canonical shoulder in polar coordinates
    # (down -> outward side -> up to the head side). Radius only grows
    # (arm stretches, never shortens or thickens), so mid-raise frames keep a
    # full straight arm instead of collapsing into a stub near the shoulder.
    if shoulder is None:
        shoulder = rig.skeleton_arm(_load_meta(), side)['shoulder']
    S = (float(shoulder[0]), float(shoulder[1]))
    rest_wrist = (rest_tip[0], rest_tip[1] - tail)
    rv = (rest_wrist[0] - S[0], rest_wrist[1] - S[1])
    hv = (hold_wrist[0] - S[0], hold_wrist[1] - S[1])
    r0 = max(1.0, math.hypot(rv[0], rv[1]))
    r1 = max(r0, math.hypot(hv[0], hv[1]))
    p0 = math.atan2(rv[0], rv[1])
    p1 = math.atan2(hv[0], hv[1])
    # Pick the wrap that sweeps outward on this side (never across the belly).
    while p1 - p0 > math.pi:
        p1 -= 2.0 * math.pi
    while p1 - p0 < -math.pi:
        p1 += 2.0 * math.pi
    if side == 'left' and p1 > p0:
        p1 -= 2.0 * math.pi
    if side == 'right' and p1 < p0:
        p1 += 2.0 * math.pi
    us = u * u * (3.0 - 2.0 * u)
    phi = p0 + (p1 - p0) * us
    rad = r0 + (r1 - r0) * us
    wx = S[0] + rad * math.sin(phi)
    wy = S[1] + rad * math.cos(phi)
    # Palm turns later than the wrist lift (cubic ease), so mid-raise the hand
    # hangs/trails along the forearm instead of pointing sideways or folding.
    ang_u = us * u
    return wx, wy, hold_ang * ang_u


def _dizzy_hold_offset_src(st: dict, ang: float, nod: float):
    """Head-bone nod translation expressed in the torso-frame source px.

    Body warp (``_warp_body_image``) moves the rigid head — rows above
    ``_DIZZY_NOD_RIGID_SRC_Y`` (780, top of the head incl. ``head_sides``) —
    by ``nod`` *window* px along the SOURCE (torso-frame) y axis: in
    ``_body_warp_map`` the nod is subtracted from ``py`` AFTER the waist
    rotation has been undone, so in the torso frame the head displacement is
    simply ``(0, nod / scale)`` src px, and it is the painter's waist rotation
    that turns it into the on-screen direction.
    ``_draw_dizzy_arms`` paints in the torso frame (waist rotation, no nod)
    so the sleeve root stays welded to the shoulder/armpit on the body; to
    make the palm ride the head instead, its target is pre-shifted by that
    torso-frame displacement. Only the paw end moves.

    Round 36: the old formula ``R(-ang)·(0, nod)/scale`` rotated the offset a
    second time. When the pet also leaned (mouse lean 12° + dizzy sway 5.5°
    = ±17.5°), the head really moved R(ang)·(0, nod) on screen while the paw
    was sent straight up — up to ~14 src px off; the RIGHT paw ended up too
    far right, leaving a background sliver between the right arm and the
    cheek. ``ang`` is kept in the signature for callers/tests.
    """
    s = float(st['scale'])
    if abs(float(nod)) <= 1e-4:
        return (0.0, 0.0)
    return (0.0, float(nod) / s)


def _draw_dizzy_arms(p: QPainter, st: dict, alpha: float, P: dict) -> None:
    """Curved hold-head arms cupping the head sides from the fixed skeleton shoulders.

    Uses the shared curved ``BoneArmTemplate`` rig (same unified skeleton
    ``meta.skeleton`` shoulder as rest/typing/mouse/sign — shoulders NEVER move):
    the sleeve leaves the fixed shoulder, swings OUTSIDE the cheek and curves up
    along the side of the head so it never cuts straight across the face/chin.
    The rigid original paw (scale 0.80, never enlarged) lands its fingertips on
    the round-12 hold target (head_sides + small reach offset: 手可以稍微長些)
    pointing up-inward to hug the head.

    Round 12 (手圖層在上，連接處注意): the arms are the TOPMOST layer — no
    ``merge_root_behind_torso`` masking any more (it hid the sleeve behind the
    torso/cheek and made the arm look cut off at the shoulder). Same top-layer
    contract as typing / mouse: fully opaque tube past the tiny root-cap ramp
    (``reveal_straight_arm_root`` pad 0 / fade 12). Unlike the typing/mouse
    arms there is NO ``_clip_arm_root`` silhouette trim here: the hug sleeve
    leaves the fixed shoulder upward inside the torso contour, so the rest is
    already inside the body, while the trim's 22 px fade left a pale smudge /
    gap right where the arm's outer contour meets the torso contour (肩部連接
    處破面). With the plain root ramp the arm outline flows straight into the
    torso outline at every raise angle. No shoulder socket either: the raised
    sleeve itself covers the shoulder corner, while the rest-arm socket patch
    would leave a stray floating ink dash on the chest beside the sleeve.

    Round 13 (暈頭轉向 — 兩端分開的骨骼): the shoulder end and the paw end belong
    to two different bones and are solved separately every frame:
      * shoulder / armpit end → torso bone: painter uses the waist rigid
        transform WITHOUT the doze/dizzy head nod (``nod=0``), so the sleeve
        root always stays welded to the shoulder on the body (胳肢窩不脫開);
      * paw end → head bone: the hold target is shifted by the head's nod
        displacement expressed in the torso frame (``_dizzy_hold_offset_src``),
        so the palms keep hugging the head while it bobs and sways;
      * the single-arc rig re-solves S → moved K each frame (length, elbow
        swing and curvature adapt), instead of sliding the whole pasted arm
        layer rigidly with the head.

    Round 14 (手臂與身體連接處下移些，固定錨點，不要裂開 + 胳肢窩線條收一些):
      * the fixed anchor S is ``rig.hug_shoulder(meta, side)`` = canonical
        shoulder dropped by ``HUG_ARM_STYLE['hug_anchor_drop_src']`` (50 src px,
        still above the rigid waist zone y<=1000 so it rotates 1:1 with the
        torso) — the sleeve/torso junction now sits lower on the shoulder and
        stays put every frame;
      * ``rig.hide_hug_inner_root`` melts the sleeve's INNER half inside the
        torso silhouette over the radial fade zone so its inner ink edge does
        not cut across the chest — the outer ink edge keeps melting straight
        into the torso contour (no gap / step at the junction).
    """
    a = max(0.0, min(1.0, float(alpha)))
    if a <= 0.005:
        return
    raise_w = max(0.0, min(1.0, float(P.get('dizzy_raise', 1.0))))
    ang = _lean_angle(st, P)
    nod = float(P.get('nod_px') or 0.0)
    hold_off = _dizzy_hold_offset_src(st, ang, nod)
    p.save()
    # Torso frame (rotation only): the shoulder root stays on the body; the
    # head nod is applied to the paw target via hold_off instead of translating
    # the whole arm layer (that used to slide the shoulder root off the armpit).
    _apply_waist_rigid(p, st, ang, 0.0)
    p.setOpacity(a)
    dx, dy, scale = st['dx'], st['dy'], st['scale']
    tpls = _hug_arm_templates(st['meta'])
    style = rig.HUG_ARM_STYLE
    sil = _body_silhouette()
    for side in ('left', 'right'):
        S_src = tuple(float(v) for v in rig.hug_shoulder(st['meta'], side, style))
        K_src, finger_deg, elbow_offset = rig.hug_bone_params(
            st['meta'], side, raise_w, style=style, hold_offset=hold_off)
        arr_u8, (x0, y0), bones = tpls[side].render(
            S_src, K_src, side, style=style,
            finger_deg=finger_deg, elbow_offset=elbow_offset)
        h_im, w_im = arr_u8.shape[:2]
        arr_u8 = rig.reveal_straight_arm_root(
            arr_u8, (x0, y0, w_im, h_im), S_src, bones.get('pts'),
            pad_px=_ARM_ROOT_PAD_PX, fade_px=_ARM_ROOT_FADE_PX)
        arr_u8 = rig.hide_hug_inner_root(
            arr_u8, (x0, y0, w_im, h_im), sil, S_src, K_src, side,
            style['hug_inner_hide_zone_src'][side])
        img = QImage(arr_u8.data, w_im, h_im, w_im * 4,
                     QImage.Format_RGBA8888_Premultiplied).copy()
        p.setRenderHint(QPainter.SmoothPixmapTransform, True)
        p.drawImage(QRectF(dx + x0 * scale, dy + y0 * scale,
                           w_im * scale, h_im * scale), img)
    p.restore()


def _render_front(pet, p: QPainter, st: dict, P: dict, now: float):
    # Arms apply the same waist rigid transform themselves; hips stay fixed.
    # While the sign is up, the raised yellow sign-arm replaces the resting
    # right arm (same rule as Axi's normal_arm_opacity -> 0).
    signing = (getattr(pet, 'sign_state', 'hidden') != 'hidden'
               and P.get('signing') and _sign_assets() is not None)
    cw = float(P.get('idle_crossed_w') or 0.0)
    dw = float(P.get('dizzy_w') or 0.0)
    dr = float(P.get('dizzy_raise', 1.0))
    if signing or P.get('dozing'):
        cw = 0.0
        dw = 0.0
    # Round 39 (手變長時請保持圖層在上面，不然會破面): paint the resting arm
    # first, then the mouse arm, then the stretching typing arm LAST so a long
    # reach across the body is never tucked under the other arm's artwork.
    arm_order = sorted(('left', 'right'),
                       key=lambda s: (_arm_draw_priority(pet, st, s, P),
                                      0 if s == 'left' else 1))
    if dw > 0.005:
        # The skinned hold-head arms are the one and only arm layer while
        # dizzy (no old-arm crossfade -> no double outlines / tearing).
        _draw_dizzy_arms(p, st, 1.0, P)
        # raise=0 rest pose is the same continuous skin arm used by typing,
        # so the swap at dw->0 lines up with the normal rest arms.
    elif cw > 0.005:
        # Cross-fade: rest arms fade out while folded arms fade in.
        if cw < 0.995:
            p.save()
            p.setOpacity(max(0.0, 1.0 - cw))
            for side in arm_order:
                if side == 'right' and signing:
                    continue
                _draw_rig_arm(pet, p, st, side, now, P)
            p.restore()
        _draw_crossed_arms(p, st, cw, P)
    else:
        for side in arm_order:
            if side == 'right' and signing:
                continue
            _draw_rig_arm(pet, p, st, side, now, P)
    _draw_notes(pet, p, st, now, P)


_HEAD_TOP_PATCH_CACHE: dict = {}


def _head_top_patch(st: dict, P: dict):
    """Round 47: body.png pixels belonging to the HEAD (face + horn + outline)
    in the exact warped space of `_warp_body_image`, premultiplied RGBA.

    Painted after arms/props as the topmost group together with every facial
    expression layer.  The mask is the same `_body_head_mask` used by round 26;
    it is multiplied into premultiplied channels so anti-aliased head edges
    stay clean.  Rest pose (no lean / nod) is cached per body pixmap.
    """
    w, h = st['body'].width(), st['body'].height()
    ang = _lean_angle(st, P)
    nod = float(P.get('nod_px') or 0.0)
    band = P.get('nod_band')
    warped = abs(ang) > 0.04 or abs(nod) > 0.05
    key = (st['body'].cacheKey(), w, h)
    if not warped:
        hit = _HEAD_TOP_PATCH_CACHE.get(key)
        if hit is not None:
            return hit
        img = st['body'].toImage().convertToFormat(
            QImage.Format_RGBA8888_Premultiplied)
    else:
        img = _warp_body_image(st, ang, nod, band).convertToFormat(
            QImage.Format_RGBA8888_Premultiplied)
    hm = _warped_head_mask(st, ang, nod, band)
    bpl = img.bytesPerLine()
    buf = np.frombuffer(img.constBits(), np.uint8, count=bpl * h)
    arr = buf.reshape(h, bpl)[:, :w * 4].reshape(h, w, 4).astype(np.float32)
    if hm.shape != (h, w):
        hm = cv2.resize(hm.astype(np.float32), (w, h),
                        interpolation=cv2.INTER_LINEAR)
    out = np.clip(arr * hm[..., None] + 0.5, 0.0, 255.0).astype(np.uint8)
    q = QImage(out.data, w, h, w * 4,
               QImage.Format_RGBA8888_Premultiplied).copy()
    if not warped:
        _HEAD_TOP_PATCH_CACHE[key] = q
    return q


def _render_top_head(pet, p: QPainter, st: dict, P: dict):
    """Round 47: the single TOPMOST layer group = head + ALL facial expression
    layers (eyes -> cheek -> mouth -> drool -> stars -> fx -> bulb).

    User: 「頭與面部表情的所有圖層是同一個層級(且設置在最上方)，比手還要上
    一層」.  So this is painted after `_render_front` (rest arms / typing /
    mouse / hug arms / notes) and after props: a shoulder, sleeve or paw can
    NEVER cover the face again — during doze nods, deep-sleep droop, dizzy
    hug-head hands, or any expression preview.
    """
    p.drawImage(QPointF(st['dx'], st['dy']), _head_top_patch(st, P))
    ang = _lean_angle(st, P)
    nod = float(P.get('nod_px') or 0.0)
    ex = P.get('expr') or {'eyes': 'eyes_open', 'mouth': 'mouth_neutral', 'stars': None}
    # Face layers follow the same rigid waist rotation/nod as the undeformed head.
    p.save()
    _apply_waist_rigid(p, st, ang, nod)
    if ex.get('procedural_eyes'):
        gz = P.get('gaze') or (0.0, 0.0)
        _draw_eyes(pet, p, st, (float(gz[0]), float(gz[1])),
                   float(ex.get('eye_lid', 0.0)))
    else:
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
    p.drawPixmap(QPointF(st['dx'], st['dy']), st['cheek'])
    mouthpm = _expr_pm(st, ex.get('mouth') or 'mouth_neutral')
    if mouthpm is not None:
        msc = float(P.get('mouth_scale') or 1.0)
        if abs(msc - 1.0) > 1e-3:
            mcx = st['dx'] + 778.0 * st['scale']
            mcy = st['dy'] + 858.0 * st['scale']
            p.save()
            p.translate(mcx, mcy)
            p.scale(msc, msc)
            p.translate(-mcx, -mcy)
            p.drawPixmap(QPointF(st['dx'], st['dy']), mouthpm)
            p.restore()
        else:
            p.drawPixmap(QPointF(st['dx'], st['dy']), mouthpm)
    if P.get('dozing'):
        drool_w = float(rig.smoothstep(min(1.0, max(0.0, float(P.get('sleep_t') or 0.0) / 0.6))))
        _draw_drool(p, st, drool_w, float(P.get('now') or 0.0))
    starpm = _expr_pm(st, ex['stars']) if ex.get('stars') else None
    if starpm is not None:
        p.drawPixmap(QPointF(st['dx'], st['dy']), starpm)
    _draw_expression_fx(p, st, ex, float(P.get('now') or 0.0))
    if P.get('bulb'):
        _draw_idle_bulb(p, st, P['bulb'])
    p.restore()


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
    # Round 47: full scene defers ALL head + face layers to the topmost
    # group painted after props/arms (`_render_top_head`).
    if stage == 'all':
        P['_head_on_top'] = True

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

    if stage == 'all':
        # Round 47: head + all facial expression layers = single TOPMOST group.
        _render_top_head(pet, p, st, P)

    p.restore()

    if stage == 'all':
        pose = getattr(pet, '_delete_pose', None)
        if pose is not None:
            delete_visual.draw(p, pose, content_w, h)