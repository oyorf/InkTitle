"""One initialized Codex connection per naming service, with independent reply streams."""
from collections import OrderedDict
import os
import json
import queue
import threading
import time

import engine_core as m


BASE_ARGS = [item for name in ("hooks", "plugins", "apps", "shell_tool", "unified_exec", "multi_agent")
             for item in ("--disable", name)]
STRIPPED_APP_SERVER_ARGS = ["-c", "mcp_servers={}", "-c", 'web_search="disabled"', *BASE_ARGS,
                            "--disable", "memories", "--disable", "shell_snapshot",
                            "--disable", "browser_use", "--disable", "computer_use"]
_PROBE_CACHE = {}


class WarmNamerSlot:
    __slots__ = ("tid", "key", "created", "uses")

    def __init__(self, tid, key):
        self.tid = tid
        self.key = key
        self.created = time.monotonic()
        self.uses = 0


class SharedServer(m.Server):
    warm_protocol = True
    max_size, max_turns, ttl = 4, 6, 300

    def __init__(self):
        super().__init__(load_settings=True)
        self.guard = threading.Lock()
        self.pending = {}
        self.streams = {}
        self.reader = None
        self.closed = threading.Event()
        self.pool_lock = threading.Condition()
        self.warm_threads = OrderedDict()
        self.spare = None
        self.profile = None
        self.filling = False
        self.visual_in_use = 0
        self.generations = {}
        self.streaming = {}
        self.leases = {}
        self.closing = False
        self.startup_args = STRIPPED_APP_SERVER_ARGS

    def skip_probe(self):
        st = os.stat(self.cli)
        self.binary = [self.cli, st.st_ino, st.st_mtime_ns, st.st_size]
        path = m.DATA / "cli-cache.json"
        if _PROBE_CACHE.get(path) == self.binary:
            return True
        try:
            if m.read(path).get("binary") == self.binary:
                _PROBE_CACHE[path] = self.binary
                return True
        except (ValueError, OSError, AttributeError):
            pass
        return False

    def _open(self, budget):
        start = time.monotonic()
        self.startup_args = STRIPPED_APP_SERVER_ARGS
        try:
            super()._open(budget)
        except (OSError,RuntimeError,ValueError,TimeoutError):
            # Retry only an initialization failure before a thread exists.
            if self.api or self.proc is None or time.monotonic()-start >= budget-.1:
                raise
            super().__exit__()
            self.startup_args = BASE_ARGS
            super()._open(budget-(time.monotonic()-start))
        self.ready_ms = (time.monotonic()-start)*1000
        path = m.DATA/"cli-cache.json"
        if _PROBE_CACHE.get(path) != self.binary:
            _PROBE_CACHE[path] = self.binary
            try:
                m.save(path, {"binary":self.binary})
            except OSError:
                pass


    def __enter__(self):
        super().__enter__()
        if self.watchdog:
            self.watchdog.cancel()
        self.reader = threading.Thread(target=self.pump, daemon=True)
        self.reader.start()
        return self

    def pump(self):
        try:
            for line in self.proc.stdout:
                obj = json.loads(line)
                with self.guard:
                    if "method" not in obj:
                        channel = self.pending.get(obj.get("id"))
                    elif obj.get("method")=="item/agentMessage/delta":
                        params = obj.get("params") or {}
                        tid = params.get("threadId")
                        if tid in self.streams:
                            # Remember only the turn ID, never retain partial text.
                            self.streaming[tid] = params.get("turnId")
                        continue
                    elif obj.get("method") in ("item/completed", "turn/completed"):
                        channel = self.streams.get((obj.get("params") or {}).get("threadId"))
                    else:
                        channel = None
                    if channel is not None:
                        channel.put(obj)
        except (ValueError, OSError):
            pass
        finally:
            with self.guard:
                self.closed.set()
                for target in [*self.pending.values(), *self.streams.values()]:
                    target.put(None)

    def call(self, method, **params):
        if self.reader is None:
            return super().call(method, **params)
        channel = queue.Queue()
        with self.guard:
            if self.closed.is_set():
                raise RuntimeError("Codex disconnected")
            self.seq += 1
            seq = self.seq
            self.send(dict(id=seq, method=method, params=params))
            self.pending[seq] = channel
        try:
            result = channel.get(timeout=4)
            if result is None:
                raise RuntimeError("Codex disconnected")
            if "error" in result:
                raise RuntimeError(method + " " + result["error"]["message"])
            return result["result"]
        except queue.Empty as exc:
            self.closed.set()
            raise TimeoutError(method) from exc
        finally:
            with self.guard:
                self.pending.pop(seq, None)

    def notify_request(self, method, **params):
        with self.guard:
            self.seq += 1
            try:
                self.send(dict(id=self.seq, method=method, params=params))
            except (OSError, ValueError):
                self.closed.set()

    def _new_slot(self, key, instructions):
        tid = self.call("thread/start", ephemeral=True, isolatedDynamicTools=True, environments=[],
                        model=key[0], baseInstructions=instructions, developerInstructions="")["thread"]["id"]
        return WarmNamerSlot(tid, key)

    def _discard(self, slots):
        for slot in slots:
            if slot and not self.closed.is_set():
                self.notify_request("thread/unsubscribe", threadId=slot.tid)

    def _expire_locked(self, profile):
        now = time.monotonic()
        retired = []
        for target, slot in list(self.warm_threads.items()):
            if slot.key != profile or now-slot.created >= self.ttl:
                retired.append(self.warm_threads.pop(target))
        if self.spare and (self.spare.key != profile or now-self.spare.created >= self.ttl):
            retired.append(self.spare)
            self.spare = None
        return retired

    def expire(self):
        with self.pool_lock:
            retired = self._expire_locked(self.profile)
        self._discard(retired)

    def prewarm(self, rules):
        model, effort, custom = m.resolve_effective_model(rules,self.models,self.config)
        enabled = rules["enabled"] and model and not (custom or self.config["is_third_party"])
        key = (model,effort,m.naming_revision(rules)) if enabled else None
        with self.pool_lock:
            self.profile = key
            retired = self._expire_locked(key)
        self._discard(retired)
        if key:
            self._refill(key, m.naming_instructions(rules))

    def _refill(self, key, instructions):
        # No user data enters a spare. Never return a used thread to this slot.
        with self.pool_lock:
            if self.closing or self.filling or self.visual_in_use or self.spare or key != self.profile:
                return
            self.filling = True
        def fill():
            slot = None
            try:
                slot = self._new_slot(key, instructions)
                if getattr(self, "service_id", None):
                    m.journal.trace(m.DATA,None,None,"spare_created",m.sha256(slot.tid.encode()).hexdigest()[:16])
            except (OSError,RuntimeError,ValueError,KeyError):
                pass
            finally:
                with self.pool_lock:
                    self.filling = False
                    self.pool_lock.notify_all()
                    if not self.closing and self.profile == key and not self.spare:
                        self.spare, slot = slot, None
                self._discard([slot])
        try:
            threading.Thread(target=fill,daemon=True).start()
        except RuntimeError:
            with self.pool_lock:
                self.filling = False
                self.pool_lock.notify_all()

    def _checkout_oneshot(self, key, instructions):
        # Only the worker may wait. Do not take or replace a text lease.
        retired = None
        with self.pool_lock:
            if not self.spare and self.filling:
                if not self.pool_lock.wait_for(lambda: not self.filling or self.closing, timeout=.3):
                    # Do not race the in-flight thread/start with a second cold
                    # connection. Let this request use the answer fallback.
                    raise TimeoutError("spare not ready")
            if self.closing:
                raise RuntimeError("service stopping")
            slot, self.spare = self.spare, None
            if slot and (slot.key != key or time.monotonic()-slot.created >= self.ttl):
                retired, slot = slot, None
            self.visual_in_use += 1
        try:
            if retired:
                self._discard([retired])
            return slot or self._new_slot(key, instructions)
        except BaseException:
            with self.pool_lock:
                self.visual_in_use -= 1
            raise

    def streaming_job(self, job):
        with self.guard:
            active = self.generations.get(job)
            return bool(active and self.streaming.get(active[0])==active[1])

    def interrupt_job(self, job):
        # Only cancel the exact native turn, never a replacement in the same chat.
        with self.guard:
            active = self.generations.pop(job, None)
        if active:
            tid, turn, messages, target, source = active
            self.notify_request("turn/interrupt", threadId=tid, turnId=turn)
            m.journal.trace(m.DATA,target,source,"interrupt","preempt")
            messages.put(m.Superseded)

    def _checkout(self, target, key, instructions, *, refill=True):
        token = object()
        if not target:
            return self._new_slot(key,instructions), token, "single"
        with self.pool_lock:
            self.profile = key
            retired = self._expire_locked(key)
            self.leases[target] = token
            slot = self.warm_threads.pop(target,None)
            source = "reuse" if slot else "new"
            if not slot and self.filling and not self.spare:
                # Worker only. Prefer the clean thread already being created
                # to competing cold starts. No admission lock is held.
                self.pool_lock.wait_for(lambda: not self.filling or self.closing, timeout=.12)
            if not slot and self.spare and self.spare.key == key:
                slot, self.spare = self.spare, None
                source = "spare"
        self._discard(retired)
        try:
            slot = slot or self._new_slot(key,instructions)
        except BaseException:
            with self.pool_lock:
                if self.leases.get(target) is token:
                    self.leases.pop(target)
            raise
        if refill:
            self._refill(key,instructions)
        return slot,token,source

    def _release(self, target, slot, token, success):
        retired = []
        with self.pool_lock:
            owner = target and self.leases.get(target) is token
            if owner:
                self.leases.pop(target)
            if (owner and success and not self.closing and self.profile==slot.key
                    and slot.uses < self.max_turns and time.monotonic()-slot.created < self.ttl):
                self.warm_threads[target] = slot
                while len(self.warm_threads)>self.max_size:
                    retired.append(self.warm_threads.popitem(last=False)[1])
            else:
                retired.append(slot)
        self._discard(retired)

    def infer(self, model, effort, instructions, prompt, schema, timeout, check, *,
              target_tid=None, rules_key=None, images=None, source_turn=None):
        check()
        key = (model,effort,rules_key)
        takeover = getattr(check,"takeover",False) is True
        if images:
            slot = self._checkout_oneshot(key, instructions)
            source = "oneshot_image"
        else:
            slot,token,source = self._checkout(target_tid,key,instructions,refill=not takeover)
        tid = slot.tid
        slot.uses += 1
        success = False
        if target_tid:
            m.journal.trace(m.DATA,target_tid,source_turn,"slot",source)
        messages = queue.Queue()
        with self.guard:
            self.streams[tid] = messages
        turn = None
        job = getattr(check,"job",None)
        registered = False
        try:
            check()
            inputs = m.model_inputs(prompt, images)
            if target_tid:
                # Record only transport metadata. Never persist input, file paths or the provider thread ID.
                m.journal.trace(m.DATA,target_tid,source_turn,"wire",m.dump(dict(
                    slot=m.sha256(tid.encode()).hexdigest()[:16],
                    images=[i["detail"] for i in inputs if i["type"]=="localImage"],
                    redacted="[REDACTED]" in prompt)))
            turn = self.call("turn/start", threadId=tid, input=inputs,
                             effort=effort or None, summary="none", outputSchema=schema)["turn"]["id"]
            if job:
                with self.guard:
                    self.generations[job] = (tid,turn,messages,target_tid,source_turn)
                registered = True
            until = time.monotonic() + timeout
            text = ""
            while True:
                check()
                left = until - time.monotonic()
                if left <= 0:
                    raise TimeoutError("模型生成超时")
                try:
                    msg = messages.get(timeout=min(m.POLL_SECONDS, left))
                except queue.Empty:
                    continue
                if msg is m.Superseded:
                    raise m.Superseded
                if msg is None:
                    raise RuntimeError("Codex disconnected")
                params = msg["params"]
                if msg["method"] == "item/completed" and params.get("turnId") == turn:
                    item = params["item"]
                    if item["type"] == "agentMessage":
                        text = item["text"]
                elif msg["method"] == "turn/completed" and params["turn"]["id"] == turn:
                    turn = None
                    if params["turn"]["status"] != "completed":
                        raise RuntimeError("标题生成未完成")
                    parsed = json.loads(m._strip_json_fences(text))
                    check()
                    if schema and (not isinstance(parsed,dict) or type(parsed.get("should_update")) is not bool
                                   or any(type(parsed.get(k, False)) is not bool for k in ("grounded","needs_followup"))
                                   or set(parsed)-set(schema["properties"])):
                        raise ValueError("invalid response schema")
                    success = True
                    return parsed
        finally:
            with self.guard:
                already_cancelled = registered and self.generations.pop(job,None) is None
                self.streams.pop(tid, None)
                self.streaming.pop(tid, None)
            if turn and not already_cancelled:
                self.notify_request("turn/interrupt", threadId=tid, turnId=turn)
                if job:
                    m.journal.trace(m.DATA,target_tid,source_turn,"interrupt","cancel")
            if images:
                self._discard([slot])
                m.journal.trace(m.DATA,target_tid,source_turn,"discard","oneshot_image")
                with self.pool_lock:
                    self.visual_in_use -= 1
                self._refill(key,instructions)
            else:
                self._release(target_tid,slot,token,success and not already_cancelled)
                if takeover:
                    self._refill(key,instructions)

    def __exit__(self, *args):
        if self.reader is None:
            return super().__exit__(*args)
        with self.pool_lock:
            self.closing = True
            self.warm_threads.clear()
            self.spare = None
        try:
            self.proc.stdin.close()
        except OSError:
            pass
        try:
            self.proc.wait(timeout=.8)
        except m.subprocess.TimeoutExpired:
            self.proc.kill()
            self.proc.wait()
        self.reader.join(timeout=1)
        self.proc.stdout.close()
