# --- FILE: src/core/config.py ---
"""
Application settings: one settings object per process.

Values are read from environment variables and the .env file in the project root (pydantic-settings; a sample with explanations
-
.env.example, production - DEPLOY.md). Each setting below has a default value and a comment saying what it
changes: PostgreSQL and Redis addresses, token lifetime, engine pool size, request limits per endpoint, e-mail,
the beta programme, arenas and conferences. The anti-cheat thresholds are one block AC_THRESHOLDS (a JSON object,
src/core/anticheat_thresholds.py) - kept in the server's .env, not in git (task 41.17).

Startup check: in production (ENVIRONMENT=production) a weak SECRET_KEY, or one taken from the example, stops
the start - this key signs the tokens of all players.
"""

import json
from typing import Annotated, Any, Self
from urllib.parse import quote, urlsplit

from pydantic import Field, field_validator, model_validator
from pydantic_settings import BaseSettings, NoDecode, SettingsConfigDict

from src.core.anticheat_thresholds import AntiCheatThresholds

# Host names of the visitor's own machine: such CORS origins are development defaults, dropped in production.
LOOPBACK_HOSTS = frozenset({"localhost", "127.0.0.1", "::1"})
MIN_SECRET_KEY_LENGTH = 32
# The shortest account deletion grace period, days: longer than the life of the copies in Redis that the anonymisation
# does not erase itself (src/services/game_chat_log.py TTL_S, 2 days; tests/test_account.py checks the relation).
ACCOUNT_DELETION_MIN_GRACE_DAYS = 3
_WEAK_SECRET_KEYS = {"secret", "changeme", "change_me", "your-secret-key", "test", "dev"}
# The database password of .env.example and the development compose file: anyone who read the repository knows it, so
# production refuses it (task 45.20).
EXAMPLE_DATABASE_PASSWORDS = frozenset({"regence_password"})


