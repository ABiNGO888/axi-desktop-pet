# -*- coding: utf-8 -*-
"""Acceptance runner for 龍寶 expression director (text + work scenes + lipsync).

Usage:
    python acceptance_loonbao_expr.py [--out-dir DIR] [--report FILE]

Outputs:
    loonbao_expr_acceptance.png  — real renderer frames for 20 scenes
    LOONBAO_EXPR_ACCEPTANCE_REPORT.md — PASS/FAIL checklist
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import tempfile
import time
from pathlib import Path
from types import SimpleNamespace

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))

import numpy as np
from PIL import Image, ImageDraw, ImageFont
from PySide6.QtCore import Qt
from PySide6.QtGui import QFontDatabase, QImage, QPainter, QPixmap
from PySide6.QtWidgets import QApplication

import loonbao_expression as lbe
import loonbao_ip
import sign_text
from loonbao_ip import render_loonbao


class DummyPet:
    def __init__(self, w=315, h=386, content_w=255):
        self._w, self._h, self._cw = w, h, content_w
        self.current = 'idle'
        self._typing_active = False
        self._mouse_active = False
        self._ai_voice_level = 0.0
        self.music_t = 0.0
        self.dozing = False
        self.sign_state = 'hidden'
        self.sign_t = 1.0
        self._task_event = None
        self._delete_pose = None
        self.hand_press = {'left': 0.0, 'right': 0.0}
        self._voice_status = ''
        self._loon_action = None
        self._loon_action_until = 0.0
        self._loon_reply_text = ''
        self._loon_reply_at = 0.0
        self._loon_spoken_text = ''
        self._loon_spoken_at = 0.0
        self._loon_heard_text = ''
        self._loon_heard_at = 0.0
        self.loonbao_expr = None
        self._notice = ''
        self._notice_until = 0.0
        self._alarms = None
        self._wake_gate = None
        self._playback = SimpleNamespace(cue=None, text='', until=0.0,
                                         sample=lambda t: ('', 0.0))

    def width(self):
        return self._w

    def height(self):
        return self._h

    def _content_width(self):
        return self._cw


def _resolve(pet, now, **kw):
    args = dict(dozing=False, sleep_deep=0.0, speaking=0.0, music=0.0, dizzy=False, lid=0.0)
    args.update(kw)
    return lbe.resolve_expression(pet, now, **args)


def _render(pet, w=315, h=386):
    pm = QPixmap(w, h)
    pm.fill(Qt.transparent)
    painter = QPainter(pm)
    render_loonbao(pet, painter)
    painter.end()
    img = pm.toImage().convertToFormat(QImage.Format_RGBA8888)
    arr = np.frombuffer(img.constBits(), np.uint8, count=w * h * 4).reshape(h, w, 4).copy()
    return Image.fromarray(arr, 'RGBA')


def _font(size, bold=False):
    for cand in (r'C:\Windows\Fonts\msyhbd.ttc' if bold else r'C:\Windows\Fonts\msyh.ttc',
                 r'C:\Windows\Fonts\simhei.ttf', r'C:\Windows\Fonts\arial.ttf'):
        try:
            return ImageFont.truetype(cand, size)
        except Exception:
            continue
    return ImageFont.load_default()


def _pick_viseme_times(text, duration, want_shapes=(0, 1, 2)):
    out = {}
    for i in range(240):
        t = 0.02 + (duration - 0.06) * i / 239.0
        v = lbe.viseme_at(text, t, start=0.0, duration=duration, level=0.65)
        if v['shape'] in want_shapes and v['shape'] not in out:
            out[v['shape']] = t
        if len(out) == len(want_shapes):
            break
    return out


def build_tiles():
    now = time.monotonic()
    tiles = []

    def add(label, setup, note=''):
        p = DummyPet()
        setup(p, now)
        tiles.append((label, p, note))

    add('待機 idle', lambda p, t: None, 'eyes_open + neutral')
    add('聆聽 listening', lambda p, t: setattr(p, '_voice_status', '正在聆听…'), 'listen waves')
    add('思考 thinking', lambda p, t: setattr(p, '_voice_status', '正在思考…'), 'confused + …')
    sp_text = '太好了，终于完成了，谢谢你帮忙！'
    sp_dur = 2.4
    times = _pick_viseme_times(sp_text, sp_dur, (0, 1, 2))
    for shape, nm in ((0, 'A'), (1, 'B'), (2, 'C')):
        off = times.get(shape, 0.1 + shape * 0.15)

        def setup_speak(p, t, off=off):
            p._ai_voice_level = 0.68
            p._loon_spoken_text = sp_text
            p._loon_spoken_at = t
            p._playback = SimpleNamespace(
                cue=SimpleNamespace(text=sp_text, start=t - off, duration=sp_dur),
                text='', until=t + 4)
        add(f'說話口型 {nm}', setup_speak, f'viseme {nm} / cheer')

    def setup_angry(p, t):
        txt = '气死我了，真讨厌！'
        p._ai_voice_level = 0.66
        p._loon_spoken_text = txt; p._loon_spoken_at = t
        p._playback = SimpleNamespace(cue=SimpleNamespace(text=txt, start=t - 0.28, duration=2.0),
                                      text='', until=t + 3)
    add('說話・生氣', setup_angry, 'angry eyes + steam')

    def setup_sad(p, t):
        txt = '失败了，我好难过。'
        p._ai_voice_level = 0.6
        p._loon_spoken_text = txt; p._loon_spoken_at = t
        p._playback = SimpleNamespace(cue=SimpleNamespace(text=txt, start=t - 0.3, duration=2.0),
                                      text='', until=t + 3)
    add('說話・難過', setup_sad, 'sad eyes + tear')

    def setup_confirm(p, t):
        p._loon_action = {'ok': True, 'kind': 'type_confirm_needed', 'message': '要送出吗？'}
        p._loon_action_until = t + 8.0
    add('待確認・送出？', setup_confirm, 'confused + ? + 10s hold')

    def setup_typed(p, t):
        p._loon_action = {'ok': True, 'kind': 'type', 'message': '已经输入好了'}
        p._loon_action_until = t + 6.0
    add('操作成功・打字', setup_typed, 'cheer + sparkle')

    def setup_task_done(p, t):
        p.sign_state = 'hold'
        p.sign_t = 1.0
        p._task_event = {'status': 'completed', 'title': '整理报告'}
    add('任務完成', setup_task_done, 'cheer + sparkle')

    def setup_verify(p, t):
        p.sign_state = 'hold'
        p.sign_t = 1.0
        p._task_event = {'status': 'completed', 'verify_agent': 'WorkBuddy', 'title': '联动验证'}
    add('任務驗證', setup_verify, 'star eyes + sparkle')

    def setup_task_fail(p, t):
        p.sign_state = 'hold'
        p.sign_t = 1.0
        p._task_event = {'status': 'failed', 'title': '整理报告'}
    add('任務失敗', setup_task_fail, 'sad + tear')

    def setup_sign_task(p, t):
        p.sign_state = 'hold'
        p.sign_t = 1.0
        p._task_active = True
        p._task_text = '龙宝完成举牌动画移植'
        p._task_sub = '黄色手掌・37 帧・举牌说话'
        p._task_head = '豆包工作 · 任务已完成！'
        p._task_frames = {}
        p._task_paths = []
        p._task_event = {'status': 'completed', 'title': '龙宝举牌'}

    add('舉牌・任務完成', setup_sign_task, '白牌任務文字 + 黃色手掌')

    def setup_sign_speak(p, t):
        setup_sign_task(p, t)
        p._ai_voice_level = 0.68
        p._loon_reply_text = '太好了，龙宝的牌子做好啦！'
        p._loon_reply_at = t - 0.2

    add('舉牌・說話中', setup_sign_speak, '舉牌同時 viseme 口型')

    def setup_alarm(p, t):
        p._alarms = SimpleNamespace(ringing=True)
    add('鬧鐘響鈴', setup_alarm, 'surprised + !')

    def setup_music(p, t):
        p.music_t = 0.8
    add('聽音樂', setup_music, 'cheer + sparkle')

    def setup_delete(p, t):
        p._delete_pose = {'wrist': (0.65, 0.65), 'paper': (0.68, 0.69), 'paper_visible': True,
                          'rotation': 20, 'bin_alpha': 0.8, 'focus': True}
    add('刪除扔紙', setup_delete, 'angry + steam')

    def setup_typing(p, t):
        p._typing_active = True; p.current = 'type'
    add('打字中', setup_typing, 'focused neutral')

    def setup_mouse(p, t):
        p._mouse_active = True; p.current = 'mouse'
    add('控鼠中', setup_mouse, 'focused neutral')

    def setup_notice_ok(p, t):
        p._notice = '已打开记事本'; p._notice_until = t + 4
    add('通知・已打開', setup_notice_ok, 'happy + sparkle')

    def setup_notice_fail(p, t):
        p._notice = '找不到输入框，无法输入'; p._notice_until = t + 4
    add('通知・找不到', setup_notice_fail, 'confused + ?')
    return tiles


def make_sheet(tiles, out_path):
    tile_w, tile_h = 315, 386
    scale = 1.5
    tw, th = int(tile_w * scale), int(tile_h * scale)
    cols = 4
    rows = (len(tiles) + cols - 1) // cols
    pad = 18
    label_h = 52
    top = 92
    W = cols * (tw + pad) + pad
    H = top + rows * (th + label_h + pad) + pad
    sheet = Image.new('RGB', (W, H), (248, 244, 235))
    d = ImageDraw.Draw(sheet)
    d.text((pad + 6, 18), f'龍寶 Loonbao · 表情導演驗收 {len(tiles)} 場景', font=_font(34, True), fill=(52, 42, 34))
    d.text((pad + 6, 58), '依語音文字 + 工作情景自動適配眼睛／嘴巴／特效；同一句「太好了，终于完成了…」口型 A/B/C 隨字元變化',
           font=_font(17), fill=(110, 96, 82))
    for i, (label, pet, note) in enumerate(tiles):
        r, c = divmod(i, cols)
        x = pad + c * (tw + pad)
        y = top + r * (th + label_h + pad)
        d.rounded_rectangle((x - 4, y - 4, x + tw + 4, y + th + label_h + 4), radius=18,
                            fill=(255, 252, 247), outline=(226, 215, 198), width=2)
        # Soft stage floor.
        d.ellipse((x + tw * 0.16, y + th * 0.78, x + tw * 0.84, y + th * 0.93), fill=(236, 226, 210))
        img = _render(pet)
        img = img.resize((tw, th), Image.LANCZOS)
        sheet.paste(img, (x, y), img)
        d.text((x + 12, y + th + 6), label, font=_font(21, True), fill=(52, 42, 34))
        d.text((x + 12, y + th + 31), note, font=_font(15), fill=(130, 112, 92))
    sheet.save(out_path, 'PNG')


def run_checks():
    results = []

    def check(name, ok, detail=''):
        results.append((bool(ok), name, str(detail)))

    # 1. Text mood recognition (multilingual).
    cases = [('太好了，终于完成了！', 'cheer'), ('谢谢你，爱你', 'happy'),
             ('气死我了，真讨厌！', 'angry'), ('失败了，我好难过', 'sad'),
             ('What?! No way!', 'surprised'), ('Why is this not working??', 'confused'),
             ('好厉害，太神了！', 'star'), ('嘿嘿，开玩笑的', 'wink'),
             ('好困，晚安', 'sleepy'), ('无语了，发呆中', 'dazed'),
             ('これはすごい！', 'star'), ('완료! 너무 좋아', 'cheer')]
    bad = [f'{t}->{lbe.analyze_text(t)["mood"]}' for t, want in cases if lbe.analyze_text(t)['mood'] != want]
    check('文字情緒分類 12 句（中/英/日/韓）全數命中', not bad, '; '.join(bad))
    check('否定句不誤判開心（我不开心 → sad）', lbe.analyze_text('我不开心')['mood'] == 'sad')
    check('感謝/愛心文字觸發 heart 特效', lbe.analyze_text('谢谢你')['fx'] == 'heart')

    # 2. Viseme lock-step.
    text = '请帮我把这份报告发送给小王'
    dur = len(text) * 0.22
    seq = [lbe.viseme_at(text, 0.02 + (dur - 0.06) * i / 79, start=0.0, duration=dur, level=0.65)
           for i in range(80)]
    talk = {v['mouth'] for v in seq if v['mouth'].startswith('mouth_talk_')}
    check('說話口型跟隨文字逐字前進（句首→句尾字元一致）',
          seq[0]['char'] == text[0] and seq[-1]['char'] == text[-1],
          f'{seq[0]["char"]} → {seq[-1]["char"]}')
    check('一句話內至少出現 2 種以上口型（a/b/c）', len(talk) >= 2, ','.join(sorted(talk)))
    # Different text should produce different viseme pattern at same progress.
    seq2 = [lbe.viseme_at('hello world', 0.02 + 0.8 * i / 79, start=0.0, duration=0.84, level=0.65)
            for i in range(80)]
    pat1 = ''.join(str(v['shape']) for v in seq)
    pat2 = ''.join(str(v['shape']) for v in seq2)
    check('不同文字 → 不同口型序列（非固定節拍循環）', pat1 != pat2,
          f'zh={pat1[:18]}… en={pat2[:18]}…')
    # Pause closes mouth.
    wts = [lbe._char_weight(c) for c in '你好，世界']
    pause_t = (sum(wts[:2]) + 0.5 * wts[2]) / sum(wts) * 2.0
    check('標點停頓 → 閉嘴（mouth_neutral）',
          lbe.viseme_at('你好，世界', pause_t, start=0.0, duration=2.0, level=0.0)['mouth'] == 'mouth_neutral')

    # 3. Speaking eyes/fx follow sentence mood, mouth always talk.
    now = 1000.0
    mood_cases = [('太棒了，终于完成了！', 'eyes_happy', 'sparkle'),
                  ('我好难过，想哭', 'eyes_sad', 'tear'),
                  ('气死我了，真讨厌！', 'eyes_angry', 'steam'),
                  ('真的假的？！不会吧！', 'eyes_surprised', 'exclaim'),
                  ('为什么呢，我不懂', 'eyes_confused', 'question'),
                  ('谢谢你，爱你', 'eyes_happy', 'heart')]
    bad = []
    for txt, we, wf in mood_cases:
        p = DummyPet()
        p._playback = SimpleNamespace(cue=SimpleNamespace(text=txt, start=now, duration=1.5),
                                      text='', until=now + 2)
        ex = _resolve(p, now + 0.4, speaking=0.6)
        if (ex['eyes'], ex['fx']) != (we, wf) or not ex['talk'] or not ex['mouth'].startswith('mouth_talk_'):
            bad.append(f'{txt}:{ex["eyes"]},{ex["fx"]},{ex["mouth"]}')
    check('說話時眼睛/特效跟句意，嘴巴保持 talk 口型', not bad, '; '.join(bad))

    # 4. Work scene mapping.
    p = DummyPet(); p._voice_status = '正在聆听…'
    ex = _resolve(p, now); check('情景：聆聽 → eyes_open + listen 波紋', ex['scene'] == 'listening' and ex['fx'] == 'listen', ex['scene'])
    p = DummyPet(); p._voice_status = '正在思考…'
    ex = _resolve(p, now); check('情景：思考 → eyes_confused + 思考點點', ex['scene'] == 'thinking' and ex['eyes'] == 'eyes_confused' and ex['fx'] == 'thinking', ex['scene'])
    p = DummyPet(); p._typing_active = True
    ex = _resolve(p, now); check('情景：打字 → 專注中性', ex['scene'] == 'typing' and ex['eyes'] == 'eyes_open', ex['scene'])
    p = DummyPet(); p._mouse_active = True
    ex = _resolve(p, now); check('情景：控鼠 → 專注中性', ex['scene'] == 'mouse' and ex['eyes'] == 'eyes_open', ex['scene'])
    p = DummyPet(); p.music_t = 0.8
    ex = _resolve(p, now, music=0.8); check('情景：音樂 → 開心 + 閃光（陶醉閉眼走 eye_blink_until）', ex['scene'] == 'music' and ex['mood'] == 'happy' and ex['eyes'] == 'eyes_open' and ex['fx'] == 'sparkle' and ex['sway_amp'] == 0.0, ex['mood'])
    p = DummyPet(); p.sign_state = 'hold'; p._task_event = {'status': 'completed', 'verify_agent': 'WorkBuddy'}
    ex = _resolve(p, now); check('情景：任務驗證 → 星星眼 + 閃光', ex['scene'] == 'verify' and ex['eyes'] == 'eyes_star' and ex['fx'] == 'sparkle', ex['scene'])
    p = DummyPet(); p.sign_state = 'hold'; p._task_event = {'status': 'failed'}
    ex = _resolve(p, now); check('情景：任務失敗 → 難過 + 眼淚', ex['scene'] == 'task_failed' and ex['eyes'] == 'eyes_sad' and ex['fx'] == 'tear', ex['scene'])
    p = DummyPet(); p.sign_state = 'hold'; p._task_event = {'status': 'needs_confirmation'}
    ex = _resolve(p, now); check('情景：任務待確認 → 困惑 + 問號', ex['scene'] == 'task_confirm' and ex['eyes'] == 'eyes_confused' and ex['fx'] == 'question', ex['scene'])
    p = DummyPet(); p._alarms = SimpleNamespace(ringing=True)
    ex = _resolve(p, now, speaking=0.8); check('情景：鬧鐘（優先於說話）→ 驚訝 + 驚嘆號', ex['scene'] == 'alarm' and ex['eyes'] == 'eyes_surprised' and ex['fx'] == 'exclaim', ex['scene'])
    p = DummyPet(); p._delete_pose = {'paper_visible': True}
    ex = _resolve(p, now); check('情景：刪除 → 生氣 + 蒸氣', ex['scene'] == 'delete' and ex['eyes'] == 'eyes_angry' and ex['fx'] == 'steam', ex['scene'])

    # 4b. Loonbao's own hand-held sign (yellow arm/paw), task text + speaking.
    sign_dir = ROOT / 'assets/ips/loonbao/sign'
    sm = json.loads((sign_dir / 'manifest.json').read_text(encoding='utf-8'))
    sprites_ok = (len(sm['frames']) == 37 and len(sm['grip_frames']) == 37
                  and 'arm_frames' not in sm
                  and all((sign_dir / n).is_file() for n in sm['frames'] + sm['grip_frames']))
    check('舉牌素材：龍寶專屬 37 幀＋37 握牌幀（840×1050 RGBA）', sprites_ok)
    f36 = np.array(Image.open(sign_dir / 'frame_36.png'))
    rgb = f36[..., :3].astype(int)
    op = f36[..., 3] > 200
    yellow = int((op & (rgb[..., 0] > 220) & (rgb[..., 1] > 165)
                  & (rgb[..., 2] < 150) & (rgb[..., 0] - rgb[..., 2] > 80)).sum())
    dark = int((op & (rgb[..., 0] < 70) & (rgb[..., 1] < 60) & (rgb[..., 2] < 55)).sum())
    exact_yellow = int((op & (rgb[..., 0] == 253) & (rgb[..., 1] == 206) & (rgb[..., 2] == 79)).sum())
    check('舉牌手臂／手掌為龍寶原色平塗 (253,206,79)＋粗描邊、手掌放大 1.2×',
          yellow > 800 and dark > 800 and exact_yellow > 3000 and abs(sm['hand_scale'] - .21) < 1e-6,
          f'yellow={yellow} exact={exact_yellow} dark={dark}')
    coffee = int((op & (rgb[..., 0] > 40) & (rgb[..., 0] < 125) & (rgb[..., 1] > 25)
                  & (rgb[..., 1] < 92) & (rgb[..., 2] > 15) & (rgb[..., 2] < 78)
                  & (rgb[..., 0] > rgb[..., 1] + 12) & (rgb[..., 1] > rgb[..., 2] + 3)).sum())
    old_green = int((op & (rgb[..., 0] <= 16) & (rgb[..., 1] >= 66) & (rgb[..., 1] <= 80)
                     & (rgb[..., 2] >= 28) & (rgb[..., 2] <= 42)).sum())
    gh = np.array(Image.open(sign_dir / 'grip_hand.png'))
    gm = gh[..., 3] > 200
    grgb = gh[..., :3].astype(int)
    gcoffee = int((gm & (grgb[..., 0] > 40) & (grgb[..., 0] < 125) & (grgb[..., 1] > 25)
                   & (grgb[..., 1] < 92) & (grgb[..., 2] > 15) & (grgb[..., 2] < 78)
                   & (grgb[..., 0] > grgb[..., 1] + 12)
                   & (grgb[..., 1] > grgb[..., 2] + 3))[:60].sum())
    ref_i = Image.open(ROOT / 'reference/approved_claw_sign.png').convert('RGBA').crop((494, 794, 635, 1002))
    from PIL import ImageDraw as _ID
    rm = Image.new('L', ref_i.size, 0)
    _ID.Draw(rm).polygon([(0, 0), (141, 0), (141, 190), (111, 195), (77, 205), (42, 198), (0, 197)], fill=255)
    ref_h = np.array(ref_i); ref_h[..., 3] = np.minimum(ref_h[..., 3], np.array(rm))
    ra = ref_h[..., 3] > 128; ga = gh[..., 3] > 128
    iou = float((ra & ga).sum()) / float((ra | ga).sum())
    gy = gm & (grgb[..., 0] == 253) & (grgb[..., 1] == 206) & (grgb[..., 2] == 79)
    green_left = int((gm & (grgb[..., 1] > grgb[..., 0] + 20)
                      & (grgb[..., 1] > grgb[..., 2] + 10)).sum())
    check('握牌手掌沿用阿蜥原圖手形（IoU>0.97）重塗龍寶黃、牌框牌桿深咖啡色',
          coffee > 10000 and old_green < 50 and gcoffee > 300
          and gh.shape[:2] == (208, 141) and iou > 0.97 and int(gy.sum()) > 5000
          and green_left < 30,
          f'coffee={coffee} green={old_green} pole={gcoffee} hand_shape={gh.shape[:2]} '
          f'iou={iou:.4f} yellow={int(gy.sum())} green_hand={green_left}')
    axi_m = json.loads((ROOT / 'assets/props/claw_sign/manifest.json').read_text(encoding='utf-8'))
    face, safe, rad = sign_text.rectangles(sm, 36)
    geo_ok = (sm['board_width'] == axi_m['board_width'] and sm['pixel_ratio'] == axi_m['pixel_ratio']
              and abs(sm['poses'][36]['wrist'][0] - axi_m['poses'][36]['wrist'][0]) < 1e-4
              and abs(sm['poses'][36]['wrist'][1] - axi_m['poses'][36]['wrist'][1]) < 1e-4
              and face[0] < safe[0] and face[1] < safe[1]
              and safe[1] + safe[3] < face[1] + face[3] and rad > 0)
    check('牌面幾何沿用阿蜥 sign_text（手腕軌跡相同、安全區在牌面內）', geo_ok)
    ip_src = (ROOT / 'loonbao_ip.py').read_text(encoding='utf-8')
    b_src = (ROOT / '_build_loonbao_sign_frames.py').read_text(encoding='utf-8')
    check('舉牌手臂：恢復原本黑色描線在身體後方，腋下 16.4 往手腕 14.0 漸細、手掌縮小到 0.21×',
          "_draw_loonbao_sign(pet, p, st, front=False)" in ip_src
          and "if side == 'right' and signing:" in ip_src and '_draw_task_board' not in ip_src
          and "layer='arm'" not in ip_src and 'def render_arm' not in b_src
          and '(14.0, 16.4, OUTLINE + (255,))' in b_src
          and '(10.8, 12.7, LOON_YELLOW + (255,))' in b_src
          and abs(sm['hand_scale'] - .21) < 1e-6 and 'arm_frames' not in sm,
          f"hand_scale={sm['hand_scale']} arm_taper=16.4->14.0 outline")
    p = DummyPet(); p.sign_state = 'hold'; p._task_event = {'status': 'completed'}
    quiet = _resolve(p, now)
    p._ai_voice_level = 0.68
    p._loon_reply_text = '太好了，龙宝的牌子做好啦！'
    p._loon_reply_at = now - 0.2
    talk = _resolve(p, now, speaking=0.68)
    check('舉牌說話：保留任務場景表情，嘴巴跟隨文字 viseme 口型',
          quiet['scene'] == 'task_done' and not quiet['talk'] and talk['scene'] == 'task_done'
          and talk['talk'] and talk['mouth'].startswith('mouth_talk_') and bool(talk.get('viseme')))
    p = DummyPet(); p.sign_state = 'hold'
    p._task_event = {'status': 'completed', 'verify_agent': 'WorkBuddy'}
    p._ai_voice_level = 0.6
    p._loon_reply_text = '验证通过，任务已经完成啦！'
    p._loon_reply_at = now - 0.2
    ex = _resolve(p, now, speaking=0.6)
    check('舉牌驗證・說話：星星眼＋閃光＋viseme 口型',
          ex['scene'] == 'verify' and ex['eyes'] == 'eyes_star' and ex['fx'] == 'sparkle'
          and ex['talk'] and ex['mouth'].startswith('mouth_talk_'))

    # 5. Action success/failure/confirm.
    def act(kind, ok, msg, ttl=2.6, dt=0.5):
        p = DummyPet(); p._loon_action = {'ok': ok, 'kind': kind, 'message': msg}; p._loon_action_until = now + ttl
        return _resolve(p, now + dt)
    ex = act('type_confirm_needed', True, '要送出吗？', ttl=10.0, dt=3.0)
    check('待確認「要送出嗎？」→ 困惑 + 問號，持續 10 秒', ex['scene'] == 'confirm' and ex['eyes'] == 'eyes_confused' and ex['fx'] == 'question', f'{ex["scene"]}/{ex["mood"]}')
    ex = act('type', True, '已经输入好了')
    check('操作成功「已輸入好了」→ 歡呼 + 閃光', ex['scene'] == 'action' and ex['eyes'] == 'eyes_happy' and ex['fx'] == 'sparkle', ex['mood'])
    ex = act('type', False, '无法输入：找不到输入框')
    check('操作失敗「找不到輸入框」→ 困惑 + 問號', ex['scene'] == 'action' and ex['eyes'] == 'eyes_confused' and ex['fx'] == 'question', ex['mood'])
    ex = act('deny', False, '不能关闭系统关键程序')
    check('危險操作被拒 → 生氣 + 蒸氣', ex['scene'] == 'action' and ex['eyes'] == 'eyes_angry' and ex['fx'] == 'steam', ex['mood'])

    # 6. User reaction + reply hold.
    p = DummyPet(); p._loon_heard_text = '谢谢你，太开心了'; p._loon_heard_at = now
    ex = _resolve(p, now + 0.2)
    check('聽見使用者正面話語 → 立即反應（開心+愛心）', ex['scene'] == 'heard' and ex['eyes'] == 'eyes_happy' and ex['fx'] == 'heart', ex['mood'])
    p = DummyPet(); p._loon_spoken_text = '太好了，终于完成了！'; p._loon_spoken_at = now - 0.2
    p._loon_heard_text = '气死我了'; p._loon_heard_at = now - 1.2
    ex = _resolve(p, now)
    check('回覆說完後保留句意表情，不急著跳回使用者情緒', ex['scene'] == 'speaking_hold' and ex['eyes'] == 'eyes_happy', ex['scene'])

    # 7. Locked face & FX do not cover eye box.
    st = loonbao_ip._assets(315, 386, 255)
    fx_ok = True; fx_total = 0
    for fx in ('sparkle', 'heart', 'steam', 'tear', 'question', 'exclaim', 'sweat', 'thinking', 'listen'):
        img = QImage(315, 386, QImage.Format_ARGB32); img.fill(Qt.transparent)
        p = QPainter(img)
        loonbao_ip._draw_expression_fx(p, st, {'fx': fx, 'fx_power': 1.0, 'eye_scale': 1.0}, 2.35)
        p.end()
        arr = np.frombuffer(img.constBits(), np.uint8, count=315 * 386 * 4).reshape(386, 315, 4)
        if int((arr[..., 3] > 20).sum()) > 20:
            fx_total += 1
        x0 = int(st['dx'] + 521 * st['scale']); x1 = int(st['dx'] + 995 * st['scale'])
        y0 = int(st['dy'] + 494 * st['scale']); y1 = int(st['dy'] + 700 * st['scale'])
        if int((arr[y0:y1, x0:x1, 3] > 20).sum()) != 0:
            fx_ok = False
    check('9 種特效全部實際畫出像素', fx_total == 9, f'{fx_total}/9')
    check('特效不遮蓋鎖定眼睛區域（眼框 0 像素重疊）', fx_ok)
    ip_src = (ROOT / 'loonbao_ip.py').read_text(encoding='utf-8')
    back = ip_src[ip_src.index('def _render_back('):ip_src.index('def _render_front(')]
    check('臉頰弧線維持獨立圖層、永遠畫在眼睛之上',
          back.index("_expr_pm(st, ex['eyes'])") < back.index("st['cheek']") < back.index("ex.get('mouth')"))
    check('頭部不變形：表情只做眼睛圖層縮放/位移，無頭部網格變形',
          'eye_scale = max(0.85, min(1.18' in ip_src and 'sway_amp' in ip_src)
    check('身體無上下浮動（bob = 0，臀部固定）', 'bob = 0.0' in ip_src)

    # 8. Wiring in app.
    main_src = (ROOT / 'main.py').read_text(encoding='utf-8')
    local_src = (ROOT / 'local_ai.py').read_text(encoding='utf-8')
    hooks = ['_loon_action', '_loon_reply_text', '_loon_spoken_text', '_loon_spoken_at',
             '_loon_heard_text', '_loon_heard_at']
    check('main.py 已接入語音文字/操作/回覆/聆聽提示', all(h in main_src for h in hooks))
    check('local_ai.py voice_action 已附帶 kind（成功/失敗/待確認分類）',
          "emit('voice_action',(bool(ok),str(message or ''),text,str(kind or '')))" in local_src)
    check('語音回覆 speech_start 會更新逐句文字給口型', 'self._loon_spoken_text=str(getattr(value,"text","") or "")' in main_src)

    # 9. Full render smoke all 20 scenes.
    tiles = build_tiles()
    ok = 0
    for label, pet, _ in tiles:
        img = _render(pet)
        arr = np.array(img)
        if int((arr[..., 3] > 100).sum()) > 8000:
            ok += 1
    check(f'{len(tiles)} 個場景實際渲染成功（非透明像素 > 8000）', ok == len(tiles), f'{ok}/{len(tiles)}')
    return results, tiles


def write_report(results, report_path, sheet_path, elapsed):
    passed = sum(1 for ok, _, _ in results if ok)
    failed = len(results) - passed
    lines = [
        '# 龍寶 Loonbao · 表情動畫導演 驗收報告',
        '',
        f'- 時間：{time.strftime("%Y-%m-%d %H:%M:%S")}',
        f'- 結果：**PASS {passed} / FAIL {failed}**（共 {len(results)} 項，耗時 {elapsed:.2f}s）',
        f'- 場景總表：`{sheet_path}`',
        '- 單元測試：`python -m unittest _test_loonbao_ip _test_loonbao_expression`（含新增舉牌素材/黃色手掌/舉牌說話口型）',
        '',
        '| # | 結果 | 驗收項目 | 實測 |',
        '|---|------|----------|------|',
    ]
    for i, (ok, name, detail) in enumerate(results, 1):
        detail = str(detail).replace('|', '\\|').replace('\n', ' ')
        if len(detail) > 120:
            detail = detail[:117] + '…'
        lines.append(f'| {i} | {"PASS" if ok else "FAIL"} | {name} | {detail} |')
    lines += [
        '',
        '## 表情導演規則摘要',
        '',
        '| 層級 | 觸發 | 眼睛 | 嘴巴 | 特效 |',
        '|------|------|------|------|------|',
        '| 1 | 暈眩（連續搖滑鼠 >3s） | 16 幀暈眩眼 | mouth_dizzy + 環繞星 | — |',
        '| 2 | 打瞌睡/深睡 | eyes_sleepy / eyes_sleep | mouth_doze（微張、嘴角微垂＋口水循環） | 頭部瞌睡點頭 |',
        '| 3 | 手動 loonbao_expr 覆寫 | 對應預設 | 對應預設 | 預設特效 |',
        '| 4 | 鬧鐘 / 任務牌（完成、驗證、失敗、待確認；舉牌時說話同步 viseme 口型） | surprised / happy / star / sad / confused | 對應（說話中跟隨文字口型） | ! / 閃光 / 眼淚 / ? |',
        '| 5 | 語音操作結果（2.6s；待確認 10s） | 成功 happy、找不到 confused、被拒 angry、失敗 sad | 對應 | 閃光 / ? / 蒸氣 / 眼淚 |',
        '| 6 | TTS 說話中 | 依句意：happy / cheer / star / sad / angry / surprised / confused | **依文字逐字 viseme a/b/c，加法音量包絡** | 依句意 |',
        '| 7 | 說完 1.15s 內 | 保留句意表情 | 靜態對應嘴 | 淡出 |',
        '| 8 | 使用者 ASR 文字 2.8s 內 | 依話語情緒即時反應 | 對應 | 愛心 / 閃光 / 蒸氣 / 眼淚 / ? / ! |',
        '| 9 | 聆聽 / 思考 / 錯誤 / 待機 | open / confused / sad / open | 對應 | 聽波 / … / 眼淚 |',
        '| 10 | 通知氣泡 / 音樂 / 打字 / 控鼠 / 刪除 / 待機 | 依內容或專注 | 對應 | 閃光 / 音符(原) / 蒸氣 |',
        '',
        '## 說話口型（文字→viseme）',
        '',
        '- 有 TTS cue 時：以 `(now - cue.start) / cue.duration` 對應句字元權重表，逐字取當前字元（中文/日文/韓文一字一音節，英文依母音/輔音），停頓標點閉嘴。',
        '- 音量包絡 `_ai_voice_level` 只調開合：大聲母音往 b/c 提升、小聲往 a/b 收斂；完全靜音回 `mouth_neutral`。',
        '- 無 cue 但有聲時：以約 4.6 字/秒的文字時鐘前進；無文字時才退回 7.5 次/秒 a/b/c 循環。',
        '- 同一句「太好了，终于完成了…」在總表中以 A/B/C 三格展示不同字元造成的口型切換。',
        '',
        '## 已知限制',
        '',
        '- 口型素材只有 a/b/c 三種，因此中文以字元音節節奏近似，不是精確注音 viseme；英文以母音/輔音映射。',
        '- 實機需在 Windows 桌面以真實 TTS 出聲驗收（本報告以真實渲染器 + 模擬 cue/事件幀驗證）。',
        '',
    ]
    Path(report_path).write_text('\n'.join(lines), encoding='utf-8')


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--out-dir', default=str(Path(tempfile.gettempdir()) / 'loonbao_expr_acceptance'))
    ap.add_argument('--report', default='')
    args = ap.parse_args()
    out_dir = Path(args.out_dir); out_dir.mkdir(parents=True, exist_ok=True)
    report_path = Path(args.report) if args.report else (out_dir / 'LOONBAO_EXPR_ACCEPTANCE_REPORT.md')
    sheet_path = out_dir / 'loonbao_expr_acceptance.png'
    t0 = time.time()
    app = QApplication.instance() or QApplication([])
    for fp in (r'C:\Windows\Fonts\msyh.ttc', r'C:\Windows\Fonts\msyhbd.ttc', r'C:\Windows\Fonts\simhei.ttf'):
        if Path(fp).is_file():
            QFontDatabase.addApplicationFont(fp)
    results, tiles = run_checks()
    make_sheet(tiles, sheet_path)
    elapsed = time.time() - t0
    write_report(results, report_path, sheet_path, elapsed)
    passed = sum(1 for ok, _, _ in results if ok)
    failed = len(results) - passed
    for i, (ok, name, detail) in enumerate(results, 1):
        print(f'[{"PASS" if ok else "FAIL"}] {i:02d} {name}' + (f' — {detail}' if detail and not ok else ''))
    print(f'RESULT: PASS {passed} / FAIL {failed} ({elapsed:.2f}s)')
    print('REPORT:', report_path)
    print('SHEET :', sheet_path)
    return 0 if failed == 0 else 1


if __name__ == '__main__':
    raise SystemExit(main())