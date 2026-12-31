"""Offline contracts for the attachment routes. Live quota tests are in bench/multimodal.py."""
import json
import os
from pathlib import Path
import sys
import tempfile
import threading
import time
import unittest
from unittest.mock import Mock, patch
from uuid import uuid4

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"plugins/ink-title"))
from title_fixture import desktop_pair
import attachments as a
import engine_core as m
import inkd
import transport


def envelope(path, text="", kind="mentioned"):
    return f"# Files {kind} by the user:\n## attachment: {path}\n## My request:\n{text}"


class Attachments(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)

    def test_caption_skill_tags(self):
        raw = '<image path="/private/image.png">ignored</image>正文<image path="/x" />'
        raw += '<skill><name>note</name>private instructions</skill>'
        self.assertEqual(m.request_snippet(raw),"正文")
        self.assertEqual(a.parse_submission(raw).skills,["note"])
        self.assertEqual(m.request_snippet(envelope("/private/a","<image path=\"/tmp/a\" >")),"")
        self.assertTrue(a.has_attachments(raw))
        self.assertFalse(a.has_attachments("继续"))

    def test_structured_and_limits(self):
        content = [dict(type="skill",name="design")]
        for n in range(3):
            f = self.root/f"image{n}.png"
            f.write_bytes(b"fixture")
            content.append(dict(type="localImage",path=str(f)))
        p = self.root/"退货率.xlsx"
        p.write_bytes(b"xyz")
        content.append(dict(type="mention",name="退货率",path=str(p)))
        sub = a.parse_submission("",[dict(type="userMessage",content=content)])
        self.assertEqual(sub.images,[c["path"] for c in content[1:3]])
        self.assertEqual(sub.skills,["design"])
        self.assertEqual(sub.opaque_files,[p.name])
        self.assertEqual(a.parse_submission(f'<image path="{f}"/>').images,[str(f)])

    def test_caption_never_disables_visual_input(self):
        p = self.root/"image.png"
        p.write_bytes(b"fixture")
        for caption in ("", "x", "把登录页发送验证码按钮改成 8px 圆角并补齐禁用态", "A"*512):
            self.assertEqual(a.parse_submission(envelope(p,caption)).images,[str(p)])
        with patch.object(os,"lstat",side_effect=AssertionError):
            self.assertTrue(a.has_attachments(envelope(p)))
        self.assertFalse(a.clean_excerpt("A中b 123[REDACTED]",200))
        self.assertEqual(a.clean_excerpt("A中bc",200),"A中bc")

    def test_binary_secret_and_special_files(self):
        file = self.root/"log.txt"
        for content in (b"",b"binary\0",b"password = private",b'{"api_key":"token"}',
                        b"sk-1234567891234567",b"-----BEGIN PRIVATE KEY-----"):
            file.write_bytes(content)
            sub = a.parse_submission(envelope(file))
            self.assertEqual(sub.usable(), bool(content))
            self.assertEqual(sub.opaque_files, [file.name] if content else [])
            self.assertFalse(sub.text_excerpts or sub.pasted_texts)
        file.write_bytes(b"preview")
        link = self.root/"ref.txt"
        link.symlink_to(file)
        with patch.object(os,"open",side_effect=AssertionError):
            for f in (self.root,link,self.root/"missing.txt"):
                self.assertFalse(a.parse_submission(envelope(f)).usable())
            if hasattr(os,"mkfifo"):
                pipe = self.root/"pipe.log"
                os.mkfifo(pipe)
                self.assertFalse(a.parse_submission(envelope(pipe)).usable())

    def test_sparse_file_and_tail(self):
        p = self.root/"package.log"
        with p.open("wb") as f:
            f.write(b"build\n"*400)
            f.seek(50*1024*1024-1024)
            f.write(b" "*1024+b"\nERROR: code signature failed")
        with patch.object(os,"read",wraps=os.read) as read:
            sub = a.parse_submission(envelope(p))
            self.assertEqual([c.args[1] for c in read.call_args_list],[2048,1024])
        excerpt, = sub.text_excerpts
        self.assertIn("signature failed",excerpt["excerpt"])
        self.assertLessEqual(len(excerpt["excerpt"]),200)
        self.assertNotIn(str(self.root),str(excerpt))
        with p.open("ab") as f:
            f.write(b"\napi_key=redact")
        sanitized, = a.parse_submission(envelope(p)).text_excerpts
        self.assertIn("signature failed",sanitized["excerpt"])
        self.assertIn("[REDACTED]",sanitized["excerpt"])
        self.assertNotIn("api_key",sanitized["excerpt"])
        self.assertNotIn("redact",sanitized["excerpt"])

    def test_paste_and_image_size(self):
        p = self.root/".codex"/"attachments"/"paste.txt"
        p.parent.mkdir(parents=True)
        p.write_text("start\n"+"data\n"*5000+"end")
        with patch.object(os,"read",wraps=os.read) as read:
            sub = a.parse_submission(envelope(p))
            self.assertEqual([c.args[1] for c in read.call_args_list],[1800,800])
        self.assertTrue(sub.pasted_texts[0].endswith("end"))
        self.assertLessEqual(len(sub.pasted_texts[0]),320)
        f = self.root/"screenshot.png"
        with f.open("wb") as out:
            out.truncate(20*1024*1024+1)
        self.assertFalse(a.parse_submission(envelope(f)).images)
        self.assertEqual(a.parse_submission(envelope(f)).opaque_files,[f.name])

    def test_alpha_stem_passes_all_wording_to_model(self):
        for name in ("Template渲染性能优化.docx","FilePreview架构设计.pdf","Image压缩算法对比.xlsx",
                     "新建门店选址评估报告.xlsx","截图水印防伪方案.pdf","download (3).pdf","新建工作表.xlsx",
                     "Untitled.docx","α.pdf","123旧.xlsx"):
            with self.subTest(name=name):
                path=self.root/name
                path.write_bytes(b"X")
                sub=a.parse_submission(envelope(path))
                self.assertEqual(sub.opaque_files,[name])
                self.assertTrue(a.has_alpha_stem(sub.opaque_files))
        for name in ("123 (1).pdf","20261230_193300.pdf","-_().xls",f"codex-clipboard-{uuid4()}.pdf"):
            self.assertFalse(a.has_alpha_stem([name]))
        sub=a.parse_submission(envelope(f"//share/folder/codex-clipboard-{uuid4()}-业务.pdf"))
        self.assertEqual(sub.opaque_files,["业务.pdf"])
        self.assertTrue(a.has_alpha_stem(["123.pdf","report.docx"]))

    def test_local_redaction_preserves_context(self):
        text = ('冷链运输\napi_key=fake-secret\npassword=""\npassword="quoted private value"\n'
                '-----BEGIN PRIVATE KEY-----\nPRIVATEBODY\n-----END PRIVATE KEY-----\n'
                '{"access_token":"demo-value","task":"温控优化"}')
        cleaned = a.clean_excerpt(text,320)
        self.assertEqual(cleaned.count("[REDACTED]"),5)
        self.assertIn("冷链运输",cleaned)
        self.assertIn("温控优化",cleaned)
        for token in ("fake-secret","quoted","private","PRIVATEBODY","demo-value"):
            self.assertNotIn(token,cleaned)
        for raw in ('password=""', '{"api_key":"value"}', 'secret=token\npasswd=something'):
            self.assertEqual(a.clean_excerpt(raw,320),"")
        p = self.root/"paste.txt"
        p.write_text("生鲜冷链配送方案\napi_key=private\n"+"运输记录\n"*1600+"\n温控异常")
        excerpt, = a.parse_submission(envelope(p,kind="pasted")).pasted_texts
        self.assertIn("生鲜冷链配送方案",excerpt)
        self.assertIn("温控异常",excerpt)
        self.assertIn("[REDACTED]",excerpt)
        self.assertNotIn("private",excerpt)

    def test_binary_and_secret_only_become_opaque(self):
        for name,data in (("download (3).log",b"abc\0def"), ("123.dat",b"\0binary"),
                          ("已粘贴的文本.txt",b"password=private"), ("签名失败.log",b"secret=private")):
            p = self.root/name
            p.write_bytes(data)
            sub = a.parse_submission(envelope(p,kind="pasted" if name.endswith("txt") else "mentioned"))
            self.assertTrue(sub.usable())
            self.assertEqual(sub.opaque_files,[name])
            self.assertFalse(sub.text_excerpts or sub.pasted_texts)

    def test_safe_conclusion(self):
        self.assertEqual(a.conclusion("有效证据\n```x\nsecret\n```\n/Users/me/a.txt\nC:\\foo\\bar").strip(),"有效证据")

    def test_oneshot_does_not_lease_a_text_slot(self):
        for failure in (False, True):
            s = transport.SharedServer()
            key = ("model","none","rules")
            text = transport.WarmNamerSlot("text",key)
            s.warm_threads["chat"] = text
            s.spare = transport.WarmNamerSlot("unused",key)
            s._refill = Mock()
            s.notify_request = Mock()
            def receive(method, **args):
                self.assertEqual(method,"turn/start")
                self.assertEqual(args["threadId"],"unused")
                self.assertEqual(args["input"][1:], [dict(type="localImage",path=p,detail="low") for p in ("a","b")])
                if failure:
                    raise TimeoutError
                s.streams["unused"].put(dict(method="item/completed",params=dict(turnId="u",
                    item=dict(type="agentMessage",text='{"should_update":true}'))))
                s.streams["unused"].put(dict(method="turn/completed",params=dict(turn=dict(id="u",status="completed"))))
                return dict(turn=dict(id="u"))
            s.call = receive
            with patch.object(m.journal,"trace"):
                def run():
                    return s.infer("model","none","instructions","{}",{},2,lambda:None,
                                   target_tid="chat",rules_key="rules",images=["a","b","c"])
                if failure:
                    self.assertRaises(TimeoutError,run)
                else:
                    self.assertTrue(run()["should_update"])
            s.notify_request.assert_called_once_with("thread/unsubscribe",threadId="unused")
            s._refill.assert_called_once()
            self.assertIs(s.warm_threads["chat"],text)
            self.assertFalse(s.leases)


