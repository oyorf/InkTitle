"""Native runtime adapters. Keep plugin transport and model payloads UTF-8."""
from contextlib import contextmanager
import os
from pathlib import Path
import signal
import subprocess
import sys
import threading
import time

WINDOWS = sys.platform == "win32"
NO_WINDOW = {"creationflags": subprocess.CREATE_NO_WINDOW} if WINDOWS else {}
_deadline = None


def utf8_stdio():
    if WINDOWS:
        for stream in (sys.stdin, sys.stdout, sys.stderr):
            if stream is not None:
                stream.reconfigure(encoding="utf-8")


def desktop_logs():
    if not WINDOWS:
        return (Path.home() / "Library/Logs/com.openai.codex",)
    local = Path(os.environ.get("LOCALAPPDATA") or Path.home() / "AppData/Local")
    return (local / "Codex/Logs",
            local / "Packages/OpenAI.Codex_2p2nqsd0c76g0/LocalCache/Local/Codex/Logs")


def windows_codex(home, path, architecture):
    # Resolve the real executable, including npm's optional native package.
    # Never hand user-supplied arguments to a .cmd shim or search the project cwd.
    roots = [home / ".local/bin", home / ".codex/bin"]
    roots.extend(Path(s.strip('"')) for s in path.split(";") if Path(s.strip('"')).is_absolute())
    cpu = "arm64" if architecture.upper() == "ARM64" else "x64"
    triple = "aarch64" if cpu == "arm64" else "x86_64"
    for folder in roots:
        direct = folder / "codex.exe"
        if direct.is_file():
            return str(direct)
        scope = folder / "node_modules/@openai"
        native = "codex-win32-" + cpu
        for pkg in (scope / "codex/node_modules/@openai" / native, scope / native, scope / "codex"):
            vendor = pkg / "vendor" / (triple + "-pc-windows-msvc")
            for subdir in ("bin", "codex"):
                binary = vendor / subdir / "codex.exe"
                if binary.is_file():
                    return str(binary)
    raise FileNotFoundError("找不到 codex.exe，请安装 Codex CLI 并重新启动 Codex / Codex CLI not found")


def codex():
    if WINDOWS:
        return windows_codex(Path.home(), os.environ.get("PATH", ""),
                             os.environ.get("PROCESSOR_ARCHITECTURE", "AMD64"))
    binary = Path.home() / ".local/bin/codex"
    return str(binary) if binary.is_file() else "codex"


@contextmanager
def file_lock(path):
    with path.open("a+b") as handle:
        if WINDOWS:
            import msvcrt
            # The lock starts at the current offset and may extend past EOF.
            handle.seek(0)
            msvcrt.locking(handle.fileno(), msvcrt.LK_LOCK, 1)
            try:
                yield
            finally:
                handle.seek(0)
                msvcrt.locking(handle.fileno(), msvcrt.LK_UNLCK, 1)
        else:
            import fcntl
            fcntl.flock(handle.fileno(), fcntl.LOCK_EX)
            yield


def set_deadline(seconds, handler):
    global _deadline
    if WINDOWS:
        _deadline = time.monotonic() + seconds
    else:
        signal.signal(signal.SIGALRM, handler)
        signal.alarm(seconds)


def remaining(seconds):
    if _deadline is None:
        return seconds
    return max(0, min(seconds, _deadline - time.monotonic()))


def server_watchdog(proc):
    # Native Windows pipe reads cannot be interrupted by SIGALRM.
    if WINDOWS:
        timer = threading.Timer(remaining(30), proc.kill)
        timer.daemon = True
        timer.start()
        return timer


def stop_model(proc):
    if proc.poll() is not None:
        return
    if WINDOWS:
        try:
            taskkill = Path(os.environ["SystemRoot"]) / "System32/taskkill.exe"
            subprocess.run([str(taskkill), "/PID", str(proc.pid), "/T", "/F"],
                           capture_output=True, timeout=2, **NO_WINDOW)
        except (KeyError, OSError, subprocess.SubprocessError):
            pass
        if proc.poll() is None:
            proc.kill()
    else:
        try:
            os.killpg(proc.pid, signal.SIGKILL)
        except ProcessLookupError:
            pass


def apply_command(script, turn, cwd):
    if WINDOWS:
        # PowerShell 5.1 mangles JSON quotes in native arguments. Pipe UTF-8 JSON instead.
        def quote(value):
            return "'" + str(value).replace("'", "''") + "'"
        args = f"& {quote(sys.executable)} -I -B -X utf8 {quote(script)} apply {turn}"
        if cwd:
            args += " --cwd " + quote(cwd)
        return "$OutputEncoding = [Text.UTF8Encoding]::new($false); '<JSON>' | " + args + " --payload -"
    import shlex
    args = "/usr/bin/python3 -I " + shlex.quote(str(script)) + " apply " + turn
    if cwd:
        args += " --cwd " + shlex.quote(cwd)
    return args + " --payload '<JSON>'"


def pick_windows_folder():
    import tkinter as tk
    from tkinter import filedialog
    root = tk.Tk()
    try:
        root.withdraw()
        return filedialog.askdirectory(parent=root, mustexist=True, title="InkTitle · 选择文件夹 / Choose a folder")
    finally:
        root.destroy()
