"""Passive macOS sampler for a dedicated Desktop test. Writes only to a fresh run folder."""
import ctypes
import json
import os
from pathlib import Path
import re
import sqlite3
import struct
import subprocess
import sys
import time
from uuid import UUID

HOME = Path(os.environ.get("CODEX_HOME") or Path.home() / ".codex")
DATA = HOME / "ink-title"
LIB = ctypes.CDLL('/usr/lib/libproc.dylib')
# macOS sys/proc_info.h: proc_bsdinfo, proc_taskinfo (64-bit).
PIDS = (ctypes.c_int * 8192)()
BUF = ctypes.create_string_buffer(256)


def pids():
    n = LIB.proc_listallpids(PIDS, ctypes.sizeof(PIDS))
    if not 0 < n < len(PIDS):
        raise RuntimeError("incomplete process list")
    return set(PIDS[:n])


def info(pid):
    if LIB.proc_pidinfo(pid, 3, 0, BUF, len(BUF)) != 136:
        return None
    status, _, _, parent = struct.unpack_from("IIII", BUF, 4)
    seconds, micros = struct.unpack_from("QQ", BUF, 120)
    return status, parent, seconds * 1000 + micros / 1000


def role(pid):
    # Only inspect new Python commands. Never save command lines or environment.
    args = subprocess.run(["/bin/ps", "-ww", "-p", str(pid), "-o", "command="],
                          stdout=subprocess.PIPE, stderr=subprocess.DEVNULL).stdout
    if re.search(rb"/ink-title/(?:[^/ ]+/)?inkd\.py\s*$", args):
        return "inkd"
    match = re.search(rb"/ink-title/(?:[^/ ]+/)?titles\.py (hook|worker|stop|warm)\s*$", args)
    return match[1].decode() if match else None


class Processes:
    def __init__(self):
        self.last = pids()
        self.pending = {}
        self.tracked = {}
        self.parents = {}

    def tick(self, now, emit):
        current = pids()
        for pid in current - self.last:
            self.pending[pid] = now
        self.last = current
        for pid, start in list(self.pending.items()):
            if pid not in current or now - start > 250:
                del self.pending[pid]
                continue
            if LIB.proc_name(pid, BUF, len(BUF)) <= 0:
                continue
            name = BUF.value.lower()
            if not (name.startswith(b'python') or name == b'codex'):
                continue
            meta = info(pid)
            if not meta:
                continue
            _, parent, born = meta
            if name == b'codex':
                if parent not in self.parents:
                    continue
                kind = self.parents[parent] + ".codex"
            else:
                kind = role(pid)
                # A forked child may still look like Python before exec(codex).
                if not kind and parent in self.parents:
                    continue
            del self.pending[pid]
            if kind:
                self.parents[pid] = kind
                self.tracked[pid] = dict(role=kind, pid=pid, ppid=parent, start=born, peak=0)
        total = 0
        for pid, item in list(self.tracked.items()):
            meta = info(pid)
            if not meta or meta[0] == 5 or meta[2] != item["start"]:
                emit("process", **item, end=now)
                del self.tracked[pid]
                self.parents.pop(pid, None)
            elif LIB.proc_pidinfo(pid, 4, 0, BUF, len(BUF)) == 96:
                rss = struct.unpack_from("Q", BUF, 8)[0]
                item["rss"] = rss
                item["peak"] = max(item["peak"], rss)
                total += rss
        return total


def watch(folder, seconds):
    folder.mkdir(exist_ok=True, parents=True, mode=0o700)
    log = (folder / "events.jsonl").open("x", buffering=1)

    def emit(kind, **data):
        print(json.dumps(dict(at=time.time_ns() / 1e6, kind=kind, **data), ensure_ascii=False), file=log)

    processes = Processes()
    prev = {}
    tid = None
    db = None
    last_sql = last_tick = 0
    start = time.monotonic()
    last_error = DATA / "last-error.json"
    while time.monotonic() - start < seconds and not (folder / "finish").exists():
        now = time.time_ns() / 1e6
        total = processes.tick(now, emit)
        if not tid and (folder / "thread").is_file():
            raw = (folder / "thread").read_text().strip()
            if raw:
                tid = str(UUID(raw))
                if (HOME / "sqlite/codex.db").is_file():
                    db = sqlite3.connect((HOME / "sqlite/codex.db").as_uri() + "?mode=ro", uri=True, timeout=0)
                    db.execute("PRAGMA query_only=ON")
                else:
                    emit("catalog_unavailable")
                emit("bound", tid=tid)
        if total or prev.get("total"):
            service = {p["role"]: p.get("rss",0) for p in processes.tracked.values()
                       if p["role"] in ("inkd", "inkd.codex")}
            emit("sample", rss=total, gap=now-last_tick, service=service)
        prev["total"] = total
        last_tick = now
        paths = {"error": last_error}
        if tid:
            paths["state"] = DATA / "threads" / (tid + ".json")
        for key, path in paths.items():
            try:
                modified = path.stat().st_mtime_ns
                if prev.get(key) == modified:
                    continue
                obj = json.loads(path.read_bytes())
                if key == "state":
                    flags = [k for k in ("ticket", "job", "attempted", "issued", "locked", "written",
                                        "pending", "retry_title") if obj.get(k)]
                    emit(key, mtime=modified/1e6, turn=obj.get("turn"), flags=flags, title=obj.get("candidate"))
                elif modified/1e6 >= now - (time.monotonic() - start) * 1000:
                    emit(key, mtime=modified/1e6, cmd=obj.get("cmd"), error=obj.get("type"))
                prev[key] = modified
            except (FileNotFoundError, json.JSONDecodeError):
                pass
        if db and now - last_sql >= 50:
            last_sql = now
            try:
                row = db.execute("SELECT display_title FROM local_thread_catalog "
                                 "WHERE host_id='local' AND thread_id=? AND missing_candidate=0", (tid,)).fetchone()
                if row != prev.get("row", False):
                    emit("catalog", title=row[0] if row else None)
                    prev["row"] = row
            except sqlite3.OperationalError:
                emit("read_busy")
        time.sleep(.008)
    for process in processes.tracked.values():
        emit("resident", **process)
    emit("end", active=len(processes.tracked))
    if db:
        db.close()
    log.close()


if __name__ == '__main__':
    os.umask(0o077)
    watch(Path(sys.argv[1]), float(sys.argv[2]) if len(sys.argv) > 2 else 600)
