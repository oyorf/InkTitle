"""Local WAL journal. Only undo history contains title text, never prompts or replies."""
from contextlib import contextmanager
import sqlite3
import time
from uuid import uuid4


SCHEMA = """
CREATE TABLE IF NOT EXISTS sessions (
    tid TEXT PRIMARY KEY, turn TEXT, stage TEXT NOT NULL, ticket TEXT, revision TEXT,
    updated INTEGER NOT NULL, generation INTEGER NOT NULL DEFAULT 0);
CREATE TABLE IF NOT EXISTS events (
    id INTEGER PRIMARY KEY, ts INTEGER NOT NULL, tid TEXT, turn TEXT,
    event TEXT NOT NULL, detail TEXT, ms INTEGER);
CREATE INDEX IF NOT EXISTS events_turn ON events(turn);
CREATE TABLE IF NOT EXISTS history (
    id TEXT PRIMARY KEY, ts INTEGER NOT NULL, tid TEXT NOT NULL, batch TEXT, source TEXT,
    previous TEXT, title TEXT NOT NULL, rev_before TEXT NOT NULL, rev_after TEXT NOT NULL,
    undone INTEGER NOT NULL DEFAULT 0);
CREATE INDEX IF NOT EXISTS history_ts ON history(ts);
"""


def now():
    return time.time_ns() // 1000000


@contextmanager
def db(root):
    root.mkdir(mode=0o700, parents=True, exist_ok=True)
    path = root / "state.sqlite3"
    conn = sqlite3.connect(str(path), timeout=.5)
    try:
        if not conn.execute("PRAGMA user_version").fetchone()[0]:
            path.chmod(0o600)
            conn.execute("PRAGMA journal_mode=WAL")
            conn.executescript(SCHEMA)
            conn.execute("PRAGMA user_version=1")
        conn.execute("PRAGMA synchronous=NORMAL")
        conn.row_factory = sqlite3.Row
        with conn:
            yield conn
    finally:
        conn.close()


def stage(state):
    if state.get("locked"):
        return "PROTECTED_EXTERNAL" if state.get("unverified") else "LOCKED_MANUAL"
    if state.get("attempted") or state.get("retry_title"):
        return "RETRY_PENDING"
    if state.get("job"):
        return "GENERATING"
    if state.get("ticket") or state.get("track") == "inline":
        return "QUEUED"
    if state.get("issued"):
        return "MANAGED"
    return "PROTECTED_EXTERNAL" if state.get("candidate") else "IDLE"


def _event(conn, tid, turn, kind, detail="", ms=None):
    conn.execute("INSERT INTO events(ts,tid,turn,event,detail,ms) VALUES(?,?,?,?,?,?)",
                 (now(), tid, turn, kind, detail, ms))
    conn.execute("DELETE FROM events WHERE id <= (SELECT max(id)-200 FROM events)")


def trace(root, tid, turn, kind, detail="", ms=None):
    # Losing telemetry must never cause a duplicate write or a second inference.
    try:
        with db(root) as conn:
            _event(conn, tid, turn, kind, detail, ms)
    except (OSError, sqlite3.Error):
        pass


def transition(root, tid, state):
    """Called under thread_lock, alongside the backward-compatible JSON snapshot."""
    with db(root) as conn:
        name = stage(state)
        conn.execute("""INSERT INTO sessions(tid,turn,stage,ticket,revision,updated) VALUES(?,?,?,?,?,?)
            ON CONFLICT(tid) DO UPDATE SET turn=excluded.turn,stage=excluded.stage,ticket=excluded.ticket,
            revision=excluded.revision,updated=excluded.updated,generation=generation+1""",
            (tid, state.get("turn"), name, state.get("ticket"), state.get("name_revision"), now()))
        _event(conn, tid, state.get("turn"), name, state.get("reason",""))


def owns(root, tid, turn, ticket):
    with db(root) as conn:
        return bool(conn.execute("""SELECT 1 FROM sessions WHERE tid=? AND turn=? AND ticket=?
                                  AND stage='GENERATING'""", (tid,turn,ticket)).fetchone())


def record(root, tid, previous, title, rev_before, rev_after, source, batch=None, undo=None):
    with db(root) as conn:
        if undo:
            conn.execute("UPDATE history SET undone=1 WHERE id=?", (undo,))
        conn.execute("INSERT INTO history VALUES(?,?,?,?,?,?,?,?,?,0)",
                     (str(uuid4()), now(), tid, batch, source, previous, title, rev_before, rev_after))


def recent(root, query=""):
    if not (root/"state.sqlite3").is_file():
        return []
    if not isinstance(query, str) or len(query)>200:
        raise ValueError("Invalid search")
    with db(root) as conn:
        rows = conn.execute("""SELECT id, ts, tid, batch, source, previous, title, undone, rev_after FROM history
            WHERE instr(lower(title),lower(?)) OR instr(lower(coalesce(previous,'')),lower(?))
            ORDER BY ts DESC,rowid DESC LIMIT 100""", (query, query))
        return [dict(row) for row in rows]


def lookup(root, history_id):
    with db(root) as conn:
        row = conn.execute("SELECT * FROM history WHERE id=?", (history_id,)).fetchone()
        if not row or row["undone"] or not row["previous"]:
            raise ValueError("此记录不可撤销 / Cannot undo this change")
        return dict(row)


def diagnostics(root, turn=None):
    if not (root/"state.sqlite3").is_file():
        return []
    with db(root) as conn:
        rows = conn.execute("""SELECT ts,event,detail,ms FROM events
                WHERE ? IS NULL OR turn=? ORDER BY id DESC LIMIT 200""", (turn,turn))
        return [dict(r) for r in rows]
