# -*- coding: utf-8 -*-
"""開發者模式：右鍵菜單「表情檢查」——選一個表情後循環播放 3 次。

PetWindow（main.py）持有播放狀態機，每一幀把這裡算出的覆寫值套到桌寵屬性上；
本模組只放純資料與時間軸計算（無 Qt 依賴，方便單元測試）：

* :func:`catalog`        指定 IP 的表情清單
                         龍寶：14 個眼嘴預設（EXPR_PRESETS）＋ 暈頭抱頭 / 打瞌睡 / 甦醒
                         阿蜥：普通 / 開心 / 生氣 / 專注 / 半瞇 / 打瞌睡
* :func:`start_state`     建立一次預覽（共 LOOPS = 3 次循環，每次 = show + gap）
* :func:`phase_at`        查詢某一時刻位於第幾次循環、顯示中或間隔中
* :func:`loonbao_frame`   龍寶在該時刻要套用的屬性覆寫
* :func:`axi_frame`       阿蜥在該時刻要套用的屬性覆寫

預覽期間 PetWindow._tick 只跑預覽（不跑按鍵/語音/工作計時器）、_poll_state
只消耗輸入不套用、左鍵只允許拖動視窗，所以打字、移動或點擊鼠標都不會打斷
播放，方便逐一比對表情與截圖。"""
import math

LOOPS = 3
PRESET_SHOW_S = 1.6
PRESET_GAP_S = 0.45
DIZZY_GAP_S = 0.35
WAKE_GAP_S = 0.35
DOZE_NODS = 2
DOZE_TAIL_GAP_S = 0.30

LOONBAO_ORDER = ('happy', 'surprised', 'angry', 'sad', 'confused', 'wink',
                 'star', 'cheer', 'sleepy', 'dazed', 'whistle', 'idea',
                 'focus', 'yummy')
LOONBAO_LABELS = {
    'happy': '開心 happy', 'surprised': '驚訝 surprised', 'angry': '生氣 angry',
    'sad': '難過 sad', 'confused': '困惑 confused', 'wink': '眨眼吐舌 wink',
    'star': '星星眼 star', 'cheer': '歡呼 cheer', 'sleepy': '想睡 sleepy',
    'dazed': '發呆冒汗 dazed', 'whistle': '吹口哨 whistle', 'idea': '靈感 idea',
    'focus': '專注 focus', 'yummy': '好吃吐舌 yummy',
}
LOONBAO_SPECIALS = (
    ('dizzy', '暈頭抱頭 dizzy', 'dizzy'),
    ('doze', '打瞌睡 doze', 'doze'),
    ('wake', '甦醒 wake', 'wake'),
)
# key, label, eye_mode, mood, dozing
AXI_ITEMS = (
    ('normal', '普通 normal', 'normal', None, False),
    ('happy', '開心 happy（笑眼＋愛心）', 'happy', 'happy', False),
    ('angry', '生氣 angry（怒眼＋冒煙）', 'angry', 'angry', False),
    ('focus', '專注 focus（斜眼）', 'focus', None, False),
    ('lid', '半瞇 lid（橫線眼）', 'lid', None, False),
    ('doze', '打瞌睡 doze（閉眼＋Zzz）', 'doze', None, True),
)


def _smoothstep(u):
    u = max(0.0, min(1.0, float(u)))
    return u * u * (3.0 - 2.0 * u)


def _dizzy_timings():
    """(raise_sec, spin_sec, hold_sec, turns) — 與 loonbao_ip 的暈頭動作同步。"""
    try:
        import loonbao_ip as li
        return (float(li._DIZZY_RAISE_SEC), float(li._DIZZY_SPIN_SEC),
                float(li._DIZZY_HOLD_SEC), float(li._DIZZY_TURNS))
    except Exception:
        return 0.42, 1.16, 1.86, 2.0


def _doze_timings():
    """(nod_period_sec, wake_total_sec) — 與 loonbao_ip 的打瞌睡/甦醒時間軸同步。"""
    try:
        import loonbao_ip as li
        return float(li._DOZE_NOD_PERIOD), float(li._WAKE_TOTAL_S)
    except Exception:
        return 2.6, 1.24


