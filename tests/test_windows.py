"""Offline cross-platform regression cases. Native Windows startup still needs a real host."""
from datetime import datetime, timezone
from io import StringIO
import json
import os
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch
from uuid import uuid4

from title_fixture import desktop_pair

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "plugins/ink-title"), str(ROOT)]
import folders
import install_windows
import panel
import runtime
import titles


class WindowsPaths(unittest.TestCase):
    def test_alias_precedence(self):
        r = titles.rules({"projects": {
            r"C:\工作 区": "工作", "web": "旧", "c:/工作 区/Web": "网站",
            r"\\NAS\团队\项目": "图片", "/work/Web": "Mac",
        }})
        for path, expected in [
            (r"\\?\C:\工作 区\WEB\src", "网站"), ("c:/工作 区/web/src", "网站"),
            (r"D:\WEB\src", "旧"), (r"C:\工作 区\docs", "工作"),
            (r"\\?\UNC\nas\团队\项目\src", "图片"), (r"\\nas\团队\项目2", ""),
            ("/work/Web/sub", "Mac"), ("/work/WEB", ""),
        ]:
            with self.subTest(path=path):
                self.assertEqual(titles.hint(r, path), expected)
        self.assertEqual(folders.folder("C:/"), folders.folder("c:\\"))
        self.assertEqual(folders.folder(r"\\nas\share"), folders.folder("//NAS/SHARE/"))

    def test_invalid_or_duplicate(self):
        for bad in [r"C:drive", r"\root", r"relative\file", r"\\server", r"C:\test\..\folder",
                    r"\\.\pipe\demo", r"\\?\GLOBALROOT\abc", r"X:\a:b", "C:/a/./b"]:
            with self.subTest(path=bad), self.assertRaises(ValueError):
                titles.rules({"projects": {bad: "bad"}})
        with self.assertRaises(ValueError):
            titles.rules({"projects": {r"D:\Source": "a", "d:/source/": "b"}})

    def test_recent_folders_grouped(self):
        row = dict(source="vscode", originator="Codex Desktop")
        server = Mock()
        server.call.return_value = dict(data=[
            dict(row, cwd=r"C:\目录\Test"), dict(row, cwd="c:/目录/test"),
            dict(row, cwd=r"\\nas\team\Drafts")])
        items = titles.scan_projects(server, titles.rules({}))
        self.assertEqual([(i["dirName"], i["count"]) for i in items], [("Test", 2), ("Drafts", 1)])

    def test_payload_via_stdin(self):
        payload = {"topic": "🎬 Writer's Cut", "icon": "🎬", "scope": "剪辑"}
        with patch.object(sys, "stdin", StringIO(json.dumps(payload, ensure_ascii=False) + "\r\n")):
            r = titles.rules({"template": "{icon} {scope}｜{topic}"})
            fields = titles._build_fields_from_args(SimpleNamespace(payload="-", cwd=""), r)
        self.assertEqual(titles.render(r, fields), "🎬 剪辑｜Writer's Cut")

    def test_no_network_probe(self):
        with patch.object(runtime, "WINDOWS", True), patch.object(Path, "is_dir") as probe:
            for path in (r"\\NAS\团队\Draft", r"\\?\UNC\NAS\团队\Draft", "//nas/share"):
                self.assertEqual(titles.git_branch(path), "")
            probe.assert_not_called()

    def test_inline_quotes(self):
        with patch.object(runtime, "WINDOWS", True), patch.object(sys, "executable", r"C:\工具 目录\python.exe"):
            cmd = runtime.apply_command(r"C:\标题\titles.py", str(uuid4()), r"D:\O'Brien\$x")
        self.assertIn(r"& 'C:\工具 目录\python.exe'", cmd)
        self.assertIn(r"--cwd 'D:\O''Brien\$x'", cmd)
        self.assertIn("'<JSON>' |", cmd)
        self.assertTrue(cmd.endswith("--payload -"))


