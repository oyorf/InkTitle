"""Freeze test-only Codex evidence, then score and compare offline."""
import argparse
import hashlib
import json
import math
import os
from pathlib import Path
import re
from statistics import median
import sys
from uuid import UUID


HERE = Path(__file__).resolve().parent
CASES = json.loads((HERE / "cases.json").read_text())
METRICS = {"submit": "提交钩子", "stop": "收尾钩子", "turn": "完整轮次", "tail": "回答完成至轮次结束",
           "write": "请求至标题写入", "decision": "请求至插件处理完毕", "job": "认领任务至处理完毕"}


def rows(path):
    return [json.loads(line) for line in path.read_text().splitlines()]


def save(path, value):
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n")


def check(ok, message):
    if not ok:
        raise ValueError(message)


def freeze(folder):
    from live import m
    tid = str(UUID((folder/"thread").read_text().strip()))
    trial = rows(folder/"turns.jsonl")
    check(len(trial) == len(CASES), "incomplete trial")
    with m.Server() as server:
        t = server.thread(tid)
        check(m.desktop(t) and t.get("preview") == CASES[0]["prompt"], "invalid fixture")
        turns = server.turns(tid, 50, "full")[::-1]
        check(len(turns) == len(trial)+2, "unexpected turn count")
        control = []
        for item, case, method in zip(turns[:2], CASES, ["create_thread","send_message_to_thread"]):
            first = item["items"][0]
            check(first.get("name") == method and case["prompt"] in first["output"], "invalid control")
            control.append(dict(method=method, type=first["type"], status=item["status"], ms=item["durationMs"]))
        fixed = []
        for case, run, turn in zip(CASES, trial, turns[2:]):
            items = turn["items"]
            check(turn["id"] == run["turn"] and turn["durationMs"] == run["duration"]
                  and turn["status"] == "completed", "turn evidence does not match")
            check(items[0]["type"] == "userMessage" and items[0]["content"][0]["text"] == case["prompt"],
                  "unexpected user message")
            check(items[-1]["type"] == "agentMessage", "unexpected reply")
            fixed.append(dict(turn=turn["id"], types=[i["type"] for i in items],
                              answer_end=items[-1].get("completedAtMs")))
    writes = [dict(title=e["thread_name"], at=m.parse_stamp(e["updated_at"]).timestamp()*1000)
              for e in m.name_events(tid)]
    check(t["name"] == trial[-1]["title"] == writes[-1]["title"], "final title changed")
    check(not (folder/"host.json").exists(), "snapshot already exists")
    save(folder/"host.json",dict(controls=control, turns=fixed, writes=writes))


def stats(values):
    v = sorted(x for x in values if x is not None)
    if not v:
        return dict(n=0)
    result = dict(n=len(v), p50=round(median(v),3), min=min(v), max=max(v), total=round(sum(v),3))
    for q, minimum in ((95,20),(99,100)):
        if len(v) >= minimum:
            result["p"+str(q)] = v[math.ceil(q*len(v)/100)-1]
    return result


def score(case, row, changed):
    title = row["title"] or ""
    if case["expect"] == "protected":
        return title == case["manual"] and not changed
    if case["expect"] == "keep":
        return title == row["before"] and not changed
    return bool(len(changed) == 1 and title != row["before"] and changed[0]["title"] == title
                and re.search(case["match"],title,re.I))


