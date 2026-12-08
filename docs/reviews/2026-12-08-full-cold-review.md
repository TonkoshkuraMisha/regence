# Regence: full cold review of the code and the project (08.12.2026)

The owner asked (08.12.2026) for a full cold analysis of the project, written as a separate document, after sprint 42's
P0 fixes were merged (`dev` at `1d53e9c8`). This is that document. The recommended prompt for future models is a
separate file: [`AGENT_PROMPT.md`](AGENT_PROMPT.md).

## Contents
1. [How the review was made](#1-how-the-review-was-made)
2. [Verdict](#2-verdict)
3. [The project in numbers](#3-the-project-in-numbers)
4. [What is strong and must be kept](#4-what-is-strong-and-must-be-kept)
5. [New findings, ranked](#5-new-findings-ranked)
6. [Assessment by area](#6-assessment-by-area)
7. [The structural refactors worth doing](#7-the-structural-refactors-worth-doing)
8. [The process: what to change](#8-the-process-what-to-change)
9. [Recommended order of work](#9-recommended-order-of-work)
10. [Limits of this review](#10-limits-of-this-review)

## 1. How the review was made

- **Six independent read-only reviewers**, one per area, each starting cold (no knowledge of the code beyond the repository):
  the live game core; security, privacy and kids; data, infrastructure and operations; tournaments, arenas and bots; the
  client; the process, tests and documentation. Each was given the list of defects already recorded (sprint 42) so as not
  to report them again, and was told to report only what it read in the code, with a file, a line and a failure scenario.
- **The lead reviewer re-checked the claims that matter** against the code before writing them here. The `Status` column
  says which:
  - **V** (verified) - the lead read the code (or ran the command) and confirmed it;
  - **R** (read) - reported by an area reviewer from the code with a file and line, not re-checked by the lead. Treat these
    as strong leads: each still needs a failing test before it is fixed (the project's rule).
- Claims that did not hold on re-check are dropped (section 10).
- What this review is not: no load test, no penetration test, nothing run against production. All of it is reading code and
  configuration, plus a few read-only commands (`gh api`, `grep`, counts).
- Every reviewer is a model of the same family as the authors of the code. That shares blind spots (section 8, item 3).

## 2. Verdict

**The architecture is sound and the security posture is well above typical for a project of this size. What is weak is
not the design but the proof:** behaviour is asserted by tests that run on doubles which cannot fail the way production
fails, and operations are blind to the failures they would see first.

- **Strong:** server authority over the game; one claim point for a game's end and an idempotent finish; one engine pool;
  error codes instead of strings; two complete language catalogs; real-backend race tests for the hardest paths; guard tests
  that make a whole class of defect impossible to reintroduce; a strict CSP, hashed one-time links, token versioning, refresh
  rotation with reuse detection; digest-pinned images and a locked dependency set; an honest post-mortem (PM-001).
- **Weak:**
  - (a) the test doubles: the in-memory Redis pipeline ignores `WATCH`, SQLite ignores `FOR UPDATE`, so a whole class of races
    can only be caught by the 18 integration files;
  - (b) combinations: every sprint 42 P0 lived in a combination that no test enumerated (a position starting with Black,
    a control under 30 s, two callers at once);
  - (c) operations: no database timeouts, no container limits, no running alerting, an unhealthy API never restarted;
  - (d) cleanup paths: the finish path tidies Redis, the abort path does not;
  - (e) **the branches are not protected**, although the standard says they are.
- **Ready for launch?** Not yet. One P0 (branch protection) and a short list of P1s (section 9, step 1) stand between the
  project and the launch gate of `docs/STANDARD.md`. None of them needs a redesign.

## 3. The project in numbers

| | |
|---|---|
| Server code | 50.7k lines of Python in 255 files; 332 HTTP routes; 17 Celery tasks; 121 Alembic migrations |
| Client code | 61.3k lines of TypeScript in 348 files; 73 lazily loaded routes |
| Tests | 37.5k lines of Python in 276 files (18 of them on real PostgreSQL and Redis); 28.5k lines of client tests |
| History | 1,118 commits since 20.11.2026: 163 `fix:`, 151 `feat:`, 45 "review of", 5 `audit:` |
| Documentation | about 9.6k lines (`ToDo.md` 2,251, `docs/STANDARD.md` 1,568, `docs/RESEARCH.md` 1,590, `docs/ARCHITECTURE.md` 798) plus 4.3k lines of the done archive |
| Largest files | `Chessboard.tsx` 2,454; `game_state.py` 2,144; `websockets.py` 1,173; `useGameSocket.ts` 1,087; `bots.py` 1,083 |
| Client type escapes | 40 `any` (24 of them in `useGameSocket.ts`), 0 `ts-ignore`, 36 `eslint-disable` (35 for `exhaustive-deps`) |
| Coverage gate | 95% of lines (server, global); 96% lines / 87% branches (client, global) |

## 4. What is strong and must be kept

1. **Pure rules apart from I/O.** `tournament_rules.py`, `arena_schedule.py`, the clock rules (`evaluate_clock_expiry`,
   `clocks_after_move`, `flag_outcome`, `lag_credit_ms`) are plain functions with plain tests. This is the reason most of
   the game logic is right.
2. **One claim point for a game's end** (`claim_game_end`), an idempotent finish, a `PENDING_FINISH` registry, a
   reconciliation loop and an outage clock compensation. Rating is applied exactly once (row lock, status re-check, a unique
   key on the ledger) - verified by the live-core reviewer.
3. **Protocol v2** (`ply` and `command_id`) with deduplication; the client discards stale `move_made` events by version, and
   full PGNs make it self-healing.
4. **Guard tests for classes of defects**: blocking hash, silent `except`, lazy loading, finish-before-broadcast, strict
   typing, alert runbooks, language policy. This is the best part of the process: a rule that a test enforces stays true.
5. **Real-backend race tests** (`tests/integration/`) for moves against resign, draw and flag, refresh rotation, arena
   rounds, the lobby prune, lifetimes. The pattern is right; it needs to grow (section 8).
6. **Security engineering**: one-time WebSocket tickets with an Origin check; refresh rotation under `WATCH` with reuse
   detection; hashed one-use e-mail links; Argon2 off the event loop; a two-step deletion that anonymises and has a
   table-coverage test; a strict CSP, HSTS, COOP, CORP; SSRF-proof push and import; no `dangerouslySetInnerHTML`; ownership
   checks held on every one of about 40 sampled id-taking endpoints.
7. **The fair-play guard** is on every engine endpoint (re-checked: analysis, bots, Chess960, repertoire, game import), and
   no Stockfish call goes around the pool.
8. **Reproducible builds**: digest-pinned base images, `uv.lock --frozen`, non-root containers, migrations applied,
   downgraded and re-applied in CI with `alembic check`, a production-stack job with Playwright, nightly fault tests.
9. **Owner-level controls** for agent-written code: the feature freeze, "never worse than before", the launch gate, the
   daily cold audit.

## 5. New findings, ranked

Severity: **P0** - data loss, a wrong result, a security hole or a process hole that lets anything through;
**P1** - a real defect in a plausible scenario; **P2** - minor or robustness; **D** - design and maintainability.
Already recorded defects (sprint 42, 39.41-39.52, the tech-debt register) are not repeated.

### 5.1 P0

| ID | Area | Finding | Status |
|---|---|---|---|
| R-01 | Process | **`dev` and `master` have no branch protection and no rulesets.** `gh api repos/.../branches/dev/protection` and `.../master/protection` answer 404 "Branch not protected"; the rulesets list is empty. `docs/STANDARD.md` (decisions table) says "enabled 01.12.2026" - it was most likely lost when the repository went private on 03.12 and back to public on 04.12. Until it is back, a red pull request, a direct push or a force-push lands on `dev` or `master`, and "merge only on a complete green run" is a convention, not a gate. **Fix:** the owner re-enables protection (the three CI jobs required, no force-push, no deletion) on both branches; a nightly check asserts it through `gh api` so that it cannot silently disappear again. | V |

### 5.2 P1

| ID | Area | Finding and failure scenario | Where | Status |
|---|---|---|---|---|
| R-02 | Game core | **Aborted games leave their Redis state forever.** `abort_game` removes the game from `active_games` and the players' `current_game`, but `game:{id}:state`, `game:{id}:commands` and `game:{id}:moves` are deleted only by `clear_game_state`, which only the finish path and the reconcile "aborted" branch call; the state hash of a live game has no TTL. Every first-move no-show and every manual abort leaks three keys. With Redis without `maxmemory` (42.21) this is slow unbounded growth; with an eviction policy it would put live games' keys at risk. | `game_state.py:1899-1982`, `850-864` | V |
| R-03 | Bots, fair play | **The result of a game with a bot is client-authored, and it changes rating in tournaments and the ladder.** The server replays the moves and checks they are legal, but not that the bot's moves are the ones `/bots/move` returned; on `termination=timeout` the side whose flag fell is taken from the client (`resolve_bot_game_outcome`), with no clock evidence, and a "flag" win is accepted with an empty move list (`save_bot_game`, line 946). A player can save a fabricated win and gain tournament rating. This is the documented consequence of "bot clocks live on the client", but it now feeds a rating. **Fix:** keep the chain of bot replies (a hash of each `fen_after` the server returned) in the ladder/tournament session and require it at save; refuse a flag win under N plies or under the elapsed time the claimed clock implies. | `src/api/bots.py:376-408`, `903-1083`; `ladder.py:213-231` | V |
| R-04 | Puzzles | **Puzzle rating is applied twice by parallel requests.** `play`/`give_up` read the session from Redis (`_active`), `_finish` commits the rating and the attempt, and only then drops the session. Two correct moves sent at once (double-click, two tabs, a script) both pass `_active` and both finish: double rating, two attempts, double theme progress. `user.puzzle_rating` is also a read-modify-write without a row lock. **Fix:** claim the session atomically first (`GETDEL` or a compare-and-delete script); a two-parallel-calls test on real Redis. | `puzzles.py:498-510`, `546-582` | V |
| R-05 | Kids | **Kid mode leaks through the shared study room.** `_shown()` empties only the room chat for a child; the host's question `prompt` (300 chars) and `options` (6 x 80) go to every participant unfiltered (no `civility`, no ban check), and `answer` is stored as sent and shown to everyone with the player's name. A stranger can give a child a room code and send free text through the question; a child can do the same to adults. This is the channel the kid-mode rules close everywhere else. | `src/api/study.py:35-40`, `151-157`; `study_room.py:226-262` | V |
| R-06 | Data | **No database timeouts anywhere, and no concurrent index builds.** No `statement_timeout`, `lock_timeout` or `idle_in_transaction_session_timeout` (engine, server settings or migrations); none of the 67 index-creating migrations uses `CONCURRENTLY`. A slow query or a leaked transaction holds a pooled connection indefinitely; during a deploy, `migrate` runs while the old API serves, and an `ALTER` waiting behind one long transaction queues an exclusive lock that blocks every later query on that table, including game finishes. **Fix:** server settings on the engine (for example 15 s statement, 5 s lock, 60 s idle-in-transaction), `SET lock_timeout` in migrations, `CONCURRENTLY` for indexes on large tables. | `src/db/session.py:29-34`; `migrations/` | V |
| R-07 | Ops | **Operations are blind.** There is no running Prometheus/Alertmanager (`DEPLOY.md` section 6 says so); the rules in `alerts.yml` have never fired. Workers, the simulation queue, the notification worker and beat have no health checks; nothing notices a stopped beat (reminders, arena awards, correspondence expiry, deferred account erasure), a full disk (PostgreSQL data, WAL archive, backups and Docker logs share one disk), a failing WAL archive or Redis memory. The only external signal is a 5-minute uptime ping. | `docker-compose.prod.yml`, `alerts.yml`, `DEPLOY.md` section 6 | R (the absence of health checks and of an alerting service V) |
| R-08 | Ops | **No resource limits; an unhealthy API is never restarted.** Only the `backup` service has `mem_limit`; `api`, `db`, `redis`, `web` have no CPU or memory caps, no `pids_limit`, no `read_only`, no `cap_drop`. Stockfish in the API competes with the event loop, and the OOM killer may pick `db` or `redis`. The API health check marks the container "unhealthy", but `restart: unless-stopped` does not act on that and nothing else does. PostgreSQL keeps the default 100 connections while two API processes can open up to 60 and the workers more; raising `WEB_CONCURRENCY` to 4 (a documented setting) exceeds it. | `docker-compose.prod.yml` | V (limits, `max_connections`) / R (restart) |
| R-09 | Server | **One default thread pool for everything blocking.** 47 `asyncio.to_thread` call sites and no own executor: the default pool (about 6 threads on a 2-core host) serves engine waits (up to `ENGINE_ACQUIRE_TIMEOUT_S` = 10 s), Celery publishing, direct SMTP and password hashing. A burst of bot moves parks every thread on engine waits; logins and task publishing then stall, and publish time-outs trip the broker cooldown that is shared by every queue (D-12). **Fix:** separate bounded executors for the engine and for hashing/publishing. | `src/` (grep `to_thread`) | V (count) / R (effect) |
| R-10 | Workers | **Celery tasks have no time limits, and only `send_mail` acknowledges late.** A hung engine or DB call in `analyze_game` or `simulate_tournament_game` pins a worker child forever (the simulation queue has concurrency 1, so the whole queue stops); a `docker compose up -d` gives workers the default 10 s to stop, and an in-flight simulation is lost because it was acknowledged on receipt. | `src/worker/celery_app.py`, `tasks.py` | V (absence) / R (effect) |
| R-11 | Client | **No refresh-and-retry on an ordinary 401.** `apiResponse` sends whatever token it has and never reacts to a 401; refresh is a timer set before expiry. After a laptop wakes or a frozen tab resumes, the timer fires late and every request until then (saving settings, a puzzle attempt, messages) fails with a generic error; only the game socket, the bot save and `/me` handle 401. **Fix:** on a 401 with a token, `refreshSession()` once (the shared in-flight promise already deduplicates) and retry once; also refresh on `visibilitychange`/`online` near expiry. | `frontend/src/services/http.ts:31-55`; `authToken.ts:68-83` | V |
| R-12 | Game core | **Concurrent recovery from the database can undo an applied move (after Redis loss).** `_recover_state_from_db` writes the whole hash with a plain `HSET`, no `WATCH`, no "only if absent". Two callers that both find the hash empty (a player's action and the reconcile pass) both rebuild it; a move applied between them is silently reverted by the slower one, and `last_move_at = now` gives the mover free time. | `game_state.py:733-802` | R |
| R-13 | Arenas | **`GET /arenas/{id}` is public, heavy and unlimited, and it writes.** Each poll, anonymous ones included, runs `advance_swiss` (a write path with a row lock and a commit), the results over all games and players in Python on the event loop, and per-division queries - for divisions of up to 500 players polled every few seconds. **Fix:** cache the rendered table for 2-3 s keyed by the last game count, a public limit, advance only on game finish. | `src/api/arenas.py:98-130` | R |
| R-14 | Abuse | **Resource-creating routes without a limit.** `POST /tournaments` has no `rate_limit` and queues Celery simulations for every non-career tournament; the arenas, conferences, ladder, personalities and skills routers have no router-level limit either; `GET /arenas` may write (`ensure_schedule`) for anonymous callers. There is no default limiter, so each new route must remember its own. | `src/api/tournaments.py:187-210` and the routers named | V (tournaments) / R (others) |

### 5.3 P2

Live game core (all R unless marked):
- **P2-01 (V)** `clear_game_state` deletes `user:{id}:current_game` without checking it still points at this game; a player
  who got the next game (arena round, accepted rematch) in the seconds of `_record_finish` loses the link, and reconnects stop
  seeing the new game (`game_state.py:850-864`). Fix: compare-and-delete, as `get_active_game_id` already does.
- **P2-02** Lobby challenges never expire and `accept_challenge` does not check presence: after a worker crash (no `finally`),
  a ghost challenge stays in the lobby and an acceptor starts a rated game against an absent player (`matchmaker.py:333-346`,
  `756-797`).
- **P2-03** `accept_challenge` consumes the challenge before the start is certain; a failed start leaves the challenger
  "searching" with no event (`matchmaker.py:783-795`).
- **P2-04** `_reject` for a malformed `make_move` with any `game_id` recovers that game from the database and echoes its PGN
  to a non-participant (`websockets.py:1058-1076`).
- **P2-05** The post-game follow-up (anti-cheat, `advance_after_game`, analysis scheduling) runs inside the connection's
  serial message loop, so the player's next messages, `pong` included, wait behind it (`websockets.py:617-634`, `920-953`).
- **P2-06** Every move replays the whole game (`restore_board`) and checks repetition on the full stack inside the `WATCH`
  retry loop, on the event loop: linear in game length, repeated on every retry (`game_state.py:1050`, `game_engine.py`).
- **P2-07** A rematch keeps odds only for Chess960 and hourglass: a rematch of a position or time-odds game starts from the
  standard position with equal clocks (`websockets.py:149-175`).
- **P2-08** The reconnect snapshot (`applyMatchFoundSnapshot`) has no version guard for the same game, so an older snapshot
  can overwrite a newer `move_made` delivered first (`useGameSocket.ts:297-345`).
- **P2-09** No half-open detection on the client: with a dead TCP connection the badge shows "online" and moves go nowhere
  (they are queued only when the socket is not `OPEN`). A watchdog (no frame for about 15 s in a live game: reconnect)
  closes it (`gameSocket.ts`).
- **P2-10** `trust_factor` is a read-modify-write without a lock; two overlapping evaluations lose a penalty (`anticheat.py`).
- **P2-11** The presence heartbeat does two serial Redis calls per connection every 10 s; at a few thousand connections a
  pass exceeds the 35 s presence limit and players appear offline (`connection_manager.py`). Pipeline it.

Competition, puzzles, bots:
- **P2-12 (V)** Swiss pairing drops the games of the round's bye player from the history it pairs by: the opponents lose the
  points earned against that player, and earlier byes count as 0 (`arena.py:584-588`). Standings are unaffected (they use
  `ArenaPlayer.score`); the pairing order is wrong.
- **P2-13** A pairing that fails because a player is busy gives both players a draw without play - a player who keeps a
  casual game open at the round boundary collects half a point for both (`arena.py`, `_start_swiss_game`). Possibly intended;
  the owner decides.
- **P2-14** Decisive arena games and the berserk bonus have no minimum number of plies (only an agreed early draw is
  zeroed): two players can farm points with 1.e4 e5 and a resignation (`arena.py`, `on_game_finished`).
- **P2-15** Rating writes outside PvP are read-modify-writes without a row lock (`tournaments.apply_rating`, the bot save,
  forfeit and withdrawal paths); a PvP finish in the same category at the same moment loses one update.
- **P2-16** `ensure_schedule` deletes "empty" future arenas without a lock; a join in between fails.
- **P2-17** The tournament simulation keeps a transaction open while a whole engine game is played in a thread; a bad bot
  configuration leaves `started_at` set, the game is retried forever and the round never closes
  (`tournament_simulation.py`).
- **P2-18** Puzzle selection uses `ORDER BY random() LIMIT 1` over a rating window or a theme set, up to five times per
  request (`puzzles.py:189`, `196`, `327`); slow on a large table.
- **P2-19** `engine_info.engine_name` is `lru_cache`d and caches `None` after one transient failure for the life of the
  process.

Security and privacy:
- **P2-20 (V)** The unauthenticated `GET /profile/{username}` returns `kid_mode`, so anyone can list which accounts are
  children and then read their stats and activity (`profile.py:511`). The search hides children; the profile does not.
- **P2-21 (V)** The study room `answer` has no length limit (any JSON string up to the 1 MB body limit), and a room has no
  participant cap; the whole room is re-sent to every poller about once a second.
- **P2-22** One failed-attempt counter per username: ten wrong passwords per 15 minutes lock a chosen player (a moderator, the
  owner) out indefinitely, and the same counter is the only guard on a 4-character guardian code a child can guess
  (`auth.py:104-110`, `kid_mode.py`). Scope the lock by username and IP; require a longer guardian code or lock it hard.
- **P2-23** Password reset does a database write and an awaited mail send only for a known address: the latency reveals
  which addresses have accounts (`email_links.py:168-180`). Send the mail through the queue for both.
- **P2-24** Refresh sessions have no absolute lifetime: every rotation renews 30 days, so a stolen cookie that keeps being
  used lives until "sign out everywhere" (`auth_sessions.py`).
- **P2-25** E-mail link tokens stay in the address bar and in client error reports (`clientErrors.ts:44` sends `search`);
  `history.replaceState` after reading the token fixes it.
- **P2-26** `/health` and `/health/ready` are public and unlimited, probe the database and Redis on each call and expose the
  version and drain state.

Client:
- **P2-27** No default timeout or abort on ordinary requests (`http.ts`); a hung proxy leaves spinners forever and stale
  responses can overwrite newer state.
- **P2-28** About 20 hand-written polling intervals do not pause in a hidden tab (arena pages, messages, the social header,
  simuls, correspondence).
- **P2-29 (V, count)** 24 `any` in `useGameSocket.ts`, where the server messages are handled: no typed protocol, no
  runtime check, so a renamed field silently becomes `undefined`.

Operations:
- **P2-30** One global broker cooldown for all queues: one slow analysis publish silences push and simulation scheduling.
- **P2-31** The beat schedule file is on `/tmp`; `migrate` re-runs the role script and the puzzle import on every `up`.

### 5.4 D (design and maintainability)

- **D-01** `game_state.py` (2,144 lines) mixes Redis state, clock rules, lifecycle, persistence, reconciliation, the leader
  loop and notifications; state cleanup is done separately by finish, abort and reconcile - which is how R-02 and P2-01
  arose.
- **D-02** The Redis game hash is an untyped string map with string flags (`"true"`, `"1"`); every reader coerces on its own.
- **D-03** `websockets.py` repeats the "claim, record, broadcast, follow-up" sequence four times (resign, claim, draw, move).
- **D-04** `Chessboard.tsx` (2,454 lines) holds at least 96 `useState`/`useEffect` calls and 17 hooks; every state change
  re-renders the whole board tree, and no part of the board is memoised.
- **D-05** Two Swiss implementations (`arena.py` and `tournaments._advance_swiss`) with different history and bye handling.
- **D-06** Rating writes live in four places (PvP `rating.py`, `tournaments.apply_rating`, `ladder.apply_result`,
  `puzzles._finish`), each with its own read-modify-write.
- **D-07** Authority is split: PvP is server-authoritative; bot, ladder and tournament games trust the client (R-03).
- **D-08** `bots.py` (1,083 lines) holds the routes plus bot-user creation, save orchestration, ladder and tournament checks,
  memory updates and PGN building - against the project's own rule 4 ("a route only validates and calls a service").
- **D-09** A `GET` triggers state transitions (`advance_swiss`, `ensure_schedule`).
- **D-10** Coverage gates are global averages (server 95%, client 96%/87%); a weak file hides behind strong ones. The
  "~97.5% measured 22.11" note in `pyproject.toml` is stale.

## 6. Assessment by area

### 6.1 Live game core
Correct and careful in its rules: the clock rules are pure; flag on a move and the timeout loop agree on the lag allowance;
Redis transitions use `WATCH`/`MULTI` with retries; rating is applied once; the client heals from stale events. The weakness
is lifecycle ownership: creation, finish, abort, recovery and cleanup are spread across a 2,144-line class and a 1,173-line
socket module, and each path tidies differently (R-02, P2-01, R-12). The next defects will come from there. The serial
per-connection loop and the full-game replay per move are the first performance limits (P2-05, P2-06).

### 6.2 Competition and bots
Pure rule modules, row-locked finish paths and the two-phase swiss round (42.2) are right. Weaknesses: client authority for
bot games now feeds ratings (R-03); four separate rating writers (D-06); two Swiss engines (D-05); a heavy public GET that
writes (R-13); no minimum-plies rule for arena points (P2-14). The fair-play guard and the engine budget hold.

### 6.3 Security, privacy, kids
No P0, no IDOR, no injection, no XSS sink, no SSRF found. Session and credential lifecycle is strong. The weak spot is the
shape of kid mode: it is a deny list enforced channel by channel, so a new channel (the study room) leaks (R-05). Abuse
resistance of resource-creating and anonymous routes is uneven because there is no default limiter (R-14). Lock-out and
guardian-code trade-offs need scoping (P2-22).

### 6.4 Data, infrastructure, operations
Builds are reproducible, images are pinned and non-root, migrations are checked in CI, backups have restore drills, and the
nightly job injects real faults. What is missing is protection at run time: database timeouts (R-06), container limits and
self-healing (R-08), separate executors (R-09), Celery time limits (R-10) and, above all, alerting that actually runs (R-07).
At ten times today's users the order of failure is: the four engine processes and the six threads of the default pool; then
the 100 PostgreSQL connections; then one Redis without a memory cap carrying game state, rate limits, the broker and caches.

### 6.5 Client
One network layer, error codes mapped to the catalogs, an in-flight-shared refresh that never logs a player out on a server
error, route-level code splitting, a throttled clock, an aria-live move announcer, zero `ts-ignore` and complete catalogs.
Weaknesses: the 2,454-line board component (D-04); an untyped live-game protocol (P2-29); no 401 retry (R-11), no request
timeouts (P2-27), polling that does not pause (P2-28); 35 suppressed hook-dependency warnings, each a place a stale closure can
hide.

### 6.6 Process, tests, documentation
See section 8. In short: the rules are good, the enforcement is partial, and the proof is mostly on doubles. The amount of
ceremony per task is high, and the hottest shared file (`ToDo.md`) is edited by every pull request.

## 7. The structural refactors worth doing

In order of value. Each is done in small pull requests behind the existing tests, never as one rewrite.

1. **A `GameLifecycle` module that owns every transition** (create, claim end, record, abort, recover, clean up) with one
   `finalize` that writes the database, cleans Redis with compare-and-delete and TTLs, and schedules the follow-up as a
   background task. Closes R-02, P2-01, P2-05, makes R-12 a one-place fix and shrinks 42.15. Then split `game_state.py` into
   `clock_rules.py` (pure), `live_state.py` (Redis operations and scripts), `finish.py`, `reconcile.py`, and parse the Redis
   hash once into a typed `GameState`.
2. **One rating writer**: lock the user row, apply a delta, write the ledger - used by PvP, tournaments, the ladder and
   puzzles. Closes R-04 (with the atomic session claim), P2-15 and D-06.
3. **Server-verifiable bot games**: the bot-reply chain and elapsed time in the session, save orchestration moved from
   `bots.py` to `services/bot_games.py`. Closes R-03, D-07, D-08.
4. **A typed live-game protocol on the client** (`gameProtocol.ts`: a discriminated union with a runtime check at the
   socket boundary), then split `useGameSocket.ts` into connection lifecycle and state application, and `Chessboard.tsx` into
   a thin container, a memoised board view and separately subscribed clocks, move list and chat. Closes P2-29, most of D-04
   and P2-08.
5. **A resilient HTTP client**: default timeout and caller signal, one 401 refresh-and-retry, `useApi` / `usePolling` hooks
   that abort on unmount and pause in hidden tabs. Closes R-11, P2-27, P2-28.
6. **One Swiss engine** behind one pairing-input builder that handles byes and history; arena results cached; transitions
   off the GET path. Closes P2-12, R-13, D-05, D-09.
7. **Kid mode as an allow list**: a field that carries user-authored text to another player is declared as such and filtered
   in one place, and a guard test fails if a response model carries free text without the declaration. Closes R-05 and the
   next channel.

## 8. The process: what to change

What holds: the post-mortem PM-001 names the real root cause (the author, the tests and the audit came from one context);
guard tests make classes of defect impossible; the CI pipeline is serious; the owner's controls (freeze, never worse,
launch gate) are the right ones. What follows are the changes with the most leverage, ranked.

1. **Make the gates real.** Re-enable branch protection (R-01) and check it nightly. Make "green" mean one thing: merge only
   on GitHub CI for the combined tree (a merge queue, or the merge train used on 08.12: each branch merges the previous one and
   the last branch's CI proves the whole set). The local CI is a fallback only when Actions cannot run, and it must then run
   every job including Playwright.
2. **Prove risk areas on real backends, mechanically.** A guard test that fails when a service using `with_for_update`,
   `.watch(`, `SET NX` or a unique-key race has no test in `tests/integration`. Make the in-memory pipeline able to raise
   `WatchError` on demand so the retry paths run in the fast suite too.
3. **Matrix tests (42.23) before more features.** One parametrised matrix over variant x starting side x time control x
   odds x berserk x result x termination, driven through the real WebSocket path and asserting the invariants (the game starts,
   the right side moves, the flag and the no-show behave, rating once). Every sprint 42 P0 was a cell of this matrix.
4. **Independent review that is actually independent.** For risk-area pull requests the reviewer should be a different
   model family or a human, recorded in the pull request; the daily cold audit is useful but shares the authors' blind spots.
   Keep "a guard for every escaped defect", and count it.
5. **A rules registry.** For every "must" in `CLAUDE.md` section 2 and 4, one line naming the guard test that enforces it or
   saying "unguarded". The highest-risk unguarded rules become tests: engine only through the pool (a grep guard), no
   player-facing strings in `src/`, route thinness (a size or statement budget per route), every router has a limiter, no
   `any` growth, `exhaustive-deps` suppressions need a reason.
6. **Ops as code with alarms that fire.** A minimal running Prometheus + Alertmanager (or a hosted equivalent) with the
   rules that exist, plus beat-missing, worker-down, disk, WAL archive and Redis memory; a CI check that the configured pools
   fit `max_connections`; container limits; an autoheal for the API.
7. **Cut the cost of ceremony.** One file per task (`tasks/NN.mm.md`) with a generated index, `ToDo.md` reduced to the Now
   block and the index (it is the file every parallel pull request conflicts on); generate the parts of `ARCHITECTURE.md`
   that can be generated (module map, routes, guard lists) and check the rest in CI (a changed module needs a changed
   docstring or a stated reason). Size ratchets on the largest files so they can only shrink.

## 9. Recommended order of work

These go into `ToDo.md` as sprint 43 (after the open P1s of sprint 42, except where a step says otherwise).

1. **Before anything else:**
   - R-01: the owner re-enables branch protection; the nightly check.
   - R-05: kid mode in the study room.
   - R-02: abort cleanup.
   - R-04: the puzzle double finish.
   - R-03: bot games verified on the server.
2. **Before the launch gate:**
   - R-06: database timeouts and safe migrations.
   - R-07: alerting that runs.
   - R-08: limits and self-healing.
   - R-09: executors.
   - R-10: Celery time limits.
   - R-11: the client 401 retry.
   - R-12: atomic recovery.
   - R-13: the arena page.
   - R-14: a default limiter.
   - 42.23: the matrix.
3. **With the refactors of section 7, in their order:** the P2 items fall out of them; the remaining ones as small tasks.
4. **Process changes of section 8** alongside, starting with items 1, 2 and 5 (they are cheap and prevent the next round of
   escaped defects).

## 10. Limits of this review

- **Dropped on re-check or out of scope:**
  - "18 of 262 test files are integration tests": the count is 18 of 276.
  - "The client is 11.2k lines": it is 61.3k.
  - The process reviewer's statement that branch protection "is claimed but cannot be verified" was verified, and it is
    absent (R-01).
- **Not covered:** load and soak behaviour (no load test was run), the content of the 121 migrations one by one, colour
  contrast and full accessibility, bundle sizes (no build was run), the e-mail and push providers' behaviour, production
  configuration on the server (only the repository's compose and nginx files were read).
- **R items** were read in the code by an area reviewer, not re-checked by the lead. Each needs a failing test before its fix,
  as the project's rules require - a lead that does not reproduce is closed with that note, not fixed.
