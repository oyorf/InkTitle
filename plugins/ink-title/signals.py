"""Conservative local decision rules. Never skip an independent short question."""
import re
import unicodedata

_PUNCT = re.compile(r"[\s,，。.!！、~～]+")
_ACK = re.compile(r"(?:好[的呀啊]?|可以|行|是的|知道了|明白了?|了解了?|收到|没问题|谢谢(?:你)?|感谢|辛苦了|嗯+|继续|ok(?:ay)?|yes|thanks?|thankyou|gotit|understood|goahead|continue){1,4}", re.I)
_SAME = re.compile(r"(?:(?:还是|仍是|就)?(?:这一?个|同一|上面[的]?|刚才的|原来[的]?)?(?:问题|话题|回答))")
_EDIT = re.compile(r"(?:请|再|能否|麻烦|帮我|稍微|说得|讲得|写得|更|用|换一?个|换种|说|一点儿?|一些|些|点|一下|的|简短|精简|简洁|通俗|简明|简单|短|精炼|说法|表达|解释|浓缩|概括|复述|重述|重新|表述|人话|总结|重说|一遍|吧)+")
_EN_EDIT = re.compile(r"(?:please)?(?:rephrase(?:that|it)?|saythatagain|make(?:it|that)(?:shorter|simpler|moreconcise)|shorter|moreconcise)(?:please)?")
_INTENT = re.compile(r"(?:[?？]|怎么|为什么|如何|问题是|帮我|想要|请|(?:error|exception|failed|panic)\b)", re.I)
_LOG = re.compile(r"(?:Traceback \(|\n\s*(?:File [\"']|at \S+\(|\d{4}-\d\d-\d\d|[A-Z_]{3,}:)|\x60\x60\x60)", re.I)


def continuation(prompt):
    if not prompt or len(prompt) > 64 or not prompt.strip() or re.search(r"[?？\n\d/\\=]", prompt):
        return False
    s = _PUNCT.sub("", unicodedata.normalize("NFKC", prompt).casefold())
    if _ACK.fullmatch(s) or _EN_EDIT.fullmatch(s):
        return True
    s = _SAME.sub("", s, count=1) if _SAME.match(s) else s
    return bool(re.search("短|简单|精简|通俗|简洁|精炼|简明|重述|复述|重说|概括|人话", s)
                and _EDIT.fullmatch(s))


def snippet(text, limit):
    """Keep the last question after logs without forwarding an attachment manifest."""
    if len(text) <= limit or limit < 48:
        return text[:limit]
    tail = text[-limit:]
    if not (_LOG.search(text) or _INTENT.search(tail) or "\n" in text):
        return text[:limit]
    # A standalone final question after an unambiguous diagnostic prefix wins.
    last = text.rstrip().rsplit("\n", 1)[-1].strip()
    if _LOG.search(text) and 6 <= len(last) <= limit and _INTENT.search(last):
        return last
    head = max(16, limit // 3)
    return text[:head] + "\n…\n" + text[-(limit-head-3):]


def focus(topic, scope):
    # Duplicate module names cost scarce sidebar width. Only remove a literal
    # prefix when the remaining phrase carries its own discriminating detail.
    if (isinstance(topic, str) and isinstance(scope, str) and scope
            and topic.startswith(scope) and len(scope) >= 2 and len(topic) > len(scope)+4):
        suffix = topic[len(scope):].lstrip(" ｜|：:·-")
        if len(suffix) >= 5 and not re.match("[a-zA-Z]", scope[-1]):
            return suffix
    return topic
