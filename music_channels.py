# -*- coding: utf-8 -*-
"""语义音乐频道（共享核心，所有桌宠 IP 共用）。

把「放点早晨的音乐」「能不能播放点爵士乐」这类自然语言指令，解析成
场景 / 曲风 / 歌手关键词 → 去音乐 App 里找最合适的歌单（频道）→ 直接播放该歌单。

- 解析：`parse_play_command(n)` → {"query": 搜索词, "label": 显示词} 或 None
- 搜歌单：`find_playlist(app, query)`（网易云公开搜索接口，无需登录）
- 播放协议：`channel_uri(app, playlist)` → 网易云官方 orpheus:// webcmd
  （base64({"type":"playlist","id":"<id>","cmd":"play"})，由 voice_actions 发给客户端）
- 其它播放器（QQ音乐/酷狗/汽水）没有可用的频道播放入口，voice_actions 会退回普通播放。

本模块只做解析/检索/协议串生成，不 import voice_actions（避免循环依赖），
也不自己操控窗口或进程。
"""
import base64
import json
import math
import re
import time
import urllib.parse
import urllib.request

# 支持「按频道/歌单选歌单播放」的播放器（voice_actions 里有同名集合）
SUPPORTED_APPS = ("网易云音乐",)

_UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
       "(KHTML, like Gecko) Chrome/120.0 Safari/537.36")

# ------------------------------------------------------------------ 语义词表
# 场景 / 心情 / 时段 → (搜索词, 显示名)。顺序有意义：先命中的先用。
SCENE_RULES = (
    (("早上", "早晨", "清晨", "早安", "起床", "晨间", "一早", "大清早", "晨跑", "晨读"), "清晨", "清晨"),
    (("睡前", "睡觉", "助眠", "失眠", "入睡", "哄睡", "晚安"), "助眠", "助眠"),
    (("晚上", "夜晚", "夜里", "深夜", "夜间", "半夜"), "夜晚", "夜晚"),
    (("下午茶", "下午", "午后"), "下午茶", "下午茶"),
    (("中午", "午休", "午睡"), "午休", "午休"),
    (("工作", "上班", "写代码", "编程", "学习", "看书", "读书", "专注", "自习", "写作业", "备考", "加班"), "专注", "专注"),
    (("运动", "跑步", "健身", "锻炼", "瑜伽", "骑行"), "运动", "运动"),
    (("放松", "轻松", "休闲", "慵懒", "惬意", "舒服", "悠闲"), "放松", "放松"),
    (("雨天", "下雨", "雨声", "下雨天"), "雨天", "雨天"),
    (("开车", "驾驶", "驾车", "路上", "通勤", "车里"), "驾驶", "驾驶"),
    (("咖啡", "咖啡馆", "咖啡厅", "咖啡店"), "咖啡", "咖啡"),
    (("治愈", "疗伤", "失恋", "分手", "难过", "伤心"), "治愈", "治愈"),
    (("开心", "快乐", "高兴", "好心情", "元气"), "开心", "开心"),
    (("安静", "静心", "冥想", "正念"), "冥想", "冥想"),
    (("怀旧", "老歌", "经典老歌", "回忆"), "怀旧", "怀旧"),
    (("派对", "蹦迪", "聚会", "嗨歌"), "派对", "派对"),
    (("旅行", "旅游", "自驾"), "旅行", "旅行"),
    (("春天", "春季"), "春天", "春天"),
    (("夏天", "夏季"), "夏天", "夏天"),
    (("秋天", "秋季"), "秋天", "秋天"),
    (("冬天", "冬季", "冬日", "下雪"), "冬天", "冬天"),
)

