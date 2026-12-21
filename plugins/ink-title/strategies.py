"""Naming strategies, template slots, bilingual vocabularies, and smart rendering for InkTitle."""
import copy
from itertools import combinations
import re
import string
import unicodedata

SLOTS = ("topic", "scope", "project", "type", "icon", "branch", "date")

DEFAULT_TYPES = [
    {"label": "功能", "en": "Feat", "enabled": True},
    {"label": "修Bug", "en": "Fix", "enabled": True},
    {"label": "重构", "en": "Refactor", "enabled": True},
    {"label": "调研", "en": "Spike", "enabled": True},
    {"label": "文档", "en": "Docs", "enabled": True},
]

STRATEGIES = {
    "scope": {
        "id": "scope",
        "recommended_update_mode": "topic",
        "zh": {
            "name": "按模块聚焦",
            "desc": "按项目浏览时，用模块名区分同一目录下的会话",
            "template": "{scope}｜{topic}",
        },
        "en": {
            "name": "By Module",
            "desc": "Best for busy repos — pinpoints the active area first",
            "template": "{scope} | {topic}",
        },
    },
    "status": {
        "id": "status",  # Keep the saved preset ID.
        "recommended_update_mode": "topic",
        "zh": {
            "name": "图标 + 任务",
            "desc": "AI 根据标题内容选择图标",
            "template": "{icon} {topic}",
        },
        "en": {
            "name": "Icon + Task",
            "desc": "AI picks an icon for the title",
            "template": "{icon} {topic}",
        },
    },
    "type": {
        "id": "type",
        "recommended_update_mode": "topic",
        "zh": {
            "name": "按任务性质",
            "desc": "区分修 Bug、新功能、重构还是调研讨论",
            "template": "[{type}] {topic}",
        },
        "en": {
            "name": "By Task Type",
            "desc": "Separates fixes, features, refactors, and spikes",
            "template": "[{type}] {topic}",
        },
    },
    "branch": {
        "id": "branch",
        "recommended_update_mode": "topic",
        "zh": {
            "name": "按 Git 分支",
            "desc": "直读当前分支对应任务，非 Git 目录自动省略",
            "template": "{branch} · {topic}",
        },
        "en": {
            "name": "By Git Branch",
            "desc": "Reads local branch directly; cleanly omitted outside Git",
            "template": "{branch} · {topic}",
        },
    },
    "minimal": {
        "id": "minimal",
        "recommended_update_mode": "topic",
        "zh": {
            "name": "极简最新主线",
            "desc": "零前后缀，全部宽度留给最新核心任务",
            "template": "{topic}",
        },
        "en": {
            "name": "Minimal Latest",
            "desc": "Zero prefixes — full width for the latest task",
            "template": "{topic}",
        },
    },
}

SAMPLE_THREADS = [
    {
        "active": False,
        "scope": {"zh": "登录", "en": "Auth"},
        "project": {"zh": "核心服务", "en": "Core"},
        "topic": {"zh": "Token 刷新死循环排查", "en": "Fix token refresh loop"},
        "type": {"zh": "修Bug", "en": "Fix"},
        "icon": "🔑",
        "branch": "fix/auth-loop",
        "date": "12-16",
    },
    {
        "active": True,
        "scope": {"zh": "设置页", "en": "Settings"},
        "project": {"zh": "前端应用", "en": "WebApp"},
        "topic": {"zh": "暗色主题与双栏预览", "en": "Dark mode & dual-pane preview"},
        "type": {"zh": "功能", "en": "Feat"},
        "icon": "🎨",
        "branch": "feat/dark-ui",
        "date": "12-16",
    },
    {
        "active": False,
        "scope": {"zh": "钩子", "en": "Hooks"},
        "project": {"zh": "CLI", "en": "CLI"},
        "topic": {"zh": "Stop 钩子触发时机评估", "en": "Evaluate async Stop hook"},
        "type": {"zh": "调研", "en": "Spike"},
        "icon": "🪝",
        "branch": "main",
        "date": "12-16",
    },
    {
        "active": False,
        "scope": {"zh": "渲染器", "en": "Renderer"},
        "project": {"zh": "核心服务", "en": "Core"},
        "topic": {"zh": "空字段分隔符自动清理", "en": "Clean empty template separators"},
        "type": {"zh": "重构", "en": "Refactor"},
        "icon": "🧹",
        "branch": "refactor/tpl",
        "date": "12-16",
    },
]

