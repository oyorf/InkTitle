"""Lifecycle, wire cancellation, socket isolation and -S entry contracts."""
import io
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from unittest.mock import Mock, patch

ROOT=Path(__file__).resolve().parents[1]/"plugins/ink-title"
sys.path.insert(0,str(ROOT))
import engine_core as m
import ipc
import panel
import transport


class WarmEntry(unittest.TestCase):
    def test_signed_commands_and_site_free_cli(self):
        hooks=m.read(ROOT/"hooks/hooks.json")["hooks"]
        for event,action in (("SessionStart","warm"),("Stop","stop"),("UserPromptSubmit","hook")):
            spec=hooks[event][0]["hooks"][0]
            self.assertEqual(spec["type"],"command")
            self.assertEqual(bool(spec.get("async")),action=="warm")
            self.assertEqual(spec["command"],'/usr/bin/python3 -I -S "${PLUGIN_ROOT}/titles.py" '+action)
            self.assertEqual(spec["commandWindows"],'python -I -S -B -X utf8 "${PLUGIN_ROOT}/titles.py" '+action)
        with tempfile.TemporaryDirectory() as home:
            env=dict(os.environ,HOME=home,CODEX_HOME=home)
            for action in ("hook","stop","warm","worker","apply","rules","format","settings","preview","install-cli"):
                # argparse help exercises each parser with no real user settings or side effects.
                cmd=[sys.executable,"-I","-S","-B","-X","utf8",str(ROOT/"titles.py"),action]
                if action in ("hook","stop","warm"):
                    payload='{"agent_id":"subagent","hook_event_name":"SessionStart"}'
                    m.save(Path(home)/"ink-title/rules.json",dict(enabled=False))
                elif action=="install-cli":
                    payload="{}"
                else:
                    cmd.append("--help")
                    payload="{}"
                run=subprocess.run(cmd,input=payload,text=True,capture_output=True,env=env,timeout=8)
                self.assertEqual(run.returncode,0,(action,run.stderr))
            self.assertFalse((Path(home)/"ink-title/inkd-v2.json").exists())

    @unittest.skipUnless(os.name=="posix","Unix socket client")
    def test_real_fast_path_without_site_or_engine_imports(self):
        import socket
        with tempfile.TemporaryDirectory(dir="/tmp") as temp, socket.socket(socket.AF_UNIX) as sock:
            folder=Path(temp)
            address=str(folder/"ipc")
            sock.bind(address)
            sock.listen()
            sock.settimeout(3)
            data=folder/"ink-title"
            data.mkdir()
            path=data/"inkd.sockpath"
            path.write_bytes(os.fsencode(address)+b"\n"+os.fsencode(ROOT)+b"\n")
            path.chmod(0o600)
            for action,code in (("hook",b"H"),("stop",b"S")):
                received=[]
                def server():
                    with sock.accept()[0] as conn:
                        opcode=ipc.exact(conn,1)
                        payload=ipc.exact(conn,int.from_bytes(ipc.exact(conn,4),"big"))
                        received.append((opcode,payload))
                        conn.sendall(b"\x00\x00\x00\x02{}")
                worker=threading.Thread(target=server,daemon=True)
                worker.start()
                result=subprocess.run([sys.executable,"-I","-S","-B","-v",str(ROOT/"titles.py"),action],
                                      env=dict(os.environ,CODEX_HOME=temp),input=b'{"event":1}',
                                      capture_output=True,timeout=5,check=True)
                worker.join(3)
                self.assertEqual(received,[(code,b'{"event":1}')])
                self.assertEqual(result.stdout,b"{}\n")
                for module in ("site","engine_core","organizer_core","ipc","subprocess"):
                    self.assertNotIn(("import '"+module+"'").encode(),result.stderr)

    def test_warm_only_for_main_session(self):
        with patch.object(ipc,"request_warm") as warm:
            for event in (dict(source="resume",agent_id="worker"),dict(source="compact"),dict(source="other")):
                ipc.session_start(json.dumps(dict(event,hook_event_name="SessionStart")))
            warm.assert_not_called()
            ipc.session_start(json.dumps(dict(hook_event_name="SessionStart",source="startup")))
            warm.assert_called_once_with("session")

    def test_mcp_initialize_does_not_join_warm_thread(self):
        entered=threading.Event()
        done=threading.Event()
        release=threading.Event()
        def warm(source):
            self.assertEqual(source,"panel")
            self.assertTrue(threading.current_thread().daemon)
            entered.set()
            release.wait(2)
            done.set()
        request=json.dumps(dict(id=1,method="initialize",params={}))+"\n"
        with patch.object(ipc,"request_warm",side_effect=warm),patch.object(sys,"stdin",io.StringIO(request)),\
                patch.object(sys,"stdout",io.StringIO()) as output:
            try:
                panel.stdio()
                self.assertTrue(entered.wait(1))
                self.assertIn("result",json.loads(output.getvalue()))
                self.assertFalse(done.is_set())
            finally:
                release.set()
                self.assertTrue(done.wait(1))


