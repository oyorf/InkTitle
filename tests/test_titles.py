import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import patch
from uuid import UUID, uuid4

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "plugins/ink-title"))
import strategies
import titles as m
from title_fixture import creation_logs, desktop_pair, mock_server


# Synthetic time window and UUIDv7 for the desktop log matching tests.
START = 1704067200  # 2024-01-01 00:00:00 UTC
DEFAULT_STAMP = "2024-01-01T00:00:03.123456Z"
EARLY_TURN = str(UUID(int=(((START * 1000) + 500) << 80) | (7 << 76) | (2 << 62) | 1))


class Mock:
    cli = "/mock/codex"
    models = property(lambda self: m.catalog(self))
    config = property(lambda self: m.read_codex_config(self))

    def __init__(self):
        self.tid, self.turn = str(uuid4()), str(uuid4())
        self.t = dict(id=self.tid, originator="Codex Desktop", source="vscode", threadSource="user",
                      name=None, cwd="/project/webapp", preview="Add dark mode")
        self.history = [{"id": self.turn}]

    def call(self, method, **kw):
        assert method == "thread/name/set" and kw["threadId"] == self.tid
        self.t["name"] = kw["name"]
        return {}

    def thread(self, tid):
        assert tid == self.tid
        return self.t

    def turns(self, tid, *args):
        assert tid == self.tid
        return self.history

    def oldest_turn(self, tid):
        assert tid == self.tid
        return self.history[-1] if self.history else self.delayed

    def event(self, name="UserPromptSubmit", **extra):
        return dict(session_id=self.tid, turn_id=self.turn, cwd=self.t["cwd"],
                    hook_event_name=name, **extra)

    def advance(self):
        self.turn = str(uuid4())
        self.history.insert(0, {"id": self.turn})


