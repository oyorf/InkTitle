"""InkTitle naming service. Per Codex home, no login item, no network listener on Unix."""
import os
import sys

# Load the largest source unit before socket and threading on a cold -B start.
sys.path.insert(0, os.path.dirname(os.path.realpath(__file__)))
import engine_core as m
import _tomli  # Vendored for Python 3.9 and isolated (-I -S) hooks.
from pathlib import Path
from contextlib import contextmanager
import threading
import time
import json

import socket
import ipc
import journal
import runtime
from transport import SharedServer


IDLE_SECONDS = 900
CONNECTION_IDLE = 600
STREAM_FINISH_WAIT = .65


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


def connection_digest(path):
    with path.open("rb") as stream:
        config = _tomli.load(stream)
    def settings(table):
        return {k:v for k,v in table.items() if k in (
            "model", "model_provider", "oss_provider", "model_providers", "custom_models",
            "profile", "model_catalog_json", "service_tier", "base_url", "openai_base_url",
            "chatgpt_base_url", "auth", "api_key", "cli_auth_credentials_store",
            "forced_login_method", "forced_chatgpt_workspace_id", "network", "proxy")}
    selected = settings(config)
    profiles = config.get("profiles")
    if isinstance(profiles,dict):
        for name,value in profiles.items():
            if isinstance(value,dict) and (profile := settings(value)):
                selected.setdefault("profiles",{})[name] = profile
    # Keep only a digest, never credentials or unrelated Desktop preferences.
    return m.sha256(json.dumps(selected,sort_keys=True,default=str).encode()).digest()


def wait_for_job(done, rules, received):
    if not rules["wait_for_title"] or done.is_set():
        return
    deadline = received + m.STOP_WAIT
    version = m.naming_revision(rules)
    while not done.is_set():
        current = m.rules()
        if not current["wait_for_title"] or m.naming_revision(current)!=version:
            break
        remaining = deadline - m.stop_clock()
        if remaining<=0 or done.wait(min(.2,remaining)):
            break