def analyze(folder):
    config = json.loads((folder/"environment.json").read_text())
    check(config["cases"] == hashlib.sha256((HERE/"cases.json").read_bytes()).hexdigest(), "case file differs")
    trial = rows(folder/"turns.jsonl")
    hooks = rows(folder/"hooks.jsonl")
    events = rows(folder/"events.jsonl")
    host = json.loads((folder/"host.json").read_text())
    check(len(trial) == len(host["turns"]) == len(CASES), "missing live cases")
    check(events[-1]["kind"] == "end" and events[-1]["at"] > trial[-1]["end"], "observer incomplete")
    catalog = [e for e in events if e["kind"] == "catalog"]
    output = []
    for case, row, proof in zip(CASES, trial, host["turns"]):
        key, tid = row["key"], row["turn"]
        check(key == case["key"] and tid == proof["turn"], "wrong pairing")
        starts = [h for h in hooks if h["turn"] == tid and h["event"]!="sessionStart" and h["method"] == "hook/started"]
        ends = [h for h in hooks if h["turn"] == tid and h["event"]!="sessionStart" and h["method"] == "hook/completed"]
        check(len(starts) == len(ends) == 2 and {e["event"] for e in starts} == {e["event"] for e in ends}
              == {"userPromptSubmit","stop"},
              "missing or duplicate native hook data for " + key)
        duration = {e["event"]:e["duration"] for e in ends}
        when = row["start"]
        window = [e for e in events if when <= e['at'] <= row.get("observed",row["end"]+1000)]
        state = [e for e in window if e["kind"] == "state" and e["turn"] == tid]
        claimed = next((e["mtime"] for e in state if "job" in e["flags"]), None)
        issued = next((e["mtime"] for e in state if "issued" in e["flags"]), None)
        # A process is counted only inside the turn's window. A missing sample is not a zero.
        processes = [e for e in window if e["kind"]=="process" and e["start"] >= when]
        roles = [e["role"] for e in processes]
        by_role = {e["role"]:e for e in processes}
        complete = (sorted(roles)==["hook","hook.codex","stop","worker","worker.codex"]
                    and by_role["hook"]["pid"]==by_role["worker"]["ppid"]==by_role["hook.codex"]["ppid"]
                    and by_role["worker"]["pid"]==by_role["worker.codex"]["ppid"]
                    and by_role["hook"]["ppid"]==by_role["stop"]["ppid"])
        samples = [e for e in window if e["kind"] == "sample"]
        resident = [e for e in events if e["kind"]=="resident"]
        service = [e.get("service", {}) for e in samples]
        if config["version"] != "1.3.7":
            complete = (all(roles.count(r)==1 for r in ("hook","stop"))
                        and by_role["hook"]["ppid"] == by_role["stop"]["ppid"]
                        and any("inkd" in pair and "inkd.codex" in pair for pair in service))
        peak = max((e["rss"] for e in samples),default=0)
        changed = [w for w in host["writes"] if when <= w["at"] < row.get("observed",row["end"]+1250)]
        write = changed[0]["at"] if changed else None
        synced = None
        if write and events[-1]["at"] >= write + 5000:
            observed = [e for e in catalog if e["at"] <= write+5000]
            later = [w for w in host["writes"] if write < w["at"] <= write+5000]
            if observed and not later and observed[-1]["title"] is not None:
                synced = observed[-1]["title"] == row["title"]
        output.append(dict(key=key, expect=case["expect"], ok=score(case,row,changed),
                           submit=duration["userPromptSubmit"], stop=duration["stop"], turn=row["duration"],
                           tail=round(row["end"]-proof["answer_end"],1) if proof.get("answer_end") else None,
                           write=round(write-when,1) if write else None,
                           decision=round(issued-when,1) if issued else None,
                           job=round(issued-claimed,1) if claimed and issued else None,
                           calls=row.get("naming_calls", 1 if claimed and issued and config["version"]=="1.3.7" else None),
                           codex_seen=sum(role.endswith(".codex") for role in roles)
                           + sum(e["role"].endswith(".codex") and when<=e["start"]<row["end"] for e in resident),
                           peak_mib=round(peak/2**20,1) if complete else None, synced_5s=synced,
                           hook_errors=sum(e["status"]!="completed" for e in ends), title=row["title"]))
    auto = [r for r in output if r["expect"] != "protected"]
    follow = [r for r in auto if r["expect"] == "keep"]
    isolated = rows(folder/"isolated.jsonl")
    check(len({g["group"] for g in isolated})==len(isolated)==6, "incomplete isolated timings")
    return dict(protocol=1, environment=config, controls=host["controls"], cases=output,
                auto={k:stats(r[k] for r in auto) for k in [*METRICS,"peak_mib"]},
                keep={k:stats(r[k] for r in follow) for k in ["submit","stop","calls"]},
                isolated={g["group"]:stats(g["ms"]) for g in isolated},
                warnings=[e for e in events if e["kind"] in ("read_busy","error")])


