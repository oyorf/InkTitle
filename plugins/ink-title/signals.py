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


# Strong evidence of a new task always wins over overlap with the title.
_REDIRECT = re.compile(
    r"换个?(?:话题|问题|题目|方向)|新问题|顺便问|另外(?:问|请教|看)|另一个问题|先不管这个|回到刚才|"
    r"\b(?:new topic|another question|unrelated|by the way|switching to)\b|https?://|"
    r"(?:好的?|明白了?|收到|谢谢|ok|thanks?)\W{0,3}(?:接下来|然后|现在|另外|顺便|帮我|请|再看|接着看)", re.I)
_FAILURE = re.compile(r"报错|异常|失败|崩溃|闪退|收不到|超时|卡死|失效|无法|不能|不生效|丢失|"
                      r"\b(?:error|failed|crash|timeout)\b|(?<!\d)(?:4\d\d|5\d\d)(?!\d)", re.I)
_NUM = r"(?:[零一二两三四五六七八九十百千]+|[0-9]{1,4})"
_FORMAT = re.compile(
    rf"(?:好[的]?|请|可以|能不能|帮我|再|麻烦|能否|就|把它|改成|用|按|分|整理成|写成|总结成|压缩到|压缩成|"
    rf"提炼成|浓缩成|缩到|控制在|拆成|概括成|举|给我|列出|给出){{0,4}}{_NUM}"
    r"(?:个?(?:例子|示例|要点|步骤|字|词|段|点)|条|句话|句|行|步|页|分钟)"
    r"(?:以内|之内|左右|说明|讲解|解释|概括|总结|说清楚|列出|吧|可以吗|就行|说完|讲完){0,3}")
_FORMAT_EN = re.compile(
    r"(?:please )?(?:summari[sz]e|rewrite|compress|explain|condense|shorten|break down|give|show|list)"
    r"(?: it| this| that| me)?(?: in| into| to| under)? (?:\d{1,4}|one|two|three|four|five)"
    r" (?:bullet points?|bullets?|words?|steps?|sentences?|lines?|examples?)(?: please)?")
_REFER = re.compile(
    r"(?:好的?|可以|请|那就|那|就|麻烦|帮我)?(?:照着?|按照?|根据|用)(?:这个|上面|刚才|刚刚|该|你的|你说的|之前|刚说的)"
    r"(?:的)?(?:方案|思路|办法|写法|建议|计划|方式|版本|设计|步骤|说法)?|"
    r"(?:那就|就)?(?:这么|这样)|(?:把|将)?(?:上面这段|刚才那段|这段|这一版|这个版本|上一版)")
_ACTION = re.compile(
    r"(?:就|直接|再|先|继续|帮我|请|改|修|修复|修改|调整|实现|落地|加上?|补上?|单测|测试|回归|"
    r"验证|核验|检查|跑|一次|一遍|一下|试试|重构|优化|执行|做|一版|好|吧|可以吗|然后|并且|并|顺带){1,12}")
_GENERAL = frozenset("接口 问题 是否 怎么 如何 为什么 解释 功能 优化 解决 任务 代码 更新 设置 测试 修复 方案 检查 系统 支持 新增 实现 使用 模块 这个 处理 失败 发生 工作 对话 分析".split())
_WORD = re.compile(r"[a-z][a-z0-9_.-]*|[\u4e00-\u9fff]+|\d+|[^\s]",re.I)
# Consume generic syntax only. Any remaining unknown noun or identifier is a
# reason to consult the model, even if the title has a strong shared anchor.
_FILLER = re.compile(
    r"为什么|怎么样|怎么|如何|什么|能否|可以|具体|重新|这个|那个|一下|时候|之后|之前|有关|关系|是因为|"
    r"原因|意思|详细|解释|说明|复现|调到|调成|调整到|改成|改为|换成|设置为|设置成|设成|设为|延长到|"
    r"改到|提高到|降低到|控制在|需要|变成|如果|还是|继续|只要|是否|这样|会不会|才能|应该|请问|要不要|"
    r"时间|单位|像素|宽度|高度|毫秒|分钟|小时|秒钟|多久|多少|"
    r"[为什么时的地得在里把将用从对了后前和或会是有要吗呢呀吧请再下到可不还就才秒分天次个行点跟够了能]")
_EN_FILLER = frozenset("the a an how does do what why is are can would should this that it to with of for after when in on again change set seconds minutes px".split())


def _anchored(prompt, title):
    if not title or len(prompt)>80:
        return False
    if any(m[0] not in title for m in _FAILURE.finditer(prompt)):
        return False
    anchored = False
    for word in _WORD.findall(prompt):
        if word.isdecimal() or word in _EN_FILLER or word in "。,.，！？!?、%：:“”‘’":
            continue
        if word.isascii():
            if len(word)<2 or word not in re.findall(r"[a-z][a-z0-9_.-]*", title):
                return False
            anchored = True
            continue
        i = 0
        while i < len(word):
            # Prefer the longest complete title token. Bounded input keeps
            # this independent of project size or conversation length.
            part = next((word[i:j] for j in range(min(i+12,len(word)),i+1,-1)
                         if word[i:j] in title and word[i:j] not in _GENERAL),None)
            if part:
                if not _FILLER.fullmatch(part):
                    anchored = True
                i += len(part)
            else:
                filler = _FILLER.match(word,i)
                if not filler:
                    return False
                i = filler.end()
    return anchored


def continuation(prompt, *, scope="", topic="", current_title=""):
    if not isinstance(prompt,str) or not prompt.strip() or len(prompt)>120:
        return False
    raw = unicodedata.normalize("NFKC",prompt).casefold().strip()
    if (len(raw.splitlines())>3 or _LOG.search(raw) or _REDIRECT.search(raw)
            or re.search(r"\d\s*[-+*/×÷=]\s*\d",raw)):
        return False
    s = _PUNCT.sub("",raw)
    if _ACK.fullmatch(s):
        return True
    if s.rstrip("?") in {"继续","你好","测试","您好","hello","test","hi"}:
        return False
    s = _SAME.sub("",s,count=1).rstrip("?")
    english = " ".join(raw.strip(" .!?").split())
    if _FORMAT.fullmatch(s) or _FORMAT_EN.fullmatch(english) or _EN_EDIT.fullmatch(s):
        return True
    if (re.search("短|简单|精简|通俗|简洁|精炼|简明|重述|复述|重说|概括|人话",s)
            and _EDIT.fullmatch(s)):
        return True
    ref = _REFER.match(s)
    if ref and _ACTION.fullmatch(s[ref.end():]) and re.search("改|修|调整|实现|落地|测试|单测|验证|试试|跑|重构|优化|执行|做|核验",s[ref.end():]):
        return True
    if re.fullmatch(r"(?:please )?(?:go ahead|proceed|continue) with (?:this|that|the) (?:approach|plan|suggestion)",english):
        return True
    title = unicodedata.normalize("NFKC"," ".join([scope or "",topic or "",current_title or ""])).casefold()
    return _anchored(raw,title)


def snippet(text, limit):
    """Keep the last question after logs without forwarding an attachment manifest."""
    if len(text) <= limit or limit < 48:
        return text[:limit]
    tail = text[-limit:]
    if "\n" not in text and not (_LOG.search(text) or _INTENT.search(tail)):
        return text[:limit]
    # A standalone final question after an unambiguous diagnostic prefix wins.
    last = text.rstrip().rsplit("\n", 1)[-1].strip()
    if 6 <= len(last) <= limit and _INTENT.search(last) and _LOG.search(text):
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
