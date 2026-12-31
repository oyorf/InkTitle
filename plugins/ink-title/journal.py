"""Local WAL journal. Only undo history contains title text, never prompts or replies."""
from contextlib import contextmanager
import queue
# No Python datetime adapters are needed by this integer/text-only schema.
try:
    import _sqlite3 as sqlite3
except ImportError:
    import sqlite3
import threading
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


_persistent = None


def _open(root, *, shared=False):
    root.mkdir(mode=0o700, parents=True, exist_ok=True)
    path = root / "state.sqlite3"
    conn = sqlite3.connect(str(path), timeout=.5, check_same_thread=not shared)
    try:
        if not conn.execute("PRAGMA user_version").fetchone()[0]:
            path.chmod(0o600)
            conn.execute("PRAGMA journal_mode=WAL")
            conn.executescript(SCHEMA)
            conn.execute("PRAGMA user_version=1")
        conn.execute("PRAGMA synchronous=NORMAL")
        conn.row_factory = sqlite3.Row
        return conn
    except BaseException:
        conn.close()
        raise


class Writer:
    def __init__(self, root):
        self.root = root
        self.lock = threading.Lock()
        self.conn = _open(root, shared=True)
        self.pending = queue.Queue()
        self.thread = threading.Thread(target=self.flush_loop,daemon=True)
        self.thread.start()

    def flush_loop(self):
        while True:
            item = self.pending.get()
            if item is None:
                return
            batch = [item]
            time.sleep(.01)
            while len(batch)<64:
                try:
                    item = self.pending.get_nowait()
                except queue.Empty:
                    break
                if item is None:
                    self.pending.put(None)
                    break
                batch.append(item)
            try:
                with self.lock, self.conn:
                    for params in batch:
                        _event(self.conn, *params)
            except sqlite3.Error:
                pass  # Telemetry must not replay a generation or title write.

    def close(self):
        self.pending.put(None)
        self.thread.join()
        with self.lock:
            with self.conn:
                self.conn.execute("DELETE FROM events WHERE id <= (SELECT max(id)-200 FROM events)")
            self.conn.close()


def start(root):
    global _persistent
    if _persistent is not None:
        raise RuntimeError("journal already started")
    _persistent = Writer(root)


def shutdown():
    global _persistent
    writer, _persistent = _persistent, None
    if writer:
        writer.close()


@contextmanager
def db(root):
    writer = _persistent
    if writer and writer.root == root:
        with writer.lock, writer.conn:
            yield writer.conn
    else:
        conn = _open(root)
        try:
            with conn:
                yield conn
        finally:
            conn.close()


def stage(state):
    if state.get("provisional"):
        return "PROVISIONAL"
    if state.get("awaiting_answer"):
        return "AWAITING_ANSWER"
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


def _event(conn, tid, turn, kind, detail="", ms=None, stamp=None, keep_revision=None):
    if keep_revision is not None:
        # A no-op changes neither the owner nor the title. Never advance
        # an old notification over a newer ticket, manual edit or revision.
        conn.execute("""UPDATE sessions SET turn=?,updated=?,generation=generation+1
                        WHERE tid=? AND stage='MANAGED' AND ticket IS NULL
                        AND revision=? AND updated<=?""",(turn,stamp,tid,keep_revision,stamp))
    row = conn.execute("INSERT INTO events(ts,tid,turn,event,detail,ms) VALUES(?,?,?,?,?,?)",
                       (stamp or now(), tid, turn, kind, detail, ms))
    if row.lastrowid % 64 == 0:
        conn.execute("DELETE FROM events WHERE id<=?", (row.lastrowid-200,))


def trace(root, tid, turn, kind, detail="", ms=None):
    writer = _persistent
    if writer and writer.root == root:
        writer.pending.put((tid,turn,kind,detail,ms,now()))
        return
    try:
        with db(root) as conn:
            _event(conn, tid, turn, kind, detail, ms)
    except (OSError, sqlite3.Error):
        pass


def transition(root, tid, state):
    """Called under thread_lock, alongside the backward-compatible JSON snapshot."""
    writer = _persistent
    name = stage(state)
    if (writer and writer.root==root and name=="MANAGED" and state.get("name_revision")
            and state.get("reason") in ("continuation","first")):
        writer.pending.put((tid,state["turn"],name,state["reason"],None,now(),state["name_revision"]))
        return
    with db(root) as conn:
        conn.execute("""INSERT INTO sessions(tid,turn,stage,ticket,revision,updated) VALUES(?,?,?,?,?,?)
            ON CONFLICT(tid) DO UPDATE SET turn=excluded.turn,stage=excluded.stage,ticket=excluded.ticket,
            revision=excluded.revision,updated=excluded.updated,generation=generation+1""",
            (tid, state.get("turn"), name, state.get("ticket"), state.get("name_revision"), now()))
        if _persistent is None:
            _event(conn, tid, state.get("turn"), name, state.get("reason",""))
    if _persistent is not None:
        trace(root,tid,state.get("turn"),name,state.get("reason",""))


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
