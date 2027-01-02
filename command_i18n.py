# -*- coding: utf-8 -*-
"""多语言语音指令归一化：English / 日本語 / 한국어 指令 → voice_actions 的中文规范指令。

设计原则：
- 只做「文本 → 规范中文短句」的翻译，不新增任何执行面；真正执行仍走
  voice_actions 的白名单匹配（打开程序/网站、播放控制、关掉程序）。
- 未命中就返回 None，让这句话回到本地 AI 正常聊天。
- 新增语言只需在 LANG_PARSERS 里加一个解析函数，并在 MESSAGES/DISPLAY 里补词条。
"""
import re

DENY = "__DENY__"

# ------------------------------------------------------------------ 文案（回覆/提示）
# 支持 zh / en / ja / ko；没有对应语种时回退 en。
MESSAGES = {
    "deny": {"zh": "这个操作我不能直接执行哦", "en": "I can't do that one.",
             "ja": "それは実行できません。", "ko": "그건 할 수 없어요."},
    "closed": {"zh": "已关掉{name}", "en": "Closed {name}",
               "ja": "{name}を閉じました", "ko": "{name}을(를) 닫았어요"},
    "m_stop": {"zh": "音乐已关掉", "en": "Music stopped",
               "ja": "音楽を止めました", "ko": "음악을 정지했어요"},
    "m_next": {"zh": "切下一首", "en": "Next track",
               "ja": "次の曲にします", "ko": "다음 곡으로 넘어갑니다"},
    "m_prev": {"zh": "回到上一首", "en": "Previous track",
               "ja": "前の曲に戻ります", "ko": "이전 곡으로 돌아갑니다"},
    "m_pause": {"zh": "暂停音乐", "en": "Music paused",
                "ja": "一時停止しました", "ko": "일시정지했어요"},
    "m_playing": {"zh": "正在播放音乐", "en": "Playing music",
                  "ja": "音楽を再生します", "ko": "음악을 재생할게요"},
    "music_launched": {"zh": "已打开{name}，正在播放", "en": "Opened {name} — playing now",
                       "ja": "{name}を開いて再生します", "ko": "{name}을(를) 열고 재생할게요"},
    "m_channel_playing": {"zh": "正在播放「{name}」", "en": "Playing “{name}”",
                          "ja": "「{name}」を再生します", "ko": "{name}을(를) 재생할게요"},
    "m_channel_dry": {"zh": "会打开{app}并播放「{channel}」歌单",
                      "en": "Would open {app} and play a “{channel}” playlist",
                      "ja": "{app}を開いて「{channel}」のプレイリストを再生します",
                      "ko": "{app}을(를) 열고 {channel} 플레이리스트를 재생할게요"},
    "volume_up": {"zh": "音量已调大（{level}%）", "en": "Volume up ({level}%)",
                  "ja": "音量を上げました（{level}%）", "ko": "볼륨을 올렸어요 ({level}%)"},
    "volume_down": {"zh": "音量已调小（{level}%）", "en": "Volume down ({level}%)",
                    "ja": "音量を下げました（{level}%）", "ko": "볼륨을 내렸어요 ({level}%)"},
    "volume_up_plain": {"zh": "音量已调大", "en": "Volume up",
                        "ja": "音量を上げました", "ko": "볼륨을 올렸어요"},
    "volume_down_plain": {"zh": "音量已调小", "en": "Volume down",
                          "ja": "音量を下げました", "ko": "볼륨을 내렸어요"},
    "volume_max": {"zh": "音量已经最大（100%）", "en": "Volume is already at maximum (100%)",
                   "ja": "音量はすでに最大です（100%）", "ko": "볼륨이 이미 최대예요 (100%)"},
    "volume_min": {"zh": "音量已经最小（0%）", "en": "Volume is already at minimum (0%)",
                   "ja": "音量はすでに最小です（0%）", "ko": "볼륨이 이미 최소예요 (0%)"},
    "volume_failed": {"zh": "调不了系统音量，请检查音频设备", "en": "Could not change the system volume. Check the audio device.",
                      "ja": "システム音量を変更できませんでした。", "ko": "시스템 볼륨을 바꾸지 못했어요."},
    "no_player": {"zh": "没找到音乐播放器，请说「播放QQ音乐/网易云/酷狗」点名一个",
                  "en": "No music player found. Try \"play QQ Music\" or \"play NetEase\".",
                  "ja": "音楽プレイヤーが見つかりません。", "ko": "음악 플레이어를 찾지 못했어요."},
    "opening": {"zh": "正在打开{label}", "en": "Opening {label}",
                "ja": "{label}を開いています", "ko": "{label}을(를) 여는 중"},
    "opened": {"zh": "已打开{name}", "en": "Opened {name}",
               "ja": "{name}を開きました", "ko": "{name}을(를) 열었어요"},
    "not_running": {"zh": "「{name}」没在运行", "en": "{name} is not running",
                    "ja": "{name}は起動していません", "ko": "{name}은(는) 실행 중이 아니에요"},
    "protected": {"zh": "「{name}」是关键程序，不能关",
                  "en": "{name} is a protected app and cannot be closed.",
                  "ja": "{name}は重要なプログラムなので閉じられません。",
                  "ko": "{name}은(는) 보호된 프로그램이라 닫을 수 없어요."},
    "app_not_found": {"zh": "没找到「{name}」，可以告诉我它的安装路径",
                      "en": "I could not find {name}. Tell me its install path?",
                      "ja": "{name}が見つかりませんでした。",
                      "ko": "{name}을(를) 찾지 못했어요."},
    "launch_failed": {"zh": "打开「{name}」失败：{err}", "en": "Failed to open {name}: {err}",
                      "ja": "{name}を開けませんでした：{err}", "ko": "{name}을(를) 열지 못했어요: {err}"},
    "typed": {"zh": "已在「{name}」输入好了", "en": "Typed into {name}"},
    "typed_sent": {"zh": "已在「{name}」输入并送出", "en": "Typed and sent in {name}"},
    "typed_not_sent": {"zh": "已在「{name}」输入好了，但窗口失去焦点，没送出",
                       "en": "Typed into {name}, but it lost focus before sending"},
    "type_typed_entered": {"zh": "已在「{name}」输入，并按了回车",
                           "en": "Typed into {name} and pressed Enter"},
    "type_typed_sent": {"zh": "已在「{name}」送出（{chars} 字）",
                        "en": "Sent in {name} ({chars} chars)"},
    "type_typed_sent_unverified": {"zh": "已在「{name}」按了发送键，但输入框里还有文字，可能没发出去，请检查这软件的发送快捷键设置",
                                   "en": "Pressed send in {name}, but text is still in the input box; please check the app's send shortcut"},
    "type_typed_not_sent": {"zh": "已在「{name}」输入好了，但窗口失去焦点，没有送出",
                            "en": "Typed into {name}, but the window lost focus before sending"},
    "type_unsupported_send": {"zh": "已在「{name}」输入文字，但这款软件不支持语音自动发送，请手动送出",
                              "en": "Typed into {name}, but voice auto-send is not supported for this app; please send manually"},
    "type_confirm_needed": {"zh": "已在「{name}」输入：{preview}…\n要送出请说「送出」，取消请说「取消」",
                            "en": "Typed in {name}: {preview}... Say \"send\" to send, or \"cancel\"."},
    "type_confirm_needed_hidden": {"zh": "已在「{name}」输入 {chars} 字。要送出请说「送出」，取消请说「取消」",
                                   "en": "Typed {chars} chars in {name}. Say \"send\" to send, or \"cancel\"."},
    "type_cancel_draft": {"zh": "已取消送出，文字还留在「{name}」输入框里",
                          "en": "Send cancelled; the text is still in {name}'s input box"},
    "type_too_long": {"zh": "内容太长了（{chars} 字），一次最多 5000 字，请分段输入",
                      "en": "Content is too long ({chars} chars); the limit is 5000 chars per command"},
    "type_disabled": {"zh": "语音接管打字已在设置里关闭", "en": "Voice desktop typing is disabled in settings"},
    "type_dry_run": {"zh": "演练模式：会在「{name}」输入 {chars} 字（不会真的送出）",
                     "en": "Dry run: would type {chars} chars into {name} without sending"},
    "type_needs_open": {"zh": "请先打开「{name}」并进入要输入或聊天的窗口，再叫我打字",
                        "en": "Open {name} and the target input/chat window first, then ask me again"},
    "type_launch_failed": {"zh": "「{name}」打不开，请确认程序路径",
                           "en": "Could not launch {name}; please check its path"},
    "type_window_ambiguous": {"zh": "「{name}」同时有好几个窗口，无法确定要打哪一个；请把目标窗口切到最前面再试",
                              "en": "{name} has multiple windows and the target is unclear; bring the right window to the front and try again"},
    "type_no_window": {"zh": "没找到「{name}」可以输入的主窗口", "en": "No typable main window found for {name}"},
    "type_elevated": {"zh": "「{name}」是以管理员权限运行的，阿蜥不是管理员，无法在它里面打字。请以管理员身份运行阿蜥，或改用普通权限窗口",
                      "en": "{name} is running as administrator while Axi is not; desktop typing is blocked by Windows. Run Axi as administrator or use a normal-privilege window."},
    "type_focus_failed": {"zh": "无法把「{name}」切到前台，所以没有打字",
                          "en": "Could not bring {name} to the foreground, so nothing was typed"},
    "type_focus_lost": {"zh": "「{name}」失去焦点，已停止打字以免打到别的窗口",
                        "en": "{name} lost focus; stopped typing to avoid typing into another window"},
    "type_input_not_found": {"zh": "找不到可输入的文字框；请先把光标点进要输入的地方再试（浏览器请先点网页里的输入框）",
                             "en": "No editable text field found; click into the input field first (for browsers, click the input box in the page)"},
    "type_input_secure": {"zh": "焦点在密码栏或安全栏，为安全起见不打字",
                          "en": "Focus is on a password/secure field; refusing to type for safety"},
    "type_input_readonly": {"zh": "这个输入框是只读的，无法输入",
                            "en": "The input field is read-only; cannot type"},
    "type_verify_failed": {"zh": "输入后读回的內容不符，已停止，没有送出",
                           "en": "Text read back after typing did not match; stopped without sending"},
    "type_verify_unavailable": {"zh": "已尝试输入，但无法读取控件确认结果，已停止，没有送出；请手动检查",
                                "en": "Attempted to type but could not read back the field to verify; stopped without sending. Please check manually."},
    "type_send_not_foreground": {"zh": "「{name}」现在不在前台，没有送出。请切回原窗口后再说「送出」，说「取消」可放弃",
                                 "en": "{name} is not in the foreground; nothing sent. Return to that window and say \"send\" again, or say \"cancel\"."},
    "type_send_content_missing": {"zh": "在「{name}」输入框里找不到刚才的文字，没有送出",
                                  "en": "Could not find the earlier text in {name}'s input box; nothing sent"},
    "type_cancelled": {"zh": "已取消操作", "en": "Cancelled"},
    "type_unavailable": {"zh": "自动打字目前只支持 Windows 桌面窗口", "en": "Desktop typing is only available on Windows"},
    "type_unavailable_platform": {"zh": "自动打字在这个系统上还没有经过验证（{backend} 后端），已停止",
                                  "en": "Desktop typing has not been verified on this platform ({backend}); stopped"},
    "type_failed": {"zh": "在「{name}」自动打字失败", "en": "Could not type into {name}"},
}

