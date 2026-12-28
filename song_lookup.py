# -*- coding: utf-8 -*-
"""阿蜥「当前播放歌曲」资料查询。

流程：
1. 只读取当前/最近播放器窗口标题（如「鲜花 - 回春丹乐队」），不抢占焦点、不改播放状态；
2. 联网查 QQ 音乐与网易云音乐的公开元数据：歌手/乐队、作词作曲、专辑、发行日期；
3. 合并成最多两句的中文回答（歌手、谁写的、乐队、年代、发行时间）。

全部为只读查询；失败时如实说明查不到，不编造资料。
"""
import ctypes
import datetime as _dt
import html
import json
import re
import time
import urllib.parse
import urllib.request
from ctypes import wintypes
from pathlib import Path

import web_lookup

LOG_PATH = Path(__file__).with_name("song_lookup.log")
_LOG_LOCK = __import__("threading").Lock()
UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/120.0 Safari/537.36")
CST = _dt.timezone(_dt.timedelta(hours=8))

_APP_NAMES = ("qq音乐", "qq音樂", "网易云音乐", "網易雲音樂", "酷狗音乐", "酷狗音樂",
              "汽水音乐", "汽水音樂", "spotify", "apple music", "foobar2000")
_BAD_TITLE_WORDS = ("qq音乐", "qq音樂", "网易云音乐", "網易雲音樂", "酷狗音乐", "酷狗音樂",
                    "汽水音乐", "汽水音樂", "spotify", "apple music", "foobar2000",
                    "歌词", "歌詞", "搜索", "登录", "登入", "设置", "設置", "更新", "下载", "下載")


def _log(event, **fields):
    try:
        line = time.strftime("[%Y-%m-%d %H:%M:%S] ") + event + " " + \
               " ".join("%s=%r" % (k, v) for k, v in fields.items()) + "\n"
        with _LOG_LOCK:
            with open(LOG_PATH, "a", encoding="utf-8") as fh:
                fh.write(line)
                if fh.tell() > 256 * 1024:
                    fh.seek(0)
                    data = fh.read()
                    fh.seek(0)
                    fh.truncate()
                    fh.write(data[-128 * 1024:])
    except Exception:
        pass


# ---------------- 文本归一化 ----------------
def _clean(value):
    text = html.unescape(str(value or ""))
    text = re.sub(r"<[^>]+>", "", text)
    return re.sub(r"\s+", " ", text).strip()


def _norm_name(value):
    text = _clean(value).lower()
    return re.sub(r"[\s\-–—_·•,，.。'\"“”‘’()（）\[\]【】]", "", text)


def _base_title(value):
    text = _clean(value)
    text = re.sub(r"[\(\[（【].*?[\)\]）】]", "", text)
    text = re.sub(r"\s*[-–—]\s*(?:live|现场|現場|演唱会|演唱會|伴奏|remix|dj|版).*$",
                  "", text, flags=re.I)
    return text.strip()


def _is_variant(*values):
    text = " ".join(str(v or "") for v in values)
    return bool(re.search(
        r"(?:\blive\b|现场|現場|演唱会|演唱會|音乐节|音樂節|伴奏|纯音乐|純音樂|"
        r"remix|\bdj\b|翻唱|\bcover\b|第.{0,3}期|乐队的夏天|樂隊的夏天)",
        text, flags=re.I))


def _split_names(value):
    out = []
    for part in re.split(r"[/、,，&＆]", _clean(value)):
        name = part.strip()
        if name and name not in out:
            out.append(name)
    return out


# ---------------- 当前播放器窗口标题 ----------------
def _window_titles_for_player(player):
    """只读枚举指定播放器进程的顶层窗口标题，不激活窗口。"""
    try:
        import voice_actions as va
    except Exception:
        return []
    procs = getattr(va, "_PLAYER_PROCS", {}).get(player, ())
    if not procs:
        return []
    try:
        pids = set(va._proc_pids(procs))
    except Exception:
        pids = set()
    if not pids:
        return []
    user32 = ctypes.windll.user32
    enum_proc = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    found = []

    @enum_proc
    def _cb(hwnd, _lparam):
        try:
            pid = wintypes.DWORD()
            user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
            if pid.value not in pids:
                return True
            length = user32.GetWindowTextLengthW(hwnd)
            if length <= 0:
                return True
            buf = ctypes.create_unicode_buffer(length + 1)
            user32.GetWindowTextW(hwnd, buf, length + 1)
            title = buf.value.strip()
            if title:
                found.append((title, bool(user32.IsWindowVisible(hwnd)), int(hwnd)))
        except Exception:
            pass
        return True

    try:
        user32.EnumWindows(_cb, 0)
    except Exception:
        pass
    return found