_SEPS = r"[｜|·/—:\-]"


def clean(s):
    if not isinstance(s, str) or not s.strip() or any(
            unicodedata.category(c).startswith("C") or c in "\u2028\u2029" for c in s):
        raise ValueError("标题字段必须为非空单行文本")
    return " ".join(s.split())


def clean_optional(s):
    if s is None:
        return ""
    if not isinstance(s, str) or any(
            unicodedata.category(c).startswith("C") or c in "\u2028\u2029" for c in s):
        raise ValueError("标题字段必须为单行文本")
    return " ".join(s.split())


def normalize_template(tpl):
    # A former content icon is now the same field. Leave escaped literals intact.
    if not isinstance(tpl, str):
        raise ValueError("模板必须是文本")
    def replace(match):
        return {"{content_icon}": "{icon}", "{status}": "\x00"}.get(match[0], match[0])
    if "\x00" in tpl:
        raise ValueError("模板包含无效字符")
    text = re.sub(r"\{\{|\}\}|\{content_icon\}|\{status\}", replace, tpl)
    return collapse_empty_slots(text) if "\x00" in text else text


def template_fields(tpl):
    text = normalize_template(clean(tpl))
    fields = []
    for _, key, fmt, conv in string.Formatter().parse(text):
        if key is not None:
            if key not in SLOTS or fmt or conv:
                raise ValueError("模板仅支持 " + "、".join("{" + k + "}" for k in SLOTS))
            fields.append(key)
    if "topic" not in fields:
        raise ValueError("模板必须包含 {topic}")
    return fields


def normalize_vocab(raw, fallback, kind_label="词条"):
    if not isinstance(raw, list) or not raw:
        raise ValueError(f"请至少保留一个{kind_label}")
    fallback_by_label = {item["label"]: item for item in fallback}
    fallback_by_en = {item["en"].lower(): item for item in fallback}
    items = []
    seen = set()
    for entry in raw:
        if isinstance(entry, str):
            label = clean(entry)
            base = fallback_by_label.get(label) or fallback_by_en.get(label.lower())
            item = {
                "label": label,
                "en": base["en"] if base else label,
                "enabled": True,
            }
        elif isinstance(entry, dict):
            label = clean(entry.get("label", ""))
            base = fallback_by_label.get(label)
            en_raw = entry.get("en", "")
            en = clean(en_raw) if isinstance(en_raw, str) and en_raw.strip() else (base["en"] if base else label)
            enabled = entry.get("enabled", True)
            if type(enabled) is not bool:
                raise ValueError(f"{kind_label}开关必须为布尔值")
            item = {"label": label, "en": en, "enabled": enabled}
            if isinstance(entry.get("icon"), str):
                item["icon"] = entry["icon"]  # Preserve legacy data, never use it to pick icons.
        else:
            raise ValueError(f"{kind_label}格式无效")
        key = item["label"].lower()
        if key not in seen:
            seen.add(key)
            items.append(item)
    if not any(i["enabled"] for i in items):
        raise ValueError(f"请至少启用一个{kind_label}")
    return items


def has_cjk(text):
    return any("\u4e00" <= c <= "\u9fff" for c in text)


def detect_lang(r, topic):
    lang = r.get("title_lang", "auto")
    if lang in ("zh", "en"):
        return lang
    if has_cjk(topic):
        return "zh"
    if any("a" <= c.lower() <= "z" for c in topic):
        return "en"
    return "zh"


def match_vocab(value, items):
    if not isinstance(value, str) or not value.strip():
        return None
    needle = " ".join(value.split()).lower()
    for item in items:
        if not item.get("enabled", True):
            continue
        if item["label"].lower() == needle or item["en"].lower() == needle:
            return item
    return None


