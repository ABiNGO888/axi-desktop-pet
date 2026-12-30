# -*- coding: utf-8 -*-
"""Loonbao-only idle choreography (pure logic, no Qt / no file I/O).

Actions are chosen randomly during idle:
  hug     — arms folded / hugging chest (arms_crossed layer), eyes glance around
  look    — eyes & tiny sway observe left then right
  whistle — eyes closed, pursed "o" mouth pulsing, music notes float up
  think   — folded arms + confused face -> lightbulb pops -> focused typing on
            real keys -> presses Enter -> back to rest
  sleep   — existing dozing (kept from the shared Axi idle behaviour)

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
    'sleep_seconds': (12.0, 22.0),
    'actions': ('hug', 'look', 'whistle', 'think', 'sleep'),
    'hug_seconds': 4.8,
    'look_seconds': 5.0,
    'whistle_seconds': 5.0,
    'ponder_seconds': 3.0,
    'idea_seconds': 0.95,
    'type_seconds': 3.75,
    'settle_seconds': 0.35,
    'bulb_hold_seconds': 0.55,
    'type_keys': ('KeyJ', 'KeyF', 'KeyK', 'KeyG', 'KeyH', 'KeyD'),
    'enter_key': 'Enter',
}

IDLE_ACTIONS = ('hug', 'look', 'whistle', 'think')
KNOWN_ACTIONS = IDLE_ACTIONS + ('sleep',)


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
    if action == 'whistle':
        return max(0.5, _f(c['whistle_seconds'], 5.0))
    if action == 'think':
        return max(1.0, think_total(c))
    if action == 'sleep':
        return max(1.0, 0.5 * sum(_pair(c['sleep_seconds'], (12.0, 22.0))))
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
    """Per-hand key code + press value during the think action's typing phase."""
    c = _merge_cfg(cfg)
    events, enter_t = typing_events(c)
    enter_code = str(c.get('enter_key') or 'Enter')
    home = {'left': 'KeyJ', 'right': 'KeyF'}
    # switch target slightly before each press so the hand reaches the key first;
    # after a tap releases, that hand hovers back at its home key for the next tap.
    left_sw = [(0.0, home['left'], None)]
    right_sw = [(0.0, home['right'], None)]
    taps = {'left': [], 'right': []}
    for t_event, side, code in events:
        sw = max(0.0, t_event - 0.16)
        sw_list = left_sw if side == 'left' else right_sw
        sw_list.append((sw, code, t_event))
        sw_list.append((t_event + 0.16, home[side], None))
        taps[side].append((t_event, code))
    # Enter is pressed by the hand that owns that keycap half.
    enter_side = _key_half(enter_code) or 'left'
    enter_list = left_sw if enter_side == 'left' else right_sw
    enter_list.append((max(0.0, enter_t - 0.28), enter_code, enter_t))
    taps[enter_side].append((enter_t, enter_code))
    left_sw.sort(key=lambda x: x[0])
    right_sw.sort(key=lambda x: x[0])

    def side_state(switches, side_taps):
        cur_code = switches[0][1]
        for sw, code, _ev in switches:
            if type_elapsed + 1e-9 >= sw:
                cur_code = code
            else:
                break
        press = 0.0
        for ev, code in side_taps:
            if code == cur_code:
                p = _press_pulse(type_elapsed - ev)
                if p > press:
                    press = p
        return {'active': True, 'code': cur_code, 'press': press}

    return {'left': side_state(left_sw, taps['left']),
            'right': side_state(right_sw, taps['right']),
            'enter_t': enter_t}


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
            sleep_range = _pair(self.cfg.get('sleep_seconds'), (12.0, 22.0))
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
           'action_duration', 'think_total', 'typing_events', 'typing_pose',
           'state_for', 'gaze_for']