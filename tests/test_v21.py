"""V2.1 contracts. No real account, named pipe or network requests."""
from collections import Counter
import json
import os
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import threading
import unittest
from unittest.mock import Mock, patch
from uuid import uuid4

PLUGIN = Path(__file__).resolve().parents[1]/"plugins/ink-title"
sys.path.insert(0,str(PLUGIN))
import titles as m
import engine_core
import fast_stop
import inkd
import ipc
import journal
import transport


class Pool(unittest.TestCase):
    def setUp(self):
        self.server = transport.SharedServer()
        self.created = []
        self.closed = []
        self.server.notify_request = lambda op,**kw:self.closed.append((op,kw["threadId"]))
        def allocate(key, instructions):
            slot = transport.WarmNamerSlot(str(uuid4()),key)
            self.created.append(slot)
            return slot
        self.server._new_slot = allocate
        self.server._refill = Mock()
        self.key = ("model","low","rules")

    def check_out(self, target="one"):
        return self.server._checkout(target,self.key,"fixed")

    def complete(self, target="one", ok=True):
        slot,token,kind = self.check_out(target)
        slot.uses += 1
        self.server._release(target,slot,token,ok)
        return slot.tid,kind

    def test_spare_never_receives_two_chats(self):
        self.server.spare = self.server._new_slot(self.key,"fixed")
        a,kind = self.complete("first")
        self.assertEqual(kind,"spare")
        b,kind = self.complete("other")
        self.assertNotEqual(a,b)
        self.assertEqual(self.complete("first"),(a,"reuse"))
        self.assertEqual(self.complete("other"),(b,"reuse"))

    def test_refresh_at_six_turns_and_ttl(self):
        tids=[self.complete()[0] for _ in range(6)]
        self.assertEqual(len(set(tids)),1)
        self.assertEqual(self.closed,[("thread/unsubscribe",tids[0])])
        tid,_=self.complete()
        self.assertNotEqual(tid,tids[0])
        self.server.warm_threads["one"].created -= 301
        self.server.expire()
        self.assertEqual(self.closed[-1],("thread/unsubscribe",tid))

    def test_cap_lru_and_invalidate_profile(self):
        ids=[self.complete(str(i))[0] for i in range(4)]
        self.complete("0")
        self.complete("4")
        self.assertEqual(list(self.server.warm_threads),["2","3","0","4"])
        self.assertEqual(self.closed,[("thread/unsubscribe",ids[1])])
        self.key=("model","high","other-rules")
        self.assertNotIn(self.complete("2")[0],ids)
        self.assertEqual(len(self.server.warm_threads),1)

    def test_superseded_lease_cannot_overwrite_newer_slot(self):
        old,token,_=self.check_out()
        latest,_=self.complete()
        self.server._release("one",old,token,True)
        self.assertEqual(self.complete()[0],latest)
        self.assertIn(("thread/unsubscribe",old.tid),self.closed)
        self.complete(ok=False)
        self.assertNotEqual(self.complete()[0],latest)

    def test_cancellation_and_malformed_response_drop_slot(self):
        def send(method,**kw):
            self.assertEqual(method,"turn/start")
            tid=kw["threadId"]
            self.server.streams[tid].put(dict(method="turn/completed",
                                              params=dict(threadId=tid,turn=dict(id="u",status="completed"))))
            return {"turn":{"id":"u"}}
        self.server.call=send
        for checks,exc in [([None,None,m.Superseded],m.Superseded),([None,None,None],ValueError)]:
            with patch.object(journal,"trace"), self.assertRaises(exc):
                self.server.infer("m","none","base","{}",{},1,Mock(side_effect=checks),
                                  target_tid="one",rules_key="k")
            self.assertFalse(self.server.warm_threads)
            self.assertFalse(self.server.streams)
        self.assertEqual(Counter(e[0] for e in self.closed),{"turn/interrupt":1,"thread/unsubscribe":2})

    def test_static_rules_do_not_travel_in_each_snapshot(self):
        self.server.infer = Mock(return_value=dict(should_update=True,topic="Test"))
        d = dict(latestUserMessage="Test")
        m.generate_turn_fields(m.rules({}),d,server=self.server,model="m",effort="low",
                               target_tid="only-this-chat")
        args=self.server.infer.call_args
        self.assertIn("latest snapshot of this same chat",args.args[2])
        self.assertIn("guardrails",args.args[2])
        self.assertEqual(json.loads(args.args[3]),{"turn":d})
        self.assertEqual(args.kwargs["target_tid"],"only-this-chat")