# 程序/网站名的英文（与其它语种）显示名；不在表里的原样返回。
DISPLAY = {
    "计算器": "Calculator", "记事本": "Notepad", "画图": "Paint",
    "任务管理器": "Task Manager", "设置": "Settings", "资源管理器": "File Explorer",
    "微信": "WeChat", "qq音乐": "QQ Music", "网易云音乐": "NetEase Cloud Music",
    "酷狗音乐": "Kugou Music", "汽水音乐": "Qishui Music", "飞书": "Feishu",
    "豆包": "Doubao", "workbuddy": "WorkBuddy", "chrome": "Chrome", "edge": "Microsoft Edge",
    "steam": "Steam", "photoshop": "Photoshop", "pr": "Premiere Pro", "ai": "Illustrator",
    "vscode": "VS Code", "blender": "Blender", "capcut": "CapCut", "剪映": "Jianying",
    "百度": "Baidu", "谷歌": "Google", "哔哩哔哩": "Bilibili", "b站": "Bilibili",
    "抖音": "Douyin", "微博": "Weibo", "知乎": "Zhihu", "淘宝": "Taobao",
    "京东": "JD.com", "github": "GitHub", "youtube": "YouTube", "网页": "web",
}
# 日语/韩语的显示名（只覆盖高频名词；缺的用英文名）
DISPLAY_JA = {
    "计算器": "電卓", "记事本": "メモ帳", "画图": "ペイント", "任务管理器": "タスクマネージャー",
    "设置": "設定", "资源管理器": "エクスプローラー", "微信": "WeChat", "飞书": "Feishu",
    "豆包": "Doubao", "网页": "ウェブ", "百度": "Baidu", "谷歌": "Google", "b站": "Bilibili",
    "抖音": "Douyin", "微博": "Weibo", "知乎": "Zhihu", "淘宝": "Taobao", "京东": "JD",
    "网易云音乐": "NetEase Cloud Music", "qq音乐": "QQ音楽", "酷狗音乐": "Kugou Music",
    "汽水音乐": "Qishui Music", "chrome": "Chrome", "edge": "Microsoft Edge", "steam": "Steam",
    "vscode": "VS Code",
}
DISPLAY_KO = {
    "计算器": "계산기", "记事本": "메모장", "画图": "그림판", "任务管理器": "작업 관리자",
    "设置": "설정", "资源管理器": "파일 탐색기", "微信": "위챗", "飞书": "Feishu",
    "豆包": "Doubao", "网页": "웹", "百度": "Baidu", "谷歌": "Google", "b站": "Bilibili",
    "抖音": "Douyin", "微博": "Weibo", "知乎": "Zhihu", "淘宝": "Taobao", "京东": "JD",
    "网易云音乐": "NetEase Cloud Music", "qq音乐": "QQ뮤직", "酷狗音乐": "Kugou Music",
    "汽水音乐": "Qishui Music", "chrome": "Chrome", "edge": "Microsoft Edge", "steam": "Steam",
    "vscode": "VS Code",
}
DISPLAY_BY_LANG = {"ja": DISPLAY_JA, "ko": DISPLAY_KO}


