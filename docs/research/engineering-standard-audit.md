# Audit against the engineering standard (01.12.2026)

The owner added an engineering standard for the portal (`CHESS_PORTAL_SYSTEM_PROMPT.md`, generalised and
extended on 01.12.2026; Regence's profile — `docs/engineering-standard.md`; the owner's original —
git history (commit c211ea54, `docs/owner-decisions/08-chess-portal-standard-original.uk.md`)): server authority, chess rules proved by tests, an honest clock, rating applied exactly once, no lost moves,
security, CI gates, deploy without losing games, observability, licences. This document checks the code against it.

**Method.** Four read-only audits of the code (rules/clock/protocol; rating/pairing/engine/fair play; data/types/security;
tests/CI/ops/licences), each requirement answered with evidence `file:line`. The most severe findings were then checked
by hand (auto `is_cheater`, `LICENSE` placeholder, no block list in matchmaking, wall-clock arithmetic, no rating
ledger, best-effort DB sync after a move). Line numbers are as of `dev` at #398.

**Status legend:** ✅ meets · 🟡 partial · ❌ missing. Tasks are sprint 35 in `ToDo.md`; product choices the code cannot
make on its own are in `docs/owner-decisions/07-engineering-standard.md`.

## 1. Summary

The core is sound where it matters most for a small live site: moves are validated by python-chess on the server, a
game end is claimed atomically (Redis WATCH/MULTI) and finished under row locks with the rating in the same transaction,
FIDE 6.9 (timeout against insufficient material) is implemented and tested, the engine runs in a bounded pool outside
the event loop, engine help is closed during a live game, sessions use a 15-minute in-memory JWT plus an httpOnly
refresh cookie, coverage gates are 95 % (server) and 96 % (client), there is a production smoke stack with Playwright
and a small load test.

The gaps cluster in five places:

1. **Durability and time.** A move is acknowledged after the Redis transaction; the PostgreSQL copy is a best-effort
   update whose failure is only logged (`src/api/websockets.py:740-747`). Clocks use `time.time()` and are never
   compensated after a server or Redis outage (`src/services/game_state.py`, `_recover_state_from_db`). There is no
   drain mode for deploys.
2. **Integrity in the database.** `(result, termination)` are two free fields with a CHECK on `result` only; codes are
   inconsistent (`agreement` vs `draw_agreement`). There is no rating ledger with `UNIQUE(game_id, user_id)`; "one
   active game per player" lives only in Redis.
3. **Fair play.** `is_cheater` is set automatically from timing and focus-loss signals (which the code itself calls
   forgeable) before a moderator looks (`src/services/anticheat.py:229-237`); no audit log, no compensation for
   victims, no engine-correlation signal.
4. **CI is not enforced.** The E2E job has failed on every merge into `dev` since 28-29.11 while merges continued
   (local CI does not run Playwright; no branch protection). No secret/dependency/SAST scanning, no Dependabot.
5. **Proof of correctness.** No perft, property-based, fuzz, differential or mutation tests; WebSocket messages are
   hand-parsed dicts without schemas or a protocol version.

## 2. Findings by section

### 4-5.5 Rules, clock, game state, realtime protocol

