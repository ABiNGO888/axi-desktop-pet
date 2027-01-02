# -*- coding: utf-8 -*-
"""Shared idle-action choreography used by every IP (pure logic, no Qt / no file I/O).

One action bag for all characters — 阿蜥 (Axi) and 龍寶 (Loonbao) run the exact
same timelines so every capability/action exists on every IP:

  hug     — arms folded / hugging chest, eyes glance around
  look    — eyes & tiny sway observe left then right
  curious — tongue tip poking out while glancing left then right (Axi idle tongue /
            Loonbao tongue-out mouth layer)
  whistle — eyes closed, puckered "3"-shaped mouth pulsing, music notes float up
  think   — folded arms + confused face -> lightbulb pops -> focused typing on
            real keys -> presses Enter -> back to rest
  sleep   — dozing (kept from the shared Axi idle behaviour)

Each IP renders these with its own art (Axi: procedural eyes/mouth + skinned
noodle arms; Loonbao: layered expression/arms_crossed art), but the timing,
gaze paths, mouth pulse, bulb pop and typing pulses all come from ``state_for``
below so the rules can never drift apart.  Loonbao also adds its own extra
dizzy-hug test hook in loonbao_ip; it is not part of the idle bag.

``state_for`` is deterministic for a given (action, elapsed, cfg) so the
renderer, expression director and unit tests can all share one timeline.
"""
from __future__ import annotations

import math
import random

from sign_animation import smooth

DEFAULT_CONFIG = {
    'enabled': True,
    'wait_seconds': (9.0, 17.0),
    # Round 30: 龍寶打瞌睡睡著後隨機睡 1–5 分鐘才自然醒 (之前 12–22 秒)。
    'sleep_seconds': (60.0, 300.0),
    'actions': ('hug', 'look', 'curious', 'whistle', 'think', 'sleep'),
    'hug_seconds': 4.8,
    'look_seconds': 5.0,
    'curious_seconds': 6.4,
    'whistle_seconds': 5.0,
    'ponder_seconds': 3.0,
    'idea_seconds': 0.95,
    'type_seconds': 3.75,
    'settle_seconds': 0.35,
    'bulb_hold_seconds': 0.55,
    'type_keys': ('KeyJ', 'KeyF', 'KeyK', 'KeyG', 'KeyH', 'KeyD'),
    'enter_key': 'Enter',
}

IDLE_ACTIONS = ('hug', 'look', 'curious', 'whistle', 'think')
KNOWN_ACTIONS = IDLE_ACTIONS + ('sleep',)


def ensure_shared_actions(cfg):
    """Migrate an older saved config (main.py load path only): add actions that
    were introduced later (curious) so both IPs always run the same action bag,
    and lift the legacy 12-22 s 龍寶 sleep timeout to the round-30 60-300 s
    (1–5 minutes). Partial test configs passed straight to LoonbaoIdleCycle are
    left untouched."""
    if not isinstance(cfg, dict):
        return cfg
    out = None
    acts = cfg.get('actions')
    if (isinstance(acts, (list, tuple)) and acts
            and 'curious' not in [str(a) for a in acts]):
        out = dict(cfg)
        out['actions'] = [str(a) for a in acts] + ['curious']
    cur = out if out is not None else cfg
    ss = cur.get('sleep_seconds')
    try:
        pair = (float(ss[0]), float(ss[1]))
    except Exception:
        pair = None
    if pair is not None and max(pair) <= 30.0:
        if out is None:
            out = dict(cfg)
        out['sleep_seconds'] = list(DEFAULT_CONFIG['sleep_seconds'])
    return out if out is not None else cfg


def _merge_cfg(cfg=None):
    out = dict(DEFAULT_CONFIG)
    if isinstance(cfg, dict):
        for k, v in cfg.items():
            if v is not None:
                out[k] = v
    return out


def _f(v, default=0.0):
    try:
        x = float(v)
        return x if math.isfinite(x) else default
    except Exception:
        return default


def _pair(v, default):
    try:
        a, b = float(v[0]), float(v[1])
        if math.isfinite(a) and math.isfinite(b):
            return (min(a, b), max(a, b))
    except Exception:
        pass
    return default


def think_total(cfg=None):
    c = _merge_cfg(cfg)
    return (_f(c['ponder_seconds']) + _f(c['idea_seconds'])
            + _f(c['type_seconds']) + _f(c['settle_seconds']))


