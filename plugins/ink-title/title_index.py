"""Append-aware snapshot of Codex's name index, confined to this process."""
from collections import defaultdict
import json
import threading


class Index:
    def __init__(self):
        self.lock = threading.Lock()
        self.reset()

    def reset(self):
        self.path = self.version = None
        self.rows = defaultdict(list)
        self.offset = 0
        self.anchor = b""
        self.pending = b""
        self.invalid = []
        self.bytes_read = 0

    def _refresh(self, path):
        try:
            st = path.stat()
        except FileNotFoundError:
            self.reset()
            return
        stamp = (st.st_dev, st.st_ino, st.st_size, st.st_mtime_ns, st.st_ctime_ns)
        if self.path == path and self.version == stamp:
            return
        with path.open("rb") as f:
            append = (self.path == path and self.version and self.version[:2] == stamp[:2]
                      and stamp[2] > self.version[2] and self.offset > 0)
            if append:
                f.seek(self.offset - len(self.anchor))
                append = f.read(len(self.anchor)) == self.anchor
            if not append:
                self.reset()
                f.seek(0)
            self.pending = b""
            try:
                while True:
                    raw = f.readline()
                    if not raw:
                        break
                    self.bytes_read += len(raw)
                    if not raw.endswith(b"\n"):
                        # Never advance past an incomplete append or authorize a
                        # write until its complete revision is available.
                        self.pending = raw
                        break
                    if raw.strip():
                        try:
                            record = json.loads(raw)
                            if isinstance(record, dict) and isinstance(record.get("id"), str):
                                self.rows[record["id"]].append(record)
                        except (ValueError, UnicodeError):
                            self.invalid.append(raw)
                    self.offset += len(raw)
                    self.anchor = (self.anchor + raw)[-128:]
                self.path, self.version = path, stamp
            except BaseException:
                self.reset()
                raise

    def events(self, path, tid, *, require_complete=False):
        with self.lock:
            self._refresh(path)
            if require_complete and (self.pending or any(tid.encode() in raw for raw in self.invalid)):
                raise RuntimeError("标题索引尚未写完，稍后重试")
            return [row.copy() for row in self.rows.get(tid, ())]


snapshot = Index()
