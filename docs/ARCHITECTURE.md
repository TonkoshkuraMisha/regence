<!-- --- FILE: docs/ARCHITECTURE.md --- -->

# How regence works: what runs, how, and where the data comes from

A guide for the project owner and for developers: for each section of the site, what it does, which files implement it,
where its data comes from and which test checks it. The detailed rules of each section are written at the top of its
module (the docstring); this document is the map that leads to them. State as of 17.11.2026 (sprint 33).

Related documents: launch — `WORKFLOW.md` (section 4), deployment — `DEPLOY.md`, working with branches — `WORKFLOW.md`, plan and
task history — `ToDo.md`, licences and sources — `ATTRIBUTION.md`, short rules for the AI assistant — `CLAUDE.md`.

## 1. What the system consists of

| Part | What it is | Where the code is |
|---|---|---|
| Client | Single-page application: React 19, TypeScript, Vite, Tailwind | `frontend/src/` |
| API | FastAPI: HTTP endpoints and one WebSocket for games, the lobby and notifications | `src/api/`, `src/main.py` |
| Services | Rules and calculations that do not depend on HTTP | `src/services/` |
| Database | PostgreSQL 16 via SQLAlchemy 2.0 (async), Alembic migrations; roles: owner (migrations), application (rows only), read-only (`src/db/roles.py`, `scripts/db_roles.py`, task 35.13) | `src/models/`, `migrations/versions/` |
| Redis | State of games in progress, the lobby, presence, rate limits, the evaluation cache, the Celery broker | keys — in §3 |
| Background tasks | Celery: the `analysis` queue (game review, position index, reminders), `simulation` (bot games) and `notify` (letters and Web Push, task 39.22) | `src/worker/` |
| Engine | Stockfish, only through the process pool | `src/services/engine_pool.py` |

In production these are the ten services of `docker-compose.prod.yml`: `web` (nginx with the client's static files and
a proxy to the API), `api`, `worker`, `worker-simulation`, `worker-notify` (letters and Web Push), `beat` (the Celery schedule), `migrate`, `db`, `redis` and
`backup` (daily snapshots and base backups; `db` archives its WAL, so the database can be restored to any minute;
a monthly restore drill — task 35.11). Details — `DEPLOY.md`.

## 2. How a request is handled

1. The client calls an endpoint (`frontend/src/services/*.ts` — one file per section) or sends an action over the
   WebSocket (`frontend/src/services/gameSocket.ts`). Components do not touch the network themselves: all services call
   the shared `services/http.ts` — `apiRequest` (JSON response) or `apiFetch` (the whole response: PGN text, headers),
   `apiUrl` — the address for links. It adds the sign-in token and Content-Type, and turns a failure into a `UiError`
   with text chosen by the server's code (`services/apiErrors.ts`); if the network is unavailable — "no connection".
   A caught failure is never silent (task 36.8, `services/failures.ts`): what the player asked for ends in
   `showFailure` — a short notice at the bottom of the screen (`components/ui/FailureToasts.tsx`) — and an optional
   extra (a badge, a card, a poll) in `quietFailure(context)`, which logs it; `src/__tests__/noSilentCatch.test.ts`
   fails on a catch handler that does neither.
   The game hooks (`useBotGame`, `useGameSocket`, `useCoachMode`) and `App.tsx` call `apiResponse`: the same token and
   request number, but the status is read by the caller (401 — refresh the session, 5xx — retry the bot move). The only
   other `fetch` is in `services/authToken.ts` (the refresh and logout requests carry the cookie, and `http.ts` reads the
   token from that module).
2. The route in `src/api/<section>.py` checks the input (`src/api/deps.py`; a record's number in a path is
   `src/api/route_params.RowId`, a number in a request body `BodyInt` / `BodyCount`, all within PostgreSQL's INTEGER, and
   `tests/test_route_int_bounds.py` fails on an integer path or query parameter or request-body field without an upper
   bound, tasks 39.93 and 39.95), the request rate limit
   (`src/api/rate_limit.py`; every route has one - a section's default `section_limit` sits on its router, and
   `tests/test_route_limits.py` fails on a route without a limit or a named reason, task 43.12; a guest is counted by
   `limit_address` - an IPv6 address by its /64 network, task 39.215) and, if the endpoint returns an evaluation or an engine move, the fair play rule
   (`src/api/fair_play.py`).
3. The route calls a service from `src/services/`; the service reads and writes the database through the models in
   `src/models/`. Every connection runs under the session limits of `src/db/session.server_settings` (task 43.6: a
   statement 60 s, a lock wait 10 s, an idle transaction 5 min; the workers 15 min, the one-off jobs none); a refusal by
   them is `db_busy` (503, a WebSocket refusal), not a 500. One random row of a filtered query (a puzzle, a defence
   drill) is `src/db/sampling.pick_random`, not `ORDER BY random()` over every matching row (task 43.14), and it is even
   whatever the import order (task 39.70): up to `EXACT_PICK_LIMIT` matches one of their distinct ids, above it the
   first hit among `PIVOT_CANDIDATES` random ids inside the matches' own id range.
4. The response is data and **codes**, not texts. A failure is a code from the registry `src/core/errors.py` with
   parameters; the client assembles the text in the player's language from the catalogs
   `frontend/src/i18n/messages/{en,uk}.ts`.

The list of all routes is assembled by `src/main.py` (`create_app`); in development they are visible at `/docs`.

**WebSocket** (`src/api/websockets.py`, address `/api/v1/ws/matchmaking`). Sign-in is by a one-time ticket
(`POST /auth/ws-ticket`), not by a token in the address. Every client message is an action (`join_queue`, `make_move`,
`resign`, `offer_draw`, `berserk`, `chat_message` and others) checked first against its schema (`src/api/ws_protocol.py`:
no unknown fields, strict types, limits; an unknown action gets `unknown_action`, a malformed one `invalid_message`). The
protocol has a version (`v` in every message, `protocol_version` in `connected`; version 2 requires the half-move number
`ply` of a move; a message without `v` is an old tab, still served). Each action has its own handler function in `ACTION_HANDLERS`,
a rate limit by group (`WS_RATE_LIMITS`, counted in each API process's memory, so a player's tabs in different processes
each have the limit - task 40.7) and a short database session per action — the database connection is released
before the response is sent to the network (`ActionContext.release_db`). Every signed-in tab holds a socket (task 44.1);
a page where a game is played says so with the `board` action (`gameSocket.setBoard`), and leaving the player's last board
on any worker - not closing the last tab - is the disconnect the opponent and the lobby hear (task 45.13,
`connection_manager.set_board`, Redis `presence:board:{uid}`, after a `BOARD_GRACE_S` grace); `WS_MAX_SOCKETS_*` bound all
sockets and a board is never refused. A `make_move` is kept by the client until the server answers it (its `move_made`
or `move_ack` by `command_id`, a refusal naming the game, a newer position, `game_over`) and goes out again on every new
socket - the server applies a `command_id` once - so a move written into a half-open socket is not lost (task 39.67). The
game actions of `gameSocket.KEPT_GAME_ACTIONS` are kept the same way (task 39.188): each goes out with a `command_id`
and waits for the server's `action_ack` or refusal naming it, `game_over` of its game or (a draw action) a newer
position - never a frame that merely crossed it, like the opponent's move or a chat line (task 39.195; the server's
`ws_protocol.KEPT_ACTIONS` acknowledge a command whatever the outcome, since some have no reply of their own):
a resignation, an abort or a claim goes out again at once on the next socket (the server re-checks it and ignores one
for a finished game), a draw offer or answer only after that socket's snapshot shows the same position with the offer
still fitting - otherwise it is dropped and the snapshot shows the game; a `draw_offer_too_soon` for an offer sent again
so is no error (its first copy was declined while the socket was dead). A socket
that does not open within `WS_OPEN_TIMEOUT_MS` (10 s, the ticket request's limit too) after its ticket is given up and
replaced like a refused one, so a handshake lost in a network switch never holds a queued move for minutes (task 39.186).

## 3. Where the data lives

### PostgreSQL (the source of truth for everything that must persist)

| Area | Tables | Models |
|---|---|---|
| Players | `users`, `email_tokens`, `user_achievements`, `product_events` | `user.py`, `email_token.py`, `achievement.py`, `product_event.py` |
| Games | `games`, `moves`, `imported_games`, `import_subscriptions` | `game.py`, `move.py`, `imported_game.py` |
| Openings and positions | `position_stats`, `position_games`, `repertoires`, `repertoire_moves`, `repertoire_cards` | `position.py`, `repertoire.py` |
| Puzzles and training | `puzzles`, `puzzle_themes`, `puzzle_theme_stats` (catalogue summary), `puzzle_attempts`, `puzzle_attempt_totals` (attempts older than a year as counts, `data_retention.py`), `theme_progress`, `personal_puzzles`, `defense_drills`, `drill_records`, `guess_positions`, `lesson_progress`, `endgame_reviews`, `trainer_results`, `exam_results` | `puzzle.py`, `guess.py`, `lesson.py`, `endgame_review.py`, `trainer.py` |
| Bots | `bot_personalities`, `bot_opening_stats`, `bot_ratings`, `bot_rivals`, `bot_rival_stats`, `bot_rival_error_games`, `bot_tunings`, `bot_tuning_log`, `ladder_beaten` | `personality.py`, `bot_memory.py`, `ladder.py` |
| Tournaments with bots | `tournaments`, `tournament_players`, `tournament_games` | `tournament.py` |
| Arenas between humans | `arenas`, `arena_players`, `arena_games`, `arena_reminders`, `arena_awards` | `arena.py` |
| Custom tournaments (sprint 47) | `events`, `event_invites`, `event_actions` | `events.py` |
| Correspondence games and simuls | `correspondence_challenges`, `correspondence_games`, `simuls`, `simul_entries` | `correspondence.py` |
| Teams | `teams`, `team_members` | `team.py` |
| Coaching clubs | `clubs`, `club_members`, `club_assignments` | `club.py` |
| Library and archive | `library_collections`, `library_games`, `library_game_collections`, `library_annotations`, `collection_entries`, `archive_loads` | `library.py`, `collection.py`, `archive_load.py` |
| Social | `follows`, `notifications`, `direct_messages`, `blocks`, `hidden_conversations`, `posts`, `post_comments`, `post_likes`, `reports`, `moderation_actions`, `study_materials` | `social.py`, `moderation.py`, `study.py` |
| Beta | `invites`, `feedback`, `users.invite_id` (partner links: who came and started to play) | `beta.py` |

The schema is changed only by migrations (`migrations/versions/`); CI applies them to an empty database and checks them
against the models with the `alembic check` command. **Expand, then contract (task 40.10):** a rollback runs the previous
release on the newer schema, so a release only expands it (new tables and indexes, nullable columns or columns with a
server default, wider CHECK constraints); dropping, renaming, NOT NULL, a type change or a new unique constraint ship a
release later, with a `CONTRACT` note saying why it is safe (guard `tests/test_migrations_expand_only.py`). Readers of
Redis hashes and JSON ignore fields they do not know (`game_state.move_rows`). The report on the state of the schema and the open decisions about
it — `docs/RESEARCH.md#database-audit-task-291-2026-11-17`. How games, positions and players are stored, the growth plan and the restore
drill — `docs/RESEARCH.md#chess-data-how-games-positions-and-players-are-stored-task-292`: a game of any table is read as one `GameRecord`
(`src/services/game_record.py`), and which `users` rows are live, ranked or archive players is decided by
`src/services/player_kinds.py` (the `is_bot` and `is_archive` flags).

**Sessions (tasks 39.140, 39.150, 39.152).** Every API session comes from `make_session_factory` (`src/db/session.py`):
no autoflush, and objects stay readable after a commit. So a locked re-read (`populate_existing`) of a row the session has
already changed drops that change unless the code flushes first - the P0 of 23.12, where a password change answered
success and stored nothing. `src/db/reread_guard.py` reports every such drop: a `populate_existing` read through
SQLAlchemy's `refresh` event, and a `Session.refresh` - which expires the object first, so the event sees nothing -
through `GuardedSession`, the session class of every factory, which checks before the expiry. Production logs a drop as
an error (the model, the attribute names and the line, never the values), and a test fails on it. The tests build all
their sessions with the same factory; Celery tasks open their own with autoflush on (`_task_sessions` in
`src/worker/tasks.py`, also `GuardedSession`).

### Redis (what lives briefly or must be shared by several API processes)

| What | Keys | Who writes |
|---|---|---|
| State of a game in progress: position, clocks, version, draw offer, berserk, lag quota spent | `game:{id}:state`, `game:{id}:commands`, `game:{id}:moves` | `game_state.py` |
| Which games are in progress and the nearest deadline of each (flag, no-show, abandoned game) | `active_games`, `game_deadlines`, `games:pending_finish`, `games:db_sync_pending` (a `games` row lagging behind Redis, caught up by the leader — task 35.1), `server:heartbeat_ms`, `server:outage_compensation` and `server:outage_pending` (an outage moves running clocks forward — task 35.2; the outage is recorded with the lock and removed only once every game is moved, so a holder that dies mid-pass leaves the rest to the next one — task 39.208), `user:{id}:current_game` | `game_state.py` |
| Lobby and private challenges | `queue:prefs:{id}` and the queue keys | `matchmaker.py` |
| Games of players against bots for spectators (the position after the bot's last reply, 5 minutes without a bot move — off the list; owner's report of 11.12.2026) | `live_bot_game:{user_id}`, `live_bot_games` | `live_bot_games.py` (from `/bots/move`, `/bots/custom-move`; `/bots/save-game` removes) |
| Presence and spectators | `presence:user:{id}`, `game:{id}:spectators`, `user:{id}` channels, `broadcast:all` (a message for every player) | `connection_manager.py` |
| The drain around a restart (no new live games; an update holds it only while its old API stops; ends by itself after `DRAIN_MAX_S` — task 35.10) | `server:drain` | `drain.py`, `scripts/deploy/drain.py` |
| Incident switches (paused heavy features) and the announced maintenance (task 41.10) | `switches:paused`, `site:maintenance_at` | `switches.py`, `scripts/site_switches.py` |
| Waiting for a pairing in an arena | `arena:{id}:waiting`, `arena:{id}:cancelled:{uid}` (20 s) | `arena.py` |
| Long-lived sign-in | `refresh:<hash>` | `auth_sessions.py` |
| Fair-play game sessions (ladder, tournament) and engine requests during a game | `fairplay:*` keys, ladder sessions | `fair_play.py`, `ladder.py` |
| Position evaluation cache, the player's active puzzle, review rooms (at most `ROOMS_PER_HOST` per host, list `study:host:{id}`), mini-game rooms (at most `ROOMS_PER_USER`, list `minigame:rooms:{id}`; task 39.202) | — | `move_check.py`, `puzzles.py`, `study_room.py`, `mini_game_rooms.py` |
| Request rate limits | — | `rate_limit.py` |

Endgame tablebase answers are cached in each API process's memory, at most `CACHE_MAX_ENTRIES` positions (`tablebase.py`,
task 39.202: in Redis they stayed 30 days per position a player sent). Every Redis write in `src/` names what ends its
key and what bounds how many there are in `src/core/redis_key_bounds.py`; the guard `tests/test_redis_key_bounds.py`
fails on a write without an entry (task 39.202, external review 27.12).

A game is written to the database as it is played (`write_db_copies`, behind the move: one copy task per process writes
the newest state of every game in one statement every `DB_COPY_BATCH_WINDOW_S`, `queue_db_copy`, task 40.7) and finally
when it ends; if the
state in Redis is lost, it is restored from the database (`_recover_state_from_db`). Long-lived sign-in sessions are not
covered by a database snapshot: a Redis reset signs everyone out.

### Files in the repository