def pick_label(entry, lang):
    if lang == "en":
        return entry["en"] or entry["label"]
    return entry["label"]


def collapse_empty_slots(text):
    # Remove empty bracketed wrappers around sentinel \x00
    prev = None
    while prev != text:
        prev = text
        text = re.sub(r"\[[\s\x00]*\]|【[\s\x00]*】|\([\s\x00]*\)|（[\s\x00]*）", "\x00", text)
    # Remove leading/trailing sentinel + adjacent separator
    text = re.sub(rf"^(?:\s*\x00\s*(?:{_SEPS}+)?\s*)+", "", text)
    text = re.sub(rf"(?:\s*(?:{_SEPS}+)?\s*\x00\s*)+$", "", text)
    # Collapse sentinel between two separators -> preserve right separator & its spacing
    text = re.sub(rf"\s*{_SEPS}+\s*\x00(\s*{_SEPS}+\s*)", r"\1", text)
    # Collapse sentinel adjacent to a single separator on either side
    text = re.sub(rf"\s*\x00\s*{_SEPS}+\s*", " ", text)
    text = re.sub(rf"\s*{_SEPS}+\s*\x00\s*", " ", text)
    text = text.replace("\x00", "")
    return clean(text)


# Keep in sync with TITLE_UNIT in ui/app.js. Count a technical name like
# GPT-4.1 or dark-mode as a word, and keep variation selectors on the icon.
_TITLE_UNIT = re.compile(
    r"[A-Za-z0-9]+(?:['’._-][A-Za-z0-9]+)*|\S[\ufe0e\ufe0f\U0001f3fb-\U0001f3ff]*"
)


def title_length(text):
    return sum(1 for _ in _TITLE_UNIT.finditer(text))


def _trim_topic(topic, limit):
    # Reserve one unit for the ellipsis, never cut through an English word.
    for index, token in enumerate(_TITLE_UNIT.finditer(topic), start=1):
        if index == limit:
            cut = topic[:token.start()].rstrip(" ·｜|-_/:,，。.")
            return cut + "…"
    return topic


def marker_text(r, fields, legacy):
    mode = r.get("marker_mode", "name" if legacy else "off")
    if mode not in ("name", "both"):
        return ""
    key = fields.get("marker_key", "")
    alias = r.get("projects", {}).get(key)
    if not alias and legacy:
        alias = fields.get("project")
    return alias or ""


# Unicode 17 Emoji ∩ Extended_Pictographic from U+2300, generated with Node Unicode properties.
# A single base and optional variation selector fit one title unit.
_PICTOGRAPH = re.compile(
    r"["
    r"⌚⌛⌨⏏⏩-⏳⏸-⏺Ⓜ▪▫▶◀◻-◾☀-☄☎☑☔☕☘☝☠☢☣☦☪☮☯☸-☺♀♂♈-♓♟♠♣♥♦♨♻"
    r"♾♿⚒-⚗⚙⚛⚜⚠⚡⚧⚪⚫⚰⚱⚽⚾⛄⛅⛈⛎⛏⛑⛓⛔⛩⛪⛰-⛵⛷-⛺⛽✂✅✈-✍✏✒✔✖✝✡✨✳✴❄❇"
    r"❌❎❓-❕❗❣❤➕-➗➡➰➿⤴⤵⬅-⬇⬛⬜⭐⭕〰〽㊗㊙🀄🃏🅰🅱🅾🅿🆎🆑-🆚🈁🈂🈚🈯🈲-🈺🉐🉑🌀-🌡"
    r"🌤-🎓🎖🎗🎙-🎛🎞-🏰🏳-🏵🏷-🏺🐀-📽📿-🔽🕉-🕎🕐-🕧🕯🕰🕳-🕺🖇🖊-🖍🖐🖕🖖🖤🖥🖨🖱🖲🖼🗂-🗄"
    r"🗑-🗓🗜-🗞🗡🗣🗨🗯🗳🗺-🙏🚀-🛅🛋-🛒🛕-🛘🛜-🛥🛩🛫🛬🛰🛳-🛼🟠-🟫🟰🤌-🤺🤼-🥅🥇-🧿🩰-🩼"
    r"🪀-🪊🪎-🫆🫈🫍-🫜🫟-🫪🫯-🫸"
    r"]\ufe0f?"
)
_EMBEDDED_ICON = re.compile(_PICTOGRAPH.pattern + r"[🏻-🏿]?(?:\u200d" + _PICTOGRAPH.pattern + r"[🏻-🏿]?)*")


