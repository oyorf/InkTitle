#!/bin/zsh
set -eu
cd "${0:A:h}"
if (( $# > 1 )) || [[ $# == 1 && "${1:-}" != --check ]]; then
  print -u2 'Usage: zsh install.sh [--check]'
  exit 1
fi
# The hooks use the system Python. The settings server uses python3 on PATH.
for interpreter in /usr/bin/python3 python3; do
  if ! "$interpreter" -I -B -c 'import sys; sys.exit(sys.version_info < (3, 9))'; then
    print -u2 "InkTitle needs Python 3.9 or newer. Check $interpreter --version."
    exit 1
  fi
done

cli=$(/usr/bin/python3 -I -S -B plugins/ink-title/titles.py install-cli)
if [[ "${1:-}" == --check ]]; then
  print -r -- "$cli"
  exit 0
fi
"$cli" plugin marketplace add "$PWD"
"$cli" plugin add ink-title@ink-title

print 'InkTitle installed. Keep this folder in place. Restart Codex and start a new chat.'
print 'For automatic naming, review SessionStart, UserPromptSubmit and Stop under Settings > Hooks.'
print 'Say "Open InkTitle settings" (or 「打开 InkTitle 设置」) to check the panel.'
