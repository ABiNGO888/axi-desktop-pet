# -*- coding: utf-8 -*-
"""阿蜥语音本机操作：白名单执行，绝不把语音内容交给 shell。

支持：打开计算器/记事本/画图/任务管理器/资源管理器/设置、打开网站、
打开已登记的 Windows 程序。所有动作都来自内置白名单或 config.json 的
voice_actions.apps 映射；未匹配到的内容返回空结果，交回本地 AI 正常聊天。

危险动作（关机、重启、格式化、删除、结束进程等）一律拒绝。
"""
import os
import re
import shutil
import subprocess
import sys
import threading
import time
import webbrowser
from pathlib import Path

try:
    import command_i18n as i18n
except Exception:  # 缺失时退回纯中文指令，不影响原有功能
    i18n = None

try:
    import music_channels
except Exception:  # 缺失时退回普通放音乐，不影响其它语音指令
    music_channels = None

LOG_PATH = Path(__file__).with_name("voice_actions.log")
_LOG_LOCK = __import__("threading").Lock()
# 最近一次 execute 命中的动作类型（music/media/close/app/url…），供对话层决定是否结束本轮聆听。
LAST_KIND = None


def _log(event, **fields):
    """记录语音操作链路，便于定位「说了没反应」。只写本地，不上传。"""
    try:
        line = time.strftime("[%Y-%m-%d %H:%M:%S] ") + event + " " + \
               " ".join("%s=%r" % (k, v) for k, v in fields.items()) + "\n"
        with _LOG_LOCK:
            with open(LOG_PATH, "a", encoding="utf-8") as fh:
                fh.write(line)
                if fh.tell() > 512 * 1024:
                    fh.seek(0)
                    data = fh.read()
                    fh.seek(0)
                    fh.truncate()
                    fh.write(data[-256 * 1024:])
    except Exception:
        pass


# SenseVoice 在繁体语境下会把「打开计算器」识别成「開啟計算器」。
# 只在白名单匹配前做字符级归一化，不改变真正执行的路径。
TRAD_TO_SIMP = {
    "開": "开", "啟": "启", "動": "动", "運": "运", "幫": "帮",
    "記": "记", "計": "计", "網": "网", "頁": "页", "瀏": "浏",
    "覽": "览", "設": "设", "畫": "画", "軟": "软", "體": "体",
    "應": "应", "檔": "档", "視": "视", "資": "资", "訊": "讯",
    "電": "电", "腦": "脑", "書": "书", "遊": "游", "話": "话",
    "語": "语", "業": "业", "產": "产", "尋": "寻", "聞": "闻",
    "聲": "声", "樂": "乐", "點": "点", "擊": "击", "關": "关",
    "閉": "闭", "後": "后", "裡": "里", "幾": "几", "樣": "样",
    "碼": "码", "種": "种", "調": "调", "將": "将", "減": "减",
    "統": "统", "個": "个", "筆": "笔", "飛": "飞", "鍵": "键", "寫": "写",
}
WORD_FIX = {"程式": "程序", "軟體": "软件", "檔案": "文件", "相關": "相关"}
_TRAD_RE = re.compile("|".join(sorted(TRAD_TO_SIMP, key=len, reverse=True))) if TRAD_TO_SIMP else None

DENY_WORDS = (
    "关机", "關機", "重启", "重啟", "重新启动", "重新啟動", "格式化", "删除", "刪除",
    "清空", "结束进程", "結束進程", "杀进程", "殺進程", "shutdown", "restart",
    "format", "taskkill", "kill",
)
VERBS = ("帮我打开", "幫我打開", "打开", "打開", "开启", "開啟", "启动", "啟動", "运行", "運行")

# 語音接管打字：「在記事本裡輸入：你好，然後按回車」。
# 只認「指定軟件 + 輸入動詞 + 內容 + 可選送出」句式；內容原樣送入目標視窗，不經過 shell。
_TYPING_VERBS = r"(?:输入|輸入|打字|打上|打入|打到|键入|鍵入|填写|填寫|填入|写上|寫上|写下|寫下|写到|寫到|放进|放進)"
_TYPING_TAIL_RE = re.compile(
    r"(?P<pre>\s*[，,；;]?\s*)"
    r"(?:(?P<then>然后|然後|再|接着|接著|最后|最後|并且|並且|并|並)\s*)?"
    r"(?:(?:按|按下|按一下|敲|敲一下)\s*)?"
    r"(?P<token>(?:回(?:车|車)键?|enter键?|enter|return)(?:\s*(?:发送|發送|送出|提交|send))?"
    r"|(?:发送|發送|送出|提交|send)(?:\s*(?:回(?:车|車)键?|enter键?|enter|return))?)"
    r"[\s，,。.!！~～]*$", re.I)
_TYPING_BOX_WORDS = r"(?:的)?(?:聊天框|聊天窗口|聊天視窗|输入框|輸入框|对话框|對話框|搜索框|搜尋框|编辑框|編輯框|文本框|文字框)"
_TYPING_RE = re.compile(
    r"(?:(?:在|到|用|使用)\s*(?P<app_a>[^\n，,。；;：:、！!？?]{1,24}?)\s*" + _TYPING_BOX_WORDS + r"?\s*"
    r"(?:里面|裡面|里边|裡邊|里|裡|中|内|內|上)?"
    r"|(?:打开|打開|启动|啟動|开启|開啟)\s*(?P<app_b>[^\n，,。；;：:、！!？?]{1,24}?)\s*"
    r"(?:软件|軟件|程序|应用|應用)?\s*(?:之后|之後|后|後|然后|然後)?)"
    r"\s*[，,、]?\s*(?:帮我|幫我|给我|給我)?\s*(?P<verb>" + _TYPING_VERBS + r")", re.I)
_TYPING_PUT_VERBS = r"(?:输入到|輸入到|输入进|輸入進|打进|打進|打到|写到|寫到|输入|輸入|打入|打上|填入|填写|填寫)"
_TYPING_PUT_RE = re.compile(
    r"^(?:(?:请|請|麻烦|麻煩|帮我|幫我|给我|給我)\s*)?把\s*(?P<content>.+?)\s*"
    r"(?P<verb>" + _TYPING_PUT_VERBS + r")\s*(?:到|进|進|去|至)?\s*"
    r"(?P<app>[^\n，,。；;：:、！!？?]{1,24}?)\s*" + _TYPING_BOX_WORDS + r"?\s*"
    r"(?:里面|裡面|里边|裡邊|里|裡|中|内|內|上)?\s*$")
_TYPING_RECIPIENT_RE = re.compile(
    r"^(?:(?:帮我|幫我|请|請|麻烦|麻煩)\s*)?(?:在|到|用|使用)\s*"
    r"(?P<app>[^\n，,。；;：:、！!？?]{1,24}?)\s*(?:里|裡|中|上)?\s*"
    r"(?:跟|给|給|和|对|對|向)\s*(?P<who>[^\s，,。；;：:、！!？?]{1,20}?)\s*"
    r"(?:发消息说|發消息說|说|說|发|發|讲|講|输入|輸入|打字)\s*(?P<sep>[：:，,、]?)\s*(?P<rest>.+)$")
_TYPING_SPOKEN_PUNCT = (
    ("省略号", "……"), ("省略號", "……"), ("破折号", "——"), ("破折號", "——"),
    ("感叹号", "！"), ("感嘆號", "！"), ("惊叹号", "！"), ("驚嘆號", "！"), ("叹号", "！"), ("嘆號", "！"),
    ("问号", "？"), ("問號", "？"), ("句号", "。"), ("句號", "。"), ("句點", "。"),
    ("逗号", "，"), ("逗點", "，"), ("冒号", "："), ("冒號", "："),
    ("分号", "；"), ("分號", "；"), ("顿号", "、"), ("頓號", "、"),
    ("左引号", "“"), ("左引號", "“"), ("右引号", "”"), ("右引號", "”"),
    ("换行", "\n"), ("換行", "\n"), ("空格", " "),
)
_TYPING_SPOKEN_PUNCT_RE = re.compile("|".join(re.escape(k) for k, _v in sorted(_TYPING_SPOKEN_PUNCT, key=lambda x: -len(x[0]))))
_TYPING_SPOKEN_PUNCT_MAP = dict(_TYPING_SPOKEN_PUNCT)
_TYPING_BAD_START = ("什么", "什麼", "啥", "哪个", "哪個", "哪里", "哪裡", "哪儿", "哪兒",
                     "怎么", "怎麼", "为什么", "為什麼", "是否", "有没有", "有沒有",
                     "吗", "嗎", "呢", "吧")
_TYPING_BAD_PREFIX = ("不", "别", "別", "没", "沒", "勿", "禁止", "如何", "怎么", "怎麼",
                      "为什么", "為什麼", "什么", "什麼", "是不是", "有没有", "有沒有", "教我",
                      "刚刚", "剛剛", "刚才", "剛才", "平时", "平時", "平常", "经常", "經常",
                      "以前", "曾经", "曾經", "总是", "總是", "每天", "每次", "别人", "別人")

# 音乐播放：这类命令不是"打开某个 exe"，而是启动播放器并触发播放/切歌。
# 只做白名单内的播放器，绝不接受"播放 XX 文件/网址"这种任意参数。
PLAY_VERBS = ("播放", "播放下", "放首", "放一首", "放音乐", "放个音乐", "放一下音乐", "放点音乐",
              "来首", "来一首", "来点音乐", "来点歌", "放点歌", "放个歌", "放歌", "开音乐",
              "听歌", "听音乐", "听首歌")
NEXT_WORDS = ("下一首", "下一曲", "切歌", "换一首", "換一首", "下一首歌", "下一手", "下一守",
              "下首歌", "下首", "切下一首", "切到下一首", "换下一首", "换歌", "換歌")
PREV_WORDS = ("上一首", "上一曲", "前一首", "上首歌", "上一手", "上一守", "上一首歌",
              "前首歌", "回上一首", "回到上一首")
# 关掉：直接退出程序进程（不是媒体键）。用户明确要求「关掉音乐/关掉某程序」就退出它。
CLOSE_VERBS = ("关掉", "关闭", "关了", "退出")
CLOSE_MUSIC_WORDS = ("关掉音乐", "关闭音乐", "关了音乐", "把音乐关了", "把音乐关掉", "关音乐",
                     "关掉歌", "关了歌", "结束音乐", "結束音樂", "关掉歌曲")
# 停止播放：只停播（暂停），不退出程序。优先级要高于播放/暂停。
STOP_WORDS = ("停止音乐", "停止播放", "把音乐停掉", "音乐停掉", "停掉音乐", "把音乐停了",
              "音乐停了", "把音乐停止", "音乐停止", "把歌停掉", "停掉歌", "把歌停了",
              "别播放了", "別播放了", "不要放了", "不要播放",
              "关掉声音", "关闭声音", "把声音关掉")
PAUSE_WORDS = ("暂停", "暫停", "暂停音乐", "暫停音樂", "音乐暂停", "音樂暫停", "暂停播放", "暂停一下",
               "先暂停", "停一下", "停一下音乐", "停一下歌", "暂停歌", "别放了", "別放了", "先停一下")
MUSIC_APPS = {
    "网易云": "网易云音乐", "易云": "网易云音乐", "网抑云": "网易云音乐",
    "163音乐": "网易云音乐", "cloudmusic": "网易云音乐",
    "qq音乐": "qq音乐", "QQ音乐": "qq音乐", "q音": "qq音乐",
    "酷狗": "酷狗音乐", "kugou": "酷狗音乐",
    "汽水音乐": "汽水音乐",
}
# 兜底哨兵：不写死任何品牌。真正默认由 _detect_favorite_player() 按本机情况探测。
DEFAULT_MUSIC_APP = None
# 「按频道/歌单播放」支持的播放器（与 music_channels.SUPPORTED_APPS 保持一致）：
# 目前只有网易云音乐有可用的频道协议（orpheus:// webcmd）；点名其它播放器（QQ音乐等）
# 说「放点早晨的音乐」时退回普通放音乐。
_CHANNEL_CAPABLE_PLAYERS = ("网易云音乐",)

# 各播放器的用户数据目录（存在且最近修改＝用户最近在用它）。用于自动识别「常用播放器」。
_PLAYER_DATA_DIRS = {
    "网易云音乐": (r"%LOCALAPPDATA%\NetEase\CloudMusic", r"%APPDATA%\NetEase\CloudMusic"),
    "qq音乐": (r"%APPDATA%\Tencent\QQMusic", r"%LOCALAPPDATA%\Tencent\QQMusic"),
    "酷狗音乐": (r"%APPDATA%\KuGou", r"%LOCALAPPDATA%\KuGou"),
    "汽水音乐": (r"%LOCALAPPDATA%\Qishui", r"%APPDATA%\Qishui"),
}

# 语音识别在降质/小声输入下的常见同音近音误写。仅在"打开…"句式内做整句替换，
# 替换结果仍必须命中下方内置白名单或 config 白名单，不改变安全边界。
# 格式：(易错写法, 正确写法)；长词在前，避免子串先命中。
ASR_TYPO_FIX = (
    ("记算器", "计算器"), ("计算机", "计算器"), ("计箅器", "计算器"),
    ("记事薄", "记事本"), ("记录本", "记事本"),
    ("人物管理", "任务管理"), ("认务管理", "任务管理"),
    ("白度", "百度"), ("百渡", "百度"),
    ("逼站", "b站"), ("笔站", "b站"), ("B站", "b站"),
    ("维信", "微信"), ("威信", "微信"), ("微言", "微信"),
    ("芝乎", "知乎"), ("扣扣", "qq"),
    ("设订", "设置"), ("设定", "设置"), ("開起", "开启"), ("开起", "开启"),
    # ASR 常把「网易云」听成「易云 / 网抑云」；负向预查避免把「网易云」重复补成「网网易云」
    ("网抑云", "网易云"),
)


def _fix_typos(n):
    """在规范化文本上纠正高频同音错字；只影响白名单匹配，不执行命令。"""
    for wrong, right in ASR_TYPO_FIX:
        if wrong.lower() in n:
            n = n.replace(wrong.lower(), right.lower())
    # 「易云」单独出现=漏了「网」的网易云；已带「网」的不动
    n = re.sub(r"(?<!网)易云", "网易云", n)
    return n


