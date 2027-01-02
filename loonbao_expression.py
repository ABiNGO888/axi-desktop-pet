"""Expression director for the second IP 龍寶 (Loonbao).

Turns two live signals into layered facial animation:
  1. text sources — user ASR text, reply/caption text, exact TTS cue text;
  2. work scenes — listening, thinking, answering, typing, mouse control,
     task notification/verification, alarm, music, doze, shift sign, delete,
     and voice-action success / failure / confirmation.

Pure logic only (no Qt / no file I/O) so it can be unit-tested headlessly and
consumed by ``loonbao_ip._expression_state`` once per frame.

Design constraints kept from the art direction:
  * eyes / locked cheek line remain separate layers; this module only selects
    existing expression layers and small eye-layer transforms;
  * the head is never deformed; sway is a tiny whole-torso rotation around
    the planted hips (renderer already enforces the rigid head above waist);
  * speaking mouth is driven by the actual spoken characters (visemes) plus
    the TTS envelope, never a fixed metronome.
"""
from __future__ import annotations

import math
import re
import time

# Round 30 甦醒動畫 (must match loonbao_ip._WAKE_FRAME_S / _WAKE_TOTAL_S):
# two frames before the normal expression returns — barely-open eyes glancing
# left, then right, with the chunky "?" floating over the head.
_WAKE_FRAME_S = 0.62
_WAKE_FRAMES = 2
_WAKE_TOTAL_S = _WAKE_FRAME_S * _WAKE_FRAMES

# Manual ``pet.loonbao_expr`` presets (eyes, mouth) — same names as the v8/v9
# expression sheet so existing overrides keep working.
EXPR_PRESETS = {
    'happy': ('eyes_happy', 'mouth_laugh'),
    'surprised': ('eyes_surprised', 'mouth_surprise'),
    'angry': ('eyes_angry', 'mouth_pout'),
    'sad': ('eyes_sad', 'mouth_sad'),
    'confused': ('eyes_confused', 'mouth_confused'),
    'wink': ('eyes_wink', 'mouth_wink_tongue'),
    'star': ('eyes_star', 'mouth_laugh'),
    'cheer': ('eyes_happy', 'mouth_cheer'),
    'sleepy': ('eyes_sleepy', 'mouth_sleepy'),
    'dazed': ('eyes_dazed', 'mouth_daze'),
    'whistle': ('eyes_sleep', 'mouth_whistle'),
    'idea': ('eyes_surprised', 'mouth_laugh'),
    'focus': ('eyes_angry', 'mouth_neutral'),
    # Round 34 (遇到好吃的): 瞇眼（eyes_happy 彎彎笑眼）＋嘴角右下方伸出舌頭。
    'yummy': ('eyes_happy', 'mouth_yummy_tongue'),
}

# Text mood → (eyes, static mouth, default effect, default torso sway amp °).
TEXT_MOODS = {
    'neutral': ('eyes_open', 'mouth_neutral', None, 0.0),
    'happy': ('eyes_happy', 'mouth_laugh', 'sparkle', 0.7),
    'cheer': ('eyes_happy', 'mouth_cheer', 'sparkle', 0.9),
    'star': ('eyes_star', 'mouth_laugh', 'sparkle', 0.7),
    'surprised': ('eyes_surprised', 'mouth_surprise', 'exclaim', 0.0),
    'angry': ('eyes_angry', 'mouth_pout', 'steam', 0.0),
    'sad': ('eyes_sad', 'mouth_sad', 'tear', 0.0),
    'confused': ('eyes_confused', 'mouth_confused', 'question', 0.5),
    'wink': ('eyes_wink', 'mouth_wink_tongue', 'sparkle', 0.5),
    'sleepy': ('eyes_sleepy', 'mouth_sleepy', None, 0.0),
    'dazed': ('eyes_dazed', 'mouth_daze', 'sweat', 0.0),
    'whistle': ('eyes_sleep', 'mouth_whistle', None, 0.75),
    'idea': ('eyes_surprised', 'mouth_laugh', None, 0.55),
    'focus': ('eyes_angry', 'mouth_neutral', None, 0.0),
    'curious': ('eyes_open', 'mouth_wink_tongue', None, 0.4),
    # Round 34 (遇到好吃的): 瞇眼彎彎笑眼＋舌頭從嘴巴右下角伸出（舔嘴角），帶一點閃光。
    'yummy': ('eyes_happy', 'mouth_yummy_tongue', 'sparkle', 0.6),
}

MOOD_PRIORITY = ('angry', 'sad', 'surprised', 'confused', 'dazed', 'sleepy',
                 'yummy', 'star', 'cheer', 'wink', 'happy')