def catalog(ip_key):
    """目前 IP 的表情清單；未知 IP 回傳 []（菜單顯示尚無清單）。"""
    key = str(ip_key or '').strip().lower()
    if key == 'loonbao':
        try:
            import loonbao_expression as lbe
            presets = list(lbe.EXPR_PRESETS.keys())
        except Exception:
            presets = list(LOONBAO_ORDER)
        order = ([k for k in LOONBAO_ORDER if k in presets]
                 + [k for k in presets if k not in LOONBAO_ORDER])
        out = [{'key': k, 'label': LOONBAO_LABELS.get(k, k), 'kind': 'preset',
                'show': PRESET_SHOW_S, 'gap': PRESET_GAP_S} for k in order]
        _r, _sp, hold, _turns = _dizzy_timings()
        nod_period, wake_total = _doze_timings()
        for k, label, kind in LOONBAO_SPECIALS:
            if kind == 'dizzy':
                out.append({'key': k, 'label': label, 'kind': 'dizzy',
                            'show': hold, 'gap': DIZZY_GAP_S})
            elif kind == 'doze':
                out.append({'key': k, 'label': label, 'kind': 'doze',
                            'show': DOZE_NODS * nod_period,
                            'gap': wake_total + DOZE_TAIL_GAP_S,
                            'nods': DOZE_NODS})
            elif kind == 'wake':
                out.append({'key': k, 'label': label, 'kind': 'wake',
                            'show': wake_total, 'gap': WAKE_GAP_S})
        return out
    if key == 'axi':
        return [{'key': k, 'label': lab, 'kind': 'axi', 'eye_mode': mode, 'mood': mood,
                 'dozing': dz, 'show': PRESET_SHOW_S, 'gap': PRESET_GAP_S}
                for (k, lab, mode, mood, dz) in AXI_ITEMS]
    return []


def start_state(ip_key, expr_key, t0):
    """建立一次預覽狀態；找不到表情回傳 None。"""
    key = str(ip_key or '').strip().lower()
    for item in catalog(key):
        if item['key'] == expr_key:
            st = dict(item)
            st['ip'] = key
            st['t0'] = float(t0)
            st['loops'] = LOOPS
            st['cycle'] = float(item['show']) + float(item['gap'])
            st['total'] = st['cycle'] * LOOPS
            st['_last_show_loop'] = -1
            return st
    return None


def phase_at(st, now):
    """回傳 {'done','loop','showing','t','elapsed'}；elapsed 由 st['t0'] 起算。"""
    elapsed = float(now) - float(st['t0'])
    total = float(st.get('total') or (st['cycle'] * int(st.get('loops', LOOPS))))
    if elapsed < 0.0:
        elapsed = 0.0
    if elapsed >= total:
        return {'done': True, 'loop': int(st.get('loops', LOOPS)) - 1,
                'showing': False, 't': 0.0, 'elapsed': elapsed}
    cyc = float(st['cycle'])
    idx = int(elapsed // cyc)
    if idx >= int(st.get('loops', LOOPS)):
        idx = int(st.get('loops', LOOPS)) - 1
    t = elapsed - idx * cyc
    return {'done': False, 'loop': idx, 'showing': t < float(st['show']),
            't': t, 'elapsed': elapsed}


def loonbao_frame(st, showing, t, new_show, now):
    """龍寶：本幀要套用的預覽覆寫。

    keys: expr / neutral / force_dizzy / raise / phase / dozing / nods / wake_restart
    """
    kind = st.get('kind')
    out = {'expr': None, 'neutral': False, 'force_dizzy': False,
           'raise': 1.0, 'phase': 0.0, 'dozing': False, 'nods': DOZE_NODS,
           'wake_restart': False}
    if kind == 'preset':
        if showing:
            out['expr'] = st['key']
        else:
            out['neutral'] = True
        return out
    if kind == 'dizzy':
        r, spin, hold, turns = _dizzy_timings()
        if showing:
            out['force_dizzy'] = True
            if t < r:
                out['raise'] = _smoothstep(t / r) if r > 0 else 1.0
                out['phase'] = 0.0
            elif t < r + spin:
                out['raise'] = 1.0
                out['phase'] = (t - r) / spin * (2.0 * math.pi * turns)
            else:
                settle = max(1e-6, hold - r - spin)
                out['raise'] = 1.0 - _smoothstep((t - r - spin) / settle)
                out['phase'] = 2.0 * math.pi * turns
        return out
    if kind == 'doze':
        if showing:
            out['dozing'] = True
            out['nods'] = int(st.get('nods', DOZE_NODS))
        return out
    if kind == 'wake':
        if showing and new_show:
            out['wake_restart'] = True
        return out
    return out


def axi_frame(st, showing):
    """阿蜥：本幀要套用的眼型 / 情緒 / 打瞌睡覆寫。"""
    if showing:
        return {'eye_mode': st.get('eye_mode', 'normal'),
                'mood': st.get('mood'),
                'dozing': bool(st.get('dozing', False))}
    return {'eye_mode': 'normal', 'mood': None, 'dozing': False}


__all__ = ['LOOPS', 'catalog', 'start_state', 'phase_at',
           'loonbao_frame', 'axi_frame']
