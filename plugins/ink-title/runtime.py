"""Native runtime adapters. Keep plugin transport and model payloads UTF-8."""
from contextlib import contextmanager
import os
from pathlib import Path
import re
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


def windows_cli():
    return windows_codex(Path.home(), os.environ.get("PATH", ""),
                         os.environ.get("PROCESSOR_ARCHITECTURE", "AMD64"))


def _parent_cli():
    # The desktop MCP process may have a filtered environment, but its parent
    # can still be the bundled app-server, including in a relocated .app.
    try:
        result = subprocess.run(["/bin/ps", "-p", str(os.getppid()), "-o", "comm="],
                                capture_output=True, text=True, errors="replace", timeout=.25)
        path = result.stdout.strip()
        if ".app/Contents/Resources/" in path and path.endswith("/codex"):
            return path
    except (OSError, subprocess.TimeoutExpired):
        pass
    return ""


def _mac_paths(home, env):
    yield "Desktop", env.get("CODEX_APP_RUNTIME_CLI_PATH", "")
    yield "Desktop", _parent_cli()
    for root in (Path("/Applications"), home / "Applications"):
        for app in ("ChatGPT.app", "Codex.app"):
            resources = root / app / "Contents/Resources"
            binary = resources / "codex-cli/CodexCLI.app/Contents/MacOS/codex"
            yield app, binary
            # The packaged shell launcher usually forwards to the same binary.
            if not binary.is_file():
                yield app, resources / "codex-cli/bin/codex"
            yield app, resources / "codex"
    for folder in (".local/bin", ".codex/bin"):
        yield "~/" + folder, home / folder / "codex"
    for entry in env.get("PATH", "").split(os.pathsep):
        if Path(entry).is_absolute():
            yield "PATH", Path(entry) / "codex"
    for folder in ("/opt/homebrew/bin", "/usr/local/bin"):
        yield folder, Path(folder) / "codex"


def codex_candidates():
    """Ordered, lazy discovery. Never search relative PATH entries or change PATH."""
    home = Path.home()
    if WINDOWS:
        yield "PATH", windows_cli()
    elif sys.platform != "darwin":
        binary = home / ".local/bin/codex"
        yield "PATH", str(binary) if binary.is_file() else "codex"
    else:
        seen = set()
        for source, entry in _mac_paths(home, os.environ):
            path = Path(entry)
            if not path.is_absolute() or path.name != "codex":
                continue
            try:
                if not path.is_file() or path.parent == Path.cwd():
                    continue
                stat = path.stat()
            except OSError:
                continue
            key = (stat.st_dev, stat.st_ino)
            if key not in seen:
                seen.add(key)
                yield source, str(path)


def cli_version(agent):
    match = re.match(r"[^/ ]+/(\d+\.\d+\.\d+(?:-[\w.-]+)?)\b", str(agent))
    return match[1][:48] if match else ""


def cli_issue(cli, source, code, version, api):
    # A blocked Homebrew binary never returns its version. Use only the
    # version component of the cask layout, never a path or command output.
    cask = re.search(r"/Caskroom/codex/(\d+\.\d+\.\d+)/", os.path.realpath(cli))
    if cask:
        source, version = "Homebrew", version or cask[1]
    return dict(source=source, code=code, version=version, api=api)


def startup_issue(cli):
    # A signal alone (including SIGKILL) does not establish a revoked signature.
    if sys.platform == "darwin":
        try:
            result = subprocess.run(["/usr/sbin/spctl", "--assess", "--type", "execute",
                                     "--verbose=4", os.path.realpath(cli)],
                                    capture_output=True, timeout=.8)
            if b"CSSMERR_TP_CERT_REVOKED" in result.stderr + result.stdout:
                return "revoked"
        except (OSError, subprocess.TimeoutExpired):
            pass
    return "launch"


CLI_MESSAGES = {
    "missing": ("找不到 Codex CLI，请安装或更新 Codex 桌面端。", "Codex CLI not found. Install or update the desktop app."),
    "permission": ("Codex CLI 没有执行权限，请检查安装。", "Codex CLI cannot be executed. Check its permissions."),
    "launch": ("Codex CLI 无法启动，请检查安装或更新桌面端。", "Codex CLI could not start. Check the installation or update the desktop app."),
    "revoked": ("Codex CLI 的签名证书已被吊销，请更新桌面端或 CLI。", "The Codex CLI signing certificate was revoked. Update the desktop app or CLI."),
    "timeout": ("Codex CLI 响应超时，请重试或更新桌面端。", "Codex CLI timed out. Retry or update the desktop app."),
    "unsupported": ("Codex CLI 缺少所需接口，请更新桌面端或 CLI。", "Codex CLI lacks a required interface. Update the desktop app or CLI."),
    "status": ("无法读取 Codex 状态，请检查 Codex 配置后重试。", "Could not read Codex status. Check your Codex configuration and retry."),
}


class CLIUnavailable(RuntimeError):
    def __init__(self, issues):
        self.issues = issues
        codes = {item["code"] for item in issues}
        code = next((c for c in ("revoked", "unsupported", "timeout", "status", "launch", "permission")
                     if c in codes), "missing")
        self.zh, self.en = CLI_MESSAGES[code]
        super().__init__(self.zh + " / " + self.en)


@contextmanager
def startup_timeout(proc, seconds):
    """Bound just the handshake. The model and the Stop hook have separate deadlines."""
    expired = threading.Event()

    def expire():
        expired.set()
        # A launcher may have exited with another process still holding stdout.
        try:
            if sys.platform == "darwin":
                os.killpg(proc.pid, signal.SIGKILL)
            else:
                proc.kill()
        except ProcessLookupError:
            pass

    timer = threading.Timer(seconds, expire)
    timer.daemon = True
    timer.start()
    try:
        yield
    finally:
        timer.cancel()
        timer.join()
        if expired.is_set():
            raise TimeoutError("Codex CLI startup timed out")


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
    _deadline = time.monotonic() + seconds
    if not WINDOWS:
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
        args = f"& {quote(sys.executable)} -I -S -B -X utf8 {quote(script)} apply {turn}"
        if cwd:
            args += " --cwd " + quote(cwd)
        return "$OutputEncoding = [Text.UTF8Encoding]::new($false); '<JSON>' | " + args + " --payload -"
    import shlex
    args = "/usr/bin/python3 -I -S " + shlex.quote(str(script)) + " apply " + turn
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