# Multilingual keyword tables (zh simplified/traditional, en, ja, ko).
_KEYWORDS = {
    'angry': (
        '生气', '生氣', '气死', '氣死', '愤怒', '憤怒', '混蛋', '讨厌', '討厭',
        '闭嘴', '閉嘴', '滚开', '滾開', '烦死', '煩死', '好烦', '好煩', '真烦', '真煩',
        '烦人', '煩人', '可恶', '可惡', '垃圾', '离谱', '離譜', '受够了', '受夠了',
        '气炸', '氣炸', '火大', '恼火', '惱火', '别烦我', '別煩我',
        'angry', 'furious', 'hate', 'annoying', 'ridiculous', 'shut up', 'stop it',
        'うざい', 'むかつく', '怒った', 'ふざけるな',
        '화나', '화가 나', '짜증', '열받',
    ),
    'sad': (
        '难过', '難過', '伤心', '傷心', '想哭', '哭泣', '哭了', '失恋', '失戀',
        '失败', '失敗', '搞砸', '遗憾', '遺憾', '后悔', '後悔', '孤单', '孤單',
        '寂寞', '委屈', '心碎', '绝望', '絕望', '失落', '沮丧', '沮喪', '不开心',
        '不開心', '不高兴', '不高興', '不舒服', '对不起', '對不起', '抱歉', '糟糕',
        'sad', 'unhappy', 'not happy', 'cry', 'crying', 'upset', 'lonely',
        'depressed', 'failed', 'failure', 'sorry', 'too bad',
        '悲しい', '泣きたい', 'ごめん', '残念', '失敗した',
        '슬퍼', '울었', '미안', '실패',
    ),
    'surprised': (
        '惊讶', '驚訝', '震惊', '震驚', '竟然', '居然', '没想到', '沒想到',
        '不会吧', '不會吧', '天啊', '哇塞', '哇哦', '太夸张', '太誇張', '真的假的',
        '怎么可能', '怎麼可能', '不可思议', '不可思議', '难以置信', '難以置信', '吓到', '嚇到',
        'amazing', 'unbelievable', 'wow', 'no way', 'omg', 'what?!', 'surprised',
        '信じられない', 'びっくり', 'えっ', '놀라', '헐', '대박',
    ),
    'confused': (
        '困惑', '疑惑', '不懂', '看不懂', '不明白', '为什么', '為什麼', '怎么办',
        '怎麼辦', '搞不清', '迷糊', '不确定', '不確定', '疑问', '疑問', '疑惑',
        '怎么回事', '怎麼回事', '啥意思', '什么情况', '什麼情況', '想一想', '思考',
        'confused', 'hmm', 'huh', 'why', 'puzzled', 'not sure', 'how come',
        'どうして', '分からない', 'なんで', '考え中',
        '왜', '모르겠', '고민',
    ),
    'star': (
        '好厉害', '好厲害', '太厉害', '太厲害', '真厉害', '真厲害', '好强', '好強',
        '太强了', '太強了', '好帅', '好帥', '好美', '崇拜', '偶像', '神仙', '神奇',
        '魔法', '梦想', '夢想', '梦幻', '夢幻', '闪闪发光', '閃閃發光', '惊艳', '驚艷',
        'incredible', 'magical', 'starstruck', 'awesome', 'so cool',
        'すごい', '最高', '神様', '신기', '멋져', '최고',
    ),
    'cheer': (
        '完成', '搞定', '成功', '通过', '通過', '达成', '達成', '胜利', '勝利',
        '太棒了', '好棒', '真棒', '棒极了', '棒極了', '完美', '厉害', '厲害',
        '太好了', '赞', '讚', '耶', '终于', '終於', '顺利', '順利', '已确认',
        '已確認', '已打开', '已打開', '已关闭', '已關閉', '收起来', '收起來',
        '搞定', '干得好', '幹得好', '恭喜',
        'congrats', 'congratulations', 'well done', 'perfect', 'excellent', 'done',
        'success', 'succeeded', 'great job', 'yay', 'woohoo',
        'やった', '成功した', 'おめでとう', '完璧', 'よくできました',
        '최고', '완료', '성공', '잘했어',
    ),
    'wink': (
        '调皮', '調皮', '开玩笑', '開玩笑', '嘿嘿', '略略', '猜猜', '逗你', '逗我',
        '开玩笑的', '開玩笑的', '嘻嘻', '哼哼', 'just kidding', 'kidding', 'tease',
        'wink', 'hehe', 'ふざけ', 'いたずら', '놀리', '메롱',
    ),
    'sleepy': (
        '好困', '很困', '困了', '想睡', '好累', '累死', '睡觉', '睡覺', '晚安',
        '困死', '打瞌睡', '犯困', '累趴', '没电了', '沒電了',
        'sleepy', 'tired', 'sleep', 'good night', 'goodnight', 'yawn',
        '眠い', 'ねむい', 'おやすみ', '疲れた', '졸려', '잘 자', '피곤',
    ),
    'dazed': (
        '无语', '無語', '傻眼', '发呆', '發呆', '呆住', '放空', '宕机', '宕機',
        '当机', '當機', '呆滞', '呆滯', '空白', '愣住', '懵了', '无语了', '無語了',
        'blank', 'speechless', 'dazed', 'zoned out', 'no comment',
        '呆然', 'ぼーっと', '無言', '멍하니', '어이없어',
    ),
    'yummy': (
        # Round 34 (遇到好吃的): 吃到／看到好吃的 → 瞇眼＋從嘴巴右下角吐舌頭。
        '好吃', '好好吃', '超好吃', '真好吃', '好吃極了', '好吃极了', '美味', '美味極了',
        '人間美味', '人间美味', '佳餚', '佳肴', '可口', '好香', '真香', '香甜', '流口水',
        '嘴饞', '嘴馋', '解饞', '解馋', '開胃', '开胃', '食指大動', '食指大动', '色香味',
        '想吃', '好想吃',
        'yummy', 'delicious', 'tasty', 'mouthwatering', 'mouth-watering',
        'scrumptious', 'delectable', 'savory', 'savoury', 'finger-licking',
        'おいしい', '美味しい', 'おいしそう', '美味しそう', 'うまい', '美味い', '絶品',
        '맛있', '맛집', '냠냠', '꿀맛', '먹고 싶', '군침',
    ),
    'happy': (
        '开心', '開心', '高兴', '高興', '快乐', '快樂', '太好了', '好棒', '喜欢',
        '喜歡', '爱你', '愛你', '谢谢', '謝謝', '感谢', '感謝', '哈哈', '嘿嘿',
        '嘻嘻', '不错', '不錯', '很好', '真好', '舒服', '满足', '滿足', '期待',
        '好玩', '有趣', '可爱', '可愛', '么么', '麼麼', '抱抱', '好耶',
        'happy', 'glad', 'joy', 'love', 'thank', 'thanks', 'great', 'nice', 'cool',
        'good', 'awesome', 'okay', 'ok', 'haha', 'lol', 'fun', 'cute',
        '嬉しい', '楽しい', 'ありがとう', '好き', '可愛い', 'わくわく',
        '기뻐', '행복', '좋아', '고마워', '감사', '귀여워',
    ),
}

_ERROR_WORDS = (
    '失败', '失敗', '错误', '錯誤', '无法', '無法', '找不到', '未找到', '不可用',
    '未安装', '未安裝', '不支持', '不支援', '异常', '異常', '不能', '没能', '沒能',
    '失去焦点', '沒有', '没有', 'error', 'failed', 'cannot', "can't", 'unable',
    'not found', 'unavailable', 'エラー', '失敗', 'できない', '오류', '실패', '못했',
)

_HEART_WORDS = ('爱你', '愛你', '喜欢', '喜歡', '谢谢', '謝謝', '感谢', '感謝',
                '抱抱', '么么', '么麼', 'love', 'thank', 'ありがとう', '好き',
                '고마워', '감사', '좋아', '❤', '💕', '💖', '🥰', '😍')
_EMOJI = (
    ('happy', '😂🤣😄😊🙂😍🥰❤️💕👍'),
    ('yummy', '😋🤤'),
    ('angry', '😡😠🤬'),
    ('sad', '😢😭😞😔💔'),
    ('surprised', '😲😱🤯'),
    ('confused', '🤔😕'),
    ('cheer', '🥳🎉✨🎊'),
    ('sleepy', '😴🥱'),
    ('dazed', '😶😑'),
)

