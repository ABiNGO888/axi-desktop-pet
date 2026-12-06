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
                        base_dir=path.parent)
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


def _draw_hand(pet, p, x, y, w, h):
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
    path = QPainterPath(centre)
    path.quadTo(elbow, tip)
    p.setBrush(Qt.NoBrush)
    p.setPen(QPen(edge, h * 0.062, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
    p.drawPath(path)
    p.setPen(QPen(skin, h * 0.042, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
    p.drawPath(path)

    r = h * 0.048
    p.setPen(QPen(edge, max(1.0, h * 0.006)))
    p.setBrush(skin)
    p.drawEllipse(tip, r, r)
    finger = r * 0.42
    for angle in (-0.7, 0.0, 0.7):
        fx = tip.x() + math.cos(math.atan2(uy, ux) + angle) * r * 1.05
        fy = tip.y() + math.sin(math.atan2(uy, ux) + angle) * r * 1.05
        p.drawEllipse(QPointF(fx, fy), finger, finger)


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
        now = time.monotonic()
        cursor = QCursor.pos()
        last = getattr(pet, '_hand_cursor', None)
        if last is None or (cursor - last).manhattanLength() > 2 or getattr(pet, 'current', '') == 'mouse':
            pet._hand_until = now + 1.0
        pet._hand_cursor = cursor
        if now < getattr(pet, '_hand_until', 0.0):
            _draw_hand(pet, p, x, y, w, h)
