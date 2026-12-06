"""Sit rig for the three comic IPs — same behaviour contract as AXI.

Layout copied from AXI: canvas 886x1058, ground line y=1040, centre x=443,
the same keyboard / mouse prop assets and the same 37-frame sign board.

What the rig animates (all driven by the real input state, never by a timer):
  idle  - breathing, head bob, both paws resting on the home row (F / J)
  type  - each paw jumps to the keycap that is actually pressed, one dip per
          keystroke, only the side of the keyboard that key belongs to
  mouse - the paw on the mouse side rides the mouse prop, dips on a click
  sign  - both paws grip the raised board, keyboard and mouse hidden

pack.json anchors (canvas pixels):
    "eyes": [[cx, cy, rx, ry], ...]   "shoulders": [[x, y], [x, y]]
    "hands": [[x, y], [x, y]]          "iris": "#..."
"""
from __future__ import annotations

import math
import random
import time

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QCursor, QPainter, QPainterPath, QPen, QPixmap

import characters as ch
import hand_animation as ha

CANVAS_W, CANVAS_H = 886, 1058
GROUND_Y = 1040
FIGURE_H = 900.0
INK = QColor('#1a1a1a')
HOME_KEY = ('KeyF', 'KeyJ')          # left / right home row, in drawn-keyboard UV
CONTACT = 0.085                       # how long a paw stays down on a key, seconds


def _clamp(v, lo, hi):
    return lo if v < lo else hi if v > hi else v


def _ik(shoulder: QPointF, wrist: QPointF, upper: float, fore: float, outward: int):
    """Two-bone IK. Returns (reachable wrist, elbow); elbow bent to the outside."""
    dx, dy = wrist.x() - shoulder.x(), wrist.y() - shoulder.y()
    dist = math.hypot(dx, dy) or 1e-3
    reach = _clamp(dist, abs(upper - fore) + 1.0, upper + fore - 0.5)
    ux, uy = dx / dist, dy / dist
    cos_a = _clamp((upper * upper + reach * reach - fore * fore) / (2 * upper * reach), -1.0, 1.0)
    ang = math.acos(cos_a)
    base = math.atan2(uy, ux)
    tip = QPointF(shoulder.x() + ux * reach, shoulder.y() + uy * reach)
    cands = []
    for sgn in (1, -1):
        ex = shoulder.x() + math.cos(base + sgn * ang) * upper
        ey = shoulder.y() + math.sin(base + sgn * ang) * upper
        cands.append((ey, (ex - shoulder.x()) * outward, QPointF(ex, ey)))
    # an arm hangs down: take the lower elbow, break ties to the outer side
    cands.sort(key=lambda c: (-round(c[0], 1), -c[1]))
    return tip, cands[0][2]