# Pre-tokenized keyword specs: ASCII tokens use word boundaries, everything else
# is a plain substring count (Chinese/Japanese/Korean have no spaces).
_COMPILED = {}
for _mood, _words in _KEYWORDS.items():
    _specs = []
    for _w in _words:
        _wl = _w.casefold()
        if _wl.isascii() and re.fullmatch(r"[a-z0-9' !?]+", _wl):
            _pat = r'(?<![a-z0-9])' + re.escape(_wl) + r'(?![a-z0-9])'
            _specs.append((_w, re.compile(_pat)))
        else:
            _specs.append((_w, None))
    _COMPILED[_mood] = _specs


def _hit_count(text_cf: str, mood: str) -> tuple[int, str]:
    best = ''
    count = 0
    for raw, pat in _COMPILED.get(mood, ()):
        if pat is not None:
            n = len(pat.findall(text_cf))
        else:
            n = text_cf.count(raw.casefold())
        if n:
            count += n
            if not best:
                best = raw
    for em in _EMOJI:
        if em[0] == mood:
            for ch in em[1]:
                if ch in text_cf:
                    count += 1
                    if not best:
                        best = ch
    return count, best


def is_error_text(text: str) -> bool:
    t = str(text or '').casefold()
    return any(w in t for w in _ERROR_WORDS)


def analyze_text(text: str) -> dict:
    """Classify one utterance / caption / sentence into a Loonbao mood.

    Returns ``{'mood', 'intensity', 'fx', 'hits', 'label'}``. Moods map to
    layers in :data:`TEXT_MOODS`; ``fx`` may be overridden by content (e.g.
    gratitude/love shows a heart instead of generic sparkles).
    """
    raw = str(text or '')
    t = raw.strip().casefold()
    if not t:
        return {'mood': 'neutral', 'intensity': 0.0, 'fx': None, 'hits': 0,
                'label': 'neutral'}
    scores = {}
    labels = {}
    for mood in _KEYWORDS:
        n, label = _hit_count(t, mood)
        # Negative forms must not be scored as positive.
        if mood == 'happy' and any(k in t for k in ('不开心', '不開心', '不高兴', '不高興',
                                                    '不快乐', '不快樂', 'not happy', 'unhappy')):
            n = 0
        if mood == 'yummy' and any(k in t for k in ('不好吃', '不美味', '不香', '難吃', '难吃',
                                                    'not delicious', 'not tasty', 'not yummy',
                                                    'まずい', '맛없')):
            n = 0
        if n:
            scores[mood] = n
            labels[mood] = label
    bang = raw.count('!') + raw.count('！')
    question = raw.count('?') + raw.count('？')
    fx = None
    if not scores:
        if any(k in t for k in _HEART_WORDS):
            scores['happy'] = 1
            labels['happy'] = 'heart'
            fx = 'heart'
        elif re.search(r'[.。…]{3,}|\.{3,}', raw):
            scores['dazed'] = 1
            labels['dazed'] = '...'
        elif question >= 2:
            scores['confused'] = 1
            labels['confused'] = '??'
        elif bang >= 2:
            scores['surprised'] = 1
            labels['surprised'] = '!!'
        else:
            return {'mood': 'neutral', 'intensity': 0.2, 'fx': None, 'hits': 0,
                    'label': 'neutral'}
    # Highest score wins; ties resolved by MOOD_PRIORITY (strong/negative first).
    best = max(scores, key=lambda m: (scores[m], -MOOD_PRIORITY.index(m)))
    hits = scores[best]
    intensity = min(1.0, 0.58 + 0.16 * min(2, hits - 1) + 0.09 * min(2, bang))
    if best == 'sad':
        intensity = max(intensity, 0.65)
    label = f'{best}:{labels.get(best, "")}'
    if fx is None:
        if any(k in t for k in _HEART_WORDS) and best in ('happy', 'cheer', 'wink'):
            fx = 'heart'
        else:
            fx = TEXT_MOODS[best][2]
    return {'mood': best, 'intensity': intensity, 'fx': fx, 'hits': hits,
            'label': label}


# ---------------------------------------------------------------------------
# Text-driven visemes (mouth shapes while speaking)
# ---------------------------------------------------------------------------
_TALK_CLOSED = 'mouth_neutral'
_TALK_SHAPES = ('mouth_talk_a', 'mouth_talk_b', 'mouth_talk_c')
_PUNCT = set('，。！？、；：,.!?;:…—~～()（）[]【】"\'“”‘’ \t\n\r-')
# Latin grapheme → viseme index (0=a smallest, 1=b medium, 2=c widest).
_LATIN = {
    'a': 2, 'o': 2, 'e': 1, 'i': 1, 'y': 1, 'u': 0,
    'm': 0, 'b': 0, 'p': 0, 'w': 0, 'q': 0,
    'f': 1, 'v': 1, 'l': 1, 'r': 1,
}
_NUM = set('0123456789零一二三四五六七八九十百千万')


def _char_weight(ch: str) -> float:
    if ch in _PUNCT:
        return 0.55
    if ch.isascii():
        if ch.lower() in 'aeiouy':
            return 0.85
        if ch.isalnum():
            return 0.48
        return 0.35
    # CJK / kana / hangul: one syllable per character.
    return 1.0


def _char_viseme(ch: str, idx: int) -> int:
    """Return 0..2 mouth openness for one spoken character."""
    if ch in _PUNCT or not ch.strip():
        return -1  # pause
    low = ch.lower()
    if low in _LATIN:
        return _LATIN[low]
    if low.isascii():
        if low in _NUM:
            return 1 if (ord(low) & 1) else 2
        return 1
    # Chinese / Japanese / Korean: deterministic syllable-like cadence that
    # differs between adjacent characters; mix in position so repeated chars
    # ("哈哈", "谢谢") open differently.
    h = (ord(ch) * 37 + idx * 17 + (ord(ch) >> 3) * 11) % 10
    if h < 3:
        return 0
    if h < 7:
        return 1
    return 2


def _visible_chars(text: str) -> list[tuple[str, int]]:
    out = []
    for i, ch in enumerate(text):
        if ch in _PUNCT or ch.isspace() or (not ch.isalnum() and ord(ch) > 0x2E80):
            out.append((ch, i))
        elif ch.isalnum() or ord(ch) > 0x2E80:
            out.append((ch, i))
    return out


