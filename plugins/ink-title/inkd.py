"""InkTitle naming service. Per Codex home, no login item, no network listener on Unix."""
import os
from pathlib import Path
import socket
import sys
import tempfile
import threading
import time

sys.path.insert(0, str(Path(__file__).resolve().parent))
import ipc
import journal
import runtime
import titles as m
from transport import SharedServer


IDLE_SECONDS = 900
CONNECTION_IDLE = 90


class Engine:
    def __init__(self):
        self.guard = threading.RLock()
        self.client = None
        self.tasks = {}
        self.shutdown = threading.Event()
        self.last = time.monotonic()
        self.active = 0
        self.boot = None

    def version(self):
        return tuple(m.file_version(m.HOME / name) for name in ("config.toml", "auth.json"))

    def connection(self):
        with self.guard:
            if self.client and self.active <= 1 and not self.tasks and (self.client.closed.is_set()
                    or self.config != self.version() or time.monotonic() - self.opened > 600):
                self.client.__exit__()
                self.client = None
            if self.client is None:
                self.client = SharedServer().__enter__()
                self.client.service_id = os.urandom(16).hex()
                self.config = self.version()
                self.opened = time.monotonic()
                journal.trace(m.DATA,None,None,"connection","opened")
            return self.client

    def launch(self, event, client, rules):
        key = event["ticket"]
        done = threading.Event()
        event["_ending"] = threading.Event()
        def work():
            try:
                m.early(event, client, rules)
            except Exception as exc:
                journal.trace(m.DATA,event["session_id"],event["turn_id"],"error",type(exc).__name__)
            finally:
                try:
                    m.release_ticket(event["session_id"], key)
                finally:
                    with self.guard:
                        self.tasks.pop(key, None)
                        self.last = time.monotonic()
                    done.set()
        with self.guard:
            self.tasks[key] = (done,event["_ending"])
            try:
                threading.Thread(target=work, daemon=True).start()
            except RuntimeError as exc:
                self.tasks.pop(key, None)
                raise OSError("worker unavailable") from exc

    def submit(self, event, rules):
        client = self.connection()
        return m.hook(event,client,rules,launch=lambda job:self.launch(job,client,rules))

    def first_submission(self, event, rules, ready):
        # The caller has already delivered the full event. Never reply to a
        # follow-mode hook this way: its additionalContext is synchronous.
        try:
            if m.naming_revision(m.rules()) == m.naming_revision(rules):
                self.submit(event,rules)
        except Exception as exc:
            journal.trace(m.DATA,event["session_id"],event["turn_id"],"error",type(exc).__name__)
        finally:
            with self.guard:
                self.boot = None
                self.active -= 1
                self.last = time.monotonic()
            ready.set()

    def request(self, op, event):
        if op=="shutdown":
            with self.guard:
                if self.tasks or self.active > 1:
                    return dict(busy=True)
                self.shutdown.set()
            return dict(stopped=True)
        if op=="ping":
            return dict(pid=os.getpid(), version=m.VERSION, jobs=len(self.tasks),
                        connected=bool(self.client and not self.client.closed.is_set()))
        tid = m.uid(event["session_id"])
        turn = m.uid(event["turn_id"])
        start = time.monotonic()
        received = m.stop_clock()
        rules = m.rules()
        if not rules["enabled"]:
            return {}
        with self.guard:
            ready = self.boot
            if (op=="hook" and not ready and not self.client and rules["naming_mode"]=="parallel"
                    and rules["wait_for_title"] and not m.state_path(tid).exists()):
                self.boot = threading.Event()
                self.active += 1
                try:
                    threading.Thread(target=self.first_submission,
                                     args=(event,rules,self.boot),daemon=True).start()
                except RuntimeError:
                    self.active -= 1
                    self.boot = None
                else:
                    journal.trace(m.DATA,tid,turn,"hook","cold",round((time.monotonic()-start)*1000))
                    return {}
        if ready:
            ready.wait(3)
        if op=="stop":
            with self.guard:
                tasks = self.tasks.copy()
            result = m.stop(event,rules,waiters=tasks,received=received)
        elif op=="hook":
            result = self.submit(event,rules)
        else:
            raise ValueError("unknown request")
        journal.trace(m.DATA,tid,turn,op,ms=round((time.monotonic()-start)*1000))
        return result

    def handle(self, sock, key):
        with sock:
            try:
                op, event = ipc.accept(sock, key)
                try:
                    reply = self.request(op,event)
                except Exception as exc:
                    journal.trace(m.DATA, None, None,"error", type(exc).__name__)
                    reply = {}
                packet = m.dump(reply).encode()
                sock.sendall(len(packet).to_bytes(4,"big")+packet)
            except (ValueError, TypeError, OSError):
                pass
            finally:
                with self.guard:
                    self.active -= 1
                    self.last = time.monotonic()

    def serve(self):
        os.umask(0o077)
        m.DATA.mkdir(mode=0o700,parents=True,exist_ok=True)
        endpoint = Path(ipc.ENDPOINT)
        key = os.urandom(32)
        unix = os.name != "nt"
        with socket.socket(socket.AF_UNIX if unix else socket.AF_INET) as listener, \
                tempfile.TemporaryDirectory(prefix="ink-",dir="/tmp" if unix else None) as tmp:
            with runtime.file_lock(m.DATA/".service.lock"):
                old = ipc.connect(ipc.endpoint())
                if old:
                    old.close()
                    return
                address = str(Path(tmp)/"socket") if unix else ("127.0.0.1",0)
                listener.bind(address)
                listener.listen(32)
                listener.settimeout(.5)
                m.save(endpoint,dict(root=ipc.ROOT,api=ipc.API,secret=key.hex(),
                                     address=address if unix else listener.getsockname()[1]))
            try:
                while not self.shutdown.is_set():
                    with self.guard:
                        idle = not self.active and not self.tasks
                        if idle and self.client and time.monotonic()-self.last >= CONNECTION_IDLE:
                            self.client.__exit__()
                            self.client = None
                        if idle and (time.monotonic()-self.last >= IDLE_SECONDS
                                     or not endpoint.exists() or not m.ROOT.is_dir()):
                            break
                    try:
                        sock, _ = listener.accept()
                    except socket.timeout:
                        continue
                    with self.guard:
                        if self.shutdown.is_set() or self.active >= 32:
                            sock.close()
                            continue
                        self.active += 1
                    threading.Thread(target=self.handle,args=(sock,key),daemon=True).start()
            finally:
                if endpoint.is_file():
                    with runtime.file_lock(m.DATA/".service.lock"):
                        if endpoint.exists() and m.read(endpoint).get("secret")==key.hex():
                            endpoint.unlink()
                if self.client:
                    self.client.__exit__()


if __name__ == "__main__":
    Engine().serve()
