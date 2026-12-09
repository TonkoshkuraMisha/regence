#!/usr/bin/env bash
# --- FILE: scripts/dev/merge_queue.sh ---
# Merges several open pull requests one after another, the way branch protection allows (01.12.2026): for each
# PR, rebase its branch on the fresh dev, resolve conflicts in the plan files (KEEP_BOTH: ToDo.md and the done-tasks
# archive docs/history/todo-done.md - parallel tasks add lines to the same places) by keeping both sides, push, wait
# for the three required CI checks and merge. If dev moved meanwhile and the PR conflicts again (another PR of the
# queue was merged first), it is rebased and checked again, up to MAX_ROUNDS times. Any other conflict stops that PR.
# Usage, from any directory: bash scripts/dev/merge_queue.sh PR:worktree-folder ...
#   (worktree-folder is a sibling of the main checkout, e.g. 416:regence-fairplay; a plain branch checkout works too).
REQUIRED='["Backend Tests and Linters","Frontend Lint, Test and Build","Production images smoke test"]'
KEEP_BOTH="ToDo.md docs/history/todo-done.md"
MAX_ROUNDS=3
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
# Rebases the current branch on origin/dev, resolving KEEP_BOTH files; fails (and aborts) on any other conflict.
rebase_on_dev() {
  git fetch -q origin
  git rebase -q origin/dev >/dev/null 2>&1 && return 0
  while [ -d "$(git rev-parse --git-path rebase-merge)" ]; do
    for f in $(git diff --name-only --diff-filter=U); do
      case " $KEEP_BOTH " in
        *" $f "*) python -c "$RESOLVER" "$f" && git add "$f" ;;
        *) echo "CONFLICT in $f"; git rebase --abort; return 1 ;;
      esac
    done
    GIT_EDITOR=true git rebase --continue >/dev/null 2>&1 || true
  done
}

for item in "$@"; do
  pr=${item%%:*}; wt=${item#*:}
  cd "$(dirname "$(git rev-parse --show-toplevel)")/$wt" || { echo "#$pr no worktree"; continue; }
  for round in $(seq 1 $MAX_ROUNDS); do
    rebase_on_dev || { echo "#$pr stopped"; continue 2; }
    git push -q --force-with-lease >/dev/null 2>&1
    sleep 90
    # Every required check must have reported, not only some: "length > 0" let a PR merge on the first one to finish
    # while the others had not even started (task 45.20, F-9).
    until [ "$(gh pr checks $pr --json name,bucket --jq "[.[] | select(.name as \$n | $REQUIRED | index(\$n))] | length == ($REQUIRED | length) and all(.bucket != \"pending\")" 2>/dev/null)" = "true" ]; do sleep 60; done
    if [ "$(gh pr checks $pr --json name,bucket --jq "[.[] | select(.name as \$n | $REQUIRED | index(\$n))] | all(.bucket == \"pass\")")" != "true" ]; then
      echo "#$pr RED: $(gh pr checks $pr --json name,bucket --jq '[.[]|select(.bucket=="fail")|.name]|join(", ")')"
      continue 2
    fi
    # dev may have moved while CI ran: a conflicting PR is rebased and checked again.
    [ "$(gh pr view $pr --json mergeable --jq .mergeable)" = "CONFLICTING" ] && continue
    # A refused merge says why (it used to be silenced, and the queue went on as if it had merged).
    gh pr merge $pr --merge >/dev/null || echo "#$pr MERGE REFUSED (see the message above)"
    echo "#$pr $(gh pr view $pr --json state --jq .state)"
    continue 2
  done
  echo "#$pr still conflicting after $MAX_ROUNDS rounds"
done