| File | What it contains | How it is built |
|---|---|---|
| `data/puzzles/lichess_subset.csv.gz`, `lichess_themes_extra.csv.gz` | A selection of puzzles from the open lichess database (CC0) | `scripts/dev/build_puzzle_subset.py`, `build_theme_extra.py` |
| `data/puzzles/defense_drills.csv.gz` | Defence exercises | `scripts/dev/build_defense_drills.py` |
| `data/puzzles/books.csv.gz` | The puzzle books (task 48.45): 1560 positions of a printed chess course in 13 books, source `book`, the book in the tag `book:<code>`; protected positions adapted by the owner's decision (`ATTRIBUTION.md`) | `scripts/dev/build_book_puzzles.py` from the owner's PGN (not in the repository) |
| `data/drills/seeds.json` | Verified positions for the generator exercises | `scripts/dev/build_drill_seeds.py` |
| `src/services/data/openings.tsv` | Opening table (CC0) | `scripts/build_openings.py` |
| `frontend/src/content/openingNamesUk.json` | Ukrainian translations of the opening names' parts (task 54.4) | by hand; `openingNames.test.tsx` checks every name of `openings.tsv` |
| `src/services/data/level_exams.json` | Level exams of the Grand Course | `scripts/build_level_exams.py` (strategy branch: quiet moves from library games; rest: puzzles) |
| `src/services/bots/books/*.json` (22) | Bot opening books from masters' games | `scripts/build_opening_books.py`, `build_master_books.py` |
| `src/services/bots/calibration.json` | Measured bot strength | `scripts/calibrate_bots.py` |
| `src/services/bots/time_use.json` | How people spend their clock per time control, rating, move and clock left - the bots' thinking time on a clock (`think_time.py`, task 39.134) | `scripts/build_time_use.py` (Lichess open database, CC0) |
| `src/services/civility_lexicon.txt` | Dictionary of the insult filter | by hand |
| `src/services/username_lexicon.txt` | Nickname dictionary: strong roots, refused words, allowed harmless words, staff words | by hand |
| `frontend/src/content/endgames.json` | Exercises of the endgame trainer, checked against tablebases | `scripts/build_endgames.py` |
| `frontend/src/content/matingTechnique.json` | Position pools of the mating-technique trainer, checked against tablebases | `scripts/dev/build_mating_pool.py` |
| `frontend/src/content/matingTechniqueNames.json` | The names of the mating-technique classes in English and Ukrainian (lazy content, out of the first load) | by hand |
| `frontend/src/content/lessons/*.json` | School lessons in two languages (en, uk) | by hand; checked by `validate.ts` and `scripts/verify_lessons.py` |
| `frontend/src/i18n/messages/{en,uk}.ts` | All interface texts in two languages (en, uk); English is in the first bundle, every other catalog is a chunk loaded for its language (`CATALOG_LOADERS`, task 36.13) | by hand; keys are checked by a test |

Puzzles are loaded into the database by the one-off `puzzles` service at every deployment, after `migrate`
(`scripts/import_puzzles.py`; it writes the rating copied into `puzzle_themes` with every theme row, NOT NULL since
task 54.2); nothing
waits for it, so a failed import never keeps the site down (task 45.20). The
owner's library games and the masters' archive are not part of the repository — they are loaded by scripts (`DEPLOY.md`,
section 9).

### External services

The server reaches out only in four cases: endgame tablebases (`TABLEBASE_URL`, only the position is sent), import of a
player's games from lichess and chess.com (the nickname the player entered is sent), mail over SMTP, Sentry (if
`SENTRY_DSN` is set). What exactly and to whom — `ATTRIBUTION.md`, section "External services".

## 4. Sections of the site

For each section: what it does → files → where the data comes from → how it is checked. Test names are the files
`tests/test_<name>.py`.

### 4.1. Sign-in and account

- **What.** Registration by name and password (age 16+; a younger player only in kid mode, registered by a guardian
  with a guardian code), sign-in, long-lived session, password change, optional e-mail with password reset, export of
  one's own data, kid mode, account deletion with a grace period (the account closes at once, can be restored by
  logging in for `ACCOUNT_DELETION_GRACE_DAYS` = 10 days, then it is anonymised: personal and social data erased, the
  games stay with the opponents without a name - the PGN tags, other players' notifications and the cards in their
  posts and messages are rewritten to `deleted_<id>` too, task 51.2). Kept on purpose: free text other players wrote,
  report evidence and moderators' notes, the note on an invite code, club/team/tournament/event titles, and the study
  room chat in Redis (hours of TTL, gone long before the grace period ends).
- **Files.** `src/api/auth.py` (`/login`, `/restore`), `src/api/account.py` (`/export`, `/delete`, `/kid-mode`,
  `/accept-terms`),
  `src/api/deps.py` (`refuse_kid_mode`), `src/core/security.py` (password hash, JWT), `src/services/password_policy.py`
  (a new password may not be a common one - `data/security/common_passwords.txt` - or the player's name; task 41.30),
  `src/services/auth_sessions.py`,
  `email_links.py`, `mailer.py`, `mail_suppression.py` + `src/api/mail.py` (Brevo's delivery webhook: a bounced or
  complaining address gets no more letters, task 41.1), `account.py` (export of everything the deletion erases — a test keeps the two lists
  in step; only the blocks the player made, never who blocked them; its own limit `RATE_LIMIT_EXPORT` and at most
  `EXPORTS_AT_ONCE` built at once per process, task 39.203; request, restore, daily purge `purge_deleted_accounts`), `account_names.py` (every stored copy of a
  player's name - `NAME_COPIES` - and the rewrite of those copies on anonymisation; guard tests fail on a name-like or
  JSON column that is not listed, a "rewritten" entry scrub does not rewrite, an "erased" one in a table the deletion
  keeps, and a notification payload key filled from a username - directly or through a local variable - that is not
  in `notifications.NAME_KEYS`; they do not follow a name returned by another function or a column with an unrelated
  name - the module docstring lists exactly what they prove),
  `account_state.py` (one rule "the account is open" for profiles, search, leaderboards, feeds and messages),
  `kid_mode.py` (what kid mode closes: free-text game chat, messages, the feed, the study room chat, leading a club,
  creating a team), `onboarding.py`,
  `legal.py` (consent and the age rule at registration, re-acceptance of a new edition via `consent_outdated` in
  `/profile/me`, `/privacy`, `/terms`); client — `services/authToken.ts`, `components/auth/TermsUpdateModal.tsx`,
  `services/account.ts` (sign-in, restore, registration, e-mail, password, export, deletion, kid mode),
  `services/kidMode.ts` (the shared flag that hides social UI), `components/AuthModal.tsx`, `components/Settings.tsx`,
  `components/settings/KidModeSection.tsx`, `components/EmailLinkPages.tsx`. Every form that takes the account password
  carries the account's name in a hidden field for the browser's password manager
  (`components/settings/AccountNameField.tsx`, guard `tests/test_password_form_guard.py`).
- **How.** A short-lived access token (15 minutes) lives only in the page's memory; the long-lived sign-in keeps a
  refresh token in an HttpOnly cookie, and only its hash is stored in Redis. Every refresh rotates it (task 36.12): the
  replaced token works only for a 60-second grace (another tab) and only while that device is still signed in (task
  39.120), and its later use closes that device's session as stolen. Settings lists the signed-in devices
  (`GET /auth/sessions`: browser and system codes, dates) and signs any of them out (`DELETE /auth/sessions/{id}`; `components/settings/DevicesSection.tsx`); at most `SESSION_DEVICES_MAX` (30)
  devices, a sign-in past it signs the least recently used one out (task 39.88). Each device remembers at most
  `REPLACED_TOKENS_KEPT` (48) replaced tokens and rotates at most `ROTATIONS_PER_HOUR` (2) times an hour - a refresh
  past that gets an access token without a new cookie - so a script refreshing in a loop cannot fill Redis (task
  39.202, external review 27.12). A password change, "sign out
  everywhere" and a deletion request increment `users.token_version` — all previous tokens stop working. Data:
  `users.deletion_requested_at`, `users.kid_mode`, `users.kid_guardian_hash` (hashed like a password).
- **Password hashes (task 35.13).** Argon2id (`src/core/security.py`); bcrypt hashes from before 35.13 still verify and
  are replaced with Argon2id at the next successful login. The limits that guard accounts (login, failed logins,
  registration, mail, guardian codes, invite codes - task 39.225) count in the process when Redis is down instead of letting everything through
  (`rate_limit.ACCOUNT_GUARD_SCOPES`), and nginx limits the account routes per address in front of every process
  (`limit_req` zone `account_guard`, `frontend/nginx.conf` and `nginx_locations.inc`).
- **Secrets compared with outside values (task 39.88).** Always `src/core/constant_time.same` (UTF-8 bytes, never
  raises on any text); `tests/test_constant_time.py` keeps every other `compare_digest` out of `src/`.
- **Two-step sign-in (task 35.13).** Optional for everyone, required for moderators: `src/services/two_factor.py`
  (rules), `src/core/totp.py` (RFC 6238 codes; ASCII digits only), `src/core/secret_box.py` (the secret encrypted with a key derived from
  `SECRET_KEY`), routes `/auth/2fa` (`src/api/two_factor.py`), the code at `/auth/login` (form field `otp`). A code is
  accepted once (`users.totp_last_step`); 8 recovery codes, stored as hashes. Every moderator check goes through
  `two_factor.require_moderator` / `acts_as_moderator`: the role acts only with the two-step setup the owner endorsed
  on appointment (`scripts/make_moderator.py` copies `totp_enabled_at` into `users.moderator_two_factor_at`, task 39.1);
  no setup, or a later one (`moderator_appointment_required`), gives no powers. Google
  sign-in is refused for such an account (`two_factor_use_password`). Client: `settings/TwoStepSection.tsx`, the code
  field of `AuthModal.tsx`, the notice on the moderation page.
- **Tests.** `auth_sessions`, `auth_hardening`, `two_factor`, `token_lifecycle`, `account`, `kid_mode`, `email_links`, `onboarding`,
  `legal_consent`.

### 4.2. A game between humans

- **What.** A lobby with challenges (filtered by time-control category and rated/casual: the server puts the
  `category` into the queue and Live rows, the client rules are `chessboard/lobbyFilter.ts`), automatic matching, an invitation by link, rated and casual games, clocks with an
  increment, premoves, draws, resignation, rematch, spectators, chat, odds (material, time, "hourglass" — the mover's
  time goes to the opponent, the `games.hourglass` flag), Fischer random chess. Fair pairing (task 35.14): players
  blocked either way are never paired (auto-matching, accepting a lobby challenge, an invitation link -
  `challenge_closed`); a waiting challenge's rating window widens with its wait (`matchmaking_rules.py`: +50 per 10 s,
  at most +500); colours come from `Matchmaker.rng` (a seeded source in tests). A signed-in viewer's lobby rows carry
  the stakes of each rated challenge of another player - their change for a win, a draw and a loss
  (`rating.rating_stakes` over the same `calculate_new_ratings` the finished game applies, `matchmaker.add_lobby_stakes`,
  after the kid-mode masking, task 53.13). Lobby races (task 39.206): `join_queue` reads the lobby again after
  publishing, so two players asking for the same control at once meet (one of two crossing acceptances gets both
  reservations); a cancel landing mid-publication takes the new challenge down (the `queue:withdrawn` mark); a failed
  start puts a taken challenge back only for an open account, and a rated one only for an unflagged player
  (`_may_restore`); the leader's pass drops a queue entry two passes in a row found without its challenge row.
- **Files.** `src/api/websockets.py` (actions), `src/services/matchmaker.py` (lobby and game start),
  `game_state.py` (position, clocks, finish), `game_engine.py` (rules: legality, result, flag), `rating.py` (K, provisional period and floor of the three ratings -
  games, puzzles, ladder - are named systems of `elo.py`),
  `connection_manager.py`, `odds.py`, `chess960.py` (a setup by number, the archive replay of finished 960 games and their engine analysis; a 960 game itself -
  live or with a bot - is played on the main board: the client's rules `components/chess960/chess960Rules.ts` behind the
  board's rules interface `components/chessboard/rules.ts`, proved against python-chess vectors, task 48.35); client — `components/Chessboard.tsx` and the hooks in
  `components/chessboard/hooks/` (`useGameSocket.ts` with its server poll `useServerPoll.ts`, the invitation link `useInviteLink.ts`
  and the pure rules it applies - `chessboard/gameSnapshot.ts`, `serverRefusal.ts`, `offerEvents.ts`, the plan of the opponent's
  offers and presence, `watchStart.ts`, what the start of watching a game sets on the board, and `matchStart.ts`, what a snapshot
  of one's own game sets beside its position; `useClock.ts`, `usePremoves.ts`).
- **One game, several tabs or devices (task 41.8).** A player may hold up to `WS_MAX_SOCKETS_PER_USER` sockets;
  every event of the game goes to all of them, and a move may come from any - the server applies the first for a
  half-move and refuses the rest (`ply_mismatch`, with the position). Premoves are one queue per game across the
  player's tabs (`usePremoves`, a `BroadcastChannel` per game): a change in any tab shows in all, only the tab that
  changed it last executes it, and closing that tab clears it everywhere. Another device has its own queue (no shared
  channel); its premove for a half-move already played is refused by the server. A bot game's snapshot belongs to one tab: the
  owner holds the Web Lock `regence-bot-game` (`services/botGameTabs.ts`; a `BroadcastChannel` question where Web Locks
  are missing), and only the owner resumes, writes and clears the snapshot. Taking the lock is atomic, so of two tabs
  opened at once one resumes the game and the other says it is open elsewhere; a tab that plays its own bot game without
  the lock leaves the other tab's snapshot alone (otherwise a tournament or ladder result could be reported twice, or a
  game in progress lost on reload).
- **Deploy without stopping play (task 35.10; owner decision of 22.12.2026).** An update (`scripts/deploy/update.sh`)
  starts the new API beside the old one and drains (`src/services/drain.py`) only while the old one stops - a few
  seconds: the matchmaker refuses new games with `server_draining`, an arena search keeps its players waiting
  (`arena.ready`) and the page outlasts a moment without the server (`SEARCH_PATIENCE_TICKS`), a lobby search only
  pauses and joins again on `server_drain_ended` (`SEARCH_PAUSING_CODES`, `useGameSocket`, task 39.130), round tournaments wait
  with the next round, every player sees `ServerDrainBanner.tsx`; running games go on. CI fails an update that refuses
  new games longer than `MAX_PAUSE_S` (`scripts/ci/redeploy_gap.sh`); on the server each update is measured by
  `scripts/deploy/handover_probe.py` (a probe of the API's own `/health` and a report of the drain's length, task 39.190,
  recipe in `DEPLOY.md`). A data store whose compose entry changed (`db`, `redis`) is recreated inside the handover's
  drain, which then ends when the API reads it again (task 39.222, checked in CI by `scripts/ci/redeploy_store.sh`).
  A planned stop of the whole site may also wait for
  the running games (`DEPLOY.md`, section 3). On SIGTERM the API refuses new connections at once (its launcher
  `src/serve.py`, task 39.138), the game sockets close with 1012 and the clients reconnect within 0.6 s (`gameSocket.ts`
  QUICK_RECONNECT_TO_MS, task 39.131); the restart of `web` drops them once more, and during a live game the client
  then retries every 0.25-0.5 s for the first 3 s (QUICK_WINDOW_MS, task 39.137). Probes: `/health/live` (the process) and `/health/ready` (the
  database and Redis; the engine and the drain only reported). Risky changes ship behind `src/core/feature_flags.py`; during an incident the owner pauses a heavy feature or announces
  maintenance without a deploy (`src/services/switches.py`, `scripts/site_switches.py`, task 41.10).
- **Accessibility of a game (task 36.9).** Low time (`LOW_TIME_MS`, 10 s, `useClock.ts`) is heard and seen: the clock in
  `PlayerInfoBar.tsx` turns red with a named alarm sign and pulses while it runs. The status banner (the result, a draw
  offer) sits in an assertive live region, so the end of a game is spoken at once; moves are spoken by `BoardSpeech.tsx`.
  "Reduce motion" in the system stops all animations and transitions (`index.css`).
- **How a move goes.** `make_move` → `GameStateManager.process_atomic_move`: in a single Redis transaction
  (WATCH/MULTI) the turn order, the state version, the half-move number and legality (UCI only) are checked, time is
  deducted and the new position is recorded. The same move sent twice is applied once (`command_id`) and the resend
  gets `move_ack` with the current position. Then the move is broadcast to both players and the
  spectators. A refusal (an error event, a refused move with its position) and a `move_ack` go to every tab of the
  player, so each names its `game_id`; the client puts a position from them only on the tab whose own live game it is,
  and never one older than the board shows (task 51.3, `useGameSocket.isOwnGamePosition`). A coded refusal of a move
  that carries no position (`internal_error`, `db_busy`, a refused move right after a Redis loss) returns the board of
  the tab that sent the move (`gameSocket.wasRefused`: the refusal answered its waiting move) to the last position the
  server gave it, so the player can move again while the server counts their clock; if the move went in after all, the
  next my-active poll catches up (task 39.185, `serverRefusal.refusalPlan`).
- **Clocks.** Time runs only for the side to move and is computed by the server from the moment of the previous move; a
  lost connection does not stop the clock. **Lag quota:** the client reports how long it thought over the move; the
  difference from the server's time (network delay) is returned to the player by the server — no more than 300 ms per
  move and 2 s per game (`LAG_PER_MOVE_MS`, `LAG_PER_GAME_MS`), and the flag falls with a delay equal to the remainder
  of the quota. Once the server has measured the player's round trip itself (task 35.9a, `lag_probe.py`: a "ping"
  every 5 s of a live game, the first at once, the client answers "pong"; smoothed into `{color}_rtt_ms`), no more than
  that is refunded; before any measurement no more than 100 ms (`UNMEASURED_LAG_MS`, task 39.19).
