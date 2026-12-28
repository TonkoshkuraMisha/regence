# Full project audit: the prompt

The prompt the owner gives a Claude Code session for the deepest audit of the whole project (owner request of
11.12.2026). It is not a review of one pull request or one branch: it reads the whole repository in its latest active
state, `dev` and `master` both, and re-verifies the external findings recorded below against the current code. The
owner's original was in Ukrainian; this is its full English text (the repository's language policy, `CLAUDE.md`).

How to use it: open a session in the repository on any host and paste the block below. It runs many subagents and
takes a large part of the usage limit; the full run is meant before a release or after a large merge, not every day
(the daily cold audit, `WORKFLOW.md` section 5, covers the day-to-day reading).

---

```text
Audit the whole regence project as deeply as possible. Not the core only, not one branch and not one pull request: the
entire repository in its latest active state - `dev` (the latest code) and `master` (what production runs) both.

## 0. Scope and starting point
1. `git fetch --all --tags`. Record the commit of `origin/dev` and of `origin/master` you audit; the report names both.
2. `git log --oneline origin/master..origin/dev` and `git diff --stat origin/master origin/dev`: what is in `dev` but not
   yet in production. A defect found in `dev` is checked in `master` too: the report says where it lives (dev only,
   both, master only) - a defect in `master` is live on the server now.
3. Read first: `CLAUDE.md`, the "▶ Now" block of `ToDo.md`, `python project_status.py`, `docs/ARCHITECTURE.md`,
   `docs/STANDARD.md` (sections 18, "Daily cold audit" with the ten bug classes, Appendix C.2, D.3, PM-001, "Launch
   readiness gate"), `docs/RULE_GUARDS.md`, the earlier reviews in `docs/reviews/` and the open tasks of `ToDo.md`, so a
   finding that is already recorded or already fixed is not reported as new.
4. The whole system: every module of `src/`, `frontend/src/`, `migrations/`, `scripts/` (backup, deploy, dev), Docker,
   nginx, `.github/workflows/`, the docs that make promises (`DEPLOY.md`, `docs/STANDARD.md`, the platform guide).

## 1. Work protocol (mandatory)
1. **Do not fix code yet.** First check every item directly in the code. Use subagents with `model="sonnet"` to check
   zones in parallel; do not pull whole files into the main context.
2. For every item give a verdict: **Confirmed / Partly confirmed / Not confirmed / Deliberate trade-off (TD) / Already
   fixed** - with exact `file:line` and a real failure scenario (or the proof why it does not reproduce; for "Already
   fixed" - the pull request or commit and the test that proves the fix, and whether the fix is in `master` yet).
3. For every confirmed P0 and P1 record:
   - which tests let it through and why (SQLite instead of real PostgreSQL, mocks instead of real Redis, a missing
     client test, a missing negative shell test);
   - which **regression test** must fail first and then prove the fix (`tests/integration` on real PostgreSQL/Redis for
     every lock and race, Vitest for the client, a shell test for `pg_backup.sh`);
   - which **guard test for the bug class** (rule 3 of `docs/STANDARD.md`) is added so the class does not return (for
     example: a check of `key_share=True` before an `UPDATE`, a search for non-atomic `get` + `delete` instead of
     `delete_if_equal`, for synchronous PGN parsing inside `async def`, and so on).
4. **The result of this step:**
   - A verdict table over all findings: the 17 external items below plus everything the audit finds itself (P0 / P1 /
     P2).
   - A plan of small independent pull requests (P0 first, then P1, then P2), with a mini-spec (format C.2 of
     `docs/STANDARD.md`) for every P0.
   - The questions that need the owner's decision (for example: the Redis architecture - separate instances, or the
     `maxmemory`/AOF policy; the isolation level of `alloy`; whether the `security.yml` jobs are required).
   - Only after the owner confirms the plan: write the tasks into `ToDo.md` (in Ukrainian), update the log in
     `docs/STANDARD.md`, and go to the fixes one pull request at a time (first the test that catches the bug -> then the
     fix -> a complete green run).

## 2. Agents and skills
Run the zones in parallel with subagents (`model="sonnet"`, each independent: it did not write the code it reads).
Use these skills and agents where the session has them; where one is missing, its subagent follows the same checklist
by hand and the report says the skill was not available:
- `/backend-design:audit` - endpoints, workers, integrations;
- `/claude-security:claude-security` - a security scan of the whole repository (`/security-review` covers only the
  changes of one branch, so it is not a substitute for the whole repository);
- `/engineering:tech-debt` - technical debt with priorities (against the register in `docs/STANDARD.md`);
- `/backend-design:hunt-n-plus-one` - N+1 queries in the ORM;
- the agent `backend-design:schema-reviewer` - models and migrations (`src/models/`, `migrations/versions/`);
- `/engineering:testing-strategy` - test coverage and what is missing (per risk zone, real backends vs doubles);
- `/code-review` at the highest level the owner allows, on `origin/master...origin/dev` for what is not yet released.

One subagent per zone of the weekly rotation of `docs/STANDARD.md` ("Daily cold audit"), each reading its zone as one
flow against the ten bug classes, checklist D.3 and the launch readiness gate:
1. Live game core: `src/services/game_state.py`, `game_engine.py`, `src/api/websockets.py`, `ws_protocol.py`,
   `matchmaker.py`, `connection_manager.py`, `lag_probe.py`, `rating.py`, `rating_ledger.py`.
2. Accounts and security: `src/api/auth.py`, `deps.py`, `oauth.py`, `two_factor.py`, `rate_limit.py`, `fair_play.py`,
   `src/core/security.py`, `src/services/auth_sessions.py`, `account.py`, `registration.py`, nginx.
3. Tournaments and arenas: `arena.py`, `arena_schedule.py`, `conferences.py`, `tournaments.py`, `tournament_rules.py`,
   `tournament_simulation.py`, `ladder.py`, `correspondence.py`, `simuls.py`, `events.py`.
4. Children and community: `kid_mode.py`, clubs, `direct_messages.py`, `feed.py`, `moderation.py`, `civility.py`,
   `notifications.py`, `web_push.py`, every channel that delivers one player's text to another.
5. Data, migrations, workers, operations: `src/models/`, `migrations/versions/`, `src/worker/`, `engine_pool.py`,
   `analysis_service.py`, `move_check.py`, `scripts/backup/`, `docker-compose*.yml`, `Dockerfile`, `.github/workflows/`.
6. Client: `frontend/src/services/http.ts`, `gameSocket.ts`, `wsProtocol.ts`, `components/chessboard/hooks/`,
   `Chessboard.tsx`, and the rest of `frontend/src` (sections, i18n, accessibility, bundle).
7. Everything else in `src/services/` and `src/api/` that no zone above names (puzzles, trainers, library, bots, coach).

## 3. Rules for findings
- Every finding has `file:line` and a reproduction scenario. Re-read it in the code yourself before recording it
  (status V - verified in code, R - reproduced by a script or a test).
- A subagent's claim that does not hold is not recorded as a defect; list it under "not confirmed", with the reason.
- Do not duplicate open `ToDo.md` tasks or the tech-debt register: link to them.
- Checks: `uv run ruff check . --quiet`, `uv run mypy`, `uv run python -m pytest -q --tb=short --no-header`,
  `cd frontend && npm run lint && npx vitest run --reporter=dot && npm run build`; the full tree with the integration
  tests on real PostgreSQL and Redis - `scripts/dev/local_ci.py` (on a host short of memory, rely on CI and say so).
  If useful: production errors from Sentry, metrics and logs from Grafana Cloud, library docs from Context7.

## 4. External findings to verify
These are the findings of the independent external audit. Re-verify each against the current `dev` and `master`;
several may have been fixed since (sprints 50 and 51 of `ToDo.md`) - then the verdict is "Already fixed", with proof.

### P0 - Critical (deadlocks, fake results, DoS, Redis failure)

1. `src/services/anticheat.py` (`evaluate_game_telemetry`) - a fake fix of a race (`FOR KEY SHARE`), a deadlock in
   PostgreSQL and lost penalties:
   - `.with_for_update(key_share=True)` is used (task 43.13, P2-10). In PostgreSQL `FOR KEY SHARE` is a shared lock;
     two parallel transactions take it at once, read the same `trust_factor`, and on `UPDATE users` (`FOR NO KEY
     UPDATE`) get a `DeadlockDetectedError` or a lost update (SQLite ignores `with_for_update`). Needed:
     `with_for_update()` (or `no_key=True`).
   - The lock in the loop over `moves_by_player.items()` is taken in the order `[white_player_id, black_player_id]`,
     not `sorted(...)` - an AB/BA deadlock in rematches with swapped colours.
   - Inside the loop, after the lock on `User` is taken, a Redis network call runs (`await
     engine_requesters_during_game(...)`) - a violation of bug class 3.
   - The idempotency marker `anticheat:evaluated:{game_id}` (TTL 90 days) is written to Redis **before** `await
     db.commit()` - if the commit fails, the game is marked as evaluated for 90 days and the penalty is lost. (Since task
     39.212 d there is no Redis marker: the mark is the game row's `telemetry_evaluated_at`, committed with the penalty.)

2. `src/services/arena.py` (`advance_swiss`, `_start_swiss_game`) - a `drain` during pairing turns a Swiss or match
   round into fake `1/2-1/2` draws:
   - `advance_swiss` checks `drain.is_draining()` before the lock and before the ~3-second `swiss_pairings`.
   - Then `_start_swiss_game` calls `matchmaker.prepare_round_game(...)`, which calls `drain.ensure_accepting_games()`
     again and raises `MatchmakingError("server_draining")`.
   - `_start_swiss_game` catches any `MatchmakingError` without checking the code and writes a fake
     `Game(status=ABORTED)` + `ArenaGame(result="1/2-1/2")` with 0.5 points to both. `server_draining` must roll back
     the opening of the round and wait, not hand out draws.

3. `src/api/websockets.py` (`_load_game`, `_reject`) + `src/services/game_state.py` (`get_game_state`,
   `_recover_state_from_db`) - a DoS of the event loop and a bloated Redis/AOF:
   - An authorised user can pass any `game_id` (an old finished or archived game) to `spectate_game`, `chat_message`,
     `chat_history`, `offer_rematch`, `decline_rematch`, or even an invalid `make_move` (which goes to `_reject` before
     the rate limit and calls `get_game_state(game_id)`).
   - If the hash is not in Redis, `_recover_state_from_db` goes to PostgreSQL, **synchronously on the event loop**
     (without `asyncio.to_thread`, unlike `_record_finish`) replays the whole PGN through `recovered_moves_uci` ->
     `restore_board`, and then writes the old game to Redis for 6 hours (`FINISHED_STATE_TTL_S`) with a synchronous
     `fsync`.
   - `_recover_state_from_db` also keeps a PostgreSQL session open through the Redis `WATCH/MULTI`.

4. `docker-compose.prod.yml` (`redis`) - `--appendfsync always` on a single Redis without `maxmemory`:
   - `mem_limit: 1g`, no `--maxmemory` and no `--maxmemory-policy`, while one Redis serves everything: live games, rate
     limits (`SET NX` + `INCR` on every HTTP request), `note_active_player`, presence heartbeats, pub/sub, the Stockfish
     cache, refresh sessions and the Celery broker.
   - With `--appendfsync always` every HTTP request and heartbeat does a synchronous disk `fsync` (risk of exhausting
     IOPS and freezing moves), and without `maxmemory` data growth or the copy-on-write fork of an AOF rewrite ends in a
     `SIGKILL` from the cgroup OOM killer.

### P1 - Serious (security, consistency, client, backups, database pools)

5. "Resurrection" of revoked sessions after `logout-all` and a password change (`src/api/auth.py`,
   `src/services/auth_sessions.py`):
   - `revoke_everywhere` raises `token_version` and deletes `sessions:{user_id}`, but does not delete
     `refresh:<sha256>`.
   - `POST /auth/refresh` calls `auth_sessions.rotate(token)` **before** checking `user.token_version != found[1]` -> the
     old token creates a new `refresh:<sha256>` for 30 days and puts the device back into `sessions:{user_id}` before
     the endpoint answers 401.
   - `devices()` (`GET /auth/sessions`) checks only that `entry["k"]` exists, not `token_version`, so the revoked device
     is listed among the active sessions again.

6. The client's `handleServerError` and the missing `move_ack` (`frontend/src/components/chessboard/hooks/
   useGameSocket.ts`, `src/api/websockets.py`):
   - `ActionContext.reject_move` sends the error through `send_personal_message` to every tab and without a `game_id`.
   - `handleServerError`, when `fen`/`pgn` are present, checks neither the `game_id`, nor `ver >=
     stateVersionRef.current`, nor the bot or spectator mode -> a late `error` takes the board and `stateVersionRef`
     back, or breaks another tab.
   - `_spectate_game` sends `spectate_unavailable` without a `game_id`: a click on an already finished game B while
     watching game A resets the board to an empty `new Chess()`.
   - In `docs/STANDARD.md`, "Idempotent duplicate move" (`move_ack`, task 42.22) is marked ✅, but the client
     (`useGameSocket.ts` / `gameSocket.ts`) does not subscribe to `move_ack` at all.

7. `fairplay:ip:{ip}` is never cleaned on shared addresses (`src/api/fair_play.py`):
   - `remember_player_ip` does `SADD` and renews the `EXPIRE` of the whole set (12 h) whenever anyone signs in from
     that address (a school, a cafe, CGNAT), and does not remove a player from the old address when the network
     changes -> false `409 engine_locked_guest_ip` and false `same_ip_engine` reports.
   - `_guard` walks `smembers` in a sequential loop (2+ Redis requests per player) with a PostgreSQL transaction open
     (`end_reads` only in `finally`), instead of a pipelined `active_games_of` after the database read is closed.

8. Holes in the contact rules and kid mode (`src/services/matchmaker.py`, `src/api/websockets.py`):
   - `matchmaker.start_game_from_invite` checks `blocked_either_way` but not `contact_rules.may_invite` -> the kid-mode
     limit on personal invitations (decision 9.1) is bypassed through `/challenge/{code}`.
   - `_decline_rematch` accepts `in_progress=None`, does not check that a rematch offer exists, and does not check
     blocks -> a blocked user can spam `rematch_declined` (with its sound) over an old game.

9. GDPR anonymisation and export (`src/services/account.py`):
   - `anonymise()` changes `users.username` but does not remove the real nickname from the `[White "..."]` /
     `[Black "..."]` tags in `games.pgn`, from the `payload` of other players' `notifications` (`"from"`), and does not
     clear `users.invite_id`.
   - `export_data()` collects all of a user's tables into one dict in memory, without streaming or pagination (risk of
     an OOM or of nginx's 60 s timeout).

10. Backups and the restore check (`scripts/backup/pg_backup.sh`):
    - `verify_latest()` and `drill_dump()` run `pg_restore` into a temporary database on the live production `db`
      server (disk space, extra WAL, an I/O dip), instead of an isolated instance as in `drill_pitr`.
    - Under `set -eu`, a `psql` failure before `alert` (in `drill()`, or at `DROP DATABASE` in `verify_latest()`) ends
      the function without an alert, while `verify_if_due`/`drill_if_due` swallow the error with `|| true` and still
      `touch "$VERIFY_STAMP"`/`"$DRILL_STAMP"`, putting the check off by 7-30 days.
    - `base_once()` looks for `*.backup` in `$WAL_DIR` right after `pg_basebackup -X none`, when the asynchronous
      archiver may not have copied the file yet -> an empty `wal_start` and a `pg_archivecleanup` that does nothing.

11. Database transactions and locks held across network I/O (`matchmaker.py`, `arena.py`, `websockets.py`, `deps.py`):
    - `matchmaker._create_game_record`: after `commit()`, `refresh(new_game)` and `player_marks.pair(session, ...)`
      open a new PostgreSQL transaction, and it is held across Redis and the WebSocket fan-out of
      `_notify_match_found` in `_launch()`.
    - `arena.advance_swiss`: the `Arena FOR UPDATE` lock is held through ~3 s of CPU (`swiss_pairings`) plus a loop of
      up to 128 pairs with Redis requests and savepoints (close to `DB_LOCK_TIMEOUT_MS = 10s`).
    - `deps.get_current_user` -> `_mark_active`: with the `get_db` transaction open it makes a Redis request and opens
      a second database session through `session_factory` (double use of the pool / pool starvation).
    - `websockets.py`: `ctx.db` is held across Redis I/O in `_join_queue`, `_create_invite`, `_berserk`,
      `_chat_message`.

### P2 - Gaps, edge cases, operational hygiene

12. `frontend/src/services/http.ts`: `path.startsWith('/auth/')` turns off the automatic refresh on 401 also for the
    authorised `/auth/sessions`, `/auth/logout-all`, `/auth/change-password`, `/auth/2fa/*`.
13. Client lifecycle (`gameSocket.ts`, `useClock.ts`, `useGameSocket.ts`):
    - `handleAuthExpired()` does not reset `reconnectTimer`, `watchdog` (`setLiveGame(false)`) and `attempt`.
    - Non-droppable messages in `pendingMessages` have no TTL and are not cleared when a game ends or a search is
      cancelled (an offline `join_queue` -> `leave_queue` on reconnect may still get matched).
    - `useClock.ts` uses `Date.now()` instead of the monotonic `performance.now()`; in `hourglass` mode, after the
      active player's clock reaches zero, the opponent's time keeps growing until `game_over` arrives.
    - In `useGameSocket.ts` the subscription `useEffect` returns early on `!token` and does not react to
      `onTokenChange`; `applyMatchFoundSnapshot` from the HTTP fields does not update `opponentGone`.
14. Edge cases in `src/services/arena.py` and `src/services/game_state.py`:
    - `arena.results()` builds `bye_points` from `p.byes` only, ignoring `p.requested_byes` (the sum differs from
      `score`).
    - `arena.ready()` does not check for an active non-arena game before adding to `waiting`, and on a refusal does not
      try the next candidate after `min(others)`.
    - `game_state._finish_pending_game` for `status == "aborted"` does not pass `no_show=side_to_move(raw)` to
      `_finalize_abort_in_db`.
    - `compensate_outage(wait=False)` with `OUTAGE_LOCK_KEY` taken overwrites `HEARTBEAT_KEY = now_ms` at once (if the
      lock holder dies midway, the remaining games get no compensation); `OUTAGE_LOCK_KEY`, `get_active_game_id`,
      `_hold_timeouts_leadership` and `remove_spectator` also use a non-atomic `GET` + `DELETE` instead of
      `delete_if_equal`.
15. Dead sockets leak in `src/services/connection_manager.py`: `_deliver_local` removes a socket on timeout from
    `_user_sockets` and `active_connections`, but not from `_board_sockets`, `_connections`, `_ip_sockets`,
    `_socket_ip`.
16. A race of account deletion with accepting a challenge (`src/services/account.py`, `src/services/matchmaker.py`):
    `request_deletion` commits `deletion_requested_at` before `leave_queue`, and `accept_challenge` does not check
    `account_state.open_account()`.
17. Operational and security divergences from the standard:
    - `docker-compose.prod.yml`: `alloy` runs as `0:0` with `/:/host/root:ro,rslave` (it can read the host's `.env`
      and secrets).
    - `frontend/nginx_locations.inc`: `account_guard` does not cover `/api/v1/account/delete`, `/account/email`,
      `/account/kid-mode`, `/auth/2fa/*`.
    - `.github/workflows/security.yml`: gitleaks, the dependency audits and CodeQL are not required for merging; in the
      `Dockerfile`, `ghcr.io/astral-sh/uv:0.13.8` is not pinned by digest.
    - `matchmaker._start_reserved_game` calls `int(time.time() * 1000)` instead of `state_manager.clock.now_ms()`.
    - `engine_pool.EnginePool.acquire()` does not check `self._closed` again after `self._slots.acquire(timeout=wait)`
      (it can spawn Stockfish during a shutdown).

## 5. The report
1. `docs/reviews/YYYY-MM-DD-full-project-audit.md` (English): the audited commits of `dev` and `master`; a short
   summary; an architecture diagram of the zones; the verdict table (verdict / severity / `file:line` / scenario /
   dev, master or both / tests that let it through / regression test / class guard / how to fix); "not confirmed"
   with reasons; the plan of pull requests with the P0 mini-specs; a two-week plan; the owner's questions.
2. One pull request into `dev` with that document only (no code changes, no `ToDo.md` changes before the owner confirms
   the plan).
3. To the owner in the chat: a short summary in Ukrainian, the plan and the questions that need the owner's decision.
```