def _ko_particle(value):
    """韩文助词：按末字有无收音选 을/를（非韩文则默认 를）。"""
    s = str(value or "").strip()
    if not s:
        return "를"
    ch = s[-1]
    if 0xAC00 <= ord(ch) <= 0xD7A3:
        return "을" if (ord(ch) - 0xAC00) % 28 else "를"
    return "를"


def msg(lang, key, **kw):
    table = MESSAGES.get(key, {})
    text = table.get(lang) or table.get("en") or table.get("zh") or ""
    if lang == "ko" and "을(를)" in text and kw:
        text = text.replace("{name}을(를)", "{name}" + _ko_particle(kw.get("name")))
        text = text.replace("{label}을(를)", "{label}" + _ko_particle(kw.get("label")))
        text = text.replace("을(를)", _ko_particle(kw.get("name") or kw.get("label")))
    try:
        return text.format(**kw)
    except Exception:
        return text


def display_name(name, lang):
    if lang == "zh":
        return str(name)
    raw = str(name).strip()
    extra = DISPLAY_BY_LANG.get(lang, {})
    if raw in extra:
        return extra[raw]
    key = raw.lower()
    return DISPLAY.get(raw) or DISPLAY.get(key) or extra.get(key) or raw


# ------------------------------------------------------------------ 通用清洗
def _clean(text):
    t = str(text or "").replace("’", "'").replace("‘", "'")
    t = re.sub(r"[^\w\u3040-\u30ff\uac00-\ud7af\u1100-\u11ff\u3130-\u318f]+", " ", t.lower())
    return re.sub(r"\s+", " ", t).strip()


