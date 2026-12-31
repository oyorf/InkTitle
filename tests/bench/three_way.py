"""Offline matched comparison. Keep the original 13 cases and separate populations."""
import argparse
import json
from pathlib import Path
from statistics import median

import report

LABELS = ("v1.3.7 重跑","V2 初版 bb034d7","V2.1")
GROUPS = (("change","首次接管与换题",5),("keep","同题追问",7),("protected","手改保护",1))


def group_stats(data, kind):
    cases = [row for row in data["cases"] if row["expect"]==kind]
    result = {"n":len(cases),"ok":sum(c["ok"] for c in cases)}
    for key in ("submit","stop","turn","write"):
        result[key] = report.stats(row[key] for row in cases)
    result["calls"] = sum(c["calls"] for c in cases) if all(c["calls"] is not None for c in cases) else None
    return result


def metrics(folder):
    result = report.analyze(folder)
    report.check(json.loads((folder/"results.json").read_text())==result,"raw evidence mismatch")
    groups = {k:group_stats(result,k) for k,_,n in GROUPS}
    for k,_,n in GROUPS:
        report.check(groups[k]["n"]==n, "incomplete "+k)
    for k in ("follow_submit","parallel_stop_no_wait"):
        report.check(result["isolated"][k]["n"]==120,"incomplete control")
    events = report.rows(folder/"events.jsonl")
    # Never attribute a concurrent hook from another Codex host based on
    # time alone. Follow the actual hook -> worker/service -> CLI parent chain.
    processes = [e for e in events if e["kind"] in ("process","resident")]
    hooks = report.rows(folder/"hooks.jsonl")
    children = []
    for row in report.rows(folder/"turns.jsonl")[:-1]:
        start = next(h["at"] for h in hooks if h["turn"]==row["turn"] and
                     h["method"]=="hook/started" and h["event"]=="userPromptSubmit")
        candidates = [p for p in processes if p["role"]=="hook" and abs(p["start"]-start)<80]
        if len(candidates)!=1:
            continue
        root = candidates[0]["pid"]
        owners = {root}|{p["pid"] for p in processes if p["ppid"]==root and p["role"] in ("inkd","worker")}
        children.extend(p["pid"] for p in processes if p["ppid"] in owners and p["role"].endswith(".codex"))
    service = [e for e in processes if e["role"]=="inkd"]
    peak = max([e["peak"] for e in service],default=0)/1048576
    rows = json.loads((folder/"journal.json").read_text()) if (folder/"journal.json").exists() else []
    generations = [e["ms"] for e in rows if e["event"]=="generated"][::-1]
    return dict(groups=groups, cli_children=len(set(children)), service_peak_mib=round(peak,4) if peak else None,
                slot_usage=[e["detail"] for e in rows if e["event"]=="slot"][::-1],
                cold_ms=[e["ms"] for e in rows if e["event"]=="connection" and e["ms"] is not None],
                generated_ms=generations, trial=result)


def compare_three(folders):
    sets=[metrics(f) for f in folders]
    baseline = sets[0]["trial"]
    for d in sets[1:]:
        report.compare(baseline,d["trial"])
        report.check(d["trial"]["environment"]["initial_index_bytes"]==
                     baseline["environment"]["initial_index_bytes"],"different starting index")
    report.check([s["trial"]["environment"]["version"] for s in sets]==["1.3.7","2.0.0","2.1.0"],
                 "unexpected version sequence")
    report.check(sets[1]["trial"]["environment"]["git"].startswith("bb034d7"),"wrong V2 commit")
    return dict(zip(LABELS,sets))


def ms(v):
    return "—" if v is None else f"{v:,.1f}".removesuffix(".0")


def render(sets):
    text=["# InkTitle 三方测试明细","","所有耗时单位为毫秒。每项按轮次配对，完整轮次、钩子和标题写入有时间重叠，不能相加。"]
    def table(label, entries):
        text.extend(["", "| "+label+" | "+" | ".join(LABELS)+" |","| --- | ---: | ---: | ---: |"])
        text.extend("| "+key+" | "+" | ".join(str(v) for v in values)+" |" for key,values in entries)
    data=list(sets.values())
    for kind,label,n in GROUPS:
        text.extend(["",f"## {label} · {n} 轮"])
        entries=[]
        for key,name in (("submit","提交"),("stop","收尾 Stop"),("turn","完整轮次"),("write","标题写入")):
            if key=="write" and kind!="change":
                continue
            rows=[d["groups"][kind][key] for d in data]
            if key=="write" and any(r["n"]!=n for r in rows):
                entries.append(("实际写入次数",[r["n"] for r in rows]))
            for field,desc in ((("total",""),) if n==1 else (("p50","中位数"),("total","总计"),("max","最大"))):
                entries.append(((name+" "+desc).strip(),[ms(r.get(field)) for r in rows]))
        entries.append(("符合预期",[f"{d['groups'][kind]['ok']}/{n}" for d in data]))
        if kind!="protected":
            entries.append(("命名模型请求轮次",[ms(d["groups"][kind]["calls"]) for d in data]))
        table("指标",entries)
    text.extend(["","## 逐轮核对","","每格按「提交 / 收尾 / 整轮」排列。"])
    entries=[]
    for i,case in enumerate(report.CASES):
        rows=[d["trial"]["cases"][i] for d in data]
        entries.append((case["key"],[" / ".join(ms(r[k]) for k in ("submit","stop","turn"))
                                    + ("" if r["ok"] else " ✗") for r in rows]))
    table("测试用例",entries)
    text.extend(["","## 隔离控制组","","每组预热 3 次后计时 120 次，每格按「中位数 / P95 / P99」排列。"])
    entries=[]
    for k,label in (("python_empty","空 Python"),("follow_submit","跟随模式提交"),("parallel_stop_no_wait","关闭等待的 Stop")):
        entries.append((label,[" / ".join(ms(d["trial"]["isolated"][k][p]) for p in ("p50","p95","p99")) for d in data]))
    table("对照",entries)
    text.extend(["","## 资源与正确性"])
    table("指标",[
        ("命名服务峰值 MiB",["—" if d["service_peak_mib"] is None else f"{d['service_peak_mib']:.3f}" for d in data]),
        ("自动命名 12 轮观测新增 Codex 进程数",[d["cli_children"] for d in data]),
        ("宿主钩子异常次数",[sum(r["hook_errors"] for r in d["trial"]["cases"]) for d in data]),
        ("命名生成阶段中位数",[ms(median(d["generated_ms"])) if d["generated_ms"] else "—" for d in data])
    ])
    text.extend(["","横线表示该项无数据。进程由外部采样，短命进程或峰值可能漏采。旧版的命名请求根据任务状态和代码路径推断。"])
    return "\n".join(text)+"\n"


if __name__=="__main__":
    p=argparse.ArgumentParser()
    p.add_argument("runs",nargs=3,type=Path)
    p.add_argument("--out",type=Path,required=True)
    args=p.parse_args()
    data=compare_three(args.runs)
    args.out.mkdir(parents=True,exist_ok=True)
    report.save(args.out/"comparison.json",data)
    (args.out/"三方明细.md").write_text(render(data))
