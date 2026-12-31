"""Re-run the 13 original native controls in a private home. macOS, real model quota."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import shutil
import signal
import sqlite3
import subprocess
import sys
import tempfile
import time
from uuid import UUID

import isolated
import report
from multimodal import install_in_home

ROOT = isolated.ROOT
HERE = Path(__file__).resolve().parent


def restore(home, daily, control, m):
    """Copy only the two recorded control turns; never point a writer at the original."""
    tid = str(UUID((control/"thread").read_text().strip()))
    expected = json.loads((control/"environment.json").read_text())
    assert hashlib.sha256((HERE/"cases.json").read_bytes()).hexdigest()==expected["cases"]
    session, = (daily/"sessions").glob("*/*/*/*-"+tid+".jsonl")
    target = home/session.relative_to(daily)
    target.parent.mkdir(parents=True)
    completed = 0
    with session.open() as source,target.open("x") as dst:
        for line in source:
            row=json.loads(line)
            p=row["payload"]
            if row["type"]=="session_meta":
                assert p["id"]==tid and p["originator"]=="Codex Desktop"
                assert p["thread_source"]=="agent_created_thread"
                p.pop("history_mode",None)
            row.pop("ordinal",None)
            dst.write(json.dumps(row,ensure_ascii=False)+"\n")
            if row["type"]=="event_msg" and p.get("type")=="task_complete":
                completed+=1
                if completed==2:
                    break
    assert completed==2 and target.stat().st_size<200000
    with (daily/"session_index.jsonl").open() as f:
        entry=next(line for line in f if tid in line and json.loads(line).get("id")==tid)
    assert json.loads(entry)["thread_name"]==json.loads((control/"host.json").read_text())["writes"][0]["title"]
    # The isolated HOME must still have the original Desktop adoption proof.
    # Copy the real records (including competing writes) from the index window.
    from datetime import timedelta, timezone
    stamp=m.parse_stamp(json.loads(entry)["updated_at"]).astimezone(timezone.utc)
    window=[stamp+timedelta(seconds=i) for i in (-1,0,1)]
    prefixes=tuple(v.strftime("%Y-%m-%dT%H:%M:%S").encode() for v in window)
    for day in {v.strftime("%Y/%m/%d") for v in window}:
        for log in (m.DESKTOP_LOGS/day).glob("codex-desktop-*.log"):
            with log.open("rb") as source:
                evidence=[line for line in source if line.startswith(prefixes) and any(
                    tag in line for tag in (b"method=thread/name/set ",b"feature=thread_title ",
                                            b"Conversation created ",b"method=turn/start ",b"tool=create_thread "))]
            if evidence:
                destination=home/"Library/Logs/com.openai.codex"/day/log.name
                destination.parent.mkdir(parents=True,exist_ok=True)
                destination.write_bytes(b"".join(evidence))
    remaining=expected["initial_index_bytes"]-len(entry.encode())
    with (home/"session_index.jsonl").open("x") as f:
        i=1
        while remaining>260:
            line=m.dump(dict(id=str(UUID(int=i)),thread_name="Fixture",updated_at="2026-01-01T00:00:00.000Z"))+"\n"
            f.write(line)
            remaining-=len(line.encode())
            i+=1
        f.write(" "*(remaining-1)+"\n"+entry)
    m.DATA.mkdir()
    shutil.copyfile(daily/"ink-title/rules.json",m.CONFIG)
    assert m.naming_revision(m.rules())==expected["rule_hash"]
    return tid,target


def trial(out, control, home):
    daily=Path.home()/".codex"
    assert home!=daily and not home.is_relative_to(daily)
    os.environ["CODEX_HOME"]=str(home)
    for key in ("CODEX_THREAD_ID","CODEX_TURN_ID","OPENAI_API_KEY","CODEX_API_KEY"):
        os.environ.pop(key,None)
    import live
    m=live.m
    assert m.HOME==home and m.ROOT==isolated.PLUGIN
    tid,path=restore(home,daily,control,m)
    cli=shutil.which("codex")
    root=install_in_home(home,daily,m,cli,tid)
    with m.Server() as s:
        assert Path(s.thread(tid)["path"]).resolve()==path
    live.preflight(tid,home,[])
    signal.signal(signal.SIGALRM,live.timeout)
    try:
        live.run_suite(out,tid)
        report.freeze(out)
        report.save(out/"source.json",{p.relative_to(root).as_posix():hashlib.sha256(p.read_bytes()).hexdigest() for p in root.rglob("*.py")})
        with sqlite3.connect(str(m.DATA/"state.sqlite3")) as src,sqlite3.connect(str(out/"state.sqlite3")) as dst:
            src.backup(dst)
            dst.execute("PRAGMA journal_mode=DELETE")
    finally:
        sys.path.insert(0,str(root))
        import ipc
        assert Path(ipc.ROOT)==root
        ipc.exchange("shutdown",{})
        time.sleep(.8)


if __name__=="__main__":
    parser=argparse.ArgumentParser()
    parser.add_argument("--live",required=True,action="store_true")
    parser.add_argument("--control",type=Path,default=ROOT/".local/baseline")
    parser.add_argument("--out",type=Path,required=True)
    args=parser.parse_args()
    os.umask(0o077)
    args.out.mkdir(parents=True,exist_ok=False)
    with tempfile.TemporaryDirectory(prefix="ink-control-") as tmp:
        trial(args.out,args.control,Path(tmp).resolve())
    subprocess.run([sys.executable,"-B",str(HERE/"isolated.py"),str(args.out)],check=True)
    subprocess.run([sys.executable,"-B",str(HERE/"report.py"),str(args.out),
                    "--compare",str(ROOT/".local/release-v21/results.json")],check=True)
