"""Native app-server RPCs shared by one-shot workers and the warm service."""
import json
import os
from pathlib import Path
import queue
import subprocess
import sys
import threading
import time
from uuid import UUID

import runtime


class UnsupportedAPI(RuntimeError):
    pass


class Server:
    def __init__(self, *, install_home=None, load_settings=False):
        self.install_home = install_home
        self.load_settings = load_settings

    def __enter__(self):
        # Only try another executable during read-only startup. Never replay
        # thread writes, model requests, or marketplace changes on another CLI.
        issues = []
        failed = []
        budget = runtime.remaining(10)
        until = time.monotonic() + budget
        for source, cli in runtime.codex_candidates():
            left = until - time.monotonic()
            if left < .15:
                break
            self.cli = cli
            self.proc = self.watchdog = None
            self.api = self.version = ""
            try:
                self._open(min(1 if budget <= 3 else 4, left))
                return self
            except PermissionError:
                code = "permission"
            except (TimeoutError, subprocess.TimeoutExpired):
                code = "timeout"
            except UnsupportedAPI:
                code = "unsupported"
            except (OSError, RuntimeError):
                code = "status" if self.api else "launch"
            except (ValueError, KeyError, IndexError, TypeError, AttributeError):
                code = "unsupported" if self.api else "launch"
            except BaseException:
                self.__exit__()
                raise
            self.__exit__()
            issue = runtime.cli_issue(cli, source, code, self.version, self.api)
            issues.append(issue)
            if code == "launch" and budget > 3:
                failed.append((issue, self.cli))

        # Certificate assessment is only useful for diagnostics. Don't delay
        # a working fallback or spend the prompt hook's small time budget on it.
        for issue, cli in failed:
            if until - time.monotonic() < 1:
                break
            issue["code"] = runtime.startup_issue(cli)
        raise runtime.CLIUnavailable(issues)

    def _open(self, budget):
        import engine_core as m
        mac = sys.platform == "darwin"
        env = None
        until = time.monotonic() + budget
        if self.install_home is not None:
            env = dict(os.environ, CODEX_HOME=self.install_home, HOME=self.install_home)
        self.proc = subprocess.Popen(
            [self.cli, "app-server", *getattr(self, "startup_args", ())],
            cwd=m.ROOT, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
            text=True, encoding="utf-8", env=env, start_new_session=mac, **runtime.NO_WINDOW,
        )
        self.watchdog = runtime.server_watchdog(self.proc)
        self.seq = 0
        with runtime.startup_timeout(self.proc, budget):
            hello = self.call("initialize", clientInfo={"name": "ink_title", "version": m.VERSION},
                              capabilities={"experimentalApi": True})
            self.version = runtime.cli_version(hello.get("userAgent", ""))
            self.send({"method": "initialized"})
            # Only the inference service caches capability checks. Settings
            # and installer diagnostics always fetch the actual hook list.
            cached = self.skip_probe() if hasattr(self, "skip_probe") else False
            if not cached and (mac or self.load_settings):
                self.api = "hooks/list"
                self.hooks = self.call(self.api, cwds=[self.install_home or str(Path.home())])["data"][0]["hooks"]
                if not isinstance(self.hooks, list):
                    raise UnsupportedAPI(self.api)
            if mac and not cached:
                self.api = "thread/turns/list"
                # An absent thread proves dispatch without reading a real chat.
                try:
                    if not isinstance(self.turns(str(UUID(int=0)), limit=1), list):
                        raise UnsupportedAPI(self.api)
                except RuntimeError as exc:
                    if not any(s in str(exc).lower() for s in ("thread not loaded", "thread not found",
                                                              "no rollout", "not materialized")):
                        raise
            if self.load_settings:
                self.api = "config/read"
                self.config = m.read_codex_config(self, strict=True)
                self.api = "model/list"
                self.models = m.catalog(self)
        if self.install_home is not None:
            self.api = "plugin add"
            check = subprocess.run([self.cli, "plugin", "add", "--help"], env=env,
                                   timeout=max(.01, until - time.monotonic()),
                                   stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            if check.returncode:
                raise UnsupportedAPI(self.api)

    def send(self, body):
        import engine_core as m
        print(m.dump(body), file=self.proc.stdin, flush=True)

    def call(self, method, **params):
        self.seq += 1
        self.send({"id": self.seq, "method": method, "params": params})
        for line in self.proc.stdout:
            value = json.loads(line)
            if value.get("id") != self.seq or "method" in value:
                continue
            if "error" in value:
                error = value["error"]
                message = error["message"]
                if error.get("code") == -32601 or "unknown variant" in message.lower():
                    raise UnsupportedAPI(method)
                raise RuntimeError(method + " " + message)
            return value["result"]
        raise RuntimeError("Codex app-server 已退出")

    def infer(self, model, effort, instructions, prompt, schema, timeout, check, *, images=None):
        # This server belongs solely to this worker. A new ephemeral thread
        # inherits neither chat tools nor plugin hooks and never enters Recents.
        thread = self.call("thread/start", ephemeral=True, isolatedDynamicTools=True, environments=[],
                           model=model, baseInstructions=instructions, developerInstructions="")["thread"]["id"]
        try:
            return self._infer_once(thread, effort, prompt, images, schema, timeout, check)
        finally:
            if images:
                self.seq += 1
                try:
                    self.send(dict(id=self.seq, method="thread/unsubscribe", params=dict(threadId=thread)))
                except (OSError, ValueError):
                    pass

    def _infer_once(self, thread, effort, prompt, images, schema, timeout, check):
        import engine_core as m
        check()
        turn = self.call("turn/start", threadId=thread, input=m.model_inputs(prompt, images),
                         effort=effort or None, summary="none", outputSchema=schema)["turn"]["id"]
        result = queue.Queue(maxsize=1)

        def receive():
            try:
                text = ""
                for line in self.proc.stdout:
                    msg = json.loads(line)
                    params = msg.get("params") or {}
                    if params.get("threadId") != thread:
                        continue
                    if msg.get("method") == "item/completed" and params.get("turnId") == turn:
                        item = params["item"]
                        if item["type"] == "agentMessage":
                            text = item["text"]
                    if msg.get("method") == "turn/completed" and params["turn"]["id"] == turn:
                        if params["turn"]["status"] != "completed":
                            raise RuntimeError("标题生成未完成")
                        result.put(json.loads(m._strip_json_fences(text)))
                        return
                raise RuntimeError("标题生成连接已关闭")
            except Exception as exc:
                result.put(exc)

        # A blocked read must not delay cancellation. No competing requests
        # may read stdout before the matching turn/completed arrives.
        reader = threading.Thread(target=receive, daemon=True)
        reader.start()
        until = time.monotonic() + timeout
        try:
            while True:
                check()
                remaining = until - time.monotonic()
                if remaining <= 0:
                    raise TimeoutError("模型生成超时")
                try:
                    data = result.get(timeout=min(m.POLL_SECONDS, remaining))
                    break
                except queue.Empty:
                    pass
        except BaseException:
            self.seq += 1
            try:
                self.send(dict(id=self.seq, method="turn/interrupt", params=dict(threadId=thread, turnId=turn)))
            except OSError:
                pass
            raise
        if isinstance(data, Exception):
            raise data
        return data

    def thread(self, tid):
        return self.call("thread/read", threadId=tid, includeTurns=False)["thread"]

    def turns(self, tid, limit=2, view="notLoaded"):
        return self.call("thread/turns/list", threadId=tid, itemsView=view, limit=limit,
                         sortDirection="desc", deferImages=True)["data"]

    def oldest_turn(self, tid):
        rows = self.call("thread/turns/list", threadId=tid, itemsView="notLoaded", limit=1,
                         sortDirection="asc", deferImages=True)["data"]
        return rows[0] if rows else None

    def __exit__(self, *_):
        if self.proc is None:
            return
        if self.watchdog:
            self.watchdog.cancel()
        try:
            self.proc.stdin.close()
        except BrokenPipeError:
            pass
        try:
            self.proc.wait(timeout=0.4)
        except subprocess.TimeoutExpired:
            self.proc.kill()
            self.proc.wait()
        self.proc.stdout.close()


def _exec_codex_json(model, effort, prompt, timeout=65, *, cli, allow_effort_fallback=False, check=None):
    import engine_core as m
    import tempfile
    base_args = [cli, "exec", "--ephemeral",
                 "--skip-git-repo-check", "--sandbox", "read-only", "-c", 'web_search="disabled"']
    # A provider may only expose its default model through the CLI.
    if model != "auto":
        base_args.extend(["--model", model])
    for feature in ("hooks", "plugins", "apps", "shell_tool", "unified_exec", "multi_agent"):
        base_args.extend(["--disable", feature])
    deadline = time.monotonic() + runtime.remaining(timeout)
    attempts = [effort] if not (effort and allow_effort_fallback) else [effort, ""]
    last_err = None
    for idx, cur_effort in enumerate(attempts):
        if check:
            check()
        rem = deadline - time.monotonic()
        if rem < 2:
            break
        if idx > 0 and rem < 5:
            break
        args = [*base_args]
        if cur_effort:
            args.extend(["-c", "model_reasoning_effort=" + m.dump(cur_effort)])
        with tempfile.TemporaryDirectory(prefix="ink-title-") as tmp:
            output = Path(tmp) / "result.txt"
            env = {k: v for k, v in os.environ.items() if k not in ("CODEX_THREAD_ID", "CODEX_TURN_ID")}
            proc = subprocess.Popen(
                [*args, "-o", str(output), "-"],
                stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE,
                cwd=tmp, env=env, text=True, encoding="utf-8", errors="replace",
                start_new_session=not runtime.WINDOWS, **runtime.NO_WINDOW,
            )
            # Exactly one communicate call owns both pipes. The caller only
            # polls a completion event, so cancellation never replays stdin.
            finished = threading.Event()
            failure = []
            def communicate():
                try:
                    proc.communicate(input=prompt)
                except BaseException as exc:
                    failure.append(exc)
                finally:
                    finished.set()

            reader = threading.Thread(target=communicate, daemon=True)
            reader.start()
            try:
                while not finished.wait(min(m.POLL_SECONDS, rem) if check else rem):
                    if check:
                        check()
                    rem = deadline - time.monotonic()
                    if rem <= 0:
                        raise TimeoutError("模型生成超时")
                if check:
                    check()
                if failure:
                    raise failure[0]
            except BaseException:
                runtime.stop_model(proc)
                reader.join(timeout=1)
                raise
            if check:
                check()
            if proc.returncode == 0 and output.is_file():
                raw = m._strip_json_fences(output.read_text(encoding="utf8"))
                try:
                    return json.loads(raw)
                except json.JSONDecodeError as exc:
                    raise ValueError("模型未返回有效 JSON，请重试或切换模型") from exc
            last_err = RuntimeError("独立模型未返回结果，请检查 Codex 登录或切换模型")
    raise last_err or RuntimeError("独立模型未返回结果，请检查 Codex 登录或切换模型")
