"""Exercise InkTitle settings, multi-hook trust, and batch organizer MCP tools."""
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
from title_fixture import mock_server

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "plugins/ink-title"))
import panel
import titles


class Settings(unittest.TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        home = Path(folder.name)
        data = home / "ink-title"
        location = patch.multiple(titles, HOME=home, DATA=data, CONFIG=data / "rules.json", LEGACY_DATA=home / "thread-titles")
        location.start()
        self.addCleanup(location.stop)
        server = mock_server(titles)
        instance = server.start().return_value.__enter__.return_value
        self.server = instance
        self.addCleanup(server.stop)
        catalog = dict(model="demo", displayName="Demo Model", defaultReasoningEffort="low",
                       supportedReasoningEfforts=[dict(reasoningEffort="low")], isDefault=False)
        self.hooks = [
            dict(pluginId=titles.PLUGIN_ID, eventName="userPromptSubmit", enabled=True, trustStatus="trusted"),
            dict(pluginId=titles.PLUGIN_ID, eventName="stop", enabled=True, trustStatus="trusted"),
        ]
        instance.hooks = self.hooks
        instance.call.side_effect = lambda method, **kw: {
            "model/list": dict(data=[catalog]),
            "config/read": dict(config=dict(model_provider=None, oss_provider=None, model="demo", profiles={})),
            "thread/list": dict(data=[]),
        }[method]

    def call(self, name, **args):
        return panel.invoke(name, args)["structuredContent"]

    def test_read_and_model_and_strategy_switch(self):
        detail = self.call("settings.read")
        self.assertEqual(detail["values"]["naming_mode"], "并行模式 / Parallel")
        self.assertEqual(detail["schema"]["properties"]["naming_mode"]["enum"],
                         ["并行模式 / Parallel", "跟随模式 / Follow"])
        self.assertNotIn(panel.MODEL_DEFAULT, detail["schema"]["properties"]["model"]["enum"])
        self.assertEqual(detail["values"]["model"], panel.MODEL_AUTO_LABEL)
        self.assertEqual(detail["schema"]["properties"]["marker_mode"]["enum"], ["不显示 / Off", "简称 / Name"])
        self.assertIn("Demo Model", detail["schema"]["properties"]["model"]["enum"])
        self.assertFalse(titles.CONFIG.exists())
        self.call("settings.update", set={"model": "Demo Model", "effort": "低 / Low", "strategy": "图标 + 任务 / Icon + Task"})
        self.assertEqual(titles.rules()["model"], "demo")
        self.assertEqual(titles.rules()["effort"], "low")
        self.assertEqual(titles.rules()["strategy"], "status")
        self.assertEqual(titles.rules()["template"], "{icon} {topic}")
        self.call("settings.update", set={"naming_mode": "跟随模式 / Follow"})
        followed = self.call("ink_panel_load")["rules"]
        self.assertEqual((followed["naming_mode"], followed["model"], followed["effort"]), ("follow","demo","low"))
        self.assertNotIn("wait_for_title", str(self.call("settings.read")["layout"]))
        self.call("settings.update", set={"naming_mode": "并行模式 / Parallel"})
        restored = self.call("ink_panel_load")["rules"]
        self.assertEqual(restored, dict(followed, naming_mode="parallel"))
        self.assertIn("wait_for_title", str(self.call("settings.read")["layout"]))
        self.call("settings.update", set={"model": panel.MODEL_DEFAULT})  # legacy native picker
        self.assertEqual(titles.rules(), followed)

    def test_mode_migration_is_read_only_and_older_panel_preserves_explicit_mode(self):
        for legacy, mode in [({}, "parallel"), ({"model":"auto"}, "parallel"),
                             ({"model":"demo"}, "parallel"), ({"model":"", "effort":""}, "follow")]:
            titles.save(titles.CONFIG, legacy)
            loaded = self.call("ink_panel_load")
            self.assertEqual(loaded["rules"]["naming_mode"], mode)
            self.assertEqual(loaded["defaults"]["naming_mode"], "parallel")
            self.assertEqual(titles.read(titles.CONFIG), legacy)
        current = loaded["rules"]
        self.assertEqual(current["model"], "auto")
        del current["naming_mode"]
        self.call("ink_panel_save", rules=current, revision=loaded["revision"])
        self.assertEqual(titles.rules()["naming_mode"], "follow")
        for bad in ("auto", "", False, None):
            self.assertRaises(ValueError, titles.rules, {"naming_mode": bad})

    def test_terra_off_available_selected_and_saved(self):
        models = [dict(id="gpt-6.1-terra", name="Terra", efforts=["low", "high"], default="low"),
                  dict(id="demo", name="Demo", efforts=["low"], default="low")]
        with patch.object(titles, "catalog", return_value=models):
            state = self.call("ink_panel_load")
            self.assertEqual(state["rules"]["effort"], "none")
            self.assertEqual(state["defaults"]["effort"], "none")
            self.assertEqual(state["models"][0]["efforts"], ["none", "low", "high"])
            self.assertEqual(self.call("settings.read")["values"]["effort"], "关闭 / Off")
            for label, expected in (("低 / Low", "low"), ("默认 / Default", ""), ("关闭 / Off", "none")):
                self.call("settings.update", set={"effort": label})
                self.assertEqual(self.call("ink_panel_load")["rules"]["effort"], expected)
                self.assertEqual(self.call("settings.read")["values"]["effort"], label)
            self.call("settings.update", set={"model": "Demo"})
            detail = self.call("settings.read")
            self.assertEqual(detail["values"]["effort"], "低 / Low")
            self.assertNotIn("关闭 / Off", detail["schema"]["properties"]["effort"]["enum"])
            self.call("settings.update", set={"model": panel.MODEL_AUTO_LABEL, "effort": "关闭 / Off"})
            self.assertEqual(titles.rules()["effort"], "none")
            self.call("settings.update", set={"model": "Demo"})
            self.call("settings.update", set={"model": "Terra"})
            self.assertEqual(self.call("settings.read")["values"]["effort"], "关闭 / Off")
            self.call("settings.update", set={"effort": "高 / High"})
            self.assertEqual(titles.rules()["effort"], "high")
            self.call("settings.update", set={"effort": "关闭 / Off"})
            self.assertEqual(titles.rules()["effort"], "none")

    def test_legacy_icons_survive_preset_switch(self):
        r = titles.rules(dict(template="{content_icon} {scope}｜{topic}"))
        self.assertEqual(r["template"], "{icon} {scope}｜{topic}")
        r["content_icons"] = [{"icon": "🖊️", "label": "创作"}]
        self.call("ink_panel_save", rules=r, revision=titles.revision())
        self.call("settings.update", set={"strategy":"按状态推进 / By Status"})
        self.assertEqual(titles.rules()["template"], "{icon} {topic}")
        self.call("settings.update", set={"strategy":"自定义 / Custom"})
        self.assertEqual(titles.rules()["template"], r["template"])
        self.assertEqual(titles.rules()["content_icons"], r["content_icons"])

    def test_global_switch_is_independent_and_revision_guarded(self):
        legacy = {"model": "missing", "projects": {"shop": "商城"}, "template": "{project}｜{topic}"}
        titles.save(titles.CONFIG, legacy)
        state = self.call("ink_panel_load")
        self.assertTrue(state["rules"]["enabled"])
        off = self.call("ink_panel_toggle", enabled=False, revision=state["revision"])
        self.assertEqual(titles.read(titles.CONFIG), {**legacy, "enabled": False})
        self.assertFalse(self.call("settings.read")["values"]["enabled"])
        self.assertRaisesRegex(ValueError, "刷新", self.call, "ink_panel_toggle",
                               enabled=True, revision=state["revision"])
        self.assertRaises(ValueError, self.call, "ink_panel_toggle", enabled="false", revision=off["revision"])
        self.assertEqual(titles.revision(), off["revision"])
        self.assertTrue(self.call("settings.update", set={"enabled": True})["values"]["enabled"])
        self.assertEqual(titles.read(titles.CONFIG), {**legacy, "enabled": True})
        self.assertRaisesRegex(ValueError, "刷新", self.call, "ink_panel_save",
                               revision=off["revision"], rules=titles.rules({}))

    def test_wait_preference_survives_legacy_rules_and_older_panel(self):
        legacy = {"style": "keep", "model": "", "effort": ""}
        titles.save(titles.CONFIG, legacy)
        self.assertTrue(self.call("ink_panel_load")["rules"]["wait_for_title"])
        self.assertEqual(titles.read(titles.CONFIG), legacy)
        self.assertTrue(self.call("settings.read")["values"]["wait_for_title"])
        self.call("settings.update", set={"wait_for_title": False})
        self.call("ink_panel_save", rules=legacy, revision=titles.revision())
        self.assertFalse(self.call("ink_panel_load")["rules"]["wait_for_title"])
        self.assertEqual(titles.rules()["style"], "keep")
        for bad in ("false", 1, None):
            self.assertRaises(ValueError, titles.rules, {"wait_for_title": bad})

    def test_switch_custom_format_from_native_settings(self):
        label = "自定义 / Custom"
        def options():
            return self.call("settings.read")["schema"]["properties"]["strategy"]["enum"]
        self.assertNotIn(label, options())
        original = dict(strategy="custom", template="{scope}｜{topic}｜{branch}", update_mode="first")
        titles.save(titles.CONFIG, original)
        before = titles.CONFIG.read_bytes()
        self.assertIn(label, options())
        self.assertEqual(titles.CONFIG.read_bytes(), before)
        self.call("settings.update", set={"strategy": "图标 + 任务 / Icon + Task", "update_mode": "主题变化 / Topic shift"})
        r = titles.rules()
        self.assertEqual(r["template"], "{icon} {topic}")
        self.assertEqual(r["custom_strategy"], dict(template=original["template"], update_mode="first"))
        self.assertIn(label, options())
        self.call("settings.update", set={"strategy": label})
        self.assertEqual(titles.rules()["template"], original["template"])
        self.assertEqual(titles.rules()["update_mode"], "first")
        self.call("settings.update", set={"update_mode": "主题变化 / Topic shift"})
        self.assertEqual(titles.rules()["custom_strategy"]["update_mode"], "topic")

    def test_custom_slot_explicit_deletion_and_old_client(self):
        tpl = "{topic} · {date}"
        titles.save(titles.CONFIG, {"template":tpl})
        r = titles.rules({})
        del r["custom_strategy"]
        saved = self.call("ink_panel_save", rules=r, revision=titles.revision())
        self.assertEqual(saved["rules"]["custom_strategy"]["template"], tpl)
        for bad in [42, {}, {"template":"{status}","update_mode":"topic"},
                    {"template":"{topic}","update_mode":"bad"}]:
            with self.assertRaises(ValueError):
                self.call("ink_panel_save", rules={**r,"custom_strategy":bad}, revision=saved["revision"])
        self.call("ink_panel_save", rules={**r,"custom_strategy":None}, revision=saved["revision"])
        self.assertIsNone(titles.rules()["custom_strategy"])

    def test_autosave_validates_only_new_explicit_models(self):
        r = titles.rules({})
        self.call("ink_panel_save", rules=r, revision=titles.revision())
        self.server.call.assert_not_called()
        r.update(model="demo", effort="low")
        self.call("ink_panel_save", rules=r, revision=titles.revision())
        self.assertTrue(self.server.call.called)
        self.server.call.reset_mock()
        r.update(template="{icon} {topic}")
        self.call("ink_panel_save", rules=r, revision=titles.revision())
        self.server.call.assert_not_called()
        r.update(effort="not_supported")
        with self.assertRaisesRegex(ValueError, "推理强度"):
            self.call("ink_panel_save", rules=r, revision=titles.revision())
        self.assertEqual(titles.rules()["effort"], "low")

    def test_aggregated_hook_trust_status(self):
        self.assertEqual(self.call("ink_panel_load")["trust"], "trusted")
        self.hooks[1]["trustStatus"] = "untrusted"
        loaded = self.call("ink_panel_load")
        self.assertEqual(loaded["trust"], "untrusted")
        self.assertEqual(len(loaded["hooks"]), 2)
        self.hooks[1]["enabled"] = False
        self.assertEqual(self.call("ink_panel_load")["trust"], "disabled")
        self.hooks.clear()
        self.assertEqual(self.call("ink_panel_load")["trust"], "missing")

    def test_preserve_aliases_and_detect_stale_writes(self):
        r = titles.rules()
        r.update(projects={"tools": "工具箱"}, replace_projects=True)
        saved = self.call("ink_panel_save", revision="empty", rules=r)
        self.call("settings.update", set={"max_length": 25})
        self.assertEqual(titles.rules()["projects"], r["projects"])
        self.assertRaisesRegex(ValueError, "刷新", self.call, "ink_panel_save",
                               rules=r, revision=saved["revision"])
        self.assertEqual(titles.rules()["max_length"], 25)

    def test_legacy_read_does_not_write_and_marker_survives_strategy_switch(self):
        titles.save(titles.CONFIG, {"template":"{project}｜{topic} · {status}", "projects":{"app":"前端"}})
        before = titles.CONFIG.read_bytes()
        state = self.call("ink_panel_load")
        self.assertEqual(state["rules"]["marker_mode"], "name")
        self.assertEqual(before, titles.CONFIG.read_bytes())
        self.call("settings.update", set={"strategy":"按状态推进 / By Status"})
        self.assertEqual(titles.rules()["marker_mode"], "name")
        self.assertEqual(titles.rules()["projects"], {"app":"前端"})

    def test_choose_folder_cancel_and_path(self):
        with patch.object(panel.sys, "platform", "darwin"), patch.object(panel.subprocess, "run") as run:
            run.return_value.stdout = "\n"
            self.assertEqual(self.call("ink_panel_pick_folder"), {"path": ""})
            run.return_value.stdout = "/Users/demo/My App/\n"
            self.assertEqual(self.call("ink_panel_pick_folder"), {"path": "/Users/demo/My App"})
            self.assertFalse(titles.CONFIG.exists())

    def test_invalid_edits_are_atomic(self):
        for invalid in ({"max_length": 1}, {"model": "missing"}, {"enabled": "false"},
                        {"model": panel.MODEL_DEFAULT, "effort": "高 / High"}, {"strategy": "nope"}):
            result = panel.dispatch("tools/call", dict(name="settings.update", arguments={"set": invalid}))
            self.assertTrue(result["isError"])
            self.assertFalse(titles.CONFIG.exists())

    def test_app_only_actions_and_resources_and_optional_params(self):
        self.assertEqual([tool["name"] for tool in panel.TOOLS if "model" in
                          tool["_meta"]["ui"]["visibility"]], ["open_ink_title_settings", "sync_ink_title_sidebar"])
        self.assertEqual(self.call("ink_panel_sidebar"), dict(available=False, stale=[], retry=[]))
        with self.assertRaises(ValueError):
            self.call("sync_ink_title_sidebar", requestId="never-clicked")
        self.assertNotIn('data-preview="true"', panel.html())
        self.assertIn('data-preview="true"', panel.html(True))
        self.assertNotIn("<script src=", panel.html())
        legacy = panel.dispatch("resources/read", {"uri": "ui://ink-title/settings-1.3.6-native.html"})
        self.assertEqual(legacy["contents"][0]["text"], panel.html())
        self.assertRaises(panel.RpcError, panel.dispatch, "resources/read", {"uri": "other"})
        # Optional arguments for scan / projects work cleanly
        self.assertEqual(self.call("ink_panel_projects"), {"projects": []})
        self.assertEqual(self.call("ink_panel_scan"), {"threads": []})
        self.assertEqual(self.call("ink_panel_scan", cwd="", limit=5), {"threads": []})

    def test_unlock_checks_title_history_and_locked_state(self):
        tid = "00000000-0000-4000-8000-000000000008"
        path = titles.state_path(tid)
        self.server.thread.return_value = dict(id=tid, name="Mine", originator="Codex Desktop", source="vscode")
        self.server.turns.return_value = [{"id": "active"}]
        args = dict(id=tid, expected="Mine", revision=titles.name_revision([]))
        self.assertRaises(ValueError, self.call, "ink_panel_unlock", **args)
        self.assertFalse(path.exists())
        titles.save(path, {"locked": True})
        for edits in [dict(expected="Old"), dict(revision="stale")]:
            self.assertRaises(ValueError, self.call, "ink_panel_unlock", **{**args, **edits})
            self.assertTrue(titles.read(path)["locked"])
        self.call("ink_panel_unlock", **args)
        self.assertEqual(titles.read(path), dict(candidate="Mine", issued=True,
                                                turn="active", name_revision=args["revision"]))
        self.assertRaises(ValueError, self.call, "ink_panel_unlock", **args)
        self.server.call.assert_not_called()

    def test_locked_list_includes_archived_and_detected_edits_only(self):
        def row(i):
            return dict(id=f"00000000-0000-4000-8000-{i:012d}", name="Mine", preview="private",
                        cwd="/work", originator="Codex Desktop", source="vscode")
        self.server.call.side_effect = lambda method, **kw: dict(data=[row(3)] if kw["archived"] else [row(1), row(2)])
        titles.save(titles.state_path(row(1)["id"]), dict(candidate="Earlier title", issued=True))
        titles.save(titles.state_path(row(3)["id"]), dict(locked=True))
        rows = self.call("ink_panel_locked")["threads"]
        self.assertEqual([t["id"] for t in rows], [row(1)["id"], row(3)["id"]])
        self.assertEqual(set(rows[0]), {"id", "name", "cwd", "revision"})
        self.server.turns.assert_not_called()

    def test_chat_scope_is_read_only_and_separate_from_trust(self):
        tid = "00000000-0000-4000-8000-000000000001"
        self.server.thread.return_value = dict(originator="Codex Desktop", source="vscode", threadSource="user")
        self.server.turns.return_value = [{"id": "newest"}, {"id": "previous"}]
        state = titles.state_path(tid)
        self.assertEqual(panel.thread_scope(tid), "existing")
        self.assertFalse(state.exists())
        self.server.thread.return_value["name"] = "我取的标题"
        self.assertEqual(panel.thread_scope(tid), "protected")
        self.assertFalse(state.exists())
        self.server.thread.return_value["name"] = None
        titles.save(state, {"pending": "resume", "turn": "newest", "candidate": None})
        self.assertEqual(panel.thread_scope(tid), "pending")
        state.unlink()
        self.server.turns.return_value = [{"id": "first"}]
        self.assertIsNone(panel.thread_scope(tid))
        for persisted, expected in [({"locked": True}, "locked"), ({"issued": True}, "managed"),
                                    ({"turn": "first", "candidate": None}, "pending")]:
            titles.save(state, persisted)
            self.assertEqual(panel.thread_scope(tid), expected)
            self.assertEqual(titles.read(state), persisted)
        self.assertIsNone(panel.thread_scope("../not-an-id"))
        self.assertNotIn("threadScope", self.call("ink_panel_load"))

    def test_brand_is_bundled_and_older_links_load(self):
        for old_uri in panel.LEGACY_URIS:
            content = panel.dispatch("resources/read", dict(uri=old_uri))["contents"][0]
            self.assertEqual(content["text"], panel.html())
        for preview in (True, False):
            self.assertIn(f'data-version="{panel.VERSION}"', panel.html(preview))
        self.assertIn("InkCat.bind(", content["text"])
        self.assertIn("INK_I18N", content["text"])
        self.assertNotIn('src="../', content["text"])
