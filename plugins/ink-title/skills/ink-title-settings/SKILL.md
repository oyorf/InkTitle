---
name: ink-title-settings
description: Open the InkTitle settings & organizer panel inside Codex to configure naming strategies, models, project aliases, or batch-organize sidebar thread titles. 打开 InkTitle 设置面板，配置命名策略、模型、项目别名或批量整理侧栏标题。
---

When the user asks to open InkTitle settings, configure thread naming strategies, or organize sidebar titles in the UI, call this plugin's `open_ink_title_settings` MCP tool with `{}`. Opening the panel does not modify settings or any thread title on its own.

If the tool is not yet loaded in the current turn, or if the embedded UI failed to render, resolve `<this-file-dir>/../../panel.py` and quote its absolute path. On macOS run `/usr/bin/python3 -I -B "<path>" preview`. On native Windows use `py -3 -I -B -X utf8 "<path>" preview` or replace `py -3` with `python` as specified by the installed plugin's mcp.json. Keep the terminal session running, read the loopback URL it prints, and open that URL in the right-hand pane using `codex_app`'s `open_in_codex` tool (`browser` type). Do not open an external browser app. If neither tool is available, guide the user to Codex Plugins → InkTitle → Settings.

If the panel reports untrusted or pending hooks, remind the user to review and trust InkTitle's `UserPromptSubmit` and `Stop` hooks in Codex Settings → Hooks. Never approve or alter hook trust settings on the user's behalf.
