"""Repair only a verified InkTitle write that Desktop has not observed.

The sidebar catalog is a read-only signal. Only the desktop's native title
tool can publish a title to the running window. A panel click creates a short
lived list of exact revisions, never a general-purpose rename permission.
"""
from contextlib import closing, contextmanager
import hashlib
import sqlite3
import time
from uuid import uuid4

import runtime
import titles as m

TTL = 300
BATCH = 20


def _digest(data):
    return hashlib.sha256(m.dump(data).encode()).hexdigest()


def _catalog():
    path = m.HOME / "sqlite" / "codex.db"
    # Never create, migrate or update host-owned tables. Missing/changed
    # schemas are different from a successful check with zero mismatches.
    with closing(sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True, timeout=.3)) as db:
        db.execute("PRAGMA query_only=ON")
        return {tid: (title, seq) for tid, title, seq in db.execute(
            "SELECT thread_id, display_title, observation_sequence FROM local_thread_catalog "
            "WHERE host_id='local' AND missing_candidate=0 AND source_kind='vscode' "
            "AND originator='Codex Desktop'")}


def _kind(state, cached):
    if (not isinstance(state, dict) or not state.get("name_revision") or
            any(state.get(k) for k in ("locked", "ticket", "job"))):
        return
    if state.get("retry_title") and state.get("attempted") and not state.get("issued"):
        if state.get("config_revision") == m.revision() and m.rules()["enabled"]:
            return "retry"
    if (cached and state.get("written") and state.get("issued") and not state.get("pending")
            and state.get("candidate") and state["candidate"] != cached[0]):
        return "stale"


def _current(server, tid, state, kind, cached):
    # Exclude archived chats, other accounts, inactive hosts and child agents.
    page = server.call("thread/list", includedThreadIds=[tid], limit=1, archived=False,
                       sourceKinds=["vscode"], currentAccountOnly=True, useStateDbOnly=True)
    if not any(row["id"] == tid for row in page["data"]):
        return False
    row = server.thread(tid)
    if row.get("id") != tid or row.get("name") != state.get("candidate"):
        return False
    # A previously managed top-level chat may have been created by an
    # assistant. This exception never enrolls it in the automatic hooks.
    if not m.desktop(row, previously_written=kind == "stale"):
        return False
    events = list(m.name_events(tid))
    if m.name_revision(events) != state["name_revision"]:
        return False
    turns = server.turns(tid, limit=1)
    if not turns or turns[0].get("status") != "completed":
        return False
    if kind == "retry":
        return turns[0]["id"] == state.get("turn") and state["retry_title"] != row.get("name")
    return bool(events and events[-1].get("thread_name") == state["candidate"]
                and (len(events) == 1 or any(e.get("thread_name") == cached[0] for e in events[:-1])))


def scan():
    try:
        catalog = _catalog()
    except (sqlite3.Error, OSError):
        catalog = None
    result = {"available": catalog is not None, "stale": [], "retry": []}
    candidates = []
    for path in (m.DATA / "threads").glob("*.json"):
        try:
            tid = m.uid(path.stem)
            state = m.read(path)
            cached = (catalog or {}).get(tid)
            kind = _kind(state, cached)
            if kind:
                candidates.append((tid, state, kind, cached))
        except (ValueError, OSError):
            continue
    if candidates:
        with m.Server() as server:
            for tid, state, kind, cached in candidates:
                if _current(server, tid, state, kind, cached):
                    result[kind].append({"id": tid, "key": _digest([tid, state, cached])})
    return result


def _check(server, item, kind):
    tid = item["id"]
    state = m.read(m.state_path(tid))
    try:
        cached = _catalog().get(tid)
    except (sqlite3.Error, OSError):
        if kind == "stale":
            return
        cached = None
    if (_kind(state, cached) == kind and item["key"] == _digest([tid, state, cached])
            and _current(server, tid, state, kind, cached)
            and (kind != "stale" or _catalog().get(tid) == cached)):
        return state


def _selection(items, kind):
    if not isinstance(items, list) or not 1 <= len(items) <= BATCH:
        raise ValueError("请选择 1 至 20 条异常记录 / Select 1–20 affected chats")
    # Never accept a replacement title, stale ID or new target from the UI.
    return [item for item in scan()[kind] if item in items]