class EndSignal(threading.Event):
    """Bridge a per-ticket Stop to a native filesystem wait."""
    def __init__(self):
        super().__init__()
        self.lock = threading.Lock()
        self.notify = None

    @contextmanager
    def subscribe(self, notify):
        with self.lock:
            self.notify = notify
        try:
            yield
        finally:
            with self.lock:
                self.notify = None

    def set(self):
        with self.lock:
            if not self.is_set():
                super().set()
                if self.notify:
                    self.notify()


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
        self.config_lock = threading.Lock()
        self.config_stamp = self.config_digest = None
        self.snippets = {}

    def version(self):
        path = m.HOME/"config.toml"
        with self.config_lock:
            stamp = m.file_version(path)
            if stamp != self.config_stamp:
                try:
                    digest = connection_digest(path) if stamp else None
                except (OSError,ValueError,RecursionError):
                    # A partial rewrite is not a reason to kill a live connection.
                    # Retry on the next check, even if the stat tuple is unchanged.
                    pass
                else:
                    self.config_stamp, self.config_digest = stamp, digest
            return self.config_digest, m.file_version(m.HOME/"auth.json")

    def connection(self, rules, *, prewarm=False):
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
            if self.profile != profile or (prewarm and not self.client.spare):
                self.client.prewarm(rules)
                self.profile = profile
            return self.client

    def ensure_warm_connection(self):
        try:
            rules = m.rules()
            if rules["enabled"]:
                self.connection(rules,prewarm=True)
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
        event["_ending"] = EndSignal()
        event.pop("_final_ready",None)
        event["_classified"] = threading.Event()
        event.pop("_evidence",None)
        event.pop("_snippet",None)
        identity = (event["session_id"],event["turn_id"])
        def work():
            try:
                client = self.connection(rules)
                m.early(event,client,rules)
                state = m.session_state(identity[0])
                if m.can_refine(state,identity[1]) and event.get("_snippet"):
                    key_id, latest = event["_snippet"]
                    with self.guard:
                        m._remember(self.snippets,(*identity,key_id),latest,limit=64)
            except Exception as exc:
                journal.trace(m.DATA,event["session_id"],event["turn_id"],"error",type(exc).__name__)
            finally:
                event["_classified"].set()
                try:
                    m.release_ticket(event["session_id"],key)
                finally:
                    with self.guard:
                        self.tasks.pop(key,None)
                        self.last = time.monotonic()
                    done.set()
        with self.guard:
            self.tasks[key] = (done,event["_ending"],identity,event)
            try:
                threading.Thread(target=work,daemon=True).start()
            except RuntimeError as exc:
                self.tasks.pop(key,None)
                raise OSError("worker unavailable") from exc

    def launch_refine(self, tid, turn, cwd, raw_answer, rules, *, original, submission=None):
        key = ("final",tid,turn,original.get("request_key"))
        done = threading.Event()
        def work():
            try:
                client = self.connection(rules)
                answer = raw_answer
                if submission and original.get("attachment_pending"):
                    # Only the submit worker can classify the pending ticket.
                    if not original.get("job"):
                        submission["_classified"].wait()
                    claimed = m.session_state(tid)
                    if claimed.get("ticket")==original.get("ticket"):
                        with self.guard:
                            active = self.tasks.get(claimed["ticket"])
                        if claimed.get("preemptible_attachment"):
                            # A managed thread may already be decoding its verdict.
                            # Finish that stream if close, preserving assessment and
                            # lease. Never defer first-title or no-wait takeovers.
                            if (active and rules["wait_for_title"] and claimed.get("written")
                                    and getattr(client,"warm_protocol",False) is True
                                    and client.streaming_job(claimed["job"])):
                                journal.trace(m.DATA,tid,turn,"finishing_stream")
                                active[0].wait(min(STREAM_FINISH_WAIT,m.STOP_WAIT))
                            answer = m.preempt_early(client,rules,tid,turn,claimed,submission,raw_answer)
                            if active and submission.get("_final_ready"):
                                active[0].wait()
                        elif active and claimed.get("preemptible_attachment") is False:
                            # Stop arrived before classification. Let the text worker
                            # commit its only request. The hook has its own deadline.
                            active[0].wait()
                state = m.session_state(tid)
                if m.can_refine(state,turn) and state.get("request_key")==original.get("request_key"):
                    evidence = submission.get("_evidence") if submission and state.get("preempted") else None
                    # The matching Stop and current request identify the live turn.
                    # An empty caption is valid for an image-only submission.
                    request = state.get("request_key")
                    with self.guard:
                        latest = self.snippets.pop((tid,turn,request),None)
                    if submission and submission.get("_snippet"):
                        source, text = submission["_snippet"]
                        if source==request:
                            latest = text
                    m.refine_turn(client,rules,tid,turn,cwd,answer,evidence=evidence,
                                  submitted=(request,latest) if latest is not None else None)
            except m.Superseded:
                pass
            except Exception as exc:
                journal.trace(m.DATA,tid,turn,"refine_error",type(exc).__name__)
            finally:
                journal.trace(m.DATA,tid,turn,"refine_done")
                with self.guard:
                    self.tasks.pop(key,None)
                    self.last = time.monotonic()
                done.set()
        with self.guard:
            if key in self.tasks:
                return self.tasks[key][0]
            self.tasks[key] = (done,done)
            try:
                threading.Thread(target=work,daemon=True).start()
            except RuntimeError:
                self.tasks.pop(key,None)
                raise
        return done

    def request(self,op,event):
        if op=="shutdown":
            with self.guard:
                if self.tasks or self.active>1:
                    return dict(busy=True)
                self.shutdown.set()
            return dict(stopped=True)
        if op=="warm":
            rules=m.rules()
            if rules["enabled"] and rules["naming_mode"]=="parallel":
                self.warm()
                source="panel" if event.get("source")=="panel" else "session"
                journal.trace(m.DATA,None,None,"warm",source)
            return {}
        if op=="ping":
            c = self.client
            return dict(pid=os.getpid(),version=m.VERSION,jobs=len(self.tasks),connected=bool(c and not c.closed.is_set()),
                        cli_pid=c.proc.pid if c else None,spare=bool(c and c.spare))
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
            journal.trace(m.DATA,tid,turn,"stop_received")
            with self.guard:
                tasks = self.tasks.copy()
            state = m.session_state(tid)
            active = tasks.get(state.get("ticket"))
            submission = active[3] if active and len(active)>3 and active[2]==(tid,turn) else None
            answer = event.get("last_assistant_message") or ""
            same = rules["naming_mode"]=="parallel" and state.get("turn")==turn and not state.get("locked")
            if submission and submission.get("_final_ready"):
                # T0 has a final verdict. Stop releases the same worker, even
                # when the attachment was eligible for preemption during inference.
                active[1].set()
                wait_for_job(active[0],rules,received)
                result = {}
            elif same and submission and state.get("preemptible_attachment") is False:
                active[1].set()
                if not state.get("issued") and not state.get("attempted"):
                    wait_for_job(active[0],rules,received)
                result = {}
            elif same and (m.can_refine(state,turn) or state.get("attachment_pending")):
                for task in tasks.values():
                    if len(task)>2 and task[2]==(tid,turn):
                        task[1].set()
                done = self.launch_refine(tid,turn,state.get("cwd",""),answer,rules,
                                          original=state,submission=submission)
                wait_for_job(done,rules,received)
                result = {}
            else:
                result = m.stop(event,rules,waiters=tasks,received=received)
            if same:
                m.restore_initial(lambda:self.connection(rules),rules,tid,turn)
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