- **End of the game.** Every finished game carries a (result, termination) pair from one registry, `src/models/game_outcome.py` (task 35.3): services validate it before writing and a CHECK on `games` and `correspondence_games` refuses any other pair; fivefold repetition and the 75-move rule have their own reasons, and repetitions are found from the UCI move list kept in the Redis state (`moves_uci`). Checkmate, stalemate and draws by the rules are determined by `game_engine.py`; the flag, a
  no-show for the first move (30 s) and an abandoned game (the player disconnected for 3 minutes in bullet and blitz, 5 in rapid, 10 in classical -
  `abandon_timeout_ms`, task 41.33) are handled by the
  `check_timeouts_loop` cycle, run by a single leader process (at most `TIMEOUT_PASS_MAX_GAMES` due games a pass, oldest
  first; the `game_over` sends, the next Swiss round and the Redis/DB reconciliation run off the pass, so a stuck tab never
  delays another game's flag - task 39.105); before that the remaining player may claim a win or a
  draw (WebSocket `claim_abandoned`, reason `abandoned_draw` for a draw) once the opponent has been gone 30 s in bullet
  and blitz or 60 s in rapid and classical (`game_state.abandon_claim`, task 41.4). Only one of the claimants can finish the game
  (`claim_game_end`). The result is written by `finish_game`: rating (with its `rating_history` ledger rows in the same transaction — task 35.4; a moderator's cheater mark compensates the victims, `rating_ledger.py`), archive, anti-cheat telemetry, arena points,
  position index and review — in the background. A game claimed in Redis but not written (a crash between the two) is
  finished by `reconcile_unfinished_games` from the claimed state; a claimed first-move abort there blames the side to
  move, as `abort_game` does, so an arena no-show still scores the opponent and counts the no-show (task 51.6).
- **Keys released by their owner (task 51.6).** A key a process releases after reading it - the player's game link
  `user:{id}:current_game`, the outage lock, the spectating back reference, a reservation or a lock - goes through
  `redis.delete_if_equal` (compare and delete in one WATCH/MULTI) - at a recorded game's cleanup, the game links go in
  the cleanup's one Lua script instead (`game_state.CLEAR_FINISHED_GAME_LUA`, task 40.7: one round trip, atomic, the
  same compare) - and the timeouts leader renews its key through
  `redis.pexpire_if_equal`: a value someone else wrote in between is never deleted or extended. The guard
  `tests/test_no_get_then_delete.py` reads the syntax tree of `src/` and fails on a Redis GET followed by a DELETE of
  the same key (the safe exceptions are listed in it with their reasons); `tests/integration/test_key_release_real_redis.py`
  races a rival writer against each release on a real Redis.
- **A dead socket (task 51.6).** A socket that cannot take a message in `WS_SEND_TIMEOUT_S` is closed and leaves every
  local map at once (`connection_manager._forget_socket`: sockets, boards, connections - the heartbeat's source - and
  the per-address count, before any await; then its presence marks in Redis), so `is_at_board()` and the presence
  heartbeat never count it. A board it showed waits in `_lost_boards` until the connection handler's `disconnect`,
  which judges the leave of the last board once.
- **Rating.** Separate for bullet, blitz, rapid and classical; the rating category is determined by the estimated
  duration "base + 40 × increment" (boundaries 3, 8 and 25 minutes). The Elo formula, K = 40 for the first 30 games in
  a category, then 20, from 2400 — 10.
- **Tests.** `game_state`, `game_moves_server`, `game_end_atomicity`, `game_end_reconciliation`, `disconnect_clock`,
  `timeouts_loop`, `multiworker`, `matchmaking_rules`, `rating_categories`, `casual_games`, `odds_pvp`,
  `chess960_pvp`, `ws_rate_limit`, `ws_db_sessions`, `arena_berserk_lag` (lag quota); browser —
  `e2e/pvp-game.e2e.ts`; the client's Chess960 rules against python-chess vectors - `chess960Rules.test.ts` (vectors from
  `scripts/dev/make_chess960_vectors.py`, task 48.35). **Proofs (task 35.12):** `perft` (the rules library against the reference counts, standard
  and Chess960; the full set nightly - `.github/workflows/nightly.yml`) and the differential check that the server
  accepts exactly the legal moves; `golden_games` (every ending through the move path); `properties` (Hypothesis:
  random games, round-trips, clock, Elo, fuzzing); `integration/test_game_races` (two moves for one half-move, a
  move against a resignation or a draw acceptance, on a real Redis). Every player's move is parsed by one function,
  `game_engine.legal_move` (canonical UCI).

### 4.3. Fair play and anti-cheat

- **The rule.** During their own rated game the player gets no evaluations or engine moves from the server: all such
  endpoints are guarded by the dependency `forbid_engine_help_during_game` (`src/api/fair_play.py`). The list of
  endpoints — `CLAUDE.md`, rule 2. A request without a token from an address from which someone is currently playing
  is also refused. The same guard refuses the current position of a correspondence game or a simul board the player
  is playing (`engine_locked_correspondence`, task 48.37, owner decision of 26.12.2026): the route's position is read
  from its body by `src/services/engine_position_guard.py` (`POSITIONS_OF_ROUTE`, matched by the request path; the
  whole-game routes are listed in `WHOLE_GAME_ROUTES` and check the games themselves: the PGN and site imports and the
  review of an imported game refuse a game whose main line passes the player's off-book position - `game_meets`,
  `fair_play.correspondence_locked_keys`, task 39.194), the player's positions by `correspondence.active_positions`;
  positions compare by the placement of the pieces; other positions stay open, and so does the opening book - the start
  and every position of the openings table (`book_position_keys`, task 39.193, owner decision of 27.12.2026): a game
  standing there locks nothing. Accepted limits: a request without a
  token is not checked by position (no address ties a guest to a correspondence game), and positions after a candidate
  move are open.
- **Ladder and tournament games with bots** are not refused but noted: every endpoint the guard is on also notes the
  player's fair-play session (`src/api/ladder.note_ladder_analysis`, placed after the guard; the bot's moves and the
  draw offer note in their handlers, the draw offer only from move 10, when its answer rests on an evaluation), and a
  noted game does not count on the ladder and is a loss in a tournament. `tests/test_engine_marks.py` walks every route
  the guard is on and fails on one that notes nothing (task 39.157). A request without a token is not noted: like an
  engine of one's own, it is the anti-cheat's to find.
- **Anti-cheat** (`src/services/anticheat.py`). After the game, a penalty to the player's trust factor
  (`users.trust_factor`, starting at 100) is computed from the move telemetry: an even "machine" rhythm of moves by the
  server's clock is the main signal, window focus loss only strengthens it. The tiers, penalties and the review
  threshold are the setting `AC_THRESHOLDS` (`src/core/anticheat_thresholds.py`; production keeps its own values in
  `.env`, not in git — task 41.17). Below the review threshold — only a review request to the moderator: the automation never sets `is_cheater` (task 35.5, owner decision 7.5). The flag is a moderator's
  `mark_cheater` decision with a written reason (`src/services/moderation.py`); every decision lands in the append-only
  audit log `moderation_actions` (who, what, when, why; `GET /moderation/log`), and the player may file an appeal.
  The flag also withdraws the player's rated lobby challenge (`matchmaker.withdraw_rated_challenge`, after the commit):
  published before the flag, it would show "rated" while its game starts casual; a casual challenge stays. The read and
  the removal are one transaction under WATCH, so a casual challenge published meanwhile is never taken, and the
  player's tabs get `challenge_withdrawn` with its terms: a tab searching on them ends the search instead of waiting for
  an opponent (task 39.189).
  A game is evaluated once: the mark `games.telemetry_evaluated_at` is claimed in the evaluation's own commit (task
  39.212 d). An evaluation that failed after the game (a deadlock, a lost connection) leaves the game unmarked; the hourly
  task `evaluate_missed_telemetry` (`anticheat.evaluate_missed`, task 39.230) evaluates such rated games finished 10
  minutes to 7 days ago, skipping any with a telemetry summary (evaluated before the mark existed).
- **Engine match** (`src/services/engine_match.py`, task 58.1). After the background engine review of a rated game
  between two people (`worker/tasks._prewarm_game_analysis_async`, no second engine pass; a game with a bot is left
  out - hints are allowed there), each side's share of the review's first-line moves in positions with a real choice
  (past the opening, two or more legal moves, near equality, no mate announced, not an obvious recapture, not a
  premove), with counts by phase and by time band from the move telemetry, is stored once in `games.engine_match` (a
  conditional update that is also the "evaluated" mark) with the review's depth. Only a full-depth review signals:
  enough positions at a high share (`AC_THRESHOLDS.engine_match_*`, drawn on the server only towards stricter) asks a
  moderator for a review (context `engine_match:<share %>:<positions>`); a marked player is not asked about again. A
  game whose step failed after the review is evaluated from its stored review by the hourly task
  `evaluate_missed_engine_match` (`engine_match.evaluate_missed`: finished 30 minutes to 7 days ago, no engine pass). The race of two runs is proved on PostgreSQL (`tests/integration/test_engine_match_races.py`). A game of that window the background review never reached cannot be evaluated by that sweep; such games are counted in the gauge `regence_engine_match_unreviewed_games` (`engine_match.count_unreviewed`, read on every `/metrics` request; step 3) and sent for their review again by the hourly worker task `rereview_unreviewed_games` (step 4): games finished more than `REREVIEW_GRACE` (3 h, above the broker's visibility timeout) ago, the newest first, each at most once per `REREVIEW_SPACING` (6 h; a Redis mark set with NX, race proved on a real Redis in `tests/integration/test_engine_match_rereview_real_redis.py`), and only as many as the analysis queue has room for (`engine_match.rereview_room`: the queue stays at most half the 41.13 engine fuse after the batch, never more than `REREVIEW_BATCH`, 10). A re-review that starts while the fuse is on does no work (`analyze_game`, `rereview`): a light review would never signal and would take the game out of both sweeps.
  Win trading (task 41.6, `src/services/rating_abuse.py` + pure `rating_abuse_rules.py`): the daily task `review_win_trading` reads the last week's rated games between people, and a pair that met often, with one side winning nearly all of mostly short games and taking enough rating points, opens a review request on the gainer (context `win_trading:<games>:<points>:<other id>`; thresholds `win_trading_*` in `AC_THRESHOLDS`). Only a moderator marks; a player asked within the week is not asked again. Two sweeps at once open one request (`tests/integration/test_win_trading_races.py`).
- **Move telemetry** (the `moves` table) is only a buffer for the anti-cheat: the per-side summary is written at once to
  `games.telemetry_summary`, and the raw rows are deleted by the scheduled task `archive_move_telemetry` 90 days after
  the game (the appeal period, `src/services/telemetry_retention.py`).
- **Tests.** `fair_play`, `engine_marks`, `anticheat`, `engine_match`, `engine_endpoints`, `moderation`, `telemetry_retention`.

### 4.4. The Stockfish engine

- **The rule.** The engine is called only through `get_engine_pool(path).acquire()` (`src/services/engine_pool.py`): no
  more than `ENGINE_POOL_SIZE` processes; a request over the limit waits and gets a "pool busy" refusal, not a new
  process. The refusal reaches the caller - 503 `engine_busy` with `Retry-After` at the API (one handler in `src/main.py`),
  a retry in the worker (a simulated tournament game is released for it) - and never a silently weaker answer; every
  search carries a time limit (a guard test, task 45.8). An engine that dies or hangs mid-search is the same refusal:
  every engine call in `src/services` enters `engine_failure_is_busy` inside the pool's with block (or catches
  `ENGINE_FAILURES` itself), so the pool terminates the process and the caller gets `EngineFailedError`, a kind of
  "pool busy" (a guard test, tasks 39.97, 39.98, 39.103). Every process starts with `ENGINE_HASH_MB` of hash and `ENGINE_THREADS` threads, every hand-out clears the
  hash, and the background review runs lighter while more than `ENGINE_FUSE_QUEUE` reviews wait (task 41.13).
- **Who uses it.** A bot's move, game review, the mentor, "find the mate", tournament simulation, puzzle checking.
  Working time by kind — the metric `regence_engine_seconds_total{kind}`.
- **There is no engine in tests and CI:** calculations are checked on mocks or on a static analyser with a fixed seed.
- **Tests.** `stockfish_engine`, `engine_budget`, `engine_info`.

### 4.5. Game review and the mentor

- **What.** Review of a whole game (accuracy, mistakes, evaluation graph), an explanation of a move in words, a hint by
  steps, playing with the mentor (every one of your moves is checked), the game summary, "I disagree" with an
  evaluation.
- **Files.** `src/api/analysis.py`, `src/services/analysis_service.py` (engine evaluation of every move),
  `mentor_service.py` (rule-based motif detector, no engine), `positional.py` (positional features), `coach.py`
  (assembly of the explanation), `move_check.py` (move check and evaluation cache), `eval_store.py` (the open evaluation base read before the engine,
  task 54.3: a 14-byte-per-position file built by `scripts/build_eval_store.py`, on when `EVAL_STORE_PATH` names it;
  a rebuilt file renamed over it is opened within `EVAL_STORE_RECHECK_S`, task 54.8, by the shared `mapped_file.py`),
  `game_summary.py`; client —
  `components/GameViewer.tsx`, `chessboard/CoachPanel.tsx`, the hook `useCoachMode.ts`. Game links (task 35.14b,
  decision 7.7): every new game gets a random short `games.public_id` (`src/core/public_ids.py`); the route
  `/game/:ref` (`SiteGameRoute.tsx`) resolves an old numeric or a new public id (`GET /profile/games/ref/{ref}`), shows
  the public one in the address bar and gives the viewer the numeric id; message attachments accept both.
- **The stored review.** `games.analysis_json` (and `imported_games.analysis_json`) holds the engine's review wherever
  an engine is installed. When the installed engine does not start, the review falls back to the static evaluator so a
  player who asked still gets one, but that review is never stored, a stored one is recomputed, and the background
  review retries like a busy pool instead of building personal puzzles from it (`analysis_service.is_fallback_review`,
  task 39.177; a guard test checks every writer of the column).
- **Where the text comes from.** The server returns facts: the motif code, fields, pieces, the template key. The client
  assembles the sentence from the `coach.*` catalog. The detector's main principle: a false explanation is worse than
  silence.
- **The "club coach" after a game.** In the game summary (`chessboard/GameSummaryPanel.tsx` → `CoachCards.tsx`) up to
  three cards: a puzzle from the player's costliest mistake (solved right in the panel), a deviation from the
  repertoire (train it or add a reply), a Grand Course lesson on the theme of the mistake. The server assembles the
  ready parts without the engine (`src/services/coach_cards.py`, `GET /learn/after-game/{id}`: the `personal_puzzles`
  table, the player's repertoires); the client picks the course module for the theme (`services/coachCards.ts`, data in
  `content/supercourse.ts`).
- **Tests.** `analysis_service`, `review_engine_start`, `mentor_motifs`, `mentor_pins`, `positional`, `coach`,
  `coach_mode`, `game_summary`, `coach_cards`; client — `CoachCards.test.tsx`.

### 4.6. Bots

- **Who there is.** Seven historical bots of the first wave (Philidor … Zukertort, `src/services/bots/<name>.py`),
  masters of the second wave (`masters.py`; in all, bots with an opening book — 22), masters of the past for the "Time
  Machine" (`guests.py`, 230 people), fictional archetypes of the workshop (`archetypes.py`, 22) and opponents the
  player assembles from sliders (`personality.py`, the `bot_personalities` table). Numbers as of 17.11.2026.
- **How a bot chooses a move** (`bots/base.py`, `style.py`). The position evaluation comes only from Stockfish (up to 8
  best lines). Style does not change the evaluation: it awards bonuses to candidates within a window around the best
  move and so chooses "to taste". In the opening the bot plays from a book built from its prototype's games. Strength
  is limited through `UCI_Elo`, below 1320 — by controlled mistakes. "Thinking" time is simulated.
- **Strength** is measured: `scripts/calibrate_bots.py` plays matches against Stockfish references and writes
  `calibration.json`. **Memory** (`memory.py`): results of its own openings and a rating from games against humans,
  and where a regular opponent errs, from the reviews of their games: each reviewed game counted once, by its own row of
  `bot_rival_error_games` claimed atomically, whatever order the reviews finish in (task 39.178).
  **Self-play** (`selfplay.py`, a beat task every 6 hours): archetypes adjust their spread to the declared strength,
  each step recorded in the public log `bot_tuning_log`.
- **Tests.** `<name>_bot` for each historical bot, `style_presets`, `personality_bot`, `bot_strength`,
  `bot_memory`, `bot_selfplay`, `masters`, `masters_catalog`, `beginner_opponents`; on a real PostgreSQL
  `integration/rival_errors_races`.

### 4.7. Ladder, tournaments with bots, the "Time Machine"

