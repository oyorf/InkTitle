"""Exercise macOS CLI selection with disposable processes, no account or model."""
from pathlib import Path
import json
import os
import sys
import tempfile
import unittest
from unittest.mock import patch
from uuid import uuid4

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "plugins/ink-title"))
import runtime
import titles

MAC_PATHS = runtime._mac_paths

# Behave like a CLI that can launch, but may lack individual app-server APIs.
FAKE = r"""#!/usr/bin/env python3
from pathlib import Path
import json, sys, time
root = Path(__file__).parent
mode = root.name
def record(method):
    with (root / "calls").open("a") as out:
        print(method, file=out)
record(sys.argv[1])
if sys.argv[1] == "plugin":
    assert sys.argv[2:] == ["add", "--help"]
    sys.exit(int(mode == "no-plugin"))
if sys.argv[1] == "exec":
    if mode == "provider-default":
        assert "--model" not in sys.argv and "auto" not in sys.argv
    if mode == "provider-configured":
        assert sys.argv[sys.argv.index("--model")+1] == "provider/demo"
    Path(sys.argv[sys.argv.index("-o")+1]).write_text('{"topic":"demo"}')
    sys.exit(0)
assert sys.argv[1:] == ["app-server"]
if mode == "stopped":
    sys.exit(9)
if mode == "hang":
    time.sleep(20)
for line in sys.stdin:
    req = json.loads(line)
    method = req["method"]
    record(method)
    if "id" not in req:
        continue
    reply = {"id":req["id"]}
    if method.replace("/", "-") == mode:
        reply["error"] = {"code":-32600,"message":"Invalid request: unknown variant " + method}
    elif method == "initialize":
        reply["result"] = {"userAgent":"ink_title/0.107.0 (Mac OS)"}
    elif method == "hooks/list":
        reply["result"] = {"data":[{"hooks":[]}]}
    elif method == "thread/turns/list":
        assert req["params"]["threadId"] == "00000000-0000-0000-0000-000000000000"
        reply["error"] = {"code":-32600,"message":"thread not loaded"}
    elif method == "config/read":
        reply["result"] = {"config":{}}
    elif method == "model/list" and mode != "bad-config":
        reply["result"] = {"data":[{"model":"demo","displayName":"Demo","defaultReasoningEffort":"low",
                                   "supportedReasoningEfforts":[{"reasoningEffort":"low"}]}]}
    else:
        reply["error"] = {"code":-32000,"message":"private error /Users/example/secret"}
    print(json.dumps(reply),flush=True)
"""


