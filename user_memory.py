"""阿蜥的长期记忆：记住用户告诉它的个人资料，持久化到 config.json 的 user_profile 段。

设计原则：
- 只记用户明确说出的事实（我叫X / 叫我X / 我喜欢X / 我在X工作…），不凭空猜、不记闲聊废话。
- 存本地 config.json，不上传任何地方。
- 用户可随时查看/修改/删除；被删掉的内容不再注入提示词。
"""
import json
import re
from pathlib import Path

BASE = Path(__file__).resolve().parent
CONFIG_PATH = BASE / "config.json"

# 最多记住的条目数，防止无限增长把提示词撑爆。
MAX_FACTS = 40

# 字段名 -> 中文显示名，按注入提示词的顺序。
FIELDS = {
    "name": "名字",
    "call": "称呼（希望阿蜥怎么叫你）",
    "identity": "身份 / 职业",
    "likes": "喜欢的东西",
    "dislikes": "不喜欢的东西",
    "notes": "其他关于你的事",
}


def _load_cfg():
    try:
        return json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
    except Exception:
        return {}


def _save_cfg(cfg):
    try:
        tmp = str(CONFIG_PATH) + ".tmp"
        Path(tmp).write_text(json.dumps(cfg, ensure_ascii=False, indent=2), encoding="utf-8")
        tmp_path = Path(tmp)
        tmp_path.replace(CONFIG_PATH)
        return True
    except Exception:
        return False


def get_profile():
    """读取用户资料 dict。结构：{name, call, identity, likes:[], dislikes:[], notes:[], enabled}"""
    cfg = _load_cfg()
    prof = cfg.get("user_profile", {}) or {}
    if not isinstance(prof, dict):
        prof = {}
    out = {
        "enabled": prof.get("enabled", True),
        "name": str(prof.get("name", "") or "").strip(),
        "call": str(prof.get("call", "") or "").strip(),
        "identity": str(prof.get("identity", "") or "").strip(),
        "likes": list(prof.get("likes", []) or []),
        "dislikes": list(prof.get("dislikes", []) or []),
        "notes": list(prof.get("notes", []) or []),
    }
    return out


def set_profile(prof):
    """整段写回用户资料。"""
    cfg = _load_cfg()
    cfg["user_profile"] = prof
    return _save_cfg(cfg)


def update_field(field, value):
    """更新单个字段（列表字段追加去重）。"""
    prof = get_profile()
    if field in ("likes", "dislikes", "notes"):
        items = prof[field]
        for v in (value if isinstance(value, (list, tuple)) else [value]):
            v = str(v or "").strip()
            if v and v not in items and len(items) < MAX_FACTS:
                items.append(v)
    elif field in ("name", "call", "identity"):
        prof[field] = str(value or "").strip()
    elif field == "enabled":
        prof[field] = bool(value)
    else:
        return False
    return set_profile(prof)


def clear_profile():
    """清空全部记忆（保留开关）。"""
    prof = get_profile()
    enabled = prof.get("enabled", True)
    set_profile({"enabled": enabled, "name": "", "call": "", "identity": "",
                 "likes": [], "dislikes": [], "notes": []})


def prompt_text():
    """生成注入 system prompt 的「关于用户」段落。没资料或关闭时返回空串。"""
    prof = get_profile()
    if not prof.get("enabled", True):
        return ""
    lines = []
    if prof["name"]:
        lines.append("用户的名字是「%s」。" % prof["name"])
    if prof["call"]:
        lines.append("用户希望你称呼他「%s」。" % prof["call"])
    if prof["identity"]:
        lines.append("用户的身份/职业：%s。" % prof["identity"])
    if prof["likes"]:
        lines.append("用户喜欢：%s。" % "、".join(prof["likes"][:12]))
    if prof["dislikes"]:
        lines.append("用户不喜欢：%s。" % "、".join(prof["dislikes"][:8]))
    if prof["notes"]:
        lines.append("关于用户还有：%s。" % "；".join(prof["notes"][:8]))
    if not lines:
        return ""
    return ("【关于用户的事实——这些是用户亲口告诉你的，要记住并在合适时自然提起，"
            "但不要生硬炫耀、不要凭空编造没记过的事】\n" + "\n".join(lines))