- **Ladder** (`src/services/ladder.py`): all historical bots and all archetypes, including opponents for beginners,
  in ascending order of measured strength, and a separate rating. Progress is the steps passed, keyed by opponent key
  (the `ladder_beaten` table); the current step is the first unpassed one above the strongest passed one; a new
  opponent shifts nobody's progress (below a passed one it is "skipped"). The fairness of a game is checked by the
  server: a hint request, a takeback or a substituted opponent — and the game does not count. A game counts once: the
  save claims its session (`ladder.claim_session`, a compare-and-delete of the same game) after the game's row is
  inserted and changes the rating under the player's row lock; a second save of the game, or one a new start's forfeit
  overtook, is refused (409 `ladder_game_missing`); a failure before the commit puts the session back (task 39.232).
  The save names its game by the `session_id` its start returned (`ladder_session_id`): a stale tab's save of a game a
  newer start already forfeited is refused (409 `ladder_game_missing`) instead of being counted in the newer game's
  place (task 39.237); a client that sends no id is matched by opponent, colour and control as before.
- **Tournaments** (`tournaments.py`, rules — `tournament_rules.py`): round-robin (Berger tables) and knockout. Games of
  bots among themselves are played by a separate worker (`tournament_simulation.py`, the `simulation` queue). A player
  may run any number of tournaments, but the queue holds at most `SIM_IN_FLIGHT_PER_OWNER` (2) bot games of one owner at
  a time; a finished game hands its place to the owner's next, so owners take turns (`tournaments.mark_for_queue`, task
  45.17 B-8, owner decision of 13.12.2026). A tournament the player left plays no more bot games. The result
  of the player's game comes only from the saved played game — it cannot be submitted by hand. A started game has a
  fair-play session (`ladder.py`, scope `tournament`; one per player, however many tournaments they play). Whatever
  closes games - a save, a forfeit, a withdrawal, or a start that finds its game closed meanwhile - takes the session
  back after its commit, and only while it is one of those games' (`tournaments.take_back_sessions` over
  `ladder.clear_game_session`, tasks 39.153 and 39.154): a postponed game of another tournament keeps its own. A save
  takes every fair-play mark (engine help, the bot replies the server gave) from the session it checked belongs to its
  game, never from a later read that a start of another game may have replaced (task 39.155).
- **Career** (`tournament_career.py`) — a ladder of ready-made tournaments of increasing strength. **"Time Machine"**
  (`time_machine.py`, 50 tournaments) — famous tournaments of the past with the full historical field plus the player;
  the fields and the real results are checked against open sources by the scripts in `scripts/dev/time_machine/` (the
  procedure for adding a tournament — `WORKFLOW.md#time-machine-content-how-a-tournament-is-added`). **Legends of the week**
  (`legends_week.py`, task 26.1) — one Time Machine event per ISO week by a fixed rotation over the registry; each player
  plays their own run, the weekly table ranks the best finished run by tournament place (derived from `tournaments`,
  no table of its own); `GET /tournaments/legends-week`, client `components/tournaments/LegendsWeek.tsx`. **Legends
  season** (`legends_season.py`) — the weeks of a calendar month (`league.season_bounds`) add up: points by the weekly
  place (25, 18, 15 … for the top ten) plus one for any finished run; `GET /tournaments/legends-week/season[?season=YYYY-MM]`,
  card `LegendsSeason` on `/time-machine`.
- **Tests.** `ladder`, `tournaments`, `tournament_rules`, `tournament_play`, `tournament_simulation`,
  `tournament_career`, `tournament_big`, `time_machine`, `time_machine_play`, `legends_week`, `legends_season`; browser — `e2e/time-machine.e2e.ts`.

### 4.8. Arenas between humans and conferences

- **What.** Timed tournaments: a player plays game after game against whoever is also waiting. A win is 2 points, a
  draw is 1; after two wins in a row the points are doubled ("fire"). There are also Swiss arenas by rounds: their
  pairs follow the FIDE Dutch criteria through a maximum weight matching (`swiss_pairing.py`, task 47.3, ADR-010), in
  a thread (the loop keeps serving, slower for those ~3 s); a Swiss division holds 256 players and up to 16 more
  (task 39.151).
- **Pairing on "Play"** (`arena.ready`). The nearest waiting player is tried first; if that opponent cannot start (in
  another game, reserved by a parallel start), the next nearest is tried, up to `MAX_PAIRING_ATTEMPTS`. A player in a
  live game outside the arena is refused with `self_in_game` and not put on the line (task 51.6). An opponent whose
  start failed goes back with their own time unless they pressed "stop waiting" meanwhile (`arena.cancel_waiting`
  leaves a short mark `arena:{id}:cancelled:{uid}`; the put-back is an HSETNX, task 39.207). A player who left the
  arena (`arena.withdraw`) after the press read them is not paired: the game's transaction locks both entries in user
  id order and refuses the pair if either has left; the game is rolled back and the next nearest is tried, or the
  presser who left gets `event_withdrawn` (task 39.234).
- **Berserk** (`arena.berserk`): the game state in Redis is the source of truth. A repeat after a failed commit writes
  the row's mark, and the finish copies the state's marks onto the row, so the +1 for a win is never lost (task 39.207).
- **Files.** `src/services/arena.py` (rules), `arena_schedule.py` (schedule), `conferences.py` (conferences),
  `house_bots.py` (the bots that play in conference arenas),
  `src/api/arenas.py`, `src/api/conferences.py`; client — `components/arena/`.
- **Fair ending.** New pairs are created only until the "last start" (the end minus the game duration), the results
  are final when the last game is finished. A no-show for the first move is a loss; a draw by agreement before move 10
  is 0 points.