def title_icon(value):
    if not isinstance(value, str):
        return ""
    value = value.strip(" ")
    if not _PICTOGRAPH.fullmatch(value) or value[0] in "❓❔❗❕✅🚧⛔🛑☑✔❌":
        return ""
    return value


def title_text(value):
    # The model may echo an emoji in the topic even when the icon slot is off.
    if isinstance(value, str):
        return _EMBEDDED_ICON.sub("", value)
    return value


def model_text(value):
    """Treat blank or unusable model text as missing, including emoji-only fields."""
    try:
        return clean_optional(title_text(value)).strip(" ｜|")
    except ValueError:
        return ""


def subject_defaults(topic, lang):
    # These only supply empty slots. Never replace a valid model choice.
    for pattern, icon, zh, en in (
        (r"\d\s*[-+*/×÷]\s*\d|算术|arithmetic", "🔢", "算术", "Math"),
        (r"心情|情绪|mood|how (are you|do you feel)", "💬", "闲聊", "Chat"),
        (r"你好|问候|打招呼|\b(hello|hi|greetings?)\b", "👋", "闲聊", "Chat"),
        (r"测试|\btest(ing)?\b", "🧪", "对话", "Chat"),
        (r"登录|验证码|login|sign in", "🔑", "登录", "Login"),
        (r"视频|video", "🎬", "视频", "Video"),
    ):
        if re.search(pattern, topic, re.I):
            return icon, en if lang == "en" else zh
    return "💬", "Chat" if lang == "en" else "对话"


def _format_slots(template, cur_values, prefix=""):
    parts = []
    icon_used = False
    for literal, key, _, _ in string.Formatter().parse(template):
        if literal:
            parts.append(literal)
        if key is not None:
            v = cur_values.get(key, "")
            if key == "icon":
                v = "" if icon_used else v
                icon_used = True
            parts.append(v or "\x00")
    body = collapse_empty_slots("".join(parts))
    return body if not prefix or body.startswith(prefix) else prefix + body


def incomplete_fields(r, title, marker_key):
    """Recognize older collapsed layouts, preferring a complete match over repairs."""
    template = normalize_template(r["template"])
    used = template_fields(template)
    optional = [key for key in ("icon", "scope", "type", "branch") if key in used]
    if not set(optional).intersection(("icon", "scope", "type")):
        return None
    # Match only templates with distinct fields and unambiguous separators.
    # Never interpret template literals or title text as regular expressions.
    if len(title) > 512 or len(set(used)) != len(used):
        return None
    marker = marker_text(r, {"marker_key": marker_key}, "project" in used)
    original = title
    if marker and "project" not in used:
        for sep in ("｜", " | "):
            if title.startswith(marker + sep):
                title = title[len(marker + sep):]
                break
    tokens = {k: chr(0x2460 + i) for i, k in enumerate(SLOTS)}
    if any(token in template for token in tokens.values()):
        return None
    patterns = dict(icon=_PICTOGRAPH.pattern, scope=r".+?", topic=r".+?",
                    branch=r"\S{1,24}", date=r"\d{2}-\d{2}", project=re.escape(marker),
                    type="|".join(re.escape(t[k]) for t in r["types"] if t["enabled"] for k in ("label", "en")))
    groups = {token: f"(?P<{key}>{patterns[key]})" for key, token in tokens.items()}
    for n in range(len(optional) + 1):
        for missing in combinations(optional, n):
            slots = {k: v for k, v in tokens.items() if k not in missing and (k != "project" or marker)}
            layout = _format_slots(template, slots)
            if tokens["scope"] + tokens["topic"] in layout or tokens["topic"] + tokens["scope"] in layout:
                return None
            pattern = "".join(groups.get(c, re.escape(c)) for c in layout)
            if original != title and not missing:
                # A marker identical to the scope was already deduplicated.
                complete = re.fullmatch(pattern, original)
                if complete and complete.groupdict().get("scope") == marker:
                    return None
            match = re.fullmatch(pattern, title)
            if not match:
                continue
            values = match.groupdict()
            if any(_EMBEDDED_ICON.search(values.get(k, "")) for k in ("scope", "topic")):
                continue
            if "icon" in values and not title_icon(values["icon"]):
                values["icon"] = ""
            elif not set(missing) - {"branch"}:
                return None
            return dict(values, marker_key=marker_key)
    return None


