"""Bounded Desktop attachment snapshots. No decoders or filesystem access in has_attachments."""
import os
import re
import stat
import time

import signals

_HEADER = re.compile(r"^# Files (mentioned|pasted) by the user:[ \t]*(?:\r?\n|$)")
_REQUEST = re.compile(r"(?m)^## My request:[ \t]*(?:\r?\n|$)")
_FILE = re.compile(r"^##\s+(.+?):\s+((?:[A-Za-z]:[\\/]|\\\\|/)[^\r\n]+?)\s*$")
_IMAGE = re.compile(r"<image\b[^>]*?(?:/\s*>|>.*?</image>|>)", re.S | re.I)
_PATH_ATTR = re.compile(r"""\bpath=["']([^"']+)["']""")
_SKILL = re.compile(r"<skill\b[^>]*>(.*?)(?:</skill>|$)", re.S)
_NAME = re.compile(r"<name>([^<]{1,80})</name>")
_SECRET = re.compile(
    r"-----BEGIN [A-Z0-9 ]*PRIVATE KEY-----[\s\S]*?(?:-----END [A-Z0-9 ]*PRIVATE KEY-----|\Z)|"
    r"\b(?:sk-[A-Za-z0-9_-]{16,}|gh[pousr]_[A-Za-z0-9]{20,}|AKIA[0-9A-Z]{16})\b|"
    r"""["']?(?:api[_-]?key|secret|password|passwd|access[_-]?token)["']?[ \t]*[:=][ \t]*"""
    r"""(?:"(?:\\.|[^"\\\r\n])*(?:"|$)|'(?:\\.|[^'\\\r\n])*(?:'|$)|[^\s"',;，；}\]]*)""", re.I | re.M)
_SECRET_HINT = re.compile(r"[-_:=]|AKIA",re.I)
_LOCAL = re.compile(r"""(?:[A-Za-z]:[\\/]|[\\/]{2}|(?<![\w:])/|~[/\\])[^\n"'。！？；，]*""")
_CODE = re.compile(r"```.*?(?:```|$)|~~~.*?(?:~~~|$)", re.S)
_IMAGES = set("png jpg jpeg webp gif bmp".split())
_TEXT = set(("txt md rst py js ts tsx jsx mjs cjs json toml yaml yml ini cfg csv tsv log sql sh "
             "zsh bat ps1 html css rs go java c cpp h swift xml").split())
_CLIPBOARD = re.compile(
    r"^codex-clipboard-[0-9a-f]{8}-(?:[0-9a-f]{4}-){3}[0-9a-f]{12}[-_ ]*", re.I)


def has_alpha_stem(names):
    for name in names:
        base = _CLIPBOARD.sub("", name.replace("\\", "/").rsplit("/", 1)[-1])
        if any(c.isalpha() for c in base.rsplit(".", 1)[0]):
            return True
    return False


def has_attachments(raw_prompt):
    return bool(raw_prompt and (_HEADER.match(raw_prompt.lstrip()) or "<image" in raw_prompt))


def caption(raw):
    text = (raw or "").strip()
    if _HEADER.match(text):
        marker = _REQUEST.search(text)
        text = text[marker.end():] if marker else ""
    if "<" in text:
        text = _SKILL.sub("", _IMAGE.sub("", text)).replace("</image>", "")
        text = re.sub(r"<image\b[^>]*$", "", text)
    return text.strip()


def clean_excerpt(text, limit):
    if "\x00" in text:
        return ""
    # Preserve Unicode case-insensitive matching. Only AKIA can match without
    # a hyphen, underscore, colon or equals sign.
    if text.isascii():
        lower = text.lower()
        suspect = any(word in lower for word in ("-----begin", "sk-", "gh", "akia", "api",
                                                  "secret", "pass", "access"))
    else:
        suspect = _SECRET_HINT.search(text)
    if suspect:
        # The key-block branch spans lines. Other patterns are line-local.
        if "\n" in text and "-----" not in text:
            text = "\n".join(_SECRET.sub("[REDACTED]", line)
                             if _SECRET_HINT.search(line)
                             else line for line in text.split("\n"))
        else:
            text = _SECRET.sub("[REDACTED]", text)
    if "/" in text or "\\" in text:
        text = _LOCAL.sub(" ", text)
    letters = 0
    for char in text.replace("[REDACTED]", ""):
        if char.isalpha():
            letters += 1
            if letters == 4:
                return signals.snippet(text.strip(), limit)
    return ""


def conclusion(text):
    return clean_excerpt(_CODE.sub(" ", text or ""), 420)


def manifest(raw):
    header = _HEADER.match(raw)
    if not header:
        return
    marker = _REQUEST.search(raw)
    lines = raw[:marker.start() if marker else len(raw)].splitlines()
    for i, line in enumerate(lines):
        match = _FILE.match(line)
        if match:
            image = i+1 < len(lines) and lines[i+1].strip().lower() == "image attachment: true"
            yield match[2], "image" if image else header[1]


