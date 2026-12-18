"""Naming strategies, template slots, bilingual vocabularies, and smart rendering for InkTitle."""
import copy
import re
import string
import unicodedata

SLOTS = ("topic", "scope", "project", "status", "type", "icon", "branch", "date")

DEFAULT_STATUSES = [
    {"label": "讨论中", "en": "Discussing", "enabled": True},
    {"label": "进行中", "en": "WIP", "enabled": True},
    {"label": "待确认", "en": "Review", "enabled": True},
    {"label": "待验证", "en": "Verify", "enabled": True},
    {"label": "已完成", "en": "Done", "enabled": True},
    {"label": "受阻", "en": "Blocked", "enabled": True},
]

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
    "project_progress": {
        "id": "project_progress",
        "recommended_update_mode": "progress",
        "zh": {
            "name": "任务 + 进度",
            "desc": "在任务后注明进度。跨项目浏览时可另加标识",
            "template": "{topic} · {status}",
        },
        "en": {
            "name": "Task + Status",
            "desc": "Show progress after the task. Add a marker for recent chats.",
            "template": "{topic} · {status}",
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
        "status": {"zh": "进行中", "en": "WIP"},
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
        "status": {"zh": "待验证", "en": "Verify"},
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
        "status": {"zh": "讨论中", "en": "Discussing"},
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
        "status": {"zh": "已完成", "en": "Done"},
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
    return re.sub(r"\{\{|\}\}|\{content_icon\}", lambda m: "{icon}" if m[0] == "{content_icon}" else m[0], tpl)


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


def render(r, fields, *, strict_length=True):
    template = normalize_template(r["template"])
    used = template_fields(template)
    topic = clean(title_text(fields.get("topic", "")))
    lang = detect_lang(r, topic)
    enabled_statuses = [i for i in r["statuses"] if i.get("enabled", True)]
    enabled_types = [i for i in r["types"] if i.get("enabled", True)]

    matched_status = match_vocab(fields.get("status", ""), r["statuses"])
    if "status" in used and not matched_status and fields.get("status", "").strip():
        if strict_length:
            raise ValueError("进度不在配置的选项中")
        matched_status = enabled_statuses[0]

    matched_type = match_vocab(fields.get("type", ""), r["types"])
    if "type" in used and not matched_type and fields.get("type", "").strip():
        if strict_length:
            raise ValueError("任务类型不在配置的选项中")
        matched_type = enabled_types[0]

    # Legacy templates keep their original marker position and punctuation.
    legacy = "project" in used
    marker = clean_optional(marker_text(r, fields, legacy))
    prefix = ""
    if marker and not legacy:
        sep = " | " if lang == "en" else "｜"
        prefix = marker + sep
    values = {
        "topic": topic,
        "scope": clean_optional(title_text(fields.get("scope", ""))),
        "project": marker if legacy else "",
        "status": pick_label(matched_status, lang) if matched_status else "",
        "type": pick_label(matched_type, lang) if matched_type else "",
        "icon": title_icon(fields.get("icon")) if "icon" in used else "",
        "branch": clean_optional(fields.get("branch", "")),
        "date": clean_optional(fields.get("date", "")),
    }

    if marker and marker == values["scope"]:
        values["scope"] = ""

    def format_once(cur_values):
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

    title = format_once(values)
    max_len = r["max_length"]
    over = title_length(title) - max_len
    if over > 0:
        if strict_length:
            raise ValueError("标题过长，请缩短主题或前置标签")
        repeats = used.count("topic")
        budget = title_length(topic) - (over + repeats - 1) // repeats
        if budget >= 2:
            values["topic"] = _trim_topic(topic, budget)
            title = format_once(values)
        if title_length(title) > max_len:
            title = _trim_topic(title, max_len)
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
        "effort": "low",
        "statuses": copy.deepcopy(DEFAULT_STATUSES),
        "types": copy.deepcopy(DEFAULT_TYPES),
        "content_icons": [],
        "marker_mode": "off",
        "project_icons": {},
        "projects": {},
        "replace_projects": True,
        "style": "",
    }
