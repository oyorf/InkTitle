"""Run synthetic prompts through Codex's native turn/start and trusted installed hooks.

Requires a dedicated two-turn Desktop control (see README). No plugin install,
hook emulation, trust changes or writes to host databases. Uses real model quota.
"""
import argparse
import hashlib
import json
import os
from pathlib import Path
import platform
import signal
import subprocess
import sys
import time
from uuid import UUID

HERE = Path(__file__).resolve().parent
CASES = json.loads((HERE / "cases.json").read_text())
ROOT = HERE.parents[1]
sys.path.insert(0, str(ROOT / "plugins/ink-title"))
import titles as m

MAIN_MODEL = "gpt-6.1-terra"
EFFORT = "low"


def ms():
    return time.time_ns() / 1e6


def dump(file, obj):
    print(json.dumps(obj, ensure_ascii=False), file=file, flush=True)


def records(path):
    return [json.loads(line) for line in path.read_text().splitlines()] if path.exists() else []


def require(ok, why):
    if not ok:
        raise SystemExit(why)


def preflight(tid, folder, done):
    with m.Server(load_settings=True) as s:
        t = s.thread(tid)
        require(t["id"] == tid and m.desktop(t) and t.get("threadSource") == "agent_created_thread"
                and t.get("preview") == CASES[0]["prompt"], "not the dedicated synthetic thread")
        turns = s.turns(tid, 50, "full")
        require(len(turns) == 2 + len(done) and all(turn["status"] == "completed" for turn in turns),
                "unexpected turns, stop to avoid touching unrelated work")
        require(all(row["turn"] == turn["id"] for row, turn in zip(done, list(reversed(turns))[2:])),
                "unexpected turn IDs")
        for turn, case, name in zip(turns[::-1][:2], CASES, ("create_thread","send_message_to_thread")):
            item = turn["items"][0]
            require(item["type"] == "functionCallOutput" and item.get("name") == name
                    and case["prompt"] in item.get("output",""), "expected two matching control messages")
        require(not done or t["name"] == done[-1]["title"], "title changed externally")
        if not done and m.VERSION == "1.3.7":
            require(not m.state_path(tid).exists(), "unexpected management state in control")
            require(m.may_adopt(s, t, t.get("name"), list(m.name_events(tid))),
                    "initial title lacks provenance, do not take over")
        hooks = [h for h in s.call("hooks/list", cwds=[t["cwd"]])["data"][0]["hooks"]
                 if h.get("pluginId") == m.PLUGIN_ID]
        require({h["eventName"] for h in hooks}=={"userPromptSubmit","stop","sessionStart"} and len(hooks)==3 and all(h["enabled"] and h["trustStatus"] == "trusted" for h in hooks),
                "all three hooks must already be enabled and trusted")
        root = Path(hooks[0]["sourcePath"]).parent.parent
        for f in m.ROOT.rglob("*"):
            if f.is_file() and "__pycache__" not in f.parts and f.name != ".DS_Store":
                require((root/f.relative_to(m.ROOT)).read_bytes() == f.read_bytes(),
                        "installed plugin differs: " + f.name)
        r = m.rules()
        require(r["enabled"] and r["naming_mode"] == "parallel" and r["update_mode"] == "topic"
                and r["wait_for_title"], "this protocol expects parallel / topic / wait on")
        model, effort, _ = m.resolve_effective_model(r, s.models, s.config)
        config = dict(version=m.VERSION, cli=subprocess.check_output([s.cli, "--version"], text=True).strip(),
                      git=subprocess.check_output(["git", "-C", str(ROOT), "rev-parse", "HEAD"], text=True).strip(),
                      platform=platform.platform(), python=platform.python_version(), main=MAIN_MODEL,
                      main_effort=EFFORT, naming=model, naming_effort=effort,
                      cases=hashlib.sha256((HERE/"cases.json").read_bytes()).hexdigest(),
                      rule_hash=m.naming_revision(r), rules={k:r[k] for k in (
                          "template", "max_length", "title_lang", "naming_mode", "update_mode", "wait_for_title")},
                      initial_index_bytes=(m.HOME / "session_index.jsonl").stat().st_size)
        if done:
            old = json.loads((folder / "environment.json").read_text())
            for k in config.keys() - {"initial_index_bytes"}:
                require(old[k] == config[k], "changed run condition: " + k)
        else:
            (folder / "environment.json").write_text(json.dumps(config, indent=2, ensure_ascii=False))
        return s.cli, t["cwd"], t["name"]