def retry(items):
    """A failed auto-write is separate from a stale sidebar. No inference."""
    selected = _selection(items, "retry")
    saved = 0
    with m.Server() as server:
        for item in selected:
            tid = item["id"]
            try:
                with runtime.file_lock(m.DATA / ".settings.lock"), m.thread_lock(tid):
                    state = _check(server, item, "retry")
                    if state and m.prepare(server, m.rules(), tid, state["turn"], state["retry_title"])["ready"]:
                        saved += 1
            except (OSError, ValueError, RuntimeError, sqlite3.Error):
                continue
    return {"saved": saved}


def _path():
    return m.DATA / "sidebar-sync.json"


@contextmanager
def _locked():
    m.DATA.mkdir(mode=0o700, parents=True, exist_ok=True)
    with runtime.file_lock(m.DATA / ".sidebar-sync.lock"):
        yield


def _load():
    job = m.read(_path()) if _path().exists() else {}
    return job if job.get("expires", 0) > time.time() else {}


def is_sync_message(prompt):
    job = _load()
    return bool(job and "sync_ink_title_sidebar" in prompt and job["requestId"] in prompt)


def _status(job):
    return {k: job[k] for k in ("requestId", "done", "confirmed", "skipped", "unconfirmed")}


def start(items):
    with _locked():
        active = _load()
        if active and not active["done"]:
            raise ValueError("已有补刷请求，请等待结果 / A sync is already in progress")
        selected = _selection(items, "stale")
        if not selected:
            return {"done": True, "confirmed": 0, "skipped": len(items), "unconfirmed": 0}
        job = dict(requestId=str(uuid4()), expires=time.time() + TTL, queue=selected,
                   done=False, confirmed=0, skipped=len(items) - len(selected), unconfirmed=0)
        m.save(_path(), job)
        return _status(job)


def _request(request_id):
    job = _load()
    if not job or job["requestId"] != request_id:
        raise ValueError("补刷请求已失效，请重新检测 / Sync request expired. Check again.")
    return job


def status(request_id):
    return _status(_request(request_id))


def _confirm(server, item):
    """Accept exactly one same-title echo, not a manual edit or a new turn."""
    tid = item["id"]
    with m.thread_lock(tid):
        path = m.state_path(tid)
        state = m.read(path)
        if _digest(state) != item["stateKey"]:
            return False
        title = state["candidate"]
        if server.thread(tid).get("name") != title:
            return False
        events = list(m.name_events(tid))
        if m.name_revision(events) != state["name_revision"]:
            if (not events or events[-1].get("thread_name") != title
                    or m.name_revision(events[:-1]) != state["name_revision"]):
                return False
            m.save(path, dict(state, name_revision=m.name_revision(events)))
        for _ in range(8):
            if _catalog().get(tid, (None,))[0] == title:
                return True
            time.sleep(.1)
        return False


def advance(request_id, completed=None):
    """Only a live user click can authorize one native call at a time."""
    with _locked():
        job = _request(request_id)
        if job["done"]:
            return _status(job)
        active = job.get("active")
        if (active and completed != active["id"]) or (not active and completed is not None):
            raise ValueError("请核对上一条补刷结果 / Acknowledge the previous item exactly once")
        with m.Server() as server:
            if active:
                try:
                    ok = _confirm(server, active)
                except (OSError, ValueError, RuntimeError, sqlite3.Error):
                    ok = False
                job["confirmed" if ok else "unconfirmed"] += 1
                del job["active"]
            while job["queue"]:
                item = job["queue"].pop(0)
                tid = item["id"]
                try:
                    with m.thread_lock(tid):
                        state = _check(server, item, "stale")
                        if state:
                            job["active"] = dict(id=tid, stateKey=_digest(state))
                            m.save(_path(), job)
                            return dict(_status(job), threadId=tid, title=state["candidate"])
                except (OSError, ValueError, RuntimeError, sqlite3.Error):
                    pass
                job["skipped"] += 1
        job["done"] = True
        m.save(_path(), job)
        return _status(job)
