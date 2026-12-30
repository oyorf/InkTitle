"""Offline protocol checks. Never invoke a real account, hook or model."""
from copy import deepcopy
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from uuid import uuid4

import live
import report


class Protocol(unittest.TestCase):
    def test_tail_stats_not_extrapolated(self):
        self.assertEqual(report.stats([4, 2, None, 5, 3])["p50"], 3.5)
        self.assertNotIn("p95", report.stats(range(12)))
        self.assertNotIn("p99", report.stats(range(99)))
        self.assertEqual(report.stats(range(1, 121))["p99"], 119)

    def test_titles(self):
        row = dict(title="🔢 算术｜计算2+3", before="登录")
        case = next(c for c in report.CASES if c["key"] == "math")
        write = dict(title=row["title"])
        self.assertTrue(report.score(case, row, [write]))
        self.assertFalse(report.score(case, row, [write, write]))
        self.assertFalse(report.score(case, row, []))
        self.assertFalse(report.score(dict(expect="keep"), row, []))
        manual = report.CASES[-1]
        self.assertTrue(report.score(manual, dict(title=manual["manual"]), []))
        self.assertFalse(report.score(manual, dict(title=manual["manual"]), [write]))

    def test_refuses_unrelated_or_extra_turns(self):
        tid = str(uuid4())
        with patch.object(live.m, "Server") as wrap:
            server = wrap.return_value.__enter__.return_value
            server.thread.return_value = dict(id=tid, originator="Codex Desktop",source="vscode",
                                              threadSource="agent_created_thread",preview="Other")
            with self.assertRaises(SystemExit):
                live.preflight(tid, Path("."), [])
            server.thread.return_value["preview"] = live.CASES[0]["prompt"]
            server.turns.return_value = [dict(status="completed")] * 3
            with self.assertRaises(SystemExit):
                live.preflight(tid, Path("."), [])
            server.call.assert_not_called()

    def test_suite_is_scoped(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(live,"drive") as run, \
             patch.object(live.time,"sleep"), patch.object(live.m,"VERSION","test"), \
             patch.object(live.subprocess,"Popen") as popen:
            observer = popen.return_value
            observer.poll.return_value = None
            observer.wait.return_value = 0
            folder = Path(tmp)
            tid = str(uuid4())
            live.run_suite(folder, tid)
            self.assertEqual([call.args[1] for call in run.call_args_list], [1,12,13])
            self.assertEqual((folder/"thread").read_text().strip(), tid)
            self.assertTrue((folder/"finish").exists())
            with self.assertRaises(SystemExit):
                live.run_suite(folder, str(uuid4()))
            self.assertEqual(popen.call_count, 1)

    def test_settings_mismatch(self):
        a = dict(protocol=1, environment=dict(cli="one"))
        b = deepcopy(a)
        b["environment"]["cli"] = "two"
        with self.assertRaisesRegex(ValueError,"unmatched condition"):
            report.compare(a,b)


if __name__ == "__main__":
    unittest.main()
