<!-- --- FILE: WORKFLOW.md --- -->

# Development and Git Process Regulations (Regence Workflow)

A step-by-step cheat sheet for working on every new task in the project.

---

## 1. Project branch layout

1. `master` — **Release branch (Production).**
    * Only verified, fully working code lives here.
    * We never write code directly in `master`. It is updated only by merging from `dev`.

2. `dev` — **Main development branch (Integration).**
    * The base into which all finished features and fixes are merged.
    * All new branches are created from `dev` and merged back into `dev` when finished.

3. Working branches — **branches for a specific task**; the task name from `ToDo.md` is recorded next to it.
    * `feat/name` — new functionality or an interface improvement (for example, `feat/arena-schedule`);
    * `fix/name` — a bug fix (for example, `fix/timer-sync`);
    * `content/name` — chess content: lessons, "Time Machine" tournaments, texts;
    * `docs/name` — documentation;
    * `chore/name` — infrastructure, tests, CI;
    * `perf/name` — performance and database queries.

A task reaches `dev` through a **pull request (PR)** after a green CI — step 5.

---

## 2. Step-by-step procedure for working on a new feature (start to finish)

### Step 1. Creating a branch before starting work

Always start a new task in the project root folder `regence` by switching to `dev` and creating a new working branch:

    git checkout dev
    git pull origin dev
    git checkout -b feat/task-name

*(If you forgot to create a branch and have already started changing files directly in `dev`, just run
`git checkout -b feat/task-name`, and all uncommitted changes will move to the new branch automatically).*

---

### Step 2. Writing code and the DB migration rule (Alembic)

IMPORTANT RULE ABOUT THE DATABASE:

* If you changed **only the frontend** (`frontend/...`), styles, WebSocket logic or Python services without changing
  the DB tables — **Alembic migrations are NOT needed**.
* A migration is created **ONLY** when you changed or added columns/tables in the `src/models/` folder. In that case
  run:

  alembic revision --autogenerate -m "description_of_model_changes"
  alembic upgrade head

* If no running database is at hand, a migration can be written by hand following the pattern of the neighboring files in
  `migrations/versions/` (`down_revision` is the current head, shown by `alembic heads`). An error in such a migration
  will be caught by CI: it applies all migrations on an empty database, compares the result with the models
  (`alembic check`), rolls back to the start and applies them again.
* There must be a single migration head: `alembic heads` prints exactly one line.

---

### Step 3. Local check before committing