@unittest.skipIf(os.name == "nt", "Uses POSIX executable fixtures")
class MacCLI(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(prefix="ink cli ")
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name).resolve()
        data = self.home / "ink-title"
        self.paths = []
        for p in (patch.object(sys, "platform", "darwin"),
                  patch.multiple(titles, HOME=self.home, DATA=data, CONFIG=data / "rules.json",
                                 LEGACY_DATA=self.home / "legacy"),
                  patch.dict(os.environ, HOME=str(self.home), CODEX_HOME=str(self.home)),
                  patch.object(runtime, "_mac_paths", return_value=self.paths)):
            p.start()
            self.addCleanup(p.stop)

    def add(self, mode, source="PATH"):
        cli = self.home / mode / "codex"
        cli.parent.mkdir()
        cli.write_text(FAKE)
        cli.chmod(0o700)
        self.paths.append((source, cli))
        return cli

    def calls(self, cli):
        path = cli.with_name("calls")
        return path.read_text().splitlines() if path.exists() else []

    def test_actual_discovery_order_with_filtered_mcp_environment(self):
        home = self.home
        env = {"PATH": ":.:bin:/usr/local/bin:/custom", "CODEX_APP_RUNTIME_CLI_PATH": "/active/codex"}
        with patch.object(runtime, "_parent_cli", return_value="/parent/codex"):
            paths = [str(p) for _, p in MAC_PATHS(home, env) if p]
            self.assertEqual(paths[:2], ["/active/codex", "/parent/codex"])
            env.pop("CODEX_APP_RUNTIME_CLI_PATH")
            filtered = [str(p) for _, p in MAC_PATHS(home, env) if p]
            self.assertEqual(filtered[0], "/parent/codex")
        local = paths.index(str(home / ".local/bin/codex"))
        self.assertLess(paths.index("/Applications/ChatGPT.app/Contents/Resources/codex-cli/CodexCLI.app/Contents/MacOS/codex"), local)
        self.assertLess(paths.index("/Applications/Codex.app/Contents/Resources/codex"), local)
        self.assertLess(local, paths.index("/custom/codex"))
        self.assertTrue(all(Path(p).is_absolute() for p in paths))

    def test_broken_link_permissions_and_duplicate_symlinks(self):
        self.paths.extend([("PATH", "codex"), ("PATH", self.home / "absent/codex")])
        denied = self.add("denied")
        denied.chmod(0o600)
        old = self.add("hooks-list")
        alias = self.home / "alias/codex"
        alias.parent.mkdir()
        alias.symlink_to(old)
        self.paths.append(("PATH", alias))
        actual = self.add("healthy")
        with titles.Server() as server:
            self.assertEqual(server.cli, str(actual))
        self.assertEqual(self.calls(old).count("app-server"), 1)
        self.assertFalse(self.calls(denied))

    def test_desktop_wins_without_launching_stale_path(self):
        desktop = self.add("working", "Desktop")
        stale = self.add("stopped")
        self.assertEqual(titles.install_cli(), str(desktop))
        self.assertIn("plugin", self.calls(desktop))
        self.assertFalse(titles.settings({"action":"load"})["warning"])
        self.assertFalse(self.calls(stale))

    def test_panel_retries_only_during_startup(self):
        stopped = self.add("stopped", "Desktop")
        old = self.add("hooks-list")
        self.add("thread-turns-list")
        self.add("model-list")
        selected = self.add("working")
        spare = self.add("spare")
        with patch.object(runtime, "startup_issue") as assess:
            loaded = titles.settings({"action":"load"})
            assess.assert_not_called()
        self.assertEqual(loaded["warning"], "")
        self.assertEqual(loaded["cliIssues"], [])
        self.assertEqual(loaded["models"][0]["id"], "demo")
        self.assertEqual(self.calls(stopped), ["app-server"])
        self.assertNotIn("thread/turns/list", self.calls(old))
        self.assertEqual(self.calls(selected).count("hooks/list"), 1)
        self.paths[:] = self.paths[-2:]
        with titles.Server() as server, self.assertRaises(RuntimeError):
            server.call("thread/name/set", threadId=str(uuid4()), name="demo")
        self.assertEqual(self.calls(selected).count("thread/name/set"), 1)
        self.assertFalse(self.calls(spare))

    def test_parallel_auto_uses_provider_model_or_cli_default(self):
        for model, mode in (("", "provider-default"), ("provider/demo", "provider-configured")):
            with self.subTest(model=model):
                cli = self.add(mode)
                cfg = dict(is_third_party=True, default_model=model, custom_models=[])
                mid, effort, custom = titles.resolve_effective_model(titles.rules({}), [], cfg)
                self.assertTrue(custom)
                self.assertEqual(titles._exec_codex_json(mid, effort, "test", cli=str(cli)), {"topic": "demo"})

    def test_selected_cli_is_used_for_exec_and_forwarded_to_worker(self):
        old = self.add("hooks-list")
        limited = self.add("model-list")
        selected = self.add("working")
        r = titles.rules(dict(model="demo", effort="low", template="{topic}"))
        self.assertEqual(titles.generate(r, dict(topic="demo")), "demo")
        self.assertNotIn("exec", self.calls(old))
        self.assertNotIn("exec", self.calls(limited))
        self.assertEqual(self.calls(selected).count("model/list"), 1)
        self.assertEqual(self.calls(selected).count("exec"), 1)
        with patch.object(titles.subprocess, "Popen") as launch:
            titles.launch_worker({}, str(selected))
        self.assertEqual(launch.call_args.kwargs["env"]["CODEX_APP_RUNTIME_CLI_PATH"], str(selected))

    def test_installer_rejects_missing_plugin_command_in_isolation(self):
        self.add("model-list")
        self.add("no-plugin")
        actual = self.add("healthy")
        self.assertEqual(titles.install_cli(), str(actual))
        self.assertFalse(titles.CONFIG.exists())
        self.assertEqual(self.calls(actual)[-1], "plugin")

    def test_failure_diagnostics_do_not_expose_stderr_or_read_as_missing_hooks(self):
        empty = titles.settings({"action":"load"})
        self.assertIn("找不到", empty["warning"])
        self.assertEqual(empty["trust"], "unknown")
        self.add("bad-config")
        bad = titles.settings({"action":"load"})
        self.assertEqual(bad["cliIssues"][0]["code"], "status")
        self.assertNotIn("/Users/example", json.dumps(bad))
        self.add("hooks-list")
        failed = titles.settings({"action":"load"})
        self.assertEqual(failed["cliIssues"][-1], dict(code="unsupported", source="PATH",
                                                      version="0.107.0", api="hooks/list"))
        self.assertIn("更新", failed["warning"])
        self.assertEqual(failed["trust"], "unknown")
        self.assertFalse(titles.CONFIG.exists())

    def test_only_explicit_assessment_can_report_revocation(self):
        stopped = self.add("stopped")
        brew = self.home / "Caskroom/codex/0.107.0/codex"
        brew.parent.mkdir(parents=True)
        stopped.rename(brew)
        stopped.symlink_to(brew)
        with patch.object(runtime.subprocess, "run") as assess:
            assess.return_value.stdout = b""
            assess.return_value.stderr = b"rejected"
            issue, = titles.settings({"action":"load"})["cliIssues"]
            self.assertEqual(issue, dict(code="launch", source="Homebrew", version="0.107.0", api=""))
            assess.return_value.stderr = b"CSSMERR_TP_CERT_REVOKED"
            self.assertIn("吊销", titles.settings({"action":"load"})["warning"])

    def test_timeout_does_not_block_second_candidate(self):
        self.add("hang")
        working = self.add("working")
        timeout = runtime.startup_timeout
        with patch.object(runtime, "startup_timeout", side_effect=lambda p, s: timeout(p, .35)):
            with titles.Server() as server:
                self.assertEqual(server.cli, str(working))
            self.paths.pop()
            self.assertEqual(titles.settings({"action":"load"})["cliIssues"][0]["code"], "timeout")