def viseme_at(text: str, now: float, *, start: float | None = None,
              duration: float | None = None, level: float = 0.5) -> dict:
    """Pick the mouth layer for ``text`` at time ``now``.

    With an audio cue (``start`` + ``duration``) progress follows the exact
    spoken sentence; without one it falls back to a ~4.6 char/s reading clock.
    Punctuation/whitespace closes the mouth briefly, and the TTS envelope
    (``level``) boosts or softens openness so quiet syllables stay small.
    """
    raw = str(text or '')
    chars = _visible_chars(raw)
    lvl = max(0.0, min(1.0, float(level or 0.0)))
    if not chars:
        if lvl > 0.018:
            shape = int(float(now) * 7.5) % 3
            return {'mouth': _TALK_SHAPES[shape], 'shape': shape, 'char': '', 'idx': 0}
        return {'mouth': _TALK_CLOSED, 'shape': -1, 'char': '', 'idx': 0}
    weights = [_char_weight(ch) for ch, _ in chars]
    total = sum(weights) or 1.0
    if start is not None and duration is not None and duration > 0.04:
        progress = max(0.0, min(0.9999, (float(now) - float(start)) / float(duration)))
    else:
        rate = 4.6  # characters per second when no cue timing is available
        progress = (float(now) * rate % max(1.0, len(chars))) / max(1.0, len(chars))
    target = progress * total
    acc = 0.0
    pick = len(chars) - 1
    for i, w in enumerate(weights):
        acc += w
        if target < acc:
            pick = i
            break
    ch, idx = chars[pick]
    shape = _char_viseme(ch, idx)
    lvl = max(0.0, min(1.0, float(level or 0.0)))
    if shape < 0:
        # Punctuation pause: brief lip closure while the voice falls silent.
        if lvl < 0.06:
            return {'mouth': _TALK_CLOSED, 'shape': -1, 'char': ch, 'idx': idx}
        return {'mouth': _TALK_SHAPES[0], 'shape': 0, 'char': ch, 'idx': idx}
    # Envelope modulation: a loud vowel opens wider, a quiet consonant smaller.
    if lvl > 0.66 and shape < 2:
        shape += 1
    elif lvl < 0.14 and shape > 0:
        shape -= 1
    if lvl < 0.018:
        return {'mouth': _TALK_CLOSED, 'shape': -1, 'char': ch, 'idx': idx}
    return {'mouth': _TALK_SHAPES[shape], 'shape': shape, 'char': ch, 'idx': idx}


# ---------------------------------------------------------------------------
# Scene resolution
# ---------------------------------------------------------------------------
_STATE_ATTR = '_loon_expr_dir'
_HOLD_HEARD = 2.8
_HOLD_ACTION = 2.6
_HOLD_CONFIRM = 10.0


def _f(v, default=0.0):
    try:
        x = float(v)
        return x if math.isfinite(x) else default
    except Exception:
        return default


def _spoken_cue(pet, now: float):
    """Return (text, start, duration) of the currently spoken TTS cue."""
    playback = getattr(pet, '_playback', None)
    cue = getattr(playback, 'cue', None) if playback is not None else None
    if cue is not None:
        start = _f(getattr(cue, 'start', 0.0))
        dur = _f(getattr(cue, 'duration', 0.0))
        text = str(getattr(cue, 'text', '') or '')
        if text and start - 0.08 <= now <= start + dur + 0.08:
            return text, start, max(0.05, dur)
    return '', None, None


def _reply_text(pet, now: float) -> str:
    text = str(getattr(pet, '_loon_reply_text', '') or '')
    at = _f(getattr(pet, '_loon_reply_at', 0.0))
    spoken = str(getattr(pet, '_loon_spoken_text', '') or '')
    spoken_at = _f(getattr(pet, '_loon_spoken_at', 0.0))
    if spoken and 0.0 <= now - spoken_at <= 2.2:
        return spoken
    if text and 0.0 <= now - at <= 4.0:
        return text
    return ''


def _classify_action(ok: bool, kind: str, message: str) -> tuple[str, str, str, float]:
    """Return (mood, fx, label, intensity) for one voice-action result."""
    kind_l = (kind or '').casefold()
    msg = str(message or '')
    low = msg.casefold()
    failed = (not ok) or is_error_text(msg)

    if kind_l in ('type_confirm_needed', 'type_confirm') and not failed:
        if any(k in msg for k in ('要送出', '要发送', '要傳送', '要传送', '确认送出', '確認送出',
                                  '要送出吗', '要送出嗎', '要发送吗', '要發送嗎')):
            return 'confused', 'question', 'confirm:send', 0.8
        if any(k in msg for k in ('已送出', '已发送', '已發送', '送出了', '已经送出', '已經送出',
                                  '已按回车', '已按回車', '已发送回车')):
            return 'cheer', 'sparkle', 'confirm:sent', 0.9
        if any(k in msg for k in ('取消', '放弃', '放棄', '不送了', '删掉', '刪掉')):
            return 'wink', 'sparkle', 'confirm:cancel', 0.65
        # Generic confirmation prompt (e.g. first-time app confirmation).
        return 'confused', 'question', 'confirm', 0.75

    if failed:
        if kind_l in ('deny', 'denied', 'forbidden', 'blocked', 'protected', 'dangerous'):
            return 'angry', 'steam', 'deny', 0.85
        if any(k in low for k in ('找不到', '未找到', '没有', '沒有', '不支持', '不支援',
                                  '焦点', '焦點', '不可用', '不确定', '不確定', '没安装',
                                  '沒安裝', '无法输入', '無法輸入')):
            return 'confused', 'question', 'fail:notfound', 0.75
        return 'sad', 'tear', 'fail', 0.75

    if kind_l == 'music':
        return 'cheer', 'sparkle', 'action:music', 0.85
    if kind_l in ('volume', 'volume_up', 'volume_down'):
        return 'wink', 'sparkle', 'action:volume', 0.65
    if kind_l in ('close', 'closed', 'kill', 'quit'):
        return 'cheer', 'sparkle', 'action:close', 0.8
    if kind_l in ('type', 'typed', 'type_confirm'):
        if any(k in msg for k in ('取消', '放弃', '放棄', '不送了')):
            return 'wink', 'sparkle', 'action:cancel', 0.65
        return 'cheer', 'sparkle', 'action:type', 0.9
    if kind_l in ('open', 'launch', 'open_app', 'open_url', 'app', 'url'):
        return 'happy', 'sparkle', 'action:open', 0.8
    if kind_l in ('next', 'prev', 'previous', 'pause', 'play', 'resume', 'stop', 'song'):
        return 'happy', 'none', 'action:music_ctl', 0.7
    return 'happy', 'sparkle', 'action:ok', 0.75


