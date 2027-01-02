# -*- coding: utf-8 -*-
"""Tests for the Loonbao expression director (text moods, work scenes, visemes)."""
import os
import sys
import time
import types
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))

import numpy as np
from PySide6.QtCore import QPointF, Qt
from PySide6.QtGui import QColor, QImage, QPainter, QPixmap
from PySide6.QtWidgets import QApplication

import loonbao_expression as lbe
import loonbao_ip
from loonbao_ip import render_loonbao, _draw_expression_fx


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
        self._task_text = ''
        self._task_sub = ''
        self._delete_pose = None
        self.hand_press = {'left': 0.0, 'right': 0.0}

    def width(self):
        return self._w

    def height(self):
        return self._h

    def _content_width(self):
        return self._cw


def base_pet(now=1000.0, **kw):
    p = DummyPet()
    p._voice_status = ''
    p._loon_action = None
    p._loon_action_until = 0.0
    p._loon_reply_text = ''
    p._loon_reply_at = 0.0
    p._loon_spoken_text = ''
    p._loon_spoken_at = 0.0
    p._loon_heard_text = ''
    p._loon_heard_at = 0.0
    p.loonbao_expr = None
    p._notice = ''
    p._notice_until = 0.0
    p._alarms = None
    p._wake_gate = None
    p._playback = SimpleNamespace(cue=None, text='', until=0.0, sample=lambda t: ('', 0.0))
    for k, v in kw.items():
        setattr(p, k, v)
    return p


def resolve(pet, now=1000.0, **kw):
    args = dict(dozing=False, sleep_deep=0.0, speaking=0.0, music=0.0, dizzy=False, lid=0.0)
    args.update(kw)
    return lbe.resolve_expression(pet, now, **args)


class ExpressionDirectorTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    # ------------------------------------------------------------------ text
    def test_text_moods_multilingual(self):
        cases = [
            ('太好了，终于完成了！', 'cheer'),
            ('谢谢你，爱你', 'happy'),
            ('气死我了，真讨厌！', 'angry'),
            ('失败了，我好难过', 'sad'),
            ('What?! No way!', 'surprised'),
            ('Why is this not working??', 'confused'),
            ('你好厉害，太神了！', 'star'),
            ('嘿嘿，开玩笑的', 'wink'),
            ('好困，晚安', 'sleepy'),
            ('无语了，发呆中……', 'dazed'),
            ('これはすごい！ありがとう', 'star'),
            ('완료! 너무 좋아', 'cheer'),
            ('Please check the report', 'neutral'),
            ('今天天气不错', 'happy'),
            ('我从上海到北京', 'neutral'),
        ]
        for text, want in cases:
            got = lbe.analyze_text(text)
            self.assertEqual(got['mood'], want, (text, got))
        # Heart-tinted thanks/love overrides the generic sparkle.
        self.assertEqual(lbe.analyze_text('谢谢你')['fx'], 'heart')
        # Negated positive must not become happy.
        self.assertEqual(lbe.analyze_text('我不开心')['mood'], 'sad')
        self.assertEqual(lbe.analyze_text('not happy at all')['mood'], 'sad')
        # Punctuation-only cues.
        self.assertEqual(lbe.analyze_text('???')['mood'], 'confused')
        self.assertEqual(lbe.analyze_text('!!!')['mood'], 'surprised')
        self.assertEqual(lbe.analyze_text('...')['mood'], 'dazed')
        self.assertEqual(lbe.analyze_text('')['mood'], 'neutral')

    def test_priority_negative_beats_positive_and_error_detect(self):
        self.assertEqual(lbe.analyze_text('太棒了，但气死我了！')['mood'], 'angry')
        self.assertEqual(lbe.analyze_text('Sorry I failed, thank you')['mood'], 'sad')
        self.assertIn(lbe.analyze_text('好厉害，终于完成了！')['mood'], ('star', 'cheer'))
        self.assertEqual(lbe.analyze_text('好厉害，太神了！')['mood'], 'star')
        self.assertTrue(lbe.is_error_text('无法输入：找不到输入框'))
        self.assertTrue(lbe.is_error_text('Failed to launch app'))
        self.assertFalse(lbe.is_error_text('已经打开了记事本'))

    # --------------------------------------------------------------- visemes
    def test_viseme_follows_spoken_characters(self):
        text = '请帮我把这份报告发送给小王'
        dur = len(text) * 0.22
        seen = []
        chars = []
        for i in range(60):
            t = 0.02 + (dur - 0.06) * i / 59.0
            v = lbe.viseme_at(text, t, start=0.0, duration=dur, level=0.7)
            seen.append(v['mouth'])
            chars.append(v['char'])
        talk = {m for m in seen if m in ('mouth_talk_a', 'mouth_talk_b', 'mouth_talk_c')}
        self.assertGreaterEqual(len(talk), 2, seen)
        self.assertTrue(set(seen) <= {'mouth_talk_a', 'mouth_talk_b', 'mouth_talk_c', 'mouth_neutral'})
        # Character shown in the viseme advances with the sentence.
        self.assertEqual(chars[0], text[0])
        self.assertEqual(chars[-1], text[-1])
        # Direct lookup at the centre of a specific character matches that char.
        mid = lbe.viseme_at(text, dur * 0.5, start=0.0, duration=dur, level=0.7)
        self.assertIn(mid['char'], text)

    def test_viseme_punctuation_pause_and_envelope(self):
        # Pause at the comma with quiet audio → closed mouth.
        text = '你好，世界'
        dur = 2.0
        weights = [lbe._char_weight(c) for c in text]
        total = sum(weights)
        pause_progress = sum(weights[:2]) / total + 0.5 * weights[2] / total
        pause_t = pause_progress * dur
        quiet = lbe.viseme_at(text, pause_t, start=0.0, duration=dur, level=0.0)
        self.assertEqual(quiet['mouth'], 'mouth_neutral')
        self.assertEqual(quiet['char'], '，')
        # Same character, loud envelope opens wider than quiet envelope.
        t = 0.5  # inside '你'
        lo = lbe.viseme_at('啊', 0.3, start=0.0, duration=1.0, level=0.05)
        hi = lbe.viseme_at('啊', 0.3, start=0.0, duration=1.0, level=0.95)
        self.assertLessEqual(lo['shape'], hi['shape'])
        self.assertGreaterEqual(hi['shape'], 0)
        # Latin vowels: 'a' is the widest, 'u' the smallest.
        self.assertEqual(lbe._char_viseme('a', 0), 2)
        self.assertEqual(lbe._char_viseme('u', 0), 0)
        self.assertEqual(lbe._char_viseme('m', 0), 0)
        # No text fallback still cycles mouth shapes when voice is active.
        fb = {lbe.viseme_at('', t / 10.0, level=0.6)['mouth'] for t in range(10)}
        self.assertGreaterEqual(len(fb), 2)
        self.assertEqual(lbe.viseme_at('', 1.0, level=0.0)['mouth'], 'mouth_neutral')

    def test_speaking_drives_mouth_from_cue_text(self):
        now = 100.0
        text = '今天天气真好，我们出去走走吧'
        cue = SimpleNamespace(text=text, start=now - 0.3, duration=4.0)
        pet = base_pet(now)
        pet._playback = SimpleNamespace(cue=cue, text='', until=now + 5)
        pet._ai_voice_level = 0.65
        mouths = []
        chars = []
        for i in range(24):
            now_i = now + i * 0.15
            ex = resolve(pet, now_i, speaking=0.65)
            self.assertEqual(ex['scene'], 'speaking')
            self.assertTrue(ex['talk'])
            mouths.append(ex['mouth'])
            chars.append(ex['viseme']['char'])
        self.assertGreaterEqual(len({m for m in mouths if m.startswith('mouth_talk_')}), 2)
        self.assertTrue(set(mouths) <= {'mouth_talk_a', 'mouth_talk_b', 'mouth_talk_c', 'mouth_neutral'})
        self.assertGreater(len(set(chars)), 5)

    def test_speaking_eyes_follow_reply_sentence_mood(self):
        now = 50.0
        cases = [
            ('太棒了，终于完成了！', 'eyes_happy', 'sparkle'),
            ('我好难过，想哭', 'eyes_sad', 'tear'),
            ('气死我了，真讨厌！', 'eyes_angry', 'steam'),
            ('真的假的？！不会吧！', 'eyes_surprised', 'exclaim'),
            ('为什么呢，我不懂', 'eyes_confused', 'question'),
            ('谢谢你，爱你', 'eyes_happy', 'heart'),
        ]
        for i, (text, want_eyes, want_fx) in enumerate(cases):
            cue = SimpleNamespace(text=text, start=now, duration=1.5)
            pet = base_pet(now)
            pet._playback = SimpleNamespace(cue=cue, text='', until=now + 2)
            ex = resolve(pet, now + 0.4, speaking=0.6)
            self.assertEqual(ex['scene'], 'speaking', text)
            self.assertEqual(ex['eyes'], want_eyes, (text, ex))
            self.assertEqual(ex['fx'], want_fx, (text, ex))
            self.assertTrue(ex['talk'])

    # ---------------------------------------------------------------- scenes
    def test_work_scene_mapping_and_priority(self):
        now = 500.0
        # idle
        ex = resolve(base_pet(now), now)
        self.assertEqual((ex['scene'], ex['eyes'], ex['mouth']), ('idle', 'eyes_open', 'mouth_neutral'))
        # typing / mouse
        p = base_pet(now, _typing_active=True)
        self.assertEqual(resolve(p, now)['scene'], 'typing')
        p = base_pet(now, _mouse_active=True)
        self.assertEqual(resolve(p, now)['scene'], 'mouse')
        # listening / thinking / error / answer wait / farewell
        p = base_pet(now, _voice_status='正在聆听…')
        ex = resolve(p, now)
        self.assertEqual((ex['scene'], ex['fx'], ex['eyes']), ('listening', 'listen', 'eyes_open'))
        p = base_pet(now, _voice_status='正在思考…')
        ex = resolve(p, now)
        self.assertEqual((ex['scene'], ex['eyes'], ex['mouth'], ex['fx']),
                         ('thinking', 'eyes_confused', 'mouth_confused', 'thinking'))
        p = base_pet(now, _voice_status='正在识别…')
        self.assertEqual(resolve(p, now)['scene'], 'thinking')
        p = base_pet(now, _voice_status='本地语音出错：无法加载模型')
        ex = resolve(p, now)
        self.assertEqual((ex['scene'], ex['eyes'], ex['fx']), ('error', 'eyes_sad', 'tear'))
        p = base_pet(now, _voice_status='音色已确认')
        ex = resolve(p, now)
        self.assertEqual((ex['scene'], ex['eyes'], ex['fx']), ('notice', 'eyes_happy', 'sparkle'))
        p = base_pet(now, _voice_status='我先待機，需要時叫我。')
        self.assertEqual(resolve(p, now)['scene'], 'farewell')
        # single wake query
        p = base_pet(now, _wake_gate=SimpleNamespace(pending=lambda t: True))
        ex = resolve(p, now)
        self.assertEqual((ex['scene'], ex['eyes'], ex['mouth'], ex['fx']),
                         ('wake_query', 'eyes_happy', 'mouth_laugh', 'sparkle'))
        self.assertEqual(ex['mood'], 'happy')
        # music: shared listening rule — open eyes while awake, closed 'sleep'
        # eyes during main._tick_music's eye_blink_until window; no extra scene sway.
        ex = resolve(base_pet(now), now, music=0.2)
        self.assertEqual((ex['scene'], ex['eyes'], ex['mouth']), ('music', 'eyes_open', 'mouth_laugh'))
        self.assertEqual(ex['sway_amp'], 0.0)
        ex = resolve(base_pet(now), now, music=0.8)
        self.assertEqual((ex['scene'], ex['mood'], ex['fx']), ('music', 'happy', 'sparkle'))
        self.assertEqual(ex['eyes'], 'eyes_open')
        with patch.object(lbe.time, 'time', return_value=1000.0):
            p = base_pet(now)
            p.eye_blink_until = 1001.0
            ex = resolve(p, now, music=0.5)
            self.assertEqual((ex['scene'], ex['eyes']), ('music', 'eyes_sleep'))
        # delete pose
        p = base_pet(now, _delete_pose={'wrist': (0.65, 0.65), 'paper_visible': True})
        ex = resolve(p, now)
        self.assertEqual((ex['scene'], ex['eyes'], ex['mouth'], ex['fx']),
                         ('delete', 'eyes_angry', 'mouth_pout', 'steam'))
        # notice
        p = base_pet(now, _notice='已打开记事本', _notice_until=now + 3)
        ex = resolve(p, now)
        self.assertEqual((ex['scene'], ex['eyes'], ex['fx']), ('notice', 'eyes_happy', 'sparkle'))
        p = base_pet(now, _notice='失败：找不到输入框', _notice_until=now + 3)
        ex = resolve(p, now)
        self.assertEqual((ex['scene'], ex['mood']), ('notice', 'sad'))

    def test_task_sign_alarm_and_dizzy_doze_override_precedence(self):
        now = 700.0
        # task sign statuses
        for status, want in (('completed', ('eyes_happy', 'mouth_cheer', 'sparkle')),
                             ('failed', ('eyes_sad', 'mouth_sad', 'tear')),
                             ('needs_confirmation', ('eyes_confused', 'mouth_confused', 'question'))):
            p = base_pet(now, sign_state='hold', _task_event={'status': status, 'title': '任务'})
            ex = resolve(p, now)
            self.assertEqual((ex['eyes'], ex['mouth'], ex['fx']), want, status)
        p = base_pet(now, sign_state='hold', _task_event={'status': 'completed', 'verify_agent': 'WorkBuddy'})
        ex = resolve(p, now)
        self.assertEqual((ex['scene'], ex['eyes'], ex['fx']), ('verify', 'eyes_star', 'sparkle'))
        # alarm outranks even an active speech / action cue
        p = base_pet(now, sign_state='hold', _task_event={'alarm': True, 'label': '喝水'},
                     _loon_action={'ok': True, 'kind': 'open', 'message': '好了'}, _loon_action_until=now + 5)
        ex = resolve(p, now, speaking=0.8)
        self.assertEqual((ex['scene'], ex['eyes'], ex['mouth'], ex['fx']),
                         ('alarm', 'eyes_surprised', 'mouth_surprise', 'exclaim'))
        p = base_pet(now, _alarms=SimpleNamespace(ringing=True))
        self.assertEqual(resolve(p, now, speaking=0.8)['scene'], 'alarm')
        # dizzy > dozing > override > everything else
        p = base_pet(now, loonbao_expr='star', dozing=True)
        ex = resolve(p, now, dizzy=True)
        self.assertEqual(ex['scene'], 'dizzy')
        self.assertTrue(ex['eyes'].startswith('dizzy_eyes_f'))
        self.assertEqual(ex['mouth'], 'mouth_dizzy')
        ex = resolve(p, now, dozing=True, sleep_deep=0.8)
        self.assertEqual((ex['eyes'], ex['mouth'], ex['scene']), ('eyes_sleep', 'mouth_doze', 'sleep'))
        ex = resolve(p, now, dozing=True, sleep_deep=0.0)
        self.assertEqual((ex['eyes'], ex['mouth']), ('eyes_sleepy', 'mouth_doze'))
        p = base_pet(now, loonbao_expr='dazed')
        ex = resolve(p, now, speaking=0.9)
        self.assertEqual((ex['scene'], ex['eyes'], ex['mouth'], ex['fx']), ('override', 'eyes_dazed', 'mouth_daze', 'sweat'))
        # blink only the open-eye layer
        p = base_pet(now)
        ex = resolve(p, now, lid=0.9)
        self.assertEqual(ex['eyes'], 'eyes_sleep')
        p = base_pet(now, loonbao_expr='happy')
        ex = resolve(p, now, lid=0.9)
        self.assertEqual(ex['eyes'], 'eyes_happy')  # expressive eyes never collapse to blank lid

    def test_signing_task_voice_drives_mouth_viseme(self):
        now = 800.0
        texts = ['太好了，终于完成了！', '已经帮你整理好报告。', '搞定了，请看一下！']
        for status in ('completed', 'failed', 'needs_confirmation'):
            p = base_pet(now, sign_state='hold', _task_event={'status': status, 'title': '任务'})
            quiet = resolve(p, now)
            self.assertFalse(quiet['talk'], status)
            self.assertFalse((quiet['mouth'] or '').startswith('mouth_talk_'), status)
            for txt in texts:
                cue = SimpleNamespace(text=txt, start=now - 0.1, duration=1.8)
                p._playback = SimpleNamespace(cue=cue, text='', until=now + 3)
                p._ai_voice_level = 0.7
                p._loon_reply_text = ''
                ex = resolve(p, now + 0.35, speaking=0.7)
                # Holding the sign keeps the task eyes/fx, but the mouth follows TTS.
                self.assertEqual(ex['scene'], quiet['scene'], status)
                self.assertEqual(ex['eyes'], quiet['eyes'], status)
                self.assertTrue(ex['talk'], status)
                self.assertTrue((ex['mouth'] or '').startswith('mouth_talk_'), (status, ex['mouth']))
                self.assertIsNotNone(ex['viseme'])
                self.assertIn(ex['viseme']['char'], txt)
            # Voice stops -> static task mouth returns immediately (no stuck open mouth).
            p._ai_voice_level = 0.0
            p._playback = SimpleNamespace(cue=None, text='', until=0.0)
            p._loon_spoken_text = ''
            p._loon_spoken_at = 0.0
            p._loon_reply_text = ''
            p._loon_reply_at = 0.0
            back = resolve(p, now + 5.0, speaking=0.0)
            self.assertFalse(back['talk'], status)
            self.assertEqual(back['mouth'], quiet['mouth'], status)
        # verify_agent star scene also animates the mouth while the task voice speaks.
        p = base_pet(now, sign_state='hold',
                     _task_event={'status': 'completed', 'verify_agent': 'WorkBuddy'})
        p._ai_voice_level = 0.6
        p._loon_reply_text = '验证通过，任务已经完成啦！'
        p._loon_reply_at = now - 0.2
        ex = resolve(p, now, speaking=0.6)
        self.assertEqual((ex['scene'], ex['eyes'], ex['fx']), ('verify', 'eyes_star', 'sparkle'))
        self.assertTrue(ex['talk'])
        self.assertTrue(ex['mouth'].startswith('mouth_talk_'))

    def test_action_cues_success_failure_confirm(self):
        now = 900.0
        def act(kind, ok=True, msg='', dt=1.0, ttl=2.6):
            p = base_pet(now, _loon_action={'ok': ok, 'kind': kind, 'message': msg},
                         _loon_action_until=now + ttl)
            return resolve(p, now + dt)
        ex = act('open', True, '已打开记事本')
        self.assertEqual((ex['scene'], ex['eyes'], ex['fx']), ('action', 'eyes_happy', 'sparkle'))
        ex = act('music', True, '已开始播放音乐')
        self.assertEqual((ex['scene'], ex['mood'], ex['fx']), ('action', 'cheer', 'sparkle'))
        ex = act('volume', True, '音量调大了')
        self.assertEqual((ex['scene'], ex['eyes'], ex['fx']), ('action', 'eyes_wink', 'sparkle'))
        ex = act('type', True, '已经输入好了')
        self.assertEqual((ex['scene'], ex['eyes'], ex['mouth'], ex['fx']), ('action', 'eyes_happy', 'mouth_cheer', 'sparkle'))
        # Awaiting send confirmation: confused + question, long hold.
        ex = act('type_confirm_needed', True, '要送出吗？', dt=2.0, ttl=10.0)
        self.assertEqual((ex['scene'], ex['eyes'], ex['mouth'], ex['fx']),
                         ('confirm', 'eyes_confused', 'mouth_confused', 'question'))
        ex = act('type_confirm', True, '已送出', dt=0.5)
        self.assertEqual((ex['scene'], ex['eyes'], ex['fx']), ('action', 'eyes_happy', 'sparkle'))
        ex = act('type_confirm', True, '好，取消了', dt=0.5)
        self.assertEqual((ex['scene'], ex['mood']), ('action', 'wink'))
        # Failures by cause.
        ex = act('type', False, '无法输入：找不到输入框')
        self.assertEqual((ex['eyes'], ex['fx']), ('eyes_confused', 'question'))
        ex = act('deny', False, '不能关闭系统关键程序')
        self.assertEqual((ex['eyes'], ex['fx']), ('eyes_angry', 'steam'))
        ex = act('open', False, '打开程序失败')
        self.assertEqual((ex['eyes'], ex['fx']), ('eyes_sad', 'tear'))
        # Expired cue falls back to idle.
        p = base_pet(now, _loon_action={'ok': True, 'kind': 'open', 'message': '好了'},
                     _loon_action_until=now + 0.5)
        self.assertEqual(resolve(p, now + 1.0)['scene'], 'idle')

    def test_heard_reaction_hold_and_expiry(self):
        now = 1200.0
        p = base_pet(now, _loon_heard_text='谢谢你，太开心了', _loon_heard_at=now)
        ex = resolve(p, now + 0.2)
        self.assertEqual((ex['scene'], ex['eyes'], ex['fx']), ('heard', 'eyes_happy', 'heart'))
        self.assertEqual(resolve(p, now + 3.0)['scene'], 'idle')
        # Speaking reply outranks heard text reaction.
        cue = SimpleNamespace(text='不客气，很高兴帮到你', start=now + 0.1, duration=1.4)
        p = base_pet(now, _loon_heard_text='为什么失败了？我好难过', _loon_heard_at=now,
                     _playback=SimpleNamespace(cue=cue, text='', until=now + 3))
        ex = resolve(p, now + 0.4, speaking=0.5)
        self.assertEqual((ex['scene'], ex['mood']), ('speaking', 'happy'))
        # After speech ends the reply's mood is held briefly before falling back.
        p = base_pet(now, _loon_spoken_text='太好了，终于完成了！', _loon_spoken_at=now - 0.2,
                     _loon_heard_text='气死我了', _loon_heard_at=now - 1.2)
        ex = resolve(p, now)
        self.assertEqual((ex['scene'], ex['eyes'], ex['mood']), ('speaking_hold', 'eyes_happy', 'cheer'))
        self.assertEqual(resolve(p, now + 1.4)['scene'], 'heard')

    def test_expressive_sway_does_not_bob(self):
        now = 1000.0
        p = base_pet(now, _loon_action={'ok': True, 'kind': 'type', 'message': '已经输入好了'},
                     _loon_action_until=now + 5)
        ex = resolve(p, now + 0.3)
        self.assertGreater(ex['sway_amp'], 0.0)
        # Renderer applies sway only as a small hip-pivoted rotation (no vertical bob).
        st = loonbao_ip._assets(315, 386, 255)
        pet = base_pet(now)
        pet._loon_action = {'ok': True, 'kind': 'type', 'message': '已经输入好了'}
        pet._loon_action_until = time.monotonic() + 5
        P = loonbao_ip._scene_params(pet, st, time.monotonic())
        self.assertEqual(P['bob'], 0.0)
        self.assertNotEqual(P['sway_deg'], 0.0)
        self.assertIn('eye_scale', P['expr'])
        self.assertIn('fx', P['expr'])

    # ------------------------------------------------------------- rendering
    def test_fx_layers_actually_draw_pixels(self):
        st = loonbao_ip._assets(315, 386, 255)
        base = {'eye_scale': 1.0, 'eye_dx': 0.0, 'eye_dy': 0.0, 'sway_amp': 0.0}
        for fx in ('sparkle', 'heart', 'steam', 'tear', 'question', 'exclaim', 'sweat',
                   'thinking', 'listen'):
            img = QImage(315, 386, QImage.Format_ARGB32)
            img.fill(Qt.transparent)
            p = QPainter(img)
            ex = dict(base, fx=fx, fx_power=1.0)
            _draw_expression_fx(p, st, ex, 2.35)
            p.end()
            arr = np.frombuffer(img.constBits(), np.uint8, count=315 * 386 * 4).reshape(386, 315, 4)
            self.assertGreater(int((arr[..., 3] > 20).sum()), 20, fx)
            # Nothing should be painted over the locked eye box (x 521..995, y 494..700 in src).
            x0 = int(st['dx'] + 521 * st['scale']); x1 = int(st['dx'] + 995 * st['scale'])
            y0 = int(st['dy'] + 494 * st['scale']); y1 = int(st['dy'] + 700 * st['scale'])
            self.assertEqual(int((arr[y0:y1, x0:x1, 3] > 20).sum()), 0, fx)

    def test_render_all_directed_scenes_smoke(self):
        now = time.monotonic()
        cases = []
        def add(name, setup):
            cases.append((name, setup))
        add('idle', lambda p: None)
        add('speaking_happy', lambda p: (
            setattr(p, '_loon_spoken_text', '太好了，终于完成了！'),
            setattr(p, '_loon_spoken_at', now),
            setattr(p, '_ai_voice_level', 0.6),
            setattr(p, '_playback', SimpleNamespace(cue=SimpleNamespace(text='太好了，终于完成了！', start=now - 0.2, duration=3.0), text='', until=now + 4))))
        add('speaking_angry', lambda p: (
            setattr(p, '_loon_spoken_text', '气死我了'),
            setattr(p, '_loon_spoken_at', now),
            setattr(p, '_ai_voice_level', 0.6),
            setattr(p, '_playback', SimpleNamespace(cue=SimpleNamespace(text='气死我了，真讨厌！', start=now - 0.2, duration=3.0), text='', until=now + 4))))
        add('action_confirm', lambda p: (
            setattr(p, '_loon_action', {'ok': True, 'kind': 'type_confirm_needed', 'message': '要送出吗？'}),
            setattr(p, '_loon_action_until', now + 8)))
        add('action_failed', lambda p: (
            setattr(p, '_loon_action', {'ok': False, 'kind': 'type', 'message': '无法输入：找不到输入框'}),
            setattr(p, '_loon_action_until', now + 8)))
        add('listening', lambda p: setattr(p, '_voice_status', '正在聆听…'))
        add('thinking', lambda p: setattr(p, '_voice_status', '正在思考…'))
        add('task_done', lambda p: (setattr(p, 'sign_state', 'hold'), setattr(p, '_task_event', {'status': 'completed', 'title': '整理报告'})))
        add('task_verify', lambda p: (setattr(p, 'sign_state', 'hold'), setattr(p, '_task_event', {'status': 'completed', 'verify_agent': 'WorkBuddy', 'title': '联动验证'})))
        add('task_failed', lambda p: (setattr(p, 'sign_state', 'hold'), setattr(p, '_task_event', {'status': 'failed', 'title': '整理报告'})))
        add('alarm', lambda p: setattr(p, '_alarms', SimpleNamespace(ringing=True)))
        add('music', lambda p: setattr(p, 'music_t', 0.8))
        add('delete', lambda p: setattr(p, '_delete_pose', {'wrist': (0.65, 0.65), 'paper': (0.68, 0.69), 'paper_visible': True, 'rotation': 20, 'bin_alpha': 0.8, 'focus': True}))
        add('typing', lambda p: (setattr(p, '_typing_active', True), setattr(p, 'current', 'type')))
        add('mouse', lambda p: (setattr(p, '_mouse_active', True), setattr(p, 'current', 'mouse')))
        for name, setup in cases:
            p = DummyPet()
            p._loon_action = None; p._loon_action_until = 0.0
            p._loon_reply_text = ''; p._loon_reply_at = 0.0
            p._loon_spoken_text = ''; p._loon_spoken_at = 0.0
            p._loon_heard_text = ''; p._loon_heard_at = 0.0
            p.loonbao_expr = None
            p._voice_status = ''; p._notice = ''; p._notice_until = 0.0
            p._task_event = None; p._alarms = None; p._wake_gate = None
            p._playback = SimpleNamespace(cue=None, text='', until=0.0)
            setup(p)
            pm = QPixmap(315, 386)
            pm.fill(Qt.transparent)
            painter = QPainter(pm)
            render_loonbao(p, painter)
            painter.end()
            img = pm.toImage().convertToFormat(QImage.Format_RGBA8888)
            arr = np.frombuffer(img.constBits(), np.uint8, count=315 * 386 * 4).reshape(386, 315, 4)
            self.assertGreater(int((arr[..., 3] > 100).sum()), 8000, name)

    def test_feed_reply_caption_updates_loonbao_signals(self):
        import main as pet_main

        class Cap:
            def __init__(self):
                self.fed = []
            def reset(self):
                self.fed.append(('reset',))
            def feed(self, *a):
                self.fed.append(a)

        obj = SimpleNamespace(_sentence_playback=Cap(), _playback=Cap())
        obj._react_mood = lambda txt: None
        pet_main.PetWindow._feed_reply_caption(obj, 'line', ('你', '谢谢你，太好了'))
        self.assertEqual(obj._loon_heard_text, '谢谢你，太好了')
        self.assertGreater(obj._loon_heard_at, 0.0)
        pet_main.PetWindow._feed_reply_caption(obj, 'line', ('阿蜥', '不客气'))
        self.assertEqual(obj._loon_reply_text, '不客气')
        self.assertEqual(obj._sentence_playback.fed[-1][0], '阿蜥')
        # Intent quick-replies use who='我' for Loonbao only; Axi caption path stays untouched.
        pet_main.PetWindow._feed_reply_caption(obj, 'line', ('我', '好的，已帮你设定闹钟'))
        self.assertEqual(obj._loon_reply_text, '好的，已帮你设定闹钟')
        self.assertEqual(obj._sentence_playback.fed[-1][0], '阿蜥')
        pet_main.PetWindow._feed_reply_caption(obj, 'transcript', ('你', 'partial', '为什'))
        self.assertEqual(obj._loon_heard_text, '为什')

    def test_main_and_local_ai_wiring(self):
        main_src = (ROOT / 'main.py').read_text(encoding='utf-8')
        local_src = (ROOT / 'local_ai.py').read_text(encoding='utf-8')
        ip_src = (ROOT / 'loonbao_ip.py').read_text(encoding='utf-8')
        for token in ('_loon_action', '_loon_action_until', '_loon_reply_text', '_loon_spoken_text',
                      '_loon_spoken_at', '_loon_heard_text', '_loon_heard_at', '_loon_expr_dir'):
            self.assertIn(token, main_src, token)
        self.assertIn("self._loon_spoken_text=str(getattr(value,\"text\",\"\") or \"\")", main_src)
        self.assertIn('action_kind=str(value[3]) if len(value)>3 else ""', main_src)
        self.assertIn("emit('voice_action',(bool(ok),str(message or ''),shown,str(kind or '')))", local_src)
        self.assertIn("emit('voice_action',(bool(ok),str(message or ''),text,str(kind or '')))", local_src)
        self.assertIn('import loonbao_expression as lbe', ip_src)
        self.assertIn('lbe.resolve_expression(', ip_src)
        self.assertIn('_draw_expression_fx(p, st, ex, float(P.get(\'now\') or 0.0))', ip_src)
        self.assertIn('eye_scale = max(0.85, min(1.18', ip_src)
        # Cheek layer stays independent and above the eyes.
        back = ip_src[ip_src.index('def _render_back('):ip_src.index('def _render_front(')]
        self.assertLess(back.index("_expr_pm(st, ex['eyes'])"), back.index("st['cheek']"))
        self.assertLess(back.index("st['cheek']"), back.index("ex.get('mouth')"))

    # ---------------------------------------------------- round 34: yummy
    def test_round34_yummy_corner_tongue_and_squint_eyes(self):
        # 1) 遇到好吃的 → 瞇眼（eyes_happy 彎彎笑眼）＋嘴巴右下角吐舌。
        self.assertEqual(lbe.TEXT_MOODS['yummy'], ('eyes_happy', 'mouth_yummy_tongue', 'sparkle', 0.6))
        self.assertEqual(lbe.EXPR_PRESETS['yummy'], ('eyes_happy', 'mouth_yummy_tongue'))
        for text in ('這家拉麵好好吃！', '看起來好美味～', 'yummy!', 'This cake is delicious',
                     'おいしい！', '맛있어'):
            got = lbe.analyze_text(text)
            self.assertEqual(got['mood'], 'yummy', (text, got))
        # Negated / bad-food phrases must not trigger the yummy face.
        self.assertEqual(lbe.analyze_text('不好吃')['mood'], 'neutral')
        self.assertEqual(lbe.analyze_text('這道菜好難吃')['mood'], 'neutral')
        now = 1000.0
        p = base_pet(now, _loon_heard_text='這家拉麵好好吃！', _loon_heard_at=now)
        ex = resolve(p, now + 0.2)
        self.assertEqual((ex['scene'], ex['mood'], ex['eyes'], ex['mouth']),
                         ('heard', 'yummy', 'eyes_happy', 'mouth_yummy_tongue'))
        p = base_pet(now, loonbao_expr='yummy')
        ex = resolve(p, now + 0.2)
        self.assertEqual((ex['eyes'], ex['mouth']), ('eyes_happy', 'mouth_yummy_tongue'))
        # 2) 舌頭從嘴巴右下角伸出往下：只露出半圓多一點的小圓舌（R=36、直徑 72），
        #    舌根不變窄（最寬處＝直徑＝2R，半寬＝半徑 R），
        #    所有粉色舌肉都在臉部中線右側，且嘴巴上緣仍是完整未動的閉嘴微笑弧線。
        expr = ROOT / 'assets' / 'ips' / 'loonbao' / 'expr'
        from PIL import Image
        im = np.asarray(Image.open(expr / 'mouth_yummy_tongue.png').convert('RGBA')).astype(int)
        smile = np.asarray(Image.open(expr / 'mouth_neutral.png').convert('RGBA')).astype(int)
        al = im[..., 3] > 128
        ys, xs = np.nonzero(al)
        self.assertEqual(xs.min(), 667)                 # 微笑弧線左端原封不動
        self.assertGreaterEqual(xs.max(), 846)          # 舌頭伸到弧線右端(844)之外
        self.assertLessEqual(xs.max(), 860)
        self.assertGreaterEqual(ys.max(), 895)          # 舌頭垂到嘴角下方
        self.assertLessEqual(ys.max(), 912)
        pink = (im[..., 0] > 200) & (im[..., 1] < 170) & (im[..., 2] < 170) & al
        py, px = np.nonzero(pink)
        self.assertGreater(int(pink.sum()), 900)        # 小舌頭：比 v2.6.44 的 4350 小很多
        self.assertLess(int(pink.sum()), 2500)
        self.assertEqual(int(pink[:, :760].sum()), 0)   # 中線左邊沒有舌肉（不是正中央吐舌）
        self.assertGreater(px.min(), 780)
        self.assertGreater(px.max(), 830)
        self.assertGreater(py.max(), 885)
        self.assertLessEqual(py.min(), 870)             # 舌根接在嘴角下方
        # 舌根沒有變小：舌頭上段最寬的列 = 直徑（約 2R = 72），不是上窄下寬的水滴。
        widest = max(int(row.sum()) for row in pink[860:882])
        height = int(py.max() - py.min() + 1)
        self.assertGreaterEqual(widest, 46)             # 粉紅直徑 2*(R-THICK)=50
        self.assertLessEqual(widest, 54)
        self.assertGreaterEqual(height, 30)             # 露出高度 ≥ 半個粉紅半圓（25）→ 半圓多一些
        self.assertLessEqual(height, 44)                # 但仍是「小」舌頭，不是長舌
        # 弧線像素原樣壓在最上層（閉嘴微笑沒被舌頭切斷）。
        strong = smile[..., 3] == 255
        self.assertTrue(np.array_equal(im[strong], smile[strong]))


if __name__ == '__main__':
    unittest.main()