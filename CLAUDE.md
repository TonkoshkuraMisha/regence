# regence: architecture and project rules

## Language policy (owner decision of 23.11.2026 — applies to everything, always)
- **Only two languages: English (primary) and Ukrainian.** The site's default language is English; the client has
  exactly two catalogs, `en` and `uk`. **Russian must not appear anywhere** — not in the UI, content, code, comments,
  docs, tests, data or scripts. Chinese and Hindi may be added later (keep the language list data-driven:
  `frontend/src/i18n/core.ts` and the server's `LANGUAGES` constants), but nothing is built for them now.
- **The owner writes to you in Russian; you implement everything immediately in English and Ukrainian.** Never
  answer in, translate into or store Russian in the project. Chat replies to the owner stay in Russian (that is
  the conversation, not the project).
- **English everywhere in the repository:** code, identifiers, comments, docstrings, commit messages, PR texts,
  test names, technical docs (`docs/ARCHITECTURE.md`, `DEPLOY.md`, `WORKFLOW.md`, `ATTRIBUTION.md`, `docs/RESEARCH.md`, `docs/STANDARD.md`,
  `docs/TASK_ROUTE.md`, this file).
- **Everything the outside world sees is English (owner decision 29.11.2026):** `README.md` (the page GitHub shows),
  the repository description, PR and release texts, anything published on external resources. Keep `master` (the
  default branch on GitHub) released from `dev` so it does not show stale content.
- **Ukrainian for the files the owner reads fast while developing:** `README.uk.md` (a Ukrainian copy of the README:
  update both together), `ToDo.md` (with the owner's section, former `TodoMe.md`),
  `docs/owner-decisions/` (the owner's decision papers), `docs/guide/PLATFORM_GUIDE.uk.md` (the Ukrainian copy of the
  platform guide `docs/guide/PLATFORM_GUIDE.md`: update both together), `docs/history/todo-done.md` (the archive of done tasks). When you add a line to them, write it in Ukrainian
  (keep the English primary names of code, files and commands as they are).
- **Player-facing text:** lessons, explanations, UI strings — `en` is the source, `uk` the translation, both always
  complete. No other language keys in lesson/content JSON.
- **Guard:** `tests/test_language_policy.py` fails on Russian-only letters (yo, hard sign, yery, reversed e) anywhere in tracked text and on
  any Cyrillic in code files (`*.py`, `*.ts`, `*.tsx`, except the Ukrainian catalog and content).

## 0. Session protocol (save tokens — always follow)
**Every task follows `docs/TASK_ROUTE.md` (owner decision of 08.12.2026):** the fixed steps and the fixed files to read
before code, while coding, before the pull request and at merge, by area, plus the lessons learned. Read its sections
1-4 at the start of each task (it is short). It is a living file: whenever a review, an audit, CI, an incident or the
owner shows that the route missed something, the same pull request adds the step, the file or the lesson there.

**Session start:**
1. Read ONLY the first ~40 lines of `ToDo.md` (the "▶ Now" block). Do not read the whole `ToDo.md` unless asked.
2. For the overall picture use `python project_status.py` and `docs/ARCHITECTURE.md` (sections → files → data →
   tests); do not re-read modules just for an overview.
3. Read files from the module map (section 3) directly. For large files, read the needed line range only.
4. For wide searches across many files ("where is X used", "find all places of Y") use the Explore subagent: the
   main context should receive the result, not the file contents.
5. When calling the Task tool (subagents) for reading, searching and cross-checking comments, always pass
   `model="sonnet"` explicitly.

**While working:**
- Do not re-read a file you already read in this session unless it changed.
- Do not print whole files in answers; show only changed fragments.
- Tests: first targeted (the needed file/test); full run only before the commit.
- Tools (owner decision of 09.12.2026, `WORKFLOW.md` section 6): production errors - Sentry, logs and metrics -
  Grafana Cloud, library docs - Context7 (connectors of the owner's claude.ai account); a visible change - before/after screenshots from the UI stand
  `frontend/scripts/ui-stand.mjs` in the pull request.
- Do not edit this `CLAUDE.md` in the middle of a session unless asked (it resets the prompt cache).

**GitHub is the only shelf (owner decision of 02.12.2026 — always, without being reminded).** The owner works from three
machines and cannot remember what was left where. Nothing may exist only on one machine:
- Any work that is paused, postponed, frozen, experimental or half-done goes to GitHub at once, on its own branch with
  a **draft pull request** (title starting `wip:` or `freeze:`) and a line in the "▶ Now" block of `ToDo.md` saying
  where it is and how to resume. No stashes, no local-only branches, no "I will push it later".
- Frozen features live in a `freeze/<name>` branch with a draft PR that is not merged until the owner reopens them
  (example: `freeze/regence-studio`, #446).
- At the start of a session run `bash scripts/dev/lost_work_report.sh`; anything it lists is pushed (or, with the
  owner's consent, dropped) before new work starts. Before the owner switches machines, and whenever a task stops
  midway, push everything (`scripts/sync_host.ps1 -Leave` does it for uncommitted changes).

**Daily cold audit (owner decision of 03.12.2026 - always, without being reminded).** The whole system is read cold
every day: a scheduled routine audits the last 24 hours of `dev` plus the day's slice of a weekly rotation and opens a
pull request `audit: cold audit YYYY-MM-DD` that records findings in `ToDo.md` (sprint 39), the tech-debt register and
the cold audit log (`docs/STANDARD.md`, "Daily cold audit"; procedure - `WORKFLOW.md`, section 5). It runs in the cloud,
not on any of the three hosts, and its only output is that pull request. At session start, on whichever host:
`gh pr list --state all --search "audit: cold audit" --limit 3`; merge an open one after green CI and take its P0
tasks before anything else; if the latest is older than 24 hours, run the audit by hand (the result goes to GitHub only). Before every pull request, check your own diff against the ten bug classes listed there.

**Finishing a task (mandatory before /clear):**
1. Rewrite the "▶ Now" block at the start of `ToDo.md` (≤ 15 lines, Ukrainian).
2. Mark the task `[x]` in `ToDo.md` (keep its header and any "Залишилось" line there) and write the task result as one
   entry into its section of the done-tasks archive `docs/history/todo-done.md`.
3. Update descriptions: the docstring of the changed module, and, if the behaviour of a section, a setting or the set
   of modules changed, `docs/ARCHITECTURE.md`, `DEPLOY.md` / `.env.example` and the module map below (rule 6); if something a
   player sees or can do changed, the platform guide `docs/guide/PLATFORM_GUIDE.md` and its Ukrainian copy.
4. Commit with a clear message; then a pull request into `dev`, green CI, merge (`WORKFLOW.md`, step 5).

## Compact instructions
On /compact or auto-compaction keep: the current task goal, the list of changed files, decisions and their reasons,
the latest test errors (error text only) and the next step. Drop: full test and command outputs, contents of files
that were read, intermediate diffs, rejected options.

## 1. Stack and running checks (save output tokens!)
- Backend: Python 3.14, FastAPI, SQLAlchemy 2.0 (asyncpg), Redis 7.4, Celery, python-chess, Stockfish (production - the Debian package of the image, 17.x; development - the release `start_dev.ps1` downloads).
- Frontend: React 19, TypeScript, Vite 6, Tailwind CSS v4, chess.js, Vitest, Playwright.
- Check commands (ALWAYS quiet, so the context is not flooded):
  - Environment: `uv sync` (Python 3.14 from `.python-version`, packages strictly from `uv.lock`); run the commands
    below through `uv run`.
  - `uv run ruff check . --quiet`
  - `uv run mypy` (print only errors; for long output `mypy | tail -30`)
  - `uv run python -m pytest -q --tb=short --no-header` (or targeted: `uv run pytest tests/test_xxx.py -q --tb=short`)
  - `cd frontend && npm run lint && npx vitest run --reporter=dot`
  - Before pushing a branch with client changes run `npm run build`: only it catches type errors.
  - Playwright locally only on explicit request (in CI it runs on the built images).

## 2. Hard project invariants (the rules of Part II of ToDo.md)
**Engineering standard (owner decision of 01.12.2026):** every change also follows `docs/STANDARD.md#system-prompt-principal-architect-staff-engineer-devops-and-tech-lead-for-an-online-chess-portal`
(server authority, rules proved by tests, an honest clock, rating applied once, no lost moves, CI gates, boards that fit
the window, no flicker); Regence's profile and decisions — `docs/STANDARD.md#regence-project-profile-for-the-engineering-standard`. The gaps
against it and their order are sprint 35 in `ToDo.md`; the owner's choices are `docs/owner-decisions/README.md` (section 07).

1. **Two languages (en / uk):** NOT ONE player-facing string in server or JSX code. The server returns codes
   (`src/core/errors.py`, `coach.*`, `botComments.*` keys, theme codes); the client builds the text from
   `frontend/src/i18n/messages/{en,uk}.ts`. Keys and parameters in both catalogs must match.
2. **Fair play:** endpoints with engine evaluation/moves (`/analysis/*`, `/bots/move`, `/bots/custom-move`,
   `/bots/draw-offer`, `/chess960/move`, `/chess960/bot-move`, `/repertoires/{id}/opponent`) are guarded by the
   `forbid_engine_help_during_game` dependency (`src/api/fair_play.py`) during a PvP game and are marked in ladder and
   tournament sessions (`src/services/ladder.py`, scopes `ladder` and `tournament`).
3. **Engine budget:** Stockfish is called ONLY through `get_engine_pool(path).acquire()`
   (`src/services/engine_pool.py`). CI tests do not use the binary — test with mocks or the static analyzer with a
   fixed seed.
4. **Database:** create Alembic migrations ONLY when `src/models/` changes — `alembic revision --autogenerate` or by
   hand following the neighbours (CI applies them to an empty database and compares with the models:
   `alembic check`); there is exactly one migration head. In WebSocket code (`src/api/websockets.py`) use short
   sessions per action (`ActionContext.release_db` before sending to the network).
5. **Content cleanliness:** no names of third-party commercial programs from the 2000s, their personalities or copied
   texts. Every asset must have a free licence and an entry in `ATTRIBUTION.md`.
6. **Descriptions:** the owner reviews the project through documentation and comments. Every module has a docstring
   (in client files — a comment at the top): what it does, by which rules and where it takes data from (table, file,
   setting, external source). If you change behaviour, fix the description in the same pull request. Comments are in
   **English**; they must not contain player-facing strings, but rule 1 also applies to `assert` and exception
   messages.
7. **Openness (owner decisions of 17.11.2026 and 10.12.2026):** no splitting of players by strength. Public tournaments
   and every arena of the site's schedule are open to any registered player; any player may challenge any other. An
   organiser of a custom tournament may limit entry by membership (club, team), invitation or entry code - never by
   rating, strength or game count. Do not add rating or game-count thresholds or "only for peers" tournaments. The only
   restriction is fair play (the `is_cheater` flag). Forbid as little as possible: whatever can be done without a ban is
   allowed (owner, 10.12.2026). Pairing by closeness of
   points and rating inside an arena and the own rating range of a player challenge are not a ban but an order of
   choice.

## 3. Map of key modules (read the needed file directly, do not search again)
- **State and plan:** `python project_status.py` (summary), `ToDo.md` (the "▶ Now" block at the start + "Done/Left"
  sections), `docs/ARCHITECTURE.md` (structure by sections).
- **Bots and style:** `src/services/bots/base.py` (`HistoricalBot`, strength window around
  `strength_reference_move`), `style.py` (rules `Rule/Group/FirstOf`), `personality.py` (`BotPersonalityConfig`,
  `ERROR_RATE_CURVE`), `archetypes.py`, `calibration.py` + `calibration.json`.
- **Mentor and tactics:** `src/services/mentor_service.py` (detector of 20 motifs + SEE), `positional.py`
  (positional features), `coach.py` (template and arrow assembly), `move_check.py` (move check + Redis cache),
  `themes.py` (registry of themes in sections A–L, the `goal` of a theme).
- **Puzzles and trainers:** `src/services/puzzles.py`, `personal_puzzles.py`, `defense_drills.py`,
  `drill_generator.py`, `generated_drills.py`, `mate_patterns.py`.
- **Tournaments and ladder:** `src/services/tournaments.py`, `tournament_rules.py`, `tournament_simulation.py`
  (Celery queue `simulation`), `tournament_career.py`, `time_machine.py`, `ladder.py`; custom tournaments any player
  organises (sprint 47) - `src/services/events.py`, `event_rules.py` (over an arena row, `src/api/events.py`); client
  `components/events/`, `services/events.ts`, `services/eventWizard.ts`.
- **Arenas and conferences:** `src/services/arena.py` (rules, points, berserk, reminders), `arena_schedule.py`
  (schedule by conference), `conferences.py` (countries, standings, Cup), `src/api/arenas.py`,
  `src/api/conferences.py`; frontend `components/arena/`, `services/arenas.ts`, `services/conferences.ts`. The
  design — `docs/RESEARCH.md#arenas-between-players-fair-rules-schedule-time-controls-groups`.
- **Communication:** `src/services/notifications.py`, `direct_messages.py`, `feed.py`, `attachments.py`,
  `civility.py`, `moderation.py`, `league.py` (teams), `study_room.py`; frontend `components/social/`.
- **Background tasks:** `src/worker/tasks.py`, `src/worker/celery_app.py` (queues `analysis` / `simulation` / `notify`, beat
  schedule), enqueueing from the API — `src/services/task_dispatch.py`.
- **PvP and WebSocket:** `src/api/websockets.py`, `src/services/game_state.py` (atomic moves in Redis, clocks and
  lag quota, `game_deadlines`, `reconcile_unfinished_games`), `matchmaker.py`, `connection_manager.py`, `rating.py`,
  `anticheat.py`.
- **Frontend — board core:** `frontend/src/components/Chessboard.tsx`, hooks in `chessboard/hooks/` (`useClock.ts`,
  `usePremoves.ts`, `useBotGame.ts`, `useCoachMode.ts`, `useGameSocket.ts`, `useBoardKeyboard.ts` — keyboard play),
  `chessboard/annotations.tsx`, `chessboard/AuxBoard.tsx`, `chessboard/gameChat.ts` (game chat), `GameViewer.tsx`.
- **Frontend — network and tests:** a component calls `services/*.ts`, and a service reaches the server only through
  `frontend/src/services/http.ts` (`apiRequest` / `apiFetch`; there is no own `fetch` anywhere); in tests a move is
  made by clicks through `frontend/src/test/boardMoves.ts`.
- **Library, course, repertoire:** `src/services/library.py` (PGN import, `repair_text`, `ends_in_mate`),
  `pawn_structures.py`, `game_themes.py`, `cbh_reader.py`, `structure_quiz.py`, `miniatures.py`, `repertoire*.py`; frontend
  `content/supercourse.ts`, `content/mustKnow.ts`, `components/learn/SupercoursePage.tsx`, `components/library/`,
  `components/repertoire/`.
- **Frontend — sections:** `components/puzzles/` (`PuzzlesPage.tsx`, `PuzzleBoard.tsx`, `DefenseTrainer.tsx`,
  `GeneratedDrills.tsx`, `TrainingPanel.tsx`, `SolutionReplay.tsx`), `components/learn/` (`LearnPage.tsx`,
  `LessonPlayer.tsx`), `components/tournaments/`, `components/xray/` + `services/xray/xrayUtils.ts`.

## 4. Development rules (owner requirement of 17.11.2026 — follow in every task)
- **Single responsibility (SOLID).** A route in `src/api/` only validates input, the limit and fair play and calls a
  service; rules and calculations live in `src/services/`; pure rules without a database or network go into a
  separate module (like `tournament_rules.py`, `arena_schedule.py`) so that a simple test checks them. A component
  renders, a hook or `services/*.ts` talks to the network.
- **Extend with data, not by editing many places.** A new kind of anything is an entry in a registry
  (`ACTION_HANDLERS`, `themes.py`, `COUNTRIES`, `DAY_PLAN`, `beat_schedule`), not a new `if` branch in several files.
- **Do not repeat yourself (DRY).** Before writing, find what exists: error codes (`src/core/errors.py`), limits
  (`src/api/rate_limit.py`), the engine pool, `season_bounds`, `classify_time_control`, `berserk_fields` and so on.
  If something repeats a second time, move it to a shared function and call it from both places. One source of
  truth: the server computes, the client shows.
- **Comment the "why" and the "where from".** A docstring on every new module, class and public function (rule 6);
  a constant — what it means and what it affects; a non-obvious decision — the reason. Do not paraphrase code and do
  not leave stale comments: if behaviour changed, fix the description.
- **No magic numbers and no dead code.** Rule numbers are named constants at the top of the module; installation
  settings go to `src/core/config.py` and `.env.example`. Delete unused code, do not comment it out.
- **Errors explicitly.** A refusal is a code from the registry with parameters, not a string and not a silent
  `except`; catch an exception only where it is clear what to do with it, and log it with context.
- **Self-review before every pull request (owner decision of 03.12.2026, after the external review).** Read your
  own diff against the ten bug classes of `docs/STANDARD.md` ("Daily cold audit") and the review checklist D.3: CPU or
  sync work inside `async def`, the hot-path order, sessions held across network I/O, a protection missing on one of
  the channels (kid mode covers spectators, notifications and push too), "check, then write" without atomicity, client
  codes used against their meaning, stale comments. Green tests do not prove these - races, blocking and order are not
  seen by functional tests. Where a class can be checked mechanically, it has a guard test (`test_no_blocking_hash.py`,
  `test_no_silent_except.py`, `test_alert_runbooks.py`); add one when you fix a new class.
- **Tests together with code.** New behaviour — a test of the client's real path (an HTTP request or a WebSocket
  message) plus a test of the pure rules; fix time and randomness in tests (clock substitution, seed) instead of
  relying on machine speed. A found bug — first a test that catches it.
- **Small steps.** One task — one branch and one pull request; fix an incidental finding outside the task in a
  separate pull request or record it in `ToDo.md`.
- **Security and personal data.** Validate player input on the server; secrets only in `.env`; erase personal data
  (e-mail, country) on account deletion (`src/services/account.py`) and do not send it outside.

## 5. Quality gates before launch (owner decision of 03.12.2026, after two outside reviews found ~50 defects)

The reviews of 03.12 found defects that green tests and task-by-task work had let through (post-mortem PM-001 in
`docs/STANDARD.md`). The gaps were not missing rules but missing **proof under real conditions**. From now on:

1. **Feature freeze, then all features, then launch.** No new features, only defects, proof and operations, until
   the defects of the reviews are closed and the existing features are proved (sprint 40 in `ToDo.md`). Only the owner
   lifts the freeze, by name (lifted 10.12.2026 for custom tournaments, sprint 47). The owner confirmed (03.12.2026): the launch needs **all** features - the remaining ones
   are built after the freeze under these same rules - and every item of the launch gate (`docs/STANDARD.md`, "Launch
   readiness gate") green.
2. **Risk areas need a mini-spec and a failure test first.** Live game, clocks, rating, auth and sessions, kids and
   privacy, money, data and migrations, backups and deploy. Before code: a mini-spec (Appendix C.2) in the pull request
   - invariants, the failure scenarios (concurrency, network drop, restart, Redis or DB loss, time passing) and which
   test proves each. A scenario without a test is not handled.
3. **Proof on real infrastructure, not only fakes.** Anything that relies on a lock, a transaction, a unique key,
   Redis atomicity or ordering gets a test in `tests/integration` on real PostgreSQL and Redis (SQLite and fakeredis do
   not enforce `FOR UPDATE`, isolation or Redis semantics). Concurrency is proved with two parallel calls, not argued.
4. **Time is a test input.** Every lifetime and deadline (tokens, sessions, tickets, clocks, TTLs, reminders, grace
   periods) is tested past its end with an injected clock, on the server and in the client (fake timers in Vitest) -
   "what happens in minute 16, hour 25, day 15".
5. **The client's lifecycle is tested, not only its screens.** Reconnects, token refresh during a game, two tabs, a
   dropped and restored network, a stale event arriving late - each with a test of `gameSocket` / the game hooks.
6. **Operations are code with tests.** A change to Docker, nginx, backup or deploy scripts runs in CI (the production
   stack job): a backup and a restore drill, a deploy with a running game, a health check with a dependency down.
7. **An independent review before merge for risk areas.** A fresh agent (or `/code-review`) that did not write the
   change reads the diff against the ten bug classes and the mini-spec; its findings are answered in the pull request.
8. **Every escaped defect gets a guard.** For each confirmed audit finding: the test that catches it, a guard for its
   class where possible, and one line in PM-001's table naming which rule should have caught it.
9. **Never worse than before (owner decision of 04.12.2026).** What works stays working; a change may only improve
   it. The quality of the project must not drop under any circumstances:
   - Something players see (a piece set, a board, a page, a default) is replaced only after a side-by-side comparison
     **by eye** with what it replaces and with the reference sites - numbers alone do not prove it looks better. The
     owner sees that comparison before it ships; a new option goes in next to the old one before it becomes the default.
   - Merge only on a **complete** green run of the combined tree (CI or `scripts/dev/local_ci.py`). A run cut short
     (memory, timeout, a part skipped) is not green: finish the missing part. Parallel pull requests are checked
     together, because each can be green alone and still break the other (04.12: #546 changed a signature a test of
     #532 still used).
   - A test a change breaks is fixed in the same pull request. A test is never weakened or deleted to let a change
     through unless an owner decision changed the behaviour it checks, named in the pull request.
   - If a result is worse in any visible or measured way, keep what was there and report it; never "ship now, fix
     later".

