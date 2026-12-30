"""Private, bounded local IPC. One request and one response per connection."""
import hmac
import json
import os
import socket
import sys
import time

API = 2
MAX = 128 * 1024
ROOT = os.path.dirname(os.path.realpath(__file__))
DATA = os.path.join(os.environ.get("CODEX_HOME") or os.path.expanduser("~/.codex"), "ink-title")
ENDPOINT = os.path.join(DATA, "inkd-v2.json")


def exact(sock, length):
    chunks = bytearray()
    while len(chunks) < length:
        part = sock.recv(length-len(chunks))
        if not part:
            raise ConnectionError("closed IPC")
        chunks.extend(part)
    return bytes(chunks)


def mac(key, message):
    return hmac.digest(key, message, "sha256")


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
    sock = socket.socket(socket.AF_INET if isinstance(address, int) else socket.AF_UNIX)
    try:
        sock.settimeout(.25)
        sock.connect(("127.0.0.1",address) if isinstance(address, int) else address)
        nonce = os.urandom(32)
        sock.sendall(nonce)
        challenge = exact(sock, 32)
        key = bytes.fromhex(info["secret"])
        if not hmac.compare_digest(exact(sock,32), mac(key,nonce+challenge)):
            raise ConnectionError("wrong server")
        sock.sendall(mac(key,challenge+nonce))
        return sock
    except (OSError, ValueError, KeyError):
        sock.close()
        return None


def exchange(op, event, *, spawn=False):
    packet = json.dumps([op,event],ensure_ascii=False).encode()
    if len(packet) > MAX:
        return None
    sock = connect(endpoint())
    if not sock and spawn:
        import subprocess
        # A worker must never inherit the host's request pipes or per-turn identity.
        env = {k:v for k,v in os.environ.items() if k not in ("CODEX_THREAD_ID","CODEX_TURN_ID")}
        flags = dict(creationflags=subprocess.CREATE_NO_WINDOW) if os.name == "nt" else dict(start_new_session=True)
        try:
            child = subprocess.Popen([sys.executable,"-I","-B",os.path.join(ROOT,"inkd.py")],
                                     stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                                     stderr=subprocess.DEVNULL, env=env, cwd=ROOT, **flags)
        except OSError:
            return None
        until = time.monotonic()+1.15
        while time.monotonic()<until:
            sock = connect(endpoint())
            if sock or child.poll() is not None:
                break
            time.sleep(.012)
    if sock is None:
        return None
    with sock:
        try:
            sock.settimeout(5.9 if op=="stop" else 3.2)
            sock.sendall(len(packet).to_bytes(4,"big")+packet)
            size = int.from_bytes(exact(sock,4),"big")
            if not 0 < size <= MAX:
                raise ValueError("invalid IPC response")
            return json.loads(exact(sock,size))
        except (OSError,ValueError):
            # The service may already have accepted this event. No automatic replay.
            return {}


def dispatch(op, event):
    if event.get("agent_type") or event.get("agent_id") or event.get("stop_hook_active"):
        return {}
    if event.get("hook_event_name") != ("UserPromptSubmit" if op=="hook" else "Stop"):
        return {}
    payload = {k:event.get(k) for k in ("session_id","turn_id","hook_event_name","cwd")}
    if op == "hook":
        prompt = event.get("prompt") or ""
        if len(prompt)>24000:
            import signals
            prompt = signals.snippet(prompt, 12000) if not prompt.lstrip().startswith("# Files ") else prompt
        payload["prompt"] = prompt
    info = endpoint()
    if not info:
        try:
            with open(os.path.join(DATA,"rules.json"),encoding="utf8") as f:
                rules = json.load(f)
            if not rules.get("enabled",True):
                return {}
            if rules.get("naming_mode")=="follow" or rules.get("model") == "":
                return None
        except (OSError, ValueError):
            pass
    return exchange(op, payload, spawn=op=="hook")


def accept(sock, key):
    sock.settimeout(1)
    nonce = exact(sock,32)
    challenge = os.urandom(32)
    sock.sendall(challenge + mac(key,nonce+challenge))
    if not hmac.compare_digest(exact(sock,32), mac(key,challenge+nonce)):
        raise ConnectionError("wrong client")
    size = int.from_bytes(exact(sock,4),"big")
    if not 0 < size <= MAX:
        raise ValueError("invalid IPC request")
    return json.loads(exact(sock,size))
