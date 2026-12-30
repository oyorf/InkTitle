"""One initialized Codex connection per naming service, with independent reply streams."""
import json
import queue
import threading
import time

import titles as m


class SharedServer(m.Server):
    def __init__(self):
        super().__init__(load_settings=True)
        self.guard = threading.Lock()
        self.pending = {}
        self.streams = {}
        self.reader = None
        self.closed = threading.Event()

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

    def infer(self, model, effort, instructions, prompt, schema, timeout, check):
        check()
        tid = self.call("thread/start", ephemeral=True, isolatedDynamicTools=True, environments=[],
                        model=model, baseInstructions=instructions, developerInstructions="")["thread"]["id"]
        messages = queue.Queue()
        with self.guard:
            self.streams[tid] = messages
        turn = None
        try:
            check()
            turn = self.call("turn/start", threadId=tid, input=[dict(type="text", text=prompt)],
                             effort=effort or None, summary="none", outputSchema=schema)["turn"]["id"]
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
                    return json.loads(m._strip_json_fences(text))
        finally:
            if turn:
                self.notify_request("turn/interrupt", threadId=tid, turnId=turn)
            with self.guard:
                self.streams.pop(tid, None)
            self.notify_request("thread/unsubscribe", threadId=tid)

    def __exit__(self, *args):
        if self.reader is None:
            return super().__exit__(*args)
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