def _pick_scene(pet, now: float, *, speaking: float, music: float) -> dict:
    """Decide the active scene/mood/fx. Priority: alarm/task > action > speech
    > heard reaction > voice status > notice > music > typing/mouse > idle."""
    signing = getattr(pet, 'sign_state', 'hidden') != 'hidden'
    task_event = getattr(pet, '_task_event', None)
    alarms = getattr(pet, '_alarms', None)
    ringing = bool(getattr(alarms, 'ringing', False)) if alarms is not None else False
    if ringing or (signing and isinstance(task_event, dict) and task_event.get('alarm')):
        return {'scene': 'alarm', 'mood': 'surprised', 'fx': 'exclaim',
                'fx_power': 1.0, 'sway': 0.9, 'sway_rate': 6.0,
                'ttl': None, 'label': 'alarm', 'talk': False}
    if signing and isinstance(task_event, dict) and task_event:
        if task_event.get('verify_agent') or task_event.get('verify_token') or task_event.get('verified'):
            return {'scene': 'verify', 'mood': 'star', 'fx': 'sparkle',
                    'fx_power': 1.0, 'sway': 0.8, 'sway_rate': 3.4,
                    'ttl': None, 'label': 'verify', 'talk': False}
        status = str(task_event.get('status') or '')
        if status == 'completed':
            return {'scene': 'task_done', 'mood': 'cheer', 'fx': 'sparkle',
                    'fx_power': 1.0, 'sway': 0.9, 'sway_rate': 3.6,
                    'ttl': None, 'label': 'task:completed', 'talk': False}
        if status == 'failed':
            return {'scene': 'task_failed', 'mood': 'sad', 'fx': 'tear',
                    'fx_power': 1.0, 'sway': 0.0, 'sway_rate': 2.0,
                    'ttl': None, 'label': 'task:failed', 'talk': False}
        if status == 'needs_confirmation':
            return {'scene': 'task_confirm', 'mood': 'confused', 'fx': 'question',
                    'fx_power': 0.9, 'sway': 0.4, 'sway_rate': 2.4,
                    'ttl': None, 'label': 'task:needs_confirmation', 'talk': False}
        return {'scene': 'task', 'mood': 'happy', 'fx': 'sparkle',
                'fx_power': 0.8, 'sway': 0.5, 'sway_rate': 2.6,
                'ttl': None, 'label': 'task', 'talk': False}
    if signing:
        # Manual / shift sign board without a task payload: greeting pose.
        return {'scene': 'sign', 'mood': 'happy', 'fx': 'sparkle',
                'fx_power': 0.9, 'sway': 0.6, 'sway_rate': 2.6,
                'ttl': None, 'label': 'sign', 'talk': False}

    # 1) voice-action result cue (success / failure / pending confirmation)
    action = getattr(pet, '_loon_action', None)
    until = _f(getattr(pet, '_loon_action_until', 0.0))
    if isinstance(action, dict) and now < until:
        mood, fx, label, inten = _classify_action(
            bool(action.get('ok')), str(action.get('kind') or ''),
            str(action.get('message') or ''))
        rem = max(0.0, until - now)
        confirm = label.startswith('confirm:') and label not in ('confirm:sent', 'confirm:cancel')
        sway = 0.0 if mood == 'angry' else (0.7 if mood in ('cheer', 'happy', 'wink') else 0.35)
        return {'scene': 'confirm' if confirm else 'action', 'mood': mood, 'fx': fx,
                'fx_power': min(1.0, rem / 0.35) * min(1.0, 0.55 + 0.45 * inten),
                'sway': sway, 'sway_rate': 3.2, 'ttl': until,
                'label': 'action:' + label, 'talk': False,
                'mood_intensity': inten}

    # 2) speaking / exact TTS sentence (mouth handled by viseme)
    cue_text, cue_start, cue_dur = _spoken_cue(pet, now)
    if speaking > 0.03 or cue_text:
        text = cue_text or _reply_text(pet, now)
        info = analyze_text(text)
        mood = info['mood']
        fx = info['fx'] if mood != 'neutral' else None
        return {'scene': 'speaking', 'mood': mood, 'fx': fx,
                'fx_power': min(1.0, 0.55 + 0.45 * info['intensity']) if fx else 0.0,
                'sway': TEXT_MOODS[mood][3], 'sway_rate': 3.0,
                'ttl': None, 'label': 'speak:' + info['label'], 'talk': True,
                'speak_text': text, 'cue_start': cue_start, 'cue_dur': cue_dur,
                'level': speaking, 'mood_intensity': info['intensity']}

    # 2b) just finished a sentence: keep its facial mood for a beat so the
    # reply's emotion does not snap straight back to the user's older mood.
    spoken = str(getattr(pet, '_loon_spoken_text', '') or '')
    spoken_at = _f(getattr(pet, '_loon_spoken_at', 0.0))
    if spoken and 0.0 <= now - spoken_at <= 1.15:
        info = analyze_text(spoken)
        if info['mood'] != 'neutral':
            rem = 1.15 - (now - spoken_at)
            return {'scene': 'speaking_hold', 'mood': info['mood'], 'fx': info['fx'],
                    'fx_power': min(1.0, rem / 0.35) * min(1.0, 0.6 + 0.4 * info['intensity']),
                    'sway': TEXT_MOODS[info['mood']][3], 'sway_rate': 3.0,
                    'ttl': spoken_at + 1.15, 'label': 'speak_hold:' + info['label'],
                    'talk': False, 'mood_intensity': info['intensity']}

    # 3) user text reaction (ASR line) — hold briefly so it reads as a reaction.
    heard = str(getattr(pet, '_loon_heard_text', '') or '')
    heard_at = _f(getattr(pet, '_loon_heard_at', 0.0))
    if heard and 0.0 <= now - heard_at < _HOLD_HEARD:
        info = analyze_text(heard)
        if info['mood'] != 'neutral':
            rem = _HOLD_HEARD - (now - heard_at)
            return {'scene': 'heard', 'mood': info['mood'], 'fx': info['fx'],
                    'fx_power': min(1.0, rem / 0.4) * min(1.0, 0.6 + 0.4 * info['intensity']),
                    'sway': TEXT_MOODS[info['mood']][3], 'sway_rate': 3.0,
                    'ttl': heard_at + _HOLD_HEARD, 'label': 'heard:' + info['label'],
                    'talk': False, 'mood_intensity': info['intensity']}

    # 4) voice pipeline status → listening / thinking / error / farewell
    status = str(getattr(pet, '_voice_status', '') or '')
    st_low = status.casefold()
    if status:
        # Errors can embed words like "加载"/"识别"; classify them first.
        if any(k in status for k in ('错误', '錯誤', '出错', '出錯', '失败', '失敗',
                                     '无法', '無法', '异常', '異常', 'error', 'failed')):
            return {'scene': 'error', 'mood': 'sad', 'fx': 'tear',
                    'fx_power': 0.8, 'sway': 0.0, 'sway_rate': 2.0,
                    'ttl': None, 'label': 'error', 'talk': False}
        if any(k in status for k in ('聆听', '聆聽')) or 'listening' in st_low:
            return {'scene': 'listening', 'mood': 'neutral', 'fx': 'listen',
                    'fx_power': 0.9, 'sway': 0.55, 'sway_rate': 2.2,
                    'ttl': None, 'label': 'listening', 'talk': False}
        if any(k in status for k in ('识别', '識別', '思考', '处理', '處理', '准备', '準備',
                                     '加载', '加載', '问题', '問題')):
            return {'scene': 'thinking', 'mood': 'confused', 'fx': 'thinking',
                    'fx_power': 0.85, 'sway': 0.45, 'sway_rate': 2.0,
                    'ttl': None, 'label': 'thinking', 'talk': False}
        if any(k in status for k in ('音色已确认', '音色已確認', '已确认', '已確認')):
            return {'scene': 'notice', 'mood': 'cheer', 'fx': 'sparkle',
                    'fx_power': 0.9, 'sway': 0.8, 'sway_rate': 3.4,
                    'ttl': None, 'label': 'voice_verified', 'talk': False}
        if any(k in status for k in ('待机', '待機', '结束', '結束', '再见', '再見', 'bye')):
            return {'scene': 'farewell', 'mood': 'happy', 'fx': 'sparkle',
                    'fx_power': 0.5, 'sway': 0.5, 'sway_rate': 2.4,
                    'ttl': None, 'label': 'farewell', 'talk': False}
        if any(k in status for k in ('回答', '说话', '說話', 'speaking', 'answering')):
            info = analyze_text(_reply_text(pet, now))
            return {'scene': 'answer_wait', 'mood': info['mood'],
                    'fx': info['fx'] if info['mood'] != 'neutral' else None,
                    'fx_power': 0.6 if info['mood'] != 'neutral' else 0.0,
                    'sway': TEXT_MOODS[info['mood']][3], 'sway_rate': 3.0,
                    'ttl': None, 'label': 'answer_wait', 'talk': False}
        if any(k in status for k in ('关闭', '關閉', '停用', '取消了')):
            return {'scene': 'farewell', 'mood': 'neutral', 'fx': None,
                    'fx_power': 0.0, 'sway': 0.0, 'sway_rate': 2.0,
                    'ttl': None, 'label': 'closing', 'talk': False}

    # 5) single-wake "?" query state → happy greeting; confused is reserved for not understanding
    gate = getattr(pet, '_wake_gate', None)
    try:
        pending = bool(gate.pending(now)) if gate is not None else False
    except Exception:
        pending = False
    if pending:
        return {'scene': 'wake_query', 'mood': 'happy', 'fx': 'sparkle',
                'fx_power': 0.8, 'sway': 0.6, 'sway_rate': 2.6,
                'ttl': None, 'label': 'wake_query', 'talk': False}

    # 6) generic notice (voice action / settings / error bubbles)
    notice = str(getattr(pet, '_notice', '') or '')
    notice_until = _f(getattr(pet, '_notice_until', 0.0))
    if notice and now < notice_until:
        info = analyze_text(notice)
        error = is_error_text(notice)
        if info['mood'] != 'neutral' or error:
            mood = info['mood']
            fx = info['fx']
            if mood == 'neutral':
                mood, fx = 'confused', 'question'
            rem = max(0.0, notice_until - now)
            return {'scene': 'notice', 'mood': mood, 'fx': fx,
                    'fx_power': min(1.0, rem / 0.4) * (0.85 if error else 0.75),
                    'sway': TEXT_MOODS[mood][3] * 0.8, 'sway_rate': 3.0,
                    'ttl': notice_until, 'label': 'notice:' + info['label'],
                    'talk': False, 'mood_intensity': info['intensity']}

    # 7) listening to music
    # 聽音樂（與阿蜥同規則）：身體搖擺＋節拍點頭＋陶醉閉眼節律＋音符全部由
    # loonbao_ip / animation_rig 的共享規則驅動；表情場景本身不再額外搖擺
    # （sway=0，避免和共享搖擺疊加），只保留開心的臉與一點閃光。
    if music > 0.04:
        return {'scene': 'music', 'mood': 'happy', 'fx': 'sparkle',
                'fx_power': 0.35 + 0.35 * music, 'sway': 0.0, 'sway_rate': 3.1,
                'ttl': None, 'label': 'music', 'talk': False}

    # 8) delete / crumple pose → determined face
    if getattr(pet, '_delete_pose', None) is not None:
        return {'scene': 'delete', 'mood': 'angry', 'fx': 'steam',
                'fx_power': 0.6, 'sway': 0.0, 'sway_rate': 2.0,
                'ttl': None, 'label': 'delete', 'talk': False}

    # 9) typing / mouse control → focus
    current = str(getattr(pet, 'current', 'idle') or 'idle')
    typing = bool(getattr(pet, '_typing_active', False) or current == 'type')
    mouse = bool(getattr(pet, '_mouse_active', False) or current == 'mouse')
    if typing:
        return {'scene': 'typing', 'mood': 'neutral', 'fx': None,
                'fx_power': 0.0, 'sway': 0.0, 'sway_rate': 2.0,
                'ttl': None, 'label': 'typing', 'talk': False}
    if mouse:
        return {'scene': 'mouse', 'mood': 'neutral', 'fx': None,
                'fx_power': 0.0, 'sway': 0.0, 'sway_rate': 2.0,
                'ttl': None, 'label': 'mouse', 'talk': False}

    # 10) shared idle choreography (hug / look / curious / whistle / think).
    # Handled after real typing/mouse scenes so real user input always wins.
    idle_info = getattr(pet, '_loonbao_idle_info', None)
    if isinstance(idle_info, dict) and idle_info.get('action') in ('hug', 'look', 'curious',
                                                                   'whistle', 'think'):
        ia = idle_info.get('action')
        if ia == 'hug':
            return {'scene': 'idle_hug', 'mood': 'neutral', 'fx': None,
                    'fx_power': 0.0, 'sway': 0.35, 'sway_rate': 2.0,
                    'ttl': None, 'label': 'idle:hug', 'talk': False}
        if ia == 'look':
            return {'scene': 'idle_look', 'mood': 'neutral', 'fx': None,
                    'fx_power': 0.0, 'sway': 0.28, 'sway_rate': 1.8,
                    'ttl': None, 'label': 'idle:look', 'talk': False}
        if ia == 'curious':
            # 阿蜥的發呆張望（伸舌＋左右瞟）——龍寶用同一條 gaze 路徑＋吐舌嘴型。
            return {'scene': 'idle_curious', 'mood': 'curious', 'fx': None,
                    'fx_power': 0.0, 'sway': 0.4, 'sway_rate': 2.2,
                    'ttl': None, 'label': 'idle:curious', 'talk': False}
        if ia == 'whistle':
            return {'scene': 'idle_whistle', 'mood': 'whistle', 'fx': None,
                    'fx_power': 0.0, 'sway': 0.75, 'sway_rate': 3.2,
                    'ttl': None, 'label': 'idle:whistle', 'talk': False}
        phase = idle_info.get('phase')
        if phase == 'ponder':
            return {'scene': 'idle_think', 'mood': 'confused', 'fx': 'question',
                    'fx_power': 0.86, 'sway': 0.35, 'sway_rate': 2.2,
                    'ttl': None, 'label': 'idle:ponder', 'talk': False}
        if phase == 'idea':
            return {'scene': 'idle_idea', 'mood': 'idea', 'fx': None,
                    'fx_power': 0.0, 'sway': 0.55, 'sway_rate': 3.6,
                    'ttl': None, 'label': 'idle:idea', 'talk': False}
        return {'scene': 'idle_type', 'mood': 'focus', 'fx': None,
                'fx_power': 0.0, 'sway': 0.0, 'sway_rate': 2.0,
                'ttl': None, 'label': 'idle:type', 'talk': False}

    return {'scene': 'idle', 'mood': 'neutral', 'fx': None, 'fx_power': 0.0,
            'sway': 0.0, 'sway_rate': 2.0, 'ttl': None, 'label': 'idle', 'talk': False}