- **Entry is open to everyone.** Any registered player can enter any arena: there is no threshold of games played and
  no arenas "only up to such-and-such rating" (owner's decision of 17.11.2026) — a beginner may meet the strongest
  player. Only a player with the unfair-play flag is barred. At 500 participants (256 in a Swiss) the next division opens — that is the
  capacity of the table, not a selection. A full Swiss division takes up to 16 more first, and a division opened before
  the start takes the latest entrants of the full one with it, so no division starts with a single player, who would
  get no game (`arena._swiss_overflow`, task 39.151).
- **Awards** (`arena_awards.py`, the `arena_awards` table): when the results are final, the top three of the table
  (those who played at least one game) receive places — a notification, trophies in the profile, the achievements
  "arena podium finisher" and "arena winner". They are handed out by the scheduled task `arena_awards` every 5 minutes.
  The arena page gives the podium finisher their place (`me.podium_place`, `arena_awards.place_of`), and any player
  `me.username`; the client shows the results screen once (`TournamentCelebration`: a trophy for the podium finisher, a
  place badge for the others, the table of participants with the player's own row, CSV download).
- **Finished arena at a glance** (task 33.7, `arena_results.py` - pure rules): every row of the table carries the score
  line (the points of each game in turn) and the berserk count; `GET /arenas/{id}` adds the summary (players, average
  rating, games, moves from `arena_games.plies`, white and black wins, draws, berserk share). For every visitor of a
  finished arena the client shows the podium (`arena/ArenaPodium.tsx`: three trophies of `tournaments/Trophy.tsx`, the
  winner in the middle, each prize winner's performance, games, win and berserk shares) beside the summary.
- **The tournament beside an arena game** (owner request 19.12.2026): while the board shows the player's own arena game,
  running or just over, its left column holds `arena/ArenaGamePanel.tsx` (a lazy chunk, with `ArenaReturnButton`)
  instead of the hall: the arena's name and time, the place, `me.versus` of `GET /arenas/{id}` (the score against the
  latest opponent in game points, `arena.versus` / pure `arena.versus_score`), the rows around the player and the
  opponent, and the tournament chat; the player bars show the places as "#N". It polls the arena page every 10 s, every
  3 s after the game. Every game snapshot names its arena (`game_state.berserk_fields`, the HTTP poll included), which
  the board's way back depends on.
- **"Pairing - be ready" and the pause on the arena page** (owner request 19.12.2026): while the page asks `ready`, a
  banner above the table says so with its "Pause" (it leaves the line, `leave-waiting`); a paused player - that
  "Pause" or the game's own - sees a note until "Play". The pieces other pages show (`ArenaBanner`, `TournamentNowCard`,
  `ArenaPauseNotice`, `arenaName` / `timing` / `useNow`) are `arena/ArenaNow.tsx`, the board's first load; the pages
  themselves (`ArenaPages.tsx`) load with their routes.
- **Monthly league** (`arena_league.py`, `GET /arenas/league`, the block under the list on `/arenas`): the sum of arena
  points in a season (a UTC calendar month) per time-control category; Swiss arenas are not included, the categories
  are those where the schedule creates arenas (bullet, blitz, rapid). Order: points, best arena, fewer arenas. It is computed
  on request and does not affect the rating.
- **Another game during an arena** (task 48.24, owner decision 16.12.2026: allowed, with a warning): `GET /arenas/mine`
  (`arena.running_entry`) names the running arena the player joined and has not left; the New game window and the bot
  tournament pages show `ArenaPauseNotice` ("a game here pauses it", the way back). The arena itself already skips a busy
  player.
- **Berserk.** Before one's first move — half the time without an increment; a win brings an extra point.
- **Schedule.** Each of the five conferences has its own time zone, the plan is set in its local time from lanes (task
  48.39): a bullet arena and a blitz arena every hour, each a different control in turn, a rapid 10+0 arena or a Swiss
  every two hours, the evening 5+3 at 20:00 and a Sunday Swiss; the turns start at a different place per conference and
  the share of each control follows tournament popularity on the big sites, flattened (`docs/RESEARCH.md` §6). Arenas are created
  on a list request (and every minute by the house bots' runner), 6 hours ahead. The start reminder is a beat task once a
  minute.
- **House bots** (task 41.36, `house_bots.py`, on with `HOUSE_BOTS`): six bots per conference (measured 750-2000, tasks 41.37 and 41.40) sit in every
  conference arena so a newcomer always finds a game. One API process leads (Redis key `house_bots:leader`); every 2 s
  it seats the bots, gives a person who waited 8 s for a pair a bot of about their strength through `arena.ready` (`pick_bot`: within
  350 points of their rating, the one they have met least in this arena, not the previous opponent - task 48.32),
  starts bot-vs-bot games - one per arena, two per conference, the arena with the fewest bot games first, so every
  arena a conference runs at once fills its table (owner, 28.12.2026) - and plays the bots' moves through the WebSocket
  `make_move` handler (one move path) after the pause people of the bot's rating take in that control
  (`bots/think_time.py`, task 39.135), counted from the opponent's move; between the passes it looks at the bots'
  games every 0.25 s (Redis only), so a bot sees its turn at once. A bot that runs out of time by those rules makes no
  move and loses on time, but always makes its first move. A bot's rating is fixed, it is marked 🤖 everywhere and takes no
  podium, cups or league (`game_state`, `arena_awards`, `arena_league`, `player_marks`); the `house_bots` switch pauses
  new pairs. Tests: `house_bots`, `house_bot_rules`.
- **Conferences.** The player specifies their country themselves (`users.country`); the country determines the
  conference (250 codes in `conferences.COUNTRIES`). The conference is remembered when entering an arena; the 10 best
  players of a conference count toward the arena's score; the Conference Cup is the sum of the arena scores of the
  month. Which tournaments a season table counts is one rule, `arena.season_arena`: the site's own only (no custom
  tournament), every format for the Cup (`CUP_FORMATS`), arenas only for the player league (`LEAGUE_FORMATS`). A conference can be changed once a season.
- **Conference matches** (`conference_match_rules.py` — pure rules, the arena format `match` in `arena.py`): every
  Saturday two conferences play a round-robin (10 pairs, the host alternates by round), a shared evening or 19:00 of
  the host. Only players of the two conferences can sign up, up to an hour before the start; at the start the rosters
  are set by rating (`arena_players.board`), two rounds of 5+3 (on a board, with White and with Black), the score — a
  win 1, a draw ½ (`match_view`). Matches are created 8 days ahead (`ensure_schedule`), the list is on `/conferences`,
  the match page is `/arenas/{id}`. There are no trophies for a match.
- **Tests.** `arena`, `arena_swiss`, `arena_fair_end`, `arena_groups`, `arena_berserk_lag`, `arena_schedule`,
  `conferences`, `arena_league`, `conference_matches`, `house_bots`, `house_bot_rules`. The concept and the owner's decisions — `docs/RESEARCH.md#arenas-between-players-fair-rules-schedule-time-controls-groups`.

### 4.8a. Correspondence games

- **Files.** `src/services/correspondence.py` (challenges, moves, the end, the deadline task), pure rules
  `correspondence_rules.py` (days per move, limits, colours, a move on the stored line, resignation and time), routes
  `src/api/correspondence.py`, tables `correspondence_challenges`, `correspondence_games`; client
  `components/correspondence/` (the overview `/correspondence`), `services/correspondence.ts`. A game itself
  (`/correspondence/:id`) is played on the main board (task 48.36): `Chessboard` with `correspondenceId`, the hook
  `chessboard/hooks/useCorrespondenceGame.ts` (reads, polls every 15 s on the opponent's move, sends moves with their
  ply; stale answers dropped by `correspondenceGame.ts`), `CorrespondenceControls` and `CorrespondenceSide` in place of
  the live controls and the hall. Its player is in an own game against a person: no coach, x-ray or free-board tools;
  a live game the socket announces takes the player to `/`.
- **Not the live engine.** A correspondence game lives only in PostgreSQL: no Redis state, no clock in milliseconds,
  no WebSocket. A player may have up to `MAX_ACTIVE_GAMES` at once (a live game is one at a time,
  `matchmaker._ensure_not_in_game`). Each move is checked against the stored line and the number of moves the page
  showed (`move_out_of_sync` for an outdated page) under a row lock, and resets the deadline of the other side.
- **Who may challenge whom.** A challenge by name is a personal invitation (`contact_rules.invite_refusal`: blocks, and
  a child in kid mode only with a player the child follows), checked when it is sent and again when it is accepted
  (task 39.164, like direct challenges, task 51.5). An open challenge is public, like a lobby seek: only a block
  closes it.
- **The end.** On the board (`game_engine.terminal_outcome`), resignation, an accepted draw offer, or on time: the beat
  task `expire_correspondence` (every 10 minutes) gives a loss to the side past its deadline, a draw if the opponent
  cannot mate (`flag_outcome`). A passed deadline is final even before that task runs (task 39.3): a player's action
  (`_active_for`: move, resignation, draw) or a vacation booking ends such a game on time first, and the action is
  refused with `game_not_in_progress`. A finished unrated copy goes to `games` (`game_id`), so the game is in both archives
  and can be reviewed. The beat task `remind_correspondence` (every 10 minutes) reminds the side to move once per
  deadline, `correspondence_rules.reminder_lead` before it (a day; 12 hours in one-day games), remembered in
  `reminded_deadline` (task 35.19). **Vacation:** `POST /correspondence/vacation` books whole days from now, at most
  `VACATION_DAYS_PER_YEAR` (14) per calendar year (table `correspondence_vacations`); the player's running deadlines move
  by its length (a deadline that has already passed does not move: that game ends on time) and a deadline that starts during it starts at its end (`correspondence_rules.deadline_after`).
- **Who may challenge.** Anyone may challenge anyone by name or open a challenge for all (invariant 7); a block in
  either direction refuses with `challenge_closed`. Notifications `correspondence_*` tell the opponent; the game page
  also polls while waiting. Games are casual (no rating).
- **Simultaneous exhibitions** (`src/services/simuls.py`, routes `src/api/simuls.py`, tables `simuls`,
  `simul_entries`; client `components/simuls/`, `/simuls`, `/simuls/:id`). Built on the same engine: a host opens a
  simul (2-30 boards, the host's colour), players join while it is open, the start creates one `correspondence_games`
  row per player with `simul_id` and no deadline (`days_per_move` NULL), and the boards are played on the main
  board like any correspondence game; beside it `chessboard/SimulBoards.tsx` shows every board of the simul live
  (`GET /simuls/{id}` every 3 s; `simulBoardRules.ts`: the host's next board to move, and a newer position of the board
  on screen makes it read its game at once). A board ends on the board, by resignation or by agreement (never on time); the simul is
  finished when its last board ends, the host's score is the sum over the boards. The host may end a running simul:
  every board still being played is drawn by adjudication (`POST /simuls/{id}/finish`, owner decision of 13.12.2026,
  task 45.17 B-6), so a vanished player cannot hold the host's only simul for good. One open or running simul per host;
  a block between host and player closes joining. The archive copy of a board has Site "Regence Simul".

### 4.9. Puzzles and trainers

- **Puzzles** (`src/services/puzzles.py`, `src/api/puzzles.py`). The solution is not sent to the client: the server
  stores which move the solver is on, checks every move and replies with the opponent's move. The solver's rating is
  Elo against the puzzle's rating. The source is the open lichess database (CC0), themes are labelled according to the
  `themes.py` registry (127 themes in 12 sections, description — `docs/RESEARCH.md#catalog-of-tactical-techniques-and-exercise-themes`). A guest (task
  23.7) solves by rating, the daily puzzle and theme training without an account: the browser sends a random id
  (`X-Guest-Id`, `frontend/src/services/guestId.ts`; `get_user_or_guest_id` in `src/api/deps.py`), the active puzzle
  lives in Redis under it, and nothing of a guest is written to the database (no rating, attempts or progress).
  The catalogue's counts per theme and stage and every theme's showcase come from the summary table
  `puzzle_theme_stats` (`src/services/puzzle_stats.py`, task 54.2), which an import or re-tagging marks stale as it
  writes and rebuilds at the end (the deploy rebuilds a summary still marked); while it is empty the same values are
  computed live. The full open database (≈4 million puzzles past the quality floor) is loaded by hand at the lowest
  priority (`scripts/import_lichess_puzzles.py`, DEPLOY.md), never at deploy; the monthly refresh (task 54.8,
  `src/services/data_refresh.py`, the `data-refresh` service, off until the owner turns its profile on) loads each new
  puzzle dump and rebuilds the evaluation base after checking Lichess's published SHA-256. The puzzle of the day is picked along the primary key
  (a date checksum points into the id range of the suitable puzzles), so neither grows with a database of millions.
- **The puzzle page's mode cards** (task 48.31, step 8): before the first puzzle the page lists its modes as cards
  (`components/puzzles/PuzzleModeCard.tsx`), and each mode that serves positions shows one it really serves, from the side
  that solves it: `GET /puzzles/previews` (`src/services/puzzle_previews.py`, a registry by mode code) gives the daily
  puzzle after the opponent's first move, the showcase of the path's first technique (`demo_puzzles`), the draw showcase
  "Save the game" serves (`goal_clause`), a generator exercise at level 1 new on every visit
  (`generated_drills.random_drill`), a "What is threatened?" drill at the player's stage (`defense_drills.preview`) and
  the player's next mistake due. The route only reads - no attempt, session, recent list or history is written - and a
  guest gets the guest modes'; a stored row that does not replay costs only its own card (logged). The client asks each
  time the cards come into view (not while a puzzle is on the board), so "My mistakes" shows the mistake due now, and a
  position that does not draw keeps the emblem. "By rating" and "Timed" show their emblem (every choice of their puzzle
  starts an attempt). Each card names what choosing does ("Start" or "Open", `MODE_ACTIONS` in `puzzleModes.ts`, the same
  table `chooseMode` follows), and the column of the cards widens from the board's width to up to 760 px, two cards to a
  row beside the side panel.
- **Own mistakes** (`personal_puzzles.py`): from the review of one's own games, with repetition after 1, 3, 7 and 21
  days.
- **Defence** (`defense_drills.py`), **generator exercises** (`drill_generator.py`, `generated_drills.py` — positions
  are built from a seed and verified by exhaustive search), **mating patterns** (`mate_course.py`, `mate_patterns.py`;
  the course overview gives each pattern's card the mate of its first demonstration, task 48.31), **puzzle books**
  (`puzzle_books.py`, task 48.45: the 13 books of `data/puzzles/books.csv.gz` in book order with the player's progress,
  unrated; client `components/puzzles/PuzzleBooks.tsx`),
  **"Guess the master's move"** (`guess.py`, position selection — `guess_selection.py`), **miniatures** and
  **"Recognise the structure"**.
- **"Plan in this position"** (trainer `position_plan`, 27.9): a prepared set `frontend/src/content/positionPlans.json`
  of master-game positions with three concrete plans (category + first move); the set is mined and checked by the
  engine offline (`scripts/dev/build_position_plans.py`), the client only shows it (`frontend/src/trainers/positionPlans.ts`,
  `components/trainers/PositionPlanQuiz.tsx`).
- **Endgame trainers against the tablebases** (task 14.4, levels and mating technique - 48.26): the School's endgame
  trainer (`frontend/src/content/endgames.json`) and the mating-technique trainer `/train/mating`
  (`frontend/src/content/matingTechnique.json` - classes with pools of verified positions, a random new setup each
  time; built offline by `scripts/dev/build_mating_pool.py`; its list shows each class as a position card previewing one
  of its setups, and the card opens that setup through the `setup` URL parameter) share `EndgamePlay`
  (`components/learn/EndgameTrainer.tsx`). The School's catalogue `/learn/endgames` shows each exercise once as a position
  card (`ui/PositionCard.tsx`: the diagram from the player's side, the task, a labelled button; owner request of 24.12) in
  three subsections: the must-know positions by stage (`content/mustKnow.ts`), more exercises by goal, and the studies to
  win and to draw. Each exercise carries its result for the player's side (`result`), read from the tablebases by
  `scripts/build_endgames.py`, which refuses a position of more than seven pieces (the tablebase lookup's limit); in a
  defence where the attacker starts the player's side is not the side to move, and `EndgamePlay` asks for the computer's
  first move before the player's (task 53.1). Every move is one `POST /analysis/tablebase` (`src/services/tablebase.py`,
  answers cached in Redis): the verdict on the player's move and the computer's reply at the chosen level - picked
  from the tablebase's move list by `src/services/endgame_opponent.py` (the best move with the level's probability,
  else another of the same result; no engine time). The mating trainer leaves the 50-move rule out (`ignore_fifty`).
  Review (task 53.2): a signed-in player's finished attempt at a School exercise, solved or not, is
  `POST /learn/endgame-reviews/{exercise_id}` and moves it in the player's schedule (`endgame_reviews`, a row a
  player and exercise; `src/services/endgame_reviews.py` over the pure rules of `endgame_review_rules.py`: back after
  1, 7, 30, then every 90 days, a miss back the next day, a solve before it is due changes nothing). Two attempts at
  once are applied one after the other (a conflict-free insert, then the row locked and read afresh; proved on
  PostgreSQL by `tests/integration/test_endgame_review_races.py`); at most 300 rows a player
  (`endgame_review_limit`). `GET /learn/endgame-reviews` lists it with the server's clock deciding what is due; the
  catalogue shows the exercises due now first and the exercise page the day the position comes back. The must-know
  minimum (`MINIMUM` in `content/mustKnow.ts`) is marked Essential, and each stage runs mates, pawn endings, rook
  endings, then the rest (a client data test holds the order). A solved exercise offers its pair
  (`content/endgamePairs.ts`): the same material from the other side - the weaker side's held draw after a win, the
  win after a held draw (a client data test holds each pair to one material and opposite results, and to one
  structure - rook's pawns, bishop's pawns, the bishops' colours - except the difference the pair names).
- **Trainers for vision, memory and calculation** are computed on the client (`frontend/src/trainers/`), the server
  stores the results (`src/api/trainers.py`, the `trainer_results` table); educational mini-games — `mini_games.py`;
  with a friend by link — the rooms of `mini_game_rooms.py` (Redis, polling once a second,
  `/train/games/room/{code}`). The list `/train` (task 48.31, step 7) shows each drill as a position card, in groups
  (`components/trainers/trainerPreviews.ts`: `TRAINER_GROUPS`, `TRAINER_PREVIEWS`). The preview is a position of the
  drill's own kind, dealt afresh on each visit: the drill's generator at level 1 with its board's marks, or one master
  game loaded on demand for the drills built from the games. The drills without a board show their emblem, and so do
  the library quizzes: a random library query on every visit would be too heavy.
- **Tests.** `puzzles_api`, `puzzles_data`, `themes`, `theme_training`, `theme_detectors`, `personal_puzzles`,
  `defense_drills`, `generated_drills`, `mate_course`, `mate_patterns`, `guess_api`, `guess_selection`, `trainers`,
  `mini_games`, `mini_game_rooms`, `miniatures`, `structure_quiz`, `position_plans`; browser — `e2e/puzzles.e2e.ts`,
  `puzzle-moves.e2e.ts`.

### 4.10. School, the Grand Course, the training plan

- **Lessons** are client data files: `frontend/src/content/lessons/*.json` (format — `format.ts`, validation —
  `validate.ts`, the course list — `courses.json`), components — `components/learn/`. The server stores only progress
  (`lesson_progress`). The legality of the lessons' moves is checked by a client test, the answers are checked against
  the engine by `scripts/verify_lessons.py`. The School page shows every lesson as a position card with the lesson's
  first position (`lessonPreview` in `format.ts`, task 48.31), so `validate.ts` refuses a lesson without any position.
  A progress row carries the moment the lesson was first completed
  (`completed_at`): the chess basics certificate (`/learn/basics/certificate`, `components/learn/BasicsCertificate.tsx`,
  rules — `content/basics/certificate.ts`, task 53.8) is earned once every basics section is completed and dated by the
  last of them. It and the tournament diploma share one award sheet (`components/ui/AwardFrame.tsx`); the certificate
  names only the nick.
  The glossary of chess terms (`/learn/glossary`, `components/learn/GlossaryPage.tsx`, task 53.15) is one registry,
  `content/glossary.ts`: a row per term with its part (rules, tactics, strategy, endgame) and the lessons and basics
  sections that teach it. A term that is a puzzle theme takes the theme's name and explanation (catalogue `themes.*`),
  so a term reads the same across the site; the others keep their texts in `content/glossaryTexts.json` (content of
  the lazy section, out of the first-load catalogue). The lesson player shows a lesson's terms under its steps
  (`LessonTerms.tsx`), each opening in place with a link to `#term-<id>` on the page.
- **The Grand Course** (`content/supercourse.ts`, concept — `docs/RESEARCH.md#the-big-course-a-single-study-program-design-15112026`): levels 0–5 by rank and
  branch; a course step leads into an already existing section. A "game with stops" step opens one master game of the
  classics collection (`{kind: 'classics', id}` → `/learn/classics/<id>`) and is credited by its `classics-<id>`
  progress record once the game is played to the end. A "demo" step (`{kind: 'classics', id, demo: true}` →
  `/learn/classics/<id>?stops=off`) opens the same game without questions and is credited the same way. Games of the
  collection are built by `scripts/build_classics.py`: from the champions' archive, or chosen ones from the game library
  (`--library <moves_hash>`) or a PGN file (`--pgn`) with stops found by the "Guess the move" selection. The collection
  page `/learn/classics` shows the games by century (`CLASSIC_ERAS`, `eraOf`) as position cards with the position of each
  game's first stop, from the side to move there (`firstStopPreview`, `content/classics/index.ts`, task 48.31).
  The course page `/learn/course` draws every module as a card (`content/courseCards.ts`, task 48.31): the diagram of its
  first step with a position (a lesson's first position, a basics section's first level, an endgame exercise's start
  from the solver's side; a click opens that step) and a button to the first step not done yet - Start, Continue, or Go
  through again for a done module; a topic without puzzles yet is skipped. Two cards stand in a row from a laptop width.
  Level exams — `level_exam.py`, diagnostics — `exam.py`.
  **Auto-credit:** `GET /learn/course-progress` (`src/services/course_progress.py`) collects what has been done against
  the standards (`lesson_progress` records, the `theme_progress` theme steps, `trainer_results` attempts, `exam_results`
  grades); the client (`services/courseProgress.ts`) matches it against the module's steps and closes the module by
  itself. Only modules without verifiable steps are marked manually.
- **Personal coach:** the skill map (`skills.py`), the daily warm-up (`workout.py`, the reminder is a beat task at 16:00
  UTC), training programmes (`content/programs.ts`). There are no new tables: everything is computed from data already
  collected. The skill map's endgame total is counted from the client's content (`endgame_steps`: every endgame trainer
  exercise and every school lesson whose id starts with `endgame-`), not written by hand. An exercise's progress record
  is the lesson `endgame-<id>`, or its own `progress` from `endgames.json` where that id is a school lesson's (task
  39.175: four exercises shared a lesson's record, so a passed lesson marked the exercise passed and a course module
  counted both steps as one); `tests/test_endgame_progress_ids.py` holds every exercise's record apart from every
  lesson's, and migration `e4b9c2d7a1f6` copied the completed shared records to the exercises' own.
- **Tests.** `learn_progress`, `course_progress`, `exam`, `level_exams`, `skills`, `endgame_progress_ids`, `workout`,
  `integration/test_endgame_progress_split_pg`; client —
  `courseProgress.test.ts`, `SupercoursePage.test.tsx`; browser — `e2e/course-library.e2e.ts`.

### 4.11. Openings

- **The opening table** (`openings.py`, data `openings.tsv`): an opening is identified by the position, so transpositions
  are recognised. The server sends the table's English names; the client shows them in the reader's language
  (`frontend/src/i18n/openingNames.ts`, task 54.4): a name splits at ": " and ", " into parts, each part comes from a
  per-language dictionary (`content/openingNamesUk.json`, a lazily loaded chunk), and a name with an unknown part stays
  English whole; a test holds every name of the table to a full translation. **The position index** (`position_index.py`): the first 30 plies of every finished game — into
  `position_stats` and `position_games`; library games — only into `position_library_games` (examples, no statistics).
  **The explorer** (`opening_explorer.py`) — moves from a position with statistics and masters' games: the archive and
  the public library collections; a duplicate (the same surnames and year) is shown once — as a library game. A library
  example carries its structure and theme marks (27.5); the client links them to `/library?structure=` / `?theme=`.
  **What people play** (tasks 54.6 and 54.7 for Chess960, stage 1 - measured, not shown yet): `people_stats.py` holds the rules of an
  aggregate "position → move → games by rating band and speed, and their results" over the Lichess open database (CC0),
  never storing raw games; `scripts/measure_people_stats.py` streams the head of one monthly dump and reports the speed
  and the size at several depths and prunings, or with `--build` counts it exactly into one file sorted by position
  through sorted runs on disk (`people_stats_store.py`) (figures: `docs/RESEARCH.md`, "What people play: one month measured").
  `people_stats_store.PeopleStatsFile` reads a built file (binary search over a read-only mmap; a stored move not legal
  in the asked position is a key collision and is dropped); when `PEOPLE_STATS_PATH` names it, the explorer's answer
  carries `people` - the moves people played with counts and results, filtered by `people_bands` / `people_speeds`
  (off - `null`; the client does not show it yet). The file is opened once per process and reopened within a minute
  when a rebuild replaces it (`mapped_file.py`, shared with `eval_store.py`). Building it for all games waits for the
  owner (decisions, section 27). The Chess960 aggregate (`--variant chess960`, all months in one file) is named by
  `PEOPLE960_STATS_PATH` and answered by `POST /analysis/chess960-explorer` (a setup 0-959 and Chess960 UCI moves;
  `opening_explorer.explore_chess960`, under the fair-play rule and the engine position guard like the opening
  explorer; the client does not show it yet).
- **The repertoire** (`repertoire.py`, `repertoire_drill.py`, `repertoire_deviations.py`, `repertoire_starters.py`):
  one's own lines as a graph of positions, scheduled repetition by SM-2, playing against the repertoire, review of
  deviations in a played game.
- **Tests.** `opening_explorer`, `explorer_library`, `people_stats`, `people_stats_store`, `position_index`, `repertoire`, `repertoire_drill`,
  `repertoire_deviations`, `repertoire_advanced`.

### 4.12. Archive, library, viewing, import

- **The champions' archive** — historical games from PGN (`src/db/seed.py`); their players are stored in `users` with
  the `is_bot` flag and without `username_key`. A champion's own file is read once and recorded in `archive_loads`
  (task 29.3: games against other champions come from their files, so "has games" does not mean "loaded"); games are
  matched by players and moves, so a game present in two files is stored once. **"Watch"** (`src/api/watch.py`): games in progress, the archive with
  filters, "Game of the day", "fun collections" (`collections.py`, the table is filled by
  `scripts/build_collections.py`).
- **The game library** (`library.py`): a tree of collections, visibility (public, owner's, service). On import only the
  headers and the main line are taken — comments and variations from editions are not. Before the import the owner's
  folders are put into one house style once (`pgn_normalize.py`, run by `scripts/normalize_library.py`): Seven Tag
  Roster plus Elo and ECO, players as "Surname, Given names" unified by `data/library/players.json`, dates
  "YYYY.MM.DD", headers in Latin letters only, duplicates dropped. Pawn structure markup —
  `pawn_structures.py`; theme marks (tactics that won material, from the mentor's static motif detector, no engine) —
  `game_themes.py`, column `library_games.themes`, filter `theme` of `GET /library/games`. The rules for working with materials — `docs/RESEARCH.md#review-of-the-owners-study-library-15112026`, annotations —
  `docs/RESEARCH.md#library-game-annotations---design-task-274`.
- **Import of one's own games** from lichess and chess.com (`game_import.py`): by nickname through open APIs or by
  pasting PGN; the opt-in daily import (`game_import_schedule.py`, table `import_subscriptions`, the hourly beat task
  `import_subscriptions`) fetches the player's new games once a day. Ordinary chess and Chess960 are imported: a
  Fischer game is stored with `Variant "Chess960"`, reviewed by the engine in 960 mode, replayed by the server for the
  960 viewer (`GET /imports/games/{id}/chess960`, page `/import/game/:id/960`, `Chess960Archive`), and gives personal
  puzzles only from positions without 960 castling rights (`personal_puzzles.readable_as_standard`).
- **Tests.** `library`, `library_text`, `library_annotations`, `pawn_structures`, `game_themes`, `cbh_reader`, `watch`,
  `game_import`, `game_import_schedule`, `pgn_normalization`.

### 4.13. Social

- **Players and notifications** (`src/api/social.py`, `notifications.py`): search, follows, a challenge to a game, the
  notification centre (a database record and delivery to open tabs over the WebSocket).
- **Avatars** (18.4, 48.30; pure `src/services/avatars.py`, client `config/avatars.ts` + `components/PlayerAvatar.tsx`,
  the settings' picker `components/AvatarPicker.tsx` in the lazy settings chunk):
  a picture bundled with the site - a piece of a free piece set or an illustrated portrait
  (`public/assets/avatars/<set>/`, drawn once by `frontend/scripts/build-avatars.mjs`) - on one of eight colours. The
  profile stores the code (`users.avatar`, `PATCH /profile/me/settings`); the server accepts only registered codes, and
  `tests/test_avatars.py` keeps both registries and the files in step.
- **Status dot** (44.1, `presence.py` + pure `presence_rules.py`; `GET /social/presence`): online / playing / offline
  for up to 100 names in two Redis round trips (`connection_manager.online_among`, `game_state.active_games_of`); a child
  is seen only by the players the child follows, `users.show_presence` off hides the dot from everyone else. Client -
  `services/presence.ts` (one batched store, polled every 30 s while the tab is visible) and `components/PresenceDot.tsx`
  (`NameWithStatus` binds a dot to its name in running text: the lobby, the game chat, the Watch page, a match board);
  every signed-in tab opens the WebSocket in `App.tsx`, which is what makes a player online.
- **Friends** (44.13, `/friends`, `components/social/FriendsPage.tsx`): the follow list `GET /social/following` with the
  avatar and its status dot, one's personal score against each player (`head_to_head.py`: wins, draws and losses over the
  finished games between the two, one grouped query over `games`), a name filter in the browser and "Challenge" - the
  profile's route intent, so the hall asks the terms (44.14).
- **Direct messages** (`direct_messages.py`), **the feed** (`feed.py`), **attachment cards** (`attachments.py` — the
  server checks the link and stores a snapshot of the data as of the moment of sending). A conversation with a child who
  turned kid mode on later and does not follow the viewer leaves the viewer's list and unread count (task 39.163).
- **Nicknames** (`username_policy.py`, 30.11): a name is split into words (`_`, `-`, camelCase) and refused
  (`username_offensive`) when a word is an insult of the message dictionary or a refused word, or the glued name hides a
  strong root (slurs, obscenities, hate symbols); harmless carriers (Scunthorpe, Therapist, Nigeria) are allowed words. A
  staff word as a word of the name ("Admin_Bob") makes it reserved. Edgy and self-ironic names stay free; the dictionary
  is `username_lexicon.txt`. Applies to registration, Google sign-up and workshop opponent names.
- **Look-alike names** (`src/core/name_skeleton.py`, 35.13): a name is NFKC-normalised; its skeleton (case folded,
  Cyrillic letters that look Latin replaced with them) is stored in `users.username_skeleton` by the model, and
  registration refuses a name whose skeleton another row already has (`username_confusable`) or a reserved word
  has (`username_reserved`) - so a wholly Cyrillic "Coco" cannot pose as the Latin one.
- **Who may reach whom** (`contact_rules.py`, 02.12): one rule set for invitations - a block either way closes
  direct and correspondence challenges, simuls and clubs (`challenge_closed`); a personal invitation to or from a child
  in kid mode needs the child to follow the other player. Direct challenges (`direct_challenge.py`) have their own limits
  per sender and per target (`too_many_challenges`).
- **Respectful communication** (`civility.py`): a dictionary filter before sending, holding, quotas for beginners and
  offenders. The automation only files requests — the moderator decides (`moderation.py`, the `/moderation` page). The
  game chat is not stored in the database; its free text is kept two days in Redis (`game_chat_log.py`) so a report on
  a chat message is checked against what the player really wrote (`reports.message_verified`, task 39.14), and a player
  who opens the game again (a reload, a lost connection) gets the chat so far from the same copy (`chat_history`, task
  44.8; quick phrases are kept as codes). A
  penalising decision (warn, chat ban, hide) sends the player a statement of reasons (`moderation_action`: what, about
  what, why) with a link to disagree; the appeal (`decision_appeal`, within 180 days) is reviewed by another moderator,
  who overturns it (the ban is lifted, a hidden post returns, the decision stops counting) or keeps it (EU DSA arts. 17,
  20). A decision on a text also closes the other open reports about it, stamped with the same time, and an overturn
  overturns them with it (task 39.166). The statement carries the moderator's note; setting or removing the fair-play mark sends `fair_play_flag` with
  the note; a player files at most 20 reports a day (`too_many_reports`, task 36.5).
- **Top boards and a player's games** (task 48.34, `arena_live.py`; routes `GET /arenas/{id}/boards` and
  `GET /arenas/{id}/players/{username}`, client `arena/ArenaTopBoards.tsx` and `arena/ArenaPlayerCard.tsx`): under the
  chat of a running arena, the `TOP_BOARDS` games in progress whose players stand highest (by the better score, then the
  sum), each with its position, last move and both clocks read from the live game state in Redis; the page reads them
  every 3 s over HTTP (a WebSocket watches one game per user; its own request limit `RATE_LIMIT_ARENA_BOARDS`, so a
  class of guests on one address does not use up the arenas section; the database reads end before Redis is read), shows
  only the latest answer and hides the boards after `BOARDS_FAILURES_TO_HIDE` failed reads; a click spectates on the main board. A click on a
  name in the table opens that player's games in the arena: opponent, colour, outcome, points, berserk. Kid mode: a game
  with a child hidden from the viewer, or with a player the viewer blocked or who blocked them, is not among the boards;
  the card of a hidden child is `arena_player_not_found`, and a hidden child as an opponent is masked like a table row.
- **Tournament chat** (`arena_chat.py`, routes `GET`/`POST /arenas/{id}/chat`, client `arena/ArenaChat.tsx`): one
  conversation per arena (divisions share the root's), a Redis stream `arena_chat:{root}` of the last 100 lines for two
  days after the last one; the stream entry id is the line id and the poll cursor, so a late line is never skipped.
  Participants write (rate-limited, civility filter, chat ban; one who left still writes, one the organiser of a custom
  tournament removed only reads, `events.removed_from`); a child gets no chat; a block hides the other side's
  lines; a report on a line is checked against the stream (`moderation.report`, context `arena:<id>`).
- **Joint review** (`study_room.py`): a room in Redis, the host controls the board; a session saved as a lesson is a
  club material (`study_materials.py`, table `study_materials`: at most `MAX_MATERIALS` per owner, task 39.240). **Teams and the league**
  (`league.py`): a season is a calendar month, points are for games between players of different teams. The standing
  of a season is cached in Redis with the league's version (TD-36, `league:standing:<season>`, 300 s): a rated game
  between two teams and every roster change raise the version after their commit, so the table is never older than
  the last such commit; Redis down - computed on every request.
- **Sign-in with Google** (task 23.4; `google_oauth.py`, routes `src/api/oauth.py`, table `oauth_identities`; client
  `services/oauth.ts`, `auth/GoogleSignupModal.tsx`, `auth/ConsentFields.tsx`, `settings/SignInMethodsSection.tsx`).
  OpenID Connect code flow with PKCE, state (Redis + a Lax cookie) and nonce; the ID token is verified by Google's JWKS
  (audience, issuer, expiry). A known identity signs in; a verified e-mail equal to a player's confirmed e-mail links that
  player, unless the player is linked to another Google account (refused `oauth_other_account`, task 39.226); otherwise a sign-up form asks for the name and the consent by the same rules as a password registration
  (`registration.py`, shared); once the account is committed both sign-up routes take the same step,
  `src/api/signup.py` `review_new_account` (the ban evasion review, task 39.119; guard `tests/test_signup_channels.py`).
  The callback sets the refresh cookie and returns to the page. A change of the sign-in secrets (the password changed
  or reset, the confirmed address replaced or unlinked) unlinks Google (`forget_identities`, task 39.117, owner
  decision 22.12.2026; not on a guardian-code account unlinking its address, whose Google-made child knows no
  password), and a link by the address is made under the player's row; taking the address back is what closes an
  intruder's Google for good. Off while
  `GOOGLE_OAUTH_CLIENT_ID`/`_SECRET` are empty (`/beta/config` says `google_sign_in`).
- **Sign-in with Lichess** (task 55.2; `lichess_oauth.py`, the part shared with Google `oauth_flow.py`, the same routes
  and table, `/auth/oauth/{provider}/...`; client the same files plus the "Continue with Lichess" button in
  `AuthModal.tsx`; mini-spec - `docs/RESEARCH.md`, "Sign-in with Lichess: mini-spec"). OAuth2 code flow with PKCE and
  no scope: the token gives the Lichess `id` (the identity's subject) and is revoked at once, never stored. A known
  identity signs in; otherwise the same sign-up form (no e-mail). There is no link by e-mail: the signed-in owner links
  Lichess from the settings (`POST /auth/oauth/lichess/link`, after the password or a child's guardian code -
  `account.check_account_owner`, so a stolen session cannot add a way in), and the callback links under the player's
  row only while `token_version` is unchanged. Unlinking counts the other ways in under the same row lock. One Lichess account per player (unique keys); unlinking keeps another way in (a
  confirmed address or another provider); a change of the sign-in secrets unlinks every provider. A 429 pauses the
  start for a minute (`oauth_busy`). Off until `LICHESS_OAUTH_ENABLED` (`/beta/config` says `lichess_sign_in`).
  A new Lichess account turns on the daily import of the player's Lichess games with the confirmed user name (task 55.3,
  `game_import_schedule.subscribe_verified`, in a savepoint); a link does not (an existing account's own choice, and a
  link returns after every password change). The owner's funnel by sign-up method (task 55.4): `oauth_flow.link`
  writes `signed_up_google` / `signed_up_lichess` into `product_events`; `product_metrics.build_report` and
  `scripts/product_metrics.py` count per method the sign-ups, those who played or solved, and the day-7 returns.
- **Coaching clubs** (`clubs.py`, pure rules `club_rules.py`, routes `src/api/clubs.py`, client `components/clubs/`,
  `/clubs`, `/clubs/join/:code`, `/clubs/:id`; task 25.3, free for everyone). A coach leads up to 5 clubs; students join
  with the invite link (an 8-character code the coach may replace), up to 60 per club; the coach is told
  (`club_joined`). A child does not lead a club or create a team (task 39.162: `club_kid_mode`, `team_kid_mode`); a
  club whose coach turned kid mode on later leaves the catalogue and its public page. Its card hides the coach's name
  and description from the players the child does not follow, and its page hides the homework's title and note from them
  (`text_hidden`). Its invite code, like a guardian's confirmation, lets in only those the child follows.
  A child in kid mode joins only with a guardian's consent (task 36.2b): the membership is pending
  (`club_members.pending_guardian`), a one-time link goes to the account's confirmed address (`email_links`, purpose
  `club`, `CLUB_CONSENT_TTL_S`) - on an account with a guardian code only that code binds or changes the address, and a
  child's Google address is not recorded at sign-up (task 39.2), so the letter reaches the guardian, not the child; the coach sees and hears nothing until `/clubs/guardian` confirms it.
  At that answer the club must still take the child by the join's rules - places, no block either way (task 39.167),
  not a coach who became a hidden child - or the link is refused and stays usable; the coach's check is not asked again.
  Kid mode turned on for a student already in clubs puts every membership back on the guardian's consent, whoever the
  coach (task 39.165: `clubs.hold_for_kid_mode`, in the switch's transaction; a join at that moment reads kid mode under
  the player's row lock). The letters go to the address the switch left, or, when a guardian code set with it forgot that
  address, once the guardian confirms their own (`clubs.ask_guardian_for_pending`, also called by `/account/email/verify`).
  The player's list shows the waiting memberships apart (`GET /clubs` `pending`, task 39.173), and
  `POST /clubs/{id}/rejoin` acts on the player's own one: in kid mode a new letter, whoever the coach; with kid mode off
  the membership becomes real. It never adds a membership. The join locks the membership row after the player's row,
  so a parallel withdrawal waits instead of failing it. **The table for the club's own website** (task 41.34,
  `club_table.py`): the coach makes a key (`clubs.table_key_hash` keeps only its SHA-256; shown once, replace/revoke), the
  site asks `GET /api/v1/public/clubs/{club_id}/table` with `X-Club-Key` and gets names, the four ratings and the games
  and W/D/L of 30 days; a child is in it only with `club_members.table_consent_at` - the guardian's e-mailed link
  (`email_links` purpose `club_table`, `/clubs/table-consent`); no key, a wrong key or an unknown club - one 404. A homework is a title, a note, an optional due date and up to 12 exercises from the programmes and
  the Grand Course (`content/homework.ts`, the `Activity` kinds with an outcome); the students are told
  (`club_assignment`); a club gets at most 10 a day (`club_rules.ASSIGNMENTS_PER_DAY`), and a deleted one still counts:
  the coach's (or a moderator's) delete empties the row and stamps `deleted_at`; the club's next delete purges such rows
  once outside the day (task 39.248). The title stays in the notifications already sent. The coach's progress table stores nothing new: per student the ratings, the games of the last 30
  days and the course facts of `course_progress.summary`, matched to the homework by the client's `activityDone` — the
  same norm as the Grand Course. A club is seen only by its coach and students; a block closes joining. Club pages
  (task 26.2): the coach may list the club (`clubs.listed`) — it shows in the public catalogue (`GET /clubs/catalog`,
  open to guests), anyone sees its public page (the card only) and a signed-in player joins without the code
  (`POST /clubs/{id}/join`); members, homework and progress stay inside.
- **Achievements** (`achievements.py`) — only for real results, computed from data already available.
- **Supporting the project** (`sponsors.py`, routes `src/api/support.py`, page `/support`; task 25.4): no paid plans —
  the ways to support (platform links, crypto wallets) come from the `SUPPORT_METHODS` setting; a player's claim (the
  way and a transaction id or platform name) goes to the moderators' queue as `reports.kind = sponsor_claim`, and the
  decision `grant_sponsor` sets `users.sponsor_since`. The badge - the patron's gold wreath with the monogram R
  (`SponsorBadge`, the ring of `PlayerAvatar`) - gives nothing in play.
- **Marks after a name** (`player_marks.py`, 01.12): `sponsor` and `podium` - the best prize place (1-3) of the last 24
  hours in an arena, a Swiss or a tournament against the masters (`arena_awards`, `tournament_players.place`), drawn as a
  gold, silver or bronze cup in a green wreath (`PodiumCup`). One batch of queries per list (`of_users`); the game
  payloads carry `white_/black_sponsor` and `white_/black_podium` (`pair`: `match_found`, spectating, `my-active`).
  `PlayerMarks.tsx` draws the row (cup first, then the wreath) in the profile, the leaderboard, the search, messages,
  the feed and the game's player bars.
  Claims and the badge are in the export and are erased with the account.
- **Activity calendar** (`activity.py`, 01.12): a profile's year of days - finished games by UTC day for everyone, the
  days the player was on the site (`product_events`) only for the player; `GET /profile/{username}/activity`, client
  `components/profile/ActivityCalendar.tsx` with the pure layout of `activityGrid.ts`.
- **The profile's new header** (task 44.2, variant A of the owner's choice): `components/profile/ProfileHero.tsx` - a
  cover, a big avatar with the status dot, the club title (`title` of `GET /profile/{username}`, the rule of
  `achievements.title`), the social actions, a line of totals and `RatingCards.tsx` (each time control's rating with its
  change and line over the latest 20 games: `useRatingTrends`, the pure `ratingTrend.ts`). It stands next to the old
  header behind `/profile/<name>?look=new` until the owner compares them (rule 9).
- **Tests.** `social`, `direct_messages`, `feed`, `civility`, `moderation`, `study_room`, `league`, `achievements`,
  `sponsors`, `clubs`, `club_rules`.

### 4.14. Languages, appearance, the phone app

- **Two languages** (en, uk; owner decision of 23.11.2026, `CLAUDE.md`). Not a single player-facing string in the
  server code or in component markup: the server returns codes, the client returns texts from the catalogs. This is
  checked by the tests `language_policy` (no Russian anywhere), `error_codes`, `bot_content_keys` and the catalog tests on
  the client (identical keys and parameters in both languages).
- **Dates and numbers** become text only in `frontend/src/i18n/format.ts` (task 49.10): a screen names a style of the
  `DATE_STYLES` registry (`useI18n().date(value, style)`, `.number(value)`), and the text follows the site's language, not
  the browser's. The guard `tests/test_date_format_guard.py` fails on `toLocale*String`, `Intl.*Format` or `date-fns`
  anywhere else in the client.
- **Appearance:** site skins - the colours of every page (owner decision 14.12.2026: "classic wood", the palette before
  13.12.2026, is the default; task 48.21 brought the choice to thirteen, seven of them style skins with their own
  heading face and corners): `data-skin` on `<html>` from `config/siteSkin.ts`. The token values of every skin and the
  style skins' faces are one lazy chunk (`styles/siteSkinAssets.ts`: `styles/siteSkins.css` and the `@fontsource-variable`
  faces), loaded only for a skin other than the default, and the first render waits for it; `index.css` keeps each
  skin's room colour. The picker is `components/settings/SiteSkinSection.tsx`; the choice is kept in localStorage
  `regence_site_skin`.
  Boards, piece sets, theme bundles, backgrounds, sounds (`frontend/src/config/boardAppearance.ts`,
  `themePresets.ts`, `services/soundEngine.ts`). Every asset has a free licence and an entry in `ATTRIBUTION.md` (test
  `assets_licensing`).
