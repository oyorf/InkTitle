#!/bin/zsh
set -eu
cd "${0:A:h}"
export PATH="$HOME/.local/bin:$PATH"

if ! command -v codex >/dev/null || ! codex plugin add --help >/dev/null; then
  print -u2 'Install or update the Codex CLI first. InkTitle requires the codex plugin add command.'
  exit 1
fi
# The hooks use the system Python. The settings server uses python3 on PATH.
for interpreter in /usr/bin/python3 python3; do
  if ! "$interpreter" -I -B -c 'import sys; sys.exit(sys.version_info < (3, 9))'; then
    print -u2 "InkTitle needs Python 3.9 or newer. Check $interpreter --version."
    exit 1
  fi
done

codex plugin marketplace add "$PWD"
codex plugin add ink-title@ink-title

print 'InkTitle installed. Keep this folder in place. Restart Codex and start a new chat.'
print 'For automatic naming, review UserPromptSubmit and Stop under Settings > Hooks.'
print 'Say "Open InkTitle settings" (or 「打开 InkTitle 设置」) to check the panel.'
