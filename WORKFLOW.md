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
   python -m pytest -m perft_full tests/test_perft.py   # the full perft set (CI runs it nightly)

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

When the task is verified and the local checks pass:

    git push -u origin feat/task-name
    gh pr create --base dev --title "feat(scope): what was done (task number)" --body "..."
    gh pr checks <number> --watch

The PR triggers the `Regence CI` pipeline of three checks: server (linter, types, tests, migrations), client
(linter, tests, build) and a build of the production images with browser scenarios (Playwright). Branch protection on
`dev` and `master` requires all three (owner decision 01.12.2026): merge only when they are green:

    gh pr merge <number> --merge

After the merge, CI runs once more, now on `dev` — wait for it as well: `gh run list --branch dev --limit 1`.
If `dev` has moved ahead in the meantime, pull it into your branch before merging: `git merge origin/dev`.

A local run is a way to check a branch before pushing it, never a substitute for CI when merging: `uv run python
scripts/dev/local_ci.py` (add `--images` when the Dockerfiles, compose or nginx change) repeats the server and client
jobs, but not Playwright, the full smoke test or the load test - merging on it let red E2E sit on `dev` for days in
November 2026. If GitHub Actions is unavailable, wait for it.

The `Security` workflow (`.github/workflows/security.yml`: gitleaks, pip-audit, npm audit, CodeQL; also weekly) runs on
every pull request too. It is not a required check yet - a fresh advisory in a dependency must not block an unrelated fix
- but a red security job is fixed in its own pull request soon after; Dependabot (`.github/dependabot.yml`) opens the
update pull requests into `dev`.

Before finishing the task: rewrite the "Now" block at the top of `ToDo.md` (no more than 15 lines), mark the task as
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

**Terminal 3 — Celery worker (game analysis and bot games in tournaments):**

    .\.venv\Scripts\Activate.ps1
    celery -A src.worker.celery_app worker --loglevel=INFO --pool=solo -Q analysis,simulation

`--pool=solo` is needed on Windows: Celery's prefork pool does not work there. There are two queues: `analysis` (game
analysis, position index, reminders) and `simulation` (bot-versus-bot games) — in development one worker listens to both.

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
