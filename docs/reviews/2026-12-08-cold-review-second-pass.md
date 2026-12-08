# Regence: second cold pass over the whole project (08.12.2026, evening)

The owner asked (08.12.2026, evening) for another full cold analysis: how the plan is being executed, where the bottlenecks
are and which defects exist. This pass builds on the morning review
([`2026-12-08-full-cold-review.md`](2026-12-08-full-cold-review.md)) and does not repeat it: it covers the code merged after
it, the areas it read least, and it runs every check the morning review did not run (the full test suites and the build).
The findings are sprint 45 of `ToDo.md`.

## Contents
1. [How the pass was made](#1-how-the-pass-was-made)
2. [Verdict](#2-verdict)
3. [Execution of the plan](#3-execution-of-the-plan)
4. [Checks run](#4-checks-run)
5. [New findings, ranked](#5-new-findings-ranked)
6. [Bottlenecks](#6-bottlenecks)
7. [Process and documentation](#7-process-and-documentation)
8. [Recommended order of work](#8-recommended-order-of-work)
9. [Limits of this pass](#9-limits-of-this-pass)

## 1. How the pass was made

- `origin/dev` at `275aa4f8` (52 commits after the morning review: release 0.8.0, 43.1, 44.1 step 1, 44.4, 44.5 step 1), read
  in a separate worktree.
- **Six independent read-only reviewers**, one per area, each starting cold and given the list of known defects (the morning
  review's section 5, every open task of `ToDo.md`, the tech-debt register) so as not to report them again:
  1. the code merged after the morning review;
  2. competition outside the live game (correspondence, simuls, ladder, conferences, teams, tournaments, challenges);
  3. communication, privacy and the account lifecycle;
  4. background work, the engine and heavy content paths;
  5. the client outside the live-game socket;
  6. data, queries and operations.
- **The lead re-checked the claims that matter** in the code. Status column: **V** - the lead read the code and confirmed it;
  **R** - reported by an area reviewer with a file, a line and a scenario, not re-checked by the lead (each still needs a
  failing test before it is fixed; a lead that does not reproduce is closed with that note).
- Mechanical checks by the lead: plan counts (`project_status.py`), commit mix, guard coverage (routers without a limiter,
  unbounded `limit` parameters, Russian-only letters in every tracked file), CI state of the open pull requests.
- Reviewers are models of the same family as the authors; the morning review's note on shared blind spots applies.

## 2. Verdict

The architecture holds and the live-game core is in good shape: no new defect was found inside it. Lint and types are clean,
3,569 server tests and 231 client test files pass. The weak spots are elsewhere:

1. **One-time actions without atomicity outside the core** - correspondence accept, simul start, the ladder forfeit, the
   timed drill run, moderation `resolve`. The same class as R-04, in places nobody enumerated.
2. **Privacy enforced channel by channel** - attachment cards, blocks and the data export go around the kid and block rules.
3. **The engine's error policy** - a busy pool silently weakens bots or answers 500.
4. **No fresh proof of performance** - the last load measurement is from 11.11.

**Ready for launch?** No. Gates G-1, G-2, G-7, G-8 and G-9 are red (section 3).

## 3. Execution of the plan

| Measure | Value |
|---|---|
| Tasks | 387: 300 done (77.5%), 87 open |
| Open by severity | 1 P0 (42.23, matrix tests), 27 P1, 31 P2 |
| Sprint 42 (external review 07.12) | 6/23 |
| Sprint 43 (morning review 08.12) | 1/17 (43.1: branch protection is back and checked nightly) |
| Sprint 44 (owner feature requests 08.12) | 1/5 |
| Sprint 40 (launch gate) | 5/10 |
| Pace | 262 pull requests merged in 7 days; since 20.11: 169 `fix`, 150 `feat`, 114 `docs`, 59 `test` commits |

Launch gate (`docs/STANDARD.md`, "Launch readiness gate"):
- **G-1 red** - 27 P1 and one P0 open.
- **G-2 red** - the streak was reset on 07.12 and 08.12 (both found P0s), and the daily cold audit of 08.12 did not run (the
  last one opened on 07.12 at 16:29 UTC).
- **G-7, G-9 open** - tasks 40.6 and 40.8.
- **G-8 open** - the only load measurement is from 11.11 (p99 390-668 ms against the 50 ms target); spectator fan-out,
  presence and a socket in every tab were added since, and nothing was measured again.

Trend: defects arrive faster than they close - 23 tasks from 07.12, 17 from the morning of 08.12, 16 P1 from this pass. The
first step of 44.1 (a socket on every page) brought three interaction defects in one day (A-1 - A-3): new features during
the freeze carry a measurable cost.

## 4. Checks run

| Check | Result |
|---|---|
| `ruff`, `mypy`, `oxlint` | clean |
| `pytest` | 3,569 passed, **2 failed**, 58 skipped (15 min) |
| `vitest` | 231/231 files passed |
| `npm run build` | built, with Vite's warning about chunks over 500 kB |

The two failures:
- `test_stockfish_binary_exists_and_works` - environment only: a fresh worktree has no `bin/stockfish.exe` (a known trap).
- `test_email_links.py::test_mail_goes_to_the_log_without_smtp` - **a real defect of the test set (T-1 below)**:
  `tests/conftest.py` neutralises `SENTRY_DSN`, `SECRET_KEY` and `AC_THRESHOLDS` from the developer's `.env`, but not
  `SMTP_HOST`. With a filled `.env` the suite takes the real mail path (queue or direct SMTP) instead of the log. CI has no
  SMTP, so it stays green there.

Bundle (gzip): the largest `index-*.js` is 345 kB, then 199 kB and 158 kB; the Ukrainian catalog `uk-*.js` is 125 kB; the
charting library (`generateCategoricalChart`, recharts) is 100 kB; all JavaScript together is about 1.3 MB in 165 chunks.
The main chunk is 1.08 MB minified - noticeable on a first visit from a phone.

## 5. New findings, ranked

Severity: **P1** - a real defect in a plausible scenario (privacy, wrong result, lost input); **P2** - minor or robustness;
**PERF**; **DOC** - a document or comment that says something false. Known items (the morning review, open tasks, the
tech-debt register) are not repeated; where a finding extends a known item, it says so.

### 5.1 P1

| ID | Finding and failure scenario | Where | Status |
|---|---|---|---|
| C-1 | **Attachment cards reveal the players of any game, children included.** `kind=game` takes a numeric id with no kid-mode, participation or live-game check and snapshots both usernames, the result and "in progress"; `kind=tournament` gives the owner. Walking ids through a public feed post goes around 44.4/44.5 and the random `public_id` (open PRs #686 and #697 do not touch this channel). | `src/services/attachments.py:72-123` | V |
| B-1 | **A correspondence challenge accepted twice gives two games.** `accept` reads the challenge with `db.get` (no row lock) and deletes it after adding the game; a double click or two acceptors of an open challenge both pass. | `src/services/correspondence.py:154-172` | V |
| B-2 | **Simuls without row locks.** A double click on Start creates every board twice (the host's score doubles); `join` racing Start leaves an entry with no board; parallel `join` exceeds `max_boards`; parallel `create` gives a host two open simuls. | `src/services/simuls.py:171-186` (start V), `128-146`, `59-67` (R) | V / R |
| B-3 | **The Conference Cup and conference matches count cheaters' points.** `arena_table` drops `User.is_cheater` (41.5); `cup()` and `matches()` do not join `User`, so the season table rewards a flagged player and disagrees with the arena page. | `src/services/conferences.py:201-250` | V |
| D-1 | **A bot plays a 2-ply material-only move when the pool is busy, silently.** `except Exception` around `acquire()` swallows `EngineBusyError`; `_candidate_scores` falls back to `fallback_scores`. `/bots/move` never answers 503, the calibrated strength is bypassed, tournament simulation and self-play tuning play badly, and `self.retry` on busy in the tasks is dead code. | `src/services/bots/base.py:247`, `427-428`; `tournament_simulation.py:128-131`, `186`; `src/worker/tasks.py:187`, `298` | V |
| D-4 | **`/bots/draw-offer` answers 500 when the pool is busy.** `move_check.evaluate_cached` catches only `EngineUnavailableError`; `EngineBusyError` is not its subclass and no handler maps it. Its docstring says "pool busy - None" (stale). | `src/services/move_check.py:118-136`; `src/api/bots.py:652-655` | V |
| D-5 | **Depth-only engine searches have no time cap.** python-chess applies its timeout only when `limit.time` is set (`SimpleEngine._timeout_for`); `Limit(depth=14)` in personal puzzles and `Limit(depth=18)` in the tablebase fallback (reachable anonymously when the online tablebase is slow) can hold a pool slot indefinitely. | `src/services/personal_puzzles.py:79`; `tablebase.py:90` | V (mechanism) |
| A-1 | **The "show my online status" switch fails silently.** `saveProfileSettings` returns `null` on 4xx/5xx and never throws; the toggle sets its state first and only `.catch`es network errors. On 429/500 the player sees "off" while everyone still sees the dot. | `frontend/src/services/profileSettings.ts:27-36`; `Settings.tsx:310-314` | V |
| E-2 | **A new release reloads the page wherever no live board game runs.** Timed puzzle runs, exams, a half-typed message, a bot-game result screen are lost - every 10 minutes and on returning to the tab. | `frontend/src/services/releaseCheck.ts:68-78` | V |
| A-2 | **A socket in every tab changes disconnect semantics.** Since 44.1 `App.tsx` connects on every page; `connection_manager.disconnect` does nothing while any socket of the player is open. A player who closes the board but keeps a leaderboard tab gives the opponent no "opponent left" and keeps the lobby queue entry. | `frontend/src/App.tsx:299-302`; `src/services/connection_manager.py:308-346` | V (mechanism) / R (effect) |
| D-2 | **DB connections held across engine work.** `get_bot_move` opens a new read after the guard's `end_reads` (`optional_user_id`) and keeps it through the engine thread; `analyze_full_game` keeps its transaction for the whole review. About 30 concurrent bot moves or reviews exhaust the 10+20 pool; logins then wait up to 30 s. | `src/api/bots.py:708`; `src/services/analysis_service.py:458-478`; `game_import` analysis | R |
| D-3 | **Imported PGN has no ply cap and is parsed on the event loop.** 500,000 characters is about 100k plies of legal shuffling; parsing, `_moves_digest` and `_clean_pgn` run inside `async def`; a later analysis holds an engine for about 100 minutes. | `src/services/game_import.py:383-387` | R |
| D-6 | **Parallel answers inflate a timed drill run** (R-04's class in another file): read run, compare `current`, increment `solved`, save - not atomic. | `src/services/generated_drills.py:226` | R |
| B-4 | **Two `/ladder/start` calls apply the forfeit twice.** The forfeit is committed before the Redis session is replaced; a Redis failure in between forfeits again on the next start. | `src/api/ladder.py:96-106`; `src/api/bots.py:1033-1034` | R |
| E-1 | **A late puzzle answer is applied to the next puzzle.** "Next" stays enabled while a move, a give-up or a hint is in flight; the late handler sets the result, the solution and replay timers on the new puzzle. Same pattern in `GeneratedDrills.play` and overlapping `load()` calls. | `frontend/src/components/puzzles/PuzzlesPage.tsx:340-379`, `486`; `GeneratedDrills.tsx:155-188` | R |
| C-2 | **The `feedback` table (free text, page path) is neither erased nor exported.** `user_id` is `SET NULL`, which never fires because the user row is kept anonymised; the coverage test compares only erased with exported tables, so a personal table in neither list passes. | `src/models/beta.py:47-60`; `src/services/account.py:310` | R |

### 5.2 P2 by area

**After 44.1 / 44.4 (new code):**
- A-3 - the 8-per-player and 40-per-IP socket caps now count idle tabs: the ninth tab (the board) gets 1013; a school behind
  one NAT loses live play (`src/core/config.py:289-290`, `src/api/websockets.py:1134`). R
- A-4 - `presence_of` keeps the request's DB transaction open during its Redis round trips; polled every 30 s by every tab
  (`src/api/social.py`, `src/services/presence.py`). R
- A-5 - the presence heartbeat (known P2-11) now scales with every open tab, not only boards. R
- A-6 - `spectate_unavailable` freezes the spectator's board with an error text; the docstring of `kid_watchers.py` says the
  spectator "stops waiting" (`useGameSocket.ts:628-668`). R
- A-7 - spectate checks `hidden_kids`, releases the DB, then adds the spectator: a child turning kid mode on in between
  keeps a stranger for the whole game. R
- A-9 (DOC) - the setting hint "Off - nobody sees it" over-promises: a hidden player still shows as playing in
  `/profile/games/live` and arena tables. R
- A-11 - `presence.ts` keeps a stale "online" after a failed poll with no mark. R
- A-12 - `check_branch_protection.py` turns an API error into a traceback that looks like "unprotected", and reads rulesets
  only (classic protection and bypass actors are invisible). R
- A-13 - `social.online` / `social.offline` keys and the relation `online` field look unused since `PresenceDot`. R

**Blocks (one rule per channel):** a blocked user can still follow the blocker, see their status and live-game link, and
spectate; `comment_closed` appears only when blocked and so reveals the block (A-8, C-7: `src/api/social.py:55-108`,
`presence_rules.py`, `feed.py:208-243`). R

**Account erasure leaves rows:** open correspondence challenges and simuls (still listed and joinable), `ladder_beaten`,
`moderation_actions.note`, `library_annotations.author_id`; teams keep the anonymised owner and their name forever; an
account with active correspondence games can be deleted (`_ensure_not_in_game` reads `games` only - partly 42.11) (B-5,
B-9, C-6, F-10: `src/services/account.py:307-340`). R

**Privacy:**
- C-4 (V) - the data export returns messages the filter held back to their recipient (`GENERIC_SECTIONS["direct_messages"]`
  selects sender or recipient with no `held` rule; every other read hides them: `direct_messages._seen_by`).
- C-3 - accounts with an unusable password (Google sign-ups, every under-16 Google sign-up without an e-mail) cannot delete
  themselves, change kid mode or set up 2FA; there is no reset path without an e-mail (`src/api/account.py:170-209`).
- C-8 - `409 email_taken` on adding an e-mail is an oracle for "this address has an account" (the reset timing is the known
  P2-23).
- C-9 - push subscriptions survive logout, "log out everywhere" and a deletion request; on a shared browser the previous
  player's pushes keep arriving.
- C-12 - the export needs no password (deletion does): a stolen access token takes e-mail, all messages and history.
- C-10 - hourly message quotas apply only to restricted players; the moderation queue has no limit.
- C-5 - moderation `resolve` is check-then-write without a lock: two moderators double the audit rows, notifications and
  sanctions (`src/services/moderation.py:322-326`).

**Competition:**
- B-6 - a simul board has no deadline and a running simul cannot be cancelled: one vanished player keeps the host blocked.
- B-7 - the first start of a tournament game is check-then-write; two devices both play and one result is lost
  (`tournaments.py` `start_player_game`).
- B-8 - after a withdrawal the tournament's bot games keep being re-queued; `time_machine.start` has no cap on concurrent
  tournaments, so one user can keep the single-concurrency simulation queue busy.
- B-10 - team create/join/leave race into an unhandled `IntegrityError` (500) (`league.py:101-127`).
- B-11 - `remind_due` / `expire_overdue` process 200 games in one transaction: one bad game stops all later expiries every
  10 minutes (`correspondence.py:451-518`).
- B-12 - vacation is counted per calendar year: 14 days from 25.12 plus 14 from 09.01 freeze 28 days in a row.
- B-13 - the time-machine history counts withdrawn-then-finished tournaments in "played" and the best place.
- B-14 - `matches` uses an inclusive season end, `cup` an exclusive one.
- B-15 - no per-target limit on correspondence challenges; `overview` returns `incoming` unbounded with two queries per row.

**Engine and content:**
- D-7 - a Stockfish process leaks when `_configure` fails after `popen_uci` (`engine_pool.py:135-144`).
- D-8 - the tablebase cache key holds the full FEN including the fullmove number: low hit rate, a 30-day key per variant.
- D-9 - the coach and mentor (SEE, legal-move loops) and `analyze_position` (up to 1000 SAN moves) run on the event loop.
- D-10 - en passant is valued 0 in the mentor's trapped-piece test and skipped by `drill_generator._capture_moves`.
- D-12 - when repetition avoidance drops the reference move, the bot's window becomes full strength for that move.
- D-14 - `POST /analysis/game/{id}` with `force` is open to anyone: a guest can recompute any finished game's review.
- D-15 - `extract_for_game` logs an `IntegrityError` without a rollback, so the next step runs on a failed session.

**Client:**
- E-3 (V) - `public/sw.js` has a hand-edited `VERSION = 'v1'` and serves everything under `/assets/` cache-first; images in
  `public/assets/` (pieces, textures, patterns) are not hashed, so a replaced image never reaches returning visitors.
- E-4 (V) - `getSavedBoardThemeKey` / `getSavedPieceSetKey` call `localStorage` without try/catch inside a `useState`
  initialiser: with site data blocked the board, puzzles and settings crash to the error boundary
  (`frontend/src/config/boardAppearance.ts:568-583`).
- E-5 - one failed poll becomes a permanent dead end on the tournament page, the tournament game bar and the training panel.
- E-6 - the puzzle promotion chooser cannot be cancelled and survives a change of puzzle (its click sends the old move).
- E-7 - a late coach hint paints arrows for the previous position.
- E-8 - `isBotThinking` stays true after pause, take-back or resign during the bot's turn; buttons stay disabled.
- E-9 - Chess960 (bot and PvP) always promotes to a queen; no underpromotion.
- E-10 - the shared `Modal` has no initial focus, focus trap or focus restore.
- E-11 - timed-run countdowns decrement per interval tick, so a locked phone freezes them.
- E-12 - `GameViewer` applies a slow report of game A to game B; player search shows a stale list.
- E-13 - piece images use `alt="wp"` (raw codes, not catalog text).
- E-14 (DOC) - the header of `Chess960LiveGame.tsx` is corrupted; `useBotGame.ts` has stacked doc comments.
- E-15 - a Chess960 premove rejected by the server disappears without feedback.

**Data and operations:**
- F-1 - a failed position indexing is logged and never retried (`src/worker/tasks.py:72-76`); the opening explorer
  undercounts silently. (The deadlock the reviewer suspected needs a position cycle in the first 30 plies; the transaction is
  short - V.)
- F-6 / C-11 (DOC) - no retention for `notifications`, `direct_messages`, `email_tokens`, `puzzle_attempts`, `feedback`,
  `patreon_events`, `bot_tuning_log`; `docs/STANDARD.md` requires a written policy per data kind and marks row 14 "done".
- F-7 - unread counters filter `read_at IS NULL` without a partial index; polled every 15-30 s.
- F-8 - the offsite backup copy is never pruned; `verify_latest` logs counts without asserting a non-empty database.
- F-9 - `scripts/dev/merge_queue.sh` can merge on a subset of required checks and hides `gh pr merge` errors (no `set -e`).
- F-11 - the production config check covers only `SECRET_KEY` (`PUBLIC_BASE_URL=http://localhost:5173` passes); about 70
  settings are missing from `.env.example`.
- F-12 (V) - nginx has no gzip (Cloudflare compresses for visitors, the origin link does not), and `proxy_read_timeout 1h`
  applies to every `/api/` request, not only the WebSocket.
- F-13 - `migrate` chains `import_puzzles`: a failing import blocks the whole deploy.
- F-14 - small Redis keys without TTL (`arena:{id}:waiting`, the defence-drill recent list); `incr` then `expire` is not
  atomic in `fair_play.py:106`.
- F-15 - beat has no catch-up: a nightly task missed while beat is down is skipped silently.

**Tests and policy:**
- T-1 (V) - `tests/conftest.py` does not neutralise `SMTP_HOST` (section 4).
- L-1 (V) - 17 public SVG files carry Russian comments (`frontend/public/assets/patterns/*.svg`, `textures/*.svg`,
  `golden_knight.svg`); `tests/test_language_policy.py` does not scan `.svg` (`TEXT_SUFFIXES`).

## 6. Bottlenecks

In the order they are likely to bite:

1. **The engine.** A bot move costs up to about 0.75 s of engine time (MultiPV, reference move, score), so 4 engine
   processes sustain about 2-3 bot moves per second; after that requests wait up to 10 s and then degrade silently (D-1). A
   game review holds one engine for 5-8 s. The API and the analysis worker share the same two cores.
2. **The database pool.** 10+20 connections per process, held across engine work (D-2) and Redis calls (A-4), against
   `max_connections` 100 (R-08). The cascade starts at sign-in.
3. **Redis.** One instance with `appendfsync always` carries game state, the broker, rate limits and presence: every
   acknowledged write waits for fsync on the move's hot path.
4. **The event loop.** A full replay of the game on every move (39.47), the coach (D-9), PGN import (D-3), and the
   correspondence overview that replays every game (about 70 replays per request) to learn whose turn it is, though `fen`
   already says so.
5. **Polling with Python-side aggregation.** `/arenas/{id}` (R-13); `/tournaments/{id}` every 3 s reading players and games
   twice; `/conferences` loading every scoring row of the season; `league.season_points` with an `IN` list that fails hard
   at about 16k members (asyncpg's bind-parameter limit); public game lists loading `analysis_json` and `pgn` (F-2); the
   game of the day counting the whole archive (F-3); `LIKE '%x%'` searches no index can serve.
6. **A socket in every tab** multiplies the presence heartbeat's serial Redis calls (P2-11, A-5).
7. **The client.** In time trouble the board re-renders ten times a second with an unmemoised history replay; `AuxBoard`
   builds a new `Chess` on every pointer move; the Chess960 page re-renders every 250 ms; 1.3 MB of JavaScript (gzip).

## 7. Process and documentation

- **Duplicates in the backlog with different severities:** 43.3 = 39.41 (abort leaves Redis state), 43.11 = 39.42 (parallel
  recovery), part of 43.13 = 39.47 (replay per move) - P1 in sprint 43, P2 in sprint 39.
- **Stale notes:** the "Залишилось" line of 24.3 says the calibration logs are in Russian - they contain no Cyrillic; the
  coverage note in `pyproject.toml` (known D-10).
- **Bot calibration** is from 16.11: 13 of 44 bots are outside ±100 of their declared strength, the worst by 317.
- **The daily cold audit of 08.12** did not run.

## 8. Recommended order of work

Sprint 45 of `ToDo.md`:
1. **At once** (privacy and wrong results, each a small change): C-1, A-1, B-3, T-1, L-1.
2. **Atomic consumption** - B-1, B-2, B-4, D-6, C-5 - each with a two-parallel-calls test on real PostgreSQL and Redis.
3. **The engine's error policy** - D-1, D-4, D-5, D-7: busy is a 503 or a retry, never a silently weaker move; every engine
   `Limit` carries a time.
4. **Lost input on the client** - E-2, E-1 (one shared stale-response guard), then E-12 and E-7.
5. **Resources** - D-2, D-3, A-2/A-3.
6. **Erasure and retention** - C-2 with a guard (every table with a user reference is erased, exported or listed as kept on
   purpose), the erasure gaps, then retention jobs.
7. **A fresh load measurement for G-8** before any new feature; then the P2 groups.

## 9. Limits of this pass

- No load or soak test, nothing run against production; the server's real configuration was not read.
- **R** items were read in the code by an area reviewer, not re-checked by the lead.
- The full suite ran on a host whose `.env` holds SMTP settings; because of T-1 the mail test took the real mail path once,
  to `a@example.com`.