def _parse_window_title(title, player=""):
    """把「歌名 - 歌手」窗口标题解析成 {song, artist}；不像歌曲标题时返回 None。"""
    text = re.sub(r"\s+", " ", str(title or "")).strip()
    if not text:
        return None
    low = text.lower()
    if any(b in low for b in _BAD_TITLE_WORDS):
        return None
    if _norm_name(text) in {_norm_name(name) for name in _APP_NAMES}:
        return None
    parts = re.split(r"\s+[-–—]\s+", text)
    if len(parts) < 2:
        m = re.match(r"^(.+?)\s*[-–—]\s*(.+)$", text)
        if not m:
            return None
        parts = [m.group(1), m.group(2)]
    song = parts[0].strip(" -–—")
    artist = parts[1].strip(" -–—")
    if not song or not artist:
        return None
    if len(song) > 60 or len(artist) > 60:
        return None
    if any(b in song.lower() for b in _BAD_TITLE_WORDS):
        return None
    return {"song": song, "artist": artist, "player": player or ""}


def _best_from_titles(entries, player=""):
    scored = []
    for title, visible, _hwnd in sorted(entries or (), key=lambda x: x[1], reverse=True):
        parsed = _parse_window_title(title, player)
        if not parsed:
            continue
        score = (1 if " - " in title or " – " in title or " — " in title else 0,
                 1 if visible else 0, len(parsed["song"]) + len(parsed["artist"]))
        scored.append((score, parsed))
    if not scored:
        return None
    scored.sort(key=lambda item: item[0], reverse=True)
    return scored[0][1]


def current_song():
    """读取当前正在/最近一次播放的歌曲：{title, artist, player}；找不到返回 None。"""
    try:
        import voice_actions as va
    except Exception:
        return None
    candidates = []

    def _add(player):
        if not player:
            return
        p = str(player).strip()
        if p and p not in candidates:
            candidates.append(p)

    try:
        _add(va._detect_audible_player())
    except Exception:
        pass
    try:
        _add(va._foreground_player())
    except Exception:
        pass
    try:
        _add(va._get_active_player(None))
    except Exception:
        pass
    try:
        _add(va._detect_favorite_player())
    except Exception:
        pass
    for player in list(getattr(va, "_PLAYER_PROCS", {}).keys()):
        _add(player)

    for player in candidates:
        info = _best_from_titles(_window_titles_for_player(player), player)
        if info:
            _log("now_playing", song=info["song"], artist=info["artist"], player=player)
            return {"title": info["song"], "artist": info["artist"], "player": player}
    return None


# ---------------- 联网检索 ----------------
def _fetch(url, params=None, headers=None, timeout=6.0):
    if params:
        sep = "&" if "?" in url else "?"
        url = url + sep + urllib.parse.urlencode(params)
    req_headers = {"User-Agent": UA, "Accept": "application/json,text/plain,*/*"}
    if headers:
        req_headers.update(headers)
    req = urllib.request.Request(url, headers=req_headers)
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return resp.read(2_000_000)


def _fetch_json(url, params=None, headers=None, timeout=6.0):
    raw = _fetch(url, params=params, headers=headers, timeout=timeout)
    for encoding in ("utf-8-sig", "utf-8", "gb18030"):
        try:
            return json.loads(raw.decode(encoding))
        except Exception:
            continue
    raise ValueError("invalid json")


def _artist_matches(want_artist, artists):
    wa = _norm_name(want_artist)
    if not wa:
        return True
    arts = [_norm_name(a) for a in (artists or []) if _norm_name(a)]
    return any(wa == a or wa in a or a in wa for a in arts)