def _read_slice(path, st, ext, pasted):
    head, tail = (1800, 800) if pasted else (2048, 1024)
    fd = os.open(path, os.O_RDONLY | getattr(os,"O_BINARY",0) |
                 getattr(os,"O_NOFOLLOW",0) | getattr(os,"O_NONBLOCK",0))
    try:
        if not os.path.samestat(st, os.fstat(fd)):
            return ""
        data = os.read(fd, head)
        bom = data[:2] if data.startswith((b"\xff\xfe", b"\xfe\xff")) else b""
        if not bom and b"\x00" in data:
            return ""
        codec = "utf-16" if bom else "utf-8-sig" if data.startswith(b"\xef\xbb\xbf") else "utf8"
        text = data.decode(codec, "replace")
        if (st.st_size > 2400 if pasted else ext in ("log","txt","csv") and st.st_size > 4096):
            # Align the trailing window to a UTF-16 code unit and reuse the head BOM.
            offset = st.st_size-tail
            os.lseek(fd, offset+(offset%2 if bom else 0), os.SEEK_SET)
            end = (bom+os.read(fd, tail)).decode(codec, "replace")
            text += "\n" + end
    finally:
        os.close(fd)
    return clean_excerpt(text, 320 if pasted else 200)


class Submission:
    def __init__(self, text):
        self.caption = text
        self.pasted_texts = []
        self.images = []
        self.text_excerpts = []
        self.opaque_files = []
        self.skills = []
        self.read_ms = 0

    def usable(self):
        return bool(self.caption or self.pasted_texts or self.images or self.text_excerpts or self.opaque_files)

    def add(self, path, kind):
        if not path or not path.startswith("/") and not re.match(r"^(?:[a-zA-Z]:[\\/]|\\\\)", path):
            return
        normalized = path.replace("\\", "/")
        name = normalized.split("/")[-1].strip()
        if not name or _SECRET.search(name) or any(ord(c)<32 for c in name):
            return
        name = _CLIPBOARD.sub("", name)[:160]
        ext = name.rpartition(".")[2].lower()
        if not normalized.startswith("//"):
            try:
                st = os.lstat(path)
                if (not stat.S_ISREG(st.st_mode) or st.st_size <= 0 or
                        getattr(st, "st_file_attributes", 0) & 0x400):
                    return
                if kind == "image" or ext in _IMAGES:
                    if st.st_size <= 20*1024*1024 and os.access(path,os.R_OK):
                        if len(self.images)<2:
                            self.images.append(path)
                        return
                else:
                    pasted = kind == "pasted" or ext == "txt" and "/.codex/attachments/" in normalized
                    if pasted or ext in _TEXT:
                        if len(self.pasted_texts if pasted else self.text_excerpts) >= 2:
                            return
                        started = time.perf_counter()
                        try:
                            value = _read_slice(path, st, ext, pasted)
                        except OSError:
                            value = ""
                        self.read_ms += (time.perf_counter()-started)*1000
                        if value:
                            if pasted:
                                self.pasted_texts.append(value)
                            else:
                                self.text_excerpts.append(dict(name=name,excerpt=value))
                            return
                        # A real, nonempty file still carries intent even without a safe excerpt.
            except (ValueError, OSError):
                return
        # Network paths are metadata only, including Windows device namespaces.
        if len(self.opaque_files) < 8:
            self.opaque_files.append(name)


def parse_submission(raw_prompt, turn_items=None):
    raw = (raw_prompt or "").strip()
    refs, names = {}, []
    for item in reversed(turn_items or []):
        if item.get("type") != "userMessage":
            continue
        content = item.get("content", [])
        if not raw:
            raw = "\n".join(c.get("text","") for c in content if c.get("type")=="text").strip()
        for c in content:
            kind = c.get("type")
            if kind in ("localImage","mention") and c.get("path"):
                refs[c["path"]] = "image" if kind=="localImage" else "mentioned"
            elif kind == "skill" and c.get("name"):
                names.append(c["name"])
        break
    sub = Submission(caption(raw))
    for block in _SKILL.finditer(raw):
        names.extend(_NAME.findall(block[1]))
    sub.skills = [n for n in names if re.fullmatch(r"[\w.-]{1,80}",n) and not _SECRET.search(n)][:4]
    refs.update(manifest(raw))
    for image in _IMAGE.finditer(_SKILL.sub("",raw)):
        match = _PATH_ATTR.search(image[0].split(">",1)[0])
        if match:
            refs[match[1]] = "image"
    for path,kind in refs.items():
        sub.add(path,kind)

    return sub