- **Installation on a phone:** a service worker and a manifest (`services/pwa.ts`, `public/sw.js`).
- **System notifications (Web Push, task 24.2):** `src/services/web_push.py`, routes `src/api/push.py`, table
  `push_subscriptions`, the Celery task `send_web_push`; client `services/push.ts`, `services/pushTexts.ts`,
  `settings/PushSection.tsx`. A delivered notification of `PUSH_KINDS` (correspondence, simul start, club homework and
  joining, a post comment) is queued and sent, encrypted and VAPID-signed, to the player's subscribed browsers; gone
  subscriptions (404/410) are deleted. The message has no text: the service worker fills the templates of the player's
  language stored by the client (`PUSH_TEXTS` — the same registry the bell uses) and stays silent while a tab is visible.
  Off while `WEB_PUSH_PRIVATE_KEY` is empty (`DEPLOY.md` 8g).

### 4.15. System monitoring and the beta

- **"My week"** (`src/services/weekly_summary.py`, `GET /workout/week`): the results of 7 days by games, puzzles and
  days of activity, and advice as a code; client — `components/WeekSummaryCard.tsx` under the warm-up plan.
- **The timed-run leaderboard** (`src/services/puzzle_leaders.py`, the `puzzle_timed_scores` table): the weekly standing
  and records (`users.puzzle_best_3/5`), `GET /puzzles/timed/leaders`; filled in `puzzles.finish_run`.