def action_duration(action, cfg=None):
    c = _merge_cfg(cfg)
    if action == 'hug':
        return max(0.5, _f(c['hug_seconds'], 4.8))
    if action == 'look':
        return max(0.5, _f(c['look_seconds'], 5.0))
    if action == 'curious':
        return max(0.5, _f(c['curious_seconds'], 6.4))
    if action == 'whistle':
        return max(0.5, _f(c['whistle_seconds'], 5.0))
    if action == 'think':
        return max(1.0, think_total(c))
    if action == 'sleep':
        return max(1.0, 0.5 * sum(_pair(c['sleep_seconds'], (60.0, 300.0))))
    return 0.0


def _clamp01(x):
    return max(0.0, min(1.0, float(x)))


def _smooth01(x):
    return float(smooth(_clamp01(x)))


def _env_in_out(t, dur, ramp=0.32):
    if dur <= 1e-6:
        return 0.0
    return _smooth01(t / ramp) * _smooth01((dur - t) / ramp)


def _lerp_keys(keys, t):
    t = _clamp01(t)
    for (ta, xa, ya), (tb, xb, yb) in zip(keys, keys[1:]):
        if t <= tb:
            u = _smooth01((t - ta) / max(1e-6, tb - ta))
            return (xa + (xb - xa) * u, ya + (yb - ya) * u)
    return (keys[-1][1], keys[-1][2])


_LOOK_GAZE = ((0.0, 0.0, 0.0), (0.12, -0.85, -0.05), (0.32, -0.85, -0.05),
              (0.46, 0.85, -0.08), (0.66, 0.85, -0.08), (0.82, -0.25, 0.03),
              (1.0, 0.0, 0.0))
_HUG_GAZE = ((0.0, 0.0, 0.0), (0.10, -0.55, -0.03), (0.30, -0.55, -0.03),
             (0.45, 0.60, -0.05), (0.68, 0.60, -0.05), (0.88, 0.0, 0.0),
             (1.0, 0.0, 0.0))
# Same left/right glance path as Axi's original IdleCycle.gaze() curious sweep.
_CURIOUS_GAZE = ((0.0, 0.0, 0.0), (0.15, -0.85, -0.08), (0.33, -0.85, -0.08),
                 (0.50, 0.85, -0.12), (0.69, 0.85, -0.12), (0.85, -0.28, 0.04),
                 (1.0, 0.0, 0.0))


def _key_half(code):
    """Physical half of the reversed keyboard: left = viewer-left keycaps."""
    try:
        from hand_animation import hand_for
        return hand_for(str(code), {})
    except Exception:
        return None


def typing_events(cfg=None):
    """Return (taps, enter_time) in type-phase seconds.

    Each hand owns one half of the keyboard: every key is assigned to the hand
    of its real keycap position (never alternating by list order).
    """
    c = _merge_cfg(cfg)
    raw = [str(k) for k in (c.get('type_keys') or DEFAULT_CONFIG['type_keys']) if str(k)]
    keys = raw[:6] or list(DEFAULT_CONFIG['type_keys'])
    events = []
    t = 0.60
    for i, code in enumerate(keys):
        side = _key_half(code) or ('left' if i % 2 == 0 else 'right')
        events.append((t, side, code))
        t += 0.36
    enter = c.get('enter_key') or 'Enter'
    enter_t = (events[-1][0] if events else 1.0) + 0.60
    return events, enter_t


def _press_pulse(dt, lead=0.06, fall=0.14):
    if dt <= -lead or dt >= fall:
        return 0.0
    if dt <= 0.0:
        return _smooth01((dt + lead) / lead)
    return 1.0 - _smooth01(dt / fall)


def typing_pose(type_elapsed, cfg=None):
    """During the think action's typing phase exactly one hand works at a time.

    Each tap belongs to the hand owning that keycap half; while one hand reaches
    / taps a key the other hand stays at rest. After a tap the same hand hovers
    at its home key until the next tap (which may switch hands).
    """
    c = _merge_cfg(cfg)
    events, enter_t = typing_events(c)
    enter_code = str(c.get('enter_key') or 'Enter')
    home = {'left': 'KeyJ', 'right': 'KeyF'}
    timeline = [(0.0, 'right', home['right'])]
    taps = []
    for t_event, side, code in events:
        timeline.append((max(0.0, t_event - 0.16), side, code))
        timeline.append((t_event + 0.16, side, home[side]))
        taps.append((t_event, side, code))
    # Enter is pressed by the hand that owns that keycap half.
    enter_side = _key_half(enter_code) or 'left'
    timeline.append((max(0.0, enter_t - 0.28), enter_side, enter_code))
    timeline.append((enter_t + 0.16, enter_side, home[enter_side]))
    taps.append((enter_t, enter_side, enter_code))
    timeline.sort(key=lambda x: x[0])

    cur = timeline[0]
    for item in timeline:
        if type_elapsed + 1e-9 >= item[0]:
            cur = item
        else:
            break
    side, code = cur[1], cur[2]
    press = 0.0
    for ev, ev_side, ev_code in taps:
        if ev_side == side and ev_code == code:
            p = _press_pulse(type_elapsed - ev)
            if p > press:
                press = p
    out = {'enter_t': enter_t}
    for s in ('left', 'right'):
        on = (s == side)
        out[s] = {'active': on, 'code': code if on else None,
                  'press': press if on else 0.0}
    return out


