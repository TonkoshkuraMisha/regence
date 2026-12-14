# Regence - project context (FORGE memory)

Last updated: 2026-12-14 · By: agent (`/forge init`)

This file is a short index for the FORGE skill. It does not repeat the project rules: **`CLAUDE.md` is the source of
truth** (language policy, session protocol, invariants, module map, development rules, quality gates) and wins over
this file and over FORGE. Unknown facts are marked `<?>`.

## 1. Product
Regence ([regence.club](https://regence.club)) is a web platform for playing and learning chess: PvP games with a
server-side clock, arenas and Swiss events across five conferences, custom tournaments any player organises, bots
modelled on historical masters, puzzles and trainers, a school and opening repertoire, game review with a mentor, a
game library and a community. Two languages: English (source) and Ukrainian. Stage: pre-launch, feature freeze with
named exceptions (`CLAUDE.md` section 5); launch needs all features and the launch gate of `docs/STANDARD.md` green.
Product overview: `README.md`; how it works inside: `docs/ARCHITECTURE.md`.

## 2. Users
| Segment | Main job | Size |
|---|---|---|
| Players (adults and kids, kid mode) | play, train, learn | `<?>` (pre-launch) |
| Tournament organisers, clubs, teams | run custom events | `<?>` |
| Coaches and masters | courses (Regence Studio - frozen, `freeze/regence-studio`, #446) | `<?>` |

## 3. Metrics and SLO
North Star (owner, 2026-12-14, decision #15): **weekly players who finished at least one game** (against a human or a
bot; a game aborted before the first move does not count). A finished game is the unit of value; counting players, not
games, keeps a few heavy bullet players from inflating it. Not measured by any script yet `<?>`.

| Metric | Target | Source |
|---|---|---|
| Activation: first game within 5 min of registration | > 60 % | `scripts/product_metrics.py` |
| Retention D1 / D7 / D30 | 35 % / 15 % / 7 % | `scripts/product_metrics.py` |
| Availability (site and game socket) | **99.5 % per month** (~3.6 h downtime; decision #16) | not measured yet `<?>` |
| Server move processing | 99 % of moves < 50 ms; event loop 99 % < 20 ms | `scripts/loadtest/slo_check.py` (launch gate G-8) |
| Move latency alert | p95 > 500 ms for 10 min | `ops/prometheus`, `RegenceMoveLatencyHigh` |
| RPO / RTO | <= 1 min / <= 1 h (data mistake); <= 6 min / <= 4 h (server lost, off-site copy on) | `DEPLOY.md` section 5 |

## 4. Stack
| Layer | Technology |
|---|---|
| Backend | Python 3.14 (`.python-version`), FastAPI, SQLAlchemy 2.0 async (asyncpg), Alembic, uv (`uv.lock`) |
| Data | PostgreSQL 16 (three roles: owner, application, read-only), Redis 7.4 |
| Background | Celery, queues `analysis` / `simulation` / `notify`, `beat` |
| Engine | Stockfish (prod: Debian package 17.x) only via `engine_pool` |
| Client | React 19, TypeScript, Vite 6, Tailwind v4, chess.js; Vitest, Playwright; oxlint |
| Infra | Docker Compose (`docker-compose.prod.yml`, 10 services), nginx, Cloudflare, Hetzner CPX32 (`DEPLOY.md` section 0) |
| CI | GitHub Actions: `ci.yml` (merge trains, release, master only), `nightly.yml`, `security.yml` |
| Observability | Sentry (errors), Grafana Cloud via `alloy` (metrics, logs), Prometheus rules in `ops/prometheus` |

## 5. Architecture
Client SPA -> nginx (`web`) -> FastAPI `api` (HTTP + one WebSocket for games, lobby, notifications) -> services ->
PostgreSQL / Redis; Celery workers for analysis, bot simulation and notifications; Stockfish behind a process pool.
Full map: `docs/ARCHITECTURE.md` section 1 and the module map in `CLAUDE.md` section 3.

```mermaid
flowchart LR
  Player --> CF[Cloudflare] --> Web[nginx web + SPA]
  Web --> API[FastAPI api + WebSocket]
  API --> DB[(PostgreSQL)]
  API --> R[(Redis)]
  R --> W[Celery workers + beat]
  W --> DB
  API --> SF[Stockfish pool]
  W --> SF
```

## 6. Repository layout
```
src/           backend: api/ (routes), services/ (rules), models/, worker/, core/
frontend/      client: src/, e2e/ (Playwright), scripts/ (ui-stand, bundle size)
migrations/    Alembic, exactly one head
tests/         pytest, incl. tests/integration (real PostgreSQL/Redis) and guard tests
scripts/       data builders, ops, deploy/, backup/, dev/ (local_ci.py, lost_work_report.sh)
ops/           alloy, prometheus, landing
docs/          ARCHITECTURE, STANDARD, RESEARCH, guide/, owner-decisions/ (uk), history/ (uk), reviews/
```

## 7. Commands
Verified 2026-12-14 in a fresh worktree are marked (ok); the rest are from `CLAUDE.md` section 1 / `WORKFLOW.md`.

| Action | Command | Note |
|---|---|---|
| Install (backend) | `uv sync` (ok) | a new worktree also needs `.env` and `bin/stockfish.exe` copied |
| Install (client) | `cd frontend && npm ci` | never junction `node_modules` into a worktree |
| Lint (backend) | `uv run ruff check . --quiet` (ok) | |
| Types (backend) | `uv run mypy` | |
| Tests (backend) | `uv run python -m pytest -q --tb=short --no-header` | targeted first; full run before commit |
| Guard suites | `uv run pytest tests/test_language_policy.py tests/test_module_descriptions.py tests/test_rule_guards.py tests/test_client_ratchets.py tests/test_infra_coverage.py -q` | first three (ok); needs `.env` |
| Client lint/tests | `cd frontend && npm run lint && npx vitest run --reporter=dot` | |
| Client build | `cd frontend && npm run build` | the only type check of the client; run before pushing client changes |
| E2E | `npm run test:e2e` | locally only on request; CI runs it on built images |
| Local CI gate | `uv run python scripts/dev/local_ci.py` | when Actions cannot run |
| Dev start (Windows) | `start_dev.ps1` | owner runs `uvicorn --reload` from the main folder: work in a worktree |
| Migrations | `alembic revision --autogenerate` | only when `src/models/` changes |
| Deploy | `DEPLOY.md` section 3 | prod commands start with `cd /opt/regence` |

## 8. Conventions
All in `CLAUDE.md` sections 2 and 4 and `WORKFLOW.md`. The ones most often missed:
- English in code, comments, commits, PRs, technical docs; Ukrainian only in the files `CLAUDE.md` lists; no Russian anywhere.
- No player-facing strings on the server or in JSX: codes plus `frontend/src/i18n/messages/{en,uk}.ts`.
- One task = one branch = one PR into `dev`. Task PRs run no CI and stay BLOCKED; they land through a
  `merge-train-N` PR (owner, 13.12.2026). `master` is released from `dev`.
- Every module has a docstring / top comment; behaviour change = description change in the same PR.
- Self-review against the ten bug classes (`docs/STANDARD.md`, "Daily cold audit") before every PR; risk areas need a
  mini-spec and an independent review.

## 9. Environments
| Env | Access | How it is deployed |
|---|---|---|
| local | `start_dev.ps1`, `127.0.0.1` | - |
| production | regence.club behind Cloudflare; Hetzner `regence-1`, SSH port 2222 | `DEPLOY.md` section 3 |
| staging | none for now (decision #17): CI's production-stack job runs the prod compose on built images | - |

## 10. Known pitfalls
- A new worktree has no `.env`, `bin/stockfish.exe` or `node_modules`; without `.env` pytest fails on settings.
- Local `dev` may lag far behind `origin/dev` (299 commits on 2026-12-14): branch from `origin/dev`.
- Targeted `-k` runs miss the guard suites; run them before pushing a train.
- E2E reads DOM attributes of the board: grep `frontend/e2e` before changing `alt`/text.
- Parallel PRs conflict in `ToDo.md` task lines.

## 11. Current focus
The "Now" block at the top of `ToDo.md` (Ukrainian) is the live handoff; `python project_status.py` gives the summary.

## 12. Decisions
- FORGE register: `.forge/DECISIONS.md` (index with links).
- Owner decisions (authoritative, Ukrainian): `docs/owner-decisions/README.md`; standard and post-mortems: `docs/STANDARD.md`.
- No `docs/adr/` yet.