# 曲风 / 语言 / 类型 → (规范搜索词, 别名…)。别名按「在句子里出现」匹配。
GENRE_RULES = (
    ("爵士", ("爵士", "jazz")),
    ("摇滚", ("摇滚", "rock")),
    ("古典", ("古典", "classical")),
    ("轻音乐", ("轻音乐",)),
    ("纯音乐", ("纯音乐",)),
    ("民谣", ("民谣", "folk")),
    ("电子", ("电子音乐", "电子乐", "edm")),
    ("电音", ("电音",)),
    ("说唱", ("说唱", "嘻哈", "rap", "hiphop", "hip-hop")),
    ("古风", ("古风", "国风")),
    ("二次元", ("二次元", "动漫", "acg")),
    ("钢琴", ("钢琴",)),
    ("吉他", ("吉他",)),
    ("小提琴", ("小提琴",)),
    ("大提琴", ("大提琴",)),
    ("乡村", ("乡村", "country")),
    ("蓝调", ("蓝调", "布鲁斯", "blues")),
    ("放克", ("放克", "funk")),
    ("灵魂乐", ("灵魂乐", "灵魂")),
    ("r&b", ("r&b", "rnb")),
    ("金属", ("金属", "metal")),
    ("朋克", ("朋克", "punk")),
    ("舞曲", ("舞曲", "dj")),
    ("儿歌", ("儿歌", "童谣")),
    ("白噪音", ("白噪音", "白噪声")),
    ("原声", ("原声", "ost")),
    ("游戏音乐", ("游戏音乐",)),
    ("粤语", ("粤语", "粤语歌")),
    ("日语", ("日语", "日文", "日语歌")),
    ("韩语", ("韩语", "韩文")),
    ("英语", ("英语", "英文歌", "英文")),
    ("华语", ("华语",)),
    ("流行", ("流行",)),
)

# 没有信息量的泛化描述：命中就当作「没有语义」（走普通放音乐）
_GENERIC_DESC = frozenset(("", "随便", "随便的", "都行", "什么都行", "什么", "一样来点"))

# 「能不能 / 帮我 / 我想…」这类礼貌 / 疑问前缀，逐词剥掉
_POLITE_WORDS = ("可不可以", "能不能", "麻烦你", "请你", "帮我", "帮忙", "给我", "我要", "我想",
                 "能不能", "能否", "可否", "可以", "那个", "那就", "现在", "麻烦",
                 "嗯", "啊", "哎", "唉", "喂", "那", "快", "请", "我", "你", "想", "能", "可")
_POLITE_SORTED = tuple(sorted(_POLITE_WORDS, key=len, reverse=True))

_PLAY_VERB_RE = re.compile(r"^(?:播放|播|放|来|听|换)")
_QUANT_RE = re.compile(r"^(?:一会儿|一下|一会|一点|一些|一首|一张|一段|几首|两首|点儿|点|些|首|张|段|个)")
_TAIL_RE = re.compile(r"(?:好不好|行不行|行吗|好吗|可以吗|怎么样|听听|听一下|给我听|给我放|"
                      r"吧|呗|啊|呀|哦|喔|呢|嘛|哈|啦|了|吗|么)+$")

# _norm 没覆盖到的常用繁体字（台湾用户常讲繁体普通话）
_TRAD_EXTRA = {
    "聽": "听", "來": "来", "點": "点", "適": "适", "輕": "轻", "鬆": "松", "搖": "摇",
    "滾": "滚", "國": "国", "藍": "蓝", "電": "电", "說": "说", "鄉": "乡", "純": "纯",
    "鋼": "钢", "兒": "儿", "韓": "韩", "華": "华", "懷": "怀", "舊": "旧", "開": "开",
    "樂": "乐", "聲": "声", "風": "风", "靈": "灵", "謠": "谣", "動": "动", "傷": "伤",
    "療": "疗", "復": "复", "時": "时", "間": "间", "為": "为", "會": "会", "這": "这",
}
_TRAD_RE = re.compile("|".join(sorted(_TRAD_EXTRA, key=len, reverse=True)))


def _prep(text):
    """小写 + 繁体字归一（voice_actions 传进来的 n 已做过 _norm，这里再兜一层）。"""
    s = str(text or "").strip().lower()
    if s and _TRAD_RE is not None:
        s = _TRAD_RE.sub(lambda m: _TRAD_EXTRA[m.group(0)], s)
    return re.sub(r"[\s，。！？、,.!?：:；;\"“”‘’《》「」~～…]+", "", s)


def _strip_leads(s):
    changed = True
    while changed and s:
        changed = False
        for w in _POLITE_SORTED:
            if s.startswith(w):
                s = s[len(w):]
                changed = True
                break
    return s