def _first_match(text, table):
    """按表顺序找目标词；返回 (规范中文名, 剩余文本)。"""
    for pat, zh in table:
        m = re.search(pat, text)
        if m:
            rest = (text[:m.start()] + " " + text[m.end():]).strip()
            return zh, rest
    return None, text


def _cjk_interrogative(text):
    return bool(re.search(r"什么|啥|吗|嗎|呢|怎么|怎麼|为什么|為什麼|意思|如何|谁|誰", text))


# ------------------------------------------------------------------ English
_EN_MUSIC_PLAYERS = [
    (r"netease\s+cloud\s+music|net\s*ease(\s+cloud\s+music)?|netease(\s+music)?|cloud\s*music|163\s*music", "网易云音乐"),
    (r"qq\s*music|q\s*music|qqmusic", "qq音乐"),
    (r"ku\s*gou(\s+music)?|kugou(\s+music)?", "酷狗音乐"),
    (r"qi\s*shui(\s+music)?|qishui(\s+music)?", "汽水音乐"),
]
# 普通目标（顺序＝优先；长词/特例在前）
_EN_TARGETS = [
    (r"task\s+manager", "任务管理器"),
    (r"file\s+explorer|windows\s+explorer|file\s+manager", "资源管理器"),
    (r"google\s+chrome|chrome", "chrome"),
    (r"microsoft\s+edge|ms\s*edge|edge\s+browser|edge", "edge"),
    (r"visual\s+studio\s+code|vs\s*code|vscode", "vscode"),
    (r"work\s*buddy", "workbuddy"),
    (r"photo\s*shop", "photoshop"),
    (r"premiere(\s+pro)?", "pr"),
    (r"illustrator", "ai"),
    (r"cap\s*cut|jian\s*ying", "capcut"),
    (r"calculator|calc", "计算器"),
    (r"note\s*pad|text\s+editor", "记事本"),
    (r"ms\s*paint|microsoft\s+paint|paint", "画图"),
    (r"system\s+settings|settings|setting", "设置"),
    (r"we\s*chat|weixin", "微信"),
    (r"feishu|lark", "飞书"),
    (r"doubao", "豆包"),
    (r"steam", "steam"),
    (r"blender", "blender"),
    (r"baidu", "百度"),
    (r"google", "谷歌"),
    (r"bilibili|bili\s*bili|b\s*studio", "b站"),
    (r"douyin|tiktok", "抖音"),
    (r"weibo", "微博"),
    (r"zhihu", "知乎"),
    (r"taobao", "淘宝"),
    (r"jing\s*dong|jd\b", "京东"),
    (r"github", "github"),
    (r"you\s*tube", "youtube"),
    (r"\bqq\b", "qq音乐"),
]
_EN_DENY = re.compile(
    r"\b(shut\s*down|shutdown|power\s+off|reboot|restart|format|wipe|delete|erase|"
    r"taskkill|kill|run\s+command|open\s+(the\s+)?(terminal|cmd|powershell|command\s+prompt))\b")
_EN_WEB = re.compile(r"^(the\s+)?(web\s*site|website|web\s*page|webpage|browser|internet|web|home\s*page|homepage)$")
_EN_LEAD = re.compile(r"^(?:(?:please|pls|hey|hi|ok|okay|yo)\s+)*(?:(?:axi|阿西|阿蜥)\s+)+(?:(?:please|pls)\s+)*|^(?:(?:please|pls|hey|hi|ok|okay|yo)\s+)+")
_EN_TAIL = re.compile(r"\s+(?:please|pls|for\s+me|now|thanks|thank\s+you)$")
_EN_STRIP_OBJ = re.compile(r"^(?:(?:the|a|an|my)\s+)+(?:(?:app|application|program|software)\s+)?")
_EN_STRIP_TAIL = re.compile(r"\s+(?:app|application|program|software)$")

