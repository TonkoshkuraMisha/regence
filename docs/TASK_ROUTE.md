# Task route: the fixed steps and files of every task

Owner decision of 08.12.2026: every task follows one route with one set of files, and the route keeps growing with
what we learn. `CLAUDE.md` (section 0) sends every session here at the start of each task.

**How this file grows.** Whenever a review, an audit, CI, an incident or the owner finds something the route missed, the
fix's pull request also adds the missing step, file or lesson here - one line, with the date and where it came from.
A lesson that a test or a guard can enforce becomes that test instead (CLAUDE.md, section 5, rule 8), and the line here
names the guard. Stale lines are corrected, not left.

---

## 1. Before code (every task)

Read, in this order - the whole of each named part, not from memory:

| # | What | Why |
|---|---|---|
| 1 | `ToDo.md`: the task's own text and the "Now" block | the scope, the owner's words, what is already done |
| 2 | `docs/owner-decisions/README.md`: the decisions of the task's area | the owner's choices are not re-decided |
| 3 | `CLAUDE.md` sections 2, 4, 5 | invariants, development rules, quality gates |
| 4 | `docs/STANDARD.md` Appendix D.3 (review checklist) and "Daily cold audit" (the ten bug classes) | what the self-review will check - known before writing, not after |
| 5 | `docs/ARCHITECTURE.md`: the section of the area; then the modules from the module map (`CLAUDE.md` section 3) and their tests | where the change belongs and what already exists (DRY) |
| 6 | The area files below | the rules that are easy to miss |

Area files:

| Area | Read also |
|---|---|
| Kids, privacy, contact | `src/services/kid_mode.py` (its description lists every channel a child is protected on - the change must keep all of them), `contact_rules.py`, `docs/guide/PLATFORM_GUIDE.md` section 13 |
| Live game, clocks, WebSocket | `src/api/websockets.py` header (short sessions, `ActionContext.release_db`), `game_state.py`, `docs/STANDARD.md` D.1-D.2 |
| Rating, tournaments, arenas | `rating.py`, `tournament_rules.py`, `arena.py` and their pure-rule tests |
| Auth, sessions, tokens | `auth_sessions.py`, `frontend/src/services/authToken.ts`, `gameSocket.ts` |
| Data, migrations | `CLAUDE.md` invariant 4, the last migration in `migrations/versions/` as a template |
| Operations, deploy, backups | `DEPLOY.md`, `docs/STANDARD.md` D.4 |
| Anything a player sees | the current look and the reference sites (rule 9 of `CLAUDE.md` section 5); `docs/guide/PLATFORM_GUIDE.md` and its `.uk.md` copy |

A risk area (`CLAUDE.md` section 5, rule 2) starts with the mini-spec (`docs/STANDARD.md` Appendix C.2): invariants,
failure scenarios, the test for each.

## 2. While coding

- A found defect: first a test that fails on the old code, then the fix.
- Locks, transactions, Redis atomicity: a test in `tests/integration` on real PostgreSQL and Redis.
- Time and randomness are inputs: an injected clock on the server, fake timers in Vitest.
- Client changes: test the lifecycle (reconnect, token refresh, two tabs, a late reply), not only the screen.
- Player-facing text: keys in both `en` and `uk` catalogs; the server returns codes.

## 3. Before the pull request

1. Read the own diff against D.3 and the ten bug classes, line by line.
2. Run the targeted tests, `ruff`, `mypy`, client `lint` and `tsc`; `npm run build` for client changes.
3. Update in the same pull request: the module description, `docs/ARCHITECTURE.md`, the guide (en and uk) if a player
   sees it, `DEPLOY.md` / `.env.example` for settings, `ToDo.md` (task status, "Now" block) and
   `docs/history/todo-done.md`.
4. A risk area: an independent review by a fresh agent that did not write the change. Give it the diff, the mini-spec,
   this file's sections 1 and 3, and the area files. Answer every finding in the pull request: fixed (with its test),
   recorded as a task, or explained.
5. The pull request text: what and why, the mini-spec table (scenario → test), the review's findings and answers.

## 4. Merge and release

- Merge only on a complete green CI run on a branch up to date with `dev` (the ruleset "protect dev and master").
- Something players see is merged only after the owner compared it by eye.
- Release: `WORKFLOW.md` step 6 (version in three places, tag, notes) and `docs/STANDARD.md` D.4. The server step and
  the post-deploy checks (health, error rate, a smoke game) go to the owner as a list.

---

## Lessons learned

Newest first. Each line: the date, the lesson, where it came from, the guard if there is one.

- 08.12.2026 - A shell heredoc running Python turns `"\n"` inside a string into a real newline and breaks a regex in the
  file it writes; edit such lines with the editor tool. (44.5)
- 08.12.2026 - The WebSocket test runner (`tests/test_ws_actions._run`) closes its socket at the end, and a disconnect
  ends spectating: a test of "a spectator who is still watching" must add the spectator directly, or it passes without
  checking anything. (44.4, found while writing the test)
- 08.12.2026 - A module-level client store (like `services/presence.ts`) keeps its timers between tests of one file:
  reset it in `afterEach`, or a timer made under fake timers blocks the next test. (44.1, `Social.test.tsx`)
- 08.12.2026 - A test that mocks `fetch` for a whole page answers every request the page makes; a new background
  request (a poll, a store) must survive an unexpected body. (44.1, CI on `ArenaPages.test.tsx`)
- 08.12.2026 - A new field in an API answer breaks tests that compare the whole answer; search the tests for the
  endpoint before changing its shape. (44.1, `test_moderation.py`)
- 08.12.2026 - A protection added on one channel must be checked on every channel that shows the same data: the
  presence dot review found the live list, PGN, summary and spectators of a child's game. Map the channels with a search
  agent before coding. (44.1 → 44.4 → 44.5)
- 08.12.2026 - `gh pr update-branch` cannot update a pull request that changes a workflow file (missing `workflow` scope);
  merge `origin/dev` locally and push. (43.1)
- 08.12.2026 - Background test runs on a 16 GB host are killed for memory; the full run's proof is CI, locally run the
  targeted tests. (Mr Work)