- **The violations summary** (`src/services/moderation_report.py`, `GET /moderation/summary`, moderator only): reports
  over 30 days by kind and decision, the queue, offenders, frequent complaints; client —
  `components/social/ViolationsSummary.tsx`. Its anonymous public counterpart (DSA arts. 15, 24, task 36.5):
  `transparency()`, `GET /moderation/transparency?days=30|365` without sign-in — notices by reason, automated requests,
  decisions, objections filed and upheld, the median time to a decision; client —
  `components/social/ModerationTransparency.tsx` on the `/transparency` page.
- **Alerts** (`ops/prometheus/alerts.yml`): Prometheus rules on the metrics of `observability.py` (including the length
  of the Celery queues `regence_celery_queue_length`), connected at deployment (`DEPLOY.md`, section 6). Each rule
  has `runbook_url` pointing to its runbook in `DEPLOY.md` ("Runbooks", task 35.17; guard `tests/test_alert_runbooks.py`).
- **Logs** (`src/core/logging_setup.py`, `src/api/client_errors.py`, `scripts/trace_logs.py`; client —
  `services/breadcrumbs.ts`, `services/clientErrors.ts`): JSON lines with the context `request_id` / `user_id` /
  `game_id`, an end-to-end request number client ↔ API ↔ worker, page reports of errors and reloads with a trail of
  events.
- **New releases** (`frontend/src/services/releaseCheck.ts`, `staleBundle.ts`): an open tab checks whether index.html names
  a newer entry script (tab shown again, every 10 min) and reloads quietly outside a live game; a lazily loaded part
  removed by a release reloads the page once (task 41.31, 41.35) - but only when the page needs it now: a page, a window
  or an optional block (through their boundaries), the chosen or starting language, the site skins' styles
  (`reloadIfStaleChunk`), or a failed import nobody handled. A chunk fetched ahead of need (the sign-in window for a
  guest, the celebration, the after-game cards) only logs its failure, and Vite's own `vite:preloadError` is left to the
  caller, so an import never resolves with no module (task 39.176). Windows loaded on demand (sign-in, Google sign-up, new
  terms, problem report, and the tournament celebration on the board, which `TournamentGameBar` fetches as soon as it
  shows) are `components/ui/lazyWindow.tsx` under `WindowErrorBoundary`: a chunk that fails to download
  is a message with "Try again" (a fresh import) and "Close", never a blank client (task 39.69); both boundaries handle a
  caught error through `services/renderErrors.ts`. An optional block in a chunk of its own (the "Club coach" cards of the
  game result, which the board fetches as a game starts; the board's X-ray layer, `xray/lazyXrayOverlay.ts`, fetched as
  soon as an X-ray mode is on) is `components/ui/lazyOptional.tsx`: a chunk that fails to
  download leaves nothing in its place - as when the block's own request fails - and is reported the same way; an error
  in the block's code goes up to the page's boundary.
- **Page translators** (`frontend/src/services/translateGuard.ts`, installed in `main.tsx` before the first render): the
  browser's automatic translation replaces text nodes React still holds; the guard keeps `insertBefore` /
  `removeChild` from throwing on such nodes, so a translated page keeps working instead of going blank (task 41.22).
- **Errors and metrics** (`src/core/observability.py`): Sentry when `SENTRY_DSN` is set (every event first passes
  `src/core/privacy_scrub.py`, the page's — `services/sentryScrub.ts`; the log lines are masked by the same rules,
  task 41.12), Prometheus metrics at
  `/metrics` (not published externally). **Product metrics** without third-party trackers (`product_metrics.py`, the
  report — `scripts/product_metrics.py` and, for the moderators, the panel on `/moderation`, `GET /moderation/metrics`;
  both take the same `product_metrics.summary`). **Transparency:** the bot calibration logs and the open API
  (`src/api/public.py`) with its own OpenAPI 3 document `/api/v1/public/openapi.json`, served in production too
  (task 38.2), linked from the transparency page.
- **The beta** (`beta.py`): invitation codes, "Report a problem", the weekly summary.
- **Tests.** `observability`, `product_metrics`, `public_api`, `beta`, `deploy_config`.

### 4.16. Custom tournaments (sprint 47)

- **What.** Any player organises a tournament (owner decisions of 10.12.2026; the concept, the wizard and the stages -
  `docs/owner-decisions/README.md`, section 15). Switched on by the owner on 15.12.2026; `CUSTOM_EVENTS_ENABLED`
  stays as a kill switch: while it is off, `/events` answers `events_off`.
- **How.** An `events` row (organiser, name, description, audience, participant cap) over an arena row of its own: the
  games, clocks, points and Swiss rounds are the arena engine's (4.8). The site's schedule only touches arenas with a
  schedule key; the site's arena lists, the monthly league and the site's trophies leave custom ones and their
  divisions out (`arena.site_arena()`).
- **Who may organise** (`event_rules.py`, pure rules): anyone without the fair-play flag; the limits grow with the games
  played (rated games plus club-ladder games): 0-19 games - one tournament ahead, 16 players; 20-199 - three, 64;
  200+ - five, the format's cap (arena 500, Swiss 256); at most 10 new tournaments a day (counted from the tournaments
  created, so a refusal does not use up the day). The organiser's row is locked and read afresh while they are counted (`tests/integration/test_event_races.py`).
