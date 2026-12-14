# Regence - FORGE map

Last updated: 2026-12-14 · By: agent

FORGE (the global skill in `~/.claude/skills/forge`) keeps project memory in `.forge/`. Regence already has its own
place for every record, enforced by tests and the daily cold audit, so FORGE keeps **no records here** - only this map
(owner decision 14.12.2026, `docs/owner-decisions/README.md`, section 19). `CLAUDE.md` wins over FORGE everywhere.

## Where FORGE's records live in Regence

| FORGE looks for | In Regence |
|---|---|
| `PROJECT.md`: product, stack, commands, layout | `CLAUDE.md` sections 1-3, `docs/ARCHITECTURE.md`, `README.md`, `python project_status.py` |
| `SESSION-LOG.md`: the last session and the next step | the "Now" block at the top of `ToDo.md` (Ukrainian) |
| the history of sessions | `docs/history/todo-done.md` (Ukrainian) |
| `DECISIONS.md`: decisions | `docs/owner-decisions/README.md` (Ukrainian, the owner's decisions); dated rules in `CLAUDE.md` |
| `docs/adr/` | ADR-001 and on in `docs/STANDARD.md`, "Architecture decision records" |
| `LEARNINGS.md` (`/forge learn`) | a guard test first (`CLAUDE.md` 5.8); otherwise one line in "Lessons learned" of `docs/STANDARD.md` |
| `work/<task>/`: research, plan, progress | the task text in `ToDo.md`, the mini-spec in the pull request (`CLAUDE.md` 5.2), a draft `wip:` PR to pause |
| quality gates | `docs/STANDARD.md`: the ten bug classes, review checklist D.3, the launch gate; `CLAUDE.md` section 5 |
| metrics and SLO | `docs/STANDARD.md`, Regence project profile, "Metrics and SLO" |
| environments and deploy | `DEPLOY.md` |

## FORGE commands here

- `/forge` (session start) = `CLAUDE.md` section 0, "Session start".
- `/forge save` = `CLAUDE.md`, "Finishing a task": the "Now" block, the archive entry, the docs, a commit and a pull
  request. Nothing is written to `.forge/`.
- `/forge learn` = a guard test, or a "Lessons learned" line in `docs/STANDARD.md`, in the pull request of the fix.
- `/forge handoff` = the "Now" block plus a draft pull request; `scripts/sync_host.ps1 -Leave` for uncommitted work.
- `/forge init` must not create `SESSION-LOG.md`, `DECISIONS.md` or `LEARNINGS.md` here again.
- FORGE modes, knowledge and subagents (`forge-researcher`, `forge-reviewer`, `forge-simplifier`, `forge-verifier`) are
  tools and are used as they are; a `forge-reviewer` run counts as the independent review of `CLAUDE.md` 5.7.
