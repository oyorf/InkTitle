<p align="center">
  <picture>
    <source media="(max-width: 600px)" srcset="previews/banner-en-compact.svg">
    <img src="previews/banner-en.svg" width="100%" alt="InkTitle · Keep Codex chat titles up to date">
  </picture>
</p>

<p align="center">
  <a href="README.md">简体中文</a> · <strong>English</strong>
</p>

<p align="center">
  <a href="#quick-install"><strong>Quick install</strong></a> · <a href="#title-formats">Title formats</a> · <a href="#privacy-and-usage">Privacy</a>
</p>

**InkTitle** is a Codex desktop plugin that updates chat titles in the sidebar as your task changes. Choose from six presets, build a custom format, or rename older chats in batches. InkTitle keeps titles you edit by hand.

## Quick install

On macOS or Windows, copy this prompt into a chat in the Codex desktop app and send it.

```text
Install InkTitle for Codex from
the following repository.
https://github.com/oyorf/InkTitle

Detect my OS. Check dependencies,
scripts and hooks. Install using
docs/install.md, then verify it.
Preserve my settings. Ask before
resolving any conflicts. Leave
hook approval to me.
```

Quit and reopen Codex. Under **Settings → Hooks**, review InkTitle’s `UserPromptSubmit` and `Stop` hooks. Trust both to enable automatic naming.

Send **“Open InkTitle settings”** in a new chat to change title formats, choose a model, or turn off auto-naming. [Privacy and usage](#privacy-and-usage)

## Title formats

By Module is the default. Here’s how each preset formats the same task.

| Preset | Example |
| --- | --- |
| By Module | Login \| Fix code expiry |
| Icon + Task | 🔑 Fix code expiry |
| Task + Status | Fix code expiry · To verify |
| By Task Type | [Bug] Fix code expiry |
| By Git Branch | fix/login · Fix code expiry |
| Minimal Latest | Fix code expiry |

Use **Format Blocks** to combine fields. For example, icon, module, and topic give you **🎨 Settings | Dark mode**. Titles can be in English or Chinese.

![InkTitle settings with six presets, a live title preview, and format blocks](previews/strategy-en.png)

### Project names

In **Markers**, assign a short name to each project folder. This helps distinguish **Shop | Fix login** from **Blog | Fix login** in Recents. If you group chats by project, you can leave the prefix off. Switching sidebar views doesn’t change existing titles. [Compare the two views (中文)](tests/marker-views/README.md)

## Rename older chats

You can turn off **Auto-naming** and still run a one-time cleanup.

1. Open **Organize**, choose a folder, and select chats.
2. Click **Suggest titles**. Compare each suggestion with the original, edit it, or uncheck the chat.
3. Click **Apply changes**. InkTitle updates only the selected titles that have changed.

[Select chats](previews/organize-select.png) · [Review suggestions](previews/organize.png) · [Check results](previews/organize-done.png) (sample data, Chinese UI)

## Privacy and usage

InkTitle runs locally and uses Codex to update titles. In **General**, the default model setting is **Auto**. It uses a separate model with OpenAI and follows the current chat when it detects a third-party provider.

- **Follow current chat** adds naming instructions to your message. The current model handles the title in the same request.
- **Separate model** sends selected excerpts to the chosen model after a reply. This uses additional model quota. If the request fails or times out, InkTitle skips that update.
- **Batch renaming** sends selected chat titles, excerpts, and project information when you click **Suggest titles**. Generating suggestions uses model quota even if you discard them.

Exported settings may contain local paths and personal rules. Check them before sharing. [Hook definitions](plugins/ink-title/hooks/hooks.json) · [Title handling](plugins/ink-title/titles.py)

## Uninstall

```sh
codex plugin remove ink-title@ink-title
codex plugin marketplace remove ink-title
```

Uninstalling keeps existing titles and local settings. [User guide (中文)](docs/guide.md) · [Developer notes (中文)](docs/guide.md#本地配置与调试)
