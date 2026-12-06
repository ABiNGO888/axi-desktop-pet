"""Installed IP packs.

AXI keeps its full skeletal rig. Every other IP is a transparent sprite rendered by
`StaticRenderer`, which owns the whole scene for that character (the registry contract):
sprite, idle bob, hand-driven mouse action, and the shared sign/task board.

A pack lives in `characters/<key>/pack.json`:

    {"key":"meibao","name":"美寶","height_cm":90,"sprite":"assets/sprite.png",
     "scale":1.0,"skin":"#f2a0c8","edge":"#5d2a44","hand":"right"}

Packs are code-free data; nothing downloaded is executed.
"""
from __future__ import annotations

import json
import math
import time
from dataclasses import dataclass
from pathlib import Path

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QCursor, QPainter, QPainterPath, QPen, QPixmap

import sign_animation as sr
import sign_text

BASE_HEIGHT_CM = 90.0
REFERENCE_BODY_HEIGHT = 276.0


@dataclass
class Pack:
    key: str
    name: str
    height_cm: float
    sprite: str
    scale: float = 1.0
    skin: str = '#cccccc'
    edge: str = '#333333'
    base_dir: Path | None = None
    head: str = ''
    body: str = ''
    rig: str = 'sprite'
    sit_head: str = ''
    sit_body: str = ''
    eyes: list = None
    shoulders: list = None
    hands: list = None
    iris: str = '#3f86c4'
    eye_style: str = 'full'

    def height_px(self, pet) -> int:
        """On-screen height: 90cm baseline × the character's own height."""
        size = float(pet.cfg.get('display_size', 276))
        want = size * (self.height_cm / BASE_HEIGHT_CM)
        return int(max(120, min(want, pet.height() * 0.94)))


def discover(root) -> list[Pack]:
    root = Path(root)
    out = []
    folder = root / 'characters'
    if not folder.is_dir():
        return out
    for path in sorted(folder.glob('*/pack.json')):
        try:
            data = json.loads(path.read_text(encoding='utf-8'))
            key = str(data['key'])
            if key == 'axi' or not key:
                continue
            pack = Pack(key=key, name=str(data.get('name', key)),
                        height_cm=float(data.get('height_cm', 90)),
                        sprite=str(data.get('sprite', 'assets/sprite.png')),
                        scale=float(data.get('scale', 1.0)),
                        skin=str(data.get('skin', '#cccccc')),
                        edge=str(data.get('edge', '#333333')),
                        base_dir=path.parent,
                        head=str(data.get('head', '')),
                        body=str(data.get('body', '')),
                        rig=str(data.get('rig', 'sprite')),
                        sit_head=str(data.get('sit_head', '')),
                        sit_body=str(data.get('sit_body', '')),
                        eyes=data.get('eyes') or [],
                        shoulders=data.get('shoulders') or [],
                        hands=data.get('hands') or [],
                        iris=str(data.get('iris', '#3f86c4')),
                        eye_style=str(data.get('eye_style', 'full')))
            if not (pack.base_dir / pack.sprite).is_file():
                continue
            out.append(pack)
        except (OSError, ValueError, KeyError, TypeError):
            continue
    return out


def _sign_draw(pet, p, x, y, w, h):
    """Same board art as AXI, anchored to the static sprite's shoulder."""
    if getattr(pet, 'sign_state', 'hidden') == 'hidden' or not getattr(pet, '_sign_texture', None):
        return
    frames = pet._sign_texture
    index = sr.frame_index(pet.sign_t, len(frames))
    im = frames[index]
    if getattr(pet, '_task_active', False):
        cache = pet._task_frames
        if index not in cache:
            cache[index] = sign_text.render(im, pet._sign_manifest, index, pet._task_text)
        im = cache[index]
    manifest = pet._sign_manifest
    k = h / float(manifest.get('reference_body_height', REFERENCE_BODY_HEIGHT))
    px, py = manifest['pivot']
    cw, ch = manifest['canvas']
    sx, sy = x + w * 0.60, y + h * 0.34
    p.drawPixmap(QRectF(sx - px * k, sy - py * k, cw * k, ch * k), im, QRectF(im.rect()))


