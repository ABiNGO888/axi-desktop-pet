# -*- coding: utf-8 -*-
"""r29 — 阿蜥 / 龍寶 能力與動作對齊（共用核心規則）回歸測試。

覆蓋：
  1. animation_rig 新增的共享聽音樂規則（music_nod_wave / music_sway_degrees /
     idea_bulb_anim）與阿蜥原本公式逐值一致；
  2. 龍寶聽音樂：搖擺角度、節拍點頭（整頭帶）、陶醉閉眼、音符、表情場景不疊加 sway；
  3. 龍寶補上阿蜥的 curious（發呆伸舌張望）＋舊 config 自動遷移補 'curious'；
  4. 阿蜥補上龍寶的 hug / whistle / think：IdleCycle extra、共用 state_for 時間軸、
     兩 IP 讀同一份 idle_actions.loonbao 參數；
  5. 聽音樂時兩個 IP 都暫停待機小動作（main.py 源碼接線檢查）。
"""
import ast
import json
import math
import os
import sys
import time
from pathlib import Path
from unittest.mock import patch

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))

from PySide6.QtWidgets import QApplication

app = QApplication.instance() or QApplication([])

import animation_rig as rig
import idle_animation
import loonbao_expression as lbe
import loonbao_idle as lidle
import loonbao_ip
from _test_loonbao_expression import base_pet


# ---------------------------------------------------------------------------
# 1) shared music nod formula == original Axi _draw_head formula
# ---------------------------------------------------------------------------
def _axi_old_nod(mono, music_t, cfg, beat_tracker, nod_hit_at, nod_beat_interval,
                 nod_phase, amp):
    if music_t <= 0.0:
        return 0.0
    if cfg.get('beat_sync', True) and beat_tracker:
        since = mono - nod_hit_at
        if since <= 2.6:
            dur = min(0.38, max(0.16, nod_beat_interval * 0.55))
            u = min(1.0, max(0.0, since / dur))
            wave = math.sin(math.pi * u) * amp
        else:
            wave = max(0.0, math.sin(nod_phase)) * amp
    else:
        nod = math.sin(nod_phase)
        up_ratio = float(cfg.get('nod_up_ratio', 1.0))
        wave = nod * amp * (up_ratio if nod < 0 else 1.0)
    return music_t * wave


def test_music_nod_wave_matches_axi_formula():
    now = 5000.0
    cases = [
        # beat branch mid nod
        dict(music_t=0.8, beat_sync=True, beat_tracker=True, nod_hit_at=now - 0.15,
             nod_beat_interval=0.68, nod_phase=0.3, nod_px=9.0, nod_up_ratio=1.0),
        # beat branch right at hit and after dur
        dict(music_t=1.0, beat_sync=True, beat_tracker=True, nod_hit_at=now,
             nod_beat_interval=0.5, nod_phase=0.0, nod_px=11.0, nod_up_ratio=0.7),
        dict(music_t=1.0, beat_sync=True, beat_tracker=True, nod_hit_at=now - 0.5,
             nod_beat_interval=0.5, nod_phase=1.1, nod_px=11.0, nod_up_ratio=0.7),
        # no tracker fallback
        dict(music_t=1.0, beat_sync=True, beat_tracker=False, nod_hit_at=now,
             nod_beat_interval=0.68, nod_phase=1.2, nod_px=9.0, nod_up_ratio=1.0),
        # beat_sync off with up ratio
        dict(music_t=0.5, beat_sync=False, beat_tracker=True, nod_hit_at=now,
             nod_beat_interval=0.68, nod_phase=-0.9, nod_px=9.0, nod_up_ratio=0.6),
        # silent
        dict(music_t=0.0, beat_sync=True, beat_tracker=True, nod_hit_at=now - 0.1,
             nod_beat_interval=0.68, nod_phase=0.5, nod_px=9.0, nod_up_ratio=1.0),
    ]
    for c in cases:
        cfg = {'beat_sync': c['beat_sync'], 'nod_up_ratio': c['nod_up_ratio']}
        want = _axi_old_nod(now, c['music_t'], cfg, c['beat_tracker'], c['nod_hit_at'],
                            c['nod_beat_interval'], c['nod_phase'], c['nod_px'])
        got = rig.music_nod_wave(now, music_t=c['music_t'], beat_sync=c['beat_sync'],
                                 beat_tracker=c['beat_tracker'], nod_hit_at=c['nod_hit_at'],
                                 nod_beat_interval=c['nod_beat_interval'], nod_phase=c['nod_phase'],
                                 nod_px=c['nod_px'], nod_up_ratio=c['nod_up_ratio'], px_scale=1.0)
        assert abs(got - want) < 1e-9, (c, got, want)
    # px_scale multiplies the amplitude (Loonbao height conversion)
    g1 = rig.music_nod_wave(now, music_t=1.0, beat_sync=False, beat_tracker=False,
                            nod_hit_at=-999.0, nod_beat_interval=0.68, nod_phase=math.pi / 2,
                            nod_px=6.0, px_scale=1.09)
    g0 = rig.music_nod_wave(now, music_t=1.0, beat_sync=False, beat_tracker=False,
                            nod_hit_at=-999.0, nod_beat_interval=0.68, nod_phase=math.pi / 2,
                            nod_px=6.0, px_scale=1.0)
    assert abs(g1 - g0 * 1.09) < 1e-9
    print('PASS music_nod_wave == original Axi formula (beat / fallback / no-sync / silent)')


