#!/usr/bin/env bash
# --- FILE: scripts/dev/lost_work_report.sh ---
# Finds work that exists only on this machine and may be lost when switching machines (owner request 02.12.2026):
# commits whose changes are not in origin/dev (compared by content, so a rebased or squashed copy counts as present;
# a commit whose title is in origin/dev is marked "same title in dev" - usually a rebased copy with a resolved conflict),
# stashes, uncommitted changes in every worktree, and commits reachable only from the reflog (a deleted branch).
# Read-only: it changes nothing. Run on each machine from the repository:  bash scripts/dev/lost_work_report.sh
set -u
git fetch -q --all --prune 2>/dev/null || echo "(fetch failed - comparing with the last known origin/dev)"
DEV_TITLES=$(mktemp); git log origin/dev --format=%s > "$DEV_TITLES"; trap 'rm -f "$DEV_TITLES"' EXIT
echo "== machine: $(hostname)   repository: $(git rev-parse --show-toplevel)   origin/dev: $(git log -1 --format='%h %cs' origin/dev)"

echo; echo "== 1. Local branches with changes missing from origin/dev"
for branch in $(git for-each-ref refs/heads --format='%(refname:short)'); do
  missing=$(git cherry origin/dev "$branch" 2>/dev/null | grep -c '^+')
  if [ "$missing" != "0" ]; then
    echo "-- $branch: $missing commit(s), last $(git log -1 --format=%cs "$branch"), pushed: $(git rev-parse -q --verify "origin/$branch" >/dev/null && echo yes || echo NO)"
    git cherry -v origin/dev "$branch" | grep '^+' | cut -c44- | head -8 | while read -r subject; do
      in_dev=$(grep -Fxc -- "$subject" "$DEV_TITLES"); echo "     $subject$([ "$in_dev" != "0" ] && echo '   [same title in dev]')"
    done
  fi
done

echo; echo "== 2. Stashes"
git stash list --date=short | sed 's/^/   /' || true

echo; echo "== 3. Uncommitted changes per worktree (.env, bin/ and node_modules ignored)"
git worktree list --porcelain | sed -n 's/^worktree //p' | while read -r tree; do
  changes=$(git -C "$tree" status --porcelain | grep -v '^?? \.env$' | grep -v '^?? bin/' | grep -v node_modules)
  [ -n "$changes" ] && { echo "-- $tree"; echo "$changes" | head -15 | sed 's/^/     /'; }
done

echo; echo "== 3b. Finished worktrees to remove (clean, their branch merged into origin/dev): git worktree remove <path>"
git worktree list --porcelain | sed -n 's/^worktree //p' | while read -r tree; do
  [ "$tree" = "$(git rev-parse --show-toplevel)" ] && continue
  clean=$(git -C "$tree" status --porcelain | grep -v '^?? \.env$' | grep -v '^?? bin/' | grep -v node_modules)
  if [ -z "$clean" ] && git merge-base --is-ancestor "$(git -C "$tree" rev-parse HEAD)" origin/dev 2>/dev/null; then
    echo "   $tree"
  fi
done

echo; echo "== 4. Commits only in the reflog (deleted or reset branches), changes missing from origin/dev"
git log --reflog --no-merges --format='%H %cs %s' --not --remotes 2>/dev/null | while read -r sha date subject; do
  if [ -n "$(git cherry origin/dev "$sha" "$sha^" 2>/dev/null | grep '^+')" ]; then
    branches=$(git branch --contains "$sha" --format='%(refname:short)' 2>/dev/null | head -1)
    in_dev=$(grep -Fxc -- "$subject" "$DEV_TITLES")
    [ -z "$branches" ] && echo "   $date ${sha:0:9} $subject$([ "$in_dev" != "0" ] && echo '   [same title in dev]')"
  fi
done | sort -r | head -40

echo; echo "== Done. Anything listed in 1-4 exists only here: push it (a branch + pull request) or decide to drop it."