def _think_phases(cfg):
    c = _merge_cfg(cfg)
    p = max(0.0, _f(c['ponder_seconds']))
    i = max(0.0, _f(c['idea_seconds']))
    ty = max(0.0, _f(c['type_seconds']))
    st = max(0.0, _f(c['settle_seconds']))
    return p, i, ty, st


def _rest_state(action='rest'):
    return {
        'action': 'rest', 'phase': 'rest', 'elapsed': 0.0,
        'duration': 0.0, 'phase_elapsed': 0.0, 'phase_duration': 0.0,
        'gaze': (0.0, 0.0), 'crossed_w': 0.0, 'mouth_scale': 1.0,
        'bulb': None, 'typing': None,
    }


def state_for(action, elapsed, cfg=None):
    """Deterministic state for one idle action at ``elapsed`` seconds."""
    c = _merge_cfg(cfg)
    action = str(action or 'rest')
    elapsed = max(0.0, _f(elapsed))
    if action not in IDLE_ACTIONS:
        return _rest_state(action)

    if action == 'look':
        dur = action_duration('look', c)
        return {
            'action': 'look', 'phase': 'look', 'elapsed': elapsed,
            'duration': dur, 'phase_elapsed': elapsed, 'phase_duration': dur,
            'gaze': _lerp_keys(_LOOK_GAZE, elapsed / dur),
            'crossed_w': 0.0, 'mouth_scale': 1.0, 'bulb': None, 'typing': None,
        }
    if action == 'curious':
        dur = action_duration('curious', c)
        return {
            'action': 'curious', 'phase': 'curious', 'elapsed': elapsed,
            'duration': dur, 'phase_elapsed': elapsed, 'phase_duration': dur,
            'gaze': _lerp_keys(_CURIOUS_GAZE, elapsed / dur),
            'crossed_w': 0.0, 'mouth_scale': 1.0, 'bulb': None, 'typing': None,
        }
    if action == 'hug':
        dur = action_duration('hug', c)
        return {
            'action': 'hug', 'phase': 'hug', 'elapsed': elapsed,
            'duration': dur, 'phase_elapsed': elapsed, 'phase_duration': dur,
            'gaze': _lerp_keys(_HUG_GAZE, elapsed / dur),
            'crossed_w': _env_in_out(elapsed, dur, 0.32),
            'mouth_scale': 1.0, 'bulb': None, 'typing': None,
        }
    if action == 'whistle':
        dur = action_duration('whistle', c)
        scale = 1.0 + 0.065 * math.sin(elapsed * (2.0 * math.pi / 1.05))
        return {
            'action': 'whistle', 'phase': 'whistle', 'elapsed': elapsed,
            'duration': dur, 'phase_elapsed': elapsed, 'phase_duration': dur,
            'gaze': (0.0, 0.02), 'crossed_w': 0.0,
            'mouth_scale': scale, 'bulb': None, 'typing': None,
        }

    # think: ponder (hug + confused) -> idea (lightbulb) -> type -> settle
    p, idea, ty, settle = _think_phases(c)
    total = max(1e-3, p + idea + ty + settle)
    dur = total
    if elapsed < p:
        phase, pe, pd = 'ponder', elapsed, p
    elif elapsed < p + idea:
        phase, pe, pd = 'idea', elapsed - p, idea
    elif elapsed < p + idea + ty:
        phase, pe, pd = 'type', elapsed - p - idea, ty
    else:
        phase, pe, pd = 'settle', elapsed - p - idea - ty, max(0.01, settle)

    crossed = 0.0
    mouth_scale = 1.0
    bulb = None
    typing = None
    if phase == 'ponder':
        crossed = _smooth01(pe / 0.38) if p > 0.0 else 0.0
        gx = 0.35 + 0.10 * math.sin(pe * 1.25)
        gy = -0.38 - 0.05 * math.sin(pe * 1.65 + 0.5)
        g_in = _smooth01(pe / 0.30)
        gaze = (gx * g_in, gy * g_in)
    elif phase == 'idea':
        crossed = 1.0 - _smooth01(pe / 0.45)
        gaze = (0.0, 0.0)
        bulb_age = pe
        bulb = {'age': bulb_age, 'life': idea + _f(c['bulb_hold_seconds'], 0.55),
                'idea': True}
    elif phase == 'type':
        gaze = (0.0, 0.58 * _smooth01(pe / 0.22))
        typing = typing_pose(pe, c)
        bulb_age = idea + pe
        life = idea + _f(c['bulb_hold_seconds'], 0.55)
        if bulb_age <= life:
            bulb = {'age': bulb_age, 'life': life, 'idea': False}
    else:
        gaze = (0.0, 0.20 * (1.0 - _smooth01(pe / max(0.05, settle))))
        typing = None

    return {
        'action': 'think', 'phase': phase, 'elapsed': elapsed,
        'duration': dur, 'phase_elapsed': pe, 'phase_duration': pd,
        'gaze': gaze, 'crossed_w': max(0.0, min(1.0, crossed)),
        'mouth_scale': mouth_scale, 'bulb': bulb, 'typing': typing,
    }