def compare(a,b):
    check(a["protocol"] == b["protocol"], "different protocols")
    for field in ("cli","platform","python","main","main_effort","naming","naming_effort","cases","rules","rule_hash"):
        check(a["environment"][field] == b["environment"][field], "unmatched condition: " + field)
    check([r["key"] for r in a["cases"]] == [r["key"] for r in b["cases"]], "different workloads")
    versions = [d["environment"]["version"] for d in (a,b)]
    table = [f"# InkTitle {versions[0]} → {versions[1]}", "", "负数表示用时减少。按用例配对，手改保护单列。", "",
             "| 指标 | 基线 ms | 候选 ms | 变化 |", "| --- | ---: | ---: | ---: |"]
    for group, key, label, q in [
        ("auto","submit","并行提交 P50","p50"), ("auto","stop","等待开启 Stop P50","p50"),
        ("keep","stop","同题 Stop P50","p50"), ("auto","turn","整轮 P50","p50"),
        ("auto","write","写入 P50","p50"), ("isolated","parallel_stop_no_wait","关闭等待 Stop P99","p99"),
        ("isolated","follow_submit","跟随提交 P99","p99")]:
        x,y=a[group][key],b[group][key]
        if x["n"]!=y["n"] or q not in x or q not in y or (
            group == "auto" and [r["key"] for r in a["cases"] if r[key] is not None]
            != [r["key"] for r in b["cases"] if r[key] is not None]):
            table.append(f"| {label} | — | — | 样本不足或数量不同 |")
        else:
            delta=100*(y[q]-x[q])/x[q] if x[q] else None
            diff=f"{delta:+.1f}%" if delta is not None else "—"
            table.append(f"| {label} | {x[q]} | {y[q]} | {diff} |")
    table += ["","| 用例 | 基线命中 | 候选命中 | 提交变化 ms | Stop 变化 ms | 5 秒目录同步（前→后） |",
              "| --- | --- | --- | ---: | ---: | --- |"]
    yn = {True:"是", False:"否", None:"—"}
    for x,y in zip(a["cases"],b["cases"]):
        table.append(f"| {x['key']} | {yn[x['ok']]} | {yn[y['ok']]} | {y['submit']-x['submit']:+} | "
                     f"{y['stop']-x['stop']:+} | {yn[x['synced_5s']]} → {yn[y['synced_5s']]} |")
    for name,d in [("基线",a),("候选",b)]:
        calls = d["keep"]["calls"]
        count = f"{calls['total']}/{calls['n']}" if calls["n"]==d["keep"]["stop"]["n"] else "证据不足"
        failures = sum(c["hook_errors"] for c in d["cases"])
        table.extend(["", f"{name}同题命名调用 {count}，异常钩子 {failures} 次。"])
    return "\n".join(table)+"\n"


def markdown(result):
    auto = result["auto"]
    lines = ["# InkTitle 测量明细", "", "单位为毫秒。自动命名统计排除最后的手改保护样本。", "",
             "| 自动命名 | 样本 | 最小 | 中位 | 最大 |","| --- | ---: | ---: | ---: | ---: |"]
    for k,label in METRICS.items():
        r=auto[k]
        lines.append(f"| {label} | {r['n']} | {r.get('min','—')} | {r.get('p50','—')} | {r.get('max','—')} |")
    lines += ["", "## 每轮结果", "", "命中按固定用例判断。保持只检查是否保留上一标题，不能证明上一标题正确。",
              "目录同步检查的是写入 5 秒后的桌面缓存。横线表示没有新写入或缺少证据。", "",
              "| 用例 | 提交 | Stop | 整轮 | 写入 | 命中 | 目录同步 | 实际标题 |",
              "| --- | ---: | ---: | ---: | ---: | --- | --- | --- |"]
    yn={True:"是",False:"否",None:"—"}
    for r in result["cases"]:
        title=(r["title"] or "—").replace("|","\\|")
        lines.append(f"| {r['key']} | {r['submit']} | {r['stop']} | {r['turn']} | {r['write'] or '—'} | "
                     f"{yn[r['ok']]} | {yn[r['synced_5s']]} | {title} |")
    lines += ["", "## 隔离测量", "", "前三次预热已排除。P95 与 P99 分别要求至少 20 次和 100 次。",
              "", "| 对照 | 样本 | 中位 | P95 | P99 | 最大 |", "| --- | ---: | ---: | ---: | ---: | ---: |"]
    for k,r in result["isolated"].items():
        lines.append(f"| {k} | {r['n']} | {r['p50']} | {r.get('p95','—')} | {r.get('p99','—')} | {r['max']} |")
    return "\n".join(lines)+"\n"


if __name__ == "__main__":
    os.umask(0o077)
    parser=argparse.ArgumentParser()
    parser.add_argument("folder", type=Path)
    parser.add_argument("--snapshot", action="store_true", help="read back the test thread once via Codex")
    parser.add_argument("--compare",type=Path,help="earlier results.json")
    args=parser.parse_args()
    if args.snapshot:
        freeze(args.folder)
    result=analyze(args.folder)
    save(args.folder/"results.json",result)
    (args.folder/"明细.md").write_text(markdown(result))
    if args.compare:
        diff=compare(json.loads(args.compare.read_text()),result)
        (args.folder/"对比.md").write_text(diff)
    print(args.folder/"明细.md")