class Lifecycle(unittest.TestCase):
    def setUp(self):
        self.server=transport.SharedServer()
        self.key=("m","none","k")
        self.server.profile=self.key
        self.server.notify_request=Mock()
        self.server._refill=Mock()

    def test_single_cold_start(self):
        s=self.server
        s.filling=True
        spare=transport.WarmNamerSlot("warm",self.key)
        started=threading.Event()
        def fill():
            started.wait(1)
            with s.pool_lock:
                s.filling=False
                s.spare=spare
                s.pool_lock.notify_all()
        thread=threading.Thread(target=fill)
        thread.start()
        with patch.object(s,"_new_slot",side_effect=AssertionError):
            started.set()
            actual=s._checkout_oneshot(self.key,"rule")
        thread.join(1)
        self.assertIs(actual,spare)
        self.assertIsNone(s.spare)
        s._refill.assert_not_called()

    def test_no_second_cold_socket_on_timeout(self):
        s=self.server
        s.filling=True
        with patch.object(s,"_new_slot",side_effect=AssertionError),\
                patch.object(s.pool_lock,"wait_for",return_value=False) as wait:
            with self.assertRaises(TimeoutError):
                s._checkout_oneshot(self.key,"rule")
            self.assertEqual(wait.call_args.kwargs["timeout"],.3)

    def test_streaming_requires_matching_job_and_turn(self):
        s=self.server
        s.generations["job"]=("slot","turn",None,None,None)
        s.streaming["slot"]="old"
        self.assertFalse(s.streaming_job("job"))
        s.streaming["slot"]="turn"
        self.assertTrue(s.streaming_job("job"))
        self.assertFalse(s.streaming_job("other"))

    def test_interrupt_and_discard_before_refill(self):
        s=self.server
        warm=transport.WarmNamerSlot("keep",self.key)
        s.warm_threads["source"]=warm
        s.spare=transport.WarmNamerSlot("visual",self.key)
        events=[]
        ready=threading.Event()
        def check():
            if "token" in s.generations:
                ready.set()
        check.job="token"
        s.call=Mock(return_value={"turn":{"id":"native"}})
        s.notify_request.side_effect=lambda method,**kw:events.append((method,kw))
        s._refill.side_effect=lambda *args:events.append(("refill",{}))
        def work():
            try:
                s.infer("m","none","base","{}",{},5,check,images=["image"],target_tid="source",rules_key="k")
            except m.Superseded:
                events.append(("cancelled",{}))
        with patch.object(m.journal,"trace"):
            thread=threading.Thread(target=work,daemon=True)
            thread.start()
            self.assertTrue(ready.wait(1))
            s.interrupt_job("wrong")
            self.assertEqual(events,[])
            s.interrupt_job("token")
            s.interrupt_job("token")
            thread.join(1)
        self.assertFalse(thread.is_alive())
        self.assertEqual(events,[("turn/interrupt",dict(threadId="visual",turnId="native")),
                                 ("thread/unsubscribe",dict(threadId="visual")),("refill",{}),("cancelled",{})])
        self.assertFalse(s.streams or s.generations or s.visual_in_use)
        self.assertIs(s.warm_threads["source"],warm)
