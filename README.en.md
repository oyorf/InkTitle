<p align="center">
  <picture>
    <source media="(max-width: 600px)" srcset="previews/banner-en-compact.svg">
    <img src="previews/banner-en.svg" width="100%" alt="InkTitle · Keep Codex chat titles up to date">
  </picture>
</p>

<p align="center">
  <a href="plugins/ink-title/plugin.json"><img src="https://img.shields.io/badge/Source-v2.2.2-7433dd" alt="Source v2.2.2"></a>
  <a href="https://github.com/oyorf/InkTitle/releases/latest"><img src="https://img.shields.io/github/v/release/oyorf/InkTitle?label=Release&color=534968" alt="Latest Release"></a>
  <img src="https://img.shields.io/badge/Platform-macOS%20%7C%20Windows-534968" alt="Platform">
  <img src="https://img.shields.io/badge/Codex-Desktop%20Plugin-292331" alt="Codex Desktop Plugin">
</p>

<p align="center">
  <a href="README.md">简体中文</a> · <strong>English</strong>
</p>

<p align="center">
  <a href="#title-formats">Title formats</a> ·
  <a href="#quick-install"><strong>Quick install</strong></a> ·
  <a href="#key-features">Features</a> ·
  <a href="#privacy-and-usage">Privacy &amp; usage</a> ·
  <a href="#faq">FAQ</a> ·
  <a href="docs/guide.md">Guide (中文)</a>
</p>

---

**InkTitle** is a Codex desktop plugin that updates sidebar titles as your task changes. Send a screenshot of a DNS error and you might get `🌐 Network | DNS lookup failed`. Ask how to fix it and the title stays. Switch to a database lock timeout and the title changes with the task.

- **Customize the format.** Start with five presets or combine an icon, module, task type, project name, branch, and date in English or Chinese.
- **Organize older chats.** Filter by folder, review suggestions, and apply selected changes in batches. Search and undo title changes on this device.
- **Keep manual edits.** InkTitle pauses auto-naming for a chat when it detects a manual rename.

