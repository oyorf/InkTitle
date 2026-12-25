<p align="center">
  <picture>
    <source media="(max-width: 600px)" srcset="previews/banner-en-compact.svg">
    <img src="previews/banner-en.svg" width="100%" alt="InkTitle · Keep Codex chat titles up to date">
  </picture>
</p>

<p align="center">
  <a href="https://github.com/oyorf/InkTitle/releases/latest"><img src="https://img.shields.io/github/v/release/oyorf/InkTitle?label=Release&color=7433dd" alt="Latest Release"></a>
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

Still staring at sidebar titles stuck on your first prompt long after the task moved on?

**InkTitle** is a local Codex desktop plugin that keeps sidebar chat titles aligned with your current task—paired with a settings studio for custom formats and batch cleanup.

- **Tracks topic shifts**: Automatically updates the title when a conversation pivots, while staying stable on follow-ups.
- **5 presets + Format Blocks**: Start with built-in strategies or combine icon, module, type, branch, and date in English or Chinese.
- **Batch-rename older chats**: Filter threads by folder, review and edit suggested titles, then apply only what you confirm.
- **Project markers**: Prefix titles with short project names so similar tasks stay clear in Recents.
- **Respects manual edits**: Any title you edit by hand is automatically locked against overwrites.

## Title formats

**By Module** is the default. Here is how each preset formats the same task:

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

**Requirements**: Codex desktop app + Python 3.9+. Supports macOS and native Windows (Windows has been tested in simulation only; see [Windows notes (中文)](WINDOWS.md)).

### Option 1: Install or upgrade via Codex (Recommended)

Send this prompt in the Codex desktop app:

```text
Install or upgrade InkTitle to the latest release from https://github.com/oyorf/InkTitle, following docs/install.md for environment checks and platform steps.
```

> [!NOTE]
> Codex follows [docs/install.md](docs/install.md) to verify your environment, scripts, and hooks first, preserves your settings on upgrades, stops to ask on conflicts, and leaves hook approval to you.

### Option 2: Manual CLI install

<details>
<summary>Show macOS / Windows commands</summary>

**macOS** (clone into a persistent folder and keep it registered as your local marketplace):

```sh
git clone https://github.com/oyorf/InkTitle.git
cd InkTitle
zsh ./install.sh --check && zsh ./install.sh
```

**Native Windows (PowerShell)**:

```powershell
git clone https://github.com/oyorf/InkTitle.git
cd InkTitle
py -3 -B -X utf8 install_windows.py --launcher "py -3" --check
py -3 -B -X utf8 install_windows.py --launcher "py -3"
```

You can also double-click `Install InkTitle.command` (macOS) or `Install InkTitle.cmd` (Windows) after downloading the repository. See [docs/install.md](docs/install.md) for full checks.

</details>

### Finish setup

1. **Restart and trust hooks**: Keep the registered local marketplace folder in place. Quit and reopen Codex, then review and trust InkTitle’s `UserPromptSubmit` and `Stop` hooks under **Settings → Hooks**.
2. **Open the settings studio**: Start a new chat and send **“Open InkTitle settings”** to pick a strategy, choose a model, or toggle auto-naming.

## Key features

### Rename older chats in batches

Even with **Auto-naming** turned off, you can run a one-time cleanup whenever you want:

1. Open **Organize**, pick a folder, and select chats.
2. Click **Suggest titles**, compare each suggestion with the original, edit inline, or uncheck items.
3. Click **Apply changes** to write only selected titles that actually changed.

### Project markers

When browsing multiple repos in **Recents**, assign short names under **Markers** (e.g., `Shop | Fix login` vs. `Blog | Fix login`). If you group chats by project folder, leave markers off to avoid repetition. [View comparison (中文)](tests/marker-views/README.md)

### Manual rename protection

Once you edit a chat title yourself, InkTitle pauses auto-naming for that thread. To re-enable it later without changing the current title, open **Paused chats** in the top-right corner of the panel.

## Privacy and usage

InkTitle runs locally and updates titles strictly through your local Codex interface—no third-party backend is involved. Switch naming modes under **General → Naming mode**:

| Mode | How it works | Quota notes |
| --- | --- | --- |
| **Parallel mode** (default) | Starts a separate background naming request when you send a message | Uses separate model quota; lets you pick a lighter model and reasoning effort without affecting your main chat |
| **Follow mode** | Appends naming instructions to your current turn for the active model | No separate naming request |

> [!TIP]
> - **Batch renaming** sends selected thread excerpts when you click **Suggest titles**, using model quota even if you discard the suggestions.
> - Exported settings JSON may contain local paths and personal rules—review before sharing.
> - Audit the code directly: [Hook definitions](plugins/ink-title/hooks/hooks.json) · [Title handling](plugins/ink-title/titles.py).

## FAQ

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

- **Update Timing** defaults to **Topic shift**: follow-ups keep the title while new topics update it. Switch to **First only** to name each chat once.
- Short messages still follow your chosen format, and attachments use your caption instead of turning file paths into titles.

See [User guide (中文)](docs/guide.md#标题何时更新) for full behavior details.

</details>

<details>
<summary>How do I uninstall InkTitle?</summary>

Run in your terminal:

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
