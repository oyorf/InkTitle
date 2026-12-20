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
                for event, index, action in [("Stop", 0, "stop"), ("UserPromptSubmit", 0, "hook")]:
                    hook = hooks[event][0]["hooks"][index]
                    self.assertFalse(hook.get("async"))
                    self.assertEqual(len(hooks[event][0]["hooks"]), 1)
                    self.assertTrue(hook["command"].startswith("/usr/bin/python3 "))
                    self.assertTrue(hook["commandWindows"].startswith(launcher + " -I "))
                    self.assertTrue(hook["commandWindows"].endswith('/titles.py" ' + action))
                self.assertTrue((plugin / "runtime.py").is_file())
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