def gaze_for(action, elapsed, cfg=None):
    return state_for(action, elapsed, cfg)['gaze']


class LoonbaoIdleCycle:
    """Random idle bag for Loonbao; caller pauses it for sign / input / chat."""

    def __init__(self, cfg=None, rng=None):
        self.cfg = _merge_cfg(cfg)
        self.rng = rng or random.Random()
        self.mode = 'rest'
        self.start = None
        self.deadline = None
        self.bag = []
        self.last = None

    def reset(self, now):
        self.mode = 'rest'
        self.start = None
        wait = _pair(self.cfg.get('wait_seconds'), (9.0, 17.0))
        self.deadline = float(now) + self.rng.uniform(*wait)

    def pause(self):
        self.mode = 'rest'
        self.start = None
        self.deadline = None

    def choose(self, available):
        self.bag = [x for x in self.bag if x in available]
        if not self.bag:
            self.bag = list(available)
            self.rng.shuffle(self.bag)
            if len(self.bag) > 1 and self.bag[-1] == self.last:
                # swap the item that would pop first with another one
                j = self.rng.randrange(len(self.bag) - 1)
                self.bag[-1], self.bag[j] = self.bag[j], self.bag[-1]
        self.last = self.bag.pop()
        return self.last

    def step(self, now, eligible, sign_active=False):
        if not eligible or sign_active:
            self.pause()
            return 'rest'
        if self.deadline is None:
            self.reset(now)
        if now < self.deadline:
            return self.mode
        if self.mode == 'sleep':
            # Round 47: 打瞌睡不再計時自動醒來。使用者要求「如果我不連叫兩次
            # 喚醒，請不要自動喚醒回話」— 睡眠會一直維持，直到外部 pause()
            # （連續兩次叫名進入語音／互動、打字滑鼠等活動）才離開。
            return 'sleep'
        if self.mode != 'rest':
            self.reset(now)
            return 'rest'
        available = [str(a) for a in (self.cfg.get('actions') or ())
                     if str(a) in KNOWN_ACTIONS]
        if not available:
            self.reset(now)
            return 'rest'
        self.mode = self.choose(available)
        self.start = float(now)
        if self.mode == 'sleep':
            sleep_range = _pair(self.cfg.get('sleep_seconds'), (60.0, 300.0))
            self.deadline = self.start + self.rng.uniform(*sleep_range)
        else:
            self.deadline = self.start + action_duration(self.mode, self.cfg)
        return self.mode

    def state(self, now):
        if self.mode == 'rest' or self.start is None:
            return _rest_state()
        return state_for(self.mode, max(0.0, float(now) - self.start), self.cfg)

    def gaze(self, now):
        return self.state(now)['gaze']


__all__ = ['DEFAULT_CONFIG', 'IDLE_ACTIONS', 'KNOWN_ACTIONS', 'LoonbaoIdleCycle',
           'ensure_shared_actions', 'action_duration', 'think_total',
           'typing_events', 'typing_pose', 'state_for', 'gaze_for']