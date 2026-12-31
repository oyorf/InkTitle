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
import threading
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]/"plugins/ink-title"))
import titles as m
import inkd
import title_wait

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


class ImageWorld(World):
    """Drive real early -> Engine.request(Stop) -> refine -> verified commit, with a simulated host."""
    config = dict(custom_models=[],is_third_party=False)
    models = [dict(id=m.TERRA_MODEL,name="Terra",supportsImage=True,efforts=["none"],default="none")]

    def turns(self,tid,*args):
        return super().turns(tid)

    def read(self,path):
        if path.suffix==".ending":
            raise FileNotFoundError
        return super().read(path)

    def infer(self,*args,**options):
        if options.get("images"):
            self.visual = True
            return dict(should_update=True,grounded=True,needs_followup=True,topic="置顶聊天记录",scope="对话")
        assert self.visual and self.worker != threading.get_ident()
        self.barrier()
        return dict(should_update=True,topic="置顶历史会话",scope="浏览器")

    def trace(self,root,tid,turn,kind,*args,**kwargs):
        if kind=="refine_error":
            self.errors.append(args)
        if kind=="refine_done":
            self.done.set()

    def run_image(self,seed,image):
        self.reset(seed)
        self.schedule = {}
        self.errors = []
        self.done = threading.Event()
        self.worker = threading.get_ident()
        self.visual = False
        ticket="00000000-0000-4000-8000-000000000003"
        self.state.update(ticket=ticket,cwd="",config_revision=m.naming_revision(RULES))
        event = dict(hook_event_name="UserPromptSubmit",session_id=TID,turn_id=TURN,ticket=ticket,
                     prompt=f"# Files mentioned by the user:\n## picture: {image}\nImage attachment: true\n## My request:\n")
        m.early(event,self,RULES)
        assert self.visual and self.state["provisional"] and len(self.writes)==1
        self.writes.clear()
        self.tick=0
        rng=random.Random(seed)
        action=rng.choice(["edit","edit_revert","newer","both","none"])
        if action!="none":
            for item in (["edit","newer"] if action=="both" else [action]):
                self.schedule.setdefault(rng.randint(1,8),[]).append(item)
        self.engine=inkd.Engine()
        self.engine.connection=lambda rules:self
        stop=dict(hook_event_name="Stop",session_id=TID,turn_id=TURN,
                  last_assistant_message="查明这是浏览器的置顶历史会话列表。")
        assert self.engine.request("stop",stop)=={}
        assert self.done.wait(2), "deadlock"
        for task in self.engine.tasks.copy().values():
            assert task[0].wait(2)
        assert not self.errors,self.errors
        if action=="none":
            assert len(self.writes)==1 and not self.state.get("provisional")
        else:
            assert not self.writes and (self.edited or self.superseded)
            if self.edited:
                assert self.name==self.events[-1]["thread_name"]
                if not self.superseded:
                    assert self.state.get("locked")
        return action


class FirstCaptionWorld(ImageWorld):
    """Virtual time is advanced only at the actual T0 hold and Stop boundaries."""
    rules = dict(RULES,template="{icon} {scope}｜{topic}")
    title = "🔑 登录页｜验证码按钮"
    stamp = "2026-12-30T12:00:03.500Z"

    def oldest_turn(self,tid):
        return dict(id=TURN,startedAt=1798632000)

    def infer(self,*args,**options):
        self.calls+=1
        assert options.get("images") and self.calls==1
        self.clock=1.5
        return dict(should_update=True,grounded=True,needs_followup=False,
                    icon="🔑",scope="登录页",topic="验证码按钮")

    def call(self,method,**params):
        assert self.clock>=3.5 and not self.edited and params["name"]==self.title
        super().call(method,**params)
        self.events[-1]["id"]=TID

    def receive(self,paths,wake,ready,interval):
        assert self.clock==1.5 and not self.writes and not ready()
        self.clock=3.5
        self.edited=self.action=="manual"
        self.name="手动保留" if self.edited else "桌面初名"
        self.events.append(dict(id=TID,thread_name=self.name,updated_at=self.stamp))
        if self.action=="delayed_log":
            assert not ready() and self.state["locked"]
        self.proven=not self.edited
        if self.edited:
            assert not ready() and self.state["locked"]
            self.clock=6.0
            wake.set()
            ready()
            raise AssertionError("manual edit must revoke the worker")
        assert ready()

    def trace(self,root,tid,turn,kind,*args,**kwargs):
        assert kind not in ("progress","refine_error","error")
        assert kind!="phase", "a finished T0 must never trigger T1"
        if kind=="request":
            self.requests+=1

    def run_caption(self,seed,image):
        self.reset(seed)
        self.action=random.Random(seed).choice(("system","delayed_log","manual"))
        self.calls=self.requests=0
        self.schedule={}
        self.name=None
        self.proven=False
        self.clock=0
        ticket="00000000-0000-4000-8000-000000000003"
        self.state=dict(ticket=ticket,turn=TURN,candidate=None,track="early",pending="new",
                        cwd="",attachment_pending=True,config_revision=m.naming_revision(self.rules))
        event=dict(hook_event_name="UserPromptSubmit",session_id=TID,turn_id=TURN,ticket=ticket,
                   _ending=threading.Event(),_classified=threading.Event(),
                   prompt=f"# Files mentioned by the user:\n## picture: {image}\n## My request:\n修改验证码按钮")
        m.early(event,self,self.rules)
        self.clock=6.0
        engine=inkd.Engine()
        engine.connection=lambda rules:self
        engine.request("stop",dict(hook_event_name="Stop",session_id=TID,turn_id=TURN,
                                   last_assistant_message="操作完成"))
        observed=self.thread(TID)["name"]
        assert self.calls==self.requests==1
        if self.edited:
            assert self.state["locked"] and not self.writes and observed=="手动保留"
        else:
            assert self.state["written"] and self.writes==[self.title] and observed==self.title
        return self.action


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
        image=home/"image.png"
        image.write_bytes(b"simulated input")
        w=ImageWorld()
        races=Counter()
        with patch.multiple(m, HOME=home, DATA=home, CONFIG=home/"rules.json", read=w.read, save=w.save,
                            rules=lambda:RULES,session_state=lambda tid:dict(w.state)), \
             patch.object(m.title_index.snapshot,"events",w.index), \
             patch.multiple(m.journal,record=lambda *args:None,trace=w.trace,owns=lambda *args:True):
            for seed in range(10000):
                try:
                    races[w.run_image(seed,image)] += 1
                except Exception:
                    print("Image seed",seed,w.schedule,w.tick,w.state,file=sys.stderr)
                    raise
        w=FirstCaptionWorld()
        captions=Counter()
        with patch.multiple(m, HOME=home, DATA=home, CONFIG=home/"rules.json", read=w.read, save=w.save,
                            file_version=lambda path:len(w.events) if path.name=="session_index.jsonl" else None,
                            desktop_generated=lambda tid,stamp,creator=None:w.proven and tid==TID,
                            rules=lambda:w.rules,session_state=lambda tid:dict(w.state)), \
             patch.object(m.title_index.snapshot,"events",w.index), \
             patch.object(title_wait,"until_changed",w.receive), \
             patch.multiple(m.journal,record=lambda *args:None,trace=w.trace,owns=lambda *args:True):
            for seed in range(10000):
                captions[w.run_caption(seed,image)]+=1
    print(json.dumps(dict(seeds=10000,seconds=round(time.monotonic()-start,3),results=counts,
                          image_refinement=races,first_caption=captions)))


if __name__=="__main__":
    main()