class Refinement(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        context = patch.multiple(m,HOME=root,DATA=root,CONFIG=root/"rules.json",LEGACY_DATA=root/"old")
        context.start()
        self.addCleanup(context.stop)
        self.r = m.rules()
        self.tid,self.turn = str(uuid4()),str(uuid4())
        self.path = m.state_path(self.tid)
        self.index = root/"session_index.jsonl"
        self.row = dict(id=self.tid,name=None,originator="Codex Desktop",source="vscode",threadSource="user")
        self.items = []
        self.s = Mock(models=[dict(id=m.TERRA_MODEL,name="Terra",supportsImage=True,efforts=["none"],default="none")],
                      config=dict(is_third_party=False,custom_models=[]))
        self.s.turns.return_value = [dict(id=self.turn,status="completed",items=self.items)]
        self.s.thread.side_effect = lambda tid:dict(self.row)
        def rename(method,**kw):
            self.assertEqual(method,"thread/name/set")
            self.row["name"]=kw["name"]
            with self.index.open("a") as f:
                print(m.dump(dict(id=self.tid,thread_name=kw["name"],updated_at=str(uuid4()))),file=f)
        self.s.call.side_effect = rename
        self.s.infer.return_value = dict(should_update=True,topic="优化推理延迟",scope="协作")
        m.save(self.path,dict(turn=self.turn,awaiting_answer=True,awaiting_turn=self.turn,
                              pending="new",track="early",candidate=None,cwd=""))

    def first_image(self):
        logs = self.path.parent/"logs"
        context = patch.multiple(m,DESKTOP_LOGS=logs,OTHER_DESKTOP_LOGS=[])
        context.start()
        self.addCleanup(context.stop)
        self.path.unlink()
        self.s.defer_claim = True
        self.s.service_id = "test-service"
        p = self.path.parent/"screen.png"
        p.write_bytes(b"fixture")
        job = dict(session_id=self.tid,turn_id=self.turn,hook_event_name="UserPromptSubmit",prompt=envelope(p))
        jobs=[]
        m.hook(job,self.s,self.r,launch=jobs.append)
        self.assertEqual(m.read(self.path)["pending"],"new")
        self.assertIsNone(m.read(self.path)["candidate"])
        self.s.infer.return_value = dict(should_update=True,grounded=True,needs_followup=True,scope="聊天",topic="置顶会话列表")
        self.assertTrue(m.early(jobs[0],self.s,self.r)["ready"])
        self.assertEqual(self.s.infer.call_args.kwargs["images"],[str(p)])
        state = m.read(self.path)
        self.assertTrue(state["provisional"])
        self.assertEqual(state["initial_events_len"],1)
        self.assertEqual(state["initial_provisional_rev"],m.name_revision(list(m.name_events(self.tid))))
        return state["candidate"]

    def late_title(self, name="Desktop 默认标题", proof=True):
        stamp="2026-12-30T12:00:00.500Z"
        self.row["name"]=name
        with self.index.open("a") as f:
            print(m.dump(dict(id=self.tid,thread_name=name,updated_at=stamp)),file=f)
        if proof:
            desktop_pair(m.DESKTOP_LOGS,self.tid,stamp)

    def test_first_image_desktop_default_then_upgrade(self):
        initial=self.first_image()
        self.late_title()
        self.s.infer.return_value = dict(should_update=True,topic="置顶历史会话",scope="Antigravity")
        m.refine_turn(self.s,self.r,self.tid,self.turn,"","这是 Antigravity 中的置顶历史会话。")
        self.assertEqual(json.loads(self.s.infer.call_args.args[3])["turn"]["current"],initial)
        state=m.read(self.path)
        self.assertTrue(state["written"])
        self.assertIn("Antigravity",self.row["name"])
        self.assertEqual(state["candidate"],self.row["name"])
        self.assertFalse(state.get("locked") or state.get("initial_provisional_rev"))
        self.assertEqual(len(list(m.name_events(self.tid))),3)

    def test_late_desktop_during_inference_and_keep(self):
        initial=self.first_image()
        def later(*args,**kwargs):
            self.late_title()
            return dict(should_update=False,topic="不必换题")
        self.s.infer.side_effect=later
        m.refine_turn(self.s,self.r,self.tid,self.turn,"","这是置顶会话列表。")
        self.assertEqual(self.row["name"],initial)
        self.assertNotIn("locked",m.read(self.path))

    def test_late_desktop_next_turn_preserves_meaning(self):
        initial=self.first_image()
        self.late_title()
        new=str(uuid4())
        self.s.turns.return_value.insert(0,dict(id=new,status="completed",items=[]))
        jobs=[]
        m.hook(dict(hook_event_name="UserPromptSubmit",session_id=self.tid,turn_id=new,
                    prompt="详细说说"),self.s,self.r,launch=jobs.append)
        self.s.infer.return_value=dict(should_update=False,topic="不变")
        m.early(jobs[0],self.s,self.r)
        self.assertEqual(self.row["name"],initial)
        self.assertEqual(m.read(self.path)["turn"],new)
        self.assertNotIn("locked",m.read(self.path))

    def test_late_default_at_final_verified_read(self):
        self.first_image()
        self.s.infer.return_value = dict(should_update=True,topic="置顶历史会话",scope="Antigravity")
        write = m.write_verified
        def delayed(*args,**kwargs):
            if self.row["name"]!="Desktop 默认标题":
                self.late_title()
            return write(*args,**kwargs)
        with patch.object(m,"write_verified",side_effect=delayed) as guarded:
            m.refine_turn(self.s,self.r,self.tid,self.turn,"","Antigravity 置顶会话")
        self.assertEqual(guarded.call_count,2)
        self.assertIn("Antigravity",self.row["name"])
        self.assertNotIn("locked",m.read(self.path))

    def test_changed_prefix_is_never_adopted(self):
        self.first_image()
        self.late_title()
        events=list(m.name_events(self.tid))
        events[0]["updated_at"]="2026-12-30T12:00:00.100Z"
        self.assertTrue(m.name_changed(m.read(self.path),self.row["name"],events))

    def test_late_manual_is_locked(self):
        self.first_image()
        self.late_title("我的手改",proof=False)
        with self.assertRaises(m.Superseded):
            m.refine_turn(self.s,self.r,self.tid,self.turn,"","具体结论")
        self.assertEqual(m.read(self.path),{"locked":True})
        self.assertEqual(self.row["name"],"我的手改")
        self.s.infer.assert_called_once()

    def test_more_than_one_append_always_locks(self):
        self.first_image()
        self.late_title("手改",proof=False)
        self.late_title()
        with self.assertRaises(m.Superseded):
            m.refine_turn(self.s,self.r,self.tid,self.turn,"","具体结论")
        self.assertTrue(m.read(self.path)["locked"])

    def test_opaque_without_safe_text_waits_for_t1(self):
        p=self.path.parent/"123 (3).log"
        p.write_bytes(b"password=private")
        ticket=str(uuid4())
        m.save(self.path,dict(turn=self.turn,pending="new",track="early",ticket=ticket,
                              cwd="",config_revision=m.naming_revision(self.r)))
        event=dict(session_id=self.tid,turn_id=self.turn,hook_event_name="UserPromptSubmit",
                   ticket=ticket,prompt=envelope(p))
        with patch.object(m.time,"sleep",side_effect=AssertionError):
            m.early(event,self.s,self.r)
        self.assertTrue(m.read(self.path)["awaiting_answer"])
        self.s.infer.assert_not_called()
        m.refine_turn(self.s,self.r,self.tid,self.turn,"","多智能体协作延迟优化")
        self.s.infer.assert_called_once()
        self.assertNotIn("private",self.s.infer.call_args.args[3])
        self.assertTrue(m.read(self.path)["written"])

    def test_stop_without_message_and_manual_edit(self):
        self.items.append(dict(type="agentMessage",phase="final_answer",text="多智能体协作延迟论文"))
        def edit(*args,**kwargs):
            self.assertEqual(json.loads(args[3])["turn"]["assistantConclusion"],"多智能体协作延迟论文")
            self.row["name"]="手改"
            return dict(should_update=True,topic="修改")
        self.s.infer.side_effect=edit
        with self.assertRaises(m.Superseded):
            m.refine_turn(self.s,self.r,self.tid,self.turn,"","")
        self.assertTrue(m.read(self.path)["locked"])
        self.s.call.assert_not_called()

    def test_unsupported_image_or_empty_title_waits(self):
        p = self.path.parent/"test.png"
        p.write_bytes(b"image")
        for support in (False,True):
            self.s.models[0]["supportsImage"]=support
            self.s.infer.return_value=dict(should_update=False,grounded=False,needs_followup=True,topic="")
            ticket=str(uuid4())
            m.save(self.path,dict(turn=self.turn,pending="new",track="early",ticket=ticket,
                                  cwd="",config_revision=m.naming_revision(self.r)))
            event=dict(session_id=self.tid,turn_id=self.turn,hook_event_name="UserPromptSubmit",
                       ticket=ticket,prompt=envelope(p))
            with patch.object(m.time,"sleep",side_effect=AssertionError):
                m.early(event,self.s,self.r)
            self.assertTrue(m.read(self.path)["awaiting_answer"])
            self.assertEqual(self.s.infer.call_count,int(support))
            self.s.call.assert_not_called()

    def test_mixed_inputs_and_declared_finality(self):
        f=self.path.parent/"example.png"
        f.write_bytes(b"png")
        file=self.path.parent/"text.log"
        file.write_bytes(b"\xff\xfe"+"PowerShell export password=private\nSystem update failed".encode("utf-16-le"))
        raw = ("# Files mentioned by the user:\n## image: "+str(f)+
               "\n## report: "+str(file)+"\n## My request:\n"+"xyz "*40)
        ticket=str(uuid4())
        m.save(self.path,dict(turn=self.turn,pending="new",track="early",ticket=ticket,
                              cwd="",config_revision=m.naming_revision(self.r)))
        m.save(m.ending_path(ticket),None)
        self.s.infer.return_value=dict(should_update=True,topic="更新失败",scope="系统",
                                       grounded=True,needs_followup=False)
        m.early(dict(session_id=self.tid,turn_id=self.turn,hook_event_name="UserPromptSubmit",
                     ticket=ticket,prompt=raw),self.s,self.r)
        self.s.infer.assert_called_once()
        snap=json.loads(self.s.infer.call_args.args[3])["turn"]
        self.assertEqual(self.s.infer.call_args.kwargs["images"],[str(f)])
        self.assertEqual(snap["latestUserMessage"],("xyz "*40).strip())
        self.assertIn("[REDACTED]",snap["attachedFileExcerpts"][0]["excerpt"])
        self.assertNotIn("private",str(snap))
        self.assertFalse(m.can_refine(m.read(self.path),self.turn))

    def test_empty_subject_cannot_be_rendered(self):
        f=self.path.parent/"file.pdf"
        f.write_bytes(b"file")
        ticket=str(uuid4())
        m.save(self.path,dict(turn=self.turn,pending="new",track="early",ticket=ticket,
                              cwd="",config_revision=m.naming_revision(self.r)))
        self.s.infer.return_value=dict(should_update=True,grounded=True,needs_followup=False,topic=" ")
        m.early(dict(session_id=self.tid,turn_id=self.turn,hook_event_name="UserPromptSubmit",
                     ticket=ticket,prompt=envelope(f)),self.s,self.r)
        self.assertTrue(m.read(self.path)["awaiting_answer"])
        self.s.call.assert_not_called()

    def test_legacy_defaults_and_boolean_contract(self):
        for k in ("grounded","needs_followup"):
            self.s.infer.return_value={"should_update":True,k:1}
            with self.assertRaises(ValueError):
                m.generate_turn_fields(self.r,{},server=self.s,model=m.TERRA_MODEL,effort="none")
        self.s.infer.return_value=dict(should_update=True,topic="测试")
        result=m.generate_turn_fields(self.r,{},server=self.s,model=m.TERRA_MODEL,effort="none")
        self.assertTrue(result.get("grounded",True))
        self.assertFalse(result.get("needs_followup",False))

    def test_filename_insufficient_is_model_decision(self):
        p=self.path.parent/"download (3).pdf"
        p.write_bytes(b"fixture")
        ticket=str(uuid4())
        m.save(self.path,dict(turn=self.turn,pending="new",track="early",ticket=ticket,
                              cwd="",config_revision=m.naming_revision(self.r)))
        event=dict(session_id=self.tid,turn_id=self.turn,hook_event_name="UserPromptSubmit",
                   ticket=ticket,prompt=envelope(p))
        self.s.infer.return_value=dict(should_update=False,grounded=False,needs_followup=True,topic="ignored")
        m.early(event,self.s,self.r)
        self.s.infer.assert_called_once()
        self.assertEqual(json.loads(self.s.infer.call_args.args[3])["turn"]["opaqueFiles"],[p.name])
        self.assertTrue(m.read(self.path)["awaiting_answer"])
        self.s.call.assert_not_called()

    def preemption(self, fallback=False):
        image=self.path.parent/"picture.png"
        image.write_bytes(b"fixture")
        self.path.unlink()
        engine=inkd.Engine()
        engine.connection=lambda rules:self.s
        engine.warm=lambda:None
        entered,release,final=threading.Event(),threading.Event(),threading.Event()
        response="故障源自域名解析失败"
        if fallback:
            self.items.append(dict(type="agentMessage",phase="final_answer",text=response))
        def infer(*args,**kwargs):
            if kwargs.get("images"):
                entered.set()
                self.assertTrue(release.wait(3))
                return dict(should_update=True,grounded=True,needs_followup=False,topic="过期初名",scope="图片")
            self.assertEqual(json.loads(args[3])["turn"]["assistantConclusion"],response)
            final.set()
            return dict(should_update=True,grounded=True,needs_followup=False,topic="域名解析失败",scope="网络")
        self.s.infer.side_effect=infer
        ev=dict(session_id=self.tid,turn_id=self.turn,hook_event_name="UserPromptSubmit",prompt=envelope(image))
        engine.request("hook",ev)
        try:
            self.assertTrue(entered.wait(2))
            self.assertTrue(m.read(self.path)["attachment_pending"])
            self.assertEqual(engine.request("stop",dict(ev,hook_event_name="Stop",
                              last_assistant_message="" if fallback else response)),{})
            self.assertTrue(final.wait(1), "T1 must not join the slow T0")
            self.assertTrue(m.read(self.path)["written"])
            summaries=[c for c in self.s.turns.call_args_list if c.args[1:]==(1,"summary")]
            self.assertEqual(len(summaries),int(fallback))
            self.assertIn("解析失败",self.row["name"])
        finally:
            release.set()
            for done,*_ in engine.tasks.copy().values():
                self.assertTrue(done.wait(3))
        self.assertEqual(self.s.infer.call_count,2)
        self.s.call.assert_called_once()
        self.assertTrue(m.read(self.path)["written"])
        self.assertNotIn("provisional",m.read(self.path))

    def test_stop_wins_over_late_visual(self):
        self.preemption()

    def test_completed_turn_without_stop_payload(self):
        self.preemption(fallback=True)

    def check_text_stop(self, kind, before_claim=False, wait=True):
        m.save(m.CONFIG,dict(wait_for_title=wait))
        self.path.unlink()
        engine=inkd.Engine()
        engine.warm=lambda:None
        connected,entered,release=threading.Event(),threading.Event(),threading.Event()
        if not before_claim:
            connected.set()
        def connection(rules):
            connected.wait(3)
            return self.s
        engine.connection=connection
        f=self.path.parent/("text.txt" if kind=="pasted" else "package.log")
        f.write_text("生鲜冷链技术方案\npassword=private\n签名证书过期")
        raw="排查订单签名异常" if kind=="plain" else envelope(f,kind=kind)
        def infer(*args,**kwargs):
            entered.set()
            release.wait(3)
            return dict(should_update=True,topic="证书到期",scope="订单",grounded=True,needs_followup=False)
        self.s.infer.side_effect=infer
        event=dict(session_id=self.tid,turn_id=self.turn,hook_event_name="UserPromptSubmit",prompt=raw)
        engine.request("hook",event)
        stop=dict(event,hook_event_name="Stop",last_assistant_message="有完整的主回答也不能抢占")
        observed=[]
        def stop_now():
            observed.append((engine.request("stop",stop),m.read(self.path).get("written",False)))
        stopper=threading.Thread(target=stop_now)
        try:
            if not before_claim:
                self.assertTrue(entered.wait(1))
            state=m.read(self.path)
            wake=engine.tasks[state["ticket"]][1]
            stopper.start()
            self.assertTrue(wake.wait(1))
            connected.set()
            self.assertTrue(entered.wait(1))
            self.assertFalse(m.read(self.path).get("preempted"))
            stopper.join(.08 if wait else 1)
            self.assertEqual(stopper.is_alive(),wait)
            self.s.call.assert_not_called()
        finally:
            connected.set()
            release.set()
            stopper.join(2)
            self.assertEqual(observed,[({},wait)])
            for done,*_ in engine.tasks.copy().values():
                self.assertTrue(done.wait(3))
        self.s.infer.assert_called_once()
        self.s.interrupt_job.assert_not_called()
        self.s.call.assert_called_once()
        self.assertEqual(m.read(self.path)["candidate"],"订单｜证书到期")
        self.assertNotIn("assistantConclusion",self.s.infer.call_args.args[3])

    def test_stop_does_not_preempt_plain_text(self):
        self.check_text_stop("plain")

    def test_stop_does_not_preempt_paste(self):
        self.check_text_stop("pasted")

    def test_stop_does_not_preempt_log(self):
        self.check_text_stop("mentioned")

    def test_stop_before_log_classification_does_not_take_ticket(self):
        self.check_text_stop("mentioned",before_claim=True)

    def test_paste_no_wait(self):
        self.check_text_stop("pasted",wait=False)

    def test_log_no_wait(self):
        self.check_text_stop("mentioned",wait=False)

    def test_log_unclassified_no_wait(self):
        self.check_text_stop("mentioned",before_claim=True,wait=False)

    def test_connection_semantics(self):
        cfg=m.HOME/"config.toml"
        provider='model_provider="demo"\n[model_providers.demo]\nbase_url="https://example.invalid"\n'
        cfg.write_text(provider+'[desktop]\nwidth=100\n')
        engine=inkd.Engine()
        with patch.object(inkd,"SharedServer") as cls, patch.object(inkd,"connection_digest",wraps=inkd.connection_digest) as digest:
            server=cls.return_value.__enter__.return_value
            server.closed.is_set.return_value=False
            server.ready_ms=1
            engine.connection(self.r)
            engine.connection(self.r)
            digest.assert_called_once()
            cfg.write_text(provider+'[desktop]\nwidth=1200\n[projects."foo"]\ntrust_level="trusted"\n[hooks.state.x]\nenabled=true\n')
            self.assertIs(engine.connection(self.r,prewarm=True),server)
            self.assertEqual(digest.call_count,2)
            cls.assert_called_once()
            server.__exit__.assert_not_called()
            server.prewarm.assert_called_once()
            cfg.write_text(provider.replace("example","changed"))
            engine.connection(self.r)
            cfg.write_text(provider+'[profiles.dev]\nmodel="custom"\n')
            engine.connection(self.r)
            (m.HOME/"auth.json").write_text("{}")
            engine.connection(self.r)
            self.assertEqual(cls.call_count,4)
            self.assertEqual(server.prewarm.call_count,4)
            self.assertEqual(server.__exit__.call_count,3)

    def check_t1_wait(self,mode,provisional=False):
        engine=inkd.Engine()
        engine.connection=lambda rules:self.s
        if provisional:
            self.first_image()
            self.s.infer.reset_mock()
            self.s.call.reset_mock()
            self.s.infer.return_value=dict(should_update=True,topic="新结论",scope="测试")
        if mode=="off":
            m.save(m.CONFIG,dict(wait_for_title=False))
        stop=dict(session_id=self.tid,turn_id=self.turn,hook_event_name="Stop",
                  last_assistant_message="已经找到故障原因")
        entered,release=threading.Event(),threading.Event()
        def infer(*args,**kw):
            entered.set()
            release.wait(3)
            return self.s.infer.return_value
        self.s.infer.side_effect=infer
        replies=[]
        def dispatch():
            start=time.monotonic()
            result=engine.request("stop",stop)
            replies.append((result,time.monotonic()-start))
        thread=threading.Thread(target=dispatch)
        with patch.object(m,"STOP_WAIT",.12 if mode=="timeout" else 5):
            thread.start()
            try:
                self.assertTrue(entered.wait(1))
                original=m.read(self.path)
                done=engine.launch_refine(self.tid,self.turn,"","",self.r,original=original)
                self.assertFalse(done.is_set())
                if mode in ("disable","change"):
                    self.assertTrue(thread.is_alive())
                    m.save(m.CONFIG,dict(wait_for_title=False) if mode=="disable" else dict(update_mode="first"))
                thread.join(.6)
                self.assertFalse(thread.is_alive())
                self.assertEqual(replies[0][0],{})
                if mode=="off":
                    self.assertLess(replies[0][1],.055)
                if mode=="timeout":
                    self.assertGreaterEqual(replies[0][1],.11)
                self.s.call.assert_not_called()
            finally:
                release.set()
                thread.join(1)
                for task,*_ in engine.tasks.copy().values():
                    self.assertTrue(task.wait(2))
        self.assertTrue(done.is_set())
        self.s.infer.assert_called_once()
        self.assertEqual(self.s.call.call_count,int(mode!="change"))

    def test_t1_wait_off(self):
        self.check_t1_wait("off")

    def test_provisional_t1_wait_off(self):
        self.check_t1_wait("off",provisional=True)

    def test_t1_timeout_does_not_cancel_write(self):
        self.check_t1_wait("timeout")

    def test_t1_disable_wait_during_inference(self):
        self.check_t1_wait("disable")

    def test_t1_revision_change(self):
        self.check_t1_wait("change")

    def test_mixed_opaque_preemption_reuses_only_redacted_file_evidence(self):
        log=self.path.parent/"package.log"
        log.write_bytes(b"\xff\xfe"+"password=private\n签名证书过期".encode("utf-16-le"))
        engine=inkd.Engine()
        engine.connection=lambda rules:self.s
        engine.warm=lambda:None
        self.path.unlink()
        entered,release,called=threading.Event(),threading.Event(),threading.Event()
        snapshots=[]
        def infer(*args,**kwargs):
            snapshot=json.loads(args[3])["turn"]
            snapshots.append(snapshot)
            if "assistantConclusion" not in snapshot:
                entered.set()
                release.wait(3)
            else:
                called.set()
            return dict(should_update=True,topic="签名证书过期",scope="打包",grounded=True,needs_followup=False)
        self.s.infer.side_effect=infer
        opaque=self.path.parent/"report.pdf"
        opaque.write_bytes(b"fixture")
        prompt=envelope(log).replace("## My request:",f"## report: {opaque}\n## My request:")
        event=dict(session_id=self.tid,turn_id=self.turn,hook_event_name="UserPromptSubmit",prompt=prompt)
        engine.request("hook",event)
        try:
            self.assertTrue(entered.wait(1))
            log.unlink()
            engine.request("stop",dict(event,hook_event_name="Stop",last_assistant_message="上轮讨论了数据库。"))
            self.assertTrue(called.wait(1))
        finally:
            release.set()
            for done,*_ in engine.tasks.copy().values():
                self.assertTrue(done.wait(3))
        self.assertEqual(len(snapshots),2)
        self.assertEqual(snapshots[0]["attachedFileExcerpts"],snapshots[1]["attachedFileExcerpts"])
        self.assertNotIn("private",str(snapshots))
        self.assertIn("[REDACTED]",str(snapshots[1]))
        self.assertNotIn(str(self.path.parent),str(snapshots))
        self.s.call.assert_called_once()

    def test_stale_stop_does_not_take_new_ticket(self):
        original=dict(turn=self.turn,job="old",ticket="old",preemptible_attachment=True,
                      config_revision=m.naming_revision(self.r))
        current=dict(original,job="new",ticket="new")
        m.save(self.path,current)
        m.preempt_early(self.s,self.r,self.tid,self.turn,original,{"ticket":"old"},"用户已发新消息")
        self.assertEqual(m.read(self.path),current)
        self.s.interrupt_job.assert_not_called()

    def test_finish_managed_stream_before_preemption(self):
        engine=inkd.Engine()
        engine.connection=lambda rules:self.s
        self.s.warm_protocol=True
        self.s.streaming_job.return_value=True
        current=dict(turn=self.turn,job="inflight",ticket=str(uuid4()),written=True,
                     preemptible_attachment=True,attachment_pending=True,config_revision=m.naming_revision(self.r))
        m.save(self.path,current)
        done=Mock()
        def finish(timeout):
            m.save(self.path,dict(turn=self.turn,issued=True,written=True))
            return True
        done.wait.side_effect=finish
        engine.tasks[current["ticket"]]=(done,threading.Event(),(self.tid,self.turn),dict(ticket=current["ticket"]))
        engine.request("stop",dict(session_id=self.tid,turn_id=self.turn,hook_event_name="Stop",
                                   last_assistant_message="已有结论"))
        done.wait.assert_called_once_with(inkd.STREAM_FINISH_WAIT)
        self.s.interrupt_job.assert_not_called()
        self.s.infer.assert_not_called()

    def test_stop_after_final_visual_is_noop(self):
        self.path.unlink()
        engine=inkd.Engine()
        engine.connection=lambda rules:self.s
        engine.warm=lambda:None
        image=self.path.parent/"picture.png"
        image.write_bytes(b"fixture")
        ev=dict(session_id=self.tid,turn_id=self.turn,hook_event_name="UserPromptSubmit",prompt=envelope(image))
        self.s.infer.return_value=dict(should_update=True,grounded=True,needs_followup=False,
                                       topic="按钮尺寸调整",scope="表单")
        engine.request("hook",ev)
        for done,*_ in engine.tasks.copy().values():
            self.assertTrue(done.wait(3))
        self.assertTrue(m.read(self.path)["written"])
        engine.request("stop",dict(ev,hook_event_name="Stop",last_assistant_message="完成了按钮调整"))
        self.s.infer.assert_called_once()
        self.assertFalse(engine.tasks)

    def start_first(self, suffix=".png", caption="修复验证码按钮"):
        self.path.unlink()
        logs=self.path.parent/"logs"
        context=patch.multiple(m,DESKTOP_LOGS=logs,OTHER_DESKTOP_LOGS=[])
        context.start()
        self.addCleanup(context.stop)
        m.save(m.CONFIG,dict(template="{icon} {scope}｜{topic}"))
        self.r=m.rules()
        self.s.oldest_turn.return_value=dict(id=self.turn,startedAt=1704067200)
        self.s.infer.return_value=dict(grounded=True,needs_followup=False,should_update=True,
                                       icon="🔑",scope="登录页",topic="验证码按钮")
        self.engine=inkd.Engine()
        self.engine.warm=lambda:None
        self.engine.connection=lambda rules:self.s
        self.final="🔑 登录页｜验证码按钮"
        p=self.path.parent/("sample"+suffix)
        p.write_text("日志报错：验证码按钮没有响应")
        request=envelope(p,caption,kind="pasted" if suffix==".txt" else "mentioned") if suffix else caption
        return dict(session_id=self.tid,turn_id=self.turn,hook_event_name="UserPromptSubmit",prompt=request)

    def finish_first(self,event):
        stop=dict(event,hook_event_name="Stop",last_assistant_message="按钮修复完成")
        self.engine.request("stop",stop)
        return self.s.thread(self.tid)["name"]

    def run_caption_race(self,manual=False,suffix=".png",stop_first=False):
        event=self.start_first(suffix)
        import title_wait
        entered=threading.Event()
        protected=threading.Event()
        original=title_wait.until_changed
        save=m.save
        def track(path,state):
            save(path,state)
            if path==self.path and state.get("locked"):
                protected.set()
        def watch(*args):
            entered.set()
            return original(*args)
        with patch.object(title_wait,"until_changed",side_effect=watch),patch.object(m,"save",side_effect=track):
            self.engine.request("hook",event)
            try:
                self.assertTrue(entered.wait(2))
                worker,=self.engine.tasks.copy().values()
                self.assertIsNone(self.row["name"])
                self.s.call.assert_not_called()
                if not stop_first:
                    if manual:
                        self.late_title("我的标题",proof=False)
                        self.assertTrue(protected.wait(2))
                        self.assertTrue(m.read(self.path)["locked"])
                    else:
                        self.late_title()
                        self.assertTrue(worker[0].wait(2))
                        self.assertEqual(self.row["name"],self.final)
                observed=self.finish_first(event)
                self.assertEqual(observed,"我的标题" if manual else self.final)
                self.assertEqual(self.s.call.call_count,int(not manual))
                self.s.infer.assert_called_once()
                self.s.interrupt_job.assert_not_called()
            finally:
                for done,wake,*_ in self.engine.tasks.copy().values():
                    wake.set()
                    self.assertTrue(done.wait(2))

    def test_image_caption_waits_for_verified_system(self):
        self.run_caption_race()

    def test_caption_first_turn_timeline(self):
        # Absolute offsets here schedule the simulated actors, not the plugin.
        event=self.start_first()
        start=time.monotonic()
        marks=[]
        def at(offset):
            threading.Event().wait(max(0,start+offset-time.monotonic()))
        def infer(*args,**kwargs):
            at(1.5)
            marks.append(("T0",time.monotonic()-start))
            return self.s.infer.return_value
        self.s.infer.side_effect=infer
        self.engine.request("hook",event)
        try:
            at(3.5)
            self.assertEqual(len(marks),1)
            self.s.call.assert_not_called()
            self.late_title()
            marks.append(("desktop",time.monotonic()-start))
            at(6)
            self.assertEqual(self.row["name"],self.final)
            marks.append(("Stop",time.monotonic()-start))
            observed=self.finish_first(event)
            self.assertEqual(observed,self.final)
            self.s.infer.assert_called_once()
            self.s.call.assert_called_once()
            print("Caption timeline",[(k,round(t,3)) for k,t in marks],observed)
        finally:
            for done,wake,*_ in self.engine.tasks.copy().values():
                wake.set()
                self.assertTrue(done.wait(2))

    def test_log_caption_waits_for_verified_system(self):
        self.run_caption_race(suffix=".log")

    def test_image_caption_manual_wins(self):
        self.run_caption_race(manual=True)

    def test_image_caption_stop_releases_held_final_without_t1(self):
        self.run_caption_race(stop_first=True)

    def test_text_stop_releases_held_final(self):
        self.run_caption_race(suffix="",stop_first=True)

    def write_first(self,suffix,caption=""):
        event=self.start_first(suffix,caption)
        jobs=[]
        m.hook(event,self.engine,self.r,launch=jobs.append)
        if caption:
            m.save(m.ending_path(jobs[0]["ticket"]),None)
        with patch("title_wait.until_changed",side_effect=AssertionError("unexpected hold")):
            self.assertTrue(m.early(jobs[0],self.s,self.r)["ready"])
        self.assertEqual(self.row["name"],self.final)
        return event

    def test_first_image_restore_without_tokens(self):
        event=self.write_first(".png")
        self.late_title()
        self.assertEqual(self.finish_first(event),self.final)
        self.assertEqual(self.finish_first(event),self.final)
        self.s.infer.assert_called_once()
        self.assertEqual(self.s.call.call_count,2)
        self.assertEqual(len(list(m.name_events(self.tid))),3)
        self.assertNotIn("initial_provisional_rev",m.read(self.path))

    def test_first_plain_restore_without_tokens(self):
        event=self.write_first("","修改验证码按钮")
        self.late_title()
        self.assertEqual(self.finish_first(event),self.final)
        self.s.infer.assert_called_once()
        self.assertEqual(self.s.call.call_count,2)

    def test_first_log_no_caption_no_hold_protect_manual(self):
        event=self.write_first(".log")
        self.late_title("我的标题",proof=False)
        self.assertEqual(self.finish_first(event),"我的标题")
        self.assertTrue(m.read(self.path)["locked"])
        self.s.call.assert_called_once()

    def test_paste_not_a_caption_and_restore_respects_revision(self):
        event=self.write_first(".txt")
        self.late_title()
        write=m.write_verified
        def manual(*args,**kwargs):
            self.late_title("用户最终选择",proof=False)
            return write(*args,**kwargs)
        with patch.object(m,"write_verified",side_effect=manual):
            self.assertEqual(self.finish_first(event),"用户最终选择")
        self.assertTrue(m.read(self.path)["locked"])
        self.s.call.assert_called_once()

    def test_stale_stop_never_restores_after_next_turn(self):
        event=self.write_first(".png")
        self.late_title()
        self.s.turns.return_value.insert(0,dict(id=str(uuid4()),status="inProgress"))
        self.assertEqual(self.finish_first(event),"Desktop 默认标题")
        self.s.call.assert_called_once()

    def test_awaiting_answer_has_no_worker_or_intermediate_call(self):
        event=self.start_first(".pdf","")
        self.s.infer.return_value=dict(should_update=False,grounded=False,needs_followup=True)
        self.items.extend([dict(type="commandExecution",status="completed"),
                           dict(type="agentMessage",phase="commentary",text="继续查找")])
        self.engine.request("hook",event)
        for done,*_ in self.engine.tasks.copy().values():
            self.assertTrue(done.wait(2))
        self.assertTrue(m.read(self.path)["awaiting_answer"])
        self.assertFalse(self.engine.tasks)
        self.s.turns.assert_not_called()
        self.s.call.assert_not_called()
        self.s.infer.assert_called_once()
        self.s.infer.return_value=dict(should_update=True,grounded=True,needs_followup=False,
                                       icon="🔑",scope="登录页",topic="验证码按钮")
        self.assertEqual(self.finish_first(event),self.final)
        self.assertEqual(self.s.infer.call_count,2)
        self.assertFalse(any(e["event"]=="progress" or e["detail"]=="T0.5"
                             for e in m.journal.diagnostics(m.DATA,self.turn)))

    def test_follow_only_attachment(self):
        self.path.unlink()
        event=dict(session_id=self.tid,turn_id=self.turn,hook_event_name="UserPromptSubmit",
                   prompt=envelope("/tmp/image.png"))
        result=m.hook(event,self.s,m.rules({"naming_mode":"follow"}))
        self.assertIn("仅上传",result["hookSpecificOutput"]["additionalContext"])