| Requirement | Status | Evidence / gap |
|---|---|---|
| Server validates every move with a proven rules library | ✅ | `game_engine.process_move` checks `move in board.legal_moves` (python-chess) |
| Perft tests (standard and 960) | ❌ | none in `tests/` |
| UCI only on the wire | 🟡 | SAN fallback accepted (`game_engine.py:306-312`) |
| Promotion without a piece is rejected | ✅ | not in `legal_moves`; test `test_game_moves_server.py:88` |
| Repetition from the full history | 🟡 | history rebuilt by replaying the PGN string with a silent fallback to a history-free board (`restore_board`, `game_engine.py:177-211`) |
| Threefold / 50 moves policy; fivefold / 75 auto | 🟡 | threefold and 50 are automatic (product choice, not recorded); 5-fold and 75 end as generic `draw`, untested |
| FIDE 6.9 timeout vs insufficient material | ✅ | `flag_outcome`, test `test_audit_followups_rules.py:49` |
| Explicit `Variant` type | 🟡 | variant inferred from FEN castling letters / PGN header |
| Strict FEN at every client entry | 🟡 | `board_from_start_fen` validates; not every entry traced |
| PGN export: Seven Tag Roster, `%clk`, standard Termination | 🟡 | no `Round`, no `%clk`, internal termination codes |
| Random public game ids | ❌ | sequential `games.id` in `/game/{id}` |
| Integer ms clock | ✅ | ints everywhere |
| Monotonic clock, injected `Clock` | ❌/🟡 | `time.time()` for durations; pure functions take `now_ms`, `process_atomic_move` does not |
| Lag compensation with a quota | ✅ | 300 ms per move, 2 s per game (`game_state.py:84-85`) |
| Flag by timer and lazily | ✅ | `check_timeouts_loop` + check in the move transaction |
| First-move timeout → aborted, unrated | 🟡 | yes, but 30 s hard-coded |
| Clock history per move | 🟡 | time spent stored, remaining clock not (no `%clk`) |
| Restart / outage does not cost time | ❌ | `last_move_at` restored as is; downtime charged to the mover |
| Explicit FSM states | 🟡 | `GameStatus` has no AWAITING_FIRST_MOVES; Redis status is a free string |
| `(result, termination)` as one validated type | ❌ | two free columns, CHECK on result only |
| Move accepted only for `ply == current_ply` | 🟡 | `state_version` optional: missing → check skipped (`websockets.py:765-767`) |
| Draw offer rules | 🟡 | one per position, a move declines; no cooldown, lost on Redis recovery |
| Takeback in human games | ❌ | bots only (product choice) |
| Abandonment / claim | ✅ | 3 min disconnect → win or draw by material |
| Versioned message schemas | ❌ | hand-parsed dicts, unknown actions silently skipped |
| Idempotent duplicate move | 🟡 | duplicate `command_id` ignored without an ack |
| Snapshot on reconnect / on stale move | ✅ | `_send_active_game_snapshot_if_exists`, `version_mismatch` |
| Spectator delay for tournament games | ❌ | not found |
| WS Origin check | ❌ | auth by one-time ticket only |
| Connection cap per account / IP | ❌ | not found |
| Backpressure for slow sockets | ❌ | sequential `await ws.send_text` (`connection_manager.py:293-298`) |
| Heartbeat ping/pong with RTT | ❌ | presence heartbeat only |
| Durable write before ack | ❌ | best-effort DB sync after the Redis commit; Redis AOF (`appendonly yes`, default fsync every second) is the real safety net |
| Transactional outbox | 🟡 | `PENDING_FINISH_KEY` + `reconcile_unfinished_games` every 30 s substitutes for game ends |

### 5.6-5.13 Rating, pairing, tournaments, engine, fair play, puzzles, social

| Requirement | Status | Evidence / gap |
|---|---|---|
| Rating system recorded and configurable | 🟡 | Elo with K 40/20/10 hard-coded in `rating.py` (no decision record) |
| Pools per time control and variant | 🟡 | four time controls; 960 and correspondence unrated |
| Rating in the finishing transaction | ✅ | `finish_game` locks game and users, one commit |
| Ledger `rating_history` with `UNIQUE(game_id, user_id)` | ❌ | deltas on `games`; the guard is the status field |
| No rating for aborted / casual / bot games | ✅ | `game_state.py:841`, `_finalize_abort_in_db` |
| Victim compensation, sandbagging / boosting detection | ❌ | not found |
| Pools by (variant, time control, rated) | ✅ | queue key (base, inc, rated) |
| Rating window widening with wait time; avoid repeat pairing | ❌ | fixed window |
| Block list respected in matchmaking | ❌ | enforced in correspondence/clubs/simuls only |
| One active game per player, atomically | 🟡 | Redis `SET NX` reservation; no DB constraint |
| Double accept → one game | ✅ | first `DELETE` wins; tested on real Redis |
| Colour from an injected RNG | 🟡 | module-level `random.random()` |
| Swiss by FIDE Dutch or verified against it | ❌ | own backtracking pairer, repeats allowed as a fallback |
| Tie-breaks pure and tested | 🟡 | Buchholz/SB pure with tests; reference tournaments not verified |
| Idempotent round generation | 🟡 | row lock; no unique key on arena games per round |
| Engine in a bounded pool, hung process replaced | ✅ | `engine_pool.py` |
| Eval cache key includes engine version; mate typed | 🟡 | key `engine:eval:{depth}:{fen}`; mate also mapped to 10000 cp |
| No engine help in a live game | 🟡 | guard fails open on Redis/DB errors; correspondence/simul not covered |
| Fair-play signals aggregated, human review before sanction | ❌ | timing + focus only; `is_cheater` set automatically before review |
| Moderator audit log, appeal | 🟡 | appeal by another moderator exists; decisions only on the report row |
| Puzzle solution hidden, alternative mates | ✅ | `puzzles.py`; any mate accepted |
| Correspondence deadlines restart-safe | ✅ | DB deadline + Celery beat; no vacation or reminders |
| Kid mode, chat filter, block, report | ✅ | `kid_mode.py`, `civility.py`, guardian consent under 16 |
| Nickname Unicode spoofing protection | ❌ | lexicon only; no NFKC / confusables / mixed scripts |