_VOLUME_UP_RE = re.compile(
    r"(?:音量|声音).{0,12}?(?:调大|加大|开大|放大|调高|大声|大一点|大点|大些|高一点|高点)"
)
_VOLUME_UP_AFTER_RE = re.compile(
    r"(?:调大|加大|开大|放大|调高)(?:一点|点|一些)?(?:音量|声音)"
)
_VOLUME_DOWN_RE = re.compile(
    r"(?:音量|声音).{0,12}?(?:调小|减小|关小|放小|调低|小声|小一点|小点|小些|低一点|低点)"
)
_VOLUME_DOWN_AFTER_RE = re.compile(
    r"(?:调小|减小|关小|放小|调低)(?:一点|点|一些)?(?:音量|声音)"
)
# 不带「音量/声音」的简短口语：「大声一点」「小声一点」「大点声」「小点声」
_VOLUME_BARE_PREFIX = r"^(?:请|请帮我|帮我|麻烦|阿西|你|把|音乐|把音乐)?"
_VOLUME_BARE_SUFFIX = r"(?:一点|点|一些|些|点儿)?(?:吧|啊)?$"
_VOLUME_BARE_UP_RE = re.compile(
    _VOLUME_BARE_PREFIX + r"(?:大声|大点声|大一点声|大些声|调大|开大|放大|调高)" + _VOLUME_BARE_SUFFIX
)
_VOLUME_BARE_DOWN_RE = re.compile(
    _VOLUME_BARE_PREFIX + r"(?:小声|小点声|小一点声|小些声|调小|关小|放小|调低)" + _VOLUME_BARE_SUFFIX
)


def _volume_direction(n):
    """识别音量指令，返回 'up' / 'down' / None。

    支持「大声一点 / 小声一点 / 大点声 / 小点声」这类短口语，
    也支持带「音量/声音」的调大调小说法；普通聊天不会命中。
    """
    s = str(n or "")
    if not s or len(s) > 30:
        return None
    if _VOLUME_BARE_UP_RE.match(s) and not _VOLUME_BARE_DOWN_RE.match(s):
        return "up"
    if _VOLUME_BARE_DOWN_RE.match(s):
        return "down"
    if not any(w in s for w in ("音量", "声音")):
        return None
    up_at = max([m.end() for m in (
        _VOLUME_UP_RE.search(s), _VOLUME_UP_AFTER_RE.search(s)) if m] or [0])
    down_at = max([m.end() for m in (
        _VOLUME_DOWN_RE.search(s), _VOLUME_DOWN_AFTER_RE.search(s)) if m] or [0])
    if up_at == down_at:
        return None
    return "up" if up_at > down_at else "down"


# ---- 音乐指令的同音兜底：简短的「下一首/上一首/暂停音乐/把音乐停掉」等，ASR 常听成同音/近音字
# （如「下一手」「上衣首」「暂体」「切哥」）。仅在整句是很短的中文（≤9 个汉字、无外文/数字）时，
# 按无声调拼音做近音匹配，避免让普通长句/外语句子误触。
_SOUND_PATTERNS = {
    "close": ("关掉音乐", "关闭音乐", "把音乐关掉", "关音乐"),
    "stop": ("停止音乐", "停止播放", "把音乐停掉", "音乐停掉", "停掉音乐", "把音乐停了",
             "停止", "把歌停掉", "停掉歌", "关掉声音"),
    "next": ("下一首", "下一曲", "切歌", "换一首", "下一首歌", "下首歌", "换歌"),
    "prev": ("上一首", "上一曲", "前一首", "上一首歌", "上首歌"),
    "pause": ("暂停音乐", "音乐暂停", "把音乐暂停", "音乐暂停一下", "暂停播放", "暂停一下", "先暂停", "暂停"),
    "play": ("放音乐", "播放音乐", "来首歌", "听音乐", "播放", "放歌"),
}
_SOUND_PRIO = {"close": 5, "stop": 4, "next": 3, "prev": 3, "pause": 2, "play": 1}
_PY_CACHE = {}
_SOUND_FILLER = {"ba", "ya", "a", "ma", "ne", "le", "o", "yo", "ah", "de"}


def _py_syllables(text):
    if text in _PY_CACHE:
        return _PY_CACHE[text]
    try:
        from pypinyin import lazy_pinyin, Style
        out = lazy_pinyin(text, style=Style.NORMAL)
    except Exception:
        out = None
    _PY_CACHE[text] = out
    return out


def _py_parts(s):
    m = re.match(r"^(zh|ch|sh|[bpmfdtnlgkhjqxrzcsyw])?(.*)$", str(s or ""))
    return (m.group(1) or "", m.group(2) if m else "")


def _syl_sim(a, b):
    """2=同音，1=近音（同韵母/同声母/前后鼻音），0=不像。"""
    if a == b:
        return 2
    ia, fa = _py_parts(a)
    ib, fb = _py_parts(b)
    if fa and fa == fb:
        return 1
    if ia and ia == ib:
        return 1
    # 韵母只差字母顺序（如 ia≈ai：下一首→「带一手」）也算近音
    if fa and fb and len(fa) >= 2 and sorted(fa) == sorted(fb):
        return 1
    na, nb = fa.replace("ng", "n"), fb.replace("ng", "n")
    if na and na == nb:
        return 1
    return 0


def _sound_window_score(u, p):
    """等长音节窗口打分：返回 (exact, sim)。"""
    exact = sim = 0
    for x, y in zip(u, p):
        s = _syl_sim(x, y)
        if s == 2:
            exact += 1
        elif s == 1:
            sim += 1
    return exact, sim


def _sound_window_ok(exact, sim, n):
    if n <= 0:
        return False
    if exact == n:
        return True
    if n == 2:
        return exact == 1 and sim == 1      # 如「暂体」≈暂停；「暂时」不算
    return exact + sim == n and exact >= n - 2  # 3~4 音：允许最多 2 个近音，不允许不像的音节


def _sound_music_command(text):
    """把短中文句按同音/近音映射成 next/prev/pause/stop/close/play；不像则 None。"""
    t = str(text or "")
    if not t or re.search(r"[A-Za-z0-9\u3040-\u30ff\uac00-\ud7af]", t):
        return None
    han = "".join(re.findall(r"[\u3400-\u9fff]", t))
    if len(han) < 2 or len(han) > 9:
        return None
    u = _py_syllables(han)
    if not u:
        return None
    while len(u) > 2 and u[-1] in _SOUND_FILLER:
        u = u[:-1]
    if len(u) < 2:
        return None
    best = None  # (score, prio, -len, order, cmd)
    for order, (cmd, phrases) in enumerate(_SOUND_PATTERNS.items()):
        for ph in phrases:
            p = _py_syllables(ph)
            if not p:
                continue
            n = len(p)
            if n > len(u):
                continue
            for size in (n, n + 1):           # 允许命令里多一个语气词/衬字
                if size > len(u):
                    continue
                for i in range(0, len(u) - size + 1):
                    w = u[i:i + size]
                    if size == n:
                        exact, sim = _sound_window_score(w, p)
                        if _sound_window_ok(exact, sim, n):
                            score = exact * 2 + sim
                            key = (score, _SOUND_PRIO.get(cmd, 0), -abs(len(u) - n), -order)
                            if best is None or key > best[0]:
                                best = (key, cmd)
                    else:
                        # 多一个音节：去掉任意一个音节后再比（多为语气词/口水音）
                        for k in range(size):
                            exact, sim = _sound_window_score(w[:k] + w[k + 1:], p)
                            if _sound_window_ok(exact, sim, n):
                                score = exact * 2 + sim
                                key = (score, _SOUND_PRIO.get(cmd, 0), -abs(len(u) - n), -order)
                                if best is None or key > best[0]:
                                    best = (key, cmd)
    return best[1] if best else None

SITES = {
    "百度": "https://www.baidu.com", "baidu": "https://www.baidu.com",
    "谷歌": "https://www.google.com", "google": "https://www.google.com",
    "哔哩哔哩": "https://www.bilibili.com", "b站": "https://www.bilibili.com",
    "bilibili": "https://www.bilibili.com",
    "抖音": "https://www.douyin.com", "douyin": "https://www.douyin.com",
    "微博": "https://weibo.com", "weibo": "https://weibo.com",
    "知乎": "https://www.zhihu.com", "zhihu": "https://www.zhihu.com",
    "淘宝": "https://www.taobao.com", "taobao": "https://www.taobao.com",
    "京东": "https://www.jd.com", "jd": "https://www.jd.com",
    "github": "https://github.com", "youtube": "https://www.youtube.com",
    "网易云音乐": "https://music.163.com", "163音乐": "https://music.163.com",
}

# 语音里常见的简称 → 真实程序别名。必须放在通用扫描之前，
# 否则 "打开PS" 会命中 Git 自带的 ps.EXE（进程查看工具），看起来像没反应。
ALIASES = {
    "ps": ["C:/Program Files/Adobe/Adobe Photoshop 2026/Photoshop.exe"],
    "photoshop": ["C:/Program Files/Adobe/Adobe Photoshop 2026/Photoshop.exe"],
    "photoshop2026": ["C:/Program Files/Adobe/Adobe Photoshop 2026/Photoshop.exe"],
    "pr": ["C:/Program Files/Adobe/Adobe Premiere Pro 2026/Adobe Premiere Pro.exe"],
    "ai": ["C:/Program Files/Adobe/Adobe Illustrator 2026/Illustrator.exe"],
    "vscode": ["%LOCALAPPDATA%/Programs/Microsoft VS Code/Code.exe"],
    "code": ["%LOCALAPPDATA%/Programs/Microsoft VS Code/Code.exe"],
    "visualstudiocode": ["%LOCALAPPDATA%/Programs/Microsoft VS Code/Code.exe"],
    "blender": ["C:/Program Files/Blender Foundation/Blender 5.0/blender.exe"],
    "剪映": ["D:/soft/jianying/JianyingPro/JianyingPro.exe"],
    "剪映专业版": ["D:/soft/jianying/JianyingPro/JianyingPro.exe"],
    "capcut": ["D:/soft/jianying/JianyingPro/JianyingPro.exe"],
}