# ---------------------------------------------------------------------------
# 2) shared music sway rule
# ---------------------------------------------------------------------------
def test_music_sway_degrees_same_visual_amplitude():
    char_h = 198.8
    radius = 138.0
    deg = rig.music_sway_degrees(7.0, char_h, radius, math.pi / 2)
    disp = math.sin(math.radians(deg)) * radius
    assert abs(disp - 7.0 * char_h / rig.AXI_REF_CHAR_H) < 1e-6, (disp, deg)
    assert deg > 2.5 and deg < 4.0, deg
    assert abs(rig.music_sway_degrees(7.0, char_h, radius, 3 * math.pi / 2) + deg) < 1e-9
    assert abs(rig.music_sway_degrees(7.0, char_h, radius, 0.0)) < 1e-9
    # Axi reference height = 304 * 0.6
    assert abs(rig.AXI_REF_CHAR_H - 304.0 * 0.6) < 1e-9
    print('PASS music_sway_degrees proportional amplitude (%.2f deg -> %.2f px)' % (deg, disp))


def test_idea_bulb_anim_envelope():
    a0, s0 = rig.idea_bulb_anim(0.0, 1.5)
    assert a0 == 0.0 and s0 < 0.6
    a1, s1 = rig.idea_bulb_anim(0.05, 1.5)
    assert 0.0 < a1 <= 1.0
    a2, s2 = rig.idea_bulb_anim(0.20, 1.5)
    assert a2 == 1.0 and s2 > 1.0          # pop overshoot
    a3, s3 = rig.idea_bulb_anim(0.40, 1.5)
    assert a3 == 1.0 and abs(s3 - 1.0) < 0.02
    a4, _ = rig.idea_bulb_anim(1.45, 1.5)
    assert 0.0 < a4 < 0.3                 # fading out
    assert rig.idea_bulb_anim(1.6, 1.5)[0] == 0.0
    print('PASS idea_bulb_anim pop/settle/fade envelope')


# ---------------------------------------------------------------------------
# 3) Loonbao music groove in _scene_params
# ---------------------------------------------------------------------------
def _loon_scene(pet, now):
    st = loonbao_ip._assets(pet.width(), pet.height(), pet._content_width())
    return st, loonbao_ip._scene_params(pet, st, now)


def test_loonbao_music_scene_groove():
    now = 2000.0
    char_h = float(loonbao_ip._assets(315, 386, 255)['char_h'])
    st = loonbao_ip._assets(315, 386, 255)
    radius = st['ground_y'] - st['eye_mid'][1]
    # sway right / left / zero
    p = base_pet(now)
    p.music_t = 1.0; p.music_phase = math.pi / 2
    p.beat_tracker = None; p.nod_hit_at = -999.0; p.nod_beat_interval = 0.68; p.music_nod_phase = 0.0
    _, P = _loon_scene(p, now)
    assert abs(P['sway_deg'] - rig.music_sway_degrees(7.0, char_h, radius, math.pi / 2)) < 1e-9
    assert P['nod_px'] == 0.0
    p.music_phase = 3 * math.pi / 2
    _, P = _loon_scene(p, now)
    assert P['sway_deg'] < -2.5
    # music_t envelope scales sway
    p.music_t = 0.5; p.music_phase = math.pi / 2
    _, P = _loon_scene(p, now)
    assert abs(P['sway_deg'] - rig.music_sway_degrees(7.0, char_h, radius, math.pi / 2) * 0.5) < 1e-9
    # beat nod: full head band (doze rigid band) and proportional amplitude
    p = base_pet(now)
    p.music_t = 1.0; p.music_phase = 0.0; p.beat_tracker = object()
    p.nod_hit_at = now - 0.18; p.nod_beat_interval = 0.68; p.music_nod_phase = 0.0
    _, P = _loon_scene(p, now)
    amp = 9.0 * char_h / rig.AXI_REF_BODY_H
    dur = min(0.38, max(0.16, 0.68 * 0.55))
    want = math.sin(math.pi * (0.18 / dur)) * amp
    assert abs(P['nod_px'] - want) < 1e-6, (P['nod_px'], want)
    assert P['nod_band'] == (loonbao_ip._DOZE_NOD_RIGID_SRC_Y, loonbao_ip._DOZE_NOD_FIXED_SRC_Y)
    # after the beat window the nod rests at 0 with the fallback wave
    p.nod_hit_at = now - 999.0; p.music_nod_phase = 0.0
    _, P = _loon_scene(p, now)
    assert P['nod_px'] == 0.0
    print('PASS Loonbao music groove: sway ±%.2f deg, beat nod %.2f px, rigid head band' % (
        rig.music_sway_degrees(7.0, char_h, radius, math.pi / 2), want))


