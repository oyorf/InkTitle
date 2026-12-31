"""Run local checks sequentially, storing only fresh logs for M11. Requires Node and Playwright."""
import argparse
import os
from pathlib import Path
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[2]
PY = [sys.executable, "-B"]
COMMANDS = {
    "unit.log": [*PY, "-m", "unittest", "discover", "-s", "tests", "-v"],
    "v22.log": [*PY, "-m", "unittest", "discover", "-s", "tests", "-p", "test_v22.py", "-v"],
    "windows.log": [*PY, "-m", "unittest", "discover", "-s", "tests", "-p", "test_windows.py", "-v"],
    "bench.log": [*PY, "-m", "unittest", "discover", "-s", "tests/bench", "-v"],
    "chaos.json": [*PY, "tests/sim_chaos.py"],
    "realistic.json": [*PY, "tests/bench/realistic.py"],
    "cold.json": [*PY, "tests/bench/cold_stop.py"],
    "smoke.log": [*PY, "tests/smoke.py"],
    "ui.log": ["node", "tests/ui.cjs"],
}


def check(folder):
    folder.mkdir(parents=True,exist_ok=False)
    ok = True
    with (folder/"status.log").open("x") as status:
        for name,command in COMMANDS.items():
            with (folder/name).open("x") as log:
                code = subprocess.run(command,cwd=ROOT,stdout=log,stderr=subprocess.STDOUT).returncode
            print(name,code,file=status,flush=True)
            print(name,code,flush=True)
            ok = ok and code==0
    return ok


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--out",type=Path,required=True)
    os.umask(0o077)
    if not check(parser.parse_args().out):
        raise SystemExit("one or more local checks failed")