BUILTIN_APPS = {
    "ps": ALIASES["ps"], "photoshop": ALIASES["photoshop"],
    "vscode": ALIASES["vscode"], "code": ALIASES["code"],
    "blender": ALIASES["blender"],
    "计算器": ["calc.exe"], "calculator": ["calc.exe"],
    "记事本": ["notepad.exe"], "notepad": ["notepad.exe"],
    "画图": ["mspaint.exe"], "画图板": ["mspaint.exe"], "mspaint": ["mspaint.exe"],
    "任务管理器": ["taskmgr.exe"], "taskmgr": ["taskmgr.exe"],
    "资源管理器": ["explorer.exe"], "文件管理器": ["explorer.exe"], "explorer": ["explorer.exe"],
    "设置": ["ms-settings:"], "系统设置": ["ms-settings:"],
    "微信": [r"C:\Program Files\Tencent\Weixin\Weixin.exe",
             r"C:\Program Files (x86)\Tencent\Weixin\Weixin.exe"],
    "qq音乐": [r"C:\Program Files (x86)\Tencent\QQMusic\QQMusic2276.07.42.16\QQMusic.exe",
               r"C:\Program Files (x86)\Tencent\QQMusic\QQMusic.exe",
               r"C:\Program Files\Tencent\QQMusic\QQMusic.exe"],
    "网易云音乐": [r"C:\Program Files\NetEase\CloudMusic\cloudmusic.exe",
                   r"C:\Program Files (x86)\NetEase\CloudMusic\cloudmusic.exe"],
    "cloudmusic": [r"C:\Program Files\NetEase\CloudMusic\cloudmusic.exe"],
    "酷狗音乐": [r"C:\Program Files (x86)\KuGou\KuGou.exe",
                r"C:\Program Files\KuGou\KuGou.exe"],
    "汽水音乐": [r"C:\Program Files (x86)\Qishui\Qishui.exe",
                r"C:\Program Files\Qishui\Qishui.exe"],
    "飞书": [r"C:\Users\Administrator.DESKTOP-VBCVPMR\AppData\Local\Feishu\Feishu.exe",
             r"C:\Program Files\Feishu\Feishu.exe",
             r"C:\Program Files (x86)\Feishu\Feishu.exe"],
    "chrome": [r"C:\Program Files\Google\Chrome\Application\chrome.exe",
               r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe"],
    "edge": [r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
             r"C:\Program Files\Microsoft\Edge\Application\msedge.exe"],
    "steam": [r"D:\soft\STEAM\steam.exe"],
    "豆包": [r"C:\Users\Administrator.DESKTOP-VBCVPMR\AppData\Local\Doubao\Application\Doubao.exe"],
    "workbuddy": [r"C:\Program Files\WorkBuddy\WorkBuddy.exe"],
}

SETTINGS_WORDS = ("设置", "設定", "settings")


def _norm(text):
    value = str(text or "").strip().lower()
    if _TRAD_RE is not None:
        value = _TRAD_RE.sub(lambda m: TRAD_TO_SIMP[m.group(0)], value)
    for wrong, right in WORD_FIX.items():
        value = value.replace(wrong, right)
    return re.sub(r"[\s，。！？、,.!?：:]+", "", value).strip()


def _cfg_apps(cfg):
    section = (cfg or {}).get("voice_actions", {}) or {}
    apps = section.get("apps", {}) or {}
    return {_norm(k): v for k, v in apps.items() if isinstance(k, str)}


def _cfg_sites(cfg):
    section = (cfg or {}).get("voice_actions", {}) or {}
    sites = section.get("sites", {}) or {}
    out = dict(SITES)
    out.update({_norm(k): str(v) for k, v in sites.items() if isinstance(k, str) and v})
    return out


def _homepage(cfg):
    section = (cfg or {}).get("voice_actions", {}) or {}
    return str(section.get("homepage") or "https://www.baidu.com")


def _msg(lang, key, **kw):
    """按指令语言取提示文案（zh/en/ja/ko）。"""
    if i18n is None:
        return ""
    return i18n.msg(lang, key, **kw)


def _dname(name, lang):
    """程序/网站名的显示名（中文原样，其它语言用英文名）。"""
    if i18n is None or lang == "zh":
        return str(name)
    return i18n.display_name(name, lang)


def _tail_kind_from_token(token):
    token = str(token or "").lower()
    if not token:
        return None
    has_send = any(w in token for w in ("发送", "發送", "送出", "提交", "send"))
    has_enter = any(w in token for w in ("回车", "回車", "enter", "return"))
    if has_send:
        return "send"
    if has_enter:
        return "enter"
    return None


def _split_typing_tail(text):
    """剝掉句尾的「然後回車 / 然後送出」；返回 (主句, action)。
    action: "enter"（按回車）、"send"（送出）、None。
    """
    s = str(text or "").strip()
    action = None
    for _ in range(2):
        m = _TYPING_TAIL_RE.search(s)
        if not m:
            break
        token = m.group("token") or ""
        kind = _tail_kind_from_token(token)
        pre = m.group("pre") or ""
        connector = bool(m.group("then")) or bool(re.search(r"[，,；;]", pre))
        if not kind or not connector:
            break
        head = s[:m.start()].rstrip()
        if not head:
            break
        s, action = head, kind
    return s, action


def _apply_spoken_punctuation(value):
    """口述標點：逗號→，、句號→。、換行→換行；只替換明確的口述詞。"""
    if not value:
        return value
    return _TYPING_SPOKEN_PUNCT_RE.sub(lambda m: _TYPING_SPOKEN_PUNCT_MAP.get(m.group(0), m.group(0)), value)


def _clean_typed_content(rest, explicit_sep=False, submit=False):
    """清理「輸入」後面的分隔符、引號與 ASR 自動加的句末標點；不翻譯、不改字。"""
    s = str(rest or "").strip()
    s = re.sub(r"^[\s：:，,、；;]+", "", s)
    s = re.sub(r"^(?:一下|一句|一段话|一段|一句话|几个字)[\s，,：:]+", "", s)
    pairs = {"“": "”", '"': '"', "「": "」", "『": "』", "‘": "’", "'": "'"}
    if s and s[0] in pairs:
        close = pairs[s[0]]
        s = s[1:]
        if s.endswith(close):
            s = s[:-1]
        elif len(s) >= 2 and s[-2] == close:
            s = s[:-2] + s[-1]
    elif s and s[-1] in set(pairs.values()):
        s = s[:-1]
    s = s.strip()
    if s and not explicit_sep:
        # SenseVoice 會幫整句加句號；沒用冒號/引號框內容時，這通常是 ASR 標點而不是要打的字。
        s = re.sub(r"[。.!！?？]+$", "", s).strip()
    return _apply_spoken_punctuation(s)


def _resolve_typing_target(key, raw_name, cfg):
    targets = _config_targets(key, cfg)
    if targets is None:
        targets = _builtin_targets(key)
    if targets is None:
        which = shutil.which(key) or shutil.which(key + ".exe")
        if which:
            targets = [which]
    if targets is None:
        # 支援用「視窗標題」找 app：只有唯一 exe 才採用。
        try:
            import desktop_typing
            resolved = desktop_typing.resolve_running_app(raw_name)
            if resolved:
                targets = [resolved]
        except Exception:
            pass
    return targets


def _typing_plan_from_match(s, m, cfg, *, kind="normal", action=None, who=None, rest=None, sep_note=None):
    name_raw = (m.groupdict().get("app_a") or m.groupdict().get("app_b") or m.groupdict().get("app") or "").strip()
    key = _fix_typos(_norm(name_raw))
    key = re.sub(_TYPING_BOX_WORDS + r"$", "", key).strip()
    if not key:
        return None

    explicit_sep = False
    content_raw = ""
    if kind == "put":
        content_raw = m.group("content") or ""
        explicit_sep = True
    elif kind == "recipient":
        content_raw = rest or ""
        explicit_sep = bool((sep_note or "").strip()) or bool(action)
    else:
        after = s[m.end():]
        if m.group("verb") in ("输入", "輸入") and after[:1] in ("法", "框", "栏", "欄"):
            return None
        explicit_sep = bool(re.match(r"^[\s：:，,、；;]", after))
        content_raw = after

    submit = bool(action)
    content = _clean_typed_content(content_raw, explicit_sep=explicit_sep, submit=submit)
    if not content:
        return None
    if not explicit_sep and not submit:
        if content.startswith(_TYPING_BAD_START):
            return None
        if content.startswith("了") and not content.startswith(("了解", "了结", "了卻", "了却")):
            return None
        if content.endswith(("吗", "嗎")):
            return None

    display = re.sub(_TYPING_BOX_WORDS + r"$", "", name_raw).strip() or name_raw
    too_long = len(content) > 5000
    targets = None if too_long else _resolve_typing_target(key, name_raw, cfg)
    plan = {
        "kind": "type", "name": display, "key": key, "targets": targets,
        "text": content, "submit": submit, "send_mode": action,
        "lang": "zh",
    }
    if too_long:
        plan["too_long"] = True
    if who:
        plan["recipient"] = who
        plan["window_hint"] = who
        plan["window_hint_strict"] = True
    elif targets is None and not too_long:
        # 未知 app 若最後沒有解析到，交給 execute 回報找不到。
        pass
    return plan


def _typing_plan(text, cfg=None):
    """解析語音打字句式；不是這種句式返回 None。"""
    raw = str(text or "").strip()
    if not raw:
        return None
    try:
        import desktop_typing
        if not desktop_typing.typing_enabled(cfg or {}):
            return None
    except Exception:
        section = (cfg or {}).get("voice_actions", {}) or {}
        if not section.get("allow_typing", True):
            return None

    # 1) 「在微信跟小王說：我马上到，然后发送」：联系人必須能在視窗標題確認，否則不送。
    m_rec = _TYPING_RECIPIENT_RE.match(raw)
    if m_rec:
        rest_all = m_rec.group("rest") or ""
        head, action = _split_typing_tail(rest_all)
        # 若 head 為空且原文只是「然后回車」這種字面內容，就不當指令尾。
        if not head and action:
            head, action = rest_all, None
        prefix = ""
        plan = _typing_plan_from_match(
            head, m_rec, cfg, kind="recipient", action=action, who=m_rec.group("who"),
            rest=head, sep_note=m_rec.group("sep"),
        )
        if plan is not None:
            return plan

    # 2) 「幫我把你好世界打到記事本，然後回車」。
    raw2, action2 = _split_typing_tail(raw)
    if raw2 != raw:
        m_put2 = _TYPING_PUT_RE.match(raw2)
        if m_put2:
            plan = _typing_plan_from_match(raw2, m_put2, cfg, kind="put", action=action2)
            if plan is not None:
                return plan
    m_put = _TYPING_PUT_RE.match(raw)
    if m_put:
        plan = _typing_plan_from_match(raw, m_put, cfg, kind="put", action=None)
        if plan is not None:
            return plan

    # 3) 既有「在<軟件>輸入：<內容>，然後回車」句式。
    raw_first, action_first = _split_typing_tail(raw)
    m = _TYPING_RE.search(raw_first)
    if m:
        prefix = raw_first[:m.start()].strip(" \t，,。!！~～、")
        if prefix and any(w in prefix for w in _TYPING_BAD_PREFIX):
            return None
        plan = _typing_plan_from_match(raw_first, m, cfg, kind="normal", action=action_first)
        if plan is not None:
            return plan
        # 內容剛好是「然后回车」：尾部分析把內容吃光，退回原文當字面內容（不送出）。
        if action_first:
            m2 = _TYPING_RE.search(raw)
            if m2:
                prefix2 = raw[:m2.start()].strip(" \t，,。!！~～、")
                if prefix2 and any(w in prefix2 for w in _TYPING_BAD_PREFIX):
                    return None
                plan2 = _typing_plan_from_match(raw, m2, cfg, kind="normal", action=None)
                if plan2 is not None:
                    return plan2
    return None


def _typing_log_text(text, cfg=None):
    """日誌脫敏：打字指令只記 app/字數/是否送出；即使功能關閉也不記原始內容。"""
    raw = str(text or "")
    try:
        tp = _typing_plan(raw, cfg)
    except Exception:
        tp = None
    if tp:
        return "<typing %s chars=%d send=%s>" % (
            tp.get("name"), len(tp.get("text") or ""), tp.get("send_mode") or None)
    try:
        if _TYPING_RECIPIENT_RE.match(raw) or _TYPING_PUT_RE.match(raw) or _TYPING_RE.search(raw):
            return "<typing-like chars=%d>" % len(raw)
    except Exception:
        pass
    return raw


_TYPE_OK_STATUSES = {
    "typed", "typed_entered", "typed_sent", "typed_sent_unverified", "typed_not_sent",
    "typed_unsupported_send", "confirm_needed", "cancelled",
}
_TYPE_STATUS_TO_I18N = {
    "disabled": "type_disabled",
    "typed": "typed",
    "typed_entered": "type_typed_entered",
    "typed_sent": "type_typed_sent",
    "typed_sent_unverified": "type_typed_sent_unverified",
    "typed_not_sent": "type_typed_not_sent",
    "typed_unsupported_send": "type_unsupported_send",
    "confirm_needed": "type_confirm_needed",
    "too_long": "type_too_long",
    "app_not_found": "app_not_found",
    "needs_open": "type_needs_open",
    "no_window": "type_no_window",
    "launch_failed": "type_launch_failed",
    "window_ambiguous": "type_window_ambiguous",
    "elevated": "type_elevated",
    "focus_failed": "type_focus_failed",
    "focus_lost": "type_focus_lost",
    "input_not_found": "type_input_not_found",
    "input_secure": "type_input_secure",
    "input_readonly": "type_input_readonly",
    "verify_failed": "type_verify_failed",
    "verify_unavailable": "type_verify_unavailable",
    "send_unsupported": "type_unsupported_send",
    "send_not_foreground": "type_send_not_foreground",
    "send_content_missing": "type_send_content_missing",
    "cancelled": "type_cancelled",
    "cancel_draft": "type_cancel_draft",
    "unavailable": "type_unavailable",
}


def _type_result_message(res, lang="zh", fallback_name=""):
    import desktop_typing as dt
    status = res.get("status") or "type_failed"
    name = res.get("name") or fallback_name or ""
    dname = _dname(name, lang)
    title = res.get("window_title") or ""
    chars = int(res.get("chars") or 0)
    key = _TYPE_STATUS_TO_I18N.get(status, "type_failed")
    kw = {
        "name": dname,
        "title": title,
        "chars": chars,
        "n": chars,
        "preview": res.get("preview") or "",
        "detail": res.get("detail") or "",
        "max": dt.MAX_TEXT_CHARS,
    }
    if status == "confirm_needed":
        # preview 已在 desktop_typing 依 hide_content_in_ui 決定要不要給。
        preview = res.get("preview") or ""
        if not preview:
            return _msg(lang, "type_confirm_needed_hidden", name=dname, chars=chars)
        return _msg(lang, "type_confirm_needed", name=dname, preview=preview, chars=chars)
    if status == "typed_sent_unverified":
        return _msg(lang, "type_typed_sent_unverified", name=dname, title=title, chars=chars)
    if status == "send_not_foreground":
        return _msg(lang, "type_send_not_foreground", name=dname)
    if status == "elevated":
        return _msg(lang, "type_elevated", name=dname)
    if status == "too_long":
        return _msg(lang, "type_too_long", chars=chars)
    if status == "no_window":
        return _msg(lang, "type_no_window", name=dname)
    if status == "window_ambiguous":
        return _msg(lang, "type_window_ambiguous", name=dname)
    if status == "needs_open":
        return _msg(lang, "type_needs_open", name=dname)
    if status == "unavailable":
        return _msg(lang, "type_unavailable_platform", backend=dt.backend_name())
    msg = _msg(lang, key, **kw)
    if not msg:
        msg = _msg(lang, "type_failed", name=dname)
    return msg


CFG_LAST = {}


def _type_into_app(plan, cfg=None, launcher=None):
    """執行 kind=type（委派 desktop_typing）；回傳 (ok, status, result_dict)。"""
    import desktop_typing as dt
    dt.set_logger(_log)
    if cfg is not None:
        CFG_LAST.clear()
        CFG_LAST.update(cfg or {})
    res = dt.execute_type(plan, cfg or CFG_LAST or {}, launcher=launcher if launcher is not None else _launch)
    status = res.get("status") or "type_failed"
    ok = status in _TYPE_OK_STATUSES
    _log("type_result", name=plan.get("name"), chars=len(plan.get("text") or ""),
         send_mode=plan.get("send_mode") or ("send" if plan.get("submit") else None),
         status=status, ok=ok, method=res.get("method"))
    return ok, status, res


def _pending_result(cfg, text, dry_run=False):
    """處理待確認送出的下一句「送出/取消」。不是這兩種短答回 None。"""
    if dry_run:
        return None
    try:
        import desktop_typing as dt
    except Exception:
        return None
    pending = dt.peek_pending()
    if pending is None:
        return None
    if dt.is_cancel_phrase(text):
        dt.clear_pending("user_cancel")
        _log("pending_cancel", name=pending.app_name, chars=len(pending.text))
        return True, _msg("zh", "type_cancel_draft", name=_dname(pending.app_name, "zh")), "type_confirm"
    if dt.is_confirm_phrase(text):
        res = dt.confirm_pending(cfg)
        if res is None:
            return None
        status = res.get("status") or "type_failed"
        ok = status in _TYPE_OK_STATUSES or status in ("typed_sent", "typed_sent_unverified")
        _log("pending_confirm", name=pending.app_name, chars=len(pending.text),
             status=status, ok=ok, method=res.get("method"))
        return ok, _type_result_message(res, "zh", pending.app_name), "type_confirm"
    # 說了別的指令：放棄這次待確認，文字仍留在輸入框不送出。
    dt.clear_pending("superseded")
    return None


def interpret(text, cfg=None):
    """把一句话翻译成动作；返回 None 表示不是语音操作命令。

    多语言：先经 command_i18n 把 英/日/韩 指令归一成中文规范指令，
    再走同一套白名单逻辑；未命中的句子返回 None 交回本地 AI 聊天。
    """
    raw = str(text or "").strip()
    if not raw:
        return None
    # 接管打字先解析：即使要打的內容含「删除/关机」等字，也只是送進目標視窗的文字，不是本機命令。
    type_plan = _typing_plan(raw, cfg)
    if type_plan is not None:
        return type_plan
    lang, canon = "zh", raw
    if i18n is not None:
        lang, canon = i18n.canonicalize(raw)
        if lang == "zh":
            canon = raw
        elif canon == i18n.DENY:
            _log("multilang_deny", raw=raw, lang=lang)
            return {"kind": "deny", "lang": lang, "message": _msg(lang, "deny")}
        elif canon is None:
            return None
    plan = _interpret_core(canon, cfg, lang=lang)
    if plan is not None:
        plan.setdefault("lang", lang)
        if lang != "zh":
            _log("multilang", raw=raw, lang=lang, canonical=canon, kind=plan.get("kind"))
    return plan


def _interpret_core(text, cfg=None, lang="zh"):
    raw = str(text or "").strip()
    n = _norm(raw)
    if not n:
        return None
    if any(word in n for word in DENY_WORDS):
        return {"kind": "deny", "lang": lang, "message": _msg(lang, "deny")}
    # 先纠正识别错字，再做动词判定与白名单匹配；危险词检查已在纠错前完成。
    n = _fix_typos(n)
    section = (cfg or {}).get("voice_actions", {}) or {}

    # ---- 系统音量：音量大声 / 音量小声 / 音量调大 / 音量调小 ----
    # 放在播放/关闭判定之前，避免「音量关小」被误判成关掉音乐。
    vol_dir = _volume_direction(n)
    if vol_dir:
        if not section.get("allow_volume", True):
            return None
        return {"kind": "volume", "direction": vol_dir, "step": 0.1, "lang": lang}

    # ---- 关掉程序：直接退出进程（最高优先级，先于一切播放/打开判定）----
    # 「关掉音乐」「关掉QQ音乐」「关掉微信」「退出VSCode」→ 结束对应进程。
    is_close_music = any(v in n for v in CLOSE_MUSIC_WORDS) or _sound_music_command(n) == "close"
    is_close_verb = any(v in n for v in CLOSE_VERBS)
    if is_close_music or is_close_verb:
        if not section.get("allow_close", True):
            return None
        named_player = None
        for key in sorted(MUSIC_APPS, key=len, reverse=True):
            if key in n:
                named_player = MUSIC_APPS[key]
                break
        if is_close_music and not named_player:
            # 没点名关音乐：关真正出声的那个；都没出声才退回锁定的播放器。
            # （关掉是「结束它」，关一个从没播起来的程序没有意义。）
            named_player = _detect_playing() or _get_active_player(cfg)
        target_name = named_player
        if not target_name:
            cand = n
            for v in CLOSE_VERBS + ("音乐", "程序", "软件", "应用", "歌曲", "歌", "这个", "那个"):
                cand = cand.replace(v, "")
            target_name = cand.strip()
        if not target_name:
            return None
        procs = _close_procs_for(target_name, cfg)
        if not procs:
            return None
        return {"kind": "close", "name": target_name, "procs": procs, "lang": lang,
                "message": _msg(lang, "closed", name=_dname(target_name, lang))}

    # 停止词：只停播，不退出程序。
    is_stop = any(v in n for v in STOP_WORDS)
    is_next = any(v in n for v in NEXT_WORDS)
    is_prev = any(v in n for v in PREV_WORDS)
    is_pause = any(v in n for v in PAUSE_WORDS)
    # 语义点歌：「放点早晨的音乐」「能不能播放点爵士乐」→ 解析出场景/曲风/歌手关键词，
    # 用来找对应的频道歌单（music_channels）。纯「放音乐」「来首歌」不命中（返回 None）。
    # 放在同音兜底之前：命中语义点歌后不再走 _sound_music_command 的近音匹配，
    # 免得「放点轻音乐」被它误判成暂停、「放点好听的音乐」被误判成停止。
    channel = None
    if not (is_stop or is_next or is_prev or is_pause) and music_channels is not None:
        try:
            channel = music_channels.parse_play_command(n)
        except Exception as exc:
            _log("music_channel_parse_failed", error=repr(exc))
            channel = None
    is_play_sound = False
    if not channel and not (is_stop or is_next or is_prev or is_pause or any(v in n for v in PLAY_VERBS)):
        snd = _sound_music_command(n)
        if snd == "next":
            is_next = True
        elif snd == "prev":
            is_prev = True
        elif snd == "pause":
            is_pause = True
        elif snd == "stop":
            is_stop = True
        elif snd == "play":
            is_play_sound = True
    is_play = (any(v in n for v in PLAY_VERBS) or is_play_sound or bool(channel)) and not is_stop
    is_music = is_play or is_next or is_prev or is_pause or is_stop
    # 句子里点名了某个音乐 App（如「开网易云音乐」「qq音乐」）
    named_music = None
    for key in sorted(MUSIC_APPS, key=len, reverse=True):
        if key in n:
            named_music = MUSIC_APPS[key]
            break
    if not is_music and not named_music and not any(verb in n for verb in VERBS):
        return None

    # ---- 音乐播放 / 切歌 / 暂停 ----
    # "播放音乐""播放易云""来首歌"→ 启动默认播放器并触发播放；
    # "下一首/上一首/暂停" → 给已运行的播放器发系统媒体键。
    if is_music:
        if not section.get("allow_music", True):
            return None
        # 选播放器：句子里点名了就用它，否则用配置默认（voice_actions.music_app）
        chosen = None
        for key in sorted(MUSIC_APPS, key=len, reverse=True):
            if key in n:
                chosen = MUSIC_APPS[key]
                break
        # 点名就用点名的；没点名时：
        # - 播放类命令（「放音乐」「听歌」等）→ 自动用本机最常用的音乐 App 并按下播放键；
        # - 暂停/切歌/停止 → 沿用当前锁定的播放器（上次点名/配置默认），
        #   不每次猜「谁在播」——那会和用户的点名冲突（用户抱怨暂停跳去网易云）。
        pure_play = is_play and not (is_stop or is_next or is_prev or is_pause)
        if chosen:
            app = chosen
            _set_active_player(app)
        elif pure_play:
            app = _detect_favorite_player() or _get_active_player(cfg)
            if app:
                _set_active_player(app)
        else:
            # 暂停/切歌/停止：谁此刻真的在出声就用谁；没有出声的再用锁定的播放器。
            app = _detect_audible_player() or _get_active_player(cfg)
        # 语义点歌：走支持「按频道播歌单」的播放器（网易云）；没点名时优先用常用播放器，
        # 常用播放器不支持频道（如 QQ 音乐）就换网易云。点名了不支持的播放器 → chan_app=None
        # → 下面照旧走普通放音乐。
        if pure_play and channel:
            chan_app = _channel_capable_app(chosen, preferred=app)
            if chan_app:
                _set_active_player(chan_app)
                return {"kind": "music", "name": chan_app, "targets": _builtin_targets(chan_app),
                        "channel": channel, "lang": lang, "message": _msg(lang, "m_playing")}
        if is_stop:
            return {"kind": "media", "media": "stop", "app": app, "lang": lang, "message": _msg(lang, "m_stop")}
        if is_next:
            return {"kind": "media", "media": "next", "app": app, "lang": lang, "message": _msg(lang, "m_next")}
        if is_prev:
            return {"kind": "media", "media": "prev", "app": app, "lang": lang, "message": _msg(lang, "m_prev")}
        if is_pause:
            return {"kind": "media", "media": "pause", "app": app, "lang": lang, "message": _msg(lang, "m_pause")}
        targets = _builtin_targets(app)
        return {"kind": "music", "name": app, "targets": targets, "lang": lang,
                "message": _msg(lang, "m_playing")}
    if "计算器" in n or "calculator" in n:
        return {"kind": "app", "name": "计算器", "targets": BUILTIN_APPS["计算器"]} if section.get("allow_apps", True) else None
    if "记事本" in n or "notepad" in n:
        return {"kind": "app", "name": "记事本", "targets": BUILTIN_APPS["记事本"]} if section.get("allow_apps", True) else None
    if "画图" in n or "mspaint" in n:
        return {"kind": "app", "name": "画图", "targets": BUILTIN_APPS["画图"]} if section.get("allow_apps", True) else None
    if "任务管理器" in n or "taskmgr" in n:
        return {"kind": "app", "name": "任务管理器", "targets": BUILTIN_APPS["任务管理器"]} if section.get("allow_apps", True) else None
    if any(w in n for w in SETTINGS_WORDS):
        return {"kind": "app", "name": "设置", "targets": BUILTIN_APPS["设置"]} if section.get("allow_apps", True) else None
    if "资源管理器" in n or "文件管理器" in n or "explorer" in n:
        return {"kind": "app", "name": "资源管理器", "targets": BUILTIN_APPS["资源管理器"]} if section.get("allow_apps", True) else None

    # ---- 点名音乐 App（「打开网易云音乐」「开QQ音乐」等）：优先开本机安装的 App，不要去开网页 ----
    # 必须在网页分支之前：SITES 里有「网易云音乐→music.163.com」，否则会被当成网址打开。
    # 只有用户明说要网页/浏览器时才走网址分支。
    wants_web = any(w in n for w in ("网页", "网站", "浏览器", "上网", "网址", "官网", "http"))
    if named_music and not wants_web and not is_music and section.get("allow_apps", True):
        app_targets = _builtin_targets(named_music)
        if app_targets:
            _set_active_player(named_music)
            return {"kind": "app", "name": named_music, "targets": app_targets, "lang": lang}

    if any(w in n for w in ("网页", "网站", "浏览器", "上网", "网址")) or any(k in n for k in _cfg_sites(cfg)):
        if not section.get("allow_urls", True):
            return None
        url = None
        label = "网页"
        sites = _cfg_sites(cfg)
        for key in sorted(sites, key=len, reverse=True):
            if key in n:
                url = sites[key]
                label = key
                break
        if url is None:
            m = re.search(r"(https?://[^\s]+|(?:www\.)?[a-z0-9-]+(?:\.[a-z0-9-]+)+)", raw, re.I)
            if m:
                url = m.group(1)
                if not url.startswith("http"):
                    url = "https://" + url
                label = url
        if url is None:
            url = _homepage(cfg)
            label = "网页"
        return {"kind": "url", "url": url, "label": label, "lang": lang,
                "message": _msg(lang, "opening", label=_dname(label, lang))}

    if not section.get("allow_apps", True):
        return None
    name = n
    for prefix in ("帮我打开", "幫我打開", "打开程序", "打開程序", "启动程序", "啟動程序", "打开软件", "打開軟件", "运行程序", "運行程序"):
        if prefix in name:
            name = name.split(prefix, 1)[1]
            break
    else:
        for verb in VERBS:
            name = name.replace(verb, "")
    name = re.sub(r"(应用|應用|程序|软件|軟件)$", "", name).strip()
    if not name:
        return None

    targets = _config_targets(name, cfg)
    if targets is None:
        targets = _builtin_targets(name)
    if targets is None:
        which = shutil.which(name) or shutil.which(name + ".exe")
        if which:
            targets = [which]
    if targets is None:
        return {"kind": "app", "name": name, "targets": None, "lang": lang}
    return {"kind": "app", "name": name, "targets": targets, "lang": lang}


def _config_targets(name, cfg):
    apps = _cfg_apps(cfg)
    key = _norm(name)
    if key in apps:
        value = apps[key]
        return value if isinstance(value, list) else [value]
    for k, v in apps.items():
        if k and (k in key or key in k):
            return v if isinstance(v, list) else [v]
    return None


def _close_procs_for(name, cfg):
    """把用户说的程序名翻译成要结束的进程名列表。只认内置白名单/配置白名单，
    绝不把任意语音文本当进程名，防止误杀系统进程。"""
    key = _norm(name)

    # 播放器：直接走已知进程映射
    if key in MUSIC_APPS:
        key = _norm(MUSIC_APPS[key])
    player = _PLAYER_PROCS.get(key)
    if player:
        return list(player)

    # 配置 apps + 内置 apps：从白名单路径提取 exe 名
    targets = _config_targets(key, cfg)
    if targets is None:
        targets = BUILTIN_APPS.get(key) or ALIASES.get(key)
    procs = []
    for t in (targets or []):
        if not isinstance(t, str) or t.lower().startswith("ms-settings:"):
            continue
        exe = os.path.basename(t.replace("\\", "/")).lower()
        if exe.endswith(".exe"):
            procs.append(exe)
    return procs


_INSTALLED_CACHE = None


def _installed_apps():
    """从 Windows 卸载注册表收集已安装程序；只作为白名单候选，不执行任意命令。"""
    global _INSTALLED_CACHE
    if _INSTALLED_CACHE is not None:
        return _INSTALLED_CACHE
    result = {}
    if os.name == "nt":
        try:
            import winreg
            hives = (winreg.HKEY_LOCAL_MACHINE, winreg.HKEY_CURRENT_USER)
            paths = (r"SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall",
                     r"SOFTWARE\WOW6432Node\Microsoft\Windows\CurrentVersion\Uninstall")
            for hive in hives:
                for path in paths:
                    try:
                        root = winreg.OpenKey(hive, path)
                    except OSError:
                        continue
                    index = 0
                    while True:
                        try:
                            sub_name = winreg.EnumKey(root, index)
                            index += 1
                        except OSError:
                            break
                        try:
                            sub = winreg.OpenKey(root, sub_name)
                            display = str(winreg.QueryValueEx(sub, "DisplayName")[0])
                        except OSError:
                            continue
                        if any(w in display.lower() for w in ("卸载", "uninstall")):
                            continue
                        exe = None
                        try:
                            raw = str(winreg.QueryValueEx(sub, "DisplayIcon")[0]).split(",")[0].strip('"')
                            if raw.lower().endswith(".exe") and "uninst" not in raw.lower() and Path(raw).exists():
                                exe = raw
                        except OSError:
                            pass
                        if exe is None:
                            try:
                                location = str(winreg.QueryValueEx(sub, "InstallLocation")[0]).strip('"')
                                folder = Path(location)
                                if folder.is_dir():
                                    for candidate in folder.glob("*.exe"):
                                        stem = candidate.stem.lower()
                                        if "uninst" not in stem and len(stem) >= 3:
                                            exe = str(candidate)
                                            break
                            except OSError:
                                pass
                        if exe and display:
                            result[_norm(display)] = [exe]
                    try:
                        winreg.CloseKey(root)
                    except OSError:
                        pass
        except Exception:
            pass
    _INSTALLED_CACHE = result
    return result


def _resolve_targets(targets):
    """展开环境变量并剔除不存在的路径；系统命令（calc.exe 等）原样保留。"""
    if isinstance(targets, str):
        targets = [targets]
    found = []
    for target in targets or []:
        value = os.path.expandvars(str(target)).replace("/", os.sep)
        name = os.path.basename(value).lower()
        if value.lower().startswith("ms-settings:") or shutil.which(value) or shutil.which(name):
            found.append(value)
        elif Path(value).exists():
            found.append(value)
    return found or None


def _builtin_targets(name):
    key = _norm(name)
    alias = ALIASES.get(key)
    if alias:
        resolved = _resolve_targets(alias)
        if resolved:
            return resolved
    if key in BUILTIN_APPS:
        resolved = _resolve_targets(BUILTIN_APPS[key])
        if resolved:
            return resolved
    for item, targets in BUILTIN_APPS.items():
        if item and len(item) >= 2 and (item in key or key in item):
            resolved = _resolve_targets(targets)
            if resolved:
                return resolved
    installed = _installed_apps()
    if key in installed:
        return installed[key]
    for item, targets in installed.items():
        if len(item) >= 2 and (item in key or key in item):
            return targets
    # 常见安装目录一层扫描，只匹配名字相近的 exe，绝不执行任意命令。
    roots = []
    if os.name == "nt":
        for env in ("ProgramFiles", "ProgramFiles(x86)", "LOCALAPPDATA"):
            p = os.environ.get(env)
            if p:
                roots.append(Path(p))
                if env == "LOCALAPPDATA":
                    roots.append(Path(p) / "Programs")
    found = []
    for root in roots:
        try:
            for child in root.iterdir():
                if not child.is_dir() or key not in _norm(child.name):
                    continue
                for exe in child.glob("*.exe"):
                    if key in _norm(exe.stem) or _norm(exe.stem) in key:
                        found.append(str(exe))
                    if len(found) >= 3:
                        return found
        except OSError:
            continue
    return found or None


def _launch(targets):
    if isinstance(targets, str):
        targets = [targets]
    targets = [str(t) for t in targets if t]
    if not targets:
        raise FileNotFoundError("empty target")
    if targets[0].startswith("ms-settings:"):
        if os.name == "nt":
            os.startfile(targets[0])
        else:
            webbrowser.open(targets[0])
        return
    if os.name == "nt":
        flags = 0x00000008 | 0x00000200 | 0x08000000  # detached, new group, no window
        subprocess.Popen(targets, close_fds=True, creationflags=flags)
    else:
        subprocess.Popen(targets, close_fds=True, start_new_session=True,
                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


# Windows 虚拟媒体键：发给系统当前活跃播放器，网易云/QQ音乐/酷狗都认。
# 注意：pause 必须单独映射。Windows 没有独立的 VK_MEDIA_PAUSE，
# 统用 PLAY_PAUSE（0xB3）作「播放/暂停」切换键；漏配会导致静默无操作。
_VK_MEDIA = {"play_pause": 0xB3, "pause": 0xB3, "next": 0xB0, "prev": 0xB1, "stop": 0xB2}

# 播放器进程名：用它找 PID，再找该进程的可见顶层窗口切前台。
# 不能靠标题关键字——网易云标题是歌名、QQ音乐主窗口常缩在托盘。
_PLAYER_PROCS = {
    "网易云音乐": ("cloudmusic.exe",),
    "qq音乐": ("qqmusic.exe",),
    "酷狗音乐": ("kugou.exe",),
    "汽水音乐": ("qishui.exe",),
}

# 控制方式分组：
# - 全局媒体键组：QQ音乐/酷狗/汽水的主窗口不认空格与 Ctrl+方向键，实测只响应系统媒体键
#   （PLAY_PAUSE 0xB3 / NEXT 0xB0 / PREV 0xB1）。必须先聚焦该播放器再发，否则媒体键会
#   发给系统里别的活跃媒体会话。
# - 窗口快捷键组：网易云实测认窗口空格与 Ctrl+方向键，且不响应全局媒体键，保留原方案。
_MEDIA_KEY_PLAYERS = {"qq音乐", "酷狗音乐", "汽水音乐"}


def _all_process_pids():
    """一次性枚举全部进程名→PID 集合（毫秒级），替代反复启动 tasklist 子进程。"""
    if os.name != "nt":
        return {}
    try:
        import ctypes
        from ctypes import wintypes

        class _PROCESSENTRY32W(ctypes.Structure):
            _fields_ = [
                ("dwSize", wintypes.DWORD),
                ("cntUsage", wintypes.DWORD),
                ("th32ProcessID", wintypes.DWORD),
                ("th32DefaultHeapID", ctypes.c_void_p),
                ("th32ModuleID", wintypes.DWORD),
                ("cntThreads", wintypes.DWORD),
                ("th32ParentProcessID", wintypes.DWORD),
                ("pcPriClassBase", wintypes.LONG),
                ("dwFlags", wintypes.DWORD),
                ("szExeFile", wintypes.WCHAR * 260),
            ]

        k32 = ctypes.windll.kernel32
        snap = k32.CreateToolhelp32Snapshot(0x00000002, 0)  # TH32CS_SNAPPROCESS
        if snap in (None, -1, 0xFFFFFFFF):
            return {}
        entry = _PROCESSENTRY32W()
        entry.dwSize = ctypes.sizeof(_PROCESSENTRY32W)
        out = {}
        try:
            ok = k32.Process32FirstW(snap, ctypes.byref(entry))
            while ok:
                out.setdefault(entry.szExeFile.lower(), set()).add(entry.th32ProcessID)
                ok = k32.Process32NextW(snap, ctypes.byref(entry))
        finally:
            k32.CloseHandle(snap)
        return out
    except Exception as exc:
        _log("enum_process_failed", error=repr(exc))
        return {}


# 绝不允许语音关掉的进程：系统/桌面外壳、桌宠自己与宿主、终端、驱动宿主。
_PROTECTED_PROCS = {
    "explorer.exe", "winlogon.exe", "csrss.exe", "smss.exe", "services.exe",
    "svchost.exe", "lsass.exe", "wininit.exe", "fontdrvhost.exe", "dwm.exe",
    "python.exe", "pythonw.exe", "py.exe", "workbuddy.exe",
    "cmd.exe", "conhost.exe", "powershell.exe", "pwsh.exe", "taskmgr.exe",
}


def _close_process(procs, dry_run=False):
    """关闭白名单进程：先发 WM_CLOSE 让其正常退出，2.5 秒后仍在才强杀。
    返回被关闭的进程数。保护清单内的进程一律跳过。"""
    if os.name != "nt":
        return 0
    import ctypes
    from ctypes import wintypes
    u32 = ctypes.windll.user32
    targets = {str(p).lower() for p in (procs or [])}
    targets = {p if p.endswith(".exe") else p + ".exe" for p in targets}
    blocked = targets & _PROTECTED_PROCS
    targets -= _PROTECTED_PROCS
    if blocked and not targets:
        _log("close_blocked", procs=sorted(blocked))
        return 0
    if not targets:
        _log("close_blocked", procs=sorted(blocked))
        return 0

    def _pids_of_wanted():
        wanted = set()
        for name, pids in _all_process_pids().items():
            if name in targets:
                wanted.update(pids)
        return wanted

    pids = _pids_of_wanted()
    if not pids:
        _log("close_not_running", procs=sorted(targets))
        return 0
    if dry_run:
        return len(pids)

    # 第一步：向每个进程的顶层窗口发 WM_CLOSE，让程序正常保存退出
    EnumWindowsProc = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    sent = set()

    @EnumWindowsProc
    def _cb(hwnd, lparam):
        pid = wintypes.DWORD()
        u32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
        if pid.value in pids and pid.value not in sent:
            u32.PostMessageW(hwnd, 0x0010, 0, 0)  # WM_CLOSE
            sent.add(pid.value)
        return True

    try:
        u32.EnumWindows(_cb, 0)
    except Exception as exc:
        _log("close_wm_close_failed", error=repr(exc))

    # 第二步：轮询最多 2.5 秒，仍存活的进程用 taskkill /F 强杀
    import subprocess
    deadline = time.time() + 2.5
    while time.time() < deadline and pids:
        time.sleep(0.25)
        pids = _pids_of_wanted()

    forced = 0
    for pid in pids:
        try:
            subprocess.run(["taskkill", "/PID", str(pid), "/F", "/T"],
                           capture_output=True, timeout=6, creationflags=0x08000000)
            _log("proc_killed", pid=pid)
            forced += 1
        except Exception as exc:
            _log("proc_kill_failed", pid=pid, error=repr(exc))
    closed = len(pids - _pids_of_wanted()) + forced
    _log("close_process", procs=sorted(targets), wm_close=len(sent), forced=forced, closed=closed)
    return closed or len(sent)


def _proc_pids(procs):
    """取这些进程名对应的所有 PID（一次枚举，无 tasklist 子进程开销）。"""
    if isinstance(procs, str):
        procs = (procs,)
    wanted = {str(p).lower() for p in procs}
    allp = _all_process_pids()
    pids = set()
    for name in wanted:
        pids.update(allp.get(name, ()))
    if pids:
        return pids
    # ctypes 枚举失败时回退到 tasklist，保证功能不丢
    import subprocess
    try:
        out = subprocess.run(["tasklist", "/FO", "CSV", "/NH"],
                             capture_output=True, text=True, timeout=6,
                             creationflags=0x08000000).stdout
        for line in out.splitlines():
            parts = line.strip('"').split('","')
            if len(parts) >= 2 and parts[0].lower() in wanted:
                try:
                    pids.add(int(parts[1]))
                except ValueError:
                    pass
    except Exception as exc:
        _log("proc_pids_failed", error=repr(exc))
    return pids


# 播放器辅助窗口标题关键词（歌词/迷你播放器/GDI+/IME/托盘…）。
# ASCII 词按整词匹配：歌名里的正常字词（如「Faime」含 ime、「Dumb」含 dum）不能误判成辅助窗口，
# 否则主窗口标题会被整条过滤掉，聚焦和「频道是否切过去」的判断都会失败。
_AUX_TITLE_WORDS = ("歌词", "迷你", "dum", "menu", "plugin", "toast", "提示",
                    "队列", "msctf", "default", "dummy", "dynamic",
                    "desktop", "desktoplyric", "tray")
_AUX_TITLE_STRONG = ("gdi+", "com_wnd", "_wnd")
_AUX_TITLE_RE = re.compile(
    r"(?<![a-z0-9])(?:" + "|".join(re.escape(w) for w in _AUX_TITLE_WORDS if w.isascii()) + r")(?![a-z0-9])")
_AUX_TITLE_CN = tuple(w for w in _AUX_TITLE_WORDS if not w.isascii())


def _is_aux_window_title(title):
    """播放器辅助窗口（歌词/迷你播放器/GDI+/IME/托盘…）标题判定；空标题也算辅助/未就绪。"""
    low = str(title or "").strip().lower()
    if not low:
        return True
    if "default ime" in low or "msctfime" in low or low == "ime" or low.startswith("ime "):
        return True
    if any(w in low for w in _AUX_TITLE_CN) or any(w in low for w in _AUX_TITLE_STRONG):
        return True
    return bool(_AUX_TITLE_RE.search(low))


def _focus_player(name):
    """按进程 PID 找到该播放器的可见主窗口并切到前台。返回是否成功。"""
    if os.name != "nt" or not name:
        return False
    procs = _PLAYER_PROCS.get(name, ())
    if not procs:
        return False
    try:
        import ctypes
        from ctypes import wintypes
        pids = _proc_pids(procs)
        if not pids:
            _log("focus_player_no_process", name=name)
            return False
        u32 = ctypes.windll.user32
        EnumWindowsProc = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
        hits = []

        @EnumWindowsProc
        def _cb(hwnd, lparam):
            pid = wintypes.DWORD()
            u32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
            if pid.value not in pids:
                return True
            n = u32.GetWindowTextLengthW(hwnd)
            if n <= 0:
                return True
            buf = ctypes.create_unicode_buffer(n + 1)
            u32.GetWindowTextW(hwnd, buf, n + 1)
            hits.append((hwnd, buf.value, bool(u32.IsWindowVisible(hwnd))))
            return True

        u32.EnumWindows(_cb, 0)
        if not hits:
            _log("focus_player_no_window", name=name, pids=sorted(pids))
            return False
        # 必须排除辅助窗口（GDI+/歌词/迷你/IME 等）。冷启动网易云时主窗口还没出来，
        # 只剩「GDI+ Window (cloudmusic.exe)」；若把空格发进 GDI+ 窗口不会播放，
        # 所以这里返回 False 让上层重试等待真正的主窗口，绝不向辅助窗口发按键。
        good = [item for item in hits if not _is_aux_window_title(item[1])]
        if not good:
            _log("focus_player_no_main_window", name=name,
                 titles=[t for _, t, _ in hits[:8]])
            return False

        def _score(item):
            _, t, visible = item
            # 主窗口里优先可见、标题较长（通常是「歌名 - 歌手」）
            return (0 if visible else 1, -len(t))
        hwnd, title, _ = sorted(good, key=_score)[0]
        # 无论是否最小化/隐藏，都 WS_RESTORE 唤醒再置前
        if u32.IsIconic(hwnd) or not u32.IsWindowVisible(hwnd):
            u32.ShowWindow(hwnd, 9)       # SW_RESTORE
        u32.SetForegroundWindow(hwnd)
        u32.BringWindowToTop(hwnd)
        focused = (u32.GetForegroundWindow() == hwnd)
        if not focused:
            # Windows 前台锁定：后台进程直接 SetForegroundWindow 会静默失败。
            # 用 AttachThreadInput + 一次 Alt 按键（视作真实输入）绕过，再置前。
            try:
                k32 = ctypes.windll.kernel32
                fg = u32.GetForegroundWindow()
                fg_tid = u32.GetWindowThreadProcessId(fg, None) if fg else 0
                cur_tid = k32.GetCurrentThreadId()
                attached = bool(fg_tid and fg_tid != cur_tid and u32.AttachThreadInput(cur_tid, fg_tid, True))
                try:
                    u32.keybd_event(0x12, 0, 0, 0)          # Alt down
                    u32.keybd_event(0x12, 0, 0x0002, 0)     # Alt up
                    u32.ShowWindow(hwnd, 5)                 # SW_SHOW
                    u32.BringWindowToTop(hwnd)
                    u32.SetForegroundWindow(hwnd)
                    u32.SetActiveWindow(hwnd)
                finally:
                    if attached:
                        u32.AttachThreadInput(cur_tid, fg_tid, False)
                focused = (u32.GetForegroundWindow() == hwnd)
            except Exception:
                pass
        # 只有真的置前成功才返回 True —— 否则上层绝不能按空格（会敲到别的窗口里）
        _log("focus_player", name=name, hwnd=hwnd, title=title, ok=focused)
        return focused
    except Exception as exc:
        _log("focus_player_failed", name=name, error=repr(exc))
        return False


# 語音接管打字的視窗/焦點/驗證執行已搬到 desktop_typing.py（見 voice_actions._type_into_app 包裝）。


def _player_is_playing(app, samples=8, gap=0.13, threshold=0.008):
    """用 Core Audio 峰值电平判断目标播放器是否真的在出声。
    多次采样取最大值，避开音符间隙的瞬时静音。
    返回 True/False；只有音频会话接口不可用/抛异常时才返回 None（无法判断）。

    注意：播放器暂停时 QQ音乐 可能没有任何音频会话，也可能保留 State=0 的静音会话。
    这两种情况都是「没在播放」，必须返回 False，不能当成未知去信陈旧的状态文件。
    """
    if os.name != "nt" or not app:
        return None
    procs = tuple(_PLAYER_PROCS.get(app, ()))
    if not procs:
        return None
    try:
        # pycaw/comtypes 需要 COM 初始化；Qt 工作线程默认未初始化，
        # 不初始化会抛「尚未调用 CoInitialize」导致探测永远返回 None。
        import comtypes
        try:
            comtypes.CoInitializeEx(comtypes.COINIT_MULTITHREADED)
        except Exception:
            pass  # 已初始化（RPC_E_CHANGED_MODE）也无妨
        from pycaw.pycaw import AudioUtilities, IAudioMeterInformation
        peak = 0.0
        found = False
        for _ in range(samples):
            for s in AudioUtilities.GetAllSessions():
                p = s.Process
                if p is None:
                    continue
                try:
                    name = (p.name() or "").lower()
                except Exception:
                    continue
                if name not in procs:
                    continue
                found = True
                try:
                    if int(getattr(s, "State", 1)) != 1:   # 非 ACTIVE 的静音会话不算在播
                        continue
                    peak = max(peak, s._ctl.QueryInterface(IAudioMeterInformation).GetPeakValue())
                except Exception:
                    pass
            if peak > threshold:
                break
            time.sleep(gap)
        if not found:
            _log("peak_probe_no_session", app=app)
            return False
        return peak > threshold
    except Exception as exc:
        _log("peak_probe_failed", app=app, error=repr(exc))
        return None


_MUSIC_STATE_PATH = Path(__file__).with_name("voice_actions_music_state.json")


def _read_music_state():
    try:
        import json
        with open(_MUSIC_STATE_PATH, encoding="utf-8") as fh:
            return json.load(fh)
    except Exception:
        return {}


def _save_music_state(st):
    try:
        import json
        st["_updated_at"] = time.time()
        tmp = str(_MUSIC_STATE_PATH) + ".tmp"
        with open(tmp, "w", encoding="utf-8") as fh:
            json.dump(st, fh, ensure_ascii=False)
        os.replace(tmp, _MUSIC_STATE_PATH)
    except Exception as exc:
        _log("music_state_write_failed", error=repr(exc))


def _write_music_state(app, playing):
    st = _read_music_state()
    st[_norm(app)] = bool(playing)
    _save_music_state(st)


def _effective_music_playing(app, probe, state=None, now=None):
    """结合音频探测与状态文件得出「当前是否在播放」。

    probe 为 True/False 时以真实音频为准；只有 probe is None（音频接口
    不可用）才参考状态文件，并且只信 15 分钟内的新鲜记录，避免 2026-12-21
    那种陈旧 state 把已暂停的 QQ音乐误判成正在播放、跳过播放键。
    """
    if probe is not None:
        return probe is True
    st = _read_music_state() if state is None else (state or {})
    if not st.get(_norm(app)):
        return False
    try:
        stamp = float(st.get("_updated_at", 0) or 0)
    except Exception:
        stamp = 0.0
    now = time.time() if now is None else float(now)
    return stamp > 0 and 0 <= (now - stamp) <= 900.0


def _latest_activity(path, max_files=20000):
    """取目录树里最新文件/目录的修改时间（秒）。只看顶层目录 mtime 会漏掉
    深层缓存/日志的更新（如 QQ 音乐的 WNS 日志），所以往下扫一层文件。"""
    import time as _t
    latest = 0.0
    try:
        if not os.path.isdir(path):
            return 0.0
        latest = os.path.getmtime(path)
        seen = 0
        for root, _dirs, files in os.walk(path):
            for f in files:
                try:
                    m = os.path.getmtime(os.path.join(root, f))
                except OSError:
                    continue
                if m > latest:
                    latest = m
                seen += 1
                if seen >= max_files:
                    return latest
    except Exception:
        pass
    return latest


def _proc_start_time(pid):
    """进程启动时间（FILETIME 秒数）；拿不到返回 0。"""
    try:
        import ctypes
        from ctypes import wintypes
        k32 = ctypes.windll.kernel32
        h = k32.OpenProcess(0x1000, False, int(pid))
        if not h:
            return 0.0
        try:
            ct, et, kt, ut = wintypes.FILETIME(), wintypes.FILETIME(), wintypes.FILETIME(), wintypes.FILETIME()
            if not k32.GetProcessTimes(h, ctypes.byref(ct), ctypes.byref(et), ctypes.byref(kt), ctypes.byref(ut)):
                return 0.0
            return float((ct.dwHighDateTime << 32) | ct.dwLowDateTime) / 1e7
        finally:
            k32.CloseHandle(h)
    except Exception:
        return 0.0


def _foreground_player(allp=None):
    """当前前台窗口属于哪个播放器（用户此刻正在操作它）；不是播放器返回 None。"""
    if os.name != "nt":
        return None
    try:
        import ctypes
        from ctypes import wintypes
        u32 = ctypes.windll.user32
        hwnd = u32.GetForegroundWindow()
        if not hwnd:
            return None
        pid = wintypes.DWORD()
        u32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
        allp = allp or _all_process_pids()
        proc_to_name = {p: label for label, procs in _PLAYER_PROCS.items() for p in procs}
        for proc, pids in allp.items():
            if proc in proc_to_name and pid.value in pids:
                return proc_to_name[proc]
        return None
    except Exception:
        return None


def _detect_favorite_player():
    """自动识别这次「放音乐」该用哪个播放器，不写死品牌。判据按用户意图排序：
    1) 前台窗口就是某个播放器 → 用户此刻正在用它；
    2) 有播放器开着 → 取最近启动（刚打开）的那个（＝最近使用）；
    3) 都没开 → 有播放器正在出声的；
    4) 再没有 → 取用户数据目录最近活动时间最晚的（历史最常用）；
    5) 一个都找不到返回 None（让上层提示用户点名，而不是乱猜）。"""
    try:
        allp = _all_process_pids()
        running = set()
        for label, procs in _PLAYER_PROCS.items():
            if any(allp.get(p) for p in procs):
                running.add(label)

        fg = _foreground_player(allp)
        if fg:
            _log("detect_favorite", result=fg, reason="foreground", running=sorted(running))
            return fg

        if running:
            best_label, best_t = None, -1.0
            proc_to_name = {p: label for label, procs in _PLAYER_PROCS.items() for p in procs}
            for proc, pids in allp.items():
                label = proc_to_name.get(proc)
                if label not in running:
                    continue
                for pid in pids:
                    t = _proc_start_time(pid)
                    if t > best_t:
                        best_t, best_label = t, label
            if best_label:
                when = time.strftime("%H:%M:%S", time.localtime(best_t - 11644473600)) if best_t > 0 else "?"
                _log("detect_favorite", result=best_label, reason="recently_started", started=when,
                     running=sorted(running))
                return best_label
            best_label = sorted(running)[0]
            _log("detect_favorite", result=best_label, reason="running", running=sorted(running))
            return best_label

        for label in sorted(_PLAYER_PROCS):
            try:
                probe = _player_is_playing(label, samples=3, gap=0.08)
            except Exception:
                probe = None
            if probe is True:
                _log("detect_favorite", result=label, reason="playing")
                return label

        scored = []  # (最近活动时间, label)
        for label, dirs in _PLAYER_DATA_DIRS.items():
            latest = 0.0
            for d in dirs:
                latest = max(latest, _latest_activity(os.path.expandvars(d)))
            if latest:
                scored.append((latest, label))
        if scored:
            scored.sort(key=lambda x: x[0], reverse=True)
            best = scored[0]
            _log("detect_favorite", result=best[1], reason="recent_activity",
                 latest=time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(best[0])),
                 all=[(s[1], time.strftime("%m-%d %H:%M", time.localtime(s[0]))) for s in scored])
            return best[1]
        return None
    except Exception as exc:
        _log("detect_favorite_failed", error=repr(exc))
        return None


def _get_active_player(cfg=None):
    """当前播放器：用户点名锁定的 > 配置显式指定的 > 自动探测的本机常用播放器。"""
    st = _read_music_state()
    active = st.get("_active")
    if active:
        return active
    configured = ((cfg or {}).get("voice_actions", {}) or {}).get("music_app")
    if configured:
        return configured
    return _detect_favorite_player()


def _set_active_player(app):
    if not app:
        return
    st = _read_music_state()
    if st.get("_active") != _norm(app):
        st["_active"] = _norm(app)
        _save_music_state(st)
        _log("active_player", app=app)


def _send_player_key(action, app):
    """按播放器特性发播放控制键。

    - QQ音乐/酷狗/汽水：主窗口不认空格与 Ctrl+方向键，实测只响应系统全局媒体键，
      必须先聚焦播放器再发媒体键（否则媒体键落到系统里别的活跃会话）。
    - 网易云：不响应全局媒体键，认窗口空格与 Ctrl+方向键，保留窗口快捷键方案。

    播放/暂停是 toggle 键，无脑按会「连喊两次反而暂停」，所以靠真实音频峰值探测：
    只有在「当前状态 != 目标状态」时才按一次，发键后再复核写回真实状态。
    """
    if os.name != "nt" or not app:
        return
    import ctypes
    u32 = ctypes.windll.user32
    keyup = 0x0002
    ctrl = 0x11
    use_media = _norm(app) in {_norm(x) for x in _MEDIA_KEY_PLAYERS}

    def _press(vk, with_ctrl=False):
        if with_ctrl:
            u32.keybd_event(ctrl, 0, 0, 0)
        u32.keybd_event(vk, 0, 0, 0)
        u32.keybd_event(vk, 0, keyup, 0)
        if with_ctrl:
            u32.keybd_event(ctrl, 0, keyup, 0)

    try:
        focused = False
        for _try in range(14):  # 刚启动的播放器窗口可能还没出来，重试等主窗口就绪
            if _focus_player(app):
                focused = True
                break
            time.sleep(0.6)
        if not focused:
            _log("player_key_no_focus", action=action, app=app)
            return
        time.sleep(0.2)  # 等焦点稳定

        key = _norm(app)
        state = _read_music_state()

        if action in ("play", "play_pause", "pause", "stop"):
            want_play = action in ("play", "play_pause")
            # 用真实音频峰值判断，不信陈旧状态文件（它可能撒谎：程序被手动关/没真正出声，
            # 导致「点名播放时状态说在播→直接跳过→喊了不理」）。
            # probe None（音频接口不可用）才退回 15 分钟内新鲜的状态文件。
            probe = _player_is_playing(app)
            playing = _effective_music_playing(app, probe, state)
            if playing == want_play:
                _log("player_state_unchanged", action=action, app=app,
                     actual=playing, probe=probe, state_file=state.get(key))
                if state.get(key) is not playing:
                    _write_music_state(app, playing)
                return
            # 媒体键组用系统 PLAY_PAUSE(0xB3)，窗口组用空格(0x20)，都是 toggle；
            # 停止(不带退程序)也走 pause：确保停在播放态，不因盲按把已暂停的歌又播起来。
            _press(_VK_MEDIA["play_pause"] if use_media else 0x20)
            # 发键后轮询峰值复核真实结果（QQ音乐起播可能滞后 1~2 秒），写回状态文件。
            time.sleep(0.35)
            deadline = time.time() + (3.5 if action != "stop" else 2.0)
            after = None
            actual = None
            while time.time() < deadline:
                after = _player_is_playing(app, samples=3, gap=0.12)
                if after is None:
                    actual = want_play  # 没有音频探测接口，假定按键生效
                    break
                actual = after is True
                if actual == want_play:
                    break
                time.sleep(0.35)
            if actual is None:
                actual = want_play if after is None else (after is True)
            _write_music_state(app, actual)
            _log("player_key", action=action, app=app, method="media" if use_media else "window",
                 from_state=playing, to_state=actual, probe_before=probe, probe_after=after,
                 verified=(actual == want_play))
        elif action in ("next", "prev"):
            if use_media:
                _press(_VK_MEDIA[action])  # 系统媒体键 NEXT/PREV
            else:
                _press(0x27 if action == "next" else 0x25, with_ctrl=True)  # Ctrl+Right/Left
            if state.get(key) is False:
                _write_music_state(app, True)  # 切歌通常在暂停态也会开始播
            _log("player_key", action=action, app=app, method="media" if use_media else "window")
    except Exception as exc:
        _log("player_key_failed", action=action, app=app, error=repr(exc))


# 播放/暂停串行化 + 待执行「放音乐」令牌：
# 1) 「放音乐」会延迟 0.4~4 秒再发播放键；期间如果用户马上说「暂停音乐/音乐暂停」，
#    旧 Timer 晚到会把歌重新播起来。暂停/停止时递增令牌，Timer 到点发现令牌过期就放弃。
# 2) 播放与暂停控制统一串行，避免两个后台线程抢焦点时顺序颠倒（最后反而停在播放态）。
_PLAY_CONTROL_LOCK = threading.RLock()
_PLAY_TOKEN_LOCK = threading.Lock()
_PLAY_TOKEN = 0


def _new_play_token():
    global _PLAY_TOKEN
    with _PLAY_TOKEN_LOCK:
        _PLAY_TOKEN += 1
        return _PLAY_TOKEN


def _cancel_pending_play():
    global _PLAY_TOKEN
    with _PLAY_TOKEN_LOCK:
        _PLAY_TOKEN += 1


def _play_token_live(token):
    if token is None:
        return True
    with _PLAY_TOKEN_LOCK:
        return token == _PLAY_TOKEN


def _send_media_key(action, app=None):
    """统一入口：播放控制走播放器窗口快捷键，停止走媒体键。异步执行。"""
    def _fire():
        if os.name != "nt":
            return
        if action in ("play", "play_pause", "pause", "next", "prev", "stop") and app:
            with _PLAY_CONTROL_LOCK:
                _send_player_key(action, app)
            return
        vk = _VK_MEDIA.get(action)
        if vk is None:
            _log("media_key_unknown_action", action=action, app=app)
            return
        try:
            import ctypes
            if app:
                _focus_player(app)
            u32 = ctypes.windll.user32
            keyeventf_keyup = 0x0002
            u32.keybd_event(vk, 0, 0, 0)
            u32.keybd_event(vk, 0, keyeventf_keyup, 0)
            _log("media_key", action=action, vk=hex(vk), app=app)
        except Exception as exc:
            _log("media_key_failed", action=action, error=repr(exc))
    threading.Thread(target=_fire, daemon=True).start()


def _player_running(name):
    """播放器已在运行就不重复启动，避免弹出第二个实例/白屏。"""
    return bool(_proc_pids(_PLAYER_PROCS.get(name, ())))


def _detect_audible_player():
    """按系统混音器的真实输出电平找「此刻正在出声」的播放器；没有返回 None。"""
    if os.name != "nt":
        return None
    try:
        for label in sorted(_PLAYER_PROCS):
            try:
                if _player_is_playing(label, samples=3, gap=0.07) is True:
                    _log("detect_audible", result=label)
                    return label
            except Exception:
                continue
    except Exception as exc:
        _log("detect_audible_failed", error=repr(exc))
    return None


def _detect_playing():
    """猜测当前正在播放的播放器：先看谁真的在出声（音频峰值），
    再退回旧的「歌名窗口」判断。返回规范名（如「网易云音乐」）或 None。"""
    if os.name != "nt":
        return None
    audible = _detect_audible_player()
    if audible:
        return audible
    try:
        import ctypes
        from ctypes import wintypes
        proc_to_name = {p: label for label, procs in _PLAYER_PROCS.items() for p in procs}
        pid_to_name = {}
        # 一次枚举全部进程，避免对每个播放器各起一次 tasklist（原来约 1.8 秒）
        for proc, pids in _all_process_pids().items():
            label = proc_to_name.get(proc)
            if label:
                for pid in pids:
                    pid_to_name[pid] = label
        if not pid_to_name:
            return None
        u32 = ctypes.windll.user32
        EnumWindowsProc = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
        hits = []

        @EnumWindowsProc
        def _cb(hwnd, lparam):
            if not u32.IsWindowVisible(hwnd):
                return True
            pid = wintypes.DWORD()
            u32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
            label = pid_to_name.get(pid.value)
            if not label:
                return True
            n = u32.GetWindowTextLengthW(hwnd)
            if n <= 0:
                return True
            buf = ctypes.create_unicode_buffer(n + 1)
            u32.GetWindowTextW(hwnd, buf, n + 1)
            t = buf.value
            bad = ("歌词", "迷你", "gdi+", "dum", "ime", "menu", "plugin", "toast", "提示", "队列")
            if any(b in t.lower() for b in bad):
                return True
            hits.append((label, t))
            return True

        u32.EnumWindows(_cb, 0)
        result = hits[0][0] if hits else None
        _log("detect_playing", result=result, candidates=[h[0] for h in hits])
        return result
    except Exception as exc:
        _log("detect_playing_failed", error=repr(exc))
        return None


def _system_endpoint_volume():
    """取 Windows 默认输出设备的主音量控制器，返回 (endpoint, 当前比例, 是否静音)。"""
    if os.name != "nt":
        raise RuntimeError("windows only")
    import comtypes
    try:
        comtypes.CoInitializeEx(comtypes.COINIT_MULTITHREADED)
    except Exception:
        pass
    from pycaw.pycaw import AudioUtilities
    ev = AudioUtilities.GetSpeakers().EndpointVolume
    cur = float(ev.GetMasterVolumeLevelScalar())
    muted = bool(ev.GetMute())
    return ev, cur, muted


def _adjust_system_volume(direction, step=0.1):
    """调系统主音量。返回 (ok, status, level)：
    status='ok'（level 为调整后的 0..1 比例）、'max'、'min'、'fallback'（无比例）、'failed'。"""
    try:
        step = max(0.01, min(0.5, float(step)))
    except Exception:
        step = 0.1
    try:
        ev, cur, muted = _system_endpoint_volume()
        if direction == "up" and cur >= 0.995:
            return True, "max", 1.0
        if direction == "down" and cur <= 0.005:
            return True, "min", 0.0
        target = cur + (step if direction == "up" else -step)
        target = max(0.0, min(1.0, round(target, 2)))
        ev.SetMasterVolumeLevelScalar(target, None)
        if direction == "up" and muted:
            try:
                ev.SetMute(False, None)
            except Exception:
                pass
        actual = float(ev.GetMasterVolumeLevelScalar())
        _log("volume_endpoint", direction=direction, before=round(cur, 4),
             after=round(actual, 4), muted_before=muted)
        return True, "ok", actual
    except Exception as exc:
        _log("volume_endpoint_failed", direction=direction, error=repr(exc))
    # 回退：音频设备接口不可用时，用系统音量媒体键（每按一次约 2%，按 5 次约 10%）。
    try:
        if os.name == "nt":
            import ctypes
            vk = 0xAF if direction == "up" else 0xAE   # VK_VOLUME_UP / VK_VOLUME_DOWN
            u32 = ctypes.windll.user32
            for _ in range(5):
                u32.keybd_event(vk, 0, 0, 0)
                u32.keybd_event(vk, 0, 0x0002, 0)
                time.sleep(0.03)
            _log("volume_fallback_keys", direction=direction)
            return True, "fallback", None
    except Exception as exc:
        _log("volume_fallback_failed", direction=direction, error=repr(exc))
    return False, "failed", None


def _audible_music_session(samples=3, gap=0.06, threshold=0.002):
    """找此刻真正在出声的音乐播放器会话，返回 (播放器名, SimpleAudioVolume) 或 None。

    只有音乐播放器白名单进程、State=ACTIVE 且峰值超过门限才算「正在播放音乐」；
    暂停/只是打开播放器但没出声时返回 None，让音量指令回退到系统主音量。
    """
    if os.name != "nt":
        return None
    try:
        import comtypes
        try:
            comtypes.CoInitializeEx(comtypes.COINIT_MULTITHREADED)
        except Exception:
            pass
        from pycaw.pycaw import AudioUtilities, IAudioMeterInformation
        proc_to_label = {p.lower(): label for label, procs in _PLAYER_PROCS.items() for p in procs}
        best = None  # (peak, label, vol)
        for i in range(max(1, int(samples))):
            try:
                sessions = AudioUtilities.GetAllSessions()
            except Exception:
                sessions = []
            for sess in sessions:
                try:
                    proc = getattr(sess, "Process", None)
                    if proc is None:
                        continue
                    pname = (proc.name() or "").lower()
                    label = proc_to_label.get(pname)
                    if not label:
                        continue
                    if int(getattr(sess, "State", 0)) != 1:   # 非 ACTIVE 不算在播放
                        continue
                    peak = float(sess._ctl.QueryInterface(IAudioMeterInformation).GetPeakValue())
                    if peak <= threshold:
                        continue
                    vol = getattr(sess, "SimpleAudioVolume", None)
                    if vol is None:
                        continue
                    if best is None or peak > best[0]:
                        best = (peak, label, vol)
                except Exception:
                    continue
            if best is not None:
                break
            if i + 1 < samples:
                time.sleep(gap)
        if best is None:
            return None
        _log("audible_music_session", app=best[1], peak=round(best[0], 4))
        return best[1], best[2]
    except Exception as exc:
        _log("audible_music_session_failed", error=repr(exc))
        return None


def _adjust_session_volume(vol, direction, step=0.1):
    """调单个播放器音频会话的音量。返回 (ok, status, level)，语义同系统音量。"""
    try:
        step = max(0.01, min(0.5, float(step)))
    except Exception:
        step = 0.1
    try:
        cur = float(vol.GetMasterVolume())
        muted = False
        try:
            muted = bool(vol.GetMute())
        except Exception:
            muted = False
        if direction == "up" and cur >= 0.995:
            return True, "max", 1.0
        if direction == "down" and cur <= 0.005:
            return True, "min", 0.0
        target = max(0.0, min(1.0, round(cur + (step if direction == "up" else -step), 2)))
        vol.SetMasterVolume(target, None)
        if direction == "up" and muted:
            try:
                vol.SetMute(False, None)
            except Exception:
                pass
        actual = float(vol.GetMasterVolume())
        return True, "ok", actual
    except Exception as exc:
        _log("volume_session_failed", direction=direction, error=repr(exc))
        return False, "failed", None


def _adjust_volume(direction, step=0.1):
    """按当前是否在放音乐分流：在放音乐→调该音乐播放器的应用音量；否则→调系统主音量。

    返回 (ok, status, level, target)，target 为 'system' 或 'music:<播放器名>'。
    """
    try:
        info = _audible_music_session()
    except Exception:
        info = None
    if info:
        label, vol = info
        ok, status, level = _adjust_session_volume(vol, direction, step)
        if ok:
            _log("volume_player", direction=direction, app=label, status=status, level=level)
            return True, status, level, "music:" + label
        _log("volume_player_fallback", direction=direction, app=label)
    ok, status, level = _adjust_system_volume(direction, step)
    return ok, status, level, "system"


def _play_music(plan, dry_run):
    """启动播放器（如需要），延迟触发播放。返回 (是否执行, 提示)。"""
    targets = plan.get("targets")
    name = plan.get("name", DEFAULT_MUSIC_APP)
    lang = plan.get("lang", "zh")
    if not name:
        _log("music_no_player", raw=plan)
        return False, _msg(lang, "no_player")
    launched = False
    running = _player_running(name) if not dry_run else False
    if targets and not running:
        if dry_run:
            launched = True
        else:
            try:
                _launch(targets)
                launched = True
                _log("music_launch", name=name, targets=targets)
            except Exception as exc:
                _log("music_launch_failed", name=name, error=repr(exc))
    elif not running and not targets and not dry_run:
        # 没运行也找不到安装路径：不能假装「正在播放音乐」。
        _log("music_no_targets", name=name)
        return False, _msg(lang, "no_player")
    if running:
        _log("music_already_running", name=name)
    if not dry_run:
        # 冷启动要等播放器起来（QQ音乐等冷启动更慢，起来后再由 _send_player_key 重试找窗口）；
        # 已在运行则短等即可。play 幂等：在播就不按。
        delay = 4.0 if launched else 0.4
        token = _new_play_token()
        timer = threading.Timer(delay, lambda: _play_routine(name, token))
        timer.daemon = True
        timer.start()
    if launched:
        return True, _msg(lang, "music_launched", name=_dname(name, lang))
    return True, _msg(lang, "m_playing")


def _play_routine(target, token=None):
    """执行「放音乐」：先把别的正在出声的播放器暂停（避免两个 App 同时放歌），
    再让目标播放器按下播放键。在后台线程里顺序执行，避免抢焦点/按键互相打架。"""
    with _PLAY_CONTROL_LOCK:
        if not _play_token_live(token):
            _log("music_play_cancelled", target=target, reason="superseded")
            return
        try:
            for other in list(_PLAYER_PROCS):
                if _norm(other) == _norm(target):
                    continue
                if not _play_token_live(token):
                    _log("music_play_cancelled", target=target, reason="superseded")
                    return
                try:
                    if _player_is_playing(other, samples=2, gap=0.06) is True:
                        _log("music_pause_other", other=other, target=target)
                        _send_player_key("pause", other)
                except Exception:
                    pass
        except Exception:
            pass
        if not _play_token_live(token):
            _log("music_play_cancelled", target=target, reason="superseded")
            return
        try:
            _send_player_key("play", target)
        except Exception as exc:
            _log("music_play_failed", target=target, error=repr(exc))



def _channel_capable_app(named=None, preferred=None):
    """挑一个能按频道/歌单播放的播放器。

    - 点名了（named）：必须是支持频道协议的播放器且本机装了；否则返回 None（走普通放音乐）。
    - 没点名：优先用常用播放器（preferred），它不支持频道就换支持的那个（网易云）。
    """
    capable = {_norm(x) for x in _CHANNEL_CAPABLE_PLAYERS}
    if named:
        if _norm(named) in capable and _builtin_targets(named):
            return named
        return None
    for cand in (preferred,) + tuple(_CHANNEL_CAPABLE_PLAYERS):
        if not cand or _norm(cand) not in capable:
            continue
        if _builtin_targets(cand):
            return cand
    return None


def _player_main_title(app):
    """取播放器主窗口标题（通常是「歌名 - 歌手」）；还没就绪 / 找不到返回 ""。

    与 _focus_player 同一套辅助窗口黑名单：冷启动时只剩「GDI+ Window」这类窗口时
    不能当成主窗口就绪。
    """
    if os.name != "nt" or not app:
        return ""
    try:
        import ctypes
        from ctypes import wintypes
        pids = _proc_pids(_PLAYER_PROCS.get(app, ()))
        if not pids:
            return ""
        u32 = ctypes.windll.user32
        EnumWindowsProc = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
        titles = []

        @EnumWindowsProc
        def _cb(hwnd, lparam):
            pid = wintypes.DWORD()
            u32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
            if pid.value not in pids:
                return True
            n = u32.GetWindowTextLengthW(hwnd)
            if n <= 0:
                return True
            buf = ctypes.create_unicode_buffer(n + 1)
            u32.GetWindowTextW(hwnd, buf, n + 1)
            t = buf.value.strip()
            if t and not _is_aux_window_title(t):
                titles.append(t)
            return True

        u32.EnumWindows(_cb, 0)
        if not titles:
            return ""
        return max(titles, key=len)
    except Exception as exc:
        _log("player_main_title_failed", app=app, error=repr(exc))
        return ""


def _send_channel_uri(app, playlist, token):
    """向播放器发「切到该歌单并播放」指令，并校验真的切过去了。

    网易云 PC 版认 orpheus:// webcmd：再起一个 `cloudmusic.exe --webcmd="orpheus://…"`
    会把指令交给已在运行的实例。实测只有「App 已起来」后发才生效（冷启动首次带参无效），
    所以调用方先等主窗口就绪。校验：主窗口标题变成该歌单里的歌 + 音频峰值确认在出声。
    """
    if music_channels is None:
        return False
    uri = music_channels.channel_uri(app, playlist)
    targets = _builtin_targets(app)
    if not uri or not targets:
        _log("music_channel_no_uri", app=app)
        return False
    exe = targets[0]
    before = _player_main_title(app)
    for attempt in (1, 2):
        if not _play_token_live(token):
            return False
        try:
            _launch([exe, "--webcmd=" + uri])
        except Exception as exc:
            _log("music_channel_send_failed", app=app, attempt=attempt, error=repr(exc))
            time.sleep(0.6)
            continue
        # 1) 等窗口标题变化（切歌单成功后标题=该歌单第一首）
        changed = False
        deadline = time.time() + 6.0
        while time.time() < deadline:
            if not _play_token_live(token):
                return False
            cur = _player_main_title(app)
            if cur and cur != before:
                changed = True
                break
            time.sleep(0.5)
        if not changed:
            _log("music_channel_title_unchanged", app=app, attempt=attempt, title=before)
            continue
        # 2) 标题变了还要确认真在出声（峰值复核；音频接口不可用时只能信标题）
        audible = False
        deadline = time.time() + 4.0
        while time.time() < deadline:
            probe = _player_is_playing(app, samples=3, gap=0.12)
            if probe is True or probe is None:
                audible = True
                break
            time.sleep(0.4)
        if audible:
            _write_music_state(app, True)
            _log("music_channel_ok", app=app, playlist=playlist.get("name"),
                 playlist_id=playlist.get("id"), attempt=attempt, before=before,
                 after=_player_main_title(app))
            return True
        _log("music_channel_silent", app=app, attempt=attempt)
    return False


def _channel_routine(app, channel, playlist, token):
    """后台线程：等播放器就绪 →（持锁）暂停其它播放器 → 发频道指令 → 失败退回播放键。"""
    try:
        # 等待阶段不持 _PLAY_CONTROL_LOCK，免得卡住用户随后的「暂停/停止」。
        # 就绪判据：连续两次读到相同的非空主窗口标题（冷启动会先闪「网易云音乐」再恢复
        # 上次播放的歌名，等到标题稳定再发指令，before 快照才准，免得把「恢复上次播放」
        # 当成频道切换成功）。
        deadline = time.time() + 30.0
        ready = False
        last_title = ""
        while time.time() < deadline:
            if not _play_token_live(token):
                _log("music_channel_cancelled", app=app, reason="superseded")
                return
            title = _player_main_title(app) if _player_running(app) else ""
            if title and title == last_title:
                ready = True
                break
            last_title = title
            time.sleep(0.8)
        if not ready:
            _log("music_channel_not_ready", app=app, query=channel.get("query"))
        with _PLAY_CONTROL_LOCK:
            if not _play_token_live(token):
                _log("music_channel_cancelled", app=app, reason="superseded")
                return
            for other in list(_PLAYER_PROCS):
                if _norm(other) == _norm(app):
                    continue
                if not _play_token_live(token):
                    _log("music_channel_cancelled", app=app, reason="superseded")
                    return
                try:
                    if _player_is_playing(other, samples=2, gap=0.06) is True:
                        _log("music_pause_other", other=other, target=app)
                        _send_player_key("pause", other)
                except Exception:
                    pass
            if not _play_token_live(token):
                _log("music_channel_cancelled", app=app, reason="superseded")
                return
            ok = False
            try:
                ok = _send_channel_uri(app, playlist, token)
            except Exception as exc:
                _log("music_channel_failed", app=app, error=repr(exc))
            if not ok and _play_token_live(token):
                # 兜底：频道指令没生效时，至少把播放键按下去（_send_player_key 自带
                # 「已在播就不按」的峰值判断，不会把刚播起来的歌按停）。
                _log("music_channel_fallback_playkey", app=app)
                try:
                    _send_player_key("play", app)
                except Exception as exc:
                    _log("music_channel_fallback_failed", app=app, error=repr(exc))
    except Exception as exc:
        _log("music_channel_routine_failed", app=app, error=repr(exc))


def _play_channel_music(plan, dry_run):
    """按语义频道播放：找该频道的歌单 → 启动播放器 → 切到歌单并播放。

    搜不到歌单 / 出错时退回普通放音乐（_play_music），保证「放点…音乐」至少能出声。
    """
    name = plan.get("name") or ""
    channel = plan.get("channel") or {}
    lang = plan.get("lang", "zh")
    query = channel.get("query") or ""
    label = channel.get("label") or query
    if dry_run:
        _log("music_channel_dry", app=name, query=query, label=label)
        return True, _msg(lang, "m_channel_dry", app=_dname(name, lang), channel=label)
    playlist = None
    if music_channels is not None and query:
        try:
            playlist = music_channels.find_playlist(name, query)
        except Exception as exc:
            _log("music_channel_search_failed", app=name, query=query, error=repr(exc))
    if not playlist:
        _log("music_channel_no_result", app=name, query=query)
        return _play_music(plan, dry_run)
    targets = plan.get("targets") or _builtin_targets(name)
    if not targets:
        _log("music_channel_no_targets", app=name)
        return False, _msg(lang, "no_player")
    launched = False
    if not _player_running(name):
        try:
            _launch(targets)
            launched = True
            _log("music_launch", name=name, targets=targets)
        except Exception as exc:
            _log("music_launch_failed", name=name, error=repr(exc))
            return False, _msg(lang, "no_player")
    token = _new_play_token()
    threading.Thread(target=_channel_routine, args=(name, channel, playlist, token),
                     daemon=True).start()
    _log("music_channel_play", app=name, query=query, playlist_id=playlist.get("id"),
         playlist=playlist.get("name"), track_count=playlist.get("track_count"),
         launched=launched)
    title = music_channels.short_title(playlist.get("name")) if music_channels is not None else ""
    return True, _msg(lang, "m_channel_playing", name=title)


def execute(text, cfg=None, dry_run=False):
    """返回 (是否执行, 给用户看的提示)。未识别的命令返回 (False, '')。"""
    global LAST_KIND
    # 待確認送出：使用者只說「送出/取消」時先消化，不重新解析成其他指令。
    if not dry_run:
        try:
            pending = _pending_result(cfg or {}, str(text or ""), dry_run=dry_run)
        except Exception:
            pending = None
        if pending is not None:
            LAST_KIND = pending[2]
            return pending[0], pending[1]
    plan = interpret(text, cfg)
    LAST_KIND = plan.get("kind") if plan else None
    if plan and plan.get("kind") == "type":
        # 不把要打進去的內容寫進操作日誌，只記目標與字數。
        _log("interpret_type", name=plan.get("name"), chars=len(plan.get("text") or ""),
             submit=plan.get("submit"), send_mode=plan.get("send_mode"),
             too_long=bool(plan.get("too_long")), dry_run=dry_run)
    elif plan and plan.get("kind") == "type":
        pass
    else:
        safe = _typing_log_text(text, cfg)
        if safe != str(text or ""):
            _log("interpret_text", summary=safe, has_plan=plan is not None, dry_run=dry_run)
        else:
            _log("interpret", raw=text, plan=plan, dry_run=dry_run)
    if plan is None:
        return False, ""
    lang = plan.get("lang", "zh")
    if plan["kind"] == "deny":
        _log("denied", raw=text, lang=lang)
        return False, plan["message"]
    if plan["kind"] == "type":
        name = plan.get("name") or ""
        if plan.get("too_long"):
            _log("type_too_long", name=name, chars=len(plan.get("text") or ""))
            return False, _msg(lang, "type_too_long", chars=len(plan.get("text") or ""), max=5000)
        if not plan.get("targets"):
            _log("type_not_found", name=name)
            return False, _msg(lang, "app_not_found", name=_dname(name, lang))
        if dry_run:
            _log("type_dry", name=name, chars=len(plan.get("text") or ""),
                 send_mode=plan.get("send_mode"))
            return True, _msg(lang, "type_dry_run", name=_dname(name, lang),
                              chars=len(plan.get("text") or ""))
        try:
            import desktop_typing as dt
            dt.set_logger(_log)
            res = dt.execute_type(plan, cfg or {}, launcher=_launch)
        except Exception as exc:
            _log("type_exec_error", name=name, error=repr(exc))
            return False, _msg(lang, "type_failed", name=_dname(name, lang))
        status = res.get("status") or "type_failed"
        ok = status in _TYPE_OK_STATUSES
        _log("type", name=name, chars=len(plan.get("text") or ""),
             send_mode=plan.get("send_mode"), ok=ok, status=status, method=res.get("method"))
        if status == "confirm_needed":
            LAST_KIND = "type_confirm_needed"
        msg = _type_result_message(res, lang, fallback_name=name)
        return ok, msg
    if plan["kind"] == "close":
        procs = plan["procs"]
        name = plan["name"]
        if dry_run:
            n = _close_process(procs, dry_run=True)
            _log("close_dry", raw=text, name=name, procs=procs, found=n)
            return n > 0, plan["message"] if n else _msg(lang, "not_running", name=_dname(name, lang))
        n = _close_process(procs)
        _log("close", raw=text, name=name, procs=procs, closed=n)
        if n <= 0:
            norm = {p.lower() if p.lower().endswith(".exe") else p.lower() + ".exe" for p in procs}
            if norm & _PROTECTED_PROCS:
                return False, _msg(lang, "protected", name=_dname(name, lang))
            return False, _msg(lang, "not_running", name=_dname(name, lang))
        return True, plan["message"]
    if plan["kind"] == "media":
        action = plan["media"]
        app = plan.get("app")
        # 暂停/停止时立刻作废尚未触发的「放音乐」延迟任务，避免暂停后又被旧 Timer 播起来。
        if action in ("pause", "stop"):
            _cancel_pending_play()
        if not dry_run:
            _send_media_key(action, app)
        _log("media", raw=text, action=action, app=app)
        return True, plan["message"]
    if plan["kind"] == "volume":
        direction = plan.get("direction")
        step = float(plan.get("step", 0.1))
        if dry_run:
            key = "volume_up" if direction == "up" else "volume_down"
            _log("volume_dry", raw=text, direction=direction)
            return True, _msg(lang, key, level=50)
        ok, status, level, target = _adjust_volume(direction, step)
        _log("volume", raw=text, direction=direction, ok=ok, status=status, level=level, target=target)
        if status == "max":
            return True, _msg(lang, "volume_max")
        if status == "min":
            return True, _msg(lang, "volume_min")
        if ok and level is not None:
            key = "volume_up" if direction == "up" else "volume_down"
            return True, _msg(lang, key, level=int(round(level * 100)))
        if ok:
            key = "volume_up_plain" if direction == "up" else "volume_down_plain"
            return True, _msg(lang, key)
        return False, _msg(lang, "volume_failed")
    if plan["kind"] == "music":
        if plan.get("channel"):
            ok, message = _play_channel_music(plan, dry_run)
        else:
            ok, message = _play_music(plan, dry_run)
        _log("music", raw=text, result=(ok, message))
        return ok, message
    if plan["kind"] == "url":
        if not dry_run:
            try:
                webbrowser.open(plan["url"], new=2)
            except Exception:
                try:
                    os.startfile(plan["url"]) if os.name == "nt" else None
                except Exception as exc:
                    _log("url_open_failed", url=plan["url"], error=repr(exc))
        _log("url", raw=text, url=plan["url"])
        return True, plan["message"]
    targets = plan.get("targets")
    if not targets:
        _log("not_found", raw=text, name=plan["name"])
        return False, _msg(lang, "app_not_found", name=_dname(plan["name"], lang))
    if not dry_run:
        try:
            _launch(targets)
            _log("launched", raw=text, name=plan["name"], targets=targets)
        except Exception as e:
            _log("launch_failed", raw=text, name=plan["name"], error=repr(e))
            return False, _msg(lang, "launch_failed", name=_dname(plan["name"], lang), err=type(e).__name__)
    return True, _msg(lang, "opened", name=_dname(plan["name"], lang))


if __name__ == "__main__":
    sample = sys.argv[1] if len(sys.argv) > 1 else "打开计算器"
    print(execute(sample, dry_run=True))
