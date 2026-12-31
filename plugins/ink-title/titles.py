"""The POSIX fast path uses only built-ins and _socket. Other paths load the regular CLI."""
import sys
MAX = 8 << 20
def direct(os, op, raw):
    try:
        home = os.environ.get(b"CODEX_HOME") or os.environ[b"HOME"] + b"/.codex"
        path = home + b"/ink-title/inkd.sockpath"
        uid = os.getuid()
        meta = os.lstat(path)
        if meta.st_uid != uid or meta.st_mode != 0o100600:
            return
        with open(path, "rb") as f:
            actual = os.fstat(f.fileno())
            if (actual.st_dev, actual.st_ino) != (meta.st_dev, meta.st_ino):
                return
            addr, root = f.read(4096).splitlines()
        if root+b"/titles.py" != __file__.encode(sys.getfilesystemencoding(),"surrogateescape"):
            import os as paths
            if root != paths.fsencode(paths.path.dirname(paths.path.realpath(__file__))):
                return
        if not addr.startswith(b"/"):
            return
        folder, node = os.lstat(addr.rpartition(b"/")[0]), os.lstat(addr)
        if folder.st_uid != uid or folder.st_mode != 0o40700 or node.st_uid != uid or node.st_mode >> 12 != 12:
            return
        import _socket
        sock = _socket.socket(_socket.AF_UNIX)
        sock.settimeout(.25)
        sock.connect(addr)
    except (ImportError, KeyError, OSError, ValueError):
        return
    try:
        sock.settimeout(5.9 if op == b"S" else 3.2)
        sock.sendall(op + len(raw).to_bytes(4, "big") + raw)
        def exact(n):
            out = bytearray()
            while len(out) < n:
                chunk = sock.recv(n-len(out))
                if not chunk:
                    raise ConnectionError()
                out.extend(chunk)
            return out
        size = int.from_bytes(exact(4), "big")
        if 0 < size <= MAX:
            return exact(size)
    except OSError:
        pass
    finally:
        sock.close()
    return b"{}"
def bootstrap():
    import os
    sys.path.insert(0, os.path.dirname(os.path.realpath(__file__)))

def run_hook(action):
    raw = sys.stdin.buffer.read()
    if "posix" in sys.builtin_module_names and action != "warm" and len(raw) <= MAX:
        import posix
        reply = direct(posix, b"H" if action == "hook" else b"S", raw)
        if reply is not None:
            sys.stdout.buffer.write(reply + b"\n")
            sys.stdout.buffer.flush()
            posix._exit(0)
    bootstrap()
    if action=="stop" and "posix" in sys.builtin_module_names:
        import fast_stop, os
        data=os.path.join(os.environ.get("CODEX_HOME") or os.path.expanduser("~/.codex"),"ink-title")
        fast_stop.signal(data, raw)
        return print("{}")
    import ipc
    ipc.dispatch_hook(action, raw)

if __name__ == "__main__" and len(sys.argv)==2 and sys.argv[1] in ("hook","stop","warm"):
    try:
        run_hook(sys.argv[1])
    except Exception:
        print("{}")
else:
    bootstrap()
    if __name__ == "__main__":
        import organizer_core
        organizer_core.cli()
    else:
        import engine_core
        sys.modules[__name__] = engine_core
