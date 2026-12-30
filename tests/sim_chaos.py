"""Deterministic fault injection at the real prepare/write_verified boundaries.

Only the storage and transport are in-memory. The simulation does not prove
atomicity against an external write between the final RPC read and name/set.
"""
from collections import Counter
import json
from pathlib import Path
import random
import sys
import tempfile
import time
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]/"plugins/ink-title"))
import titles as m

TID = '00000000-0000-4000-8000-000000000001'
TURN = '00000000-0000-4000-8000-000000000002'
RULES = m.rules({"naming_mode":"parallel"})


class World:
    def reset(self, seed):
        r = random.Random(seed)
        self.tick = 0
        self.schedule = {}
        self.edited = self.superseded = self.disabled = self.expired = False
        self.half_line = self.fail = False
        self.events = []
        self.name = "old"
        self.state = dict(candidate="old", turn=TURN, track="early", name_revision=m.name_revision([]))
        self.writes = []
        for action in r.sample(("edit","edit_revert","newer","disable","deadline","partial","rpc"),
                               r.randint(0,4)):
            self.schedule.setdefault(r.randint(1,6),[]).append(action)

    def barrier(self):
        self.tick += 1
        for action in self.schedule.get(self.tick,[]):
            if action.startswith("edit"):
                self.edited=True
                self.name="manual"
                self.events.append(dict(thread_name=self.name,updated_at=str(self.tick)))
                if action == "edit_revert":
                    self.name="old"
                    self.events.append(dict(thread_name=self.name,updated_at=str(self.tick)))
            elif action=="newer":
                self.superseded=True
                self.state=dict(turn="newer",candidate=self.name)
            elif action=="disable":
                self.disabled=True
            elif action=="deadline":
                self.expired=True
            elif action=="partial":
                self.half_line=True
            elif action=="rpc":
                self.fail=True

    def turns(self, tid):
        self.barrier()
        return [dict(id="newer" if self.superseded else TURN,status="completed")]

    def thread(self, tid):
        self.barrier()
        return dict(id=tid,name=self.name,originator="Codex Desktop",source="vscode",threadSource="user")

    def read(self, path):
        return dict(self.state)

    def save(self, path, obj):
        self.state = obj

    def index(self, path, tid, *, require_complete=False):
        if require_complete:
            # The second redundant thread/read was removed. Still exercise
            # the fourth injection immediately before the final index check.
            self.barrier()
        if self.half_line and require_complete:
            raise RuntimeError("incomplete")
        return list(self.events)

    def call(self, method, **params):
        assert method=="thread/name/set" and params["threadId"]==TID
        assert not self.writes and not self.edited and not self.superseded
        assert not self.disabled and not self.expired and not self.half_line
        if self.fail:
            raise RuntimeError("simulated RPC failure")
        self.name=params["name"]
        self.writes.append(self.name)
        self.events.append(dict(thread_name=self.name,updated_at="committed"))

    def revoked(self):
        return self.expired or self.disabled or self.superseded

    def run(self,seed):
        self.reset(seed)
        # All injections occur by the last reversible read, including repeated
        # names with a different index revision.
        for slot in (5,6):
            self.schedule.setdefault(4,[]).extend(self.schedule.pop(slot,[]))
        def commit():
            return m.prepare(self,RULES,TID,TURN,"new",expired=self.revoked)
        try:
            committed = commit()["ready"]
        except m.Superseded:
            committed = False
        except RuntimeError:
            assert self.fail or self.half_line or self.edited
            committed = False
        if committed:
            assert self.writes==["new"] and self.state["issued"] and self.state["written"]
            assert not commit()["ready"]
            return "committed"
        assert not self.writes
        if self.edited:
            assert self.name==self.events[-1]["thread_name"]
        assert any((self.edited,self.superseded,self.disabled,self.expired,self.half_line,self.fail))
        if self.state.get("retry_title"):
            assert not self.edited and self.name=="old"
            return "retry"
        return "protected_or_cancelled"


def main():
    w=World()
    counts=Counter()
    start=time.monotonic()
    with tempfile.TemporaryDirectory() as temp:
        home=Path(temp)
        with patch.multiple(m, HOME=home, DATA=home, read=w.read, save=w.save,
                            rules=lambda:dict(RULES,enabled=not w.disabled)), \
             patch.object(m.title_index.snapshot,"events",w.index), \
             patch.object(m.journal,"record",lambda *args, **kwargs:None):
            path=m.state_path(TID)
            path.parent.mkdir()
            path.touch()
            for seed in range(10000):
                try:
                    counts[w.run(seed)] += 1
                except Exception:
                    print("Failed seed",seed,w.schedule,file=sys.stderr)
                    raise
    print(json.dumps(dict(seeds=10000,seconds=round(time.monotonic()-start,3),results=counts)))


if __name__=="__main__":
    main()