class Host:
    def __init__(self, cli, folder, tid):
        self.tid = tid
        self.seq = 0
        self.proc = subprocess.Popen([cli, "app-server"], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                     stderr=subprocess.DEVNULL, text=True, encoding="utf-8",
                                     env={k:v for k,v in os.environ.items() if k not in ("CODEX_THREAD_ID","CODEX_TURN_ID")})
        self.log = (folder / "hooks.jsonl").open("a")

    def send(self, **body):
        dump(self.proc.stdin, body)

    def read_until(self, seq=None, turn=None):
        for line in self.proc.stdout:
            at = ms()
            msg = json.loads(line)
            if "method" not in msg and seq and msg.get("id") == seq:
                if msg.get("error"):
                    raise RuntimeError(str(msg["error"])[:250])
                return msg["result"]
            method, params = msg.get("method", ""), msg.get("params") or {}
            if "id" in msg and method:
                self.send(id=msg["id"], error=dict(code=-32601, message="Unsupported test client request"))
                continue
            if params.get("threadId") != self.tid:
                continue
            if method in ("hook/started","hook/completed"):
                run = params["run"]
                if "/ink-title/" in str(run.get("sourcePath")) or str(run.get("statusMessage")).startswith("InkTitle:"):
                    dump(self.log, dict(at=at, method=method, turn=params.get("turnId"),
                                        event=run["eventName"], duration=run.get("durationMs"), status=run["status"]))
            if method == "turn/completed" and turn and params["turn"]["id"] == turn:
                return params["turn"]
        raise RuntimeError("Codex disconnected")

    def call(self, method, **params):
        self.seq += 1
        self.send(id=self.seq, method=method, params=params)
        return self.read_until(seq=self.seq)

    def thread(self, tid):
        return self.call("thread/read",threadId=tid,includeTurns=False)["thread"]

    def close(self):
        self.log.close()
        self.proc.stdin.close()
        try:
            self.proc.wait(timeout=3)
        except subprocess.TimeoutExpired:
            self.proc.terminate()
            self.proc.wait(timeout=5)