def resolve_expression(pet, now: float, *, dozing: bool, sleep_deep: float,
                       speaking: float, music: float, dizzy: bool,
                       lid: float = 0.0, wake_t: float = -1.0) -> dict:
    """Full expression state consumed by the Loonbao renderer each frame.

    ``wake_t`` (round 30) is the wake-up animation clock in seconds since the
    doze episode ended (negative = no wake animation running).
    """
    # Preserve existing precedence: dizzy > doze/wake > manual override.
    if dizzy:
        idx = int(now * 12.5) % 16
        return {'eyes': f'dizzy_eyes_f{idx:02d}', 'mouth': 'mouth_dizzy',
                'stars': f'stars_f{int(now * 12.5) % 16:02d}', 'fx': None,
                'fx_power': 0.0, 'eye_scale': 1.0, 'eye_dx': 0.0, 'eye_dy': 0.0,
                'sway_deg': 0.0, 'sway_rate': 2.0, 'scene': 'dizzy',
                'mood': 'dizzy', 'label': 'dizzy', 'talk': False}
    if (not dozing and 0.0 <= wake_t < _WAKE_TOTAL_S
            and getattr(pet, 'sign_state', 'hidden') == 'hidden'):
        # Round 30 甦醒動畫: 兩幀 — frame 0 微微張開眼往左看, frame 1 往右看,
        # 兩幀頭頂都有「?」(fx=question); 眼用程序化眼簾 gradual lid 由 0.86 張開到 0.10,
        # 之後才回到正常表情/動作。
        frame_i = 0 if wake_t < _WAKE_FRAME_S else 1
        u = max(0.0, min(1.0, (wake_t - frame_i * _WAKE_FRAME_S) / _WAKE_FRAME_S))
        lid_w = (0.86 - 0.42 * u) if frame_i == 0 else (0.44 - 0.34 * u)
        gx = -0.85 if frame_i == 0 else 0.85
        return {'eyes': 'eyes_sleepy', 'mouth': 'mouth_sleepy', 'stars': None,
                'fx': 'question', 'fx_power': 0.92, 'eye_scale': 1.0,
                'eye_dx': 0.0, 'eye_dy': 0.0, 'sway_deg': 0.0, 'sway_rate': 2.0,
                'scene': 'wake', 'mood': 'sleepy', 'label': f'wake:{frame_i}',
                'talk': False, 'procedural_eyes': True,
                'eye_lid': max(0.0, min(1.0, lid_w)), 'wake_frame': frame_i,
                'eye_gaze': (gx, 0.0)}
    if dozing:
        # 打瞌睡 (round 30): 眼神慢慢閉上 — 第 1 次點頭 80%、第 2 次點頭 100%，
        # 之後全閉。眼睛由 renderer 用程序化 _draw_eyes 以 eye_lid 畫，
        # 嘴巴一律用「微張、兩嘴角微垂」的嘴型；點頭/口水/Zzz/深睡呼吸由
        # loonbao_ip 依 dozing 時間軸程序化疊加。
        eyes = 'eyes_sleep' if sleep_deep > 0.05 else 'eyes_sleepy'
        return {'eyes': eyes, 'mouth': 'mouth_doze', 'stars': None, 'fx': None,
                'fx_power': 0.0, 'eye_scale': 1.0, 'eye_dx': 0.0, 'eye_dy': 0.0,
                'sway_deg': 0.0, 'sway_rate': 2.0, 'scene': 'sleep',
                'mood': 'sleep', 'label': 'sleep', 'talk': False,
                'procedural_eyes': True,
                'eye_lid': max(0.0, min(1.0, float(lid)))}
    override = getattr(pet, 'loonbao_expr', None)
    if override in EXPR_PRESETS:
        eyes, mouth = EXPR_PRESETS[override]
        mood_data = TEXT_MOODS.get(override)
        fx = mood_data[2] if mood_data else None
        return {'eyes': eyes, 'mouth': mouth, 'stars': None, 'fx': fx,
                'fx_power': 0.9 if fx else 0.0, 'eye_scale': 1.0, 'eye_dx': 0.0,
                'eye_dy': 0.0, 'sway_deg': 0.0, 'sway_rate': 2.0,
                'scene': 'override', 'mood': override, 'label': 'override:' + override,
                'talk': False}
    if getattr(pet, '_dev_expr_neutral', False):
        # 開發者模式・表情檢查：兩次循環之間的短暫休息幀，強制回中性待機臉
        # （不讓殘留的語音/通知/任務 cue 在間隔裡冒出來干擾比對）。
        return {'eyes': 'eyes_open', 'mouth': 'mouth_neutral', 'stars': None, 'fx': None,
                'fx_power': 0.0, 'eye_scale': 1.0, 'eye_dx': 0.0, 'eye_dy': 0.0,
                'sway_deg': 0.0, 'sway_rate': 2.0, 'scene': 'idle', 'mood': 'neutral',
                'label': 'dev_preview_gap', 'talk': False}

    pick = _pick_scene(pet, now, speaking=speaking, music=music)
    mood = pick['mood']
    eyes, mouth, _default_fx, _sway = TEXT_MOODS.get(mood, TEXT_MOODS['neutral'])
    fx = pick.get('fx')
    if fx is None and mood != 'neutral' and not pick.get('talk'):
        fx = _default_fx
    talk = bool(pick.get('talk'))
    # Holding the sign and speaking at the same time: the task/alarm scene keeps
    # its eyes + fx (cheer / star / exclaim), while the mouth follows the TTS
    # viseme exactly like Axi's task voice. Without voice this stays closed.
    if (not talk and pick['scene'] in ('task_done', 'task_failed', 'task_confirm',
                                       'task', 'verify')):
        cue_text, cue_start, cue_dur = _spoken_cue(pet, now)
        if speaking > 0.03 or cue_text:
            talk = True
            pick = dict(pick)
            pick['speak_text'] = cue_text or _reply_text(pet, now)
            pick['cue_start'] = cue_start
            pick['cue_dur'] = cue_dur
            pick['level'] = speaking

    # Track when the visible scene/mood/fx combination started for intro
    # animations (eye pop, shake, wink decay, fade-out).
    try:
        d = pet.__dict__.setdefault(_STATE_ATTR, {})
    except Exception:
        d = {}
    key = (pick['scene'], mood, fx)
    if d.get('key') != key:
        d['key'] = key
        d['t0'] = now
    t = max(0.0, now - _f(d.get('t0'), now))

    # A wink is a beat, not a permanent face: relax to a warm smile after 0.9s.
    if mood == 'wink' and pick['scene'] in ('heard', 'notice', 'action', 'answer_wait',
                                            'farewell', 'speaking', 'speaking_hold') and t > 0.9:
        mood = 'happy'
        eyes, mouth, _ = TEXT_MOODS['happy']
        if fx == 'sparkle':
            fx = 'sparkle'

    # Text-driven mouth while speaking; falls back to static mood mouth only
    # when the voice envelope has completely stopped.
    viseme = None
    if talk:
        text = pick.get('speak_text') or _reply_text(pet, now)
        viseme = viseme_at(text, now, start=pick.get('cue_start'),
                           duration=pick.get('cue_dur'),
                           level=pick.get('level', speaking))
        mouth = viseme['mouth']
        if viseme['shape'] < 0 and pick.get('level', 0.0) < 0.06 and not text:
            mouth = 'mouth_neutral'

    # Quick blink only on the open eye; expressive eyes keep their shape.
    if eyes == 'eyes_open' and lid > 0.62:
        eyes = 'eyes_sleep'

    # 聽音樂（與阿蜥同規則）：陶醉時閉眼（eyes_sleep）、睜開時圓眼；
    # 閉眼節律由 main._tick_music 的 eye_blink_until（time.time 紀元秒）驅動。
    if pick.get('scene') == 'music' and music > 0.04:
        blink_until = float(getattr(pet, 'eye_blink_until', 0.0) or 0.0)
        eyes = 'eyes_sleep' if time.time() < blink_until else 'eyes_open'

    # Eye-layer motion (around eye midpoint; never deforms the head/cheek).
    eye_scale = 1.0
    eye_dx = 0.0
    eye_dy = 0.0
    if mood == 'surprised' and t < 0.42:
        p = max(0.0, min(1.0, t / 0.42))
        eye_scale = 1.0 + 0.085 * (1.0 - p) ** 2
    elif mood in ('star', 'cheer') and fx == 'sparkle':
        eye_scale = 1.0 + 0.014 * math.sin(now * 5.2)
    elif mood == 'angry' and pick['scene'] in ('delete', 'action'):
        decay = max(0.0, 1.0 - t / 0.55)
        eye_dx = math.sin(now * 58.0) * 1.5 * decay
    elif mood == 'happy' and pick['scene'] in ('action', 'task_done', 'verify'):
        eye_scale = 1.0 + 0.012 * math.sin(now * 4.0)

    fx_power = float(pick.get('fx_power') or 0.0)
    if pick.get('ttl') is not None:
        rem = max(0.0, float(pick['ttl']) - now)
        fx_power = min(fx_power, min(1.0, rem / 0.38))

    return {
        'eyes': eyes,
        'mouth': mouth,
        'stars': None,
        'fx': fx,
        'fx_power': max(0.0, min(1.0, fx_power)),
        'eye_scale': eye_scale,
        'eye_dx': eye_dx,
        'eye_dy': eye_dy,
        'sway_amp': float(pick.get('sway') or 0.0),
        'sway_rate': float(pick.get('sway_rate') or 2.0),
        'scene': pick['scene'],
        'mood': mood,
        'label': pick.get('label', pick['scene']),
        'talk': talk,
        'viseme': viseme,
    }


def describe_for_tests(pet, now: float, **kwargs) -> dict:
    """Small helper for previews/tests: strip raw viseme dict to plain fields."""
    ex = resolve_expression(pet, now, **kwargs)
    out = {k: v for k, v in ex.items() if k != 'viseme'}
    if ex.get('viseme'):
        out['viseme_char'] = ex['viseme'].get('char', '')
        out['viseme_shape'] = ex['viseme'].get('shape', -1)
    return out


__all__ = ['EXPR_PRESETS', 'TEXT_MOODS', 'analyze_text', 'is_error_text',
           'viseme_at', 'resolve_expression', 'describe_for_tests']