# ---- 从用户话语里自动提取事实 ----

def _clean(s):
    s = str(s or "").strip(" 。！!，,、~～")
    s = re.sub(r"^(?:我|本人|我的)\s*", "", s)
    return s.strip(" 的")


def _short_name(s):
    """称呼/名字截到合理长度：中文取前 4 字，英文取首个单词。"""
    s = _clean(s)
    if not s:
        return ""
    if re.match(r"^[A-Za-z]", s):
        return re.split(r"\s+", s)[0][:16]
    return s[:4]


# 名字：我叫X / 我的名字是X / 我名字叫X / 叫我X（称呼）
_RE_NAME = re.compile(r"(?:我的?名字(?:是|叫)|我叫)([\u4e00-\u9fa5A-Za-z0-9]{1,12})(?:。|！|，|,|\s|$)")
_RE_CALL = re.compile(
    r"(?:你)?(?:可以)?叫我([\u4e00-\u9fa5A-Za-z0-9]{1,8}?)"
    r"(?:就行|就好|即可|好了|吧|呀|嘛|喔|哦|。|！|，|,|\s|$)")
# 身份：我是X（老师/医生/学生/程序员…）。后缀词表单独匹配，避免量词前缀被吃进结果。
_IDENTITY_WORDS = ("程序员", "程式設計師", "大学生", "大學生", "自由职业者", "自由業者",
                   "上班族", "研究生", "高中生", "初中生", "创业者", "創業家",
                   "老师", "教師", "医生", "醫生", "学生", "學生", "工程师", "工程師",
                   "设计师", "設計師", "厨师", "廚師", "司机", "司機", "护士", "護士",
                   "律师", "律師", "老板", "老闆", "退休")
_RE_IDENTITY = re.compile(r"我是(?:一名|一个|個|个)?\s*([\u4e00-\u9fa5]{0,10}?(?:%s))" % "|".join(_IDENTITY_WORDS))
# 喜欢/讨厌
_RE_LIKE = re.compile(r"我(?:很|最|超|特别|特別)?喜欢(?:吃|喝|玩|看|听|聽)?(.{1,20}?)(?:。|！|，|,|吧|呀|呢|\s|$)")
_RE_DISLIKE = re.compile(r"我(?:很|最|超|特别|特別)?(?:不(?:喜欢|喜歡)|讨厌|討厭|不喜欢)(?:吃|喝|玩|看|听|聽)?(.{1,20}?)(?:。|！|，|,|吧|呀|呢|\s|$)")


def learn(text):
    """从用户话语中学习事实，返回新记住的条目列表（可能为空）。"""
    prof = get_profile()
    if not prof.get("enabled", True):
        return []
    t = str(text or "").strip()
    if not t or len(t) > 200:
        return []
    learned = []

    m = _RE_CALL.search(t)
    if m:
        val = _short_name(m.group(1))
        if val and val not in ("什么", "啥", "名字", "阿蜥", "阿西") and prof["call"] != val:
            prof["call"] = val
            learned.append("称呼：" + val)

    m = _RE_NAME.search(t)
    if m:
        val = _short_name(m.group(1))
        # 「我叫阿西」是在叫桌宠，不是报自己名字；排除桌宠自己的名字和疑问词。
        if val and val not in ("什么", "啥", "阿蜥", "阿西", "阿C", "小蜥", "蜥蜴") and prof["name"] != val:
            prof["name"] = val
            learned.append("名字：" + val)

    m = _RE_IDENTITY.search(t)
    if m and prof["identity"] != m.group(1):
        prof["identity"] = m.group(1)
        learned.append("身份：" + m.group(1))

    m = _RE_DISLIKE.search(t)
    if m:
        val = _clean(m.group(1))
        if val and len(val) <= 16 and val not in prof["dislikes"]:
            prof["dislikes"].append(val)
            learned.append("不喜欢：" + val)

    m = _RE_LIKE.search(t)
    if m:
        val = _clean(m.group(1))
        if val and len(val) <= 16 and val not in prof["likes"]:
            prof["likes"].append(val)
            learned.append("喜欢：" + val)

    if learned:
        set_profile(prof)
    return learned