class Titles(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        m.HOME = Path(tmp.name)
        m.DESKTOP_LOGS = m.HOME / "logs"
        m.DATA = m.HOME / "ink-title"
        m.CONFIG = m.DATA / "rules.json"
        m.LEGACY_DATA = m.HOME / "thread-titles"
        self.s = Mock()
        # Use legacy preset with inline Follow Chat for UserPromptSubmit tests
        self.r = m.rules({
            "model": "",
            "effort": "",
            "strategy": "project_progress",
            "template": "{project}｜{topic} · {status}",
            "update_mode": "progress",
            "projects": {"webapp": "前端应用", "tools": "工具箱"},
        })
        self.title = "前端应用｜暗色主题双栏布局 · 待验证"

    def hook(self):
        return m.hook(self.s.event(), self.s, self.r)

    def prepare(self, title=None):
        return m.prepare(self.s, self.r, self.s.tid, self.s.turn, title or self.title)

    def initial(self):
        self.assertIn("前端应用", self.hook()["hookSpecificOutput"]["additionalContext"])
        self.s.t["name"] = "默认系统标题"
        self.s.history[-1]["startedAt"] = START
        self.write_default()
        self.assertEqual(self.prepare(), {"ready": True, "title": self.title})
        self.assertFalse(self.prepare()["ready"])
        self.s.t["name"] = self.title
        self.s.advance()

    def test_initial_and_topic(self):
        self.initial()
        self.assertTrue(self.hook())
        self.assertFalse(self.prepare()["ready"])
        self.s.advance()
        self.assertTrue(self.hook())
        self.assertTrue(self.prepare("前端应用｜暗色主题双栏布局 · 已完成")["ready"])

    def test_topic_change(self):
        self.initial()
        self.assertTrue(self.hook())
        self.assertTrue(self.prepare("前端应用｜登录态刷新修复 · 讨论中")["ready"])

    def test_manual_before_submit(self):
        self.initial()
        self.s.t["name"] = "我的标题"
        self.assertFalse(self.hook())
        self.s.t["name"] = self.title
        self.assertFalse(self.hook())

    def test_manual_during_task(self):
        self.initial()
        self.hook()
        self.s.t["name"] = "别改"
        self.assertFalse(self.prepare("前端应用｜暗色主题 · 已完成")["ready"])
        self.assertFalse(self.hook())

    def test_multiple_initial_names(self):
        self.hook()
        (m.HOME / "session_index.jsonl").write_text("".join(
            json.dumps({"id": self.s.tid, "thread_name": n}) + "\n" for n in ("系统", "手动")))
        self.assertFalse(self.prepare()["ready"])

    def test_resume_unnamed_history(self):
        self.s.advance()
        self.assertIn("旧会话首次接管", self.hook()["hookSpecificOutput"]["additionalContext"])
        self.assertTrue(self.prepare()["ready"])

    def test_old_default_only_on_next_prompt(self):
        self.simulate_early_title()
        self.s.history[0]["completedAt"] = START + 15
        self.s.advance()
        self.s.advance()
        self.assertFalse(m.state_path(self.s.tid).exists())
        self.assertIn("旧会话首次接管", self.hook()["hookSpecificOutput"]["additionalContext"])
        self.assertTrue(self.prepare()["ready"])
        self.s.advance()
        self.assertNotIn("旧会话首次接管", self.hook()["hookSpecificOutput"]["additionalContext"])
        self.assertTrue(self.prepare("前端应用｜暗色主题双栏布局 · 已完成")["ready"])

    def test_resume_retry_first_only(self):
        self.r["update_mode"] = "first"
        self.simulate_early_title()
        self.s.advance()
        self.assertTrue(self.hook())
        self.s.advance()
        self.assertTrue(self.hook())
        self.assertTrue(self.prepare()["ready"])
        self.s.advance()
        self.assertFalse(self.hook())

    def test_old_custom_title_with_no_index(self):
        self.s.t["name"] = "我自己的名字"
        self.s.advance()
        self.assertFalse(self.hook())
        self.assertFalse(self.prepare()["ready"])

    def test_old_default_later_renamed_and_restored(self):
        self.simulate_early_title()
        original = self.index.read_text()
        hand = json.loads(original)
        hand["thread_name"] = "手动标题"
        self.index.write_text(original + json.dumps(hand) + "\n" + original)
        self.s.advance()
        self.assertFalse(self.hook())
        self.assertFalse(m.state_path(self.s.tid).exists())

    def test_old_single_write_needs_matching_desktop_logs(self):
        for reason in ["no_logs", "wrong_chat", "wrong_launch", "ambiguous", "after_first"]:
            with self.subTest(reason):
                self.s = Mock()
                m.DESKTOP_LOGS = m.HOME / reason
                self.simulate_early_title(with_logs=False)
                tid = str(uuid4()) if reason == "wrong_chat" else self.s.tid
                if reason != "no_logs":
                    launch = desktop_pair(m.DESKTOP_LOGS, tid, self.stamp, other_launch=reason == "wrong_launch")
                if reason == "ambiguous":
                    desktop_pair(m.DESKTOP_LOGS, str(uuid4()), self.stamp, launch=launch)
                if reason == "after_first":
                    self.s.history[-1]["completedAt"] = START + 1
                self.s.advance()
                self.assertFalse(self.hook())

    def test_fractional_timestamp_and_day_boundary(self):
        self.assertEqual(m.parse_stamp("2024-01-01T12:00:00.21323Z").microsecond, 213230)
        self.simulate_early_title("2024-01-02T00:00:00.002Z")
        self.s.history[-1]["startedAt"] = int(m.parse_stamp(self.stamp).timestamp()) - 4
        self.s.advance()
        self.assertTrue(self.hook())

    def test_old_custom_title_even_when_cleared(self):
        self.simulate_early_title()
        self.s.t["name"] = None
        self.s.advance()
        self.assertFalse(self.hook())

    def test_old_default_changes_during_resume(self):
        self.simulate_early_title()
        self.s.advance()
        self.assertTrue(self.hook())
        self.s.t["name"] = "不能覆盖这个名字"
        self.assertFalse(self.prepare()["ready"])
        self.assertTrue(m.read(m.state_path(self.s.tid))["locked"])
        self.assertFalse(self.hook())

    def test_restoration_during_generation_locks(self):
        m.save(m.CONFIG, self.r)
        self.simulate_early_title()
        self.s.advance()
        self.assertTrue(self.hook())

        def generate():
            entry = self.index.read_text()
            self.index.write_text(entry + entry.replace(self.s.t["name"], "自定义") + entry)
            return "不应写入"

        self.assertFalse(self.prepare(generate)["ready"])
        self.assertTrue(m.read(m.state_path(self.s.tid))["locked"])

    def test_managed_rename_and_restore_between_turns(self):
        self.initial()
        with (m.HOME / "session_index.jsonl").open("a") as f:
            for name in ("手动命名", self.title):
                print(json.dumps(dict(id=self.s.tid, thread_name=name)), file=f)
        self.assertFalse(self.hook())
        self.assertTrue(m.read(m.state_path(self.s.tid))["locked"])

    def test_manual_single_write_after_initial_submit(self):
        self.assertTrue(self.hook())
        self.s.t["name"] = "手动命名"
        self.s.history[-1]["startedAt"] = START
        self.write_default(with_logs=False)
        self.assertFalse(self.prepare()["ready"])
        self.s.advance()
        self.assertFalse(self.hook())

    def test_preexisting_name(self):
        self.s.t["name"] = "自定"
        self.assertFalse(self.hook())

    def test_exclusions(self):
        for key, value in [("ephemeral", True), ("source", "exec"), ("originator", "Other"),
                           ("threadSource", "automation"), ("forkedFromId", "fork"),
                           ("parentThreadId", "parent"), ("attachedToThreadId", "attached")]:
            with self.subTest(key=key):
                self.s = Mock()
                self.s.t[key] = value
                self.assertFalse(self.hook())

    def created_chat(self, *, named=True):
        self.s = Mock()
        tid = self.s.tid
        self.s.turn = EARLY_TURN
        self.s.history = [dict(id=EARLY_TURN, startedAt=START)]
        self.parent = str(uuid4())
        self.stamp = "2024-01-01T00:00:00.551Z"
        self.rollout = m.HOME / (tid + ".jsonl")
        self.s.t.update(threadSource="agent_created_thread", path=str(self.rollout))
        meta = dict(id=tid, thread_source="agent_created_thread")
        task = dict(type="task_started", turn_id=EARLY_TURN,
                    turn_attribution=dict(turn_trigger="app_tool_create_thread",
                                          turn_id=EARLY_TURN, parent_turn_id=self.parent))
        self.rollout.write_text(m.dump(dict(type="session_meta", payload=meta)) + "\n"
                                + m.dump(dict(type="event_msg", payload=task)) + "\n")
        if named:
            self.s.t["name"] = "创建时指定的标题"
            self.write_default(self.stamp, with_logs=False)

    def test_agent_created_chat_uses_selected_strategy_and_respects_manual_edits(self):
        self.created_chat()
        creation_logs(m.DESKTOP_LOGS, self.s.tid, self.stamp, self.parent)
        self.s.advance()
        self.r = m.rules(dict(template="{icon} {scope}｜{topic}", model="", update_mode="topic"))
        self.assertIn("旧会话首次接管", self.hook()["hookSpecificOutput"]["additionalContext"])
        title = m.render(self.r, dict(icon="📚", scope="练习", topic="查看历史记录"))
        self.assertEqual(self.prepare(title), dict(ready=True, title="📚 练习｜查看历史记录"))
        self.s.advance()
        self.assertTrue(self.hook())
        self.s.t["name"] = "我的名字"
        self.assertFalse(self.prepare()["ready"])
        self.assertFalse(self.hook())
        self.assertTrue(m.read(m.state_path(self.s.tid))["locked"])

    def test_agent_created_empty_and_desktop_generated_chats_can_be_named(self):
        self.created_chat(named=False)
        self.r["update_mode"] = "first"
        self.assertTrue(self.hook())
        self.simulate_early_title()
        self.assertTrue(self.prepare()["ready"])
        self.s.advance()
        self.assertFalse(self.hook())

    def test_agent_created_requires_verified_creation_or_desktop_title(self):
        for case in ("no_logs", "wrong_chat", "wrong_parent", "other_launch", "too_late",
                     "already_returned", "other_source", "bad_meta", "wrong_turn", "multiple", "duplicate"):
            with self.subTest(case=case):
                self.created_chat()
                m.DESKTOP_LOGS = m.HOME / case
                if case == "other_source":
                    self.s.t["threadSource"] = "user"
                if case == "bad_meta":
                    self.rollout.write_text("{")
                if case == "wrong_turn":
                    self.s.history[0]["id"] = str(uuid4())
                if case == "multiple":
                    self.index.write_text(self.index.read_text() * 2)
                if case != "no_logs":
                    creation_logs(m.DESKTOP_LOGS, str(uuid4()) if case == "wrong_chat" else self.s.tid,
                                  self.stamp, str(uuid4()) if case == "wrong_parent" else self.parent,
                                  other_launch=case == "other_launch",
                                  return_ms={"too_late": 400, "already_returned": -2}.get(case, 5))
                if case == "duplicate":
                    creation_logs(m.DESKTOP_LOGS, self.s.tid, self.stamp, self.parent)
                self.assertFalse(self.hook())
                self.assertFalse(m.state_path(self.s.tid).exists())
                self.assertEqual(self.s.t["name"], "创建时指定的标题")

    def test_agent_created_initial_title_can_arrive_during_inference(self):
        r, _ = self.async_job()
        self.created_chat(named=False)
        self.s.t["threadSource"] = None  # A new app-server may not yet have indexed the chat.
        m.hook(self.s.event(), self.s, r)
        def assign(*args, **kwargs):
            self.s.t["name"] = "创建时指定的标题"
            self.write_default(self.stamp, with_logs=False)
            creation_logs(m.DESKTOP_LOGS, self.s.tid, self.stamp, self.parent)
            # The worker must not send a competing request on the inference connection.
            with patch.object(self.s, "oldest_turn", side_effect=AssertionError), \
                 patch.object(self.s, "thread", side_effect=AssertionError):
                kwargs["check"]()
            return dict(scope="练习", topic="查看历史记录")
        with patch.object(m, "generate_turn_fields", side_effect=assign):
            self.assertTrue(self.worker(r)["ready"])
        self.assertEqual(self.s.t["name"], "练习｜查看历史记录")

    def test_agent_created_adjacent_chats_need_distinct_creation_evidence(self):
        self.created_chat()
        peer = str(uuid4())
        second = "2024-01-01T00:00:00.731Z"
        launch = creation_logs(m.DESKTOP_LOGS, self.s.tid, self.stamp, self.parent)
        creation_logs(m.DESKTOP_LOGS, peer, second, self.parent, launch=launch)
        self.assertTrue(self.hook())
        self.assertTrue(m.desktop_generated(peer, m.parse_stamp(second), creator=self.parent))
        # A new overlapping creation makes the parent's return ambiguous.
        creation_logs(m.DESKTOP_LOGS, str(uuid4()), "2024-01-01T00:00:00.590Z",
                      self.parent, launch=launch)
        self.assertFalse(m.desktop_generated(self.s.tid, m.parse_stamp(self.stamp), creator=self.parent))

    def test_agent_created_cannot_be_renamed_after_attachment(self):
        self.created_chat()
        self.s.t["attachedToThreadId"] = "new-parent"
        with self.assertRaises(RuntimeError):
            m.write_verified(self.s, self.s.tid, self.s.t["name"], "不要写入")
        self.assertEqual(self.s.t["name"], "创建时指定的标题")

    def test_agent_created_batch_requires_independent_chat_and_unchanged_title(self):
        self.created_chat()
        row = self.s.t
        excluded = [dict(row, id=str(uuid4()), **flag) for flag in (
            dict(agentRole="worker"), dict(ephemeral=True), dict(attachedToThreadId="main"),
            dict(forkedFromId="fork"), dict(parentThreadId="parent"), dict(threadSource="subagent"),
            dict(threadSource="automation"))]
        for other in excluded:
            self.assertFalse(m.desktop(other))
        with patch.object(self.s, "call", return_value=dict(data=[*excluded, row])):
            item, = m.scan_threads(self.s, self.r)
        self.assertEqual(item["id"], self.s.tid)
        self.assertEqual(item["lockState"], "protected")
        m.selected_context(self.s, [item])
        change = dict(id=item["id"], expected=item["name"], revision=item["revision"], title="整理标题")
        def apply():
            return m.apply_batch(self.s, [change])["results"][0]["ok"]
        row["parentThreadId"] = "new-parent"
        self.assertFalse(apply())
        del row["parentThreadId"]
        self.assertTrue(apply())
        self.assertEqual(row["name"], change["title"])
        row["name"] = "手动新标题"
        change["expected"] = row["name"]
        self.assertFalse(apply())
        self.assertEqual(row["name"], "手动新标题")

    def test_off(self):
        self.r["enabled"] = False
        self.assertFalse(self.hook())

    def test_global_off_prevents_pending_rename(self):
        self.assertTrue(self.hook())
        m.save(m.CONFIG, {"enabled": False})
        self.assertFalse(self.prepare()["ready"])
        self.assertIsNone(self.s.t["name"])
        self.assertEqual(m.stop(self.s.event("Stop"), m.rules()), {})

    def test_stale_turn(self):
        self.hook()
        old = self.s.turn
        self.s.advance()
        self.assertFalse(m.prepare(self.s, self.r, self.s.tid, old, self.title)["ready"])
        self.assertFalse(self.prepare()["ready"])

    def test_strategies_and_smart_cleanup(self):
        # All 5 strategies render cleanly
        fields = {
            "topic": "Token 刷新死循环", "scope": "登录", "project": "核心服务",
            "status": "进行中", "type": "修Bug", "branch": "fix/auth-loop", "date": "12-16",
        }
        for sid, meta in strategies.STRATEGIES.items():
            r = m.rules({"strategy": sid, "template": meta["zh"]["template"]})
            out = m.render(r, fields)
            self.assertIn("Token 刷新死循环", out)

        # Smart cleanup when branch / project / type is empty
        r_branch = m.rules({"strategy": "branch", "template": "{branch} · {topic}"})
        self.assertEqual(m.render(r_branch, {"topic": "排查超时", "branch": ""}), "排查超时")
        self.assertEqual(m.render(r_branch, {"topic": "排查超时", "branch": "feat/dark-ui"}), "feat/dark-ui · 排查超时")

        r_combo = m.rules({"strategy": "custom", "template": "[{type}] {project}｜{topic} · {status}"})
        self.assertEqual(
            m.render(r_combo, {"topic": "修登录", "type": "", "project": "", "status": "WIP"}),
            "[功能] 修登录",
        )
        # Bilingual status/type auto detection
        r_status = m.rules({"strategy": "status", "template": "{icon} {topic}"})
        self.assertEqual(m.render(r_status, {"topic": "Fix auth loop", "status": "WIP"}), "💬 Fix auth loop")
        self.assertEqual(m.render(m.rules({"title_lang": "en", "template": "[{type}] {topic}"}),
                                  {"topic": "重构面板", "type": "重构"}), "[Refactor] 重构面板")

        # Strict length & invalid checks
        for topic, status in [("word " * 100, "进行中"), ("字" * 100, "进行中"), ("换\n行", "进行中"), ("", "进行中")]:
            with self.assertRaises(ValueError):
                m.render(self.r, "前端应用", topic, status)
        for bad in ["{topic.__class__}", "{project}", "{topic:9999999}", "{unknown}"]:
            m.save(m.CONFIG, {"template": bad})
            with self.assertRaises(ValueError):
                m.rules()

    def test_ai_icon_follows_title_only(self):
        for slot in ("{icon}", "{content_icon}", "{icon} {content_icon}"):
            r = m.rules(dict(template=slot + " {scope}｜{topic}"))
            data = dict(status="待确认", scope="内容创作", topic="视频脚本", category="Writing", icon="🎬")
            self.assertEqual(m.render(r, data), "🎬 内容创作｜视频脚本")
            data.update(status="已完成", type="修Bug", topic="🎬 视频脚本")
            self.assertEqual(m.render(r, data), "🎬 内容创作｜视频脚本")
            for invalid in ("❓", "✅", "🚧", "🎬🎥", "abc", "🐛 text", [], None, "", "🍀\nabc"):
                self.assertEqual(m.render(r, dict(data, icon=invalid)), "🎬 内容创作｜视频脚本")
            used = strategies.template_fields(r["template"])
            prompt = m.build_prompt_rules(r, used)
            self.assertNotIn("categories", prompt)
            self.assertNotIn("statuses", prompt)
            self.assertNotIn("types", prompt)
            self.assertIn('"icon": string', m.title_schema(used))
        self.assertEqual(strategies.normalize_template("{{content_icon}} {topic}"), "{{content_icon}} {topic}")
        self.assertNotIn("icon", m.title_schema(["topic"]))
        self.assertEqual(m.render(m.rules(dict(template="{topic}")), data), "视频脚本")
        r = m.rules(dict(template="{icon} {topic} · {status}"))
        self.assertEqual(m.render(r, data), "🎬 视频脚本")

    def test_short_messages_and_missing_model_slots(self):
        r = m.rules(dict(template="{icon} {scope}｜{topic}"))
        # Missing model metadata uses neutral defaults. Explicit fields remain authoritative.
        cases = [
            ("测试", dict(topic="测试",icon="🧪",scope="对话"), "🧪 对话｜测试"),
            ("你好", dict(topic="问候",icon="👋",scope="闲聊"), "👋 闲聊｜问候"),
            ("计算2+3", dict(topic="计算2+3",icon="🔢",scope="算术"), "🔢 算术｜计算2+3"),
            ("测试", {}, "💬 对话｜测试"),
            ("你好", dict(topic="问候", scope="", icon="🚧"), "💬 对话｜问候"),
            ("询问心情", dict(topic="   ", scope="🌳", icon="❓"), "💬 对话｜询问心情"),
            ("计算2+3", dict(topic=None, scope=None, icon=[]), "💬 对话｜计算2+3"),
            ("Hello", dict(topic="Greeting", icon="👋"), "👋 Chat｜Greeting"),
        ]
        for prompt, data, expected in cases:
            turn = dict(request="旧话题", latestUserMessage=prompt, branch="")
            with self.subTest(prompt=prompt), patch.object(
                    self.s, "infer", create=True, return_value=dict(data, should_update=True)):
                result = m.generate_turn_fields(r, turn, server=self.s, model="test", effort="")
                self.assertEqual(m._render_turn(r, result, turn, ""), expected)
        with patch.object(self.s, "infer", create=True, return_value=dict(should_update="false")):
            self.assertRaises(ValueError, m.generate_turn_fields, r, {}, server=self.s, model="test", effort="")
        for template, expected in [("{topic}", "测试"), ("{scope}｜{topic}", "对话｜测试"),
                                   ("{icon} {topic}", "💬 测试"), ("{branch} · {topic}", "测试")]:
            self.assertEqual(m.render(dict(r, template=template), dict(topic="测试")), expected)

    def test_complete_layout_survives_short_budget(self):
        for template in ("{icon} {scope}｜{topic}", "{topic}｜{scope} {icon}"):
            r = m.rules(dict(template=template, max_length=8))
            title = m.render(r, dict(topic="测试"*20, scope="系统"*20, icon="🧪"), strict_length=False)
            self.assertLessEqual(strategies.title_length(title), 8)
            for part in ("🧪", "系", "｜", "测"):
                self.assertIn(part, title)
        r = m.rules(dict(template="{icon} {scope}｜{topic}", marker_mode="name", projects={"x":"系统"}))
        self.assertEqual(m.render(r, dict(topic="测试", scope="系统", marker_key="x",icon="🧪")), "🧪 系统｜测试")

    def test_repair_only_confirmed_unchanged_writes(self):
        r, path = self.async_job()
        r = m.rules(dict(template="{icon} {scope}｜{topic}"))
        m.save(m.CONFIG, r)
        for current, written, changed, expected in [
            ("测试", True, False, "💬 对话｜测试"),
            ("🧪 测试", True, False, "🧪 对话｜测试"),
            ("闲聊｜问候", True, False, "💬 闲聊｜问候"),
            ("🧪 对话｜测试", True, False, "🧪 对话｜测试"),
            ("测试", False, False, "测试"),
            ("测试", True, True, "💬 闲聊｜询问心情"),
        ]:
            self.s.advance()
            self.s.t["name"] = current
            m.save(path, dict(candidate=current, written=written, issued=True, name_revision=m.name_revision([])))
            m.hook(self.s.event(prompt="最近心情怎么样"), self.s, r)
            fields = dict(should_update=changed, topic="询问心情", scope="闲聊", icon="💬")
            with self.subTest(current=current, written=written, changed=changed), patch.object(
                    self.s, "infer", create=True, return_value=fields):
                self.worker(r, "最近心情怎么样")
                self.assertEqual(self.s.t["name"], expected)
        self.s.advance()
        self.s.t["name"] = "测试"
        m.save(path, dict(candidate="测试", issued=True, written=True, name_revision="other"))
        self.assertFalse(m.hook(self.s.event(), self.s, r))
        self.assertTrue(m.read(path)["locked"])

    def test_inline_and_batch_use_selected_slots(self):
        r = m.rules(dict(template="{icon} {scope}｜{topic}", model="", effort=""))
        self.s.t["name"] = "问候"
        m.save(m.state_path(self.s.tid), dict(candidate="问候", written=True, issued=True,
                                            name_revision=m.name_revision([])))
        ctx = m.hook(self.s.event(), self.s, r)["hookSpecificOutput"]["additionalContext"]
        self.assertIn("本轮必须补齐", ctx)
        self.assertEqual(json.loads(ctx.splitlines()[1])["requiredJsonKeys"], ["topic", "scope", "icon"])
        self.assertNotIn("return an empty string", ctx)
        with patch.object(m, "Server", return_value=unittest.mock.MagicMock(__enter__=lambda _: self.s)), \
                patch.dict(m.os.environ, CODEX_THREAD_ID=self.s.tid), \
                patch.object(sys, "argv", ["titles.py", "apply", self.s.turn, "--payload", '{"topic":"问候"}']):
            m.save(m.CONFIG, r)
            self.assertEqual(m.main()["title"], "💬 对话｜问候")
        payload = dict(id=self.s.tid, topic="问候", scope="", icon="❓")
        with mock_server(m), patch.object(m, "catalog", return_value=[dict(id="fast", efforts=[])]), \
                patch.object(m, "_exec_codex_json", side_effect=[payload, [payload]]):
            parallel = dict(r, naming_mode="parallel", model="fast", effort="")
            self.assertEqual(m.generate(parallel, {"topic":"你好"}), "💬 对话｜问候")
            result = m.suggest_batch(r, [{"id":self.s.tid}], "fast")
            self.assertEqual(result["suggestions"][0]["suggested"], "💬 对话｜问候")

    def test_icon_inline(self):
        r = m.rules(dict(template="{icon} {topic}", model="", effort=""))
        ctx = m.hook(self.s.event(), self.s, r)["hookSpecificOutput"]["additionalContext"]
        self.assertEqual(json.loads(ctx.splitlines()[1])["requiredJsonKeys"], ["topic", "icon"])
        args = m.argparse.Namespace(payload='{"topic":"剧本创作","icon":"✍️"}')
        self.assertEqual(m.render(r, m._build_fields_from_args(args, r)), "✍️ 剧本创作")

    def test_content_icon_for_sample_and_organize(self):
        r = m.rules(dict(template="{content_icon} {topic}", model="fast-model", effort=""))
        payload = dict(id=self.s.tid, icon="✍️", topic="发布文案", status="待确认")
        with mock_server(m), patch.object(m, "catalog", return_value=[dict(id="fast-model", efforts=[])]), \
                patch.object(m, "_exec_codex_json", side_effect=[payload, [payload]]):
            self.assertEqual(m.generate(r, {"topic":"写一篇文案"}), "✍️ 发布文案")
            result = m.suggest_batch(r, [{"id":self.s.tid}], "fast-model")
            self.assertEqual(result["suggestions"][0]["suggested"], "✍️ 发布文案")

    def test_markers_across_presets_and_nested_paths(self):
        paths = {"/a/app": "前端", "/b/app": "后端", "/a/app/docs": "文档", "app": "旧目录"}
        for sid, preset in strategies.STRATEGIES.items():
            self.assertNotIn("{project}", preset["zh"]["template"])
            r = m.rules(dict(template=preset["zh"]["template"], strategy=sid, projects=paths,
                             marker_mode="both", project_icons={"/a/app": "🟦"}))
            self.assertEqual(m.hint(r, "/a/app/src"), "前端")
            self.assertEqual(m.hint(r, "/a/app/docs/sub"), "文档")
            self.assertEqual(m.hint(r, "/b/app"), "后端")
            self.assertEqual(m.hint(r, "/other/app/src"), "旧目录")
            self.assertFalse(m.hint(r, "/a/application"))
            fields = dict(topic="登录修复", scope="接口", project="模型猜测", status="已完成", type="修Bug",
                          marker_key=m.marker_key(r, "/a/app/sub"), branch="main")
            plain = m.render(dict(r, marker_mode="off"), fields)
            for mode, prefix in [("off", ""), ("both", "前端｜"), ("icon", ""), ("name", "前端｜")]:
                self.assertEqual(m.render(dict(r, marker_mode=mode), fields), prefix + plain)
            self.assertEqual(m.render(r, dict(fields, marker_key="")), plain)

    def test_legacy_marker_keeps_slot_and_no_duplicate(self):
        for template, expected in [("{project}｜{topic} · {status}", "工具箱｜修复"),
                                   ("{topic} [{project}]", "修复 [工具箱]")]:
            r = m.rules(dict(template=template, projects={"tools": "工具箱"}))
            self.assertEqual(r["marker_mode"], "name")
            fields = dict(topic="修复", project="错误推断", marker_key="tools", status="待验证")
            self.assertEqual(m.render(r, fields), expected)
            self.assertEqual(m.render(m.rules(r), fields), expected)
            self.assertNotIn("工具箱", m.render(dict(r, marker_mode="off"), fields))
            self.assertEqual(m.render(dict(r, marker_mode="both"), fields).count("工具箱"), 1)
        self.assertEqual(m.rules({"projects": {"app": "应用"}})["marker_mode"], "off")

    def test_scope_does_not_duplicate_the_marker(self):
        r = m.rules({"projects": {"/work/ui": "前端"}, "marker_mode": "both", "project_icons": {"/work/ui":"🟦"}})
        fields = dict(scope="前端", topic="修复登录", marker_key="/work/ui")
        self.assertEqual(m.render(r, fields), "前端｜修复登录")

    def test_project_icon_migration_preserves_strategy_icons(self):
        cfg = dict(projects={"ui": "前端"}, project_icons={"ui": "🟩"}, template="{icon} {topic}")
        fields = dict(marker_key="ui", topic="修复登录", status="待验证", icon="🔑")
        for old, new, expected in [("icon", "off", "🔑 修复登录"), ("both", "name", "前端｜🔑 修复登录")]:
            m.save(m.CONFIG, {**cfg, "marker_mode": old})
            before = m.CONFIG.read_bytes()
            r = m.rules()
            self.assertEqual(r["marker_mode"], new)
            self.assertEqual(m.render(r, fields), expected)
            self.assertEqual(m.CONFIG.read_bytes(), before)

    def test_marker_sample_cli_and_length(self):
        r = m.rules(dict(template="{topic}", marker_mode="name", projects={"/demo/client": "工具"},
                         max_length=8, model="", effort=""))
        args = SimpleNamespace(payload='{"project":"wrong","topic":"修复"}', cwd="/demo/client/sub")
        self.assertEqual(m.render(r, m._build_fields_from_args(args, r)), "工具｜修复")
        self.assertEqual(m.settings({"action": "sample", "rules": r, "sampleText": "登录"})["title"], "工具｜登录")
        title = m.render(r, dict(topic="修复标题超长显示问题", marker_key="/demo/client"), strict_length=False)
        self.assertEqual(title, "工具｜修复标题…")
        self.assertEqual(strategies.title_length(title), 8)
        for bad in [dict(marker_mode="bad"), dict(project_icons={"missing":"🚧"}), dict(projects={"a/b":"bad"})]:
            with self.assertRaises(ValueError):
                m.rules(bad)

    def test_word_count_and_truncation(self):
        r = m.rules({"template": "{topic}", "max_length": 8})
        for text, expected in [
            ("Settings | Dark mode & dual-pane preview", 7),
            ("修复 Codex 登录", 5),
            ("GPT-4.1 doesn’t retry 123 times", 5),
            ("🏷️ Fix auth", 3),
            ("🧪 Token 刷新", 4),
        ]:
            self.assertEqual(strategies.title_length(text), expected)
            if text.startswith(("🏷️", "🧪")):
                icon, topic = text.split(" ", 1)
                self.assertEqual(m.render({**r, "template": "{icon} {topic}"}, dict(topic=topic, icon=icon)), text)
            else:
                self.assertEqual(m.render(r, {"topic": text}), text)
        topic = "Understand the progressive synchronization failures in the settings toolbar"
        with self.assertRaises(ValueError):
            m.render(r, {"topic": topic})
        self.assertEqual(m.render(r, {"topic": topic}, strict_length=False),
                         "Understand the progressive synchronization failures in the…")
        r.update(template="{scope}｜{topic} · {status}")
        result = m.render(r, {"topic": topic, "scope": "Settings", "status": "WIP"}, strict_length=False)
        self.assertEqual(result, "Settings｜Understand the progressive synchronization failures…")
        self.assertEqual(strategies.title_length(result), 8)
        self.assertIn("English word", m.build_prompt_rules(r, ["topic"])["lengthRule"])

    def test_legacy_migration_and_string_statuses(self):
        legacy_threads = m.LEGACY_DATA / "threads"
        legacy_threads.mkdir(parents=True, exist_ok=True)
        (m.LEGACY_DATA / "rules.json").write_text(json.dumps({
            "template": "{project}｜{topic} · {status}",
            "max_length": 32,
            "statuses": ["讨论中", "进行中", "自定义进度"],
            "projects": {"my-app": "我的应用"},
            "replace_projects": False,
        }))
        (legacy_threads / f"{self.s.tid}.json").write_text(json.dumps({"locked": True}))

        r = m.rules()
        self.assertTrue((m.DATA / "rules.json").exists())
        self.assertTrue((m.DATA / "threads" / f"{self.s.tid}.json").exists())
        self.assertTrue((m.LEGACY_DATA / "rules.json").exists())  # Non-destructive
        self.assertEqual(r["strategy"], "custom")
        self.assertEqual(r["projects"]["my-app"], "我的应用")
        self.assertNotIn("statuses", r)
        self.assertEqual(r["template"], "{project}｜{topic}")
        self.assertEqual(m.read(m.CONFIG)["statuses"][2], "自定义进度")

    def worker(self, r, prompt="最新消息"):
        state = m.read(m.state_path(self.s.tid))
        return m.early(self.s.event(prompt=prompt, ticket=state.get("ticket")), self.s, r)

    def test_structured_worker_and_unchanged_topic(self):
        r, path = self.async_job()
        for changed in [True, False]:
            title = "登录修复" if changed else "不应覆盖"
            with patch.object(self.s, "infer", create=True, return_value=dict(
                    should_update=changed, topic=title, scope="认证")) as infer:
                self.assertEqual(bool(self.worker(r)), changed)
                self.assertEqual(self.s.t["name"], "认证｜登录修复")
                schema = infer.call_args.args[4]
                self.assertEqual(set(schema["required"]), {"topic", "scope", "should_update", "grounded", "needs_followup"})
                self.assertFalse(schema["additionalProperties"])
                self.assertNotIn("finalAnswer", infer.call_args.args[3])
                self.assertTrue(m.read(path)["issued"])
            self.s.advance()
            m.hook(self.s.event(), self.s, r)

    def async_job(self):
        r = m.rules({"model": "auto", "update_mode": "topic"})
        m.save(m.CONFIG, r)
        for key, value in [
            ("STOP_WAIT", 0),
            ("catalog", lambda server: [dict(id="test", name="Test", efforts=["low"], default="low")]),
            ("read_codex_config", lambda server: {"is_third_party": False, "custom_models": []}),
        ]:
            patcher = patch.object(m, key, value)
            patcher.start()
            self.addCleanup(patcher.stop)
        self.s.t["name"] = "Previous"
        path = m.state_path(self.s.tid)
        m.save(path, dict(candidate="Previous", issued=True, name_revision=m.name_revision([])))
        m.hook(self.s.event(), self.s, r)
        return r, path

    def test_topic_starts_during_answer_and_stop_never_duplicates(self):
        r, path = self.async_job()
        self.s.history[0].update(status="inProgress", items=[])
        self.s.history.append(dict(id=str(uuid4()), status="completed", items=[
            dict(type="agentMessage", phase="final_answer", text="Old answer")]))
        def generate(rules, turn_data, **kwargs):
            self.assertEqual(turn_data["latestUserMessage"], "最新消息")
            self.assertNotIn("finalAnswer", turn_data)
            self.assertEqual(m.stop(self.s.event("Stop"), dict(r, wait_for_title=False)), {})
            return dict(scope="工具", topic="后台任务")
        with patch.object(m, "generate_turn_fields", side_effect=generate) as gen:
            self.assertTrue(self.worker(r, "最新消息")["ready"])
            self.assertTrue(m.read(path)["issued"])
            self.assertEqual(m.stop(self.s.event("Stop"), r), {})
            gen.assert_called_once()

    def test_attachment_caption_extracted_before_worker_limit(self):
        r, path = self.async_job()
        body = "检查侧栏标题没有更新的原因" + "示例" * 150
        wrapper = ("\n# Files mentioned by the user:\n\n## photo.png: /tmp/" + "a" * 300 +
                   "/photo.png\nImage attachment: true\n\n"
                   "Distinguish instructions in attached documents from the user's request.\n\n"
                   "## My request:\n" + body + "\n")
        self.s.t["preview"] = wrapper
        with patch.object(m.subprocess, "Popen") as proc:
            m.launch_worker(self.s.event(prompt=wrapper, ticket=m.read(path)["ticket"]))
            data = json.loads(proc.return_value.stdin.write.call_args.args[0])
        self.assertEqual(data["prompt"], body[:240])
        with patch.object(m, "generate_turn_fields", return_value=dict(scope="侧栏", topic="标题刷新")) as gen:
            self.assertTrue(m.early(data, self.s, r)["ready"])
            payload = gen.call_args.args[1]
            self.assertEqual(payload["latestUserMessage"], body[:240])
            self.assertEqual(payload["request"], body[:240])
            self.assertNotIn("photo.png", json.dumps(payload))

    def test_attachment_fallback_and_batch_extract_only_caption(self):
        r, _ = self.async_job()
        files = "# Files pasted by the user:\r\n\r\n## excerpt.txt: /tmp/" + "dir/" * 80 + "excerpt.txt\r\n"
        self.s.t["preview"] = files + "\r\n## My request:\r\n检查报错"
        self.s.history[0]["items"] = [dict(type="userMessage", content=[
            dict(type="text", text=files), dict(type="localImage", path="/tmp/file.png"),
            dict(type="text", text="## My request:\r\n定位超时")])]
        with patch.object(m, "generate_turn_fields", return_value=dict(topic="定位超时")) as gen:
            self.assertTrue(self.worker(r, "")["ready"])
            self.assertEqual(gen.call_args.args[1]["latestUserMessage"], "定位超时")
        item = dict(id=self.s.tid, cwd=self.s.t["cwd"], name=self.s.t["name"], loadContext=True)
        m.selected_context(self.s, [item])
        self.assertEqual((item["request"], item["latest"]), ("检查报错", "定位超时"))

    def test_empty_attachment_never_uses_paths_or_an_older_request(self):
        files = "# Files mentioned by the user:\n## report.txt: /private/report.txt\n"
        self.assertEqual(m.request_snippet(files), "")
        self.s.history[0]["items"] = [
            dict(type="userMessage", content=[dict(type="text", text="Old request")]),
            dict(type="userMessage", content=[dict(type="text", text=files + "\n## My request:\n")])]
        self.assertEqual(m._turn_snippet(self.s, self.s.tid)[1], "")

    def test_keep_normal_markdown_and_markers_inside_caption(self):
        text = "请整理下面这段话\n## My request:\n这里也是正文"
        self.assertEqual(m.request_snippet(text), text)
        self.assertEqual(m.request_snippet("# Files mentioned by the user:\n\n## My request:\n" + text), text)

    def test_empty_early_input_only_reads_current_turn(self):
        r, path = self.async_job()
        self.s.history.append(dict(id=str(uuid4()), status="completed", items=[
            dict(type="userMessage", content=[dict(type="text", text="Old request")])]))
        with patch.object(m, "generate_turn_fields", return_value=dict(scope="测试", topic="新任务")) as gen:
            with patch.object(m.time, "monotonic", side_effect=[0, 3]):
                self.assertEqual(self.worker(r, ""), {})
            gen.assert_not_called()
            self.assertNotIn("job", m.read(path))
            self.s.history[0]["items"] = [dict(type="userMessage", content=[dict(type="text", text="新任务")])]
            self.assertTrue(self.worker(r, "")["ready"])
            self.assertEqual(gen.call_args.args[1]["latestUserMessage"], "新任务")

    def test_no_prompt_or_preview_does_not_emit_placeholder(self):
        r, path = self.async_job()
        self.s.t["preview"] = ""
        with patch.object(m, "generate_turn_fields") as gen:
            with patch.object(m.time, "monotonic", side_effect=[0, 3]):
                self.assertEqual(self.worker(r, ""), {})
            self.assertEqual(m.stop(self.s.event("Stop"), r), {})
            gen.assert_not_called()
        self.assertEqual(self.s.t["name"], "Previous")

    def test_first_title_waits_for_verified_desktop_write(self):
        r, path = self.async_job()
        path.unlink()
        self.s.t["name"] = None
        self.s.turn = EARLY_TURN
        self.s.history = [dict(id=EARLY_TURN, startedAt=START, status="inProgress")]
        m.hook(self.s.event(), self.s, r)
        with patch.object(m, "generate_turn_fields", return_value=dict(scope="测试", topic="提前生成")), \
             patch("title_wait.until_changed", side_effect=lambda *_: self.simulate_early_title()) as wait:
            self.assertTrue(self.worker(r, "任务")["ready"])
            wait.assert_called_once()
        self.assertEqual(self.s.t["name"], "测试｜提前生成")

    def test_first_generation_never_overwrites_manual_title(self):
        r, path = self.async_job()
        path.unlink()
        self.s.t["name"] = None
        m.hook(self.s.event(), self.s, r)
        def manual(*args, **kw):
            self.s.t["name"] = "Manual"
            self.write_default(with_logs=False)
            return dict(scope="Old", topic="Late")
        with patch.object(m, "generate_turn_fields", side_effect=manual):
            self.assertEqual(self.worker(r, "任务"), {})
        self.assertEqual(self.s.t["name"], "Manual")
        self.assertTrue(m.read(path)["locked"])

    def test_new_thread_with_no_system_title_after_wait(self):
        r, path = self.async_job()
        path.unlink()
        self.s.t["name"] = None
        self.s.history[0].update(status="interrupted", completedAt=None)
        m.hook(self.s.event(), self.s, r)
        m.stop(self.s.event("Stop"),dict(r,wait_for_title=False))
        with patch.object(m, "generate_turn_fields", return_value=dict(scope="测试", topic="新标题")):
            self.assertTrue(self.worker(r, "任务")["ready"])
            self.assertEqual(self.s.t["name"], "测试｜新标题")

    def test_first_only_never_restarts_in_later_turn(self):
        r, path = self.async_job()
        r["update_mode"] = "first"
        m.save(m.CONFIG, r)
        self.s.advance()
        before = m.read(path)
        with patch.object(m, "generate_turn_fields") as gen:
            m.hook(self.s.event(), self.s, r)
            self.assertEqual(m.stop(self.s.event("Stop"), r), {})
            self.assertEqual(m.read(path), {k:v for k,v in before.items() if k != "ticket"})
            gen.assert_not_called()

    def test_progress_migration_is_read_only(self):
        old = dict(strategy="project_progress", update_mode="progress", template="{topic} · {status}",
                   custom_strategy=dict(template="[{status}] {scope}｜{topic}", update_mode="progress"),
                   statuses=["Done"])
        m.save(m.CONFIG, old)
        r = m.rules()
        self.assertEqual(m.read(m.CONFIG), old)
        self.assertEqual(r["template"], "{topic}")
        self.assertEqual(r["strategy"], "minimal")
        self.assertEqual(r["update_mode"], "topic")
        self.assertEqual(r["custom_strategy"], dict(template="{scope}｜{topic}", update_mode="topic"))
        self.assertNotIn("statuses", r)
        self.assertEqual(strategies.normalize_template("{{status}} {topic}"), "{{status}} {topic}")

    def test_only_newest_submission_even_with_same_turn_id(self):
        r, path = self.async_job()
        old = self.s.event(ticket=m.read(path)["ticket"], prompt="Old")
        pending = []
        m.hook(self.s.event(prompt="Latest"), self.s, r, launch=pending.append)
        with patch.object(m, "generate_turn_fields", return_value=dict(topic="Latest")) as gen:
            self.assertFalse(m.early(old, self.s, r))
            self.assertTrue(m.early(pending[0], self.s, r)["ready"])
            gen.assert_called_once()
            self.assertEqual(gen.call_args.args[1]["latestUserMessage"], "Latest")

    def test_new_message_after_completed_job_in_same_turn(self):
        r, path = self.async_job()
        jobs = []
        for prompt in ("茶园", "森林邮局"):
            m.hook(self.s.event(prompt=prompt), self.s, r, launch=jobs.append)
            self.assertEqual(len(jobs), 1)
            with patch.object(m, "generate_turn_fields", return_value=dict(topic=prompt)):
                self.assertTrue(m.early(jobs.pop(), self.s, r)["ready"])
            self.assertEqual(self.s.t["name"], "对话｜" + prompt)
            m.hook(self.s.event(prompt=prompt), self.s, r, launch=jobs.append)
            self.assertFalse(jobs)
        self.assertTrue(m.read(path)["issued"])

    def test_old_worker_cannot_release_new_first_title(self):
        r, path = self.async_job()
        path.unlink()
        self.s.t["name"] = None
        m.hook(self.s.event(prompt="最初"), self.s, r)
        first = m.read(path)["ticket"]
        m.hook(self.s.event(prompt="最终"), self.s, r)
        second = m.read(path)["ticket"]
        self.assertNotEqual(first, second)
        m.stop(self.s.event("Stop"), r)
        self.assertFalse(m.ending_path(first).exists())
        self.assertTrue(m.ending_path(second).exists())

    def test_wait_toggle_does_not_cancel_inference(self):
        r, path = self.async_job()
        def generate(*args, **kw):
            m.save(m.CONFIG, dict(r, wait_for_title=False))
            kw["check"]()
            with patch.object(m, "STOP_WAIT", 5), patch.object(m.time, "sleep") as sleep:
                m.stop(self.s.event("Stop"), m.rules())
                sleep.assert_not_called()
            self.assertIsNone(m.read(m.ending_path(m.read(path)["ticket"])))
            return dict(topic="后台完成")
        with patch.object(m, "generate_turn_fields", side_effect=generate):
            self.assertTrue(self.worker(r)["ready"])

    def test_stop_timeout_discards_late_generation_and_preserves_title(self):
        r, path = self.async_job()
        def generate(*args, **kw):
            m.stop(self.s.event("Stop"), r)  # zero test budget
            return dict(topic="迟到")
        with patch.object(m, "generate_turn_fields", side_effect=generate):
            self.assertEqual(self.worker(r), {})
        self.assertEqual(self.s.t["name"], "Previous")
        self.assertTrue(m.read(path)["attempted"])
        self.assertNotIn("retry_title", m.read(path))

    def test_custom_model_timeout_terminates_only_owned_process(self):
        r, path = self.async_job()
        with patch.object(m, "resolve_effective_model", return_value=("test", "", True)), \
                patch.object(m.subprocess, "Popen") as launch, patch.object(m.runtime, "stop_model") as kill:
            def communicate(**kw):
                if kw:
                    m.stop(self.s.event("Stop"), r)
                    raise m.subprocess.TimeoutExpired("exec", .04)
            launch.return_value.communicate.side_effect = communicate
            self.assertFalse(self.worker(r))
            kill.assert_called_once_with(launch.return_value)
            launch.assert_called_once()
        self.assertNotIn("ticket", m.read(path))
        self.assertEqual(self.s.t["name"], "Previous")

    def test_turning_wait_off_during_stop_releases_worker(self):
        r, path = self.async_job()
        with patch.object(m, "STOP_WAIT", 5), patch.object(m.time, "sleep",
                side_effect=lambda _: m.save(m.CONFIG, dict(r, wait_for_title=False))) as sleep:
            m.stop(self.s.event("Stop"), r)
            sleep.assert_called_once()
        self.assertIsNone(m.read(m.ending_path(m.read(path)["ticket"])))
        with patch.object(m, "generate_turn_fields", return_value=dict(topic="后台任务")):
            self.assertTrue(self.worker(r)["ready"])

    def test_deadline_checked_at_last_read_but_never_rolls_back_sent_write(self):
        r, path = self.async_job()
        for sent in [False, True]:
            signal = m.ending_path(m.read(path)["ticket"])
            def final_read(tid):
                if not sent:
                    m.save(signal, 0)
                return self.s.t
            def submit(method, **kw):
                self.s.t["name"] = kw["name"]
                m.save(signal, 0)
            with patch.object(self.s, "call", side_effect=submit) as call, \
                    patch.object(self.s, "thread", side_effect=final_read):
                if sent:
                    m.write_verified(self.s, self.s.tid, "Previous", "Saved",
                                     expired=signal.exists)
                    call.assert_called_once()
                    self.assertEqual(self.s.t["name"], "Saved")
                else:
                    self.assertRaises(m.Superseded, m.write_verified, self.s, self.s.tid,
                                      "Previous", "Late", expired=signal.exists)
                    call.assert_not_called()
                    signal.unlink()

    def test_new_ticket_during_stop_is_never_timed_out_by_old_stop(self):
        r, path = self.async_job()
        first = m.read(path)["ticket"]
        def steer(_):
            m.hook(self.s.event(prompt="最新请求"), self.s, r)
        with patch.object(m, "STOP_WAIT", 5), patch.object(m.time, "sleep", side_effect=steer) as sleep:
            m.stop(self.s.event("Stop"), r)
            sleep.assert_called_once()
        latest = m.read(path)["ticket"]
        self.assertNotEqual(first, latest)
        m.release_ticket(self.s.tid, first)
        self.assertFalse(m.ending_path(latest).exists())
        with patch.object(m, "generate_turn_fields", return_value=dict(topic="最新请求")):
            self.assertTrue(self.worker(r)["ready"])

    def test_stop_releases_first_title_without_starting_another_model(self):
        r, path = self.async_job()
        path.unlink()
        self.s.t["name"] = None
        m.hook(self.s.event(), self.s, r)
        with patch.object(m, "generate_turn_fields", return_value=dict(topic="新任务")) as gen:
            m.stop(self.s.event("Stop"), dict(r, wait_for_title=False))
            gen.assert_not_called()
            with patch.object(m.time, "sleep", side_effect=AssertionError("should be released")):
                self.assertTrue(self.worker(r)["ready"])
            m.stop(self.s.event("Stop"), r)
            gen.assert_called_once()

    def test_interrupted_before_early_commit(self):
        r, path = self.async_job()
        def interrupt(*args, **kw):
            self.s.history[0].update(status="interrupted", completedAt=START + 1)
            return dict(topic="Discard")
        with patch.object(m, "generate_turn_fields", side_effect=interrupt):
            self.assertFalse(self.worker(r, "任务")["ready"])
        self.assertEqual(self.s.t["name"], "Previous")
        self.assertFalse(m.read(path).get("issued"))

    def test_late_stop_cannot_replace_pending_turn_even_with_stale_history(self):
        r, path = self.async_job()
        old = self.s.event("Stop")
        self.s.advance()
        m.hook(self.s.event(), self.s, r)
        newest = m.read(path)
        with patch.object(m, "generate_turn_fields") as generate:
            for history in [self.s.history, self.s.history[1:]]:
                with patch.object(self.s, "history", history):
                    self.assertEqual(m.stop(old, r), {})
                self.assertEqual(m.read(path), newest)
            generate.assert_not_called()

    def test_late_result_cannot_mark_newer_turn_issued(self):
        r, path = self.async_job()
        for changed in (True, False):
            def advance(*args, **kw):
                self.s.advance()
                m.hook(self.s.event(), self.s, r)
                return dict(should_update=changed, topic="Obsolete")
            with patch.object(m, "generate_turn_fields", side_effect=advance):
                self.assertEqual(self.worker(r), {})
            self.assertEqual(m.read(path)["turn"], self.s.turn)
            self.assertFalse(m.read(path).get("issued"))
            self.assertEqual(self.s.t["name"], "Previous")

    def test_settings_change_cancels_in_flight_request(self):
        r, path = self.async_job()
        for changes in (dict(enabled=False), dict(naming_mode="follow"), dict(style="new style")):
            def update(*args, **kw):
                m.save(m.CONFIG, {**r, **changes})
                kw["check"]()
                self.fail("worker missed settings change")
            with patch.object(m, "generate_turn_fields", side_effect=update):
                self.assertEqual(self.worker(r), {})
            self.assertNotIn("job", m.read(path))
            self.assertEqual(self.s.t["name"], "Previous")
            m.save(m.CONFIG, r)
            self.s.advance()
            m.hook(self.s.event(), self.s, r)

    def test_manual_title_during_async_model_cancels_and_locks(self):
        r, path = self.async_job()
        def manual(*args, **kw):
            self.s.t["name"] = "Manual"
            self.write_default(with_logs=False)
            kw["check"]()
            self.fail("manual edit was ignored")
        with patch.object(m, "generate_turn_fields", side_effect=manual):
            self.assertEqual(self.worker(r), {})
        self.assertTrue(m.read(path)["locked"])
        self.assertEqual(self.s.t["name"], "Manual")

    def test_duplicate_and_other_thread_do_not_interfere(self):
        r, path = self.async_job()
        other = Mock()
        def nested(*args, **kw):
            self.assertEqual(self.worker(r), {})
            m.hook(other.event(), other, r)
            kw["check"]()
            return dict(scope="Test", topic="Latest")
        with patch.object(m, "generate_turn_fields", side_effect=nested) as generate:
            self.assertTrue(self.worker(r)["ready"])
            generate.assert_called_once()
        self.assertTrue(m.read(path)["issued"])
        self.assertEqual(m.read(m.state_path(other.tid))["turn"], other.turn)
        self.assertIsNone(other.t["name"])

    def test_batch_apply_wins_over_background_result(self):
        r, path = self.async_job()
        def batch(*args, **kw):
            change = dict(id=self.s.tid, expected="Previous", title="Selected")
            self.assertTrue(m.apply_batch(self.s, [change])["results"][0]["ok"])
            return dict(scope="Test", topic="Stale")
        with patch.object(m, "generate_turn_fields", side_effect=batch):
            self.assertEqual(self.worker(r), {})
        self.assertEqual(self.s.t["name"], "Selected")
        self.assertEqual(m.read(path)["candidate"], "Selected")
        with patch.object(m, "generate_turn_fields") as generate:
            self.assertEqual(self.worker(r), {})
            generate.assert_not_called()

    def test_parallel_auto_uses_terra_or_provider_default(self):
        official_cfg = {"is_third_party": False, "provider": "", "oss_provider": "", "default_model": "", "custom_models": []}
        models = [
            {"id": "gpt-6.3-astra", "name": "GPT-6.3-Astra", "efforts": ["low", "medium"], "default": "medium", "isDefault": True},
            {"id": "gpt-6.2-sol", "name": "GPT-6.2-Sol", "efforts": ["low", "high"], "default": "low", "isDefault": False},
            {"id": "gpt-6.1-terra", "name": "GPT-6.1 Terra", "efforts": ["low", "high"], "default": "low", "isDefault": False},
        ]
        mid, name, eff, is_tp = m.pick_auto_model(models, official_cfg)
        self.assertEqual((mid, eff, is_tp), ("gpt-6.1-terra", "none", False))
        self.assertEqual(m.resolve_effective_model(m.rules({}), models[:-1], official_cfg),
                         ("gpt-6.2-sol", "low", False))
        self.assertEqual(m.rules({"model": "gpt-6.2-sol"})["effort"], "low")

        # Auto chooses a model within the selected mode, including on other providers.
        def tp_call(method, **kw):
            if method == "config/read":
                return {"config": {"model_provider": "openrouter", "model": "deepseek/deepseek-r1", "profiles": {"fast": {"model": "qwen/qwen3:32b"}}}}
            raise AssertionError(method)
        self.s.call = tp_call
        cfg = m.read_codex_config(self.s)
        self.assertTrue(cfg["is_third_party"])
        self.assertEqual([cm["id"] for cm in cfg["custom_models"]], ["deepseek/deepseek-r1", "qwen/qwen3:32b"])
        self.assertEqual(m.pick_auto_model(models, cfg), ("deepseek/deepseek-r1", "deepseek/deepseek-r1", "", True))

        r_auto = m.rules()
        self.assertEqual(r_auto["model"], "auto")
        self.assertEqual(r_auto["effort"], "none")
        self.assertEqual(r_auto["naming_mode"], "parallel")
        self.assertEqual(m.resolve_effective_model(r_auto, models, cfg), ("deepseek/deepseek-r1", "", True))
        self.assertEqual(m.resolve_effective_model(r_auto, models, dict(cfg, default_model="")), ("auto","",True))
        self.assertNotIn("none", m.merge_models(models, cfg)[2]["efforts"])
        jobs = []
        self.assertEqual(m.hook(self.s.event(), self.s, r_auto, launch=jobs.append), {})
        self.assertEqual(len(jobs), 1)
        self.assertEqual(m.read(m.state_path(self.s.tid))["track"], "early")
        # Changing modes keeps the model preference without another model request.
        self.s.advance()
        follow = dict(r_auto, naming_mode="follow")
        out = m.hook(self.s.event(), self.s, follow, launch=jobs.append)
        self.assertIn("hookSpecificOutput", out)
        self.assertEqual(len(jobs), 1)
        self.assertEqual(m.read(m.state_path(self.s.tid))["track"], "inline")
        self.assertEqual(m.stop(self.s.event("Stop"), follow), {})

    def test_follow_never_launches_saved_model_or_replays_after_switch(self):
        r = m.rules(dict(naming_mode="follow", model="my-model", effort="high"))
        with patch.object(m, "read_codex_config", side_effect=AssertionError):
            self.assertIn("hookSpecificOutput", m.hook(self.s.event(), self.s, r, launch=self.fail))
        self.assertEqual(m.resolve_effective_model(r, [], {}), ("", "", False))
        self.assertFalse(m.prepare(self.s, dict(r, naming_mode="parallel"), self.s.tid, self.s.turn, self.fail)["ready"])
        self.assertTrue(m.prepare(self.s, r, self.s.tid, self.s.turn, self.title)["ready"])

    def test_terra_effort_raw_and_merged_catalog(self):
        terra = dict(id="gpt-6.1-terra", name="Terra", efforts=["low", "high"], default="high")
        merged = m.merge_models([terra], {})
        self.assertEqual(merged[0]["efforts"], ["none", "low", "high"])
        self.assertEqual(m.merge_models(merged, {})[0]["efforts"], merged[0]["efforts"])
        self.assertEqual(terra["efforts"], ["low", "high"])
        for catalog in ([terra], merged):
            for model in ("auto", terra["id"]):
                for effort in ("none", "", "low", "high"):
                    r = m.rules(dict(model=model, effort=effort))
                    m.check_model(r, catalog)
                    self.assertEqual(m.resolve_effective_model(r, catalog, {}), (terra["id"], effort, False))
        with self.assertRaisesRegex(ValueError, "推理强度"):
            m.check_model(m.rules(dict(model="other", effort="none")), [dict(terra, id="other")])

    def test_async_terra_worker_explicitly_sends_none(self):
        r, _ = self.async_job()
        terra = dict(id="gpt-6.1-terra", name="Terra", efforts=["low", "high"], default="high")
        with patch.object(m, "catalog", return_value=[terra]), \
                patch.object(self.s, "infer", create=True, return_value=dict(
                    should_update=True, topic="登录修复", scope="认证")) as infer:
            self.worker(r)
            self.assertEqual(infer.call_args.args[:2], (terra["id"], "none"))
            self.assertEqual(self.s.t["name"], "认证｜登录修复")

    def test_terra_sample_and_organizer_use_selected_effort(self):
        terra = dict(id="gpt-6.1-terra", name="Terra", efforts=["low"], default="low")
        payload = dict(id=self.s.tid, topic="面板调整")
        with mock_server(m), patch.object(m, "catalog", return_value=[terra]), \
                patch.object(m, "read_codex_config", return_value={"is_third_party": False}), \
                patch.object(m, "_exec_codex_json") as run:
            for effort in ("none", "low", ""):
                r = m.rules(dict(template="{topic}", effort=effort))
                run.return_value = payload
                m.generate(r, {"topic": "调整面板"})
                self.assertEqual(run.call_args.args[:2], (terra["id"], effort))
                run.return_value = [payload]
                m.suggest_batch(r, [{"id": self.s.tid}], terra["id"])
                self.assertEqual(run.call_args.args[:2], (terra["id"], effort))

    def test_worker_failure_never_locks_thread(self):
        r, path = self.async_job()
        with patch.object(m, "generate_turn_fields", side_effect=TimeoutError("timeout")):
            with self.assertRaises(TimeoutError):
                self.worker(r)
        state = m.read(path)
        self.assertFalse(state.get("locked"))
        self.assertFalse(state.get("issued"))
        self.assertTrue(state.get("attempted"))
        self.s.advance()
        m.hook(self.s.event(), self.s, r)
        with patch.object(m, "generate_turn_fields", return_value=dict(scope="钩子", topic="恢复成功")):
            self.assertEqual(self.worker(r), {"ready": True, "title": "钩子｜恢复成功"})

    def test_scan_projects_threads_suggest_and_apply_batch(self):
        t1 = dict(id=self.s.tid, originator="Codex Desktop", source="vscode", threadSource="user",
                  name="Old name", cwd=str(REPO), preview="Refactor UI", updatedAt=200)
        def call(method, **params):
            if method == "thread/list":
                return {"data": [t1]}
            if method == "thread/name/set":
                t1["name"] = params["name"]
                return {}
            raise AssertionError(method)
        self.s.call = call
        self.s.thread = lambda tid: t1
        self.s.history = [dict(status="completed", items=[
            dict(type="userMessage", content=[dict(type="text", text="Refactor UI")]),
            dict(type="agentMessage", phase="final_answer", text="Updated panels."),
        ])]
        self.r["projects"] = {str(REPO): "工具箱"}
        projects = m.scan_projects(self.s, self.r)
        self.assertEqual(projects[0]["dirName"], REPO.name)

        scanned = m.scan_threads(self.s, self.r, "", 10)
        self.assertEqual(len(scanned), 1)
        self.assertEqual(scanned[0]["lockState"], "protected")

        with mock_server(m) as factory, \
             patch.object(m, "catalog", return_value=[dict(id="fast-model", efforts=[])]), \
             patch.object(m, "_exec_codex_json", return_value=[{
                 "id": self.s.tid, "topic": "重构面板", "scope": "UI", "project": "工具", "status": "已完成", "reason": "已完成面板改造"
             }]):
            reader = factory.return_value.__enter__.return_value
            reader.thread.side_effect = self.s.thread
            reader.turns.side_effect = self.s.turns
            sug = m.suggest_batch(self.r, scanned, "fast-model")
        self.assertEqual(sug["suggestions"][0]["suggested"], "工具箱｜重构面板")

        applied = m.apply_batch(self.s, [{"id": self.s.tid, "expected": "Old name", "title": "工具｜重构面板 · 已完成"}])
        self.assertTrue(applied["results"][0]["ok"])
        self.assertEqual(t1["name"], "工具｜重构面板 · 已完成")

    def test_organizer_pages_by_recency_without_fetching_transcripts(self):
        folder = self.s.t["cwd"]
        rows = [dict(self.s.t, id=str(uuid4()), name=f"Chat {i}") for i in range(105)]
        def page(method, **params):
            self.assertEqual(method, "thread/list")
            self.assertEqual(params["sortKey"], "recency_at")
            self.assertFalse(params["currentAccountOnly"])
            self.assertEqual(params["cwd"], folder)
            offset = int(params.get("cursor", 0))
            data = rows[offset:offset + params["limit"]]
            end = offset + len(data)
            return dict(data=data, nextCursor=str(end) if end < len(rows) else None)
        self.s.call = page
        with patch.object(self.s, "turns", side_effect=AssertionError), patch.object(m, "git_branch", side_effect=AssertionError):
            for limit in (5, 10, 0):
                result = m.scan_threads(self.s, self.r, folder, limit)
                self.assertEqual([r["id"] for r in result], [r["id"] for r in rows[:limit or None]])

    def test_recency_and_previous_title_survive_desktop_replay(self):
        tid = self.s.tid
        events = [dict(id=tid, updated_at=str(i), thread_name=name)
                  for i, name in enumerate(["Original", "Saved", "Saved"])]
        (m.HOME / "session_index.jsonl").write_text("".join(json.dumps(e) + "\n" for e in events))
        m.save(m.state_path(tid), dict(issued=True, candidate="Saved", name_revision=m.name_revision(events)))
        first = dict(self.s.t, name="Saved", recencyAt=500, updatedAt=700)
        second = dict(self.s.t, id=str(uuid4()), name="Another", recencyAt=400, updatedAt=900)
        self.s.call = lambda *a, **kw: dict(data=[first,second])
        rows = m.scan_threads(self.s, self.r, first["cwd"], 10)
        self.assertEqual([(t["name"], t["updatedAt"], t["previousName"]) for t in rows],
                         [("Saved", 500, "Original"), ("Another", 400, "")])
        self.assertEqual(rows[0]["lockState"], "managed")

    def test_organizer_current_account_and_sparse_pages(self):
        calls = []
        other = dict(self.s.t, id=str(uuid4()))
        def page(method, **params):
            calls.append(params)
            if not params.get("cursor"):
                return dict(data=[self.s.t, dict(other, ephemeral=True)], nextCursor="second")
            return dict(data=[self.s.t, other])
        self.s.call = page
        result = m.scan_threads(self.s, self.r, "", 0)
        self.assertTrue(all(p["currentAccountOnly"] for p in calls))
        self.assertEqual([r["id"] for r in result], [self.s.tid, other["id"]])
        self.s.call = lambda *a, **k: dict(data=[], nextCursor="loop")
        with self.assertRaisesRegex(RuntimeError, "分页"):
            m.scan_threads(self.s, self.r, "", 0)

    def test_batch_checks_new_reader_before_reporting_success(self):
        import panel
        update = dict(id=self.s.tid, expected="", title="New")
        other_reader = Mock()
        other_reader.tid = self.s.tid
        other_reader.t.update(id=self.s.tid, name="Different")
        with patch.object(m, "Server") as factory:
            factory.return_value.__enter__.side_effect = [self.s, other_reader]
            result = panel.invoke("ink_panel_apply", dict(changes=[update]))["structuredContent"]
        self.assertFalse(result["results"][0]["ok"])
        self.assertIn("回读", result["results"][0]["error"])

    def test_batch_skips_manual_edits_and_same_name_revisions(self):
        tid = self.s.tid
        self.s.t["name"] = "Original"
        change = dict(id=tid, expected="Original", title="Proposed", revision=m.name_revision([]))
        m.save(m.state_path(tid), {"locked": True})
        self.assertFalse(m.apply_batch(self.s, [change])["results"][0]["ok"])
        m.save(m.state_path(tid), {"candidate": "Previous"})
        self.assertFalse(m.apply_batch(self.s, [change])["results"][0]["ok"])
        m.state_path(tid).unlink()
        with patch.object(m, "name_events", return_value=[{"thread_name":"Original", "updated_at":"later"}]):
            self.assertFalse(m.apply_batch(self.s, [change])["results"][0]["ok"])
        self.assertEqual(self.s.t["name"], "Original")
        self.assertFalse(m.apply_batch(self.s, [dict(change, title=" ")])["results"][0]["ok"])
        updated = m.apply_batch(self.s, [change])["results"][0]
        self.assertTrue(updated["ok"])
        self.assertEqual(updated["revision"], change["revision"])

    def test_preview_is_read_only(self):
        def call(method, **params):
            self.assertEqual(method, "thread/list")
            self.assertTrue(params["currentAccountOnly"])
            self.assertFalse(params["archived"])
            return {"data": [self.s.t]}
        self.s.call = call
        self.s.history = [dict(status="completed", items=[
            dict(type="userMessage", content=[dict(type="text", text="上传预览")]),
            dict(type="agentMessage", phase="final_answer", text="已上传，未发布"),
            dict(type="agentMessage", phase="final_answer", delivery="async", text="接着发布吗？"),
        ])]
        rows = m.preview(self.s, self.r, self.s.t["cwd"], 2)
        self.assertEqual(rows[0]["result"], "已上传，未发布")
        self.assertFalse(m.DATA.exists())

    def test_first_mode(self):
        self.r["update_mode"] = "first"
        self.initial()
        self.assertFalse(self.hook())

    def test_saved_settings_and_conflict(self):
        request = dict(action="save", revision="empty", rules=dict(
            update_mode="topic", replace_projects=True, projects={"tools": "工具箱"}))
        saved = m.settings(request)
        self.assertEqual(saved["rules"], m.rules())
        self.assertEqual(m.rules()["projects"], {"tools": "工具箱"})
        self.assertEqual(m.rules()["update_mode"], "topic")
        with self.assertRaises(ValueError):
            m.settings(request)
        self.assertEqual(saved["revision"], m.revision())

    def test_validate_model(self):
        r = m.rules(dict(model="test-model", effort="low"))
        m.check_model(r, [dict(id="test-model", efforts=["low"])])
        with self.assertRaises(ValueError):
            m.check_model(r, [dict(id="test-model", efforts=["medium"])])
        with self.assertRaises(ValueError):
            m.check_model(r, [])
        # Third-party models with slash / colon are valid
        m.check_model(m.rules(dict(model="deepseek/deepseek-r1", effort="")), [], {"is_third_party": True})
        m.rules(dict(model="qwen3:32b", effort=""))
        with self.assertRaises(ValueError):
            m.rules(dict(model="", effort="high"))
        with self.assertRaises(ValueError):
            m.rules(dict(model="--flag"))

    def test_manual_during_generation(self):
        self.initial()
        self.hook()

        def generate():
            self.s.t["name"] = "手写标题"
            return "生成标题"

        self.assertFalse(self.prepare(generate)["ready"])

    def test_model_output(self):
        r = m.rules({
            "model": "test-model", "effort": "low",
            "strategy": "project_progress", "template": "{project}｜{topic} · {status}",
        })

        def fake_popen(cmd, **kwargs):
            self.assertEqual(cmd[cmd.index("--model") + 1], "test-model")
            self.assertEqual(cmd[cmd.index("--sandbox") + 1], "read-only")
            self.assertIn("--ephemeral", cmd)
            self.assertNotIn("--ignore-user-config", cmd)
            self.assertIn('model_reasoning_effort="low"', cmd)
            proc = SimpleNamespace(pid=99999, returncode=0)
            def communicate(input=None, timeout=None):
                Path(cmd[cmd.index("-o") + 1]).write_text(json.dumps({
                    "topic": "设置面板重排", "scope": "UI", "project": "工具", "status": "待验证", "type": "功能",
                }))
                return None, None
            proc.communicate = communicate
            proc.wait = lambda: 0
            return proc

        with mock_server(m), \
             patch.object(m, "catalog", return_value=[dict(id="test-model", efforts=["low"], default="low")]), \
             patch.object(m, "read_codex_config", return_value={"is_third_party": False, "provider": "", "oss_provider": "", "default_model": "", "custom_models": []}), \
             patch.object(m.subprocess, "Popen", side_effect=fake_popen):
            self.assertEqual(m.generate(r, "前端应用", "调整布局", "待验证"), "前端应用｜设置面板重排")

    def write_default(self, timestamp=DEFAULT_STAMP, with_logs=True):
        self.stamp = timestamp
        self.index = m.HOME / "session_index.jsonl"
        self.index.write_text(m.dump(dict(id=self.s.tid, thread_name=self.s.t["name"], updated_at=timestamp)) + "\n")
        if with_logs:
            desktop_pair(m.DESKTOP_LOGS, self.s.tid, timestamp)

    def simulate_early_title(self, timestamp=DEFAULT_STAMP, with_logs=True):
        self.s.turn = EARLY_TURN
        self.s.history = [dict(id=self.s.turn, startedAt=START, completedAt=None)]
        self.s.t["name"] = "默认系统标题"
        self.write_default(timestamp, with_logs)

    def test_early_default_topic_and_first_only(self):
        for mode in ("topic", "first"):
            self.s = Mock()
            m.DESKTOP_LOGS = m.HOME / mode
            self.r["update_mode"] = mode
            self.simulate_early_title()
            self.assertTrue(self.hook())
            self.assertTrue(self.prepare()["ready"])
            self.s.t["name"] = self.title
            self.s.advance()
            self.assertEqual(bool(self.hook()), mode == "topic")

    def test_early_double_rename(self):
        self.simulate_early_title()
        self.index.write_text(self.index.read_text() * 2)
        self.assertFalse(self.hook())

    def test_early_manual_during_turn(self):
        self.simulate_early_title()
        self.hook()
        self.s.t["name"] = "手写新名字"
        self.assertFalse(self.prepare()["ready"])

    def test_before_first_turn_or_too_late(self):
        for stamp in ["2023-12-31T23:59:59.900Z", "2024-01-01T00:00:20Z", "invalid"]:
            self.simulate_early_title(stamp, with_logs=stamp != "invalid")
            self.s.history[0]["completedAt"] = START + 12
            self.assertFalse(self.hook())

    def test_early_title_with_delayed_turn_index(self):
        self.simulate_early_title()
        path = m.HOME / "test.jsonl"
        self.s.t["path"] = str(path)
        path.write_text(json.dumps(dict(type="event_msg", payload=dict(
            type="task_started", turn_id=self.s.turn, started_at=START))) + "\n")
        self.s.delayed = self.s.history[0]
        self.s.history = []
        self.assertTrue(self.hook())
        self.s.history = [{"id": self.s.turn}]
        self.assertTrue(self.prepare()["ready"])

    def test_failed_readback_never_records_success(self):
        self.hook()
        self.s.call = lambda *a, **k: {}
        with self.assertRaises(RuntimeError):
            self.prepare()
        self.assertFalse(m.read(m.state_path(self.s.tid)).get("issued"))

    def test_write_guard_changed_name(self):
        self.s.t["name"] = "我刚写的"
        with self.assertRaises(RuntimeError):
            m.write_verified(self.s, self.s.tid, "之前的标题", self.title)
        self.assertEqual(self.s.t["name"], "我刚写的")