class WindowsRuntime(unittest.TestCase):
    def test_package_and_launchers(self):
        for launcher in ["py -3", "python"]:
            with TemporaryDirectory() as tmp:
                market = Path(tmp) / "试用 目录"
                install_windows.stage(market, launcher)
                plugin = market / install_windows.PLUGIN
                config = titles.read(plugin / "mcp.json")["mcpServers"]["ink_title"]
                self.assertEqual([config["command"], *config["args"]],
                                 [*launcher.split(), "-I", "-B", "-X", "utf8", "${PLUGIN_ROOT}/panel.py"])
                hooks = titles.read(plugin / "hooks/hooks.json")["hooks"]
                for event, index, action in [("Stop", 0, "stop"), ("UserPromptSubmit", 0, "hook"), ("SessionStart", 0, "warm")]:
                    hook = hooks[event][0]["hooks"][index]
                    self.assertEqual(bool(hook.get("async")), action=="warm")
                    self.assertEqual(len(hooks[event][0]["hooks"]), 1)
                    self.assertTrue(hook["command"].startswith("/usr/bin/python3 -I -S "))
                    self.assertTrue(hook["commandWindows"].startswith(launcher + " -I -S -B -X utf8 "))
                    self.assertTrue(hook["commandWindows"].endswith('/titles.py" ' + action))
                self.assertTrue((plugin / "runtime.py").is_file())
                self.assertTrue((plugin / "title_wait.py").is_file())
                self.assertTrue((plugin / "_tomli/_parser.py").is_file())
                self.assertTrue((plugin / "_tomli/LICENSE").is_file())
                self.assertFalse(list(market.rglob("__pycache__")))

    def test_binary_discovery(self):
        with TemporaryDirectory() as tmp:
            home = Path(tmp)
            folder = home / "cli"
            binary = folder / "node_modules/@openai/codex/node_modules/@openai/codex-win32-x64/vendor/x86_64-pc-windows-msvc/bin/codex.exe"
            binary.parent.mkdir(parents=True)
            binary.touch()
            self.assertEqual(runtime.windows_codex(home, str(folder), "AMD64"), str(binary))
            with self.assertRaises(FileNotFoundError):
                runtime.windows_codex(home, str(folder), "ARM64")
            (folder / "codex.exe").touch()
            self.assertEqual(runtime.windows_codex(home, str(folder), "ARM64"), str(folder / "codex.exe"))

    def test_lock_unlock_after_error(self):
        lock = Mock(LK_LOCK=1, LK_UNLCK=2)
        with TemporaryDirectory() as tmp, patch.object(runtime, "WINDOWS", True), patch.dict(sys.modules, msvcrt=lock):
            with self.assertRaises(ValueError):
                with runtime.file_lock(Path(tmp) / "lock"):
                    raise ValueError("synthetic")
            self.assertEqual([call.args[1:] for call in lock.locking.call_args_list], [(1, 1), (2, 1)])

    def test_replace_retry(self):
        with TemporaryDirectory() as tmp, patch.object(runtime, "WINDOWS", True):
            path = Path(tmp) / "rules.json"
            replace = os.replace
            attempts = []
            def transient(src, dst):
                attempts.append(dst)
                if len(attempts) == 1:
                    raise PermissionError()
                replace(src, dst)
            with patch.object(os, "replace", transient):
                titles.save(path, {"title": "🎬 中文"})
            self.assertEqual(titles.read(path), {"title": "🎬 中文"})
            self.assertEqual(list(path.parent.iterdir()), [path])

    def test_desktop_logs_verified_only(self):
        with TemporaryDirectory() as tmp, patch.object(runtime, "WINDOWS", True), patch.dict(os.environ, LOCALAPPDATA=tmp):
            classic, store = runtime.desktop_logs()
            self.assertIn("LocalCache", store.parts)
            tid = str(uuid4())
            stamp = datetime.now(timezone.utc)
            with patch.object(titles, "DESKTOP_LOGS", classic), patch.object(titles, "OTHER_DESKTOP_LOGS", [store]):
                self.assertFalse(titles.desktop_generated(tid, stamp))
                desktop_pair(store, tid, stamp.isoformat())
                self.assertTrue(titles.desktop_generated(tid, stamp))
                desktop_pair(classic, tid, stamp.isoformat())
                self.assertFalse(titles.desktop_generated(tid, stamp))

    def test_native_picker_and_fallback(self):
        with patch.object(runtime, "WINDOWS", True), patch.object(runtime, "pick_windows_folder") as picker:
            picker.return_value = ""
            self.assertEqual(panel.choose_folder(), {"path": ""})
            picker.return_value = r"C:\工具"
            self.assertEqual(panel.choose_folder(), {"path": r"C:\工具"})
            picker.side_effect = ImportError()
            with self.assertRaisesRegex(ValueError, "粘贴"):
                panel.choose_folder()

    def test_timeout_cleanup(self):
        with patch.object(runtime, "WINDOWS", True), patch.dict(os.environ, SystemRoot=r"C:\Windows"), \
                patch.object(runtime.subprocess, "run", side_effect=OSError()) as kill_tree:
            proc = Mock(pid=99)
            proc.poll.return_value = None
            runtime.stop_model(proc)
            self.assertEqual(kill_tree.call_args.args[0][1:], ["/PID", "99", "/T", "/F"])
            proc.kill.assert_called_once()


