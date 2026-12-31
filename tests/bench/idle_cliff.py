"""Real Codex turns across 95 seconds of inactivity. Only a disposable test home is valid."""
import argparse
import json
import os
from pathlib import Path
import signal
import time
from uuid import UUID

import live
from live import m, require


def run(folder, tid):
    tid = str(UUID(tid))
    require(os.getenv("CODEX_HOME") and m.HOME.resolve() != (Path.home()/".codex").resolve()
            and tid != os.getenv("CODEX_THREAD_ID"), "dedicated test home only")
    folder.mkdir(parents=True,exist_ok=False,mode=0o700)
    cli, cwd, previous = live.preflight(tid,folder,[])
    host = live.Host(cli,folder,tid)
    evidence = {"version":m.VERSION, "turns":[]}
    path = m.state_path(tid)
    try:
        signal.alarm(90)
        host.call("initialize",clientInfo={"name":"ink_title_bench","version":"1.0"},
                  capabilities={"experimentalApi":True})
        host.send(method="initialized")
        thread = host.call("thread/resume",threadId=tid,cwd=cwd,model=live.MAIN_MODEL,
                           excludeTurns=True,sandbox="read-only",approvalPolicy="never",
                           developerInstructions="只回答用户的简短问题。每次只回答一句。不得调用工具、执行命令或操作文件。")
        require(thread["thread"]["id"]==tid,"unexpected resume target")
        for i in (0,1,3):
            case = live.CASES[i]
            if i==1:
                signal.alarm(0)
                before = path.read_bytes()
                start = time.monotonic()
                # No keepalive, ping, title RPC or synthetic clock during this interval.
                time.sleep(95)
                evidence["idle_seconds"] = time.monotonic()-start
                require(evidence["idle_seconds"]>=95 and path.read_bytes()==before,
                        "activity or state change during idle")
            signal.alarm(90)
            turn = host.call("turn/start",threadId=tid,model=live.MAIN_MODEL,effort=live.EFFORT,
                             input=[dict(type="text",text=case["prompt"])])["turn"]
            result = host.read_until(turn=turn["id"])
            require(result["status"]=="completed","turn failed")
            hooks = [r for r in live.records(folder/"hooks.jsonl")
                     if r["method"]=="hook/completed" and r["turn"]==turn["id"]]
            hooks=[h for h in hooks if h["event"]!="sessionStart"]
            require(len(hooks)==2 and all(r["status"]=="completed" for r in hooks),"missing host timings")
            timings = {r["event"]:r["duration"] for r in hooks}
            time.sleep(1.25)
            state = m.read(path)
            with m.Server() as reader:
                title = reader.thread(tid)["name"]
            require(state.get("turn")==turn["id"] and state.get("issued") and state.get("written")
                    and title==state["candidate"] and not state.get("ticket"),"unmanaged test chat")
            entry = dict(case=case["key"],turn=turn["id"],text=case["prompt"],title=title,
                         submit=timings["userPromptSubmit"],stop=timings["stop"],duration=result["durationMs"],
                         expected_action=(previous==title)==(i==1))
            previous = title
            live.dump(os.sys.stdout,entry)
            evidence["turns"].append(entry)
        evidence["under_55_ms"] = all(r["submit"]<=55 for r in evidence["turns"][1:])
        return evidence
    finally:
        signal.alarm(0)
        host.close()
        (folder/"idle.json").write_text(json.dumps(evidence,ensure_ascii=False,indent=2)+"\n")


if __name__=="__main__":
    parser=argparse.ArgumentParser()
    parser.add_argument("folder",type=Path)
    parser.add_argument("--thread",required=True)
    parser.add_argument("--live",action="store_true",required=True)
    args=parser.parse_args()
    signal.signal(signal.SIGALRM,live.timeout)
    run(args.folder,args.thread)
