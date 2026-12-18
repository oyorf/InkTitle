# InkTitle installation checks for Codex

Use the same workflow on macOS and native Windows. Run the checks below from the downloaded repository root. Reply in the user's language.

## Before installation

1. Verify the source is `https://github.com/oyorf/InkTitle`. Use a clean, complete checkout or extracted archive, including `.agents/plugins/marketplace.json`. Use a persistent user-owned directory outside the current project. Never overwrite an existing folder. On macOS the folder remains the registered marketplace.
2. Inspect the platform installer, plugin manifest, MCP configuration and [hook commands](../plugins/ink-title/hooks/hooks.json) before running anything. Stop if you find unexpected behavior. Use the same local account and Codex configuration as the desktop app. Do not use elevated privileges or change the user's rules, hook trust, or chats.
3. Check `codex plugin add --help`, `codex plugin marketplace list` and `codex plugin list`. If InkTitle is already installed, verify the source and report its status. Ask before replacing a marketplace, overwriting an existing installation, or migrating from `thread-titles`. If a dependency is missing, explain what is needed and ask before installing it.
4. Select the matching runtime below. Stop on the first failed check. Do not run both installers.

## macOS

Check that both `/usr/bin/python3` and `python3` are Python 3.9 or newer. Run `zsh ./install.sh`. Keep the source directory in place.

## Native Windows

Use Windows PowerShell and the native Codex CLI. If `%LOCALAPPDATA%\InkTitle\marketplace` already exists, check for conflicts before writing to it. Use Python 3.9 or newer. With the Python launcher, run `py -3 -B -X utf8 install_windows.py --launcher "py -3" --check`. If only `python` is available, use `python -B -X utf8 install_windows.py --check`. Wait for a successful exit and the final `PASS` message. Repeat the same command without `--check` to install. Keep the generated marketplace directory in place.

## Verify installation

Check `codex plugin marketplace list` for the expected local path and `codex plugin list` for the installed plugin `ink-title@ink-title`. Report any failures or disabled status. Tell the user which directory to keep. Ask them to restart Codex, review the two InkTitle hooks (`UserPromptSubmit` and `Stop`) under Settings → Hooks, and open InkTitle settings in a new chat. Installation alone does not confirm hook approval or a live title update.
