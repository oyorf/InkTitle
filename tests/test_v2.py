"""V2 regressions use disposable local data, including deliberately stale writes."""
from pathlib import Path
import socket
import sys
import tempfile
import unittest
from unittest.mock import patch
from uuid import uuid4

sys.path.insert(0, str(Path(__file__).resolve().parents[1]/"plugins/ink-title"))
import ipc
import journal
import panel
import signals
import title_index
import titles as m
from test_sidebar import Desktop


class V2(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        data = root/"ink-title"
        data.mkdir()
        ctx = patch.multiple(m, HOME=root, DATA=data, CONFIG=data/"rules.json", LEGACY_DATA=root/"old")
        ctx.start()
        self.addCleanup(ctx.stop)
        self.host = Desktop()
        self.tid = str(uuid4())
        self.host.rows[self.tid] = dict(id=self.tid, originator="Codex Desktop", source="vscode",
                                         threadSource="user",turn=str(uuid4()),turnStatus="completed")
        self.host.call("thread/name/set",threadId=self.tid,name="原名")

    def write(self):
        result = m.apply_batch(self.host,[{"id":self.tid,"expected":"原名","title":"登录｜修复验证码"}])
        self.assertTrue(result["results"][0]["ok"])
        return journal.recent(m.DATA)[0]["id"]

    def test_undo_is_conditional_and_once(self):
        key = self.write()
        with patch.object(m,"Server") as s:
            s.return_value.__enter__.return_value=self.host
            history=panel.invoke("ink_panel_history",dict(query="验证码"))["structuredContent"]["items"]
            self.assertEqual(history[0]["historyId"],key)
            self.assertTrue(history[0]["canUndo"])
            result=panel.invoke("ink_panel_undo",dict(ids=[key]))["structuredContent"]
            self.assertTrue(result["results"][0]["ok"])
            self.assertEqual(self.host.thread(self.tid)["name"], "原名")
            self.assertFalse(m.undo_history(self.host,[key])["results"][0]["ok"])

    def test_manual_edit_and_revert_still_blocks_undo(self):
        key=self.write()
        for name in ("My handwriting","登录｜修复验证码"):
            self.host.call("thread/name/set",threadId=self.tid,name=name)
        self.assertFalse(m.undo_history(self.host,[key])["results"][0]["ok"])
        self.assertEqual(len(self.host.writes),4)

    def test_skip_only_proven_managed_title(self):
        self.write()
        turn=str(uuid4())
        r=m.rules(dict(template="{scope}｜{topic}"))
        jobs=[]
        event=dict(hook_event_name="UserPromptSubmit",turn_id=turn,session_id=self.tid,cwd="/lab",prompt="明白，谢谢！")
        m.hook(event,self.host,r,launch=jobs.append)
        self.assertFalse(jobs)
        self.assertEqual(m.read(m.state_path(self.tid))["turn"],turn)
        m.hook(dict(event,prompt="3+5？"),self.host,r,launch=jobs.append)
        self.assertEqual(len(jobs),1)
        self.host.call("thread/name/set",threadId=self.tid,name="My edit")
        m.hook(dict(event,turn_id=str(uuid4())),self.host,r,launch=jobs.append)
        self.assertTrue(m.read(m.state_path(self.tid))["locked"])
        self.assertEqual(len(jobs),1)

    def test_never_hide_new_tasks(self):
        for prompt in ("OK，接下来修一下付款错误", "还是失败", "继续？", "接着看 DNS", "谢谢，怎么部署",
                       "多少钱", "好的，但我想换个话题", "fix", "你好", "2+3", "解释下 TCP", "好的\n报错"):
            self.assertFalse(signals.continuation(prompt),prompt)
        for prompt in ("好的", "OK!", "继续", "再简单一点", "Make it shorter.", "换一个更通俗的说法"):
            self.assertTrue(signals.continuation(prompt),prompt)

    def test_title_index_append_truncate_rotate(self):
        index=title_index.Index()
        path=m.HOME/"session_index.jsonl"
        tid=self.tid
        row=lambda title:m.dump(dict(id=tid,thread_name=title,updated_at="t"))+"\n"
        path.write_text(row("a")*100)
        self.assertEqual(len(index.events(path,tid)),100)
        before=index.bytes_read
        with path.open("a") as f:
            f.write(row("b")[:-3])
        self.assertEqual(len(index.events(path,tid)),100)
        with self.assertRaises(RuntimeError):
            index.events(path,tid, require_complete=True)
        with path.open("a") as f:
            f.write(row("b")[-3:])
        self.assertEqual(index.events(path,tid)[-1]["thread_name"],"b")
        self.assertLess(index.bytes_read-before,300)
        path.write_text(row("c"))
        self.assertEqual(len(index.events(path,tid)),1)
        other=path.with_suffix(".new")
        other.write_text(row("d"))
        other.replace(path)
        self.assertEqual(index.events(path,tid)[0]["thread_name"],"d")

    def test_prompt_tail_keeps_question_without_attachment_list(self):
        msg="# Files mentioned by the user:\n## secret.txt: /private/secret.txt\n## My request:\n" + \
            "Traceback (most recent call last):\n" + '  File "x", in f\n'*80 + "如何修复导出乱码？"
        self.assertEqual(m.request_snippet(msg),"如何修复导出乱码？")
        self.assertEqual(m.request_snippet(msg.split("## My request:")[0]),"")

    def test_stale_ticket_cannot_commit(self):
        turn=str(uuid4())
        journal.transition(m.DATA,self.tid,dict(turn=turn,ticket="a",job="j"))
        self.assertTrue(journal.owns(m.DATA,self.tid,turn,"a"))
        journal.transition(m.DATA,self.tid,dict(turn=turn,ticket="b",job="k"))
        self.assertFalse(journal.owns(m.DATA,self.tid,turn,"a"))
        journal.transition(m.DATA,self.tid,dict(locked=True))
        self.assertFalse(journal.owns(m.DATA,self.tid,turn,"b"))

    def test_diagnostic_ring_is_bounded(self):
        for i in range(203):
            journal.trace(m.DATA,self.tid,"turn","hook",ms=i)
        rows=journal.diagnostics(m.DATA)
        self.assertEqual((len(rows),rows[0]["ms"],rows[-1]["ms"]),(200,202,3))
        self.assertEqual(set(rows[0]),{"ts","event","detail","ms"})

    def test_ipc_rejects_an_unverified_peer(self):
        a,b=socket.socketpair()
        with a,b:
            a.sendall(b"A"*32+b"B"*32)
            with self.assertRaises(ConnectionError):
                ipc.accept(b,b"C"*32)

    def test_history_excludes_other_accounts(self):
        self.write()
        self.host.rows[self.tid]["archived"]=True
        with patch.object(m,"Server") as s:
            s.return_value.__enter__.return_value=self.host
            self.assertEqual(panel.invoke("ink_panel_history",{})["structuredContent"]["items"],[])

    def test_active_turn_cannot_be_undone(self):
        key=self.write()
        self.host.rows[self.tid]["turnStatus"]="inProgress"
        self.assertFalse(m.undo_history(self.host,[key])["results"][0]["ok"])

    def test_abandoned_ticket_does_not_block_resubmission(self):
        self.write()
        event=dict(hook_event_name="UserPromptSubmit", turn_id=str(uuid4()),
                   session_id=self.tid,cwd="/lab",prompt="更换数据库")
        rules=m.rules({})
        jobs=[]
        self.host.service_id="before"
        m.hook(event,self.host,rules,launch=jobs.append)
        first=m.read(m.state_path(self.tid))
        m.save(m.state_path(self.tid),dict(first,job="interrupted"))
        self.host.service_id="after"
        m.hook(event,self.host,rules,launch=jobs.append)
        self.assertEqual(len(jobs),2)
        self.assertNotEqual(jobs[0]["ticket"],jobs[1]["ticket"])
        m.release_ticket(self.tid,jobs[0]["ticket"])
        self.assertEqual(m.read(m.state_path(self.tid))["ticket"],jobs[1]["ticket"])

    def test_multiplexed_requests_never_cross(self):
        from concurrent.futures import ThreadPoolExecutor
        from types import SimpleNamespace
        import queue
        import threading
        import transport
        server=transport.SharedServer()
        frames=queue.Queue()
        server.seq=0
        server.proc=SimpleNamespace(stdout=iter(frames.get,None))
        pending=[]
        def send(obj):
            if obj["method"]=="thread/start":
                frames.put(m.dump(dict(id=obj["id"],result=dict(thread=dict(id=str(obj["id"]))))))
            elif obj["method"]=="turn/start":
                tid=obj["params"]["threadId"]
                pending.append((tid,obj["params"]["input"][0]["text"]))
                frames.put(m.dump(dict(id=obj["id"],result=dict(turn=dict(id=tid)))))
                if len(pending)==2:
                    for target,value in reversed(pending):
                        frames.put(m.dump(dict(method="item/completed",params=dict(
                            threadId=target,turnId=target,item=dict(type="agentMessage",text=m.dump(dict(topic=value)))))))
                        frames.put(m.dump(dict(method="turn/completed",params=dict(
                            threadId=target,turn=dict(id=target,status="completed")))))
        server.send=send
        server.reader=threading.Thread(target=server.pump,daemon=True)
        server.reader.start()
        try:
            with ThreadPoolExecutor(2) as executor:
                results=list(executor.map(lambda prompt:server.infer(
                    "example","low","",prompt,{},1,lambda:None),["A","B"]))
            self.assertEqual(results,[dict(topic="A"),dict(topic="B")])
            self.assertFalse(server.streams)
            self.assertFalse(server.pending)
        finally:
            frames.put(None)
            server.reader.join(timeout=1)

    def test_non_mac_startup_is_bounded(self):
        import threading
        from unittest.mock import Mock
        killed=threading.Event()
        proc=Mock()
        proc.kill.side_effect=killed.set
        for platform in ("win32","linux"):
            killed.clear()
            with patch.object(sys,"platform",platform), self.assertRaises(TimeoutError):
                with m.runtime.startup_timeout(proc,.015):
                    self.assertTrue(killed.wait(1))