def _score_candidate(name, artists, album, want_title, want_artist):
    ctitle = _norm_name(name)
    wt = _norm_name(want_title)
    if not ctitle or not wt:
        return -99
    cbase = _norm_name(_base_title(name))
    wbase = _norm_name(_base_title(want_title))
    if ctitle == wt:
        score = 6
    elif cbase and wbase and cbase == wbase:
        score = 4
    elif (cbase and wbase and (cbase in wbase or wbase in cbase)) or wt in ctitle or ctitle in wt:
        score = 2
    else:
        return -99
    arts = [_norm_name(a) for a in (artists or []) if _norm_name(a)]
    wa = _norm_name(want_artist)
    if wa:
        # 播放器标题已给出歌手/乐队：同名翻唱、钢琴版一律剔除；否则周杰伦原版会被
        # 平台没有版权时搜出来的翻唱顶掉，导致生日/词曲全错。
        if not _artist_matches(want_artist, artists):
            return -99
        if any(a == wa for a in arts):
            score += 5
        else:
            score += 3
    if _is_variant(name, album):
        score -= 4
    elif _norm_name(album) in {wt, wbase}:
        score += 2
    return score


def _parse_credits(lyric):
    """从歌词头部提取作词/作曲（兼容「作词 : X」「词 Lyricist：X」「曲 Composer：X」）。"""
    lyricist, composer = [], []
    for raw in str(lyric or "").splitlines()[:40]:
        line = raw.strip()
        if not line:
            continue
        line = re.sub(r"^\[\d{1,3}:\d{1,2}(?:[.:]\d{1,3})?\]\s*", "", line).strip()
        m = re.match(r"^(作词|作詞|填词|填詞|词|詞)(?:\s*[A-Za-z][A-Za-z/&.\- ]*)?\s*[:：]\s*(.*)$", line)
        role = "词"
        if not m:
            m = re.match(r"^(作曲|曲)(?:\s*[A-Za-z][A-Za-z/&.\- ]*)?\s*[:：]\s*(.*)$", line)
            role = "曲"
        if not m:
            m = re.match(r"^(lyricist|lyrics|composer)\s*[:：]\s*(.*)$", line, re.I)
            role = (m.group(1) or "").lower() if m else ""
        if not m:
            continue
        value = _clean(m.group(2))
        value = re.sub(r"\s*[\(（].*?[\)）]\s*$", "", value).strip()
        # 「刘嘉星 Jiaxing Liu」只保留中文名，避免把英文注音念出来
        cn = re.match(r"^([\u4e00-\u9fff·]{2,12})(?:\s+[A-Za-z].*)?$", value)
        if cn:
            value = cn.group(1)
        if not value or value in ("未知", "暂无", "暫無", "無", "无", "-", "—", "/"):
            continue
        target = lyricist if role in ("作词", "作詞", "填词", "填詞", "词", "詞", "词", "lyricist", "lyrics") else composer
        for name in _split_names(value):
            if name and name not in target:
                target.append(name)
    return {"lyricist": lyricist[:3], "composer": composer[:3]}


def _web_credits(song, artist):
    """歌词里没有署名时，用搜索摘要里的「由 X 作词、作曲 / 作词：X」补充。"""
    lyricist, composer = [], []
    try:
        import daily_lookup
        hits = web_lookup.search(daily_lookup.fetch, f"{song} {artist} 作词 作曲", "zh_CN")
    except Exception:
        return {"lyricist": [], "composer": []}
    for hit in hits[:5]:
        text = _clean(getattr(hit, "title", "") + " " + getattr(hit, "snippet", ""))
        if song and song not in text and (not artist or artist not in text):
            continue
        m = re.search(r"(?:由|词曲作者[：:]?\s*|词曲[：:]?\s*)([\u4e00-\u9fff·]{2,12})\s*(?:作词|作詞)"
                      r"(?:\s*[、，,和/]\s*作曲)?", text)
        if m:
            name = m.group(1)
            if name not in lyricist:
                lyricist.append(name)
            if ("作曲" in text[:m.end() + 8] or "由" in text[max(0, m.start() - 1):m.start() + 10]) and name not in composer:
                composer.append(name)
        for key, target in (("作词", lyricist), ("作詞", lyricist), ("作曲", composer)):
            mm = re.search(key + r"\s*[：:]\s*([\u4e00-\u9fff·]{2,12})", text)
            if mm and mm.group(1) not in target:
                target.append(mm.group(1))
    return {"lyricist": lyricist[:3], "composer": composer[:3]}


