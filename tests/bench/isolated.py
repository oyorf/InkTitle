"""Whole-process controls in a disposable home, no account or model calls."""
import argparse
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import statistics
import subprocess
import sys
from tempfile import TemporaryDirectory
import time
from uuid import UUID, uuid4

ROOT = Path(__file__).resolve().parents[2]
PLUGIN = ROOT / "plugins/ink-title"
PYTHON = "/usr/bin/python3"
COMMAND = [PYTHON, "-I", "-S", str(PLUGIN / "titles.py")]


def elapsed(cmd, stdin=None):
    t0 = time.perf_counter_ns()
    result = subprocess.run(cmd, input=stdin, capture_output=True, check=True, timeout=12)
    return (time.perf_counter_ns() - t0) / 1e6, result.stdout


def prepare(home, *, empty=False):
    tid, turn = str(uuid4()), str(uuid4())
    now = datetime.now(timezone.utc)
    stamp = now.isoformat(timespec="milliseconds").replace("+00:00","Z")
    path = home / "sessions" / now.strftime("%Y/%m/%d") / (now.strftime("rollout-%Y-%m-%dT%H-%M-%S-") + tid + ".jsonl")
    path.parent.mkdir(parents=True)
    with path.open("w") as f:
        def event(kind, **data):
            print(json.dumps(dict(type=kind, payload=data, timestamp=stamp)), file=f)
        event("session_meta", id=tid, timestamp=stamp, cwd=str(ROOT), originator="Codex Desktop",
              source="vscode", thread_source="user", cli_version="0.180.0", model_provider="openai")
        if empty:
            return dict(session_id=tid, cwd=str(ROOT))
        event("event_msg", type="task_started", turn_id=turn, started_at=int(now.timestamp()))
        event("event_msg", type="user_message", message="合成问题", images=[], local_images=[], text_elements=[])
    return dict(session_id=tid, turn_id=turn, cwd=str(ROOT), prompt="合成问题")


def bench(m, folder, n):
    event = prepare(m.HOME)
    tid = event["session_id"]
    path = m.state_path(tid)
    with m.Server() as server:
        if not m.desktop(server.thread(tid)):
            raise RuntimeError("test session not recognized")
    for group in ("python_empty", "follow_submit", "parallel_stop_no_wait"):
        timings = []
        if group == "python_empty":
            cmd, stdin = [PYTHON, "-I", "-c", "pass"], None
        else:
            follow = group == "follow_submit"
            m.save(m.CONFIG, {"naming_mode": "follow" if follow else "parallel",
                              "wait_for_title": False, "template": "{icon} {scope}｜{topic}"})
            r = m.rules()
            cmd = [*COMMAND, "hook" if follow else "stop"]
            stdin = json.dumps(dict(event, hook_event_name="UserPromptSubmit" if follow else "Stop")).encode()
        for i in range(n + 3):
            if group == "follow_submit":
                path.unlink(missing_ok=True)
            if group == "parallel_stop_no_wait":
                ticket = str(uuid4())
                m.save(path, dict(turn=event["turn_id"], ticket=ticket, track="early",
                                  config_revision=m.naming_revision(r)))
            duration, stdout = elapsed(cmd, stdin)
            if (m.DATA/"last-error.json").exists():
                raise RuntimeError(m.read(m.DATA/"last-error.json"))
            if group == "follow_submit" and not json.loads(stdout).get("hookSpecificOutput", {}).get("additionalContext"):
                raise RuntimeError("hook did not return context")
            if group == "parallel_stop_no_wait":
                ending = m.ending_path(ticket)
                if json.loads(stdout) != {} or m.read(ending) is not None:
                    raise RuntimeError("Stop failed to publish the no-wait signal")
                ending.unlink()
            if i >= 3:
                timings.append(round(duration, 3))
        write_sample(folder, group, timings)
    # Time the actual single-thread reader, separately from host startup.
    index = m.HOME / "session_index.jsonl"
    for lines in (1000, 10000, 100000):
        with index.open("w") as f:
            for i in range(lines):
                name = tid if i == lines-1 else str(UUID(int=i+1))
                print(m.dump(dict(id=name, thread_name="样本", updated_at="2026-01-01T00:00:00.000Z")), file=f)
        samples = []
        for i in range(33):
            t0 = time.perf_counter_ns()
            hits = list(m.name_events(tid))
            delta = (time.perf_counter_ns() - t0) / 1e6
            if len(hits) != 1:
                raise RuntimeError("wrong index content")
            if i >= 3:
                samples.append(round(delta, 3))
        write_sample(folder, "index_" + str(lines), samples, bytes=index.stat().st_size)


def write_sample(folder, name, samples, **meta):
    print(name, len(samples), statistics.median(samples), max(samples), flush=True)
    with (folder / "isolated.jsonl").open("a") as out:
        print(json.dumps(dict(group=name, ms=samples, **meta)), file=out)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("folder", type=Path)
    parser.add_argument("--samples", type=int, default=120)
    args = parser.parse_args()
    if args.samples < 1 or sys.platform != "darwin":
        parser.error("macOS and a positive --samples value required")
    os.umask(0o077)
    args.folder.mkdir(parents=True, exist_ok=True)
    (args.folder / "isolated.jsonl").touch(exist_ok=False)
    with TemporaryDirectory(prefix="ink-bench-") as tmp:
        home = Path(tmp).resolve() / ".codex"
        home.mkdir()
        os.environ.update(HOME=str(home.parent), CODEX_HOME=str(home))
        for key in ("CODEX_THREAD_ID", "CODEX_TURN_ID", "OPENAI_API_KEY", "CODEX_API_KEY"):
            os.environ.pop(key, None)
        sys.path.insert(0, str(PLUGIN))
        import titles
        if titles.HOME != home or titles.DATA.parent != home:
            raise SystemExit("invalid test home")
        bench(titles, args.folder, args.samples)