### 6-8 Data, code standards, security

| Requirement | Status | Evidence / gap |
|---|---|---|
| DB constraints duplicate invariants | 🟡 | ~25 CHECKs via `one_of()`; none on `termination`, `turn`, white ≠ black, non-negative times |
| Source of truth = start + moves | 🟡 | PGN text + `initial_fen` in the DB, Redis during play |
| Keyset pagination on big tables | 🟡 | feed/messages yes; archive, library, profile games use OFFSET |
| No implicit lazy loading | 🟡 | no `lazy="raise"` default |
| Expand-and-contract migrations | 🟡 | CI tests upgrade/downgrade; policy not written down |
| Backups, RPO/RTO, restore drills | 🟡 | daily `pg_dump` + weekly verified restore; no WAL/PITR, off-site optional, no RPO/RTO |
| Deletion, anonymisation, export | ✅ | 10-day grace then anonymisation; export misses DMs, posts, reports |
| `mypy --strict` | 🟡 | `check_untyped_defs` only, `ignore_missing_imports = true` |
| Value objects / enums for results and terminations | ❌ | plain `int` ids, string tuples |
| Pydantic `extra="forbid"` at boundaries | ❌ | not used; WS messages hand-parsed |
| No swallowed exceptions | 🟡 | ~4 silent `pass` (`analysis_service.py:205, 463`, `connection_manager.py:249`, `engine_pool.py:125`) |
| No blocking calls, no orphan tasks | ✅ | engine via `to_thread`; task references kept |
| Dependencies pinned, automated updates | 🟡 | `uv.lock` + `--frozen`; no Dependabot/Renovate |
| Password hashing | ✅ | Argon2id (argon2-cffi); old bcrypt hashes move to it at login (35.13) |
| 2FA for moderators | ❌ | `is_moderator` is a plain flag |
| Rate limiting | ✅/🟡 | broad coverage; fails open when Redis is down |
| CSP, HSTS, CORS | ✅ | strict CSP; HSTS 30 days without preload |
| Secret scanning, pip-audit, npm audit, SAST in CI | ❌ | not in `ci.yml` |
| Least-privilege DB roles | ❌ | one role for app and migrations |
| Logs without PII | ✅ | JSON logs with request/game ids; IP retention not documented |

### 9-13 Tests, CI/CD, observability, process, licences