class SitRenderer:
    """Whole-scene renderer for `rig == comic-sit` packs."""

    def __init__(self, pack):
        self.pack = pack
        self._body = None
        self._head = None
        self._keyboard = None
        self._mouse = None
        self._eyes = [tuple(float(v) for v in e) for e in (pack.eyes or [])]
        now = time.monotonic()
        self._blink_at = now + random.uniform(2.4, 5.0)
        self._blink_start = 0.0
        self._look = [0.0, 0.0]
        self._mouse_off = [0.0, 0.0]
        self._chan = [{'code': None, 'until': 0.0}, {'code': None, 'until': 0.0}]
        self._last_pulse = -1
        self._idle_since = now

    # ---------- assets ----------
    def layers(self):
        if self._body is None:
            self._body = QPixmap(str(self.pack.base_dir / self.pack.sit_body))
            self._head = QPixmap(str(self.pack.base_dir / self.pack.sit_head))
            base = self.pack.base_dir.parent.parent / 'assets' / 'props'
            self._keyboard = QPixmap(str(base / 'keyboard_km.png'))
            self._mouse = QPixmap(str(base / 'mouse_km.png'))
        return self._body, self._head

    # ---------- geometry ----------
    def frame(self, pet):
        s = float(self.pack.height_px(pet)) / FIGURE_H
        if s * GROUND_Y > pet.height() - 6:
            s = (pet.height() - 6) / GROUND_Y
        if s * CANVAS_W > pet.width() * 0.98:
            s = pet.width() * 0.98 / CANVAS_W
        w = CANVAS_W * s
        x = (pet.width() - w) / 2.0
        y = pet.height() - GROUND_Y * s - 4
        return x, y, s

    def prop_rects(self, pet):
        """Keyboard / mouse rects, identical maths to AXI's `_draw_props`."""
        w, h = pet.width(), pet.height()
        props = pet.cfg.get('props', {}) if hasattr(pet, 'cfg') else {}
        kc = props.get('keyboard', {})
        kb_w = max(8, int(round(w * kc.get('scale_w', 0.70))))
        # keep the photo's own proportions: a stretched keyboard reads as wrong
        aspect = (self._keyboard.height() / self._keyboard.width()) if (self._keyboard and self._keyboard.width()) else 0.20
        kb_h = max(6, int(round(kb_w * aspect)))
        kb = QRectF(kc.get('x', 0.5) * w - kb_w / 2, kc.get('y', 0.93) * h - kb_h / 2, kb_w, kb_h)
        mc = props.get('mouse', {})
        mh = max(6, int(round(h * mc.get('scale_h', 0.16))))
        mw = mh
        if self._mouse is not None and self._mouse.height():
            mw = max(6, int(round(mh * self._mouse.width() / self._mouse.height())))
        mx = mc.get('x', 0.14) * w - mw / 2 + self._mouse_off[0]
        my = mc.get('y', 0.92) * h - mh / 2 + self._mouse_off[1]
        return kb, QRectF(mx, my, mw, mh)

    def key_point(self, pet, code, kb):
        kc = dict(pet.cfg.get('props', {}).get('keyboard', {})) if hasattr(pet, 'cfg') else {}
        kc['flip_v'] = False            # the sprite is drawn right side up now
        uv = ha.key_uv(code, kc)
        if uv is None:
            return None
        # KEYS are measured from the bottom edge of the source art
        return QPointF(kb.left() + uv[0] * kb.width(),
                       kb.top() + (1.0 - uv[1] - 0.22) * kb.height())

    # ---------- state ----------
    def _state(self, pet, s, x, y):
        now = time.monotonic()
        local = pet.mapFromGlobal(QCursor.pos())
        cx, cy = x + CANVAS_W * s / 2.0, y + 430 * s
        dx, dy = local.x() - cx, local.y() - cy
        dist = math.hypot(dx, dy) or 1.0
        amp = _clamp(dist / (240 * s), 0.3, 1.0)
        k = 0.22
        self._look[0] += (_clamp(dx / dist, -1, 1) * amp - self._look[0]) * k
        self._look[1] += (_clamp(dy / dist, -1, 1) * amp - self._look[1]) * k

        # the mouse prop drifts a few pixels with the real cursor, exactly like AXI
        last = getattr(pet, '_sit_cursor', None)
        pet._sit_cursor = QCursor.pos()
        if last is not None:
            ddx = _clamp((QCursor.pos().x() - last.x()) * 0.30, -5, 5)
            ddy = _clamp((QCursor.pos().y() - last.y()) * 0.30, -4, 4)
            self._mouse_off[0] = _clamp(self._mouse_off[0] * 0.75 + ddx, -8, 8)
            self._mouse_off[1] = _clamp(self._mouse_off[1] * 0.75 + ddy, -6, 6)

        if now >= self._blink_at:
            self._blink_start = now
            self._blink_at = now + random.uniform(3.0, 6.5)
        closed = 0.0
        if self._blink_start:
            t = (now - self._blink_start) / 0.16
            if t >= 1.0:
                self._blink_start = 0.0
            else:
                closed = math.sin(math.pi * t)

        # ---- real key / button channels, one per paw ----
        frame = getattr(pet, 'frame_data', None) or {}
        kb, mo = self.prop_rects(pet)
        keys = set(frame.get('keys') or ())
        for item in frame.get('pulses') or ():
            eid = item.get('id') if isinstance(item, dict) else None
            code = item.get('code') if isinstance(item, dict) else None
            if eid is None or code is None or eid <= self._last_pulse:
                continue
            self._last_pulse = eid
            pt = self.key_point(pet, code, kb)
            if pt is None:
                continue
            side = 0 if pt.x() < kb.center().x() else 1
            self._chan[side]['code'] = code
            self._chan[side]['until'] = now + CONTACT
        for side in (0, 1):
            c = self._chan[side]
            if c['code'] and now >= c['until'] and c['code'] not in keys:
                c['code'] = None
                c['until'] = 0.0

        state = getattr(pet, 'current', 'idle') or 'idle'
        if keys or any(c['code'] for c in self._chan):
            self._idle_since = now
        return {'closed': closed, 'typing': bool(keys), 'state': state,
                'kb': kb, 'mo': mo}

    # ---------- drawing ----------
    def _eyes_draw(self, p, x, y, s, closed, gaze):
        if not self._eyes:
            return
        if getattr(self.pack, 'eye_style', 'full') == 'pupil':
            # the art already has a squint: only slide the pupil, never add a sclera
            iris = QColor(self.pack.iris)
            lx, ly = gaze
            p.save()
            p.setRenderHint(QPainter.Antialiasing, True)
            for cx, cy, rx, ry in self._eyes:
                ex, ey = x + cx * s, y + cy * s
                rx, ry = rx * s, ry * s
                if rx < 2 or ry < 2:
                    continue
                p.setPen(Qt.NoPen)
                p.setBrush(QColor('#141414'))
                p.drawEllipse(QPointF(ex + lx * rx * 0.55, ey + ly * ry * 0.45), rx, ry)
                p.setBrush(iris)
                p.drawEllipse(QPointF(ex + lx * rx * 0.55, ey + ly * ry * 0.45), rx * 0.55, ry * 0.55)
                p.setBrush(QColor('#ffffff'))
                p.drawEllipse(QPointF(ex + lx * rx * 0.55 - rx * 0.30,
                                      ey + ly * ry * 0.45 - ry * 0.32), rx * 0.18, ry * 0.20)
            p.restore()
            return
        skin = QColor(self.pack.skin)
        iris = QColor(self.pack.iris)
        lx, ly = gaze
        p.save()
        p.setRenderHint(QPainter.Antialiasing, True)
        for cx, cy, rx, ry in self._eyes:
            ex, ey = x + cx * s, y + cy * s
            rx, ry = rx * s, ry * s
            if rx < 5 or ry < 5:
                continue
            clip = QPainterPath()
            clip.addEllipse(QPointF(ex, ey), rx, ry)
            p.save()
            p.setClipPath(clip)
            p.setPen(Qt.NoPen)
            p.setBrush(QColor('#fbfaf6'))
            p.drawEllipse(QPointF(ex, ey), rx, ry)
            ix, iy = ex + lx * rx * 0.34, ey + ly * ry * 0.34
            p.setBrush(iris)
            p.drawEllipse(QPointF(ix, iy), rx * 0.70, ry * 0.76)
            p.setBrush(QColor('#101010'))
            p.drawEllipse(QPointF(ix + lx * rx * 0.10, iy + ly * ry * 0.10), rx * 0.40, ry * 0.48)
            p.setBrush(QColor('#ffffff'))
            p.drawEllipse(QPointF(ix - rx * 0.25, iy - ry * 0.30), rx * 0.15, ry * 0.17)
            p.restore()
            p.setBrush(Qt.NoBrush)
            p.setPen(QPen(INK, max(1.4, 5.0 * s)))
            p.drawEllipse(QPointF(ex, ey), rx, ry)
            if closed > 0.02:
                lid = QPainterPath()
                top = ey - ry
                bottom = top + 2 * ry * closed
                lid.moveTo(ex - rx, top)
                lid.lineTo(ex + rx, top)
                lid.lineTo(ex + rx, bottom)
                lid.quadTo(ex, bottom + ry * 0.55 * closed, ex - rx, bottom)
                lid.closeSubpath()
                p.setBrush(skin)
                p.drawPath(lid)
        p.restore()

    # AXI's 37 sign frames are 840x1050; the placard itself lives in this box
    # and the green AXI claw hangs below it, so the claw is clipped away.
    BOARD_SRC = (324.0, 252.0, 696.0, 586.0)

    def sign_rect(self, pet, x, y, w, h):
        """Where the placard goes: chest height, centred on the character."""
        bw = pet.width() * 0.40
        bh = bw * 0.80
        left = x + w * 0.52
        left = min(left, pet.width() - bw - 4)
        top = y + h * 0.06
        return QRectF(left, top, bw, bh), 1.0

    def _draw_board(self, pet, p, rect, k):
        """Own placard art: white board, ink border, the task text if any."""
        text = (getattr(pet, '_task_text', '') or '').strip()
        if not text:
            text = 'AI 連動中'
        p.save()
        p.setRenderHint(QPainter.Antialiasing, True)
        p.setBrush(QColor('#fdfdfb'))
        p.setPen(QPen(QColor('#1f5c3a'), max(3.0, rect.width() * 0.035),
                      Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
        p.drawRoundedRect(rect, rect.width() * 0.10, rect.width() * 0.10)
        inner = rect.adjusted(rect.width() * 0.10, rect.height() * 0.10,
                              -rect.width() * 0.10, -rect.height() * 0.10)
        size = max(8.0, inner.height() * 0.24)
        while size > 6.0:
            f = p.font()
            f.setPixelSize(int(size))
            f.setBold(True)
            p.setFont(f)
            fm = p.fontMetrics()
            lines = []
            cur = ''
            for chs in text:
                if fm.horizontalAdvance(cur + chs) > inner.width():
                    lines.append(cur)
                    cur = chs
                else:
                    cur += chs
            if cur:
                lines.append(cur)
            fits = len(lines) * fm.height() <= inner.height()
            if fits and not (len(lines) > 1 and len(lines[-1]) == 1):
                break
            size *= 0.88
        p.setPen(QColor('#173f2b'))
        fm = p.fontMetrics()
        y0 = inner.center().y() - (len(lines) - 1) * fm.height() / 2.0 + fm.ascent() / 2.0 - fm.descent() / 2.0
        for i, line in enumerate(lines):
            p.drawText(QPointF(inner.center().x() - fm.horizontalAdvance(line) / 2.0,
                               y0 + i * fm.height() + fm.ascent() * 0.42), line)
        # a short handle down to the paws
        p.setBrush(QColor('#1f5c3a'))
        p.setPen(Qt.NoPen)
        p.drawRoundedRect(QRectF(rect.center().x() - rect.width() * 0.035, rect.bottom() - 4,
                                 rect.width() * 0.07, max(6.0, rect.height() * 0.14)), 3, 3)
        p.restore()

    def _draw_props(self, p, kb: QRectF, mo: QRectF, down: bool):
        if self._keyboard is not None and not self._keyboard.isNull():
            img = self._keyboard.scaled(int(kb.width()), int(kb.height()), Qt.IgnoreAspectRatio,
                                        Qt.SmoothTransformation)
            p.drawPixmap(round(kb.center().x() - img.width() / 2),
                         round(kb.center().y() - img.height() / 2), img)
        if self._mouse is not None and not self._mouse.isNull():
            img = self._mouse.scaledToHeight(int(mo.height()), Qt.SmoothTransformation)
            p.drawPixmap(round(mo.center().x() - img.width() / 2),
                         round(mo.center().y() - img.height() / 2 + (2 if down else 0)), img)

    def _limb(self, p, s, shoulder, wrist, outward, ink_w):
        upper, fore = 152 * s, 138 * s
        tip, elbow = _ik(shoulder, wrist, upper, fore, outward)
        path = QPainterPath(shoulder)
        path.lineTo(elbow)
        path.lineTo(tip)
        skin = QColor(self.pack.skin)
        p.setBrush(Qt.NoBrush)
        p.setPen(QPen(INK, ink_w, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
        p.drawPath(path)
        p.setPen(QPen(skin, ink_w * 0.58, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
        p.drawPath(path)
        p.setPen(QPen(skin.lighter(120), ink_w * 0.14, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
        p.drawPath(path)
        return elbow, tip

    # ---------- vector parts, all built from point lists ----------
    HAND_PTS = [(-0.92, 0.30), (-0.80, -0.34), (-0.34, -0.62), (0.10, -0.50),
                (0.30, -0.92), (0.62, -0.86), (0.72, -0.32), (1.02, -0.08),
                (0.86, 0.36), (0.40, 0.60), (-0.16, 0.68), (-0.74, 0.58)]
    FINGER = [(0.55, -1.05), (0.95, -0.95), (1.18, -0.55), (1.10, -0.18),
              (0.80, -0.10), (0.62, -0.40)]

    def _poly(self, pts, r, dy=0.0):
        path = QPainterPath()
        x0, y0 = pts[0]
        path.moveTo(x0 * r, y0 * r + dy)
        for x, y in pts[1:]:
            path.lineTo(x * r, y * r + dy)
        path.closeSubpath()
        return path

    def _paw(self, p, s, wrist, elbow, ink_w, press=0.0, angle=None):
        ang = angle if angle is not None else math.atan2(wrist.y() - elbow.y(), wrist.x() - elbow.x())
        r = 52 * s
        skin = QColor(self.pack.skin)
        p.save()
        p.translate(wrist)
        p.rotate(math.degrees(ang))
        p.setRenderHint(QPainter.Antialiasing, True)
        # fingers first, fill only: one outline for the whole paw keeps it clean
        p.setPen(Qt.NoPen)
        p.setBrush(skin)
        for off, tilt in ((-0.40, -14), (-0.02, 0), (0.36, 14)):
            p.save()
            p.translate(0, off * r)
            p.rotate(tilt)
            p.drawPath(self._poly(self.FINGER, r, dy=-0.05 * r))
            p.restore()
        palm = self._poly(self.HAND_PTS, r)
        p.setBrush(skin)
        p.setPen(QPen(INK, max(1.3, r * 0.13), Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
        p.drawPath(palm)
        # finger separations, short ticks instead of three fat outlines
        p.setPen(QPen(INK, max(1.0, r * 0.075), Qt.SolidLine, Qt.RoundCap))
        for off in (-0.35, 0.02, 0.38):
            p.drawLine(QPointF(0.30 * r, off * r), QPointF(0.66 * r, off * r))
        p.restore()

    def _tail(self, p, s, x, y, w, h, ink_w):
        """Tapered bone chain drawn from a point list, swaying gently."""
        t = time.monotonic()
        base = QPointF(x + w * 0.86, y + h * 0.82)
        pts = [base]
        n = 9
        for i in range(1, n + 1):
            f = i / n
            px = base.x() + w * 0.16 * f + w * 0.03 * math.sin(t * 1.6 + f * 3.0)
            py = base.y() - h * 0.13 * math.sin(f * 1.5) + h * 0.04 * (f ** 2) \
                + h * 0.012 * math.sin(t * 2.2 + f * 4.0)
            pts.append(QPointF(px, py))
        left, right = [], []
        for i, pt in enumerate(pts):
            if i == 0:
                nx, ny = 0.0, -1.0
            else:
                dx = pts[i].x() - pts[i - 1].x()
                dy = pts[i].y() - pts[i - 1].y()
                ln = math.hypot(dx, dy) or 1.0
                nx, ny = -dy / ln, dx / ln
            half = (26 * s) * (1.0 - 0.82 * (i / n)) + 2.0
            left.append(QPointF(pt.x() + nx * half, pt.y() + ny * half))
            right.append(QPointF(pt.x() - nx * half, pt.y() - ny * half))
        path = QPainterPath(left[0])
        for pt in left[1:]:
            path.lineTo(pt)
        for pt in reversed(right):
            path.lineTo(pt)
        path.closeSubpath()
        p.save()
        p.setRenderHint(QPainter.Antialiasing, True)
        p.setBrush(QColor(self.pack.skin))
        p.setPen(QPen(INK, max(2.0, ink_w * 0.42), Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
        p.drawPath(path)
        p.restore()

    def __call__(self, pet, p: QPainter):
        body, head = self.layers()
        if body.isNull() or head.isNull():
            return
        x, y, s = self.frame(pet)
        st = self._state(pet, s, x, y)
        kb, mo = st['kb'], st['mo']
        closed = st['closed']
        pet._character_skin = self.pack.skin
        pet._character_edge = self.pack.edge

        t = time.monotonic()
        breathe = 1.0 + 0.006 * math.sin(t * 2 * math.pi / 3.8)
        bob = 1.1 * math.sin(t * 2 * math.pi / 4.6)
        head_dx = self._look[0] * 3.0
        head_dy = max(0.0, bob)

        p.setRenderHint(QPainter.SmoothPixmapTransform, True)
        p.setRenderHint(QPainter.Antialiasing, True)

        sign_up = getattr(pet, 'sign_state', 'hidden') != 'hidden'
        ink_w = max(7.0, 34 * s)

        # ---- where each paw wants to be ----
        hands = [None, None]
        presses = [0.0, 0.0]
        for side in (0, 1):
            c = self._chan[side]
            home = self.key_point(pet, HOME_KEY[side], kb)
            if home is None:
                home = QPointF(kb.left() + kb.width() * (0.32 if side == 0 else 0.68),
                               kb.top() + kb.height() * 0.55)
            if c['code']:
                pt = self.key_point(pet, c['code'], kb)
                if pt is not None:
                    hands[side] = pt
                    presses[side] = 1.0
            if hands[side] is None:
                sway = 1.4 * math.sin(t * 2 * math.pi / 5.2 + side)
                hands[side] = QPointF(home.x() + sway, home.y() - 6 - 2.0 * math.sin(t * 2.2))

        if st['state'] == 'mouse' and not sign_up:
            hands[0] = QPointF(mo.center().x(), mo.center().y() - 2)
            down = bool(getattr(pet, 'frame_data', None) and (pet.frame_data or {}).get('buttons'))
            presses[0] = 1.0 if down else 0.0
        board, board_k = (None, 1.0)
        if sign_up:
            board, board_k = self.sign_rect(pet, x, y, CANVAS_W * s, FIGURE_H * s)
            # right paw grips the handle, left paw rests at the chest like AXI
            hands = [QPointF(x + CANVAS_W * s * 0.36, y + FIGURE_H * s * 0.88),
                     QPointF(board.center().x(), board.bottom() - 2)]
            presses = [0.3, 0.3]

        # keep paws inside the window no matter what
        for i, h in enumerate(hands):
            hands[i] = QPointF(_clamp(h.x(), 14, pet.width() - 14),
                               _clamp(h.y(), 14, pet.height() - 12))

        w = CANVAS_W * s
        bh = CANVAS_H * s * breathe
        p.drawPixmap(QRectF(x - w * (breathe - 1) / 2, y + CANVAS_H * s - bh, w * breathe, bh),
                     body, QRectF(body.rect()))
        p.drawPixmap(QRectF(x + head_dx, y + head_dy, w, CANVAS_H * s), head, QRectF(head.rect()))

        # gaze: follow the cursor, but glance down at the keys while typing
        gx, gy = self._look
        if st['typing']:
            gy = _clamp(gy * 0.4 + 0.42, -1, 1)
        self._eyes_draw(p, x + head_dx, y + head_dy, s, closed, (gx, gy))

        # ---- arms over the torso: they read as limbs reaching for the keys ----
        tips = []
        cover = kb.adjusted(-8, -6, 8, 6)      # the keyboard itself hides the forearms
        for i, wrist in enumerate(hands):
            sh = self.pack.shoulders[i]
            shoulder = QPointF(x + sh[0] * s, y + sh[1] * s)
            if sign_up or not cover.contains(wrist):
                tips.append(self._limb(p, s, shoulder, wrist, -1 if i == 0 else 1, ink_w))
            else:
                tips.append((shoulder, wrist))    # paws only, arms behind the keys

        if sign_up and board is not None:
            self._draw_board(pet, p, board, board_k)
        else:
            frame = getattr(pet, 'frame_data', None) or {}
            self._draw_props(p, kb, mo, down=bool(frame.get('buttons')))

        # ---- paws on top of the props: they read as hands resting on keys ----
        for i, (elbow, tip) in enumerate(tips):
            self._paw(p, s, hands[i], elbow, ink_w, presses[i])

