- **Who may enter** (task 47.2, `events.AUDIENCE_CHECKS`): open - anyone; club - its coach and confirmed students
  (a club tournament is announced by the coach, who gets at least the second level); team - the league team's members;
  invited - the players of `event_invites` (usernames, up to the level's cap); code - whoever gives `entry_code`. Never
  by strength (rule 7); the organiser always may; the fair-play flag still refuses. `POST /events/{id}/join` checks the
  audience and joins the arena with `admitted=True`: no divisions, the cap counted under the arena's root lock
  (`event_full`); the site's `/arenas/{id}/join` refuses a custom tournament (`event_entry_only`).
  The card tells a signed-in viewer `joined`, `may_enter` (entering would work now) and `needs_code`; the club or team
  id only to those the audience lets in, the code only to the organiser.
- **Rounds of a custom Swiss** (task 47.4a): optional check-in (`checkin_minutes` before the start; round one pairs only
  those who confirmed, `POST /events/{id}/check-in`), late entry while the current round is at most `late_rounds`
  (default half the rounds; paired from the next round), leaving (`POST /events/{id}/leave`): before the start the seat
  is freed, after it `arena_players.withdrawn_at` - no new pairing, the results stay; entering again while entry is open
  brings the player back. Task 47.4b: a requested bye (`POST /events/{id}/skip`, the next round, half a point, at most
  two), withdrawal after two no-shows in a row (`arena_players.missed_in_row`, custom tournaments only), and the
  organiser's pause between rounds (`events.round_gap_s` up to 30 minutes; `arenas.next_round_at`, opened by the
  minute's beat task).
- **Tie-breaks of a custom Swiss** (task 47.3b, FIDE C.07; `src/services/tiebreaks.py`, pure): Buchholz cut 1,
  Buchholz, Sonneborn-Berger, wins, direct encounter (only when every pair of the tied group has met). The organiser
  sets their order in the wizard (`events.tiebreaks`, codes joined by commas; checked by `event_rules.check_tiebreaks`,
  `event_tiebreaks_invalid`; none chosen or stored - `DEFAULT_ORDER`). Opponents' points count every opponent who
  played, a bye counts as a virtual opponent with the player's own points. `arena.ranked_with_tiebreaks` puts them
  between points and performance and returns their values; the results rows carry `tiebreaks`, the table shows a column
  each. A site arena or Swiss keeps its own order.
- **Lists and the organiser** (task 47.5a): `GET /events?scope=open|for_me|mine` (open - anyone may enter; for_me -
  the club, team and invitation tournaments that let the viewer in, never a code one; mine - organised or entered,
  30 days back); `POST /events/{id}/cancel` before the start. Notifications `event_invite` and `event_cancelled`
  (push too) carry the title only. The organiser's name is masked like any hidden child's; a child organises without
  free text - no description, the name is the server's ("♞ 3+2", never the nickname); a masked organiser's id is
  hidden too. A cancel re-reads the tournament under the arena lock, and arena.join refuses a finished (cancelled) one
  under its root lock. A cancel also deletes the start reminders; "remind me" on a cancelled one is refused
  (`arena_finished`) and the reminder pass skips a finished arena (task 39.233).
- **The organiser's log and removing a player** (task 47.5c; section 15.7): `event_actions` records announced,
  cancelled and removed (with a reason code from `REMOVE_REASONS`, never free text) in the transaction of the action.
  `POST /events/{id}/remove` takes the entry id from `GET /events/{id}/players` (the organiser's list; an entry id,
  never an account id, so a hidden child's id does not leak) - before the start the seat is freed, after it the player
  is withdrawn and keeps every result; the player is told (`event_removed`, push too) and entry refuses them
  (`event_removed`), asked under the arena row lock that removal holds. `GET /events/{id}/log` is for the organiser,
  whoever entered and a removed player (`event_log_closed` otherwise); hidden children's names are masked. Task 47.5e:
  a player the site withdraws after two no-shows (`arena.on_game_finished`) is logged as `withdrawn` (no actor, reason
  `no_show`, same transaction); unlike `removed` it does not bar a return.
- **Pairs kept apart** (task 47.3c; sections 15.2 and 15.4): the organiser of a Swiss keeps up to
  `event_rules.FORBIDDEN_PAIRS_MAX` (10) pairs of entries apart - `POST /events/{id}/forbidden-pairs` and
  `.../forbidden-pairs/remove` with two entry ids from the organiser's list, which returns them as `forbidden_pairs`.
  Stored in `event_forbidden_pairs` (smaller entry first; an entry deleted before the start takes its pairs by the
  foreign key cascade). Never with the organiser's own entry (`event_pair_self`: an organiser who plays does not choose
  whom to avoid); an arena has none (`event_pairs_swiss_only`). Counted under the arena row lock, so two requests at
  once keep the limit. The log records `pair_forbidden` / `pair_allowed` without names; a tournament takes at most
  `PAIR_CHANGES_MAX` (30) such changes (`event_pairs_changes`), so the log the players see cannot be flooded. When a
  round opens,
  `arena._pairs_to_avoid` turns these pairs and every block inside the field (`contact_rules.blocked_pairs`, either
  direction) into seats to avoid - criterion 0 of `swiss_pairing.py`, above a rematch, so such a pair still meets when
  no other complete pairing exists. A site Swiss is unchanged.
- **Client** (task 47.5b): `/events` (tabs open / for me / mine), `/events/new` - the wizard (presets, five steps: the
  event, who plays, the format, the time control, the review in plain words; a child gets no text fields), `/events/:id`
  - the page (entering with a code, check-in, a requested bye, leaving; the organiser's code, cancel, the list of
  players with removal and the log, task 47.5c; a Swiss's pairs kept apart, task 47.3c). The games and
  the table are the arena page, which sends a player of a custom tournament to its page (`event_id`). The menu item
  ("Play" group) appears only while the flag is on: `GET /beta/config` carries `custom_events`, and `navGroups`
  hides an item whose `feature` the server has not switched on (task 47.5d). `frontend/src/components/events/`,
  `services/events.ts`, `services/eventWizard.ts`.
- **Files.** `src/models/event.py` (`events`, `event_invites`, `event_actions`, `event_forbidden_pairs`),
  `src/services/event_rules.py`,
  `src/services/events.py`, `src/services/tiebreaks.py`,
  `src/api/events.py`.
- **Tests.** `events`, `event_entry`, `event_rounds`, `event_lists`, `event_organiser_log`, `tiebreaks`,
  `event_forbidden_pairs`, `swiss_pairing`,
  `integration/test_event_races`, `integration/test_event_remove_race`.

## 5. Background and scheduled tasks

The tasks — `src/worker/tasks.py`, the queues and the schedule — `src/worker/celery_app.py`.

| Task | Queue | When |
|---|---|---|
| `analyze_game`, `analyze_imported_game` | `analysis` | after a game finishes or an import |
| game position index | `analysis` | after a game finishes |
| `simulate_tournament_game` | `simulation` | bot games in a tournament |
| `workout_reminders` | `analysis` | beat, once a day at 16:00 UTC |
| `bot_selfplay` | `simulation` | beat, every 6 hours |
| `arena_reminders` | `analysis` | beat, every minute |
| `legends_week_start` | `analysis` | beat, Monday 08:11 UTC |
| `expire_correspondence` | `analysis` | beat, every 10 minutes |
| `remind_correspondence` | `analysis` | beat, every 10 minutes |

Enqueueing a task from the API does not wait for the broker (`src/services/task_dispatch.py`): the game result is
broadcast at once, and if the broker is unavailable the review can be computed later with a button on the game page.

## 6. The client

- `frontend/src/App.tsx` — the header, the account menu and all routes (about 60 of them). Pages are lazy chunks
  (`React.lazy`, task 36.6), the board too (task 48.10): opened on `/` or an invitation link, its download starts on
  the first render alongside the restore of sign-in; any other first page fetches it - and a guest's sign-in window -
  once that page is shown (`PageShown` inside the routes' Suspense) and the browser is idle. The first load is budgeted
  in CI (`npm run size`, `frontend/scripts/check-bundle-size.mjs`).
  The logo (emblem and wordmark) is `components/brand/Logo.tsx`; the favicon and app icons are the same emblem. The
  knight and the laurel are shared drawings (`components/brand/knightShape.ts`, `laurel.ts`) used by the emblem script,
  the glyphs and the name marks (`WreathBadge.tsx`), so all of them match. The header menu is
  `components/nav/MainNav.tsx` over the data of `components/nav/navGroups.ts`: seven dropdown groups by the player's goal
  (Play, Puzzles, School, Trainers, Watch, Community, Tools); "Chess legends" is a School page (`/champions`,
  `components/learn/LegendsPage.tsx`). Below `md` one "Menu" button opens a panel with all groups. A new page is an item
  in `NAV_GROUPS` with its colour glyph; every page outside the menu gets a back link under the header
  (`components/nav/BackBar.tsx` over the rules of `nav/backTrail.ts`: the nearest menu page above the address, a page may
  name a closer one with `useBackOverride`), and `backTrail.test.tsx` fails on a route of `App.tsx` with no way back; pages for signed-in players and kid-mode exclusions are item flags; a group with one visible page is a
  plain link. The account menu holds the account and the site: profile, messages, moderation, settings, about, report a
  problem, log out; a guest has a settings menu with settings, about and report a problem.
- `components/Chessboard.tsx` — the main board: a game with a human, with a bot and free analysis; the logic is moved
  out into the hooks in `components/chessboard/hooks/`. A guest (task 23.7) gets the same hall: historical bots, the
  workshop, the free board and the coach; a guest's bot game is not saved, there is no ladder, and games against
  people, accepting a challenge and watching ask for sign-in (`services/signInRequest.ts`: a window event that
  `App.tsx` answers by opening the sign-in window). A game with a bot survives a reload: a snapshot in
  `localStorage` (`services/botGameSnapshot.ts`, key `regence_bot_game`, valid for a day, only for the same player) is
  written after every move and when the page is closed, and when the board is opened the game continues with the clocks
  reduced by the reload time; one tab of the browser owns the snapshot (Web Locks, `services/botGameTabs.ts`) and writes,
  clears and resumes it (`chessboard/hooks/useBotGameSnapshot.ts`). A finished game's save carries its own `save_id` and waits in `localStorage`
  (`services/pendingBotSave.ts`, key `regence_pending_bot_saves`, keyed by `save_id`) until the server takes or refuses it; it is repeated
  while the network is down and sent again when the board next opens, and the server answers a repeat with the game
  already written (`games.client_save_id`, unique - task 41.44). In a casual game with a bot there is a pause (the clocks stop, the bot does not move, the
  position is hidden; stored in the snapshot as `paused`; not in a ladder or tournament game). In a casual bot game "Play
  the other side" (task 53.12, `useBotGame.switchSides`, after a confirmation) ends the game without a result - not saved,
  like any unfinished game - and starts a new game against the same bot from the current position with the other colour,
  the same handicap (also after a resume from a snapshot) and full clocks of the same control; a pause ends with the old
  game. It is saved as a game from a position (`start_fen`), so the bot's memory and the rival's error log skip it, and
  nothing of the old game (a late bot reply, a draw answer, a premove) acts on the new one; the button and the hook share
  one rule (`switchSidesAllowed`): never in a ladder or tournament game, whose session keeps the colour. Every bot game has "Abort
  game" until the player's first move (no result, nothing saved - owner decision of 08.12.2026, task 44.7); a ladder or
  tournament game is cancelled on the server too (`ladder.abort_unstarted`, `tournaments.abort_unstarted_game`: the
  session goes, the tournament game becomes unstarted; `abort_too_late` once the player has moved; a tournament cancel
  with nothing to cancel is refused with a code - `tournament_game_closed`, `tournament_game_not_started`,
  `tournament_game_abort_unavailable` (started, its session gone) - since the
  board shows any success as a cancelled game, and its game check is under the WATCH it removes under, task 39.156; the
  start and the cancel refuse a game of another tournament than the one in their address before acting on it, task
  39.160; a ladder cancel names its game by the session id its start returned and is refused with
  `ladder_game_abort_unavailable` when that session is gone, so a cancel in one tab never removes the session of a game
  another tab has started since, task 39.158). On the left — the "New game" button (a step-by-step window
  `chessboard/NewGameDialog.tsx`: opponent, time, start), the game in progress, the bot opponent, tournaments and the
  lobby; on the right — the tabs "Moves / Chat / Mentor / X-ray". The player bars with the clocks stand above and below
  the board on a narrow screen and at the top and the bottom of the right column from 1280 px (`useMediaQuery`,
  `WIDE_LAYOUT_QUERY` in `boardUtils.ts`), so there the board takes the full height. From 1280 to 1535 px the side
  columns are 320 and 310 px (440 and 430 from 1536 px; `BOARD_SIDE_COLUMNS_PX`, task 48.41), and what stands in them is
  compact there (`NARROW_SIDE_COLUMN_QUERY`: the player bars, the side tabs with the open tab's label only). Below 1280 px
  the panels stack under the board; the height fit then counts only the board's own column. Every board (this page, the game
  viewer, `PuzzleBoard` on all other pages, the coordinate trainer) is also capped by the free window height measured on
  the real page (`chessboard/hooks/useBoardHeightFit.ts`): the board and the controls under it never need scrolling; the
  side the player sets (slider, stretching by the corner, the saved side) is `chessboard/hooks/useBoardSize.ts`, the
  drawn side of the main board is `chessboard/hooks/useMainBoardSide.ts` - one rule for the game board and for the main
  board shell `board/MainBoardLayout.tsx` (task 48.40): every other board screen shows the hall's three columns, the
  board at the game's side with the game board's look (`PuzzleBoard` with `sidePx`), the player bars (a replayed game
  names its players, `players`) and the page's panels - the diagnostic exam, every puzzle mode with defence and drills,
  the lessons, basics, the mating course and its check, master games, endgames and mating technique, "guess the move",
  the trainers of `MAIN_BOARD_TRAINERS` in `trainers/TrainersPage.tsx` (one board a game; the memory trainers show the
  original as a diagram; the coordinate, placement and blind trainers put their own board of buttons, `CoordBoard` or
  the N×N grid, at the main board's side), the mini-games and their rooms, the repertoire's tree and drills, the tools'
  board and editor, the study room, the Chess960 archive and the game viewer (`GameViewer.tsx`: its own board in the
  review theme at the main board's side, the evaluation bar beside it - `beside`/`besidePx` - and the players with their
  ratings on the bars - `gamePlayers`). A page hosting several games gives the top of the left column once
  (`MainBoardColumn`); "light or dark" has no board. While mounted the shell takes the window's height
  (`nav/singleScreen.ts`, also the fixed board routes), and the
  bot catalog with the bots' memory of the player is `chessboard/hooks/useBotDirectory.ts` (task 48.13); the
  layout e2e checks it (`board-cut`). Within that room every board, the position diagrams too, lays out the largest grid
  of squares of whole device pixels of the player's screen (`ui/boardGeometry.ts`, the ratio from
  `hooks/useDevicePixelRatio.ts`): a board whose width comes from its column measures it (`hooks/useBoardRoom.ts`), and
  the game page and the viewer round down the side they compute; a frame is drawn outside the squares
  (`framedSquaresStyle`), so no rounding of a border reaches them. A side the page decides alone is a fraction of a
  device pixel a square (107.5 on a full HD screen), which the browser paints a pixel apart - some ranks a pixel taller
  than others (owner, 25.12.2026); `e2e/diagram-pixels.e2e.ts` checks the squares of the game, lesson and catalogue boards at 100-175 %, and the UI
  stand (`frontend/scripts/ui-stand.mjs`) shoots at the real screen scale and lists each board's squares. Accessibility (26.3): squares are buttons with a
  label, moves from the keyboard (Tab to the board, arrows, Enter/Space), moves are announced in words in a live region
  and there is "Position in words" (`chessboard/BoardSpeech.tsx`, in the "..." position tools under the move list, next to
  the free board's FEN field and reset, `chessboard/SandboxTools.tsx`); the words — `services/a11y/speech.ts` (keys
  `a11y.*`). In blindfold play hidden pieces are not named.
- `components/ui/` — shared design components (page, cards, buttons, labels, tabs, window; `useDialogFocus` keeps the
  keyboard inside every dialog, task 48.8; `ConfirmHost` answers every `confirmAction` of `services/confirm.ts` instead
  of the browser's `window.confirm`, task 48.9) and the colour glyphs of
  site functions (`ui/glyphs/`: `glyphArt.tsx` holds the drawings and style rules, `Glyph.tsx` draws one); rules —
  `docs/ARCHITECTURE.md#regence-shared-design-components`, showcase — `/design`. The interface font Inter is bundled (`main.tsx`, `index.css`).
- `hooks/` — hooks shared across sections: `useTick` (repeating work paused in a hidden tab, task 48.18).
- `components/<section>/` — section pages; `services/<section>.ts` — calls to that section's API, all through
  `services/http.ts` (profile — `profile.ts`, account — `account.ts`, game viewing and review — `analysis.ts`, ladder —
  `ladder.ts`, Fischer random chess — `chess960.ts`, exams — `exam.ts`); shared rules without the network also live
  here: the game date `gameDates.ts`, move numbering `moveNumbers.ts`; board keyboard —
  `chessboard/hooks/useBoardKeyboard.ts` (the main board and the puzzle boards), game chat — `chessboard/gameChat.ts`
  (the main board); text limits — `config/textLimits.ts`; `config/` — appearance and bot data;
  `content/` — educational content; `trainers/` — trainer logic.
- `i18n/` — the message catalogs, the translation functions and the one date and number formatter (`format.ts`); a link
  may ask for a language (`?lang=uk`), and the tab title follows the page and the language
  (`components/nav/useDocumentTitle.ts`, names from the menu registry, task 48.11); `test/` — shared test fixtures.
- **Search engines** (task 48.25): every page names its own canonical address, the hreflang alternates of its language
  versions (the plain address is English, `?lang=uk` Ukrainian) and `noindex` for the player's own pages
  (`components/nav/pageLinks.ts` - the rules, `PageHead.tsx` - React 19 puts them into the head); `index.html` keeps
  only what is the same on every address (description, previews, robots, JSON-LD of the site). nginx answers 200 only
  to the client's routes (`map $spa_route` in `frontend/nginx.conf`, checked against `App.tsx` by
  `tests/test_spa_routes.py`) and 404 with the app's "not found" page to the rest. `/sitemap.xml` is built by the API
  (`src/services/sitemap.py`, `src/api/sitemap.py`): the public pages, the mate course and the client's content files
  (classic games, endgame exercises, lessons - copied into the API image) in both languages, `lastmod` from the
  content file's time; `robots.txt` names it. The content readers are shared with the skill map
  (`src/services/client_content.py`).

## 7. Rules that must not be broken, and how they are checked

| Rule | Check |
|---|---|
| Not a single player-facing string on the server or in component markup | `tests/test_language_policy.py`, the client catalog tests |
| The server's error codes and the client catalogs match | `tests/test_error_codes.py` |
| Engine endpoints are closed during a game | `tests/test_fair_play.py`, `test_engine_endpoints.py` |
| The engine only through the pool, with a process limit | `tests/test_engine_endpoints.py`, `test_engine_budget.py` |
| Models and migrations match | `alembic check` in CI |
| A migration only expands the schema in its release (rollback-safe) | `tests/test_migrations_expand_only.py` |
| Assets have a free licence and an entry in `ATTRIBUTION.md` | `tests/test_assets_licensing.py` |
| The layout does not break on a phone and in two languages (en, uk) | `frontend/e2e/layout.e2e.ts` |
| Entry to an arena is open to any registered player (no selection by strength) | `tests/test_arena_groups.py` |
| A re-read never drops an unflushed change, and the tests' sessions are production's | `tests/test_session_settings.py`, the `no_dropped_changes` guard of `tests/conftest.py` |
| A request's background work (queueing tasks) finishes before a test reads it, as on the running server | `SettlingTestClient` of `tests/conftest.py`, `test_a_request_lets_the_queueing_it_started_in_the_background_finish` |

## 8. How to check for yourself

    uv run python project_status.py                 # summary: git, plan, migrations, bot calibration
    uv run ruff check . --quiet                     # linter
    uv run mypy                                     # type check
    uv run python -m pytest -q --tb=short           # all server tests (no engine or network needed)
    uv run pytest tests/test_arena.py -q            # one section: the test name is from §4
    cd frontend && npm run lint && npx vitest run --reporter=dot && npm run build

To trace a section from the button to the database: open its page in `frontend/src/components/`, find the call in
`frontend/src/services/`, by the address find the route in `src/api/`, by the route find the service in
`src/services/`. At the top of each service it is written by which rules it works and where it takes its data from.

---

<!-- Was docs/design-system.md until 03.12.2026 -->
## Regence shared design components

Owner decision of 2026-11-18: the pages looked "disjointed and unprofessional" — each one assembled cards, buttons and
headings from its own classes (the primary button was repeated 126 times, the dark panel 120, the card 58). Now the look
is defined by the shared components in `frontend/src/components/ui`, and pages only compose them. The showcase of all
components is the `/design` page (it is not in the menu).

### Components

| Component | When |
|---|---|
| `Page` + `PageHeader` | Every page. Width: `narrow` — reading and lists (school, rules), `default` — pages with panels (puzzles, tournaments), `wide` — a board with panels (game hall, review). |
| `Section` | A page section with a second-level heading and a slot on the right ("All", a counter). `beside` puts a slot right next to the heading, read with it: the section's progress bar. |
| `Card`, `CardGrid` | Sections, modes, tournaments, courses. The `hero` variant is the one main card on a page, `muted` is closed or "coming soon". A card with `to` is a link as a whole. With `onClick` it stays a block and its title is the button, whose area stretches over the card and whose keyboard focus rings the card (task 39.183: a button wrapping the card held blocks, took the card's heading out of the page's outline and read the whole card as its name). With `media` a picture stands on the left of the text (a position diagram). `compactOnPhone`: on a phone, no icon and three lines of the description, so section cards can stand two to a row (the trainers list). `headingLevel={2}` for a page's main card right under the page title. |
| `MiniDiagram` | A position without interaction, on the player's board theme and pieces: attachment cards, simul boards, the Watch page, position cards. `orientation="black"` turns it to Black's side; an invalid FEN draws nothing. Every square spans the same whole number of device pixels of the player's screen, and so does the frame (`ui/boardGeometry.ts`, `hooks/useDevicePixelRatio.ts`): at a fractional size the browser paints neighbouring squares a pixel apart. A trainer's board may pass `kingless` (a well-formed placement without kings is drawn) and the squares its own board marks (`highlights`, `dots`, `stars`), drawn with the boards' own marks under the pieces (`ui/squareMarks.ts`, shared with `PuzzleBoard` and the coordinate board). `DiagramSlot` holds a diagram's exact place without a position. |
| `PositionCard` | An exercise of the learning sections (owner request of 24.12.2026): a `Card` with the diagram on the left, the title, the task (from a tablet up) and a bottom row with the status badge and the action label drawn as a button. The whole card is one link. Without a position it shows an `emblem` in the diagram's place, or that place empty while the position loads. `PositionMedia` is that diagram place alone, for a card that is not a link (the puzzle page's mode cards). |
| `Button`, `ButtonLink` | Actions. `primary` — **one** main action per screen; `secondary` — ordinary ones; `ghost` — secondary ones; `danger` — irreversible ones. |
| `SegmentedControl` | Modes and filters in a single row instead of a scatter of identical buttons. |
| `Badge` | State: `success` — completed, `accent` — current/new, `danger` — closed/error, `neutral` — reference. |
| `ProgressBar` | Progress such as "3 / 10", readable by screen readers. |
| `EmptyState` | An empty list: what will appear here and one action. |
| `Modal` | A window over the page: a heading with an icon; the close button, Esc and a click outside close it. |
| `Glyph` | A colour picture of a site function (`ui/glyphs`, 30.11): menu entries, puzzle modes, School cards. One metaphor per function, no letters; the style rules are at the top of `glyphArt.tsx`. A new function gets a new entry in `GLYPH_ART`. Small monochrome action icons (close, settings, arrows) stay lucide. |

### Rules

1. **One primary button per screen.** The rest are `secondary` or `ghost`.
2. **Spacing rhythm:** 16 px between page blocks (`gap-4`), 8 px inside a section (`gap-2`), 12 px inside a card.
3. **Fonts:** page heading `text-2xl`, section heading `text-lg`, card heading plain bold, explanations `text-sm` with
   a muted color. No more than one line of explanation under the page heading. The font is Inter (bundled), body text
   16 px at weight 450; the text steps are 12 / 14 / 16 / 18 / 20 / 24 px (`index.css`, 30.11), nothing below 11 px.
4. **A grid instead of a long list:** sections and courses use `CardGrid` (1 / 2 / 3 columns), not a column of wide cards.
5. **Colors only through components.** New shades are not introduced on a page; if a new variant is needed, it is added
   to the component and changes everywhere.
6. **Texts come from the catalogs of the two languages (en, uk)**, as everywhere (CLAUDE.md, rule 1).

### Order of migrating the pages (owner's plan of 18.11)

1. Shared components and the showcase — this step.
2. Puzzles (done): before the start — cards of all modes in the groups "Solve / Train / Your own games" with a
   description, the selected one is `hero` with a "Start" button; with a puzzle open — the same groups as
   `SegmentedControl` tabs; the rating chart has labeled axes. Groups and icons — `components/puzzles/puzzleModes.ts`.
   Since task 48.31 (step 8) each card shows a position its mode serves or its emblem, and names its action.
3. School and tournaments (done): school — the "Big course" `hero`, courses and trainers — `CardGrid` (the
   `SCHOOL_CARDS` list in `LearnPage.tsx`), a lesson course has a `ProgressBar`; tournaments — `PageHeader`, the
   "Arenas" and "Time machine" cards, "My tournaments" with a `Badge` of place or status and an `EmptyState`.
4. Game hall: on the right, the tabs "Moves / Chat / Coach / X-ray" (done: a coach warning opens its tab by itself, the
   chat shows the unread count); the board grows back together with the window (#191); "New game" is a step-by-step
   window "Opponent → Time → Start" (`chessboard/NewGameDialog.tsx`, on the shared `Modal`), the choice of opponent is
   remembered, the column holds the lobby, the game in progress and the bot opponent.
