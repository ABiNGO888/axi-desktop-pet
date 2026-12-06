import os as _os, sys as _sys
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__))))
"""V2.6.20: multi-IP packs + 7-day trial licensing."""
import json
import os
import sys
import tempfile
import time
from pathlib import Path

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
BASE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BASE))

fails = []


def chk(name, ok, extra=''):
    print(('  OK   ' if ok else '  FAIL') + '  ' + name + (('  ' + str(extra)) if extra else ''))
    if not ok:
        fails.append(name)


print('== license ==')
import license as lic

with tempfile.TemporaryDirectory() as td:
    root = Path(td)
    chk('axi 永久擁有', lic.status(root, 'axi') == ('owned', 0), lic.status(root, 'axi'))
    chk('新角色可試用 7 天', lic.status(root, 'meibao') == ('available', 7))
    chk('開始試用', lic.start_trial(root, 'meibao'))
    st = lic.status(root, 'meibao')
    chk('試用中剩 7 天', st == ('trial', 7), st)
    chk('同時只能一隻試用', lic.start_trial(root, 'longbao') is False)
    chk('不可重複試用', lic.start_trial(root, 'meibao') is False)
    chk('到期判定', lic.status(root, 'meibao', now=time.time() + 8 * 86400) == ('expired', 0))
    chk('試用中可啟動', lic.resolve_start(root, 'meibao') == 'meibao')
    with tempfile.TemporaryDirectory() as td2:
        past = Path(td2)
        lic.start_trial(past, 'meibao', now=time.time() - 8 * 86400)
        chk('到期後回阿蜥', lic.resolve_start(past, 'meibao') == 'axi')
    lic.grant(root, 'stallion')
    chk('買斷後永久', lic.status(root, 'stallion') == ('owned', 0))
    box = json.loads((root / 'license.json').read_text(encoding='utf-8'))
    box['owned'].append('longbao')
    (root / 'license.json').write_text(json.dumps(box, ensure_ascii=False), encoding='utf-8')
    chk('改檔即失效', 'longbao' not in lic.load(root)['owned'] and lic.status(root, 'longbao')[0] == 'available')

print('== packs ==')
import characters as ch

packs = ch.discover(BASE)
chk('發現三個 IP', [p.key for p in packs] == ['longbao', 'meibao', 'stallion'], [p.key for p in packs])
by = {p.key: p for p in packs}
chk('身高 90/100/120', (by['meibao'].height_cm, by['longbao'].height_cm, by['stallion'].height_cm) == (90., 100., 120.))
chk('立繪存在', all((p.base_dir / p.sprite).is_file() for p in packs))
chk('axi 不會被當成 pack', all(p.key != 'axi' for p in packs))

print('== renderer (offscreen) ==')
from PySide6.QtWidgets import QApplication, QWidget
from PySide6.QtGui import QImage, QPainter
from PySide6.QtCore import Qt

app = QApplication.instance() or QApplication([])


class FakePet(QWidget):
    def __init__(self):
        super().__init__()
        self.cfg = {'display_size': 276}
        self.current = 'mouse'
        self.sign_state = 'hidden'
        self._character_skin = '#cccccc'
        self._character_edge = '#333333'
        self.resize(420, 520)


pet = FakePet()
for p in packs:
    img = QImage(420, 520, QImage.Format_ARGB32)
    img.fill(Qt.transparent)
    painter = QPainter(img)
    try:
        ch.make_renderer(p)(pet, painter)
        err = ''
    except Exception as exc:  # noqa: BLE001
        err = repr(exc)
    finally:
        painter.end()
    painted = sum(1 for y in range(0, 520, 8) for x in range(0, 420, 8) if img.pixelColor(x, y).alpha() > 0)
    chk('繪製 %s' % p.key, not err and painted > 20, err or ('%d px' % painted))
    h = p.height_px(pet)
    chk('顯示高度 %s 合理' % p.key, 120 <= h <= int(520 * 0.94), h)

print('== 漫畫分層 ==')
from PIL import Image

for p in packs:
    assets = p.base_dir / 'assets'
    head = assets / 'head.png'
    body = assets / 'body.png'
    chk('%s 有頭/身分層' % p.key, head.is_file() and body.is_file())
    chk('%s 走 漫畫渲染器' % p.key, isinstance(ch.make_renderer(p), (ch.ComicRenderer, __import__('sit_rig').SitRenderer)))
    chk('%s 畫布 886x1058' % p.key,
        Image.open(assets / 'sprite.png').size == (886, 1058) and Image.open(head).size == (886, 1058))
    hi = Image.open(head).convert('RGBA')
    bi = Image.open(body).convert('RGBA')
    composed = Image.alpha_composite(bi, hi)
    chk('%s 頭+身可拼回立繪' % p.key, composed.getchannel('A').getbbox() is not None)
    chk('%s 腳底貼 1040' % p.key, abs(Image.open(assets / 'sprite.png').getchannel('A').getbbox()[3] - 1040) <= 2,
        Image.open(assets / 'sprite.png').getchannel('A').getbbox()[3])
    chk('%s 邊緣為漫畫墨線' % p.key, p.edge == '#1a1a1a', p.edge)

print('== 主程式接線 ==')
src = (BASE / 'main.py').read_text(encoding='utf-8')
for needle, label in [('ip_license.resolve_start', '啟動守衛'),
                      ('ip_characters.discover', '註冊 IP 包'),
                      ('register_character(pack.key', '加入註冊表'),
                      ('def _switch_ip', '切換方法'),
                      ('def _ip_license_info', '授權說明'),
                      ('試用剩 %d 天', '選單顯示剩餘天數')]:
    chk(label, needle in src)
chk('版本 2.6.20', '2.6.20' in src and '2.6.17' not in src)
chk('手部控鼠存在', '_draw_hand' in (BASE / 'characters.py').read_text(encoding='utf-8'))

print('')
print('RESULT:', 'PASS' if not fails else 'FAIL ' + ', '.join(fails))
sys.exit(0 if not fails else 1)

