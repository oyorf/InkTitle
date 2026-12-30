"""Compatible entry point. Keep the ordinary Unix hook free of engine imports."""
import os
import sys

ROOT = os.path.dirname(os.path.realpath(__file__))
sys.path.insert(0, ROOT)
MAX = 8 << 20

def direct(path, op, raw):
    try:
        uid = os.getuid()
        meta = os.lstat(path)
        if meta.st_uid != uid or meta.st_mode != 0o100600:
            return
        with open(path, "rb") as f:
            if not os.path.samestat(meta, os.fstat(f.fileno())):
                return
            addr, root = f.read(4096).splitlines()
        if root != os.fsencode(ROOT) or not addr.startswith(b"/"):
            return
        folder, node = os.lstat(os.path.dirname(addr)), os.lstat(addr)
        if folder.st_uid != uid or folder.st_mode != 0o40700 or node.st_uid != uid or node.st_mode >> 12 != 12:
            return
        try:
            import _socket as socket
        except ImportError:
            import socket
        sock = socket.socket(socket.AF_UNIX)
        sock.settimeout(.25)
        sock.connect(addr)
    except (OSError, ValueError):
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

def run_hook(action):
    raw = sys.stdin.buffer.read()
    data = os.path.join(os.environ.get("CODEX_HOME") or os.path.expanduser("~/.codex"), "ink-title")
    msg = None
    if os.name == "posix" and len(raw) <= MAX:
        msg = direct(os.path.join(data, "inkd.sockpath"), b"H" if action == "hook" else b"S", raw)
    if msg is None and action == "stop" and os.name == "posix":
        import fast_stop
        fast_stop.signal(data, raw)
        msg = b"{}"
    if msg is None:
        import ipc
        msg = ipc.cold(action, raw)
    if msg is not None:
        sys.stdout.buffer.write(msg + b"\n")
        raise SystemExit(0)
    # No server accepted the submission. Preserve offline CLI compatibility.
    import organizer_core
    organizer_core._input_event = organizer_core.json.loads(raw)
    organizer_core.cli()

if __name__ != "__main__":
    import engine_core
    sys.modules[__name__] = engine_core
elif len(sys.argv) == 2 and sys.argv[1] in ("hook", "stop"):
    try:
        run_hook(sys.argv[1])
    except Exception:
        print("{}")
else:
    import organizer_core
    organizer_core.cli()
