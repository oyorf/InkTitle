<p align="center">
  <picture>
    <source media="(max-width: 600px)" srcset="previews/banner-en-compact.svg">
    <img src="previews/banner-en.svg" width="100%" alt="InkTitle · Keep Codex chat titles up to date">
  </picture>
</p>

<p align="center">
  <a href="README.md">简体中文</a> · <strong>English</strong> · Source v2.1.0 · Local test build · <a href="https://github.com/oyorf/InkTitle/releases/latest">Latest release</a>
</p>

<p align="center">
  <a href="#quick-install"><strong>Quick install</strong></a> · <a href="#title-formats">Title formats</a> · <a href="#privacy-and-usage">Privacy</a>
</p>

**InkTitle** is a Codex desktop plugin that updates chat titles in the sidebar as your task changes. Choose from five presets, build a custom format, or rename older chats in batches. InkTitle keeps titles you edit by hand.

> This branch tests V2.1. The install instructions below still target the stable v1.3.7 tag. V2 adds local follow-up detection, connection reuse, title history, guarded undo and diagnostics. V2.1 reuses a private naming thread per chat and improves follow-up and idle behavior. See [V2.1 notes](docs/v21.md) and the [benchmark protocol](tests/bench/README.md).

## Quick install

For a new install or an upgrade, send this prompt in the Codex desktop app on macOS or native Windows. Windows support has been tested in simulation only. [Installation checks](docs/install.md) · [Windows notes (中文)](WINDOWS.md)

```text
Install or upgrade InkTitle from tag v1.3.7 in this repository.
https://github.com/oyorf/InkTitle

Follow docs/install.md to check my OS, dependencies, scripts and hooks.
If installed, check the version and marketplace path first. Keep my settings.
Ask before replacing an installation or marketplace, or resolving a conflict.
Follow the installation steps for my platform in docs/install.md.
Verify the version and enabled status. Tell me which folder to keep.
Leave hook approval to me.
```

Keep the folder registered as your local marketplace. After installing or upgrading, quit and reopen Codex. Review InkTitle’s `UserPromptSubmit` and `Stop` hooks under **Settings → Hooks** before trusting them.

Send **“Open InkTitle settings”** in a new chat and check that **v1.3.7** appears at the top. You can change title formats, choose a model, or turn off auto-naming here. [Privacy and usage](#privacy-and-usage)

## Title formats

By Module is the default. Here’s how each preset formats the same task.

| Preset | Example |
| --- | --- |
| By Module | Login \| Fix code expiry |
| Icon + Task | 🔑 Fix code expiry |
| By Task Type | [Fix] Fix code expiry |
| By Git Branch | fix/login · Fix code expiry |
| Minimal Latest | Fix code expiry |

Use **Format Blocks** to combine fields. For example, icon, module, and topic give you **🎨 Settings | Dark mode**. Titles can be in English or Chinese.

![InkTitle settings with five presets, a live title preview, and format blocks](previews/strategy-en.png)

### Short messages and topic changes

Even a one-word message follows your format. “Test” can produce **Chat | Test** by default or **🧪 Chat | Test** with the icon enabled. If the model omits a selected module or icon, InkTitle fills it in locally based on the topic. It skips the branch when none is available.

**General → Update Timing** defaults to **Topic shift**. Asking “What’s 2+3?” after “Test” starts a new topic and changes the title. Follow-ups on the same task keep the title. Choose **First only** to name each chat once.

Upgrading leaves existing chats alone. The next time InkTitle names a chat, it can fill in missing fields only if it recognizes the incomplete format and confirms it wrote the title and you haven’t edited it.

For attachments, InkTitle uses the caption you write after the Codex file list. If there’s no caption, it skips the list to keep file paths out of the title.

### Project names

In **Markers**, assign a short name to each project folder. This helps distinguish **Shop | Fix login** from **Blog | Fix login** in Recents. If you group chats by project, you can leave the prefix off. Switching sidebar views doesn’t change existing titles. [Compare the two views (中文)](tests/marker-views/README.md)

## Sync stale sidebar titles

Open Settings and click **Sync stale titles**. The button counts verified InkTitle writes from 1.3.1 onward that still show an older local sidebar entry. It skips synchronized, manually renamed, active, and archived chats. Each click sends a request in the current Codex chat for up to 20 titles and may use model quota. Codex reapplies the saved names and InkTitle checks the sidebar catalog in read-only mode. If the panel cannot send the request, it shows text you can send within five minutes. Failed automatic writes have a separate retry action.

## Rename older chats

You can turn off **Auto-naming** and still run a one-time cleanup.

1. Open **Organize**, choose a folder, and select chats.
2. Click **Suggest titles**. Compare each suggestion with the original, edit it, or uncheck the chat.
3. Click **Apply changes**. InkTitle updates only the selected titles that have changed.

[Select chats](previews/organize-select.png) · [Review suggestions](previews/organize.png) · [Check results](previews/organize-done.png) (sample data, Chinese UI)

## Privacy and usage

InkTitle runs locally and uses Codex to update titles. Choose **Parallel mode** or **Follow mode** under **General → Naming mode**. Parallel mode is the default.

GPT-6.1 Terra defaults to **Off** for title generation. Updates preserve your saved choice. Change it under **General → Reasoning Effort**. Your chat keeps its own reasoning setting.

- **Follow mode** adds naming instructions to your message. The current model handles the title in the same request.
- **Parallel mode** starts a separate naming request in the background when you send a message. A new message in the same chat cancels the previous job. Requests already sent may still use quota.
- **Batch renaming** sends selected chat titles, excerpts, and project information when you click **Suggest titles**. Generating suggestions uses model quota even if you discard them.

In Parallel mode, **General → Wait for title at reply end** is on by default. If the reply finishes first, InkTitle waits up to 5 more seconds to help the sidebar refresh. It then cancels unfinished work. Title changes already sent to Codex stay in place. Turn this off to finish immediately and let naming continue in the background. The title may appear later.

Exported settings may contain local paths and personal rules. Check them before sharing. [Hook definitions](plugins/ink-title/hooks/hooks.json) · [Title handling](plugins/ink-title/titles.py)

## Uninstall

```sh
codex plugin remove ink-title@ink-title
codex plugin marketplace remove ink-title
```

Uninstalling keeps existing titles and local settings. [User guide (中文)](docs/guide.md) · [Developer notes (中文)](docs/guide.md#本地配置与调试)
