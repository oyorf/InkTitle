"""One framed request per connection. The POSIX hot client lives in titles.py."""
import json
import os
import socket
import sys
import time

API = 3
MAX = 8 << 20
ROOT = os.path.dirname(os.path.realpath(__file__))
DATA = os.path.join(os.environ.get("CODEX_HOME") or os.path.expanduser("~/.codex"), "ink-title")
ENDPOINT = os.path.join(DATA, "inkd-v2.json")
SOCKPATH = os.path.join(DATA, "inkd.sockpath")
OPS = {b"H":"hook", b"S":"stop", b"P":"ping", b"W":"warm", b"X":"shutdown"}


def exact(sock, length):
    chunks = bytearray()
    while len(chunks) < length:
        part = sock.recv(length-len(chunks))
        if not part:
            raise ConnectionError("closed IPC")
        chunks.extend(part)
    return bytes(chunks)


def endpoint():
    try:
        with open(ENDPOINT, encoding="utf8") as f:
            info = json.load(f)
        if info["root"] == ROOT and info["api"] == API:
            return info
    except (OSError, ValueError, KeyError, TypeError):
        pass


def connect(info):
    if not info:
        return None
    address = info["address"]
    windows = os.name=="nt"
    if windows != isinstance(address,int):
        return None
    sock = socket.socket(socket.AF_INET if windows else socket.AF_UNIX)
    try:
        if not windows:
            folder = os.lstat(os.path.dirname(address))
            if folder.st_uid != os.getuid() or folder.st_mode != 0o40700 or os.lstat(address).st_uid != os.getuid():
                raise PermissionError("invalid IPC directory")
        sock.settimeout(.25)
        sock.connect(("127.0.0.1",address) if windows else address)
        return sock
    except (OSError,ValueError,TypeError):
        sock.close()
        return None


def launch():
    import subprocess
    env = {k:v for k,v in os.environ.items() if k not in ("CODEX_THREAD_ID","CODEX_TURN_ID")}
    flags = dict(creationflags=subprocess.CREATE_NO_WINDOW) if os.name=="nt" else dict(start_new_session=True)
    child = subprocess.Popen([sys.executable,"-I","-S","-B",os.path.join(ROOT,"inkd.py")],
                             stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                             stderr=subprocess.DEVNULL, env=env, cwd=ROOT, **flags)
    until = time.monotonic()+1.15
    delay = .002
    while time.monotonic()<until:
        time.sleep(delay)
        delay = min(.012,delay*1.6)
        info = endpoint()
        sock = connect(info)
        if sock or child.poll() is not None:
            return info,sock
    return None,None


def mac(key, message):
    import hmac
    return hmac.digest(key, message, "sha256")


def send(op, raw, spawn):
    if len(raw)>MAX:
        return None
    info = endpoint()
    sock = connect(info)
    if not sock and spawn:
        try:
            info,sock = launch()
        except OSError:
            return None
    if not sock:
        return None
    with sock:
        try:
            code = next(k for k,v in OPS.items() if v==op)
            packet = code + len(raw).to_bytes(4,"big") + raw
            if os.name=="nt":
                nonce = int(time.time()).to_bytes(8,"big")+os.urandom(24)
                packet = nonce + mac(bytes.fromhex(info["secret"]),nonce+code+raw) + packet
            sock.settimeout(5.9 if op=="stop" else 3.2)
            sock.sendall(packet)
            size = int.from_bytes(exact(sock,4),"big")
            if not 0<size<=MAX:
                raise ValueError("invalid IPC response")
            return exact(sock,size)
        except (OSError,ValueError):
            return b"{}"


def exchange(op, event, *, spawn=False):
    reply = send(op,json.dumps(event,ensure_ascii=False).encode(),spawn)
    return json.loads(reply) if reply else None


def request_warm(source):
    # The warm entry carries no prompt or transcript and cannot start a turn.
    try:
        path = os.path.join(DATA,"rules.json")
        if os.path.isfile(path):
            with open(path,encoding="utf8") as f:
                rules = json.load(f)
            if (not rules.get("enabled",True) or rules.get("naming_mode","parallel") != "parallel"
                    or rules.get("model")==""):
                return
        return exchange("warm",{"source":source},spawn=True)
    except (OSError,ValueError,TypeError,AttributeError):
        return


def session_start(raw):
    event=json.loads(raw)
    if (event.get("hook_event_name")=="SessionStart" and not event.get("agent_id")
            and not event.get("agent_type") and event.get("source") in ("startup","resume","clear","fork")):
        request_warm("session")


def cold(op, raw):
    if op=="hook":
        try:
            with open(os.path.join(DATA,"rules.json"),encoding="utf8") as f:
                if not json.load(f).get("enabled",True):
                    return b"{}"
        except (OSError,ValueError):
            pass
    reply = send(op,raw,op=="hook")
    if reply is None and op=="stop":
        import fast_stop
        fast_stop.signal(DATA,raw)
        return b"{}"
    return reply


def verify_nonce(key, nonce, tag, code, data):
    import hmac
    if abs(int.from_bytes(nonce[:8],"big")-time.time())>30 or not hmac.compare_digest(tag,mac(key,nonce+code+data)):
        raise ConnectionError("invalid client")
    with _lock:
        now = time.monotonic()
        while _seen and next(iter(_seen.values()))<now-65:
            _seen.pop(next(iter(_seen)))
        if nonce in _seen or len(_seen)>=8192:
            raise ConnectionError("expired IPC request")
        _seen[nonce] = now


import _thread
_lock = _thread.allocate_lock()
_seen = {}


def accept(sock, key):
    sock.settimeout(1)
    if os.name=="nt":
        nonce, tag = exact(sock,32),exact(sock,32)
    elif hasattr(sock,"getpeereid") and sock.getpeereid()[0]!=os.getuid():
        raise ConnectionError("invalid peer")
    elif hasattr(socket,"SO_PEERCRED"):
        import struct
        if struct.unpack("3i",sock.getsockopt(socket.SOL_SOCKET,socket.SO_PEERCRED,12))[1]!=os.getuid():
            raise ConnectionError("invalid peer")
    code = exact(sock,1)
    size = int.from_bytes(exact(sock,4),"big")
    if code not in OPS or not 0<size<=MAX:
        raise ConnectionError("invalid IPC request")
    data = exact(sock,size)
    if os.name=="nt":
        verify_nonce(key,nonce,tag,code,data)
    event = json.loads(data)
    if not isinstance(event,dict):
        raise ValueError("invalid event")
    return OPS[code],event


def publish(address,key):
    from engine_core import save, Path
    save(Path(ENDPOINT),dict(root=ROOT,api=API,secret=key.hex(),address=address))
    if os.name!="nt":
        tmp=SOCKPATH+"."+os.urandom(10).hex()
        try:
            with os.fdopen(os.open(tmp,os.O_WRONLY|os.O_CREAT|os.O_EXCL,0o600),"wb") as f:
                f.write(os.fsencode(address)+b"\n"+os.fsencode(ROOT)+b"\n")
            os.replace(tmp,SOCKPATH)
        finally:
            if os.path.exists(tmp):
                os.unlink(tmp)


def dispatch_hook(action, raw):
    if action == "warm":
        return session_start(raw)
    reply = cold(action,raw)
    if reply is not None:
        return sys.stdout.buffer.write(reply + b"\n")
    import organizer_core
    organizer_core._input_event = organizer_core.json.loads(raw)
    organizer_core.cli()
