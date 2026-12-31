"""Exercise an isolated Codex installation and synthetic rollout without model calls."""
import datetime
import json
import os
from pathlib import Path
import shlex
import time
import subprocess
import sys
import tempfile
from uuid import uuid4
from title_fixture import creation_logs, desktop_pair

repo = Path(sys.argv[1]).resolve() if len(sys.argv) > 1 else Path(__file__).resolve().parents[1]
sys.path.insert(0, str(repo / "plugins/ink-title"))


def run(*args, payload=None):
    raw = subprocess.check_output(args, input=json.dumps(payload), encoding="utf-8", cwd=repo, timeout=30)
    return json.loads(raw)


with tempfile.TemporaryDirectory(prefix="ink-title-smoke-") as folder:
    # MCP children may inherit only HOME. Keep both settings paths identical.
    root = Path(folder).resolve()
    home = root / ".codex"
    home.mkdir()
    tid, turn = str(uuid4()), str(uuid4())
    os.environ.update(CODEX_HOME=str(home), HOME=str(root), CODEX_THREAD_ID=tid)
    if sys.platform == "win32":
        os.environ.update(USERPROFILE=str(root), LOCALAPPDATA=str(root/"AppData/Local"),
                          APPDATA=str(root/"AppData/Roaming"))
    import titles as m
    import panel
    assert m.HOME == home and m.DATA.parent == home and root in m.DESKTOP_LOGS.parents
    cli = m.install_cli()
    bundled = sys.platform == "darwin" and ".app/Contents/Resources/" in cli
    if bundled:
        # Reproduce a stale terminal CLI taking precedence over a healthy app.
        stale = root / ".local/bin/codex"
        stale.parent.mkdir(parents=True)
        stale.write_text('#!/bin/sh\n/usr/bin/touch "$HOME/stale-was-run"\nexit 1\n')
        stale.chmod(0o700)
        os.environ["PATH"] = str(stale.parent) + os.pathsep + os.environ["PATH"]
        if cli.startswith(("/Applications/ChatGPT.app/", "/Applications/Codex.app/")):
            os.environ.pop("CODEX_APP_RUNTIME_CLI_PATH", None)
        checked = subprocess.check_output(["/bin/zsh", "install.sh", "--check"], cwd=repo,
                                          text=True, timeout=20).strip()
        assert Path(checked).samefile(cli) and not (home / "plugins").exists()
        subprocess.run(["/bin/zsh", "install.sh"], cwd=repo, check=True, timeout=60, stdout=subprocess.DEVNULL)
        plugin, = [p for p in run(cli, "plugin", "list", "--json")["installed"] if p["pluginId"] == m.PLUGIN_ID]
        assert plugin["enabled"] and plugin["version"] == m.VERSION
        installed = home / "plugins/cache/ink-title/ink-title" / m.VERSION
    else:
        run(cli, "plugin", "marketplace", "add", str(repo), "--json")
        plugin = run(cli, "plugin", "add", "ink-title@ink-title", "--json")
        installed = Path(plugin["installedPath"]).resolve()
    assert home in installed.parents

    with m.Server() as server:
        hooks = server.call("hooks/list", cwds=[str(repo)])["data"][0]["hooks"]
        ours = [h for h in hooks if h.get("pluginId") == plugin["pluginId"]]
        by_action = {h["command"].split()[-1]: h for h in ours}
        assert len(ours) == 3 and set(by_action) == {"hook", "stop", "warm"}, ours
        for action, h in by_action.items():
            assert h["trustStatus"] == "untrusted"
            assert h["eventName"] == {"hook":"userPromptSubmit","warm":"sessionStart","stop":"stop"}[action]
            assert h["async"] == (action=="warm")
            assert h["timeoutSec"] == {"hook":5, "stop":7, "warm":5}[action]

        skills = server.call("skills/list", cwds=[str(repo)], forceReload=True)["data"][0]
        assert any(s["name"].endswith(":organize-titles") and s["enabled"] for s in skills["skills"])
        assert any(s["name"].endswith(":ink-title-settings") and s["enabled"] for s in skills["skills"])

        status = server.call("mcpServerStatus/list", serverName="ink_title")["data"][0]
        assert status["pluginId"] == plugin["pluginId"] and not status["toolsError"]
        assert status["serverCapabilities"]["extensions"] == panel.SETTINGS
        entry = status["tools"]["open_ink_title_settings"]["_meta"]["ui"]
        assert entry["resourceUri"] == panel.URI

        target = dict(server="ink_title", threadId=server.call("thread/start", ephemeral=True)["thread"]["id"])
        page = server.call("mcpServer/resource/read", uri=entry["resourceUri"], **target)["contents"][0]
        assert page["mimeType"] == panel.MIME and page["text"] == panel.html()
        for name in ("settings.read", "open_ink_title_settings", "ink_panel_load"):
            value = server.call("mcpServer/tool/call", tool=name, arguments={}, **target)
            assert value.get("structuredContent") and not value.get("isError"), name
        def setting(tool, **args):
            response = server.call("mcpServer/tool/call", tool=tool, arguments=args, **target)
            assert not response.get("isError"), response
            return response["structuredContent"]

        assert setting("settings.read")["layout"][0]["items"] == [{"kind": "property", "property": "enabled"}]
        assert "sync_ink_title_sidebar" in status["tools"]
        assert setting("ink_panel_sidebar") == {"available":False, "stale":[], "retry":[]}
        # Prove the installed plugin uses this isolated fixture before any writes.
        m.save(m.CONFIG, dict(model="", effort="", style=tid))
        loaded = setting("ink_panel_load")
        assert loaded["revision"] == m.revision() and loaded["platform"] == sys.platform
        assert not loaded["warning"], loaded["warning"]
        assert loaded["rules"]["naming_mode"] == "follow" and loaded["defaults"]["naming_mode"] == "parallel"
        assert setting("settings.read")["values"]["naming_mode"] == "跟随模式 / Follow"
        setting("settings.update", set={"naming_mode": "并行模式 / Parallel"})
        assert setting("ink_panel_load")["rules"]["naming_mode"] == "parallel"
        setting("settings.update", set={"naming_mode": "跟随模式 / Follow"})
        assert setting("ink_panel_load")["rules"]["naming_mode"] == "follow"
        print("PASS  legacy Follow preference, Parallel default, native and embedded settings agree")
        setting("ink_panel_projects")
        setting("ink_panel_toggle", enabled=False, revision=m.revision())
        assert not m.rules()["enabled"]
        assert not setting("settings.read")["values"]["enabled"]
        assert run(sys.executable, "-I", "-S", "-B", "-X", "utf8", str(installed / "titles.py"), "stop") == {}
        setting("settings.update", set={"enabled": True})
        assert setting("ink_panel_load")["rules"]["enabled"]
        assert setting("settings.read")["values"]["wait_for_title"]
        setting("settings.update", set={"wait_for_title": False})
        assert not setting("ink_panel_load")["rules"]["wait_for_title"]
        print("PASS  native settings and panel share the global switch")
        m.save(m.CONFIG, dict(strategy="custom", template="{scope}｜{topic}｜{branch}", update_mode="first",
                              model="", effort=""))
        setting("settings.update", set={"strategy": "图标 + 任务 / Icon + Task", "update_mode": "主题变化 / Topic shift"})
        stored = setting("ink_panel_load")["rules"]["custom_strategy"]
        assert stored == dict(template="{scope}｜{topic}｜{branch}", update_mode="first"), stored
        setting("settings.update", set={"strategy": "自定义 / Custom"})
        restored = setting("ink_panel_load")["rules"]
        assert all(restored[k] == v for k, v in stored.items())
        print("PASS  saved custom strategy survives a native settings round trip")
        print("PASS  installed InkTitle MCP settings, embedded page, and three hooks via Codex app-server")

    # A full-path marker works on an installed copy without repeating model guesses.
    m.save(m.CONFIG, {"marker_mode": "both", "projects": {str(repo): "工具"},
                      "project_icons": {str(repo): "🟦"}, "template": "{topic}"})
    result = run(sys.executable, "-I", "-S", "-B", "-X", "utf8", str(installed / "titles.py"), "format",
                 "--cwd", str(repo / "tests"), "--payload", '{"project":"猜测","topic":"验证标识"}')
    assert result["title"] == "工具｜验证标识", result
    print("PASS  installed marker matches a nested path and overrides model guesses")

    # Configure project_progress strategy with inline Follow Chat for multi-turn apply verification
    m.save(m.CONFIG, {
        "naming_mode": "follow",
        "model": "auto",
        "strategy": "project_progress",
        "template": "{project}｜{topic} · {status}",
        "update_mode": "progress",
        "projects": {repo.name: "工具"},
    })
    if sys.platform == "win32":
        def native_command(action):
            command = by_action[action]["command"]
            assert command.startswith(("python -I -S ", "py -3 -I -S ")) and command.endswith(" " + action), command
            assert str(installed / "titles.py").lower() in command.replace("/", chr(92)).lower()
            return [*command.split(" -I ",1)[0].split(), "-I", "-S", "-B", "-X", "utf8", str(installed/"titles.py"), action]
        command, stop_cmd = map(native_command, ("hook", "stop"))
    else:
        command, stop_cmd = (shlex.split(by_action[a]["command"]) for a in ("hook", "stop"))
        assert command == ["/usr/bin/python3", "-I", "-S", str(installed / "titles.py"), "hook"], command
        assert stop_cmd == ["/usr/bin/python3", "-I", "-S", str(installed / "titles.py"), "stop"], stop_cmd
    print("PASS  Codex discovers all three hooks and both skills cleanly")

    event = dict(hook_event_name="UserPromptSubmit", session_id=tid, turn_id=turn, cwd=str(repo))

    def submit():
        return run(*command, payload=event)

    def prepare(topic="测试会话标题"):
        payload = json.dumps({"project": "工具", "topic": topic}, ensure_ascii=False)
        return run(*command[:-1], "apply", event["turn_id"], "--cwd", str(repo), "--payload", payload)

    def simulate_rename(name):
        assert os.environ["CODEX_HOME"] == str(home) and home in path.parents
        with m.Server() as server:
            assert Path(server.thread(tid)["path"]).resolve() == path
            server.call("thread/name/set", threadId=tid, name=name)
        with m.Server() as server:
            assert server.thread(tid)["name"] == name

    assert submit()["hookSpecificOutput"]["hookEventName"] == "UserPromptSubmit"
    assert run(*stop_cmd, payload={**event, "hook_event_name": "Stop"}) == {}
    now = datetime.datetime.utcnow()
    stamp = now.isoformat(timespec="milliseconds") + "Z"
    path = home / "sessions" / now.strftime("%Y/%m/%d") / (
        now.strftime("rollout-%Y-%m-%dT%H-%M-%S-") + tid + ".jsonl")
    path.parent.mkdir(parents=True, exist_ok=True)

    def record(kind, **data):
        with path.open("a", encoding="utf-8") as f:
            print(m.dump(dict(type=kind, payload=data, timestamp=stamp)), file=f)

    record("session_meta", id=tid, timestamp=stamp, cwd=str(repo), originator="Codex Desktop",
           source="vscode", thread_source="user", cli_version="0.178.0", model_provider="openai")
    record("event_msg", type="task_started", turn_id=turn, started_at=int(now.replace(tzinfo=datetime.timezone.utc).timestamp()))
    record("event_msg", type="user_message", message="测试标题", images=[], local_images=[], text_elements=[])
    simulate_rename("系统标题")
    desktop_pair(m.DESKTOP_LOGS, tid, list(m.name_events(tid))[-1]["updated_at"])
    proposal = prepare()
    assert proposal == {"ready": True, "title": "工具｜测试会话标题"}, proposal
    with m.Server() as server:
        assert server.thread(tid)["name"] == proposal["title"]
    print("PASS  first turn, system title, guarded apply --payload, app-server rename and readback")

    record("event_msg", type="task_complete", turn_id=turn, last_agent_message="ok")
    event["turn_id"] = str(uuid4())
    record("event_msg", type="task_started", turn_id=event["turn_id"])
    assert submit()["hookSpecificOutput"]["hookEventName"] == "UserPromptSubmit"
    assert prepare("另一项任务")["ready"]
    with m.Server() as server:
        assert server.thread(tid)["name"] == "工具｜另一项任务"
    print("PASS  second turn updates topic and persists")

    record("event_msg", type="task_complete", turn_id=event["turn_id"], last_agent_message="ok")
    event["turn_id"] = str(uuid4())
    record("event_msg", type="task_started", turn_id=event["turn_id"])
    assert submit()["hookSpecificOutput"]["hookEventName"] == "UserPromptSubmit"
    simulate_rename("我手动起的名字")
    assert not prepare()["ready"] and not submit()
    print("PASS  manual rename during third turn locks thread")
    def locked():
        return panel.invoke("ink_panel_locked", {})["structuredContent"]["threads"]

    row, = locked()
    assert row["id"] == tid and row["name"] == "我手动起的名字"
    before = list(m.name_events(tid))
    panel.invoke("ink_panel_unlock", dict(id=tid, expected=row["name"], revision=row["revision"]))
    assert not locked() and before == list(m.name_events(tid)) and not submit()
    with m.Server() as server:
        assert server.thread(tid)["name"] == row["name"]
    record("event_msg", type="task_complete", turn_id=event["turn_id"], last_agent_message="ok")
    event["turn_id"] = str(uuid4())
    record("event_msg", type="task_started", turn_id=event["turn_id"])
    assert submit() and prepare()["ready"]
    simulate_rename("我手动起的名字")
    assert locked()[0]["id"] == tid and not submit()
    print("PASS  unlock preserves the title, next turn resumes naming, another manual edit locks again")
    locked_id = tid

    # Resumed pre-install threads: one untouched default, one handwritten
    for edited in (False, True):
        tid, turn = str(uuid4()), str(uuid4())
        os.environ["CODEX_THREAD_ID"] = tid
        path = path.with_name(now.strftime("rollout-%Y-%m-%dT%H-%M-%S-") + tid + ".jsonl")
        started = int(datetime.datetime.now().timestamp()) - 20
        record("session_meta", id=tid, timestamp=stamp, cwd=str(repo), originator="Codex Desktop",
               source="vscode", thread_source="user", cli_version="0.178.0", model_provider="openai")
        record("event_msg", type="task_started", turn_id=turn, started_at=started)
        record("event_msg", type="user_message", message="旧会话第一轮", images=[], local_images=[], text_elements=[])
        simulate_rename("旧系统标题")
        desktop_pair(m.DESKTOP_LOGS, tid, list(m.name_events(tid))[-1]["updated_at"])
        record("event_msg", type="task_complete", turn_id=turn, completed_at=int(datetime.datetime.now().timestamp()), last_agent_message="ok")
        if edited:
            simulate_rename("手写旧标题")
        event.update(session_id=tid, turn_id=str(uuid4()))
        record("event_msg", type="task_started", turn_id=event["turn_id"], started_at=int(datetime.datetime.now().timestamp()))
        assert not m.state_path(tid).exists()
        if edited:
            assert not submit() and not prepare()["ready"]
            expected = "手写旧标题"
        else:
            assert "旧会话首次接管" in submit()["hookSpecificOutput"]["additionalContext"]
            assert prepare()["ready"]
            managed_id = tid
            expected = "工具｜测试会话标题"
        with m.Server() as server:
            assert server.thread(tid)["name"] == expected
    print("PASS  real app-server readback for resumed system title and unchanged handwritten title")

    # Use synthetic threads and verify through a fresh server connection.
    with m.Server() as server:
        snapshot = {t["id"]:t for t in m.scan_threads(server, m.rules(), str(repo), 20)}
        assert snapshot[locked_id]["lockState"] == "locked"
        assert snapshot[managed_id]["lockState"] == "managed"
        changes = [dict(id=k, expected=snapshot[k]["name"], revision=snapshot[k]["revision"], title="整理测试")
                   for k in (locked_id, managed_id)]
    results = panel.invoke("ink_panel_apply", {"changes":changes})["structuredContent"]["results"]
    assert not results[0]["ok"] and results[1]["ok"], results
    with m.Server() as server:
        assert server.thread(locked_id)["name"] == "我手动起的名字"
        assert server.thread(managed_id)["name"] == "整理测试"
        assert server.thread(tid)["name"] == "手写旧标题"
    print("PASS  batch organizer skips a locked chat and verifies a selected title across app servers")

    # A chat opened by create_thread can already have a name at first submission.
    tid, turn, parent = str(uuid4()), str(uuid4()), str(uuid4())
    os.environ["CODEX_THREAD_ID"] = tid
    event.update(session_id=tid, turn_id=turn)
    path = path.with_name(now.strftime("rollout-%Y-%m-%dT%H-%M-%S-") + tid + ".jsonl")
    record("session_meta", id=tid, timestamp=stamp, cwd=str(repo), originator="Codex Desktop",
           source="vscode", thread_source="agent_created_thread", cli_version="0.179.0", model_provider="openai")
    attribution = dict(turn_id=turn, turn_trigger="app_tool_create_thread", parent_turn_id=parent,
                       root_turn_id=parent, initiating_agent_path=None)
    record("event_msg", type="task_started", turn_id=turn, started_at=int(time.time()),
           root_turn_id=parent, turn_attribution=attribution)
    record("event_msg", type="user_message", message="整理历史记录", images=[], local_images=[], text_elements=[])
    simulate_rename("创建时指定的标题")
    creation_logs(m.DESKTOP_LOGS, tid, list(m.name_events(tid))[-1]["updated_at"], parent)
    assert submit()["hookSpecificOutput"]["hookEventName"] == "UserPromptSubmit"
    assert prepare("查看历史记录") == {"ready":True, "title":"工具｜查看历史记录"}
    with m.Server() as server:
        assert server.thread(tid)["name"] == "工具｜查看历史记录"
        items = m.scan_threads(server, m.rules(), str(repo), 20)
        assert any(row["id"] == tid and row["lockState"] == "managed" for row in items)
    simulate_rename("手动保留")
    assert not submit() and m.read(m.state_path(tid))["locked"]
    with m.Server() as server:
        assert server.thread(tid)["name"] == "手动保留"
    print("PASS  installed hooks adopt a verified create_thread title, list the chat and protect a manual edit")

    if sys.platform == "darwin":
        if bundled:
            assert not (root / "stale-was-run").exists()
            print("PASS  installer, MCP, hooks and batch organizer skipped the broken terminal CLI")
        # Follow mode now also owns a persistent service. End that phase
        # before switching this disposable installation to the slow CLI fixture.
        sys.path.insert(0, str(installed))
        import ipc
        sys.path.pop(0)
        assert ipc.DATA == str(home / "ink-title")
        response = ipc.exchange("shutdown", {})
        assert response == {"stopped":True}, response
        deadline = time.monotonic()+3
        while ipc.endpoint() and time.monotonic()<deadline:
            time.sleep(.01)
        assert not ipc.endpoint()
        # Use the installed commands and real app-server in the isolated HOME.
        # Route only model calls to a slow, observable local process.
        shim = root / ".local/bin/codex"
        shim.parent.mkdir(parents=True, exist_ok=True)
        shim.write_text("""#!/usr/bin/python3 -I
import json, os, subprocess, sys, threading
from pathlib import Path
assert sys.argv[1] == "app-server"
real = subprocess.Popen([os.environ["INK_TEST_CLI"], "app-server"],
                        stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)
def forward():
    for line in real.stdout:
        print(line, flush=True, end="")
def send(**obj):
    print(json.dumps(obj),flush=True)
timers = {}
models = {}
def record(name,tid):
    with (Path.home() / name).open("a") as f:
        print(tid, file=f)
def complete(tid):
    send(method="item/completed", params=dict(threadId=tid, turnId="turn-"+tid,
        item=dict(type="agentMessage",text=json.dumps(dict(topic="最新任务",scope="测试",should_update=True)))))
    send(method="turn/completed",params=dict(threadId=tid,turn=dict(id="turn-"+tid,status="completed")))
threading.Thread(target=forward,daemon=True).start()
for line in sys.stdin:
    req = json.loads(line)
    method, params = req["method"], req.get("params", {})
    if method == "thread/start":
        assert params["ephemeral"] and params["isolatedDynamicTools"] and not params["environments"]
        tid = "private-" + str(req["id"])
        models[tid] = params["model"]
        send(id=req["id"],result=dict(thread=dict(id=tid)))
    elif method == "turn/start":
        assert params["outputSchema"]["additionalProperties"] is False
        tid = params["threadId"]
        assert tid in models and params["summary"] == "none"
        model = models[tid]
        turn = json.loads(params["input"][0]["text"])["turn"]
        assert turn["latestUserMessage"] == "测试消息" and "photo.png" not in turn["request"]
        if model == "gpt-6.1-terra":
            assert params["effort"] == "none"
        delay = float((Path.home() / "fixture-delay").read_text())
        record("calls",tid)
        send(id=req["id"],result=dict(turn=dict(id="turn-"+tid)))
        timer = timers[tid] = threading.Timer(delay, complete, args=(tid,))
        timer.daemon = True
        timer.start()
    elif method == "turn/interrupt":
        tid = params["threadId"]
        assert params["turnId"] == "turn-"+tid
        timers[tid].cancel()
        record("cancelled",tid)
        send(id=req["id"],result={})
    else:
        print(line,file=real.stdin,end="",flush=True)
real.stdin.close()
real.wait()
""")
        shim.chmod(0o700)
        os.environ.update(INK_TEST_CLI=cli, CODEX_APP_RUNTIME_CLI_PATH=str(shim))
        with m.Server() as server:
            assert server.cli == str(shim)
        m.save(m.CONFIG, {"model": "auto", "update_mode": "topic", "template": "{scope}｜{topic}"})
        tid = str(uuid4())
        os.environ["CODEX_THREAD_ID"] = tid
        path = path.with_name(now.strftime("rollout-%Y-%m-%dT%H-%M-%S-") + tid + ".jsonl")
        record("session_meta", id=tid, timestamp=stamp, cwd=str(repo), originator="Codex Desktop",
               source="vscode", thread_source="user", cli_version="0.179.0", model_provider="openai")

        def next_turn(delay, attachment=False):
            (root / "fixture-delay").write_text(str(delay))
            if event["session_id"] == tid:
                record("event_msg", type="task_complete", turn_id=event["turn_id"], last_agent_message="ok")
            prompt = "测试消息"
            if attachment:
                prompt = ("# Files mentioned by the user:\n\n## photo.png: /tmp/" + "dir/" * 80
                          + "photo.png\nImage attachment: true\n\n## My request:\n" + prompt)
            event.update(session_id=tid, turn_id=str(uuid4()), prompt=prompt)
            record("event_msg", type="task_started", turn_id=event["turn_id"],
                   started_at=int(datetime.datetime.now().timestamp()))
            record("event_msg", type="user_message", message=prompt, images=[], local_images=[], text_elements=[])
            assert submit() == {}

        def finish():
            return run(*stop_cmd, payload={**event, "hook_event_name": "Stop"})

        def wait_for(predicate, timeout=5):
            deadline = time.monotonic() + timeout
            while not predicate():
                assert time.monotonic() < deadline, (
                    m.read(m.state_path(tid)), (m.DATA/"last-error.json").read_text()
                    if (m.DATA/"last-error.json").exists() else "worker did not finish")
                time.sleep(.01)

        calls, cancelled = root / "calls", root / "cancelled"
        def pids(file):
            return file.read_text().splitlines() if file.exists() else []

        start = time.monotonic()
        next_turn(10)
        wait_for(lambda: len(pids(calls)) == 1)
        launch = time.monotonic() - start
        assert launch < 3, launch
        for expected in (1, 2):
            sent = time.monotonic()
            next_turn(10 if expected == 1 else .35, attachment=expected == 2)
            wait_for(lambda: len(pids(cancelled)) == expected)
            elapsed = time.monotonic() - sent
            assert elapsed < 1.5, elapsed
            wait_for(lambda: len(pids(calls)) == expected + 1)
        assert pids(cancelled) == pids(calls)[:2]
        assert len(set(pids(calls))) == 3
        assert not list(m.name_events(tid))
        print(f"PASS  worker launched in {launch:.3f}s, two model interrupts observed, last within {elapsed:.3f}s")
        time.sleep(.6)
        assert not list(m.name_events(tid))
        simulate_rename("桌面端自动标题")
        desktop_pair(m.DESKTOP_LOGS, tid, list(m.name_events(tid))[-1]["updated_at"])
        wait_for(lambda: m.read(m.state_path(tid)).get("issued"))
        assert len(pids(calls)) == 3
        with m.Server() as server:
            assert server.thread(tid)["name"] == "测试｜最新任务"
        assert len(list(m.name_events(tid))) == 2
        assert m.read(m.state_path(tid))["turn"] == event["turn_id"]
        started = time.monotonic()
        assert finish() == {}
        elapsed = time.monotonic() - started
        assert elapsed < .6
        print(f"PASS  only latest attachment caption used, long response Stop {elapsed:.3f}s")

        for wait, delay in [(True, .45), (True, 2.5), (True, 4.7), (False, 5.6), (True, 5.8)]:
            # No system title. The first title must be released by Stop.
            m.save(m.CONFIG, {**m.rules(), "wait_for_title":wait})
            tid = str(uuid4())
            os.environ["CODEX_THREAD_ID"] = tid
            path = path.with_name(now.strftime("rollout-%Y-%m-%dT%H-%M-%S-") + tid + ".jsonl")
            record("session_meta", id=tid, timestamp=stamp, cwd=str(repo), originator="Codex Desktop",
                   source="vscode", thread_source="user", cli_version="0.179.0", model_provider="openai")
            count = len(pids(calls))
            next_turn(delay)
            wait_for(lambda: len(pids(calls)) == count+1)
            started = time.monotonic()
            assert finish() == {}
            elapsed = time.monotonic() - started
            on_time = bool(m.read(m.state_path(tid)).get("issued"))
            assert on_time == (wait and delay < 5), (elapsed, on_time)
            record("event_msg", type="task_complete", turn_id=event["turn_id"], last_agent_message="ok")
            if wait and delay > 5:
                assert 5 <= elapsed < 5.6, elapsed
                wait_for(lambda: pids(cancelled)[-1] == pids(calls)[-1], timeout=1)
                wait_for(lambda: "ticket" not in m.read(m.state_path(tid)))
                time.sleep(1)
                assert not list(m.name_events(tid)) and len(pids(calls)) == count+1
                with m.Server() as server:
                    assert not server.thread(tid).get("name")
                print(f"PASS  timeout Stop {elapsed:.3f}s, private turn interrupted, no late write")
                continue
            assert elapsed < (delay + .55 if wait else .6), elapsed
            wait_for(lambda: m.read(m.state_path(tid)).get("issued"), timeout=delay+2)
            with m.Server() as server:
                assert server.thread(tid)["name"] == "测试｜最新任务"
            assert len(list(m.name_events(tid))) == 1 and len(pids(calls)) == count+1
            print(f"PASS  short answer wait={wait}, delay={delay}s, Stop {elapsed:.3f}s, persisted before completion={on_time}, no duplicate")
        assert not (m.DATA / "last-error.json").exists()
