"""Match project paths lexically, including imported Windows settings on macOS."""
from pathlib import PurePosixPath, PureWindowsPath
import posixpath
import re


def windows_path(value):
    if value.startswith(("\\\\", "//")) or re.match(r"^[A-Za-z]:", value):
        path = value.replace("/", "\\")
        if path.lower().startswith("\\\\?\\unc\\"):
            path = "\\\\" + path[8:]
        elif path.startswith("\\\\?\\"):
            path = path[4:]
            if not re.match(r"^[A-Za-z]:\\", path):
                raise ValueError("无效的 Windows 路径")
        folder = PureWindowsPath(path)
        if (not folder.is_absolute() or path.startswith("\\\\.\\")
                or any(part.endswith((".", " ")) or re.search(r'[<>:"|?*]', part)
                       for part in path.split("\\")[1:])
                or re.search(r"[\x00-\x1f]", path)):
            raise ValueError("请使用完整的 Windows 文件夹路径")
        return folder


def folder(value):
    return windows_path(value) or PurePosixPath(posixpath.normpath(value))


def validate(keys):
    seen = set()
    for key in keys:
        win = windows_path(key)
        if win:
            if win in seen:
                raise ValueError("同一 Windows 文件夹不能重复设置标识")
            seen.add(win)
        elif "\\" in key or ("/" in key and (not key.startswith("/") or posixpath.normpath(key) != key)):
            raise ValueError("请使用完整的文件夹路径")


def marker_key(projects, cwd):
    if not cwd:
        return ""
    path = folder(cwd)
    if isinstance(path, PureWindowsPath):
        full = {win: k for k in projects if (win := windows_path(k))}
        legacy = {k.lower(): k for k in projects if "/" not in k and "\\" not in k}
        for parent in (path, *path.parents):
            key = full.get(parent) or legacy.get(parent.name.lower())
            if key:
                return key
    else:
        for parent in (path, *path.parents):
            for key in (str(parent), parent.name):
                if key in projects:
                    return key
    return ""