def _clean_wrap(rest):
    """剥掉「适合…的 / …的时候听的 / 的音乐 / 的歌」这类包装词。"""
    d = rest
    for _ in range(5):
        before = d
        d = re.sub(r"^(?:适合在|适合|合适|在|用来|可以)", "", d)
        d = re.sub(r"(?:的时候|时候|时)$", "", d)
        d = re.sub(r"(?:的)?(?:音乐|歌曲|歌单|曲子|歌|曲)$", "", d)
        m = re.search(r"(?:听|放|播放|播)(?:的)?$", d)
        if m and len(d[:m.start()]) >= 2:   # 「好听」的「听」不是动词，后缀前要留够字
            d = d[:m.start()]
        d = re.sub(r"的+$", "", d).strip()
        if d == before:
            break
    return d


def _match_genre(text):
    for canon, aliases in GENRE_RULES:
        for a in aliases:
            if a in text:
                return canon
    return None


def _match_scene(text):
    for triggers, query, label in SCENE_RULES:
        for t in triggers:
            if t in text:
                return query, label
    return None


def parse_play_command(text):
    """解析语义点歌指令。

    输入是（尽量）规范化后的中文短句，例如：
      「放点早晨的音乐」「能不能播放点爵士乐」「播放适合早上的音乐」「来点睡觉听的歌」
    返回 {"query": 搜索词, "label": 显示词}；不是「带描述的放音乐」就返回 None
    （纯「放音乐 / 播放音乐 / 来首歌」返回 None，交回原来的普通播放逻辑）。
    """
    s = _prep(text)
    if not s:
        return None
    s = _strip_leads(s)
    m = _PLAY_VERB_RE.match(s)
    if not m:
        return None
    rest = s[m.end():]
    rest = _QUANT_RE.sub("", rest, count=1)
    rest = _TAIL_RE.sub("", rest)
    if not rest:
        return None
    # 1) 曲风 / 语言词：直接就是搜索词（「爵士乐」「轻音乐」不能被当「的音乐」删掉）
    genre = _match_genre(rest)
    if genre:
        return {"query": genre, "label": genre}
    has_music_word = any(w in rest for w in ("音乐", "歌", "曲"))
    d = _clean_wrap(rest)
    if not d:
        return None
    # 2) 场景 / 心情词
    scene = _match_scene(d)
    if scene and (has_music_word or rest.endswith("的")):
        return {"query": scene[0], "label": scene[1]}
    # 3) 其它描述（歌手名、具体氛围…）：必须带「音乐 / 歌 / 曲」才算点歌指令，
    #    免得把「来点水」「放轻松」「来杯咖啡」这类日常话当成点歌。
    if not has_music_word:
        return None
    if d in _GENERIC_DESC or len(d) > 16:
        return None
    return {"query": d, "label": d}


# ------------------------------------------------------------------ 歌单搜索（网易云）
def _playlist_score(item, query, index=0):
    """给一张歌单打分：越像「这个频道的正牌歌单」越高分。

    参考：搜索排序、标题是否含关键词、是否官方歌单、播放量、曲目数、标题里的垃圾词。
    """
    name = str(item.get("name") or "")
    low = name.lower()
    q = str(query or "")
    score = float(max(0, 12 - 2 * int(index)))
    if q and q in name:
        score += 40.0
        if name.startswith(q):
            score += 8.0
    creator = str(item.get("creator") or "")
    if creator in ("云音乐官方歌单",) or "官方" in creator:
        score += 25.0
    elif "云音乐" in creator:
        score += 8.0
    try:
        plays = int(item.get("play_count") or 0)
    except Exception:
        plays = 0
    if plays > 0:
        score += min(70.0, math.log10(plays) * 8.0)
    try:
        cnt = int(item.get("track_count") or 0)
    except Exception:
        cnt = 0
    if 0 < cnt < 3:
        score -= 60.0
    elif cnt >= 20:
        score += 6.0
    if any(b in low for b in ("dj", "串烧", "翻唱", "伴奏", "广场舞", "铃声", "加速版", "慢速版",
                               "鬼畜", "恶搞", "0.8x", "胎教", "夜店")):
        score -= 30.0
    if q and "儿歌" not in q and ("儿歌" in low or "宝宝" in low or "胎教" in low):
        score -= 40.0
    return score