def test_loonbao_music_expression_and_notes():
    now = 2000.0
    p = base_pet(now)
    ex = lbe.resolve_expression(p, now, dozing=False, sleep_deep=0.0, speaking=0.0,
                                music=0.6, dizzy=False, lid=0.0)
    assert (ex['scene'], ex['mood'], ex['eyes'], ex['mouth']) == ('music', 'happy', 'eyes_open', 'mouth_laugh')
    assert ex['sway_amp'] == 0.0   # groove is owned by the shared rig (no double sway)
    assert ex['fx'] == 'sparkle'
    with patch.object(lbe.time, 'time', return_value=3000.0):
        p.eye_blink_until = 3001.0
        ex = lbe.resolve_expression(p, 2001.0, dozing=False, sleep_deep=0.0, speaking=0.0,
                                    music=0.6, dizzy=False, lid=0.0)
        assert (ex['scene'], ex['eyes']) == ('music', 'eyes_sleep')
    # music note rule uses main._tick_music's music_note_until (epoch seconds)
    src = (ROOT / 'loonbao_ip.py').read_text(encoding='utf-8')
    assert "getattr(pet, 'music_note_until'" in src
    assert 'music_nod_wave(' in src and 'music_sway_degrees(' in src
    assert 'music_note_until' in src
    print('PASS Loonbao music expression: open eyes <-> eyes_sleep via eye_blink_until, no double sway')


# ---------------------------------------------------------------------------
# 4) Loonbao gets Axi's curious
# ---------------------------------------------------------------------------
def test_loonbao_curious_and_migration():
    assert 'curious' in lidle.IDLE_ACTIONS
    assert 'curious' in lidle.DEFAULT_CONFIG['actions']
    assert lidle.action_duration('curious') == 6.4
    s = lidle.state_for('curious', 1.0, lidle.DEFAULT_CONFIG)
    assert s['action'] == 'curious' and abs(s['gaze'][0]) > 0.4
    s2 = lidle.state_for('curious', 4.2, lidle.DEFAULT_CONFIG)
    assert s2['gaze'][0] > 0.3
    # old saved config (before r29) gets 'curious' added at load time
    old = {'actions': ['hug', 'look', 'whistle', 'think', 'sleep']}
    out = lidle.ensure_shared_actions(old)
    assert 'curious' in out['actions'] and 'curious' not in old['actions']
    assert lidle.ensure_shared_actions(out) is out   # idempotent
    # expression scene for Loonbao curious (tongue-out + gaze)
    p = base_pet(1000.0)
    p.idle_action = 'curious'
    p._loonbao_idle_info = lidle.state_for('curious', 1.2, lidle.DEFAULT_CONFIG)
    ex = lbe.resolve_expression(p, 1000.0, dozing=False, sleep_deep=0.0, speaking=0.0,
                                music=0.0, dizzy=False, lid=0.0)
    assert (ex['scene'], ex['eyes'], ex['mouth'], ex['mood']) == ('idle_curious', 'eyes_open', 'mouth_wink_tongue', 'curious')
    # default cycle bag includes curious when enabled
    cyc = lidle.LoonbaoIdleCycle({'wait_seconds': [0.0, 0.0]}, rng=__import__('random').Random(3))
    import random
    seen = set()
    now = 10.0
    for _ in range(60):
        got = cyc.step(now, True, False)
        if got != 'rest':
            seen.add(got)
            now += lidle.action_duration(got, cyc.cfg) + 0.01
            if cyc.mode == 'sleep':
                now += 0.0
        else:
            now += 0.05
    assert 'curious' in seen, seen
    print('PASS Loonbao curious: state/duration/expression scene + legacy config migration')