def _draw_hand(pet, p, x, y, w, h, comic=False):
    """Mouse action for non-AXI IPs: a paw reaches toward the cursor, never a tongue."""
    centre = QPointF(x + w * 0.62, y + h * 0.55)
    local = pet.mapFromGlobal(QCursor.pos())
    target = QPointF(float(local.x()), float(local.y()))
    dx, dy = target.x() - centre.x(), target.y() - centre.y()
    length = math.hypot(dx, dy) or 1.0
    reach = min(length, h * 0.46)
    ux, uy = dx / length, dy / length
    elbow = QPointF(centre.x() + ux * reach * 0.55 - uy * h * 0.06,
                    centre.y() + uy * reach * 0.55 + ux * h * 0.06)
    tip = QPointF(centre.x() + ux * reach, centre.y() + uy * reach)

    skin = QColor(pet._character_skin)
    edge = QColor(pet._character_edge)
    ink_w = h * (0.075 if comic else 0.062)
    fill_w = h * (0.048 if comic else 0.042)
    path = QPainterPath(centre)
    path.quadTo(elbow, tip)
    p.setBrush(Qt.NoBrush)
    p.setPen(QPen(edge, ink_w, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
    p.drawPath(path)
    p.setPen(QPen(skin, fill_w, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
    p.drawPath(path)

    r = h * (0.055 if comic else 0.048)
    p.setPen(QPen(edge, max(1.0, h * (0.008 if comic else 0.006))))
    p.setBrush(skin)
    p.drawEllipse(tip, r, r)
    finger = r * 0.42
    for angle in (-0.7, 0.0, 0.7):
        fx = tip.x() + math.cos(math.atan2(uy, ux) + angle) * r * 1.05
        fy = tip.y() + math.sin(math.atan2(uy, ux) + angle) * r * 1.05
        p.drawEllipse(QPointF(fx, fy), finger, finger)


def _hand_active(pet) -> bool:
    """The paw shows while the cursor is moving (or the pet is in mouse mode)."""
    now = time.monotonic()
    cursor = QCursor.pos()
    last = getattr(pet, '_hand_cursor', None)
    if last is None or (cursor - last).manhattanLength() > 2 or getattr(pet, 'current', '') == 'mouse':
        pet._hand_until = now + 1.0
    pet._hand_cursor = cursor
    return now < getattr(pet, '_hand_until', 0.0)


class StaticRenderer:
    """Renderer for a sprite-only IP; registered in CharacterRegistry."""

    def __init__(self, pack: Pack):
        self.pack = pack
        self._pm = None

    def sprite(self) -> QPixmap:
        if self._pm is None:
            self._pm = QPixmap(str(self.pack.base_dir / self.pack.sprite))
        return self._pm

    def __call__(self, pet, p: QPainter):
        pm = self.sprite()
        if pm.isNull():
            return
        win_w, win_h = pet.width(), pet.height()
        h = self.pack.height_px(pet)
        if h > win_h - 6:
            h = max(80, win_h - 6)
        w = pm.width() * h / pm.height()
        if w > win_w * 0.98:
            w = win_w * 0.98
            h = w * pm.height() / pm.width()
        bob = math.sin(time.monotonic() * 2 * math.pi / 3.6) * 1.6
        x = (win_w - w) / 2.0
        y = win_h - h - 4 + bob

        pet._character_skin = self.pack.skin
        pet._character_edge = self.pack.edge

        p.setRenderHint(QPainter.SmoothPixmapTransform, True)
        _sign_draw(pet, p, x, y, w, h)
        p.drawPixmap(QRectF(x, y, w, h), pm, QRectF(pm.rect()))
        if _hand_active(pet):
            _draw_hand(pet, p, x, y, w, h)


class ComicRenderer(StaticRenderer):
    """Layered comic rig: body breathes, head bobs down, the paw reaches the cursor.

    head.png / body.png keep the 886x1058 canvas and share the feet baseline, so both
    layers land on the same anchor and the 6px overlap hides the neck seam.
    """

    def __init__(self, pack: Pack):
        super().__init__(pack)
        self._head = None
        self._body = None

    def layers(self):
        if self._head is None:
            self._head = QPixmap(str(self.pack.base_dir / self.pack.head))
            self._body = QPixmap(str(self.pack.base_dir / self.pack.body))
        return self._body, self._head

    def __call__(self, pet, p: QPainter):
        body, head = self.layers()
        if body.isNull() or head.isNull():
            return super().__call__(pet, p)
        win_w, win_h = pet.width(), pet.height()
        h = self.pack.height_px(pet)
        if h > win_h - 6:
            h = max(80, win_h - 6)
        w = body.width() * h / body.height()
        if w > win_w * 0.98:
            w = win_w * 0.98
            h = w * body.height() / body.width()

        t = time.monotonic()
        phase = 2 * math.pi / 3.6
        bob = 1.6 * math.sin(t * phase)
        breathe = 1.0 + 0.006 * math.sin(t * phase + 1.2)
        x = (win_w - w) / 2.0
        y = win_h - h - 4 + bob

        pet._character_skin = self.pack.skin
        pet._character_edge = self.pack.edge

        p.setRenderHint(QPainter.SmoothPixmapTransform, True)
        _sign_draw(pet, p, x, y, w, h)

        bh = h * breathe
        p.drawPixmap(QRectF(x - w * (breathe - 1) / 2.0, y + (h - bh), w * breathe, bh),
                     body, QRectF(body.rect()))
        hb = 1.2 * (0.5 + 0.5 * math.sin(t * 2 * math.pi / 4.2))   # downward only
        p.drawPixmap(QRectF(x, y + hb, w, h), head, QRectF(head.rect()))

        if _hand_active(pet):
            _draw_hand(pet, p, x, y, w, h, comic=True)


def make_renderer(pack: Pack):
    """Pick the richest renderer the pack supports."""
    if pack.rig == 'comic-sit' and pack.sit_head and pack.sit_body:
        import sit_rig
        return sit_rig.SitRenderer(pack)
    if pack.head and pack.body:
        return ComicRenderer(pack)
    return StaticRenderer(pack)