def render(r, fields, *, strict_length=True):
    template = normalize_template(r["template"])
    used = template_fields(template)
    if strict_length:
        topic = clean(title_text(fields.get("topic", "")))
    else:
        topic = model_text(fields.get("topic")) or model_text(fields.get("fallback_topic"))
        if not topic:
            topic = "Conversation" if r["title_lang"] == "en" else "对话"
    lang = detect_lang(r, topic)
    icon, scope = subject_defaults(topic, lang)
    matched_type = match_vocab(fields.get("type"), r["types"])
    if "type" in used and not matched_type:
        if strict_length and fields.get("type"):
            raise ValueError("任务类型不在配置的选项中")
        matched_type = next(i for i in r["types"] if i.get("enabled", True))

    # Legacy templates keep their original marker position and punctuation.
    legacy = "project" in used
    marker = clean_optional(marker_text(r, fields, legacy))
    prefix = ""
    if marker and not legacy:
        sep = " | " if lang == "en" else "｜"
        prefix = marker + sep
    values = {
        "topic": topic,
        "scope": (model_text(fields.get("scope")) or scope) if "scope" in used else "",
        "project": marker if legacy else "",
        "type": pick_label(matched_type, lang) if matched_type else "",
        "icon": (title_icon(fields.get("icon")) or icon) if "icon" in used else "",
        "branch": clean_optional(fields.get("branch", "")),
        "date": clean_optional(fields.get("date", "")),
    }

    if marker and marker == values["scope"]:
        if legacy:
            values["project"] = ""
        else:
            prefix = ""

    title = _format_slots(template, values, prefix)
    max_len = r["max_length"]
    if title_length(title) > max_len and strict_length:
        raise ValueError("标题过长，请缩短主题或前置标签")
    # Shorten fields, never slice the composed title through a separator or suffix.
    for key, minimum in (("topic", 3), ("scope", 2), ("topic", 1), ("scope", 1)):
        over = title_length(title) - max_len
        if over <= 0:
            break
        repeats = used.count(key)
        if not repeats:
            continue
        size = title_length(values[key])
        budget = max(minimum, size - (over + repeats - 1) // repeats)
        if budget < size:
            if budget == 1:
                values[key] = _TITLE_UNIT.search(values[key])[0]
            else:
                values[key] = _trim_topic(values[key], budget)
            title = _format_slots(template, values, prefix)
    if title_length(title) > max_len:
        raise ValueError("标题固定部分过长，请缩短模板或前置标签")
    return title


def default_rules():
    return {
        "enabled": True,
        "ui_lang": "auto",
        "title_lang": "auto",
        "strategy": "scope",
        "custom_strategy": None,
        "template": STRATEGIES["scope"]["zh"]["template"],
        "max_length": 36,
        "update_mode": "topic",
        "model": "auto",
        "effort": "none",
        "types": copy.deepcopy(DEFAULT_TYPES),
        "content_icons": [],
        "marker_mode": "off",
        "project_icons": {},
        "projects": {},
        "replace_projects": True,
        "style": "",
    }