class WindowsMultimodal(unittest.TestCase):
    def test_windows_paths_in_quoted_manifest(self):
        import attachments
        pasted = r"C:\Users\Xiaodai\.codex\attachments\123\已粘贴的文本.txt"
        image = r"C:\Users\Xiaodai\AppData\Local\Temp\codex-clipboard-1.png"
        raw = ('# Files pasted by the user:\r\n## "重构计划: 第一版": '+pasted+
               '\r\n## clip.png: '+image+'\r\nImage attachment: true\r\n## My request:\r\n')
        self.assertEqual(list(attachments.manifest(raw)),[(pasted,"pasted"),(image,"image")])
        self.assertEqual(titles.request_snippet(raw),"")

    def test_unc_metadata_never_probes_network(self):
        import attachments
        with patch.object(runtime,"WINDOWS",True), patch.object(os,"lstat") as stat, \
             patch.object(os,"open") as fd, patch("builtins.open") as stream:
            for prefix in (r"\\NAS\Team\2026Q4退货率.xlsx","//NAS/Team/2026Q4退货率.xlsx"):
                raw = "# Files mentioned by the user:\n## 报表.xlsx: "+prefix+"\n## My request:\n"
                sub = attachments.parse_submission(raw)
                self.assertEqual(sub.opaque_files,["2026Q4退货率.xlsx"])
                self.assertTrue(attachments.has_alpha_stem(sub.opaque_files))
            for op in (stat,fd,stream):
                op.assert_not_called()

    def test_loopback_stop_dispatch_before_refinement(self):
        self.check_loopback(False)

    def test_loopback_wait_for_refinement(self):
        self.check_loopback(True)

    def check_loopback(self,wait):
        import inkd
        import ipc
        import socket
        import threading
        import time
        engine = inkd.Engine()
        tid,turn = str(uuid4()),str(uuid4())
        event = dict(hook_event_name="Stop",session_id=tid,turn_id=turn,
                     last_assistant_message="PDF 讨论多智能体协作延迟优化。")
        state = dict(turn=turn,awaiting_answer=True,awaiting_turn=turn)
        rules = titles.rules({"naming_mode":"parallel","wait_for_title":wait})
        entered,release = threading.Event(),threading.Event()
        def refine(*args,**kwargs):
            entered.set()
            release.wait(2)
        key = os.urandom(32)
        ipc.mac(key,b"preload")
        with socket.socket(socket.AF_INET) as listener, patch.object(runtime,"WINDOWS",True), \
             patch.object(ipc,"os",SimpleNamespace(name="nt",urandom=os.urandom)), \
             patch.object(titles,"session_state",return_value=state),patch.object(titles,"rules",return_value=rules), \
             patch.object(engine,"connection",return_value=None),patch.object(titles,"refine_turn",side_effect=refine) as task, \
             patch.object(inkd.journal,"trace"):
            listener.bind(("127.0.0.1",0))
            listener.listen()
            info = dict(address=listener.getsockname()[1],secret=key.hex())
            def worker():
                engine.handle(listener.accept()[0],key)
            engine.active = 1
            server = threading.Thread(target=worker,daemon=True)
            server.start()
            try:
                with patch.object(ipc,"endpoint",return_value=info):
                    replies=[]
                    def send():
                        start = time.perf_counter()
                        replies.append((ipc.exchange("stop",event),(time.perf_counter()-start)*1000))
                    caller=threading.Thread(target=send)
                    caller.start()
                    self.assertTrue(entered.wait(1))
                    caller.join(.06)
                    self.assertEqual(caller.is_alive(),wait)
                    release.set()
                    caller.join(1)
                response,duration=replies[0]
                self.assertEqual(response,{})
                if not wait:
                    self.assertLess(duration,5)
                self.assertEqual(task.call_args.args[-1],event["last_assistant_message"])
            finally:
                release.set()
                server.join(1)
                for done,*_ in engine.tasks.copy().values():
                    self.assertTrue(done.wait(1))

    def test_utf16_both_orders_for_logs_and_pastes(self):
        import attachments
        with TemporaryDirectory() as tmp:
            for enc,bom in (("utf-16-le",b"\xff\xfe"), ("utf-16-be",b"\xfe\xff")):
                for kind,ext in (("mentioned","log"),("pasted","txt")):
                    with self.subTest(enc=enc,kind=kind):
                        path=Path(tmp)/("export."+ext)
                        data="打包记录\r\npassword=internal\r\n"+"日志内容\r\n"*1200+"\r\n签名证书过期"
                        path.write_bytes(bom+data.encode(enc))
                        raw=f"# Files {kind} by the user:\n## log: {path}\n## My request:\n"
                        sub=attachments.parse_submission(raw)
                        text=sub.text_excerpts[0]["excerpt"] if ext=="log" else sub.pasted_texts[0]
                        self.assertIn("打包记录",text)
                        self.assertIn("签名证书过期",text)
                        self.assertIn("[REDACTED]",text)
                        self.assertNotIn("internal",text)
                        self.assertNotIn("\x00",text)