_EN_OPEN = re.compile(r"^(open|launch|start|run|fire\s+up|turn\s+on|switch\s+on|bring\s+up)\b")
_EN_CLOSE = re.compile(r"^(close|quit|exit|terminate)\b")
_EN_TURNON_MUSIC = re.compile(
    r"^(?:turn\s+(?:the\s+)?(?:music|songs?|bgm)\s+(?:on|up)|turn\s+on\s+(?:the\s+)?(?:music|songs?|bgm))$")
# 明显不是程序的常见词：防止「open the door / open the file」被当成打开程序
_EN_NOT_APP = {"door", "window", "file", "folder", "box", "book", "bottle", "bag", "letter",
               "email", "mail", "fridge", "drawer", "cabinet", "curtain", "mouth", "eye", "eyes",
               "hand", "source", "sauce", "season", "meeting", "discussion", "topic"}
_EN_CLOSE_MUSIC = re.compile(
    r"^(?:close|quit|exit|turn\s+off|shut\s+off)\s+(?:the\s+)?(?:music|songs?|player|playback|playing)(?:\s+player)?\b")
_EN_PAUSE = re.compile(r"^(?:pause|freeze)\b")
_EN_STOP = re.compile(r"^(?:stop)\s+(?:the\s+)?(?:music|playing|playback|songs?)")
_EN_PLAY = re.compile(r"^(?:play|put\s+on)\b")
_EN_NEXT = re.compile(r"^(?:next(\s+(?:song|track|one|music))?|skip(\s+(?:this|the)\s+(?:song|track))?|skip\s+it)\b")
_EN_PREV = re.compile(r"^(?:previous(\s+(?:song|track|one))?|prev|last\s+(?:song|track)|go\s+back(\s+(?:a|one)\s+song)?)\b")
_EN_SITE_SUFFIX = re.compile(r"\s+(?:web\s*site|website|web\s*page|webpage|site|browser)\s*$")


def _en(text):
    t = _clean(text)
    if not re.search(r"[a-z]", t):
        return None
    if _EN_DENY.search(t):
        return DENY
    t = _EN_LEAD.sub("", t).strip()
    t = _EN_TAIL.sub("", t).strip()
    if not t:
        return None

    if _EN_CLOSE_MUSIC.match(t):
        return "关掉音乐"
    if _EN_TURNON_MUSIC.match(t):
        return "放音乐"
    if _EN_NEXT.match(t):
        return "下一首"
    if _EN_PREV.match(t):
        return "上一首"
    if _EN_PAUSE.match(t):
        return "暂停音乐"
    if _EN_STOP.match(t):
        return "停止音乐"

    if _EN_PLAY.match(t):
        rest = _EN_PLAY.sub("", t).strip()
        rest = _EN_TAIL.sub("", rest).strip()
        if _cjk_interrogative(rest):
            return None
        player, _ = _first_match(rest, _EN_MUSIC_PLAYERS)
        if player:
            return "播放" + player
        if not rest or re.search(r"\b(music|songs?|tunes?|something|anything|bgm)\b", rest):
            return "放音乐"
        return None

    if _EN_CLOSE.match(t):
        rest = _EN_CLOSE.sub("", t).strip()
        rest = _EN_STRIP_OBJ.sub("", rest).strip()
        rest = _EN_STRIP_TAIL.sub("", rest)
        rest = _EN_TAIL.sub("", rest).strip()
        if not rest or _cjk_interrogative(rest) or len(rest.split()) > 4:
            return None
        target, _ = _first_match(rest, _EN_MUSIC_PLAYERS + _EN_TARGETS)
        if not target:
            if len(rest.split()) > 2:
                return None
            target = _EN_STRIP_TAIL.sub("", rest).replace(" ", "")
            if not target or target in _EN_NOT_APP:
                return None
        return "关掉" + target

    if _EN_OPEN.match(t):
        rest = _EN_OPEN.sub("", t).strip()
        rest = _EN_STRIP_OBJ.sub("", rest).strip()
        rest = _EN_TAIL.sub("", rest).strip()
        if not rest or _cjk_interrogative(rest) or len(rest.split()) > 4:
            return None
        wants_site = bool(_EN_SITE_SUFFIX.search(rest))
        if wants_site:
            rest = _EN_SITE_SUFFIX.sub("", rest).strip()
        if _EN_WEB.match(rest):
            return "打开网页"
        if not rest:
            return "打开网页" if wants_site else None
        target, _ = _first_match(rest, _EN_MUSIC_PLAYERS + _EN_TARGETS)
        if target:
            # "open chrome browser" 这类：chrome/edge 本身就是浏览器程序，别再开网页
            if target in ("chrome", "edge"):
                wants_site = False
        else:
            if wants_site or len(rest.split()) > 2:
                return None
            target = _EN_STRIP_TAIL.sub("", rest).replace(" ", "")
            if not target or target in _EN_NOT_APP:
                return None
        if not target:
            return None
        return "打开" + target + ("网页" if wants_site else "")
    return None