class Service(unittest.TestCase):
    def setUp(self):
        tmp=TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root=Path(tmp.name)
        data=root/"ink-title"
        data.mkdir()
        ctx=patch.multiple(m, HOME=root,DATA=data,CONFIG=data/"rules.json",LEGACY_DATA=root/"legacy",
                           _service=True,_cached_rules=None,session_states={},_proofs={})
        ctx.start()
        self.addCleanup(ctx.stop)
        journal.start(data)
        self.addCleanup(journal.shutdown)
        self.tid,self.turn=str(uuid4()),str(uuid4())
        self.event=dict(session_id=self.tid,turn_id=self.turn,hook_event_name="UserPromptSubmit",
                        prompt="把倒计时改成 60 秒",cwd="/fixture")
        self.engine=inkd.Engine()
        self.engine.warm=Mock()
        self.path=m.state_path(self.tid)
        self.name="登录页｜验证码倒计时刷新归零"
        self.index=root/"session_index.jsonl"
        row=dict(id=self.tid,thread_name=self.name,updated_at="initial")
        self.index.write_text(m.dump(row)+"\n")
        m.save(self.path,dict(candidate=self.name,turn=str(uuid4()),issued=True,written=True,
                              name_revision=m.name_revision([row])))

    def test_single_dynamic_context(self):
        self.assertIs(m,engine_core)
        self.assertEqual(m.CONFIG,m.DATA/"rules.json")
        self.assertIs(m.main.__globals__["core"],m)
        self.assertLessEqual(len((PLUGIN/"titles.py").read_text().splitlines()),85)
        self.assertLessEqual(len((PLUGIN/"fast_stop.py").read_text().splitlines()),40)

    def test_rules_invalidation_and_external_state(self):
        r=m.rules()
        self.assertIs(r,m.rules())
        with self.assertRaises(TypeError):
            r["enabled"]=False
        m.save(m.CONFIG,dict(enabled=False))
        self.assertFalse(m.rules()["enabled"])
        self.assertTrue(m.session_state(self.tid)["issued"])
        tmp=self.path.with_suffix(".tmp")
        tmp.write_text('{"locked": true}')
        tmp.replace(self.path)
        self.assertEqual(m.session_state(self.tid),dict(locked=True))

    def test_zero_rpc_keep_and_no_new_sqlite_connection(self):
        with patch.object(journal,"_open",side_effect=AssertionError), \
             patch.object(self.engine,"connection",side_effect=AssertionError), \
             patch.object(self.engine,"launch",side_effect=AssertionError):
            self.assertEqual(self.engine.request("hook",self.event),{})
            self.assertEqual(self.engine.request("stop",dict(self.event,hook_event_name="Stop")), {})
        self.assertEqual(m.read(self.path)["reason"],"continuation")
        journal.shutdown()
        self.assertTrue(any(e["event"]=="hook" for e in journal.diagnostics(m.DATA,self.turn)))

    def test_changed_revision_requires_claim_without_sync_rpc(self):
        with self.index.open("a") as f:
            print(m.dump(dict(id=self.tid,thread_name=self.name,updated_at="external")),file=f)
        with patch.object(self.engine,"connection",side_effect=AssertionError), \
             patch.object(self.engine,"launch") as launch:
            self.engine.request("hook",self.event)
        launch.assert_called_once()
        self.assertTrue(m.read(self.path)["ticket"])

    def test_connection_boot_does_not_block_known_chat(self):
        start,release=threading.Event(),threading.Event()
        def delayed():
            start.set()
            release.wait(2)
        self.engine.ensure_warm_connection=delayed
        del self.engine.warm
        try:
            with patch.object(self.engine,"launch") as launch:
                self.engine.request("hook",dict(self.event,prompt="新问题，怎么制作蛋糕？"))
            self.assertTrue(start.wait(.5))
            self.assertTrue(self.engine.warming.is_alive())
            launch.assert_called_once()
        finally:
            release.set()
            self.engine.warming.join(1)

    def test_no_stale_worker_lock_after_success(self):
        with patch.object(m,"thread_lock",side_effect=AssertionError):
            m.release_ticket(self.tid,str(uuid4()))

    def test_cold_stop_matches_only_its_ticket(self):
        ticket=str(uuid4())
        m.save(m.CONFIG,{"wait_for_title":False})
        m.save(self.path,dict(turn=self.turn,track="early",ticket=ticket))
        event=dict(self.event,hook_event_name="Stop")
        fast_stop.signal(str(m.DATA),json.dumps(dict(event,turn_id=str(uuid4()))))
        self.assertFalse(m.ending_path(ticket).exists())
        fast_stop.signal(str(m.DATA),json.dumps(event))
        self.assertIsNone(m.read(m.ending_path(ticket)))

    def test_origin_proof_cache_only_caches_success(self):
        with patch.object(m,"_verify_desktop",side_effect=[False,True]) as probe:
            self.assertFalse(m.desktop_generated(self.tid,"stamp"))
            self.assertTrue(m.desktop_generated(self.tid,"stamp"))
            self.assertTrue(m.desktop_generated(self.tid,"stamp"))
            self.assertEqual(probe.call_count,2)

    def test_nonce_is_single_use(self):
        import time
        key=os.urandom(32)
        nonce=int(time.time()).to_bytes(8,"big")+os.urandom(24)
        tag=ipc.mac(key,nonce+b"H{}")
        ipc.verify_nonce(key,nonce,tag,b"H",b"{}")
        with self.assertRaises(ConnectionError):
            ipc.verify_nonce(key,nonce,tag,b"H",b"{}")
        with self.assertRaises(ConnectionError):
            ipc.verify_nonce(key,nonce,tag,b"S",b"{}")

    def test_follow_cold_start_preserves_managed_name(self):
        m.save(m.CONFIG,dict(naming_mode="follow"))
        with patch.object(self.engine,"connection",side_effect=AssertionError):
            out=self.engine.request("hook",dict(self.event,prompt="换个问题，什么是 Redis？"))
        self.assertIn(self.name,out["hookSpecificOutput"]["additionalContext"])
        self.assertEqual(m.read(self.path)["track"],"inline")

    def test_late_evidence_does_not_block_inference(self):
        from test_titles import Mock as Desktop, EARLY_TURN, DEFAULT_STAMP, START
        from title_fixture import desktop_pair
        host=Desktop()
        host.turn=EARLY_TURN
        host.history=[dict(id=EARLY_TURN,startedAt=START)]
        rules=m.rules()
        event=host.event(prompt="登录异常")
        m.hook(event,host,rules)
        event["ticket"]=m.read(m.state_path(host.tid))["ticket"]
        def generate(*args,**kw):
            host.t["name"]="临时标题"
            self.index.write_text(m.dump(dict(id=host.tid,thread_name="临时标题",updated_at=DEFAULT_STAMP))+"\n")
            with patch.object(m.time,"sleep",side_effect=AssertionError), \
                 patch.object(m,"desktop_generated",side_effect=AssertionError):
                kw["check"]()
            desktop_pair(m.DESKTOP_LOGS,host.tid,DEFAULT_STAMP)
            return dict(scope="登录",topic="验证码异常",should_update=True)
        with patch.object(m,"DESKTOP_LOGS",m.HOME/"logs"),patch.object(m,"OTHER_DESKTOP_LOGS",[]), \
             patch.object(m,"catalog",return_value=[dict(id="test",name="test",efforts=["low"],default="low")]), \
             patch.object(m,"read_codex_config",return_value=dict(is_third_party=False,custom_models=[])), \
             patch.object(m,"generate_turn_fields",side_effect=generate):
            self.assertTrue(m.early(event,host,rules)["ready"])