class Settings(BaseSettings):
    """
    All application settings. A field without a default (POSTGRES_*, SECRET_KEY) is required: without it in the
    environment or .env the process does not start. Environment variable names match the field names (case-sensitively).
    """
    PROJECT_NAME: str = "Regence API"
    # The application version: served by /health and /beta/config, and it is also the release tag in Sentry. SemVer; below 1.0
    # until the first release for players - the owner decides when 1.0 comes (owner decision 01.12.2026). The same number is
    # in pyproject.toml and frontend/package.json (tests/test_version.py).
    VERSION: str = "0.20.12"
    API_V1_STR: str = "/api/v1"

    # Conferences whose schedule creates arenas (task 33.4), comma-separated. While there are few players the list can be
    # shortened (for example "central") so as not to split them across the arenas of five time zones.
    ARENA_CONFERENCES: str = "central,western,northern,southern,eastern"
    # House bots in the conference arenas (task 41.36, src/services/house_bots.py): six bots per conference play live
    # arena games with people who find no one, so a newcomer always gets a game. Off by default (CI, development); during
    # an incident the "house_bots" switch pauses new pairs without a restart (scripts/site_switches.py).
    HOUSE_BOTS: bool = False
    # Custom tournaments any player organises (sprint 47, src/services/events.py): on (owner decision 15.12.2026); the
    # switch stays as a kill switch - while off, the /events routes answer events_off and the menu hides the page.
    CUSTOM_EVENTS_ENABLED: bool = True
    # The header in which the proxy in front of the server names the visitor's country (task 33.6), for example "CF-IPCountry"
    # at Cloudflare. The country from it is only offered to the player at selection; empty - no address-based hint.
    COUNTRY_HEADER: str = ""

    # "production" enables strict startup checks (SECRET_KEY) and hides /docs.
    ENVIRONMENT: str = "development"

    # CORS: in .env - comma-separated or as a JSON list. In production behind nginx the frontend and the API
    # are on one domain, and CORS is not needed at all.
    CORS_ORIGINS: Annotated[list[str], NoDecode] = [
        "http://127.0.0.1:3000",
        "http://localhost:3000",
        "http://127.0.0.1:5173",
        "http://localhost:5173",
    ]

    # PostgreSQL: the database address is assembled from these five values (async_database_url below).
    POSTGRES_USER: str
    POSTGRES_PASSWORD: str
    POSTGRES_SERVER: str
    POSTGRES_PORT: int
    POSTGRES_DB: str
    # Separate database roles (task 35.13, src/db/roles.py, scripts/db_roles.py): the application role that the API and
    # the workers connect as (rows only, no schema changes) and a read-only role for analytics. They are created by the
    # migrate service as the owner above; empty - not created. In docker-compose.prod.yml the API and the workers take
    # POSTGRES_APP_USER / POSTGRES_APP_PASSWORD as their POSTGRES_USER / POSTGRES_PASSWORD when they are set.
    POSTGRES_APP_USER: str = ""
    POSTGRES_APP_PASSWORD: str = ""
    POSTGRES_READONLY_USER: str = ""
    POSTGRES_READONLY_PASSWORD: str = ""

    # The database connection pool - per API process (src/db/session.py): permanent connections, how many can be
    # opened beyond them under load, and how many seconds a request waits for a free connection before getting an error.
    # 10 + 15 with three API processes (task 40.7, load run 8 of 01.01.2027; was 15 + 15 with two, 10 + 20 before): a
    # connection beyond the permanent ones is closed when it comes back, so run 7's burst of game starts and finishes
    # opened 197 connections in a minute, each on the event loop; run 8 at 15 + 15 opened 81. At a scrape both
    # processes together had 21 in use (run 7) and 19 (run 8), so 3 x 10 permanent ones hold a burst as 2 x 15 did. The
    # ceiling per process is 25: processes split sockets unevenly, and one reached 28 of its 30 under py-spy (run 6). Two
    # APIs of an update keep 2 x 3 x 10 permanent connections beside the workers' - 102 of max_connections 120, a margin
    # of 18 during the overlap as before - and one API at its full pools needs 117 (tests/test_db_budget.py).
    DB_POOL_SIZE: int = 10
    DB_MAX_OVERFLOW: int = 15
    DB_POOL_TIMEOUT_S: float = 30.0
    # Session limits PostgreSQL enforces on every connection (task 43.6, src/db/session.server_settings), milliseconds,
    # 0 - none: a statement running longer is cancelled (a runaway query no longer holds a connection for ever), a lock
    # waited for longer is refused (a request does not hang behind a long transaction), a transaction left idle longer is
    # ended (a request that died mid-transaction no longer holds its locks). Generous: nothing legitimate comes close.
    # The workers raise the statement limit, the migrations and the puzzle import lift it (docker-compose.prod.yml).
    DB_STATEMENT_TIMEOUT_MS: int = 60_000
    DB_LOCK_TIMEOUT_MS: int = 10_000
    DB_IDLE_TX_TIMEOUT_MS: int = 300_000
    # How long a migration waits for a table lock before it is refused and retried (migrations/env.py).
    MIGRATION_LOCK_TIMEOUT_MS: int = 5_000

    # Redis. Short timeouts: rate_limit.py and other calls are designed for fail-open when
    # Redis is unavailable, but without them a hung connection (for example, a container in a restart loop)
    # blocks a request for tens of seconds instead of a quick TCP refusal.
    REDIS_HOST: str = "127.0.0.1"
    REDIS_PORT: int = 6379
    REDIS_CONNECT_TIMEOUT_S: float = 1.0
    REDIS_SOCKET_TIMEOUT_S: float = 1.0
    # Command retries without a pause; the worst wait on failure is (1 + REDIS_RETRIES) timeouts, plus REDIS_POOL_WAIT_S
    # when every pooled connection is busy (the pool wait is not retried).
    REDIS_RETRIES: int = 1
    # Connections one process's client may open (src/db/redis.py). Every command in flight holds one, a WATCH/MULTI
    # transaction holds one to its end and the ConnectionManager's pubsub holds one for good; redis-py 8 caps a pool at
    # 100 by default and then refuses the command (MaxConnectionsError): the load test of 01.01.2027 (200 simultaneous
    # games through two API processes) failed a player's move that way. Idle connections stay open after a spike.
    # tests/test_redis_budget.py keeps every process's cap under Redis's maxclients and the open-file limit
    # (docker-compose.prod.yml, x-backend ulimits).
    REDIS_MAX_CONNECTIONS: int = Field(default=500, gt=0)
    # How long a command of the asynchronous client waits for a pooled connection when all REDIS_MAX_CONNECTIONS are in
    # use, seconds (a BlockingConnectionPool, review of #1903): a burst past the cap waits for a connection to come back
    # instead of failing the move at once; short, like the socket timeouts, so a stuck Redis still fails fast. A call
    # made with a database session open holds that session for the wait too: do not raise it without checking that.
    REDIS_POOL_WAIT_S: float = Field(default=1.0, gt=0)

    # Login tokens (JWT, src/core/security.py): the signing key and algorithm.
    SECRET_KEY: str
    ALGORITHM: str = "HS256"
    # The access token is short, the client keeps it in memory; the long login is a refresh token in an httpOnly cookie (17.5).
    ACCESS_TOKEN_EXPIRE_MINUTES: int = 15
    REFRESH_TOKEN_EXPIRE_DAYS: int = 30
    # The absolute lifetime of a sign-in (task 43.15): REFRESH_TOKEN_EXPIRE_DAYS slides with every use, this does not -
    # after it the player signs in again, however active (src/services/auth_sessions.py).
    REFRESH_SESSION_MAX_DAYS: int = 90
    # The Secure flag of the login cookie; by default - only in production (ENVIRONMENT=production).
    COOKIE_SECURE: bool | None = None

    # Anti-cheat (src/services/anticheat.py). The server trusts a premove reported by the client only if it itself saw
    # the move no later than this many milliseconds (anticheat.trusted_premove). Otherwise a dishonest player would mark
    # all moves as premoves and take them out of the rhythm estimate.
    AC_PREMOVE_MAX_ELAPSED_MS: int = 600
    # The rhythm, focus and review thresholds with their penalties (task 41.17): a JSON object in the server's .env,
    # never in git, so a cheating tool cannot be tuned to stay just under them. Fields left out keep the defaults of
    # src/core/anticheat_thresholds.py; generate the production block with scripts/make_anticheat_thresholds.py.
    AC_THRESHOLDS: AntiCheatThresholds = AntiCheatThresholds()

    # The lobby (src/services/matchmaker.py): the rating window +-N for a challenge when the client did not send its own
    # bounds;
    # 0 - no limit.
    MATCHMAKING_DEFAULT_RATING_RANGE: int = 0

    # Queueing Celery tasks from the API process (src/services/task_dispatch.py, src/worker/celery_app.py): short
    # timeouts, no publish retries and a pause after a broker failure - an unavailable broker must not delay a game
    # and pile up threads. CELERY_PUBLISH_TIMEOUT_S is how long we wait for the publish itself, from the moment its thread
    # starts; CELERY_PUBLISH_QUEUE_WAIT_S - how long a publish may wait for a free thread of the network pool (shared with
    # direct letters and pushes) before it is withdrawn as not published, without a pause (task 39.250).
    CELERY_PUBLISH_TIMEOUT_S: float = 3.0
    CELERY_PUBLISH_QUEUE_WAIT_S: float = Field(default=20.0, gt=0)
    # Background task time limits (task 43.9, src/worker/celery_app.py): the soft one raises SoftTimeLimitExceeded in the
    # task, the hard one replaces the worker child - a hung task (an engine, a network call, a lock) no longer holds a
    # worker for ever. The long tasks have their own, larger limits (celery_app.LONG_TASK_LIMITS).
    CELERY_TASK_SOFT_TIME_LIMIT_S: int = 600
    CELERY_TASK_TIME_LIMIT_S: int = 900
    # Endgame tablebases (task 14.4): in development - the open lichess API; in production - our own tablebase server with the
    # same
    # API (owner's decision: we keep the tables in-house, DEPLOY).
    TABLEBASE_URL: str = "https://tablebase.lichess.ovh/standard"
    # The open evaluation base (task 54.3, src/services/eval_store.py): the path of the file scripts/build_eval_store.py
    # builds from the open lichess evaluation dump. Empty - off: the mentor asks the engine for every position.
    EVAL_STORE_PATH: str = ""
    # The "what people play" aggregate of Lichess games the opening explorer shows (task 54.6, a file built by
    # scripts/measure_people_stats.py --build; src/services/people_stats_store.py). Empty - off, the explorer shows only
    # the site's own games. Reopened within a minute when a rebuild is renamed over it.
    PEOPLE_STATS_PATH: str = ""
    # The same aggregate counted from Lichess's Chess960 games (task 54.7, `--variant chess960`), which the Chess960
    # explorer shows (/analysis/chess960-explorer). Empty - off, the explorer answers without people's moves.
    PEOPLE960_STATS_PATH: str = ""
    # The monthly refresh of the Lichess dumps (task 54.8, src/services/data_refresh.py, the data-refresh service): where
    # the dumps come from, where they are downloaded (and the state file kept), where the evaluation base is rebuilt
    # (the file EVAL_STORE_PATH names, seen from that service), which sources are refreshed, how often the checksum list
    # is read, and where a failure is posted (empty - only the log).
    LICHESS_DATA_URL: str = "https://database.lichess.org"
    DATA_REFRESH_DIR: str = "/srv/lichess"
    DATA_REFRESH_EVAL_OUTPUT: str = "/srv/evals/evals.bin"
    DATA_REFRESH_SOURCES: str = "puzzles,evals"
    DATA_REFRESH_CHECK_HOURS: int = 24
    DATA_REFRESH_ALERT_WEBHOOK_URL: str = ""
    # Continuation of the Celery settings: the broker connection timeout and the pause during which, after a broker failure,
    # we do not even try to queue new tasks.
    CELERY_BROKER_CONNECT_TIMEOUT_S: float = 1.0
    CELERY_BROKER_COOLDOWN_S: float = 30.0

    # Ways to support the project (task 25.4, src/services/sponsors.py): a JSON list in .env, each item
    # {"kind": "patreon" | "kofi" | "buymeacoffee" | "link", "url": "https://..."} or
    # {"kind": "crypto", "network": "BTC", "address": "..."}; an empty list - the support page says the ways are coming.
    SUPPORT_METHODS: list[dict[str, str]] = []
    # The Patreon webhook's secret (task 25.4, src/services/patreon.py; DEPLOY.md 8f): empty - the webhook is off.
    PATREON_WEBHOOK_SECRET: str = ""
    # The Brevo delivery webhook's bearer token (task 41.1, src/services/mail_suppression.py; DEPLOY.md 8a): empty - the
    # webhook is off and answers 404.
    BREVO_WEBHOOK_TOKEN: str = ""

    # Web Push (task 24.2, src/services/web_push.py): the installation's VAPID private key, base64url (empty - push is
    # off; make one with scripts/dev/make_vapid_keys.py and keep it: a new key ends every subscription), and the contact
    # the push services may use when something is wrong with our messages (a mailto: or https: address).
    WEB_PUSH_PRIVATE_KEY: str = ""
    # Sign-in with Google (task 23.4, src/services/google_oauth.py; how to get them - docs/owner-decisions/README.md, 1.13):
    # both empty - the sign-in is off and its button hidden. The redirect URI must be listed in the Google client exactly;
    # empty - PUBLIC_BASE_URL + /api/v1/auth/oauth/google/callback (right behind nginx; in development set the API
    # address, e.g. http://127.0.0.1:8000/api/v1/auth/oauth/google/callback).
    GOOGLE_OAUTH_CLIENT_ID: str = ""
    GOOGLE_OAUTH_CLIENT_SECRET: str = ""
    GOOGLE_OAUTH_REDIRECT_URI: str = ""
    # Sign-in with Lichess (task 55.2, src/services/lichess_oauth.py): off by default - the routes answer oauth_off and
    # the button is hidden. Lichess needs no registered client and no secret: the client id is any stable name of ours.
    # LICHESS_OAUTH_URL is lichess.org; tests and development may point it at a fake. The redirect address is
    # PUBLIC_BASE_URL + /api/v1/auth/oauth/lichess/callback.
    LICHESS_OAUTH_ENABLED: bool = False
    LICHESS_OAUTH_CLIENT_ID: str = "regence"
    LICHESS_OAUTH_URL: str = "https://lichess.org"
    # Bot protection of the sign-up (task 41.2, src/services/turnstile.py): the Cloudflare Turnstile widget's site key
    # (public, sent to the page) and secret key. Both empty - off.
    TURNSTILE_SITE_KEY: str = ""
    TURNSTILE_SECRET_KEY: str = ""
    WEB_PUSH_SUBJECT: str = "https://regence.club"

    # Observability (src/core/observability.py): Sentry is off while SENTRY_DSN is empty.
    # The share of requests with performance tracing: 0 - errors only, and tracing is then off altogether (no spans are
    # built, src/core/observability.init_sentry).
    SENTRY_DSN: str = ""
    SENTRY_TRACES_SAMPLE_RATE: float = 0.0
    # Logs (src/core/logging_setup.py): the format json / text / auto (json in production), the level, an optional file
    # with rotation (empty - console only), its size in MB and the number of copies.
    LOG_FORMAT: str = "auto"
    LOG_LEVEL: str = "INFO"
    LOG_FILE: str = ""
    LOG_FILE_MAX_MB: int = 20
    LOG_FILE_BACKUPS: int = 10
    # Client error reports (src/api/client_errors.py): how many to accept from one address per window; anything over is
    # dropped.
    RATE_LIMIT_CLIENT_ERRORS: int = 30
    RATE_LIMIT_CLIENT_ERRORS_WINDOW_S: int = 300
    # Celery worker metrics (src/core/observability.start_worker_metrics_server): the port on which the worker's main process
    # serves /metrics of its processes (engine time in background review and simulations); 0 - do not serve.
    # In production it is set by docker-compose.prod.yml (9101), in development it is off.
    WORKER_METRICS_PORT: int = 0

    # The Stockfish process pool (src/services/engine_pool.py): no more than this many engines in each API process and
    # worker; a request over the limit waits for a free engine this many seconds and then gets the engine_busy refusal.
    ENGINE_POOL_SIZE: int = 2
    ENGINE_ACQUIRE_TIMEOUT_S: float = 10.0
    # Memory and threads of every Stockfish process, set once when it starts (task 41.13): a pool of ENGINE_POOL_SIZE
    # processes per API process and worker needs about ENGINE_POOL_SIZE x ENGINE_HASH_MB of memory for hash tables.
    ENGINE_HASH_MB: int = 64
    ENGINE_THREADS: int = 1
    # The fuse (task 41.13): with more than this many game reviews waiting in the Celery analysis queue the background
    # review runs lighter (engine_pool.light_analysis) so the queue drains instead of growing; 0 - never.
    ENGINE_FUSE_QUEUE: int = 50

    # Request limits (src/api/rate_limit.py): this many requests per RATE_LIMIT_WINDOW_S seconds window - per player, and
    # without
    # login - per address. The setting name is passed to rate_limit(...) as a string, so a search for "settings.NAME" does not
    # find these
    # settings. RATE_LIMIT_BOT_MOVE - bot moves (/bots/move, /bots/custom-move, /bots/draw-offer,
    # /chess960/*); RATE_LIMIT_POSITION_ANALYSIS - position evaluation, "find mate", the opening explorer;
    # RATE_LIMIT_TABLEBASE - endgame tablebases; RATE_LIMIT_GAME_ANALYSIS - full game review.
    RATE_LIMIT_WINDOW_S: int = 60
    RATE_LIMIT_BOT_MOVE: int = 90
    RATE_LIMIT_POSITION_ANALYSIS: int = 30
    # Without login position analysis is available, but less often: a guest cannot be tied to a game in progress
    RATE_LIMIT_POSITION_ANALYSIS_GUEST: int = 10
    RATE_LIMIT_GAME_ANALYSIS: int = 6
    # Endgame tablebases (POST /analysis/tablebase) have their own limit (task 48.44): the endgame and mating trainers ask
    # once for every move of the player, so the limit must stay above the fastest human play - a king and pawn ending
    # played at blitz speed made 31 moves in one minute on 28.12.2026 and was refused at the analysis limit of 30. The
    # answers are cached (src/services/tablebase.py), so a fast player costs little. Without login the limit is per
    # address, lower as for analysis, yet twice that fastest play.
    RATE_LIMIT_TABLEBASE: int = 120
    RATE_LIMIT_TABLEBASE_GUEST: int = 60
    # Mentor advice for a position (POST /analysis/advice) has its own limit: this is engine work too. The same limit (but with
    # separate counters) bounds the tiered hint (/analysis/hint) and "disagree" (/analysis/dispute).
    RATE_LIMIT_ADVICE: int = 20
    RATE_LIMIT_ADVICE_GUEST: int = 6
    # Publishing a challenge to the lobby over HTTP (POST /profile/matchmaking/join, the fallback of the WebSocket
    # join_queue, which has its own lobby limit): per player per window (task 42.5 - it had none). The same number bounds
    # withdrawing an invitation (POST /profile/matchmaking/invite/{code}/cancel, its own counter).
    RATE_LIMIT_MATCHMAKING_JOIN: int = 20
    # Move check in a game with the mentor (POST /analysis/check-move): each player move is one request
    RATE_LIMIT_MOVE_CHECK: int = 60
    RATE_LIMIT_MOVE_CHECK_GUEST: int = 20
    # Puzzles (/puzzles/*): move, hint, serving - with a margin for the timed mode. The same number (each section has
    # its own counter) bounds these older engine-free sections (the rest use RATE_LIMIT_SECTION below): exam, feed,
    # messages, library, repertoire, "Watch", trainers, mini-games, teams, joint review, moderation, "Guess the move",
    # players and notifications.
    RATE_LIMIT_PUZZLES: int = 240
    # The default limit of every other section (task 43.12, rate_limit.section_limit, put on the router): requests per
    # window per player; without a token per address - higher, since a school class or a cafe shares one address.
    RATE_LIMIT_SECTION: int = 240
    RATE_LIMIT_SECTION_GUEST: int = 600
    # The lobby's polls (the queue, the live games, the player's active game - profile.lobby_router): an open board asks
    # every 6 s, a searching one every 1.5 s (about 80 a minute), so a player with a few windows and a class of guests on
    # one address fit.
    RATE_LIMIT_LOBBY: int = 600
    RATE_LIMIT_LOBBY_GUEST: int = 3000
    # The arena's top boards (GET /arenas/{id}/boards, arenas.boards_router, task 48.34): an open arena page reads them
    # every 3 s (20 a minute), so they have their own counter - a class of guests on one address watching a running arena
    # must not use up the arenas section, whose page itself polls every 5 s.
    RATE_LIMIT_ARENA_BOARDS: int = 600
    RATE_LIMIT_ARENA_BOARDS_GUEST: int = 3000
    # Tournaments against bots a player creates (POST /tournaments, task 43.12): each queues its bot games for simulation
    # at once, so their number per RATE_LIMIT_TOURNAMENT_CREATE_WINDOW_S is limited (the volume, not who may create).
    RATE_LIMIT_TOURNAMENT_CREATE: int = 10
    RATE_LIMIT_TOURNAMENT_CREATE_WINDOW_S: int = 3600
    # Daily quotas of the free tier for costly engine work (task 23.3). Off until tiers (25.1) turn
    # on FREE_TIER_LIMITS; basic play (bot moves, puzzles) has no quotas.
    FREE_TIER_LIMITS: bool = False
    FREE_GAME_ANALYSES_PER_DAY: int = 3
    FREE_COACH_REQUESTS_PER_DAY: int = 300

    # The open read-only API (task 24.3, /api/v1/public) and calibration logs: requests per window.
    RATE_LIMIT_PUBLIC_API: int = 60

    # Import of games from lichess and chess.com (task 24.1): open API addresses, per-player limits. MAX_GAMES - games per
    # import, MAX_STORED - how many imported games are stored per player, RATE_LIMIT_GAME_IMPORT - imports
    # per window RATE_LIMIT_GAME_IMPORT_WINDOW_S.
    GAME_IMPORT_LICHESS_URL: str = "https://lichess.org"
    GAME_IMPORT_CHESSCOM_URL: str = "https://api.chess.com"
    GAME_IMPORT_MAX_GAMES: int = 20
    GAME_IMPORT_MAX_STORED: int = 300
    RATE_LIMIT_GAME_IMPORT: int = 10
    RATE_LIMIT_GAME_IMPORT_WINDOW_S: int = 3600

    # Login and registration (src/api/auth.py): all login attempts from one address, failed logins to one account
    # (the same counter is password confirmation when changing the password, e-mail and deleting the account), registrations
    # from an address.
    RATE_LIMIT_LOGIN_PER_IP: int = 20
    RATE_LIMIT_LOGIN_WINDOW_S: int = 60
    RATE_LIMIT_LOGIN_FAILURES_PER_ACCOUNT: int = 10
    RATE_LIMIT_LOGIN_FAILURES_WINDOW_S: int = 900
    # Wrong guardian codes of one account per day (task 43.15, P2-22): the code may be as short as 4 characters, and the
    # per-account login limit alone allowed ~960 guesses a day by the child holding the session; a forgotten code has
    # its own path (the letter to the guardian, task 41.11).
    RATE_LIMIT_GUARDIAN_FAILURES_PER_DAY: int = 5
    RATE_LIMIT_REGISTER_PER_IP: int = 5
    RATE_LIMIT_REGISTER_WINDOW_S: int = 3600
    # The beta programme (task 24.4). REGISTRATION_INVITE_ONLY - registration only by invite code (codes are issued by a
    # moderator); by default registration is open. COMMUNITY_URL - the link to the community channel: empty - not shown.
    REGISTRATION_INVITE_ONLY: bool = False
    # Consent to the "Community Rules" and "Privacy" at registration (task 23.1, src/services/legal.py):
    # without the mark the registration is rejected with the code terms_not_accepted.
    REQUIRE_TERMS_CONSENT: bool = True
    # Account deletion (task 23.1, src/services/account.py): days between the request and the anonymisation; during them the
    # account is closed and logging in with the password restores it (the same 10 days as on large chess sites). Not
    # shorter than ACCOUNT_DELETION_MIN_GRACE_DAYS: short-lived copies in Redis (the game chat, 2 days) must be gone
    # before the anonymisation, which does not look for them (task 39.58).
    ACCOUNT_DELETION_GRACE_DAYS: int = Field(default=10, ge=ACCOUNT_DELETION_MIN_GRACE_DAYS)
    COMMUNITY_URL: str = ""
    # "Report a problem": reports per window from an address (or per player); invite code checks - from an address.
    RATE_LIMIT_FEEDBACK: int = 5
    # The tournament chat (src/services/arena_chat.py): lines a player may write per RATE_LIMIT_WINDOW_S.
    RATE_LIMIT_ARENA_CHAT: int = 12
    RATE_LIMIT_FEEDBACK_WINDOW_S: int = 3600
    # The full data export (GET /account/export, task 39.203): exports one player may ask for per window, and how many
    # one API process builds at once - each loads every game with its PGN into memory.
    RATE_LIMIT_EXPORT: int = 3
    RATE_LIMIT_EXPORT_WINDOW_S: int = 3600
    EXPORTS_AT_ONCE: int = Field(default=2, ge=1)
    RATE_LIMIT_INVITE_CHECK: int = 20
    # E-mails with links (e-mail confirmation, password reset): no more than N requests per address and per IP per window.
    RATE_LIMIT_EMAIL_PER_ADDRESS: int = 3
    RATE_LIMIT_EMAIL_PER_IP: int = 10
    RATE_LIMIT_EMAIL_WINDOW_S: int = 3600

    # E-mail (task 17.5). An empty SMTP_HOST - e-mails are not sent but written to the log (development). Any provider
    # (Brevo, Amazon SES, Postmark...) or one's own server - only these variables, the code does not change.
    SMTP_HOST: str = ""
    SMTP_PORT: int = 587
    SMTP_USER: str = ""
    SMTP_PASSWORD: str = ""
    SMTP_STARTTLS: bool = True
    MAIL_FROM: str = "regence <noreply@localhost>"
    # The site address for links in e-mails and for the addresses of /sitemap.xml (task 48.25).
    PUBLIC_BASE_URL: str = "http://localhost:5173"
    EMAIL_VERIFY_TTL_S: int = 24 * 3600
    PASSWORD_RESET_TTL_S: int = 3600
    # How long a guardian's link to confirm a child's club membership works (task 36.2b): a week, the letter may wait.
    CLUB_CONSENT_TTL_S: int = 7 * 24 * 3600

    # One-time WebSocket tickets (the login token does not end up in the WebSocket address - src/api/deps.py): the ticket
    # lifetime
    # in seconds and how many tickets a player can get per minute (the 60 s window is set in src/api/auth.py).
    WS_TICKET_TTL_S: int = 30
    RATE_LIMIT_WS_TICKETS: int = 30
    # WebSocket hardening (task 35.8, 45.13): open sockets allowed per player and per address on one API process - a flood
    # from one account or host cannot exhaust the server. Every signed-in tab holds a socket (task 44.1), so the bounds fit
    # a player's idle tabs and a school or a household behind one address; a board never waits for a place (the old
    # WS_MAX_CONNECTIONS_* 8/40 counted idle tabs and refused the board - they are no longer read).
    # WS_SEND_TIMEOUT_S - how long one send may take before the socket is dropped as too slow (it reconnects and gets a
    # snapshot) - a slow client must not delay the moves of everybody else.
    WS_MAX_SOCKETS_PER_USER: int = 32
    WS_MAX_SOCKETS_PER_IP: int = 200
    WS_SEND_TIMEOUT_S: float = 2.0
    # Deploy without losing games (task 35.10): the longest drain - no new games while the running ones finish; the
    # drain mark expires by itself after this, so a forgotten "drain stop" cannot keep the site closed to new games.
    DRAIN_MAX_S: int = 900
    # Feature flags for risky changes (src/core/feature_flags.py): comma-separated names switched off or on against
    # their registry default, e.g. FEATURES_OFF=ws_protocol_v1_clients.
    FEATURES_OFF: str = ""
    FEATURES_ON: str = ""

    @field_validator("CORS_ORIGINS", mode="before")
    @classmethod
    def _split_origins(cls, value: Any) -> Any:
        """CORS_ORIGINS from the environment: a comma-separated string or a JSON list; a ready list is taken as is."""
        if isinstance(value, str):
            text = value.strip()
            if text.startswith("["):
                return json.loads(text)
            return [origin.strip() for origin in text.split(",") if origin.strip()]
        return value

    @model_validator(mode="after")
    def _check_production_secrets(self) -> Self:
        """
        Production does not start with a setting that gives an account away (task 45.20 adds the last two):
        * a weak SECRET_KEY - anyone could forge the token of any user;
        * COOKIE_SECURE=false - the login cookie would travel over plain HTTP, where it can be read off the wire;
        * the example database password - it is in the repository.
        It is better not to start at all than to run like that.
        """
        if not self.is_production:
            return self
        key = self.SECRET_KEY
        if len(key) < MIN_SECRET_KEY_LENGTH or key.lower() in _WEAK_SECRET_KEYS or "change-me" in key.lower():
            raise ValueError(
                f"SECRET_KEY must be a random string of at least {MIN_SECRET_KEY_LENGTH} characters "
                "in production (e.g. `python -c \"import secrets; print(secrets.token_urlsafe(48))\"`)"
            )
        if self.COOKIE_SECURE is False:
            raise ValueError("COOKIE_SECURE=false is refused in production: leave it empty (Secure in production)")
        if self.POSTGRES_PASSWORD in EXAMPLE_DATABASE_PASSWORDS:
            raise ValueError("POSTGRES_PASSWORD is the example password of the repository: set a random one in .env")
        return self

    @property
    def allowed_origins(self) -> list[str]:
        """
        CORS_ORIGINS as the API applies them (CORS and the WebSocket Origin check). In production the loopback origins of
        the development defaults (localhost, 127.0.0.1) are dropped, so a forgotten default never opens credentialed
        requests to a page served from the visitor's own machine (review 03.12.2026).
        """
        origins = [origin.rstrip("/") for origin in self.CORS_ORIGINS]
        if self.is_production:
            origins = [origin for origin in origins if urlsplit(origin).hostname not in LOOPBACK_HOSTS]
        return origins

    @property
    def ws_allowed_origins(self) -> set[str]:
        """
        Browser origins allowed to open the game WebSocket (task 35.8, protection against cross-site WebSocket hijacking):
        the site itself (PUBLIC_BASE_URL) and allowed_origins. In production a loopback PUBLIC_BASE_URL (the development
        default left in place) is not trusted, like the loopback CORS origins (task 42.18).
        """
        site = self.PUBLIC_BASE_URL.rstrip("/")
        if self.is_production and urlsplit(site).hostname in LOOPBACK_HOSTS:
            return set(self.allowed_origins)
        return set(self.allowed_origins) | {site}

    @property
    def public_base_url_problem(self) -> str | None:
        """
        What is wrong with PUBLIC_BASE_URL in production, or None (task 42.18): "loopback" - the development default was
        left in place (links in e-mails lead nowhere), "not_https" - the public site is served over TLS. The API logs it
        as an error at startup and still starts: the address is not a secret, and a wrong one breaks links, not safety.
        """
        if not self.is_production:
            return None
        parts = urlsplit(self.PUBLIC_BASE_URL)
        if parts.hostname in LOOPBACK_HOSTS:
            return "loopback"
        if parts.scheme.lower() != "https":
            return "not_https"
        return None

    @property
    def is_production(self) -> bool:
        return self.ENVIRONMENT.strip().lower() == "production"

    @property
    def async_database_url(self) -> str:
        """
        The PostgreSQL address for the asyncpg driver, assembled from the POSTGRES_* settings. The user and the password
        are quoted: a password with "@", "/" or "#" would otherwise break the address at start (task 39.77).
        """
        return (
            f"postgresql+asyncpg://{quote(self.POSTGRES_USER, safe='')}:{quote(self.POSTGRES_PASSWORD, safe='')}"
            f"@{self.POSTGRES_SERVER}:{self.POSTGRES_PORT}/{self.POSTGRES_DB}"
        )

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        case_sensitive=True,
        extra="ignore",
    )


settings = Settings()