# ------------------------------------------------------------------ 日本語
_JA_TARGETS = [
    (r"(?:ネットイース|網易雲|网易云|網易云)(?:クラウド)?(?:音楽|ミュージック)?", "网易云音乐"),
    (r"qq\s*音楽|qq\s*ミュージック|キュ[ー〜]キュー\s*音楽", "qq音乐"),
    (r"クーガウ|クゴウ|酷狗(?:音楽)?", "酷狗音乐"),
    (r"汽水(?:音楽)?|チーシュイ", "汽水音乐"),
    (r"タスクマネージャー?|タスク\s*マネージャー?|タスクマネージャ", "任务管理器"),
    (r"ファイルエクスプローラー?|エクスプローラー?|エクスプローラ", "资源管理器"),
    (r"グーグルクローム|クローム|chrome", "chrome"),
    (r"マイクロソフトエッジ|エッジ|edge", "edge"),
    (r"(?:visual\s*studio\s*code|vs\s*code|vscode|ブイエスコード)", "vscode"),
    (r"ワークバディ|workbuddy", "workbuddy"),
    (r"フォトショップ|フォトショ|photoshop", "photoshop"),
    (r"プレミアプロ|プレミア|premiere", "pr"),
    (r"イラストレーター|illustrator", "ai"),
    (r"キャップカット|キャップカット|capcut|剪映|ジェンイン", "capcut"),
    (r"電卓|関数電卓|計算機|計算", "计算器"),
    (r"メモ帳|ノートパッド|notepad", "记事本"),
    (r"ペイント|お絵かき|お絵描き|mspaint", "画图"),
    (r"設定|せってい|システム設定|settings", "设置"),
    (r"ウィーチャット|微信|wechat", "微信"),
    (r"フェイシュ|飛書|ラーク|feishu|lark", "飞书"),
    (r"ドウバオ|豆包|doubao", "豆包"),
    (r"スチーム|steam", "steam"),
    (r"ブレンダー|blender", "blender"),
    (r"バイドゥ|百度|baidu", "百度"),
    (r"グーグル|谷歌|google", "谷歌"),
    (r"ビリビリ|bilibili|ビーリビリ", "b站"),
    (r"ユーチューブ|youtube|ユーチュブ", "youtube"),
    (r"ギットハブ|github", "github"),
    (r"ティックトック|抖音|ドウイン|tiktok", "抖音"),
    (r"ウェイボー|微博|weibo", "微博"),
    (r"ジーフー|知乎|zhihu", "知乎"),
    (r"タオバオ|淘宝|taobao", "淘宝"),
    (r"ジンドン|京東|京东|jd", "京东"),
]
_JA_DENY = re.compile(r"シャットダウン|再起動|電源を?(切|消)|フォーマット|削除して|消去して|キルして|タスクを?終了|コマンドを?実行")
_JA_WEB = re.compile(r"^(?:ウェブサイト|ウェブ|サイト|ブラウザ|インターネット|ネット|ホームページ)$")
_JA_NOISE = re.compile(r"^(?:の|を|が|に|は|って|ってください|をください|ください|下さい|お願いします|おねがいします|して|して下さい|してね|よろしく|ね|よ)+$")
_JA_CLOSE_MUSIC = re.compile(r"(?:音楽|おんがく|曲|ミュージック|プレイヤー)を?(?:閉じて|閉じる|終了して|終了|切って|オフにして)")
_JA_STOP = re.compile(r"(?:音楽|再生|曲)を?(?:止めて|停止して|停止|止め|とめて)")
_JA_PAUSE = re.compile(r"一時停止|ポーズ|ストップ(?!.*音楽)")
_JA_NEXT = re.compile(r"次の(?:曲|歌|トラック)|次へ|スキップ")
_JA_PREV = re.compile(r"前の(?:曲|歌|トラック)|前へ")
_JA_PLAY = re.compile(r"(?:音楽|曲|おんがく|ミュージック|bgm)?を?(?:再生して|再生|流して|流す|かけて|かける|鳴らして|鳴らす)")
_JA_PLAY_WORD = re.compile(r"音楽|曲|おんがく|ミュージック|bgm|再生|流して|かけて")
_JA_OPEN = re.compile(r"(?:開いて|開けて|開け|ひらいて|起動して|起動|立ち上げて|立ち上げ|たちあげて|つけて|オンにして)")
_JA_CLOSE = re.compile(r"(?:閉じて|閉じる|閉め|終了して|終了|終わって|オフにして|消して)")
_JA_STRIP = re.compile(r"ください|下さい|お願いします|おねがいします|お願い|してね|して|ね|よ")
# 纯汉字（无假名）的日文短指令：只有整句就是这些词时才走日文解析，避免误伤中文。
_JA_KANJI_ONLY = re.compile(r"^(?:一時停止|再生|起動|終了|再起動|停止|電卓|計算機|メモ帳|設定|音楽|曲|次へ|前へ|シャットダウン|フォーマット)$")


