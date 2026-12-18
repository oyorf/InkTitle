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
from title_fixture import desktop_pair


# Synthetic time window and UUIDv7 for the desktop log matching tests.
START = 1704067200  # 2024-01-01 00:00:00 UTC
DEFAULT_STAMP = "2024-01-01T00:00:03.123456Z"
EARLY_TURN = str(UUID(int=(((START * 1000) + 500) << 80) | (7 << 76) | (2 << 62) | 1))


class Mock:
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
        # Use project_progress preset with inline Follow Chat for UserPromptSubmit tests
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

    def test_initial_and_progress(self):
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

    def test_off(self):
        self.r["enabled"] = False
        self.assertFalse(self.hook())

    def test_global_off_prevents_pending_rename(self):
        self.assertTrue(self.hook())
        m.save(m.CONFIG, {"enabled": False})
        self.assertFalse(self.prepare()["ready"])
        self.assertIsNone(self.s.t["name"])
        self.assertEqual(m.stop(self.s.event("Stop"), self.s, m.rules()), {})

    def test_stale_turn(self):
        self.hook()
        old = self.s.turn
        self.s.advance()
        self.assertFalse(m.prepare(self.s, self.r, self.s.tid, old, self.title)["ready"])
        self.assertFalse(self.prepare()["ready"])

    def test_strategies_and_smart_cleanup(self):
        # All 6 strategies render cleanly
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
            "修登录 · 进行中",
        )
        # Bilingual status/type auto detection
        r_status = m.rules({"strategy": "status", "template": "{icon} {topic}"})
        self.assertEqual(m.render(r_status, {"topic": "Fix auth loop", "status": "WIP"}), "Fix auth loop")
        self.assertEqual(m.render(m.rules({"title_lang": "en", "template": "[{type}] {topic}"}),
                                  {"topic": "重构面板", "type": "重构"}), "[Refactor] 重构面板")

        # Strict length & invalid checks
        for topic, status in [("word " * 100, "进行中"), ("字" * 100, "进行中"), ("换\n行", "进行中"), ("", "进行中"), ("有效", "未知")]:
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
                self.assertEqual(m.render(r, dict(data, icon=invalid)), "内容创作｜视频脚本")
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
        self.assertEqual(m.render(r, data), "🎬 视频脚本 · 已完成")

    def test_icon_inline(self):
        r = m.rules(dict(template="{icon} {topic}", model="", effort=""))
        ctx = m.hook(self.s.event(), self.s, r)["hookSpecificOutput"]["additionalContext"]
        self.assertEqual(json.loads(ctx.splitlines()[1])["requiredJsonKeys"], ["topic", "icon"])
        args = m.argparse.Namespace(payload='{"topic":"剧本创作","icon":"✍️"}')
        self.assertEqual(m.render(r, m._build_fields_from_args(args, r)), "✍️ 剧本创作")

    def test_content_icon_for_sample_and_organize(self):
        r = m.rules(dict(template="{content_icon} {topic}", model="fast-model", effort=""))
        payload = dict(id=self.s.tid, icon="✍️", topic="发布文案", status="待确认")
        with patch.object(m, "Server"), patch.object(m, "catalog", return_value=[dict(id="fast-model", efforts=[])]), \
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
        for template, expected in [("{project}｜{topic} · {status}", "工具箱｜修复 · 待验证"),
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
        self.assertEqual(result, "Settings｜Understand the progressive… · WIP")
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
        self.assertEqual(r["strategy"], "project_progress")
        self.assertEqual(r["projects"]["my-app"], "我的应用")
        self.assertEqual(r["statuses"][2]["label"], "自定义进度")
        self.assertEqual(r["statuses"][0]["en"], "Discussing")

    def test_dual_track_stop_hook(self):
        r = m.rules({"model": "fast-model", "effort": "low", "strategy": "status", "template": "{icon} {topic}"})
        # UserPromptSubmit emits nothing when independent model is set (Track 2)
        self.assertEqual(m.hook(self.s.event(), self.s, r), {})
        self.s.history = [dict(id=self.s.turn, status="completed", items=[
            dict(type="userMessage", content=[dict(type="text", text="Fix auth loop")]),
            dict(type="agentMessage", phase="final_answer", text="Fixed refresh token retry."),
        ])]
        def fake_exec(model, effort, prompt, timeout=65, **kw):
            return {"should_update": True, "topic": "Fix auth loop", "status": "WIP", "icon": "🔑"}
        with patch.object(m, "catalog", return_value=[dict(id="fast-model", efforts=["low"], default="low")]), \
             patch.object(m, "read_codex_config", return_value={"is_third_party": False, "provider": "", "oss_provider": "", "default_model": "", "custom_models": []}), \
             patch.object(m, "_exec_codex_json", side_effect=fake_exec):
            res = m.stop(self.s.event("Stop", last_assistant_message="Done."), self.s, r)
        self.assertEqual(res, {"ready": True, "title": "🔑 Fix auth loop"})
        self.assertEqual(self.s.t["name"], "🔑 Fix auth loop")

        # Next turn with should_update=false keeps existing title
        self.s.advance()
        self.s.history[0].update(status="completed", items=[])
        self.assertEqual(m.hook(self.s.event(), self.s, r), {})
        with patch.object(m, "catalog", return_value=[dict(id="fast-model", efforts=["low"], default="low")]), \
             patch.object(m, "read_codex_config", return_value={"is_third_party": False, "provider": "", "oss_provider": "", "default_model": "", "custom_models": []}), \
             patch.object(m, "_exec_codex_json", return_value={"should_update": False, "topic": "Ignore"}):
            res2 = m.stop(self.s.event("Stop"), self.s, r)
        self.assertEqual(res2, {})
        self.assertEqual(self.s.t["name"], "🔑 Fix auth loop")

    def test_auto_picks_terra_and_third_party_falls_back_to_inline(self):
        official_cfg = {"is_third_party": False, "provider": "", "oss_provider": "", "default_model": "", "custom_models": []}
        models = [
            {"id": "gpt-6.3-astra", "name": "GPT-6.3-Astra", "efforts": ["low", "medium"], "default": "medium", "isDefault": True},
            {"id": "gpt-6.2-sol", "name": "GPT-6.2-Sol", "efforts": ["low", "high"], "default": "low", "isDefault": False},
            {"id": "gpt-6.1-terra", "name": "GPT-6.1 Terra", "efforts": ["low", "high"], "default": "low", "isDefault": False},
        ]
        mid, name, eff, is_tp = m.pick_auto_model(models, official_cfg)
        self.assertEqual((mid, eff, is_tp), ("gpt-6.1-terra", "low", False))

        # Third-party config/read detection -> auto resolves to Follow Chat (Track 1 inline)
        def tp_call(method, **kw):
            if method == "config/read":
                return {"config": {"model_provider": "openrouter", "model": "deepseek/deepseek-r1", "profiles": {"fast": {"model": "qwen/qwen3:32b"}}}}
            raise AssertionError(method)
        self.s.call = tp_call
        cfg = m.read_codex_config(self.s)
        self.assertTrue(cfg["is_third_party"])
        self.assertEqual([cm["id"] for cm in cfg["custom_models"]], ["deepseek/deepseek-r1", "qwen/qwen3:32b"])
        self.assertEqual(m.pick_auto_model(models, cfg), ("", "", "", True))

        r_auto = m.rules()
        self.assertEqual(r_auto["model"], "auto")
        self.assertEqual(r_auto["effort"], "low")
        # Track 1 inline activates automatically on third-party under model="auto"
        out = m.hook(self.s.event(), self.s, r_auto)
        self.assertIn("hookSpecificOutput", out)
        # Stop hook exits cleanly when auto resolves to Follow Chat on third-party
        with patch.object(m, "catalog", return_value=models):
            self.assertEqual(m.stop(self.s.event("Stop"), self.s, r_auto), {})

    def test_stop_hook_failure_never_locks_thread(self):
        r = m.rules({"model": "gpt-6.1-terra", "effort": "low"})
        self.s.history = [dict(id=self.s.turn, status="completed", items=[])]
        with patch.object(m, "catalog", return_value=[dict(id="gpt-6.1-terra", efforts=["low"], default="low")]), \
             patch.object(m, "read_codex_config", return_value={"is_third_party": False, "provider": "", "oss_provider": "", "default_model": "", "custom_models": []}), \
             patch.object(m, "_exec_codex_json", side_effect=TimeoutError("timeout")):
            with self.assertRaises(TimeoutError):
                m.stop(self.s.event("Stop"), self.s, r)
        state = m.read(m.state_path(self.s.tid))
        self.assertFalse(state.get("locked"))
        self.assertFalse(state.get("issued"))

        # Next turn still recovers and succeeds
        self.s.advance()
        self.s.history[0].update(status="completed", items=[])
        with patch.object(m, "catalog", return_value=[dict(id="gpt-6.1-terra", efforts=["low"], default="low")]), \
             patch.object(m, "read_codex_config", return_value={"is_third_party": False, "provider": "", "oss_provider": "", "default_model": "", "custom_models": []}), \
             patch.object(m, "_exec_codex_json", return_value={"should_update": True, "topic": "恢复成功", "scope": "钩子"}):
            res = m.stop(self.s.event("Stop"), self.s, r)
        self.assertEqual(res, {"ready": True, "title": "钩子｜恢复成功"})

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

        with patch.object(m, "Server") as factory, \
             patch.object(m, "catalog", return_value=[dict(id="fast-model", efforts=[])]), \
             patch.object(m, "_exec_codex_json", return_value=[{
                 "id": self.s.tid, "topic": "重构面板", "scope": "UI", "project": "工具", "status": "已完成", "reason": "已完成面板改造"
             }]):
            reader = factory.return_value.__enter__.return_value
            reader.thread.side_effect = self.s.thread
            reader.turns.side_effect = self.s.turns
            sug = m.suggest_batch(self.r, scanned, "fast-model")
        self.assertEqual(sug["suggestions"][0]["suggested"], "工具箱｜重构面板 · 已完成")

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

        with patch.object(m, "Server"), \
             patch.object(m, "catalog", return_value=[dict(id="test-model", efforts=["low"], default="low")]), \
             patch.object(m, "read_codex_config", return_value={"is_third_party": False, "provider": "", "oss_provider": "", "default_model": "", "custom_models": []}), \
             patch.object(m.subprocess, "Popen", side_effect=fake_popen):
            self.assertEqual(m.generate(r, "前端应用", "调整布局", "待验证"), "前端应用｜设置面板重排 · 待验证")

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

    def test_early_default_progress_and_first_only(self):
        for mode in ("progress", "first"):
            self.s = Mock()
            m.DESKTOP_LOGS = m.HOME / mode
            self.r["update_mode"] = mode
            self.simulate_early_title()
            self.assertTrue(self.hook())
            self.assertTrue(self.prepare()["ready"])
            self.s.t["name"] = self.title
            self.s.advance()
            self.assertEqual(bool(self.hook()), mode == "progress")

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
