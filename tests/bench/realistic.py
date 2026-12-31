"""Offline accuracy of the local gate on labelled workflow prompts, without model inference."""
import argparse
import inspect
import json
from pathlib import Path
import statistics
import sys
import time

HERE = Path(__file__).resolve().parent


def evaluate(fn, repeats=30):
    cases = json.loads((HERE/"realistic_cases.json").read_text())
    accepts_title = fn is not None and "current_title" in inspect.signature(fn).parameters
    records = []
    for group, expect, title, prompt in cases:
        opts = {"current_title":title} if accepts_title else {}
        samples = []
        for _ in range(repeats):
            start = time.perf_counter_ns()
            skipped = bool(fn and fn(prompt,**opts))
            samples.append((time.perf_counter_ns()-start)/1000)
        records.append(dict(group=group,expected=expect,title=title,prompt=prompt,
                            skipped=skipped,median_us=round(statistics.median(samples),2)))
    keep = [r for r in records if r["expected"]=="keep"]
    change = [r for r in records if r["expected"]=="change"]
    return dict(n=len(records),kept=sum(r["skipped"] for r in keep),same=len(keep),
                false_skip=sum(r["skipped"] for r in change),new=len(change),
                worst_case_median_us=max(r["median_us"] for r in records),records=records)


if __name__=="__main__":
    parser=argparse.ArgumentParser()
    parser.add_argument("--plugin",type=Path,default=HERE.parents[1]/"plugins/ink-title")
    args=parser.parse_args()
    if not (args.plugin/"titles.py").is_file():
        parser.error("missing plugin")
    sys.path.insert(0,str(args.plugin.resolve()))
    if (args.plugin/"signals.py").exists():
        import signals
        gate=signals.continuation
    else:
        gate=None
    print(json.dumps(evaluate(gate),ensure_ascii=False,indent=2))