def _ja(text):
    t = _clean(text)
    if not (re.search(r"[\u3040-\u30ff]", t) or _JA_KANJI_ONLY.match(t.replace(" ", ""))):
        return None
    if _JA_DENY.search(t):
        return DENY
    if _JA_CLOSE_MUSIC.search(t):
        return "关掉音乐"
    if _JA_STOP.search(t):
        return "停止音乐"
    if _JA_PAUSE.search(t):
        return "暂停音乐"
    if _JA_NEXT.search(t):
        return "下一首"
    if _JA_PREV.search(t):
        return "上一首"
    music_word = bool(re.search(r"音楽|曲|おんがく|ミュージック|bgm", t))
    if (music_word and (_JA_PLAY.search(t) or re.search(r"再生|流して|かけて|鳴らして", t))) \
            or re.match(r"^(?:再生|プレイ|流して|かけて|音楽)", t):
        player, _ = _first_match(t, _JA_TARGETS[:4])
        if player and music_word:
            return "播放" + player
        return "放音乐"
    if _JA_OPEN.search(t):
        rest = _JA_OPEN.sub(" ", t)
        rest = _JA_STRIP.sub("", rest)
        rest = re.sub(r"[\s、。,.!！?？]+", "", rest)
        rest = re.sub(r"^(?:の|を|が|に|は)+|(?:を|の|が|に|は)+$", "", rest)
        rest = _JA_NOISE.sub("", rest)
        if not rest:
            return None
        if _JA_WEB.match(rest):
            return "打开网页"
        target, _ = _first_match(rest, _JA_TARGETS)
        if target:
            return "打开" + target
        return None
    if _JA_CLOSE.search(t):
        rest = _JA_CLOSE.sub(" ", t)
        rest = _JA_STRIP.sub("", rest)
        rest = re.sub(r"[\s、。,.!！?？]+", "", rest)
        rest = re.sub(r"^(?:の|を|が|に|は)+|(?:を|の|が|に|は)+$", "", rest)
        rest = _JA_NOISE.sub("", rest)
        if not rest:
            return None
        target, _ = _first_match(rest, _JA_TARGETS)
        if not target:
            return None
        return "关掉" + target
    return None


# ------------------------------------------------------------------ 한국어
_KO_TARGETS = [
    (r"넷이즈\s*(?:클라우드\s*)?뮤직|넷이즈|네이버\s*뮤직", "网易云音乐"),
    (r"qq\s*뮤직|큐큐\s*뮤직|qq\s*음악", "qq音乐"),
    (r"쿠고우|쿠거우|구고우", "酷狗音乐"),
    (r"치수이|치수이\s*뮤직", "汽水音乐"),
    (r"작업\s*관리자", "任务管理器"),
    (r"파일\s*탐색기|탐색기|익스플로러", "资源管理器"),
    (r"구글\s*크롬|크롬", "chrome"),
    (r"마이크로소프트\s*엣지|엣지", "edge"),
    (r"브이에스\s*코드|비주얼\s*스튜디오\s*코드|vscode", "vscode"),
    (r"워크\s*버디", "workbuddy"),
    (r"포토샵", "photoshop"),
    (r"프리미어(\s*프로)?", "pr"),
    (r"일러스트레이터", "ai"),
    (r"캡컷|젠잉", "capcut"),
    (r"계산기", "计算器"),
    (r"메모장", "记事本"),
    (r"그림판", "画图"),
    (r"설정|시스템\s*설정", "设置"),
    (r"위챗|웨이신|위신", "微信"),
    (r"페이수|라크", "飞书"),
    (r"더우바오|도우바오", "豆包"),
    (r"스팀", "steam"),
    (r"블렌더", "blender"),
    (r"바이두", "百度"),
    (r"구글", "谷歌"),
    (r"빌리빌리|비리비리", "b站"),
    (r"유튜브", "youtube"),
    (r"깃허브|깃헙", "github"),
    (r"틱톡|더우인", "抖音"),
    (r"웨이보", "微博"),
    (r"즈후", "知乎"),
    (r"타오바오", "淘宝"),
    (r"징둥", "京东"),
]
_KO_DENY = re.compile(r"시스템\s*종료|컴퓨터\s*(?:꺼|종료|셧다운)|셧다운|재부팅|재시작|포맷|삭제|지워|강제\s*종료|명령어")
_KO_WEB = re.compile(r"^(?:웹\s*사이트|웹사이트|웹|브라우저|인터넷|사이트|홈페이지)$")
_KO_CLOSE_MUSIC = re.compile(r"(?:음악|노래|뮤직|플레이어)\s*(?:꺼|꺼줘|꺼\s*줘|끄고|끄고\s*싶어|꺼\s*주세요|종료|종료해|닫아|닫아줘)")
_KO_PAUSE = re.compile(r"일시\s*정지|잠시\s*멈춰|멈춰|멈춰줘|포즈")
_KO_STOP = re.compile(r"(?:음악|노래|재생|뮤직)?\s*(?:정지|중지|중지해|스톱|그만)")
_KO_NEXT = re.compile(r"다음\s*(?:곡|노래|트랙)|넥스트|스킵")
_KO_PREV = re.compile(r"이전\s*(?:곡|노래|트랙)|이전|뒤로")
_KO_PLAY = re.compile(r"(?:틀어|틀어줘|틀어\s*줘|재생|재생해|재생해줘|플레이)")
_KO_PLAY_WORD = re.compile(r"음악|노래|뮤직|재생|틀어")
_KO_OPEN = re.compile(r"(?:열어\s*줘|열어줘|열어|켜\s*줘|켜줘|켜|실행해|실행|시작해|시작)")
_KO_CLOSE = re.compile(r"(?:닫아\s*줘|닫아줘|닫아|종료해|종료|꺼\s*줘|꺼줘)")
_KO_NOISE = re.compile(r"^(?:좀|제발|빨리|지금|나|내|내가|좀요|요|줘|해|해줘|해\s*줘|을|를|이|가|은|는|에|에서|로|으로)+$")