def _netease_search(song, artist):
    query = f"{song} {artist}".strip()
    data = _fetch_json("https://music.163.com/api/search/get/web",
                       {"s": query, "type": 1, "limit": 8, "offset": 0},
                       headers={"Referer": "https://music.163.com/"})
    out = []
    for item in (data.get("result") or {}).get("songs") or []:
        name = _clean(item.get("name"))
        artists = [_clean(a.get("name")) for a in (item.get("artists") or []) if a.get("name")]
        album = _clean((item.get("album") or {}).get("name"))
        score = _score_candidate(name, artists, album, song, artist)
        if score > 0:
            out.append({"id": item.get("id"), "name": name, "artists": artists,
                        "album": album, "score": score})
    out.sort(key=lambda c: c["score"], reverse=True)
    return out


def _netease_detail(song_id):
    data = _fetch_json("https://music.163.com/api/song/detail/",
                       {"id": song_id, "ids": "[%s]" % song_id},
                       headers={"Referer": "https://music.163.com/"})
    songs = data.get("songs") or []
    return songs[0] if songs else None


def _netease_lyric(song_id):
    data = _fetch_json("https://music.163.com/api/song/lyric",
                       {"id": song_id, "lv": 1, "kv": 1, "tv": -1},
                       headers={"Referer": "https://music.163.com/"})
    return (data.get("lrc") or {}).get("lyric") or ""


def _qq_search(song, artist):
    query = f"{song} {artist}".strip()
    data = _fetch_json("https://c.y.qq.com/soso/fcgi-bin/client_search_cp",
                       {"w": query, "format": "json", "p": 1, "n": 6, "cr": 1},
                       headers={"Referer": "https://y.qq.com/"})
    out = []
    songs = ((data.get("data") or {}).get("song") or {}).get("list") or []
    for item in songs:
        name = _clean(item.get("songname"))
        artists = [_clean(a.get("name")) for a in (item.get("singer") or []) if a.get("name")]
        album = _clean(item.get("albumname"))
        score = _score_candidate(name, artists, album, song, artist)
        if score > 0:
            out.append({"mid": item.get("songmid"), "name": name, "artists": artists,
                        "album": album, "pubtime": item.get("pubtime") or 0, "score": score})
    out.sort(key=lambda c: (c["score"], -(c.get("pubtime") or 10**18)), reverse=True)
    return out


def _qq_lyric(songmid):
    if not songmid:
        return ""
    data = _fetch_json("https://c.y.qq.com/lyric/fcgi-bin/fcg_query_lyric_new.fcg",
                       {"songmid": songmid, "format": "json", "nobase64": 1, "g_tk": 5381},
                       headers={"Referer": "https://y.qq.com/portal/player.html"})
    return html.unescape(str(data.get("lyric") or ""))


def _pick_netease(cands):
    """取分最高的候选；同分时取发行最早的（通常是原版录音室版）。"""
    if not cands:
        return None
    top = cands[0]["score"]
    pool = [c for c in cands[:3] if c["score"] == top]
    best = None
    for cand in pool:
        detail = None
        try:
            detail = _netease_detail(cand["id"])
        except Exception:
            pass
        album = (detail or {}).get("album") or {}
        pub = album.get("publishTime") or 0
        artists = [_clean(a.get("name")) for a in ((detail or {}).get("artists") or []) if a.get("name")]
        item = dict(cand)
        item.update({
            "artists": artists or cand["artists"],
            "album": _clean(album.get("name")) or cand["album"],
            "pubtime": pub,
            "company": _clean(album.get("company")),
            "url": "https://music.163.com/song?id=%s" % cand["id"],
            "lyric": "",
        })
        try:
            item["lyric"] = _netease_lyric(cand["id"])
        except Exception:
            pass
        if best is None:
            best = item
            continue
        bpub, ipub = best.get("pubtime") or 0, item.get("pubtime") or 0
        if ipub and (not bpub or ipub < bpub):
            best = item
    return best


