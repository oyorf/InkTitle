"""Desktop cache fixture. Nothing here reads or writes the daily Codex home."""
import json
from pathlib import Path
import sqlite3
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
from uuid import uuid4

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "plugins/ink-title"))
import panel
import sidebar
import titles as m


class Desktop:
    def __init__(self):
        self.rows = {}
        self.writes = []
        self.fail = False

    def thread(self, tid):
        return self.rows[tid].copy()

    def turns(self, tid, limit=1):
        return [dict(id=self.rows[tid]["turn"], status=self.rows[tid]["turnStatus"])]

    def call(self, method, **kw):
        if method == "thread/list":
            assert kw["currentAccountOnly"] and not kw["archived"]
            row = self.thread(kw["includedThreadIds"][0])
            return {"data": [] if row.get("archived") else [row]}
        assert method == "thread/name/set"
        if self.fail:
            raise RuntimeError("simulated failure")
        tid, name = kw["threadId"], kw["name"]
        self.writes.append((tid, name))
        self.rows[tid]["name"] = name
        with (m.HOME / "session_index.jsonl").open("a") as f:
            print(json.dumps(dict(id=tid, thread_name=name, updated_at=str(uuid4()))), file=f)


class Sidebar(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        data = root / "ink-title"
        location = patch.multiple(m, HOME=root, DATA=data, CONFIG=data / "rules.json",
                                  LEGACY_DATA=root / "thread-titles")
        location.start()
        self.addCleanup(location.stop)
        self.desktop = Desktop()
        server = patch.object(m, "Server")
        server.start().return_value.__enter__.return_value = self.desktop
        self.addCleanup(server.stop)
        self.db = root / "sqlite/codex.db"
        self.db.parent.mkdir()
        self.conn = sqlite3.connect(self.db)
        self.addCleanup(self.conn.close)
        self.conn.execute("""CREATE TABLE local_thread_catalog(
            thread_id TEXT, display_title TEXT, observation_sequence INTEGER DEFAULT 1,
            host_id TEXT DEFAULT 'local', originator TEXT DEFAULT 'Codex Desktop',
            source_kind TEXT DEFAULT 'vscode', missing_candidate INTEGER DEFAULT 0)""")
        self.tid = self.add("Old", "New")
        self.ok = self.add("Other", "Visible")
        self.observe(self.ok, "Visible")
        self.desktop.writes.clear()

    def add(self, before, after):
        tid = str(uuid4())
        self.desktop.rows[tid] = dict(id=tid, source="vscode", originator="Codex Desktop", threadSource="user",
                                      turn=str(uuid4()), turnStatus="completed")
        self.desktop.call("thread/name/set", threadId=tid, name=before)
        self.conn.execute("INSERT INTO local_thread_catalog(thread_id,display_title) VALUES(?,?)", (tid,before))
        self.conn.commit()
        result = m.apply_batch(self.desktop, [{"id":tid, "expected":before, "title":after}])
        self.assertTrue(result["results"][0]["ok"])
        return tid

    def observe(self, tid, name):
        with self.conn:
            self.conn.execute("UPDATE local_thread_catalog SET display_title=?, "
                              "observation_sequence=observation_sequence+1 WHERE thread_id=?", (name,tid))

    def selection(self):
        result = sidebar.scan()
        self.assertTrue(result["available"])
        self.assertEqual([r["id"] for r in result["stale"]], [self.tid])
        return result["stale"]

    def click(self):
        return sidebar.start(self.selection())["requestId"]

    def test_one_mismatch_actual_echo_and_revision_ack(self):
        normal = m.state_path(self.ok).read_bytes()
        before = self.db.read_bytes()
        job = self.click()
        self.assertEqual(before, self.db.read_bytes())
        self.assertNotIn("New", sidebar._path().read_text())
        self.assertNotIn(self.ok, sidebar._path().read_text())
        self.assertTrue(sidebar.is_sync_message("sync_ink_title_sidebar " + job))
        self.assertEqual(m.hook({"hook_event_name":"UserPromptSubmit","prompt":"sync_ink_title_sidebar "+job},
                                self.desktop, m.rules()), {})
        step = panel.invoke("sync_ink_title_sidebar", {"requestId":job})["structuredContent"]
        self.assertEqual((step["threadId"], step["title"]), (self.tid, "New"))
        with self.assertRaises(ValueError):
            sidebar.advance(job)
        with self.assertRaises(ValueError):
            sidebar.advance(job, self.ok)
        self.desktop.call("thread/name/set", threadId=self.tid, name=step["title"])
        self.observe(self.tid, step["title"])
        result = sidebar.advance(job, self.tid)
        self.assertTrue(result["done"])
        self.assertEqual(result["confirmed"], 1)
        self.assertEqual(sidebar.advance(job), result)
        self.assertFalse(sidebar.scan()["stale"])
        self.assertFalse(m.name_changed(m.read(m.state_path(self.tid)), "New", list(m.name_events(self.tid))))
        self.assertEqual(normal, m.state_path(self.ok).read_bytes())
        self.assertEqual(self.desktop.writes, [(self.tid, "New")])

    def test_changed_after_click_never_claimed(self):
        job = self.click()
        self.desktop.call("thread/name/set", threadId=self.tid, name="Hand edit")
        self.desktop.call("thread/name/set", threadId=self.tid, name="New")
        self.assertEqual(sidebar.advance(job)["skipped"], 1)
        self.assertFalse(sidebar.scan()["stale"])

    def test_cache_recovered_before_action(self):
        job = self.click()
        self.observe(self.tid, "New")
        result = sidebar.advance(job)
        self.assertTrue(result["done"])
        self.assertEqual(result["skipped"], 1)
        self.assertNotIn("threadId", result)
        self.assertEqual(self.desktop.writes, [])

    def test_unknown_display_or_missing_row_is_not_a_repair(self):
        self.observe(self.tid, "Unknown title")
        self.assertFalse(sidebar.scan()["stale"])
        self.observe(self.tid, "Old")
        with self.conn:
            self.conn.execute("UPDATE local_thread_catalog SET missing_candidate=1 WHERE thread_id=?", (self.tid,))
        self.assertFalse(sidebar.scan()["stale"])

    def test_agent_created_chat_is_eligible_only_while_independent(self):
        row = self.desktop.rows[self.tid]
        row["threadSource"] = "agent_created_thread"
        self.assertTrue(m.desktop(row))
        self.selection()
        row["parentThreadId"] = self.ok
        self.assertFalse(m.desktop(row))
        self.assertFalse(sidebar.scan()["stale"])

    def test_different_cached_revision_before_click_skips_it(self):
        request = self.selection()
        self.observe(self.tid, "Old")
        self.assertTrue(sidebar.start(request)["done"])

    def test_preview_and_unrecognized_requests_cannot_add_chats(self):
        item = self.selection()[0]
        self.assertTrue(sidebar.start([dict(item,id=self.ok),dict(item,title="Injected")])["done"])
        job = sidebar.start([item,item])["requestId"]
        self.assertEqual(len(sidebar._load()["queue"]), 1)
        with self.assertRaises(ValueError):
            sidebar.start([item])
        with self.assertRaises(ValueError):
            sidebar.advance("unknown")
        with patch.object(sidebar.time, "time", return_value=10**12):
            with self.assertRaises(ValueError):
                sidebar.advance(job)
        self.assertEqual(self.desktop.writes, [])

    def test_no_implicit_enrollment(self):
        path = m.state_path(self.tid)
        original = m.read(path)
        for patch_state in ({"locked":True}, {"issued":False}, {"written":False}, {"name_revision":"old"},
                            {"pending":"new"}, {"ticket":"next"}, {"job":"running"}):
            m.save(path, {**original, **patch_state})
            self.assertFalse(sidebar.scan()["stale"])
        m.save(path, original)
        row = self.desktop.rows[self.tid]
        for field,value in (("archived", True), ("parentThreadId",self.ok), ("agentRole","review"),
                            ("turnStatus","inProgress"), ("name","Manual"), ("threadSource","subagent")):
            with patch.dict(row,{field:value}):
                self.assertFalse(sidebar.scan()["stale"])
        self.assertEqual(self.desktop.writes, [])

    def test_missing_or_incompatible_catalog_is_unavailable(self):
        self.conn.execute("DROP TABLE local_thread_catalog")
        self.conn.commit()
        self.assertFalse(sidebar.scan()["available"])
        self.conn.close()
        self.db.unlink()
        self.assertFalse(sidebar.scan()["available"])
        self.assertFalse(self.db.exists())

    def test_no_false_success_and_survives_late_echo(self):
        job = self.click()
        sidebar.advance(job)
        self.desktop.call("thread/name/set", threadId=self.tid, name="New")
        with patch.object(sidebar.time, "sleep"):
            result = sidebar.advance(job,self.tid)
        self.assertEqual(result["unconfirmed"],1)
        self.assertEqual(result["confirmed"],0)
        self.selection()

    def test_manual_edit_during_echo_not_adopted(self):
        job = self.click()
        sidebar.advance(job)
        old = m.state_path(self.tid).read_bytes()
        for name in ("New", "Hand edit", "New"):
            self.desktop.call("thread/name/set",threadId=self.tid,name=name)
        self.observe(self.tid,"New")
        self.assertEqual(sidebar.advance(job,self.tid)["unconfirmed"],1)
        self.assertEqual(m.state_path(self.tid).read_bytes(), old)

    def simulate_failed_write(self):
        path = m.state_path(self.tid)
        turn = self.desktop.rows[self.tid]["turn"]
        current = m.read(path)
        del current["issued"]
        m.save(path, dict(current,turn=turn))
        self.desktop.fail = True
        with self.assertRaises(RuntimeError):
            m.prepare(self.desktop, m.rules(), self.tid, turn, "Retry proposal")
        self.desktop.fail = False
        result = sidebar.scan()
        self.assertFalse(result["stale"])
        self.assertEqual(len(result["retry"]), 1)
        return result["retry"]

    def test_failed_write_is_a_separate_retry_not_a_sync(self):
        failures = self.simulate_failed_write()
        self.assertTrue(sidebar.start(failures)["done"])
        self.assertEqual(sidebar.retry(failures), {"saved":1})
        self.assertEqual(sidebar.retry(failures), {"saved":0})
        self.assertEqual(self.desktop.writes, [(self.tid, "Retry proposal")])
        self.selection()

    def test_failed_write_newer_turn_never_retried(self):
        failures = self.simulate_failed_write()
        self.desktop.rows[self.tid]["turn"] = str(uuid4())
        self.assertEqual(sidebar.retry(failures), {"saved":0})
        self.assertEqual(self.desktop.writes, [])