| Requirement | Status | Evidence / gap |
|---|---|---|
| Perft, differential, property-based, fuzz, mutation | ❌ | none |
| Fake clock / seeded RNG | 🟡 | monkeypatch and ad-hoc seeds |
| Golden games | 🟡 | mate, threefold, 960 castling; no 50/75, 5-fold, en passant pin table |
| Concurrency tests | 🟡 | finish races, flag vs move, double accept, double round; not: two moves on one ply, move vs resign, draw accept vs move |
| Integration tests on real PG/Redis | ✅ | `tests/integration`, run in CI |
| CI gates enforced on merge | ❌ | no branch protection; local-CI waiver skips Playwright; E2E red since 28-29.11 |
| `ruff format --check` | ❌ | formatting deliberately not enforced |
| Base images pinned by digest | 🟡 | tags only |
| Staging, versioned images | ❌ | images built locally as `latest` |
| Drain mode, downtime compensation, feature flags | ❌ | not found |
| Graceful shutdown | 🟡 | lifespan closes pools; no stop grace period |
| `/health/live` and `/health/ready` | 🟡 | one `/health` (PG + Redis) |
| Structured logs, Sentry | ✅ | `logging_setup.py`, `observability.py` |
| Metrics: loop lag, active games, rejected moves by reason, rating errors | 🟡 | move latency, WS, engine, DB pool exist; those four do not |
| Tracing, SLOs, runbooks | ❌/🟡 | no OpenTelemetry; 9 alert rules without runbooks or SLO burn rates |
| ADRs, post-mortems, tech-debt register | ❌ | decisions live in `docs/owner-decisions` and `ToDo.md` |
| Conventional Commits | ✅ | `WORKFLOW.md` |
| Project licence | ❌ | `LICENSE` still has the `{{COPYRIGHT_HOLDER}}` placeholder |
| Stockfish / python-chess (GPL-3.0) | 🟡 | separate process, not shipped to browsers; a distributed image would carry GPL duties |
| Piece sets under GPL/AGPL served to browsers | 🟡 | listed in `ATTRIBUTION.md`; needs a legal decision or CC0 replacements |

## 3. Recommendations in priority order

**P0: a wrong result, a lost move, unfair time or rating, a false ban, an open door**

1. Write every accepted move to PostgreSQL before the ack (or make the Redis AOF `appendfsync always` plus a
   recovery test), and fail the move, not just log, when the durable write fails.
2. Compensate clocks for server/Redis downtime on recovery; use a monotonic clock through an injected `Clock`.
3. Make `(result, termination)` one enum-backed value with a DB CHECK of the matrix; unify the codes; give 5-fold
   and 75-move their own terminations; keep the move list as UCI for repetition instead of replaying SAN.
4. Rating ledger `rating_history` with `UNIQUE(game_id, user_id)`, written in the finishing transaction; compensation
   entries for cheaters' victims.
5. Fair play: no automatic `is_cheater` before a moderator's decision (keep the automatic report); moderator audit log.
6. One active game per player enforced in the database.
7. Enforce CI: branch protection with required checks on `dev` and `master`; drop the local-CI waiver for merges;
   add gitleaks, pip-audit, npm audit, CodeQL and Dependabot.
8. WebSocket: Origin allowlist at the handshake, connection cap per account and IP, per-connection send timeout or
   queue, ping/pong with RTT.

**P1: proof and operations**

9. Protocol: Pydantic discriminated union with `extra="forbid"`, protocol version, mandatory ply, UCI only, idempotent
   ack for duplicates.
10. Deploy without losing games: drain mode with a UI warning, graceful shutdown, `/health/live` + `/health/ready`,
    simple feature flags.
11. Backups: documented RPO/RTO, mandatory off-site copy, WAL/PITR or managed PostgreSQL, restore drills.
12. Tests: perft (standard + 960), Hypothesis properties (FEN/PGN round-trips, clock, rating), golden game table,
    the three missing races, fuzzing of FEN/PGN/WS parsers.
13. Security: 2FA for moderators, separate DB roles, argon2id instead of passlib, login rate limit that does not fail
    open (nginx `limit_req`), NFKC + confusables for nicknames.
14. Matchmaking: block list, widening window, injected colour RNG; random public game ids.
15. Licences: fill in `LICENSE`, decide on copyleft piece sets, verify puzzle-database attribution.

**P2: hygiene**

16. Types: staged `mypy --strict`, enums and `NewType`s for ids/ms/ply, `lazy="raise"`, keyset pagination.
17. Observability: loop lag, active games, rejected moves by reason, rating errors; runbook links; tracing later.
18. Process: `docs/adr/` for decisions (the owner-decisions papers stay for the owner), post-mortem template,
    tech-debt register.
19. Engine: engine version in the eval cache key, typed mate score, engine guard fails closed.
20. Tournaments: Swiss checked against a FIDE Dutch reference or recorded as a deliberate simplification; unique key per
    round; PGN export with `Round`, `%clk` and standard Termination; correspondence vacation and reminders.

Over-engineering the standard warns against (Kubernetes, Kafka, microservices) is absent, which matches its section 3.