def _date_from_ts(ts):
    try:
        value = float(ts or 0)
        if value <= 0:
            return None
        sec = value / 1000.0 if value > 1e11 else value
        dt = _dt.datetime.fromtimestamp(sec, CST)
        return dt if 1900 <= dt.year <= 2100 else None
    except Exception:
        return None


def _format_date(dt):
    if not dt:
        return ""
    if dt.month == 1 and dt.day == 1:
        return "%d年" % dt.year
    if dt.day == 1:
        return "%d年%d月" % (dt.year, dt.month)
    return "%d年%d月%d日" % (dt.year, dt.month, dt.day)


def _era_text(year):
    if year < 2000:
        return "%02d年代" % ((year // 10 % 10) * 10)
    return "%d年代" % (year // 10 * 10)


def _display_artist(window_artist, detail_artists):
    wa = _clean(window_artist)
    arts = [_clean(a) for a in (detail_artists or []) if _clean(a)]
    if wa and arts:
        nwa = _norm_name(wa)
        for a in arts:
            na = _norm_name(a)
            if na and (na in nwa or nwa in na):
                # 保留窗口标题里的「乐队/乐团」等完整称谓
                return wa
    return "、".join(arts) or wa


def _fallback_web(song, artist):
    """QQ/网易接口都失败时，用公开搜索片段尽量补年份。"""
    year = None
    try:
        import daily_lookup
        hits = web_lookup.search(daily_lookup.fetch, f"{song} {artist} 歌曲 发行时间", "zh_CN")
    except Exception:
        hits = []
    for hit in hits[:4]:
        text = _clean(getattr(hit, "title", "") + " " + getattr(hit, "snippet", ""))
        if not year:
            m = re.search(r"((?:19|20)\d{2})\s*年", text)
            if m:
                y = int(m.group(1))
                if 1900 <= y <= _dt.datetime.now().year:
                    year = y
    return {"year": year, "hits": hits}


def lookup_song(song, artist=""):
    """联网查一首歌：返回 {title, artist, artists, album, release(None|dict), lyricist, composer, url, source}。"""
    title = _clean(song)
    window_artist = _clean(artist)
    if not title:
        return None
    qq_match = None
    ne_match = None
    try:
        qq_cands = _qq_search(title, window_artist)
        if qq_cands:
            qq_match = qq_cands[0]
    except Exception as exc:
        _log("qq_search_error", song=title, artist=window_artist, error=repr(exc))
    try:
        ne_cands = _netease_search(title, window_artist)
        ne_match = _pick_netease(ne_cands)
    except Exception as exc:
        _log("netease_error", song=title, artist=window_artist, error=repr(exc))

    if not qq_match and not ne_match:
        fb = _fallback_web(title, window_artist)
        info = {"title": title, "artist": window_artist, "artists": [window_artist] if window_artist else [],
                "album": "", "release": None, "lyricist": [], "composer": [],
                "url": "", "source": "web"}
        if fb.get("year"):
            info["release"] = {"year": fb["year"], "month": 0, "day": 0}
        _log("lookup_fallback", song=title, artist=window_artist, year=fb.get("year"))
        return info

    # 当前播放器是 QQ 音乐时，QQ 的歌手/专辑/发行时间/歌词头部通常最准且与原版一致；
    # 网易云只用来补 QQ 缺的字段（网易云常缺周杰伦等版权，搜到的全是翻唱）。
    primary, secondary = (qq_match, ne_match) if qq_match else (ne_match, None)
    artists = []
    album = ""
    if primary:
        artists = primary.get("artists") or []
        album = primary.get("album") or ""
    if secondary:
        if not artists:
            artists = secondary.get("artists") or []
        if not album:
            album = secondary.get("album") or ""
    display_artist = _display_artist(window_artist, artists) or window_artist

    release_dt = None
    if qq_match:
        release_dt = _date_from_ts(qq_match.get("pubtime"))
    if not release_dt and ne_match:
        release_dt = _date_from_ts(ne_match.get("pubtime"))
    release = None
    if release_dt:
        release = {"year": release_dt.year, "month": release_dt.month, "day": release_dt.day}

    # 词曲作者：QQ 歌词头部通常最干净，优先；没有再回退网易歌词
    credits = {"lyricist": [], "composer": []}
    if qq_match and qq_match.get("mid"):
        try:
            credits = _parse_credits(_qq_lyric(qq_match["mid"]))
        except Exception as exc:
            _log("qq_lyric_error", song=title, error=repr(exc))
    if not credits["lyricist"] and not credits["composer"] and ne_match and ne_match.get("lyric"):
        try:
            credits = _parse_credits(ne_match.get("lyric"))
        except Exception:
            pass
    if not credits["lyricist"] and not credits["composer"]:
        try:
            credits = _web_credits(title, window_artist)
        except Exception:
            pass

    url = ""
    if qq_match and qq_match.get("mid"):
        url = "https://y.qq.com/n/ryqq/songDetail/%s" % qq_match["mid"]
    if not url and ne_match:
        url = ne_match.get("url") or ""
    source = []
    if qq_match:
        source.append("QQ音乐")
    if ne_match:
        source.append("网易云音乐")
    info = {
        "title": title,
        "artist": display_artist,
        "artists": artists,
        "album": album,
        "release": release,
        "lyricist": credits.get("lyricist") or [],
        "composer": credits.get("composer") or [],
        "url": url,
        "source": " / ".join(source),
    }
    _log("lookup_ok", song=info["title"], artist=info["artist"], album=album,
         release=release, lyricist=info["lyricist"], composer=info["composer"],
         source=info["source"])
    return info


# ---------------- 意图识别与回答 ----------------
_SONG_REF = re.compile(
    r"(?:这|這|那|当前|當前|现在|現在|正在|刚才|剛才).{0,5}(?:首|个|個)?(?:歌|曲)|"
    r"(?:这首|這首|这歌|這歌|这曲|這曲|放的歌|播的歌|播放的)")
_SONG_ASK = re.compile(
    r"谁唱|誰唱|谁写|誰寫|谁作|誰作|作词|作詞|作曲|哪个乐队|哪個樂隊|哪个乐团|哪個樂團|"
    r"什么乐队|什麼樂隊|什么乐团|什麼樂團|乐队唱|樂隊唱|乐团唱|樂團唱|年代|哪年|哪一年|"
    r"什么时候|什麼時候|幾時|几时|发行|發行|出片|资料|資料|介绍|介紹|原唱|歌手|歌名|"
    r"叫什么|叫什麼|名字")
_SONG_ASK_STRONG = re.compile(
    r"歌名|歌曲|原唱|作词|作詞|作曲|乐队唱|樂隊唱|乐团唱|樂團唱|出片|发行时间|發行時間|"
    r"谁的歌|誰的歌|谁的歌|谁唱的|誰唱的|谁写的|誰寫的")
_EN_REF = re.compile(r"\b(this|that|the current|current)\s+song\b|\bthis track\b", re.I)
_EN_ASK = re.compile(r"\b(who sings|who wrote|who is the singer|which band|what band|"
                     r"what year|what era|when (?:was|did).*release|released|song info)\b", re.I)


def is_song_query(text):
    s = _clean(text)
    if not s:
        return False
    if _SONG_REF.search(s) and _SONG_ASK.search(s):
        return True
    if _SONG_ASK.search(s) and _SONG_ASK_STRONG.search(s):
        return True
    # 追问式短句：上一轮刚聊过歌曲时，用户可能只说「谁写的？」「什么时候出的片？」
    if re.fullmatch(r"(?:那|那首|这首|這首|这歌|這歌)?(?:是)?(?:谁唱的|誰唱的|谁写的|誰寫的|"
                    r"谁作词|誰作詞|谁作曲|誰作曲|哪个乐队唱的|哪個樂隊唱的|哪个乐团唱的|"
                    r"哪個樂團唱的|什么年代的|什麼年代的|什么时候出的(?:片)?|什麼時候出的(?:片)?|"
                    r"哪年出的|哪一年出的|谁的歌|誰的歌)[?？。！!.…\s]*", s):
        return True
    if re.search(r"出片|(?:歌|曲|专辑|專輯).{0,6}(?:什么时候|什麼時候|哪年|哪一年|什么年代|什麼年代|几几年|幾幾年)|"
                 r"(?:什么时候|什麼時候|哪年|哪一年|什么年代|什麼年代|几几年|幾幾年).{0,6}(?:歌|曲|专辑|專輯)", s):
        return True
    if _EN_REF.search(s) and _EN_ASK.search(s):
        return True
    if re.search(r"^(?:please\s+)?(?:who sings|who wrote|which band sings|what year is)\b.*\b(?:song|track)\b", s, re.I):
        return True
    return False


def _join_names(names):
    return "、".join([n for n in names if n])


def format_answer(info, language="zh"):
    title = info.get("title") or ""
    artist = info.get("artist") or _join_names(info.get("artists") or [])
    lyricist = info.get("lyricist") or []
    composer = info.get("composer") or []
    release = info.get("release") or None
    looked_up = bool(info.get("looked_up", True))

    if language == "en":
        s1 = "This is \"%s\" by %s." % (title, artist or "an unknown artist")
        bits = []
        if lyricist or composer:
            if lyricist and composer and set(lyricist) == set(composer):
                bits.append("written by %s" % _join_names(lyricist))
            else:
                if lyricist:
                    bits.append("lyrics by %s" % _join_names(lyricist))
                if composer:
                    bits.append("music by %s" % _join_names(composer))
        elif looked_up:
            bits.append("songwriter credits were not found")
        if release:
            dt = _dt.date(release.get("year", 1900), release.get("month") or 1, release.get("day") or 1)
            ds = _format_date(dt)
            bits.append("released %s, a %s song" % (ds, _era_text(release["year"]).replace("年代", "s")))
        elif looked_up:
            bits.append("release date was not found")
        return s1 + (" It was " + ", ".join(bits) + "." if bits else "")

    song_label = "《%s》" % title if title else "这首歌"
    if artist:
        first = "这首%s是%s唱的。" % (song_label, artist)
    else:
        first = "这首是%s。" % song_label

    clauses = []
    if lyricist or composer:
        if lyricist and composer and set(lyricist) == set(composer):
            clauses.append("由%s作词作曲" % _join_names(lyricist))
        else:
            if lyricist:
                clauses.append("由%s作词" % _join_names(lyricist))
            if composer:
                clauses.append("由%s作曲" % _join_names(composer))
    elif looked_up:
        clauses.append("词曲作者没查到")
    if release:
        dt = _dt.date(release.get("year", 1900), release.get("month") or 1, release.get("day") or 1)
        ds = _format_date(dt)
        clauses.append("在%s发行，是%s的歌" % (ds, _era_text(release["year"])))
    elif looked_up:
        clauses.append("发行时间没查到")
    if clauses:
        second = "，".join(clauses) + "。"
    else:
        second = "它的详细资料暂时没查到。"
    return first + second


def _source_hit(info):
    release = info.get("release") or {}
    summary = format_answer(dict(info, looked_up=False), "zh")
    title = "《%s》- %s%s" % (info.get("title") or "", info.get("artist") or "",
                              "（%s）" % info.get("source") if info.get("source") else "")
    return web_lookup.Hit(title=title, snippet=summary, url=info.get("url") or "")


def reply(text, settings=None, language="zh", locale="zh_CN"):
    """如果是在问当前歌曲资料，返回最多两句回答；否则返回 None 交给其它逻辑。"""
    if not is_song_query(text):
        return None
    settings = settings or {}
    if language not in ("zh", "en"):
        return None
    if settings.get("enabled") is False:
        return "網路查詢目前已關閉，可以在本地 AI 設定裡開啟。"
    _log("query", text=_clean(text))
    now = current_song()
    if not now:
        if language == "en":
            return "I can't tell which song is playing right now. Please start a song first."
        return "现在没认出正在播放哪首歌，先把歌放出来再问我吧。"
    info = lookup_song(now["title"], now["artist"])
    if not info:
        if language == "en":
            return "I couldn't look up this song right now."
        return "这首歌的资料我暂时没查到，等一下再问我吧。"
    info["looked_up"] = True
    info["player"] = now.get("player", "")
    clear = settings.get("sources_clear")
    if callable(clear):
        try:
            clear()
        except Exception:
            pass
    cb = settings.get("sources_callback")
    if callable(cb) and info.get("url"):
        try:
            cb([_source_hit(info)])
        except Exception:
            pass
    answer = format_answer(info, language)
    _log("answer", text=answer, sentences=len(re.findall(r"[。.!?！？]", answer)))
    return answer