**v2.2.2** improves [titles for screenshots and files](#screenshots-and-files). If your first message includes a captioned attachment, InkTitle waits until Codex sets its default title or the reply ends before saving the final title. If a late Codex default replaces the first title, InkTitle checks the write history and desktop logs before restoring it without another model call.

## Title formats

**By Module** is the default. The table shows the same task in all five formats.

| Preset | Example |
| --- | --- |
| By Module (default) | `Login \| Fix code expiry` |
| Icon + Task | `🔑 Fix code expiry` |
| By Task Type | `[Fix] Fix code expiry` |
| By Git Branch | `fix/login · Fix code expiry` |
| Minimal Latest | `Fix code expiry` |

Use **Format Blocks** or a custom template to mix fields—for example, combining icon, module, and topic produces `🎨 Settings | Dark mode`.

![InkTitle settings studio with five presets, live preview, and format blocks](previews/strategy-en.png)

<details>
<summary>More screenshots (Batch organize &amp; Project markers — Chinese UI sample data)</summary>

<br>

| Batch organize: review and edit suggestions | Project markers: Recents vs. Grouped |
| :---: | :---: |
| <img src="previews/organize.png" alt="Batch organize review UI (sample data)" width="380"> | <img src="previews/markers-dark.png" alt="Project markers settings (sample data)" width="380"> |

</details>

## Quick install

You need the Codex desktop app, a working Codex CLI, and Python 3.9 or later. InkTitle has been tested on macOS. Native Windows support has been tested in simulation only. See [Windows notes (中文)](WINDOWS.md).

### Install or upgrade with Codex

Send this prompt in the Codex desktop app. New installs and upgrades both use the [latest stable GitHub release](https://github.com/oyorf/InkTitle/releases/latest).

```text
Install or upgrade InkTitle from https://github.com/oyorf/InkTitle.
Find the stable GitHub release marked Latest and use the source at its exact tag.
Follow docs/install.md from that tag to check the environment and install the plugin.
Preserve my settings and leave hook approval to me. Verify that the installed version matches the release tag.
```

> [!NOTE]
> To install a specific version, include its tag in the prompt. To try unreleased changes, explicitly request the `main` branch.

### Manual installation

<details>
<summary>Show macOS / Windows commands</summary>

Download **Source code (zip)** from the [latest release](https://github.com/oyorf/InkTitle/releases/latest). Extract it to a permanent folder and check that it contains `.agents/plugins/marketplace.json`. Open a terminal in the extracted repository root and run the commands for your platform.

**macOS**

```sh
zsh ./install.sh --check && zsh ./install.sh
```

**Native Windows (PowerShell)**

```powershell
py -3 -B -X utf8 install_windows.py --launcher "py -3" --check
if ($LASTEXITCODE -ne 0) { throw "InkTitle check failed" }
py -3 -B -X utf8 install_windows.py --launcher "py -3"
```

You can also double-click `Install InkTitle.command` (macOS) or `Install InkTitle.cmd` (Windows) after downloading the repository. See [docs/install.md](docs/install.md) for full checks.

</details>

### Finish setup

1. Keep the registered marketplace folder in place. Quit and reopen Codex.
2. Under **Settings → Hooks**, review InkTitle’s `SessionStart`, `UserPromptSubmit`, and `Stop` hooks before trusting them. An upgrade may require another review.
3. Start a new chat and send **“Open InkTitle settings”**. Check that the version at the top of the panel matches the release tag you installed.

## Key features

### Screenshots and files

In the default Parallel mode, InkTitle analyzes the material you send. A screenshot of an error or a log excerpt can be enough to name the chat immediately. When you include an instruction with an image, the title reflects your request, such as `🔑 Login | Round the verification button`.

If the filename or image leaves the topic unclear, InkTitle can use the final reply to name the chat or refine a tentative title. Progress messages during tool use do not trigger naming requests.

### Title history and undo

Open **General → Title history and undo**, search for an old or new title, select entries, and click **Undo selected**. InkTitle checks each saved revision and skips active chats and manual edits. **Activity** shows recent requests, titles kept locally, and errors.

### Rename older chats in batches

You can organize older chats even with **Auto-naming** turned off.

1. Open **Organize**, pick a folder, and select chats.
2. Click **Suggest titles**, compare each suggestion with the original, edit inline, or uncheck items.
3. Click **Apply changes** to write only selected titles that actually changed.

### Project markers

When browsing multiple repos in **Recents**, assign short names under **Markers** (e.g., `Shop | Fix login` vs. `Blog | Fix login`). If you group chats by project folder, leave markers off to avoid repetition. [View comparison (中文)](tests/marker-views/README.md)

### Manual rename protection

Once you edit a chat title yourself, InkTitle pauses auto-naming for that thread. To re-enable it later without changing the current title, open **Paused chats** in the top-right corner of the panel.

## Privacy and usage

InkTitle runs a local service. When naming needs a model, Codex sends the relevant information to your configured model provider. Choose a mode under **General → Naming mode**.

| Mode | How it works | Usage |
| --- | --- | --- |
| **Parallel mode** (default) | Clear acknowledgments and brief rewordings can keep the title locally. Other naming requests run alongside the main reply. | Separate model usage with independent model and reasoning settings. Attachment refinement can make an extra request. |
| **Follow mode** | Adds naming instructions to the current turn for the active chat model. | No separate naming request. |

- **Attachments.** Parallel mode can send up to two local images in low detail, each up to 20 MiB, to a vision-capable naming model. It may also send captions, text excerpts, filenames, or a summary of the final reply. Custom models receive text only. Low-detail images and filtered text may still contain sensitive information.
- **Batch renaming.** Clicking **Suggest titles** sends selected titles, excerpts, and project information to the model and uses quota even if you discard the suggestions.
- **Local data.** Rules, previous and current titles, and diagnostics live under `$CODEX_HOME/ink-title/`, which defaults to `~/.codex/ink-title/`. Check exported settings for local paths and personal rules before sharing.

[Hook definitions](plugins/ink-title/hooks/hooks.json) · [Naming logic](plugins/ink-title/engine_core.py) · [Attachment handling](plugins/ink-title/attachments.py)

## FAQ

<details>
<summary>Why does a reply sometimes take a little longer to finish?</summary>

Parallel mode enables **General → Wait for title at reply end** by default. If the title is still pending, InkTitle waits up to five seconds so Codex can refresh the sidebar. Turn it off to finish the reply immediately. The title may appear later. Attachment refinements and extracted-text jobs can finish in the background after the timeout.

</details>

<details>
<summary>What if the sidebar still shows an older title?</summary>

Open Settings and click **Sync stale titles**. The counter only includes confirmed InkTitle writes whose local sidebar entry is still outdated (disabled at `0`). Clicking sends a sync request in the current Codex chat to reapply saved titles and may use model quota. See [Guide · Sync stale titles (中文)](docs/guide.md#补刷异常标题).

</details>

<details>
<summary>Does upgrading overwrite my existing chat titles?</summary>

No. Upgrades leave historical chat titles untouched and preserve your saved rules and manual-rename locks.

</details>

<details>
<summary>How are short messages, follow-ups, and attachments handled?</summary>

- With the default **Topic shift** setting, follow-ups keep the title and new topics update it. Switch to **First only** to name each chat once.
- Short messages still follow your chosen format, and attachments can use your caption, images, or text excerpts.

See [User guide (中文)](docs/guide.md#标题何时更新) for full behavior details.

</details>

<details>
<summary>How do I uninstall InkTitle?</summary>

Run both commands in your terminal.

```sh
codex plugin remove ink-title@ink-title
codex plugin marketplace remove ink-title
```

Uninstalling keeps existing titles and your local config (`~/.codex/ink-title/rules.json`).

</details>

## Documentation

- [User guide (中文)](docs/guide.md) — Custom templates, model & reasoning settings, stale title sync, local config, and dev tests
- [Installation checks](docs/install.md) — Full pre-install and verification checklist for macOS and Windows
- [Windows notes (中文)](WINDOWS.md) — Native Windows setup and verification checklist
- [Performance and regression tests (中文)](tests/bench/README.md) — Immediate host reads, attachment naming, and text controls