def drive(folder, until):
    tid = str(UUID((folder / "thread").read_text().strip()))
    require(tid != os.getenv("CODEX_THREAD_ID"), "never run against the current chat")
    done = records(folder / "turns.jsonl")
    require(0 <= len(done) < until <= len(CASES), "choose a later end case")
    require([r['key'] for r in done] == [c['key'] for c in CASES[:len(done)]], "wrong case order")
    cli, cwd, previous = preflight(tid, folder, done)
    host = Host(cli, folder, tid)
    try:
        signal.alarm(60)
        host.call("initialize", clientInfo={"name":"ink_title_bench","version":"1.0"},
                  capabilities={"experimentalApi":True})
        host.send(method="initialized")
        resumed = host.call("thread/resume", threadId=tid, cwd=cwd, model=MAIN_MODEL, excludeTurns=True,
                            sandbox="read-only", approvalPolicy="never",
                            developerInstructions="只回答用户的简短问题。每次只回答一句。不得调用工具、执行命令或操作文件。")
        require(resumed["thread"]["id"] == tid, "unexpected resume target")
        for case in CASES[len(done):until]:
            signal.alarm(90)
            with m.Server() as check:
                require(check.thread(tid).get("name") == previous, "external change, refusing further tests")
                if case.get("manual"):
                    require(len(done) == len(CASES)-1, "manual test belongs last")
                    check.call("thread/name/set", threadId=tid, name=case["manual"])
                    previous = check.thread(tid)["name"]
                    require(previous == case["manual"], "manual change not visible")
            start = ms()
            t = host.call("turn/start", threadId=tid, model=MAIN_MODEL, effort=EFFORT,
                          input=[{"type":"text","text":case["prompt"]}])["turn"]
            result = host.read_until(turn=t["id"])
            end = ms()
            observed_at_turn_end = host.thread(tid).get("name")
            require(result["status"] == "completed", "turn failed: "+str(result.get("error"))[:250])
            time.sleep(1.25)
            observed=ms()
            state = m.read(m.state_path(tid)) if m.state_path(tid).exists() else {}
            with m.Server() as check:
                title = check.thread(tid).get("name")
            row = dict(key=case["key"], turn=t["id"], start=start, end=end, observed=observed, duration=result["durationMs"],
                       before=previous, title=title, observed_at_turn_end=observed_at_turn_end, managed=state.get("turn")==t["id"],
                       flags=[k for k in ("locked","attempted","ticket","issued","written","retry_title") if state.get(k)])
            if m.VERSION != "1.3.7":
                import journal
                entries = journal.diagnostics(m.DATA,t["id"])
                if any(e["event"]=="hook" for e in entries):
                    row["naming_calls"] = sum(e["event"]=="request" for e in entries)
                    row["local_keep"] = any(e["detail"]=="continuation" for e in entries)
                    row["model_results"] = sum(e["event"]=="generated" for e in entries)
            with (folder / "turns.jsonl").open("a") as out:
                dump(out,row)
            dump(sys.stdout,row)
            done.append(row)
            previous = title
            hooks = [e for e in records(folder / "hooks.jsonl") if e["turn"]==t["id"] and e["method"]=="hook/completed"]
            require({e["event"] for e in hooks if e["event"]!="sessionStart"} == {"userPromptSubmit","stop"}, "missing native hook event")
            if m.VERSION == "1.3.7":
                require(not state.get("ticket") and (row["managed"] or case.get("manual")), "no settled test state")
            if not case.get("manual"):
                require(not state.get("locked"), "unexpected lock")
    finally:
        signal.alarm(0)
        host.close()


def run_suite(folder, tid):
    """Keep the same three app-server lifetimes as the measured baseline."""
    tid = str(UUID(tid))
    require(tid != os.getenv("CODEX_THREAD_ID"), "never run against the current chat")
    folder.mkdir(parents=True, exist_ok=True, mode=0o700)
    require(not any((folder/f).exists() for f in ("thread","events.jsonl","finish","turns.jsonl","hooks.jsonl")),
            "choose a new run directory")
    (folder/"thread").write_text(tid+"\n")
    observer = subprocess.Popen([sys.executable, "-B", str(HERE/"observe.py"), str(folder), "900"])
    try:
        time.sleep(.35)
        require(observer.poll() is None, "observer did not start")
        drive(folder, 1)
        time.sleep(5)
        drive(folder, len(CASES)-1)
        time.sleep(6)
        if m.VERSION == "1.3.7" and (m.HOME/"sqlite/codex.db").exists():
            import sidebar
            state = m.read(m.state_path(tid))
            cached = sidebar._catalog().get(tid)
            kind = sidebar._kind(state, cached)
            with m.Server() as s:
                confirmed = bool(kind and sidebar._current(s, tid, state, kind, cached))
            (folder/"before-manual.json").write_text(json.dumps(dict(
                kind=kind, state=state.get("candidate"), catalog=cached[0] if cached else None,
                checked=confirmed), ensure_ascii=False))
        drive(folder, len(CASES))
        time.sleep(5)
    finally:
        (folder/"finish").touch()
        require(observer.wait(timeout=5) == 0, "observer failed")


def timeout(*_):
    raise TimeoutError("Codex test request timed out")


if __name__ == '__main__':
    os.umask(0o077)
    signal.signal(signal.SIGALRM, timeout)
    parser=argparse.ArgumentParser()
    parser.add_argument("folder", type=Path)
    parser.add_argument("--thread", required=True, help="dedicated Desktop thread ID with two controls")
    parser.add_argument("--live", action="store_true", required=True, help="uses real model quota and renames the dedicated test thread")
    args=parser.parse_args()
    run_suite(args.folder, args.thread)