def _netease_search_playlists(query, limit=12, timeout=5.0):
    """网易云公开搜索接口搜歌单（type=1000），返回归一化后的候选列表。

    两个公开端点互为备份（主端点偶尔会返回空 result，例如触发风控时）：
      - https://music.163.com/api/search/get/web
      - https://music.163.com/api/cloudsearch/pc
    """
    params = {"s": str(query), "type": 1000, "limit": int(limit), "offset": 0}
    qs = urllib.parse.urlencode(params)
    last_err = None
    for host in ("https://music.163.com/api/search/get/web",
                 "https://music.163.com/api/cloudsearch/pc"):
        try:
            req = urllib.request.Request(host + "?" + qs, headers={
                "User-Agent": _UA, "Referer": "https://music.163.com/", "Accept": "application/json",
            })
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                data = json.loads(resp.read(1_000_000).decode("utf-8", "replace"))
        except Exception as e:
            last_err = e
            continue
        result = data.get("result") or {}
        out = []
        for p in result.get("playlists") or []:
            try:
                pid = str(p.get("id") or "").strip()
                if not pid:
                    continue
                out.append({
                    "id": pid,
                    "name": str(p.get("name") or "").strip(),
                    "play_count": int(p.get("playCount") or 0),
                    "track_count": int(p.get("trackCount") or 0),
                    "creator": str((p.get("creator") or {}).get("nickname") or ""),
                })
            except Exception:
                continue
        if out:
            return out
    if last_err is not None:
        raise last_err
    return []


def pick_best_playlist(items, query):
    """从候选歌单里挑最合适的一张；没有可用候选返回 None。"""
    best, best_score = None, None
    for i, item in enumerate(items or []):
        if not item or not item.get("id") or not item.get("name"):
            continue
        sc = _playlist_score(item, query, i)
        if best_score is None or sc > best_score:
            best, best_score = item, sc
    return best


def find_playlist(app, query, timeout=5.0, attempts=2):
    """按关键词找频道歌单，返回 {id,name,play_count,track_count,creator} 或 None。

    搜不到时会短暂等待后重试一次（网易云偶发空结果）。
    """
    if app not in SUPPORTED_APPS:
        return None
    for i in range(max(1, int(attempts))):
        try:
            items = _netease_search_playlists(query, timeout=timeout)
        except Exception:
            items = []
        best = pick_best_playlist(items, query) if items else None
        if best:
            return best
        if i + 1 < int(attempts):
            time.sleep(0.5)
    return None


# ------------------------------------------------------------------ 频道播放协议
def channel_uri(app, playlist):
    """生成「切到该歌单并播放」的 URI。

    网易云 PC 版认官方 orpheus:// 协议（注册表 --webcmd="%1"）：
      orpheus://base64({"type":"playlist","id":"<歌单id>","cmd":"play"})
    社区实测 type 支持 song / playlist / program，cmd 只有 play 可用。
    """
    if app not in SUPPORTED_APPS:
        return None
    pid = str((playlist or {}).get("id") or "").strip()
    if not pid:
        return None
    payload = {"type": "playlist", "id": pid, "cmd": "play"}
    raw = json.dumps(payload, separators=(",", ":"), ensure_ascii=True).encode("utf-8")
    return "orpheus://" + base64.b64encode(raw).decode("ascii")


def short_title(name):
    """把歌单名压成适合念出来 / 显示的短标题。"""
    s = str(name or "").strip()
    if not s:
        return ""
    s = re.split(r"[|｜]", s)[0].strip()
    s = s.strip("「」『』【】()（） ")
    if len(s) > 16:
        s = s[:15].rstrip() + "…"
    return s or str(name).strip()[:16]


if __name__ == "__main__":
    import sys
    for t in sys.argv[1:] or ["放点早晨的音乐", "能不能播放点爵士乐"]:
        print(t, "->", parse_play_command(t))