def _ko(text):
    t = _clean(text)
    if not re.search(r"[\uac00-\ud7af\u1100-\u11ff\u3130-\u318f]", t):
        return None
    if _KO_DENY.search(t):
        return DENY
    if _KO_CLOSE_MUSIC.search(t):
        return "关掉音乐"
    if _KO_NEXT.search(t):
        return "下一首"
    if _KO_PREV.search(t):
        return "上一首"
    if _KO_PAUSE.search(t):
        return "暂停音乐"
    if _KO_STOP.search(t) and not _KO_OPEN.search(t):
        return "停止音乐"
    music_word = bool(re.search(r"음악|노래|뮤직|bgm", t))
    if (music_word and (_KO_PLAY.search(t) or re.search(r"틀어|켜", t))) \
            or re.match(r"^(?:재생|틀어|플레이)", t):
        player, _ = _first_match(t, _KO_TARGETS[:4])
        if player and music_word:
            return "播放" + player
        return "放音乐"
    if _KO_OPEN.search(t):
        rest = _KO_OPEN.sub(" ", t)
        rest = re.sub(r"[\s,.!?。！？]+", " ", rest).strip()
        rest = _KO_NOISE.sub("", rest.replace(" ", ""))
        if not rest:
            return None
        if _KO_WEB.match(rest):
            return "打开网页"
        target, _ = _first_match(rest, _KO_TARGETS)
        if target:
            return "打开" + target
        return None
    if _KO_CLOSE.search(t):
        rest = _KO_CLOSE.sub(" ", t)
        rest = re.sub(r"[\s,.!?。！？]+", " ", rest).strip()
        rest = _KO_NOISE.sub("", rest.replace(" ", ""))
        if not rest or _KO_WEB.match(rest):
            return None
        target, _ = _first_match(rest, _KO_TARGETS)
        if not target:
            return None
        return "关掉" + target
    return None


# ------------------------------------------------------------------ 入口
_LANGS = (("ja", _ja), ("ko", _ko), ("en", _en))


def canonicalize(raw):
    """返回 (lang, canonical)。

    canonical 为中文规范指令、DENY 哨兵，或 None（不是本机指令 → 交给 AI 聊天）。
    中文（含繁体）不经过翻译：返回 ('zh', 原文)。
    """
    text = str(raw or "").strip()
    if not text:
        return "zh", None
    has_kana = bool(re.search(r"[\u3040-\u30ff]", text))
    has_hangul = bool(re.search(r"[\uac00-\ud7af\u1100-\u11ff\u3130-\u318f]", text))
    has_cjk = bool(re.search(r"[\u3400-\u9fff]", text))
    has_latin = bool(re.search(r"[A-Za-z]", text))
    # 纯中文（含繁体）直接走原逻辑；全汉字的日文短指令（如「一時停止」）例外
    if has_cjk and not has_kana and not has_hangul and not has_latin:
        out = _ja(text)
        if out:
            return "ja", out
        return "zh", None
    if has_kana:
        out = _ja(text)
        if out:
            return "ja", out
        if not has_latin and not has_hangul:
            return "ja", None
    if has_hangul:
        out = _ko(text)
        if out:
            return "ko", out
        if not has_latin:
            return "ko", None
    if has_latin:
        out = _en(text)
        if out:
            return "en", out
        if not has_cjk and not has_kana and not has_hangul:
            return "en", None
    return "zh", None