#!/usr/bin/env bash
# --- FILE: scripts/dev/merge_queue.sh ---
# Merges several open pull requests one after another, the way branch protection allows (01.12.2026): for each
# PR, rebase its branch on the fresh dev, resolve conflicts in ToDo.md by keeping both sides (parallel tasks add lines
# to the same "Now" block), push, wait for the three required CI checks and merge. Any other conflict stops that PR.
# Usage, from any directory: bash scripts/dev/merge_queue.sh PR:worktree-folder ...
#   (worktree-folder is a sibling of the main checkout, e.g. 416:regence-fairplay; a plain branch checkout works too).
REQUIRED='["Backend Tests and Linters","Frontend Lint, Test and Build","Production images smoke test"]'
RESOLVER='
import re, sys
p = sys.argv[1]
s = open(p, encoding="utf-8").read()
def keep_both(m):
    ours, theirs = m.group(1), m.group(2)
    extra = "".join(line + "\n" for line in theirs.splitlines() if line + "\n" not in ours)
    return ours + extra
s = re.sub(r"<<<<<<< [^\n]*\n(.*?)=======\n(.*?)>>>>>>> [^\n]*\n", keep_both, s, flags=re.S)
open(p, "w", encoding="utf-8").write(s)
'
for item in "$@"; do
  pr=${item%%:*}; wt=${item#*:}
  cd "$(dirname "$(git rev-parse --show-toplevel)")/$wt" || { echo "#$pr no worktree"; continue; }
  git fetch -q origin
  if ! git rebase -q origin/dev >/dev/null 2>&1; then
    while [ -d "$(git rev-parse --git-path rebase-merge)" ]; do
      conflicts=$(git diff --name-only --diff-filter=U)
      if [ "$conflicts" != "ToDo.md" ] && [ -n "$conflicts" ]; then echo "#$pr CONFLICT in $conflicts - stopped"; git rebase --abort; continue 2; fi
      [ -n "$conflicts" ] && python -c "$RESOLVER" ToDo.md && git add ToDo.md
      GIT_EDITOR=true git rebase --continue >/dev/null 2>&1 || true
    done
  fi
  git push -q --force-with-lease >/dev/null 2>&1
  sleep 90
  until [ "$(gh pr checks $pr --json name,bucket --jq "[.[] | select(.name as \$n | $REQUIRED | index(\$n))] | length > 0 and all(.bucket != \"pending\")" 2>/dev/null)" = "true" ]; do sleep 60; done
  if [ "$(gh pr checks $pr --json name,bucket --jq "[.[] | select(.name as \$n | $REQUIRED | index(\$n))] | all(.bucket == \"pass\")")" = "true" ]; then
    gh pr merge $pr --merge >/dev/null 2>&1; echo "#$pr $(gh pr view $pr --json state --jq .state)"
  else
    echo "#$pr RED: $(gh pr checks $pr --json name,bucket --jq '[.[]|select(.bucket=="fail")|.name]|join(", ")')"
  fi
done