# ---------------------------------------------------------------------------
# 5) Axi gets Loonbao's hug / whistle / think via the same shared timeline
# ---------------------------------------------------------------------------
def test_axi_shared_idle_bag():
    import random
    # default IdleCycle (no extra) keeps old behaviour: no hug/whistle/think
    d = idle_animation.IdleCycle(wait=(0.0, 0.0), rng=random.Random(5))
    seen = set()
    now = 1.0
    for _ in range(40):
        got = d.step(now, True, False, False)
        if got != 'rest':
            seen.add(got)
            now += d.look + 0.1 if got == 'look' else d.sleep[1] + 0.1
        else:
            now += 0.05
    assert seen <= {'sleep', 'look', 'curious'}, seen
    # with shared extra params: all three Loonbao actions appear and use shared durations
    params = {'hug_seconds': 4.8, 'whistle_seconds': 5.0, 'ponder_seconds': 3.0,
              'idea_seconds': 0.95, 'type_seconds': 3.75, 'settle_seconds': 0.35,
              'bulb_hold_seconds': 0.55}
    ex = idle_animation.IdleCycle(wait=(0.0, 0.0), rng=random.Random(11),
                                  extra=('hug', 'whistle', 'think'),
                                  durations={a: lidle.action_duration(a, params) for a in ('hug', 'whistle', 'think')})
    seen = set()
    now = 50.0
    for _ in range(80):
        got = ex.step(now, True, False, False)
        if got != 'rest':
            seen.add(got)
            now += (ex.durations.get(got, ex.sleep[1] if got == 'sleep' else ex.look)) + 0.05
        else:
            now += 0.05
        if {'hug', 'whistle', 'think', 'look', 'curious', 'sleep'} <= seen:
            break
    assert {'hug', 'whistle', 'think'} <= seen, seen
    assert abs(lidle.action_duration('hug', params) - 4.8) < 1e-6
    assert abs(lidle.action_duration('think', params) - (3.0 + 0.95 + 3.75 + 0.35)) < 1e-6
    # shared state timeline gives Axi usable info for all three
    for act, t in (('hug', 2.0), ('whistle', 1.0), ('think', 1.0),
                   ('think', 3.0 + 0.3), ('think', 3.0 + 0.95 + 0.60)):
        info = lidle.state_for(act, t, params)
        assert info['action'] == act and isinstance(info['gaze'], tuple)
    print('PASS Axi shared idle bag: hug / whistle / think via loonbao_idle.state_for (same params)')


# ---------------------------------------------------------------------------
# 6) source wiring: both IPs read the one shared rule table + music pauses idle
# ---------------------------------------------------------------------------
def test_source_wiring():
    main_src = (ROOT / 'main.py').read_text(encoding='utf-8')
    for token in ('import loonbao_idle as lidle',
                  'lc=lidle.ensure_shared_actions(lc)',
                  'extra=ax_extra',
                  'durations={a:lidle.action_duration(a,self._axi_idle_params) for a in ax_extra}',
                  'lidle.state_for(self.idle_action,elapsed,self._axi_idle_params)',
                  '_draw_whistle_mouth(', '_draw_whistle_note(', '_draw_think_question(',
                  '_draw_idea_bulb(', 'draw_note_glyph(',
                  'music_busy=bool(getattr(self,"music_active",False)) or float(getattr(self,"music_t",0.0))>0.02',
                  'self._idle_cycle.step(mono,eligible and not music_busy,self.sign_state!="hidden",allow_sign)',
                  'rig.music_nod_wave(', 'rig.whistle_three_points('):
        assert token in main_src, token
    assert 'self._idle_cycle.step(mono,eligible,self.sign_state!="hidden",allow_sign)' not in main_src
    ip_src = (ROOT / 'loonbao_ip.py').read_text(encoding='utf-8')
    for token in ('rig.music_sway_degrees(', 'rig.music_nod_wave(', 'getattr(pet, \'music_note_until\'',
                  '_draw_note_glyph(p, x, y, s'):
        assert token in ip_src, token
    expr_src = (ROOT / 'loonbao_expression.py').read_text(encoding='utf-8')
    for token in ("'curious': ('eyes_open', 'mouth_wink_tongue', None, 0.4)",
                  "ia == 'curious'", "getattr(pet, 'eye_blink_until', 0.0)"):
        assert token in expr_src, token
    # both IPs use the same shared action-rule block
    assert 'self._axi_idle_params=dict(lc)' in main_src
    print('PASS source wiring: shared rule table / music idle pause / Axi + Loonbao hooks')


if __name__ == '__main__':
    test_music_nod_wave_matches_axi_formula()
    test_music_sway_degrees_same_visual_amplitude()
    test_idea_bulb_anim_envelope()
    test_loonbao_music_scene_groove()
    test_loonbao_music_expression_and_notes()
    test_loonbao_curious_and_migration()
    test_axi_shared_idle_bag()
    test_source_wiring()
    print('ALL r29 IP ACTION PARITY TESTS PASSED')
