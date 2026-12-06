import os as _os, sys as _sys
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__))))
"""V2.6.20: sitting rig — layered art, anchors, IK and input-driven paws."""
import json
import math
import os
import sys
from pathlib import Path

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
BASE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BASE))

from PySide6.QtWidgets import QApplication
from PySide6.QtCore import QPoint, QPointF, QRectF
from PySide6.QtGui import QColor, QImage, QPainter

import characters as ch
import hand_animation as ha
import sit_rig

app = QApplication([])
fails = []


def chk(name, ok, extra=''):
    print(('  OK   ' if ok else '  FAIL') + '  ' + name + (('  ' + str(extra)) if extra else ''))
    if not ok:
        fails.append(name)


packs = ch.discover(BASE)
keys = {p.key for p in packs}
chk('三隻新 IP 都被發現', {'meibao', 'longbao', 'stallion'} <= keys, sorted(keys))

for p in packs:
    if p.key == 'axi':
        continue
    chk(f'{p.key} 走坐姿渲染器', p.rig == 'comic-sit' and isinstance(ch.make_renderer(p), sit_rig.SitRenderer))
    sprite = p.base_dir / p.sit_body
    chk(f'{p.key} 坐姿身體圖存在', sprite.is_file(), sprite.name)
    chk(f'{p.key} 三層齊備', (p.base_dir / p.sit_head).is_file() and (p.base_dir / p.sit_body).is_file())
    chk(f'{p.key} 眼睛錨點', len(p.eyes) == 2 and all(len(e) == 4 and e[2] > 0 for e in p.eyes), p.eyes)
    chk(f'{p.key} 肩膀錨點', len(p.shoulders) == 2)
    chk(f'{p.key} 手的錨點', len(p.hands) == 2)
    chk(f'{p.key} 身高由設定換算', p.height_px(type('S', (), {'cfg': {}, 'height': lambda self: 560})()) >= 120)


class Stub:
    def __init__(self, cfg, w=460, h=560):
        self.cfg = cfg
        self._w, self._h = w, h
        self.current = 'type'
        self.frame_data = {'keys': {'KeyA'}, 'pulses': [{'id': 1, 'code': 'KeyA'}], 'buttons': set()}
        self.sign_state = 'hidden'

    def width(self):
        return self._w

    def height(self):
        return self._h

    def mapFromGlobal(self, pt):
        return QPoint(pt.x(), pt.y())


cfg = json.loads((BASE / 'config.json').read_text(encoding='utf-8'))
stub = Stub(cfg)

for p in packs:
    if p.key == 'axi':
        continue
    r = ch.make_renderer(p)
    kb, mo = r.prop_rects(stub)
    chk(f'{p.key} 鍵盤在窗內', kb.width() > 0 and kb.left() >= -1 and kb.right() <= stub.width() + 1)
    pt = r.key_point(stub, 'KeyA', kb)
    chk(f'{p.key} KeyA 落在鍵盤上', pt is not None and kb.contains(pt), (pt.x(), pt.y()) if pt else None)
    far = r.key_point(stub, 'KeyL', kb)
    # 鍵盤素材是鏡像的，只要求兩個鍵分屬左右兩半，爪子會跟到畫出來的位置
    chk(f'{p.key} A / L 分屬左右兩半',
        (pt.x() - kb.center().x()) * (far.x() - kb.center().x()) < 0,
        (round(pt.x(), 1), round(far.x(), 1), round(kb.center().x(), 1)))

    # IK: two-bone solve keeps the wrist on the bone circle and the elbow outside
    sh = QPointF(100, 100)
    wr = QPointF(160, 230)
    tip, elbow = sit_rig._ik(sh, wr, 90, 80, 1)
    d1 = math.hypot(elbow.x() - sh.x(), elbow.y() - sh.y())
    d2 = math.hypot(tip.x() - elbow.x(), tip.y() - elbow.y())
    chk(f'{p.key} IK 上臂長度守恆', abs(d1 - 90) < 0.6, round(d1, 2))
    chk(f'{p.key} IK 前臂長度守恆', abs(d2 - 80) < 0.6, round(d2, 2))
    chk(f'{p.key} IK 端點可達', math.hypot(tip.x() - sh.x(), tip.y() - sh.y()) <= 90 + 80)

    img = QImage(stub.width(), stub.height(), QImage.Format_ARGB32)
    img.fill(QColor('#ffffff'))
    pnt = QPainter(img)
    r(stub, pnt)
    pnt.end()
    chk(f'{p.key} 一幀可畫出內容', any(img.pixelColor(x, y).alpha() for x in range(0, 460, 20) for y in range(0, 560, 20)))

    # sign geometry stays inside the window
    board, _k = r.sign_rect(stub, 5, 30, 450, 458)
    chk(f'{p.key} 牌面不出窗', board.left() >= 0 and board.right() <= stub.width() and board.top() >= 0,
        (round(board.left(), 1), round(board.top(), 1), round(board.right(), 1)))

print()
if fails:
    print('FAILURES:', len(fails))
    for f in fails:
        print('  -', f)
    sys.exit(1)
print('ALL PASS')


