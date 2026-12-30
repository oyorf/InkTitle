"""InkTitle naming service. Per Codex home, no login item, no network listener on Unix."""
import os
from pathlib import Path
import socket
import sys
from contextlib import contextmanager
import threading
import time

sys.path.insert(0, str(Path(__file__).resolve().parent))
import ipc
import journal
import runtime
import engine_core as m
from transport import SharedServer


IDLE_SECONDS = 900
CONNECTION_IDLE = 600


@contextmanager
def private_socket():
    if os.name=="nt":
        yield ("127.0.0.1",0)
        return
    folder = Path("/tmp") / ("inkd-" + os.urandom(14).hex())
    folder.mkdir(mode=0o700)
    address=folder / "socket"
    try:
        yield str(address)
    finally:
        address.unlink(missing_ok=True)
        folder.rmdir()


class ColdFollow:
    """No startup RPCs. The apply command still verifies live Desktop state."""
    local_follow = True


class Engine:
    defer_claim = True

    def __init__(self):
        self.guard = threading.Lock()
        self.connection_lock = threading.Lock()
        self.client = None
        self.tasks = {}
        self.service_id = os.urandom(16).hex()
        self.shutdown = threading.Event()
        self.last = time.monotonic()
        self.active = 0
        self.warming = None
        self.profile = None
        self.config = None

    def version(self):
        return tuple(m.file_version(m.HOME/name) for name in ("config.toml","auth.json"))

    def connection(self, rules):
        # Never hold the admission lock across process creation or RPCs.
        with self.connection_lock:
            if self.shutdown.is_set():
                raise RuntimeError("service stopping")
            version = self.version()
            if self.client and (self.client.closed.is_set() or self.config!=version):
                old, self.client = self.client, None
                old.__exit__()
            if self.client is None:
                client = SharedServer().__enter__()
                client.service_id = self.service_id
                self.config, self.profile = version, None
                self.client = client
                journal.trace(m.DATA,None,None,"connection",
                              "full" if len(client.startup_args)>12 else "base", round(client.ready_ms,3))
            profile = m.naming_revision(rules)
            if self.profile != profile:
                self.client.prewarm(rules)
                self.profile = profile
            return self.client

    def ensure_warm_connection(self):
        try:
            rules = m.rules()
            if rules["enabled"]:
                self.connection(rules)
            else:
                with self.connection_lock:
                    old,self.client = self.client,None
                    if old:
                        old.__exit__()
        except Exception as exc:
            journal.trace(m.DATA,None,None,"prewarm_error", type(exc).__name__)

    def warm(self):
        with self.guard:
            if self.warming and self.warming.is_alive():
                return
            self.warming = threading.Thread(target=self.ensure_warm_connection,daemon=True)
            self.warming.start()

    def launch(self, event, rules):
        key = event["ticket"]
        done = threading.Event()
        event["_ending"] = threading.Event()
        def work():
            try:
                client = self.connection(rules)
                m.early(event,client,rules)
            except Exception as exc:
                journal.trace(m.DATA,event["session_id"],event["turn_id"],"error",type(exc).__name__)
            finally:
                try:
                    m.release_ticket(event["session_id"],key)
                finally:
                    with self.guard:
                        self.tasks.pop(key,None)
                        self.last = time.monotonic()
                    done.set()
        with self.guard:
            self.tasks[key] = (done,event["_ending"])
            try:
                threading.Thread(target=work,daemon=True).start()
            except RuntimeError as exc:
                self.tasks.pop(key,None)
                raise OSError("worker unavailable") from exc

    def request(self,op,event):
        if op=="shutdown":
            with self.guard:
                if self.tasks or self.active>1:
                    return dict(busy=True)
                self.shutdown.set()
            return dict(stopped=True)
        if op=="ping":
            c = self.client
            return dict(pid=os.getpid(),version=m.VERSION,jobs=len(self.tasks),connected=bool(c and not c.closed.is_set()),
                        cli_pid=c.proc.pid if c else None)
        if (event.get("agent_type") or event.get("agent_id") or event.get("stop_hook_active")
                or event.get("hook_event_name")!=("UserPromptSubmit" if op=="hook" else "Stop")):
            return {}
        tid,turn = m.uid(event["session_id"]),m.uid(event["turn_id"])
        start = time.perf_counter_ns()
        received = m.stop_clock()
        rules = m.rules()
        if not rules["enabled"]:
            return {}
        if op=="stop":
            with self.guard:
                tasks = self.tasks.copy()
            result = m.stop(event,rules,waiters=tasks,received=received)
        elif op=="hook":
            client = self.client
            if not client or client.closed.is_set() or self.config!=self.version() or self.profile!=m.naming_revision(rules):
                self.warm()
                client = None
            if rules["naming_mode"]=="parallel":
                result = m.hook(event,self,rules,launch=lambda job:self.launch(job,rules))
            else:
                result = m.hook(event,client or ColdFollow(),rules)
        else:
            raise ValueError("unknown request")
        journal.trace(m.DATA,tid,turn,op,ms=round((time.perf_counter_ns()-start)/1e6,3))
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
        m.migrate_legacy()
        m.DATA.mkdir(mode=0o700,parents=True,exist_ok=True)
        endpoint = Path(ipc.ENDPOINT)
        key = os.urandom(32)
        unix = os.name != "nt"
        with socket.socket(socket.AF_UNIX if unix else socket.AF_INET) as listener, \
                private_socket() as address:
            with runtime.file_lock(m.DATA/".service.lock"):
                old = ipc.connect(ipc.endpoint())
                if old:
                    old.close()
                    return
                listener.bind(address)
                listener.listen(32)
                listener.settimeout(.5)
                m._service = True
                journal.start(m.DATA)
                ipc.publish(address if unix else listener.getsockname()[1],key)
                self.warm()
            try:
                while not self.shutdown.is_set():
                    with self.guard:
                        idle = not self.active and not self.tasks
                        if idle and self.client and time.monotonic()-self.last >= CONNECTION_IDLE:
                            with self.connection_lock:
                                old,self.client = self.client,None
                            if old:
                                threading.Thread(target=old.__exit__,daemon=True).start()
                        if idle and (time.monotonic()-self.last >= IDLE_SECONDS
                                     or not endpoint.exists() or not m.ROOT.is_dir()):
                            break
                    try:
                        sock, _ = listener.accept()
                    except socket.timeout:
                        client = self.client
                        if client:
                            client.expire()
                            if self.config!=self.version() or self.profile!=m.naming_revision(m.rules()):
                                self.warm()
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
                            Path(ipc.SOCKPATH).unlink(missing_ok=True)
                self.shutdown.set()
                with self.connection_lock:
                    if self.client:
                        self.client.__exit__()
                journal.shutdown()
                m._service = False


if __name__ == "__main__":
    Engine().serve()
