# InkTitle installation checks for Codex

Use the same workflow on macOS and native Windows. Run the checks below from the downloaded repository root. Reply in the user's language.

## Before installation

1. Verify the source is `https://github.com/oyorf/InkTitle`. Use the requested branch or tag and verify the version in `plugins/ink-title/plugin.json` before installing. If the user specifies neither, prefer the latest release tag. Use a clean, complete checkout or extracted archive, including `.agents/plugins/marketplace.json`. Use a persistent user-owned directory outside the current project. Never overwrite an existing folder. On macOS the folder remains the registered marketplace.
2. Inspect the platform installer, plugin manifest, MCP configuration and [hook commands](../plugins/ink-title/hooks/hooks.json) before running anything. Stop if you find unexpected behavior. Use the same local account and Codex configuration as the desktop app. Do not use elevated privileges or change the user's rules, hook trust, or chats.
3. Check the CLI and list marketplaces and plugins using the commands for your platform below. If InkTitle is already installed, verify the installed version, source, and marketplace path, report its status, and preserve the user's personal settings. Stop and ask before replacing a marketplace, overwriting an existing installation, migrating from `thread-titles`, or resolving any conflict. If a dependency is missing, explain what is needed and ask before installing it.
4. Select the matching runtime below. Stop on the first failed check. Do not run both installers.

## macOS

Run the following from the repository root. The installer requires Python 3.9 or newer for both `/usr/bin/python3` and `python3`. In check mode it starts a local app-server with a temporary home, checks the hooks, turns, configuration and model list APIs, then verifies the plugin add command. It returns the selected CLI path without installing anything. The terminal's default `codex` may be a different version.

```sh
cli="$(zsh ./install.sh --check)" &&
  "$cli" plugin marketplace list &&
  "$cli" plugin list
```

After the checks pass, run `zsh ./install.sh`. Keep the source directory in place. Use the same commands above to verify the installation. No symlinks or PATH edits are required.

## Native Windows

Check `codex plugin add --help`, `codex plugin marketplace list` and `codex plugin list`.

Use Windows PowerShell and the native Codex CLI. If `%LOCALAPPDATA%\InkTitle\marketplace` already exists, check for conflicts before writing to it. Use Python 3.9 or newer. With the Python launcher, run `py -3 -B -X utf8 install_windows.py --launcher "py -3" --check`. If only `python` is available, use `python -B -X utf8 install_windows.py --check`. Wait for a successful exit and the final `PASS` message. Repeat the same command without `--check` to install. Keep the generated marketplace directory in place.

## Verify installation

Repeat the platform-specific list commands. Check the installed version, expected marketplace path, and enabled status of `ink-title@ink-title`. Report any failures or disabled status. Tell the user which directory to keep. Ask them to restart Codex, review the InkTitle handlers for the installed version (asynchronous `SessionStart`, `UserPromptSubmit`, and `Stop` in v2.2.2) under Settings → Hooks, and open InkTitle settings in a new chat. Installation alone does not confirm hook approval or a live title update.