1. If Python code changed (from the project root):

   uv sync                               # environment from uv.lock (ruff, mypy, pytest-cov inside)
   ruff check .                          # linter (rules in pyproject.toml), any finding fails CI
   mypy                                  # type check of src/
   python -m pytest --cov                # tests and coverage (threshold in pyproject.toml)
   python -m pytest -n 4 --dist loadfile -m "not serial and not perft_full" --ignore=tests/integration   # 4 workers
   python -m pytest -m perft_full tests/test_perft.py   # the full perft set (CI runs it nightly)

   CI runs the tests in three steps that add up to one coverage: `tests/integration` in one process (they share the real
   database), the tests that assert a time budget (marker `serial`) in one process (beside workers they would count the
   neighbours' work), then the rest in a worker per processor (pytest-xdist). `scripts/dev/local_ci.py` does the same;
   `tests/test_parallel_test_isolation.py` keeps the real services out of the parallel step and requires `serial` on
   every test that reads a measuring clock.

   Integration tests (`tests/integration`) run only when `TEST_DATABASE_URL` and
   `TEST_REDIS_URL` are set and **drop all tables** in the given database — use a separate database, not the working one:

   docker compose exec db psql -U regence_user -d regence_db -c "CREATE DATABASE regence_test"
   $env:TEST_DATABASE_URL = "postgresql+asyncpg://regence_user:regence_password@localhost:15432/regence_test"
   $env:TEST_REDIS_URL = "redis://localhost:6379/15"
   python -m pytest tests/integration

2. If React/TypeScript code (the frontend) changed:

   cd frontend
   npm run lint
   npm run test
   npm run build
   cd ..

3. Self-review of the diff (owner decision of 03.12.2026): read `git diff dev...` against the ten bug classes of
   `docs/STANDARD.md` ("Daily cold audit") and the review checklist D.3 - blocking work in `async def`, the hot-path
   order, a session held across network I/O, a protection missing on some channel, non-atomic "check, then write",
   client codes, stale comments. Tests passing is not this check. A newly found class gets a guard test.

---

### Step 4. Committing changes to the working branch

Make sure with `git status` that no temporary files got into the list, and record the changes:

    git status
    git add .
    git commit -m "feat: short description of the completed task"

Commit prefixes:

* `feat:` — a new feature or an interface improvement
* `fix:` — a bug fix
* `refactor:` — code refactoring
* `perf:` — speed-ups and query optimization
* `chore:` — infrastructure, configs, dependencies
* `docs:` — documentation (`README.md`, `WORKFLOW.md`, `ToDo.md`, `docs/`)
* `content:` — chess content (lessons, tournaments, catalog texts)
* `test:` — tests only

The scope in parentheses and the task number at the end follow the history: `feat(arenas): berserk and a lag quota (33.3)`.

---

### Step 5. Pull request into `dev`

**Risk areas** (live game, clocks, rating, auth and sessions, kids and privacy, money, data and migrations, backups and
deploy - `CLAUDE.md`, section 5): the pull request body carries
- the mini-spec (Appendix C.2 of `docs/STANDARD.md`): invariants and failure scenarios, each with the test that proves it;
- which tests run on real PostgreSQL/Redis and which pass time beyond a lifetime;
- the independent review's findings and the answer to each.
A risk-area pull request without these is not merged.

When the task is verified and the local checks pass (the task's targeted tests, ruff, mypy, `npm run lint`,
`npm run build`, the guard files - CI will not run on this pull request):

    git push -u origin feat/task-name
    gh pr create --base dev --title "feat(scope): what was done (task number)" --body "..."

**CI runs on merge trains, not on every task (owner decision of 13.12.2026).** Actions minutes go only where a merge is
decided: a task's own pull request into `dev` runs no CI, and it is never merged by itself. Tasks land in **merge
trains**: a branch `merge-train-N` made from `dev` with the pull requests of the batch merged into it, and its own pull
request into `dev`. A task that has to land alone goes in a train of one.

    git checkout -B merge-train-N origin/dev
    git merge --no-ff origin/<task branch> -m "Merge #<number> into merge-train-N"    # for each pull request
    git push -u origin merge-train-N
    gh pr create --base dev --head merge-train-N --title "merge train N: #a, #b" --body "..."
    gh pr checks <train number> --watch

The train's pull request triggers the `Regence CI` pipeline of three checks: server (linter, types, tests, migrations),
client (linter, tests, build) and a build of the production images with browser scenarios (Playwright). The ruleset
"protect dev and master" (owner decision 01.12.2026, re-enabled 08.12.2026) requires them and the security checks on a
branch that is up to date with `dev`, and forbids direct pushes, force-pushes and deleting either branch - for everyone,
the owner included. On a task's own pull request every job is skipped, and GitHub shows it **blocked**: the CodeQL matrix
job, skipped before its matrix expands, never reports the two required contexts "Static analysis (CodeQL) (python)" and
"(javascript-typescript)", so the ruleset itself refuses to merge it untested (the other skipped jobs would count as
passed). Do not bypass that - put the task in a train. If `dev` moved since the train's run, check
that the merge changes nothing (`git merge-tree --write-tree origin/dev origin/merge-train-N` equals the train's tree)
or rebuild the train. Merge only when the checks are green:

    gh pr merge <train number> --merge

The task pull requests in the train show as merged by themselves. A push to `dev` runs no CI: the train's run already
checked that very tree. A run on any single branch can be started by hand: `gh workflow run ci.yml --ref <branch>`.
If the task had its own worktree, remove it right after the merge (`git worktree remove ../regence-<name>`) and delete
the local branch (`git branch -d <branch>`): finished worktrees must not pile up next to the project (34 of them were
found on 03.12.2026). `scripts/dev/lost_work_report.sh` lists the ones that are safe to remove.
If `dev` has moved ahead in the meantime, pull it into your branch before merging: `git merge origin/dev`.

A local run is a way to check a branch before pushing it, never a substitute for CI when merging: `uv run python
scripts/dev/local_ci.py` (add `--images` when the Dockerfiles, compose or nginx change) repeats the server and client
jobs, but not Playwright, the full smoke test or the load test - merging on it let red E2E sit on `dev` for days in
November 2026. If GitHub Actions is unavailable, wait for it.

The `Security` workflow (`.github/workflows/security.yml`: gitleaks, pip-audit, npm audit, CodeQL; also weekly) runs
where CI runs - trains, the release, `master`. It is not a required check yet - a fresh advisory in a dependency must not block an unrelated fix
- but a red security job is fixed in its own pull request soon after; Dependabot (`.github/dependabot.yml`) opens the
update pull requests into `dev`.
A train scans only its own commits for secrets, the weekly run the whole history; both read `.gitleaks.toml` (the
default rules plus allowlists for message catalog keys and tournament slugs). A value that is not a secret but trips a
rule goes there by its shape, or into `.gitleaksignore` by its fingerprint with the reason above it
(`tests/test_gitleaks_config.py`); a real key is revoked and removed from the history instead.

Before finishing the task: rewrite the "Now" block at the top of `ToDo.md` (as long as the handoff needs, owner decision of 01.01.2027), mark the task as
done and describe in one "Done" entry what was done and where.

---

### Step 6. Releasing a stable version to `master`

Performed when a logical stage (or sprint) is complete in `dev` and everything works stably:

    git checkout master
    git pull origin master
    git merge --no-ff dev -m "Release: merge stable dev into master"
    git push origin master
    git checkout dev

*(The last command `git checkout dev` is mandatory, so that you never stay on the `master` branch).*

**Version numbers (owner decision 01.12.2026).** SemVer, one number in three places: `settings.VERSION`
(`src/core/config.py`), `pyproject.toml` and `frontend/package.json` (`tests/test_version.py` checks they match). The
project stays below 1.0 until the first release for players: 1.0.0 is the owner's call - ask the owner before it, never
bump to 1.x on your own. A release raises the minor number (0.6.0 → 0.7.0), a fix-only release the patch number, and
gets a tag `v0.X.Y` on the release merge.

---

## 3. Working from several hosts (gaming laptop, desktop PC, work laptop)

**GitHub is the only shelf (owner decision of 02.12.2026).** Whatever is paused, postponed, frozen or experimental is
pushed to its own branch with a draft pull request (`wip:` or `freeze:` in the title) and noted in the "▶ Now" block
of `ToDo.md` - never left in a stash or a local-only branch. A frozen feature keeps a `freeze/<name>` branch whose
draft pull request is not merged until the owner reopens it. On arrival run `bash scripts/dev/lost_work_report.sh`
(it lists work that exists only on this machine) and push what it shows.

Code is synchronized through GitHub, and everything that is not in git (venv, `node_modules`, Stockfish, PGN archives,
the dev DB schema) is restored by the script `scripts/sync_host.ps1`. There is one rule: **arrive — sync,
leave — push**.

    .\scripts\sync_host.ps1            # arrived: git pull, dependencies, Stockfish, Docker, migrations, PGN
    .\scripts\sync_host.ps1 -Resume    # the same + continue unfinished work from another host
    .\scripts\sync_host.ps1 -GitOnly   # git only (fast)
    .\scripts\sync_host.ps1 -Leave     # leaving: commit and push everything unfinished
    .\scripts\sync_host.ps1 -Leave -Message "finish the timer"

What the script does:

* **Arriving.** Sets `pull.rebase`, `fetch.prune`, `rebase.autoStash` in the repository; pulls the current
  branch and the local `dev`/`master`; compares `.env` with `.env.example` and checks that the backend settings
  load; reinstalls the Python and npm dependencies only if `uv.lock` or
  `package-lock.json` changed (`npm ci` — exactly per the lock file); downloads Stockfish from the official GitHub if it
  is missing; starts Docker Desktop if necessary, brings up `db` and `redis`, applies migrations; imports the
  champions' games if they are missing. A repeated run reinstalls nothing.
* **Leaving.** Uncommitted changes on `dev`/`master` go to a new branch `wip/<host>-<date-time>`,
  on any other branch — as a `wip(<host>): ...` commit into that same branch; the branch is pushed. The script warns about
  other unpushed branches and about stash — they stay only on this host.
* **Continuing.** `-Resume` switches to the most recent `wip/*` branch from GitHub. When the work is ready,
  the WIP commits are collapsed into one at merge time:

      git checkout dev
      git merge --squash wip/<host>-<date-time>
      git commit -m "feat(...): ..."
      git push origin dev
      git push origin --delete wip/<host>-<date-time>

Secrets from `.env` do not get into git: keep `.env` in a password manager and when adding a new key
update both it and `.env.example`. The commit author's name and email (`git config --global user.name/user.email`)
must be the same on all hosts.

---

## 4. Quick start and restoring regence on a new host

(Merged from the former `QUICKSTART.md` on 02.12.2026.)

### 1. Installing from scratch (cold start on a new PC)

#### Step 1. Cloning and environment variables

    git clone https://github.com/TonkoshkuraMisha/regence.git regence
    cd regence
    git checkout dev

    Copy-Item .env.example .env -ErrorAction SilentlyContinue
    Copy-Item frontend/.env.example frontend/.env -ErrorAction SilentlyContinue

#### Step 2. Starting the database and Redis

    docker compose up -d db redis
    docker compose ps

#### Step 3. Setting up the Python environment, migrations and the Stockfish engine (backend)

    uv sync                       # creates .venv: Python 3.14 from .python-version, packages strictly from uv.lock
    .\.venv\Scripts\Activate.ps1
    python scripts/setup_stockfish.py     # the Stockfish engine into bin/ (all tests work without it, but bots and analysis do not)
    python scripts/download_champions.py  # chess player portraits under a free licence (Wikimedia Commons)
    alembic upgrade head                  # database schema
    python -m scripts.import_puzzles      # puzzles from data/puzzles/ into the database (safe to re-run)
    python -m src.db.seed                 # optional: archive of world champions' games

#### Step 4. Installing the frontend packages

    cd frontend
    npm install
    cd ..

---

### 2. Daily launch

#### Option A — Automatic (one command from the root on any PC)

    .\start_dev.ps1

To stop the background servers:

    Get-Job | Stop-Job; Get-Job | Remove-Job

#### Option B — Manual (in 4 terminals)

**Terminal 1 — Infrastructure (Docker):**

    docker compose up -d db redis

**Terminal 2 — Backend (FastAPI):**

    .\.venv\Scripts\Activate.ps1
    alembic upgrade head
    python -m uvicorn src.main:app --host 127.0.0.1 --port 8000 --reload

**Terminal 3 — Celery worker (game analysis, bot games in tournaments, letters and Web Push):**

    .\.venv\Scripts\Activate.ps1
    celery -A src.worker.celery_app worker --loglevel=INFO --pool=solo -Q analysis,simulation,notify

`--pool=solo` is needed on Windows: Celery's prefork pool does not work there. There are three queues: `analysis` (game
analysis, position index, reminders), `simulation` (bot-versus-bot games) and `notify` (letters and Web Push, task
39.22) — in development one worker listens to all of them.

Scheduled tasks (warm-up and arena-start reminders, bot self-play) are run by a separate process; in ordinary
development it is not needed, and `start_dev.ps1` does not start it:

    celery -A src.worker.celery_app beat --loglevel=INFO

**Terminal 4 — Frontend (Vite):**

    cd frontend
    npm run dev

* **Frontend:** [http://127.0.0.1:3000](http://127.0.0.1:3000)
* **Swagger API:** [http://127.0.0.1:8000/docs](http://127.0.0.1:8000/docs)

---

### Production

Deployment in Docker (nginx, API, Celery, PostgreSQL, Redis) — see [DEPLOY.md](DEPLOY.md).

---

### 3. Checking the health of the project (linters and tests)

**Backend:**

    .\.venv\Scripts\Activate.ps1
    uv sync                               # dev tools (ruff, mypy, pytest-cov) are installed by default
    ruff check .                          # linter (rules — pyproject.toml)
    mypy                                  # type check of src/
    python -m pytest --cov                # tests and coverage (threshold — pyproject.toml)

The tests need neither PostgreSQL, nor Redis, nor Stockfish: the database is in-memory SQLite, and Redis and the engine
are mocked. A single section: `python -m pytest tests/test_arena.py -q`. Which test covers which section —
`docs/ARCHITECTURE.md`, §4.

**Frontend:**

    cd frontend
    npm run lint
    npm run test
    npm run build
    cd ..

---

<!-- Was frontend/README.md until 03.12.2026 -->
## 5. Daily cold audit (owner decision of 03.12.2026)

Every day the system is read cold by an agent that did not write the code: the changes of the last 24 hours plus the
day's slice of a weekly rotation. The rules - what is read on which day, the ten bug classes, how a finding is recorded
and the log - are in `docs/STANDARD.md`, "Process records", "Daily cold audit".

**Full project audit** (before a release or after a large merge, by the owner's choice): the prompt in
`docs/reviews/FULL_AUDIT_PROMPT.md` - the whole repository, `dev` and `master`, with every external finding re-verified.

**Automatic run.** A Claude Code routine "Regence daily cold audit" (claude.ai/code/routines) runs every day at
05:00 Kyiv time on a fresh checkout of `dev` and opens a pull request `audit: cold audit YYYY-MM-DD`. It runs in the
cloud, not on any of the three hosts, and leaves nothing but that pull request, so it does not matter which machine is
in use: every session, on any host, finds it with
`gh pr list --state all --search "audit: cold audit" --limit 3` and merges it (the "GitHub is the only shelf" rule).

**By hand** (when the last audit pull request is older than 24 hours, or before a release) - from any host, the result
goes only to GitHub:

1. `git checkout dev && git pull`; `git checkout -b audit/YYYY-MM-DD`.
2. Read `git log --since="24 hours ago" -p origin/dev` and the files of the day's slice - cold: from the code, not from
   the task descriptions. Check the scheduled runs too (`gh run list --event schedule --limit 10`): a red Nightly or
   Security run is a finding.
3. Check every suspicion against the code; keep only what holds, with `file:line` and the failure scenario.
4. Record: confirmed defects as tasks in `ToDo.md` with a sprint 39 number (Ukrainian, P0/P1/P2, evidence), each
   placed in the priority queue at the top of the file at its level (since 27.12.2026 the open tasks stand there; a P0
   goes to the start of level П0) and a P0 also in the "▶ Now" block; known gaps in the tech-debt register; the day's line in the cold audit log.
5. Commit `audit: cold audit YYYY-MM-DD (<slice>)`, push, open the pull request into `dev`; merge after green CI.
6. Fix the findings as ordinary tasks: first a test that catches the defect, then the fix, and a guard test for the
   class where one is possible.

**A snapshot for an outside reviewer (task 48.29).** `python make_snapshot.py` writes `_project_snapshot/` from an
up-to-date `dev`: the review brief first (the reviewer's task and report format - what exists, what is missing,
defects P0-P3 with file:line and their bug class - then the open tasks, every module with its description and test
count, the routes, tables, settings, beat schedule, coverage floors, hotspots, recent fixes and risk markers;
`snapshot_brief.py`), then the rules, the architecture and the live-game core. `--area <name>` (or `--area all`)
writes one subject's code and tests whole; the areas together hold every source file, and every server module
of `src/` has a named area (`snapshot_brief.AREAS`; a new module is added there, a test holds it). `INDEX.txt` says which part
holds which file. Give the reviewer the core parts in order, then the area packs they ask for.

---

## 6. Tools of the development (owner decision of 09.12.2026)

The project works with these tools; a session uses them before guessing.

The connectors are attached to the owner's claude.ai account (09.12.2026), so every host and session has them without
a file in the repository (`.mcp.json` stays ignored: PyCharm writes its own per host).

- **Production errors - Sentry** (sentry.io, projects `regence-api` and `regence-web`, DEPLOY.md section 6; the Sentry
  connector). A player's report ("the page reloaded", "my move vanished") starts with the issue and its breadcrumbs
  there, then the request ids in the logs.
- **Logs, metrics and alerts - Grafana Cloud** (the agent `alloy`, DEPLOY.md section 6; the Grafana Cloud connector).
  Logs survive a deploy; Loki answers `{component="api"} |= "client_error"` or `| json | game_id="…"`.
- **Library documentation - Context7** (connector): the current API of FastAPI, SQLAlchemy, React, Vite, Playwright,
  python-chess before writing against it from memory.
- **Cloudflare** (connector and plugin): DNS, cache and rules in front of regence.club.
- **Visible changes - the UI stand** (`frontend/scripts/ui-stand.mjs`, rule 9 of `CLAUDE.md`): build the old and the
  new client, run the stand on both at the owner's window (1536x704, 125%) and put the two screenshots and the
  measured boxes in the pull request. It needs no server: the API and the WebSocket are replaced.
- **Reviews** - the `code-review` and `security-review` skills are the independent review of risk areas (rule 7);
  their findings are answered in the pull request.
- **The daily cold audit** runs as a scheduled cloud routine (section 5); when the latest audit pull request is older
  than 24 hours, the session runs it by hand and checks why the routine did not.

## regence client

A single-page application: React 19, TypeScript, Vite 6, Tailwind CSS v4. The overall project structure is in
[../docs/ARCHITECTURE.md](docs/ARCHITECTURE.md); here is only what is needed to work on the client.

### Commands

    npm install            # packages strictly per package-lock.json
    npm run dev            # Vite at http://127.0.0.1:3000 (the API is expected at 127.0.0.1:8000)
    npm run lint           # Oxlint
    npm run test           # Vitest, all tests
    npx vitest run src/components/arena --reporter=dot    # tests of one section
    npm run build          # type check (tsc -b) and build - the same as CI does
    npm run test:e2e       # Playwright: needs a running stack; in CI it runs on built images

Before pushing a branch, always run `npm run build`: it catches type errors that neither the linter nor Vitest sees.

### Where things live

| Folder | What is in it |
|---|---|
| `src/App.tsx` | Header, menu, all routes |
| `src/components/Chessboard.tsx`, `src/components/chessboard/` | The main board (game against a human, against a bot, analysis) and its panels; logic is in the `chessboard/hooks/` hooks |
| `src/components/<section>/` | Section pages: `arena`, `puzzles`, `learn`, `tournaments`, `library`, `repertoire`, `social`, `trainers` and others |
| `src/services/` | One file per API section (`arenas.ts`, `puzzles.ts`...), WebSocket (`gameSocket.ts`), sound, sign-in |
| `src/config/` | Appearance, bot and time control data |
| `src/content/` | Learning content: the Great Course, programs, endgame exercises |
| `src/trainers/` | Trainer logic (pure functions, covered by tests) |
| `src/i18n/` | Message catalogs `messages/{en,uk}.ts` and translation functions |
| `e2e/` | Playwright scenarios: a game between two players, puzzles, phone layout and others |
| `public/` | Assets (pieces, boards, sounds, portraits) and the service worker; licences are in `../ATTRIBUTION.md` |

### Rules

* **No player-facing strings in markup.** Text comes from the catalogs: `const {t} = useI18n(); t('arenas.title')`.
  A new key is added to all three catalogs at once with the same parameters; the tests check this.
* **Server errors arrive as codes** (`src/services/apiErrors.ts`): the text by code comes from the `serverErrors` section
  of the catalog, so a new server code requires strings in all three catalogs.
* **The server is the source of truth.** The clock, rating, puzzle solution and game result are computed by the server; the client shows
  what was sent and does not trust its own calculations where the result depends on them.
* **Layout is checked on a phone.** A new page without parameters is added to the `ROUTES` list in
  `e2e/layout.e2e.ts`. Local width measurements are understated: in CI (Linux) text is 9-10% wider.
* **Assets** only with a free licence and an entry in `../ATTRIBUTION.md`.

---

<!-- Was scripts/dev/time_machine/README.md until 03.12.2026 -->
## "Time Machine" content: how a tournament is added

Tournaments and masters of the past are stored in code (`src/services/time_machine.py`, `src/services/bots/guests.py`) and in the three
client catalogs. These files are not edited by hand: a new entry is a **batch** (JSON) that a script applies, and
the final table is checked against the source by another script. All commands run from the repository root.

### Steps

1. **Download the source page** into the local cache (`.cache/`, not committed to the repository):

   ```
   python scripts/dev/time_machine/wiki_fetch.py scripts/dev/time_machine/.cache "Hastings 1895 chess tournament"
   ```

2. **Write a batch** `batches/batchN.json`: new masters (id, PGN name, life years, strength, character, a name and
   a line about the master in both languages) and tournaments (key, year, format, rounds, a "participant - score" table, title, place,
   a story and the real result in both languages). A sample is any of the finished batches.

   - Life years come from the first line of the master's article, not from memory: on 17.11 memory failed four times.
   - Only long-dead masters: the death year is no later than 1995. Without life years only participants of tournaments before 1905.
   - Namesakes are separate entries (Jacques Schwarz is not Adolf Schwarz, Frantisek Treybal is not Karel Treybal).
   - The line about a master contains only what the source confirms.

3. **Check the table against the source before applying:**

   ```
   python scripts/dev/time_machine/verify_batch.py scripts/dev/time_machine/batches/batch8.json
   ```

   In every row - the same player, the same score, the sum of the row's cells equals the score. The mapping "tournament key -> cache
   file and table number" is the `SOURCES` dict at the start of the script. If the final's scores add up with ones carried over from a
   preliminary tournament - `verify_carried_scores.py`.

4. **Apply the batch** to the server registries and client catalogs: `python scripts/dev/time_machine/apply_batch.py
   scripts/dev/time_machine/batches/batchN.json`.

5. **Check:** `uv run pytest tests/test_time_machine.py tests/test_time_machine_play.py -q` (general checks of any
   entry: order and sharing of places, sum of scores, entering the tournament, names and texts in both languages) and the client tests.

### What the finished batches are

`batches/batch2...13.json` - a record of what was added and in what form. Later corrections (life years,
lines about masters, signature openings) were made directly in the registries and catalogs, so they are the source of truth, not the
batches: there is no need to apply an old batch again, the script will refuse to add an existing entry.

### Re-checking the whole registry

`PYTHONPATH=. uv run python scripts/dev/time_machine/verify_registry.py` checks the already added tournaments against the
English sources more strictly: the participant's surname **and first name**, the score, the sum of the row's cells. Different spellings of the same
person's name (Wilhelm/William Steinitz, Dawid/David Janowski, Gersz/Georg Salwe) and typos in the sources themselves
(Vidmar at Carlsbad 1911: the table has 15½, by the row and the overall total - 15; the Schiffers and Schowalter cells at Vienna 1898)
are entered into the `KNOWN_SPELLINGS` and `KNOWN_SOURCE_TYPOS` lists at the start of the script - it must print `ALL OK`.

Wikipedia texts are distributed under the CC BY-SA licence; only facts (the field and scores) are taken into the repository,
the tournament stories are written anew.
