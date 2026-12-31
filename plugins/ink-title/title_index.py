"""Bounded incremental index views. Do not retain titles of unrelated chats."""
from collections import OrderedDict
import json
import threading


class View:
    def __init__(self):
        self.version = None
        self.rows = []
        self.offset = 0
        self.anchor = b""
        self.pending = self.invalid = False

    def refresh(self, path, tid, stamp):
        if self.version == stamp:
            return 0
        consumed = 0
        needle = tid.encode()
        with path.open("rb") as f:
            append = (self.version and self.version[:2] == stamp[:2]
                      and stamp[2] > self.version[2] and self.offset > 0)
            if append:
                f.seek(self.offset-len(self.anchor))
                append = f.read(len(self.anchor)) == self.anchor
            if not append:
                self.__init__()
                f.seek(0)
            self.pending = False
            for raw in f:
                consumed += len(raw)
                if not raw.endswith(b"\n"):
                    self.pending = True
                    break  # Re-read this record after its next append.
                if needle in raw:
                    try:
                        record = json.loads(raw)
                        if isinstance(record,dict) and record.get("id")==tid:
                            self.rows.append(record)
                    except (ValueError,UnicodeError):
                        self.invalid = True
                self.offset += len(raw)
                self.anchor = (self.anchor+raw)[-128:]
            self.version = stamp
        return consumed


class Index:
    def __init__(self):
        self.lock = threading.Lock()
        self.reset()

    def reset(self):
        self.views = OrderedDict()
        self.bytes_read = 0

    def events(self, path, tid, *, require_complete=False):
        with self.lock:
            try:
                st = path.stat()
            except FileNotFoundError:
                self.reset()
                return []
            key = (path,tid)
            stamp = (st.st_dev,st.st_ino,st.st_size,st.st_mtime_ns,st.st_ctime_ns)
            # Remove while reading so failed reads cannot publish half a view.
            view = self.views.pop(key,None) or View()
            self.bytes_read += view.refresh(path,tid,stamp)
            self.views[key] = view
            if len(self.views)>64:
                self.views.popitem(last=False)
            if require_complete and (view.pending or view.invalid):
                raise RuntimeError("标题索引尚未写完，稍后重试")
            return [row.copy() for row in view.rows]


snapshot = Index()
