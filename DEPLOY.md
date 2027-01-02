<!-- --- FILE: DEPLOY.md --- -->

# Deploying regence (production)

The stack comes up with one command via `docker-compose.prod.yml`:

| Service   | What it does                                                      | Exposed      |
|-----------|-------------------------------------------------------------------|--------------|
| `web`     | nginx: frontend static files (gzip), proxy for `/api/` (60 s per request) and WebSocket (1 h), CSP, per-address limit on login and password reset | port 80      |
| `api`     | FastAPI (uvicorn, `WEB_CONCURRENCY` processes)                     | —            |
| `worker`  | Celery, `analysis` queue: background analysis of finished games     | —            |
| `worker-simulation` | Celery, `simulation` queue: bot-vs-bot games in tournaments, bot self-play | — |
| `worker-notify` | Celery, `notify` queue: letters and Web Push, never behind game analysis (task 39.22) | — |
| `beat`    | Celery beat: scheduled tasks (section 8c); exactly one process per stack | —            |
| `migrate` | one-shot: applies Alembic migrations before api and worker start | — |
| `puzzles` | one-shot after `migrate`: loads the puzzle database and defence drills; nothing waits for it | — |
| `db`      | PostgreSQL 16                                                      | —            |
| `redis`   | Redis 7.4 with AOF (game state, queues, limits, Celery broker); 7.0+ required (EXPIRE NX) | —            |
| `backup`  | scheduled `pg_dump` into `BACKUP_DIR`, deletion of old copies       | —            |

## 0. The server

Chosen 06.12.2026 (owner item 1.2): **Hetzner Cloud CPX32** (4 shared AMD vCPU, 8 GB, 160 GB), Helsinki (`hel1`),
Ubuntu **24.04 LTS** (the release CI and this guide are written for - not 26.04), project `regence`, server `regence-1`,
Hetzner backups on. The server's address is in the Hetzner Console and nowhere in this repository: the repository is
public, and Cloudflare in front of the site only helps while the origin address stays unknown. The growth path (workers with the engine on a
host with dedicated cores, then the database apart) is in `docs/owner-decisions/README.md`, section 1.2.

- **SSH listens on port 2222, keys only.** The owner's network blocks outgoing port 22, so the server was moved off it.
  Ubuntu 24.04 starts sshd through `ssh.socket`, which ignores a `Port` line until the socket is replaced, so the
  setup turns socket activation off:

      echo "Port 2222" > /etc/ssh/sshd_config.d/10-regence.conf
      echo "PasswordAuthentication no" >> /etc/ssh/sshd_config.d/10-regence.conf
      systemctl disable --now ssh.socket && systemctl enable ssh.service && systemctl restart ssh.service
      passwd -l root    # the console password Hetzner issued for this setup; key login stays

  Connect with `ssh -p 2222 root@<server IP>`. The browser console in Hetzner needs a root password: Rescue → Reset
  root password issues one for a session, then `passwd -l root` locks it again.
- **Firewall: Hetzner Cloud Firewall `regence-fw`, not `ufw`.** Docker publishes container ports through its own
  iptables chains, before `ufw`'s rules, so `ufw` cannot close ports 80/443 of the `web` container. The cloud firewall
  sits in front of the server and Docker cannot bypass it. Inbound now: TCP 2222 and ICMP from anywhere; everything else
  is dropped, outbound is open. At launch add one rule - TCP 80 and 443 from the Cloudflare ranges only
  (`scripts/deploy/cloudflare_ips.sh print` lists them; section 4, step 5).
- **First release `dev` into `master`** (`WORKFLOW.md`, step 6): the server clones `master`, and an older `master` has
  neither the deploy scripts nor everything this guide describes (cold audit 06.12, task 39.33).
- **Software: `scripts/deploy/bootstrap_ubuntu.sh`**, once, as root. It runs system updates and turns on daily
  unattended security updates, sets UTC, lets Redis fork for its snapshots (`vm.overcommit_memory = 1` in
  `/etc/sysctl.d/90-regence.conf`: a refused fork stops every Redis write), installs Docker Engine and the compose plugin
  from Docker's own signed repository, and clones the code to `/opt/regence` from `master` (the release branch). It is
  safe to rerun and leaves SSH, the firewall and `.env` alone. Copy it over and run it:

      scp -P 2222 scripts/deploy/bootstrap_ubuntu.sh root@<server IP>:/root/
      ssh -p 2222 root@<server IP> bash /root/bootstrap_ubuntu.sh

  A server set up before 22.12.2026 gets the overcommit by hand, once (it holds at once and after every reboot; Redis
  then stops logging "Memory overcommit must be enabled"):

      echo "vm.overcommit_memory = 1" > /etc/sysctl.d/90-regence.conf && sysctl --load=/etc/sysctl.d/90-regence.conf

  Then sections 1, 4 and 2: `.env`, the origin certificate, `up -d`.

## 1. Configuration

On the server: `python3 scripts/deploy/make_env.py` writes `.env` (mode 600) with fresh random values for
`SECRET_KEY`, the three database passwords and `BREVO_WEBHOOK_TOKEN`, the least-privilege role names and the site's own
addresses; it never overwrites an existing `.env` and prints only the names still left for you (the SMTP login and key,
then the optional services). Locally, for development: `cp .env.example .env`.
**Fill in the existing line, never add a second one:** `.env` already holds every setting, empty ones included, and
Docker takes the **last** line of a name - a key added above the empty template line is silently overridden by it (the
launch, 06.12.2026: Turnstile stayed off until the empty copies were deleted). Check what a container really sees by
length only: `docker compose exec api sh -c 'echo ${#TURNSTILE_SITE_KEY}'`. After editing `.env`, `docker compose up -d`
recreates the changed services; if one keeps "Running", add `--force-recreate <service>`.

**Every command in this guide is a plain `docker compose ...`.** The production `.env` sets
`COMPOSE_FILE=docker-compose.prod.yml:docker-compose.tls.yml`, so every command - `up -d`, `exec`, `run` - uses both
files. Never pass `-f docker-compose.prod.yml` alone on the server: an `up -d` with it recreates `web` without port 443,
and Cloudflare (Full strict) answers 521 for the whole site (cold audit 06.12, task 39.34; `tests/test_deploy_commands.py`).

You must change in `.env`:

- `SECRET_KEY` — a random string of at least 32 characters. With a weak key the API in production
  **does not start** (the tokens of all users are signed with it). The two-step sign-in secrets are encrypted with a key
  derived from it, so rotating `SECRET_KEY` makes them unreadable (task 35.13; the log names each such player, task
  39.7). Such a player signs in with one of their recovery codes and sets two-step sign-in up again in Settings (the old
  setup stays in force until the new code is confirmed); a player without recovery codes is reset by the owner after
  confirming who they are, outside the site (`python scripts/reset_two_factor.py <name>`, which also signs all their
  sessions out), and a moderator is appointed again (`scripts/make_moderator.py`). A forgotten guardian code on a
  child's account with no guardian e-mail linked is reset the same way: `python scripts/reset_guardian_code.py <name>`
  asks for the new code twice (task 39.21). The rotation ends every access token,
  but not the refresh sessions (they are random tokens in Redis): to sign everyone out as well, also flush them
  (`docker compose exec redis sh -c "redis-cli --scan --pattern 'refresh:*' | xargs -r redis-cli del"`). Warn
  the players with two-step sign-in before a rotation. A new key:

      python -c "import secrets; print(secrets.token_urlsafe(48))"

- `POSTGRES_PASSWORD` — your own DB password.
- `POSTGRES_APP_USER` / `POSTGRES_APP_PASSWORD` and `POSTGRES_READONLY_USER` / `POSTGRES_READONLY_PASSWORD` — the
  database roles (task 35.13, least privilege): the API and the workers then connect as the application role, which
  reads and changes rows but cannot create, alter or drop a table; the read-only role is for analytics and support
  queries and does not read secrets - password and guardian-code hashes, e-mail addresses, the two-step secret, one-time
  links, push keys, private messages, invitation codes, payment events, Google account ids, the message quoted in a
  report and notification payloads (`src/db/roles.py`, task 39.18). `migrate` creates them (`python -m scripts.db_roles`, safe to rerun) and refreshes their rights on every
  deploy; migrations and backups stay the owner (`POSTGRES_USER`). Left empty, everything connects as the owner, as
  before. To switch an existing server: set the four values, `docker compose up -d`.
- `AC_THRESHOLDS` — the server's own anti-cheat thresholds (task 41.17). The defaults in the code were public until
  03.12.2026, and a cheating tool tuned to stay under known thresholds goes unnoticed, so production draws its own:
  every number shifted randomly by up to 12 % from the default, checked by the same validator the API uses. Run once,
  keep the line only in `.env` (not in git, not in chats); then `docker compose up -d`:

      docker compose run --rm -T api python scripts/make_anticheat_thresholds.py >> .env

  A block drawn before a release that adds fields (the engine match of task 58.1 added `engine_match_decided_cp`,
  `engine_match_min_positions` and `engine_match_share`; win trading of task 41.6 added the five `win_trading_*`) leaves those fields at their public defaults: draw a new block
  and replace the old `AC_THRESHOLDS` line in `.env` (one line - the later one wins, but two lines confuse the next reader).

  A broken value (tiers out of order, a misspelt field) stops the API at start instead of silently weakening the
  detector.

`ENVIRONMENT=production` and the DB and Redis addresses are set by `docker-compose.prod.yml` itself.

## 2. Launch

**Limits and self-healing (task 43.8).** Every long-running service has a memory cap (`*_MEM_LIMIT` in `.env`; a
container over it is restarted) and a process cap. All the caps add up to more than the 8 GB server - the services
carrying Stockfish need room for their worst case - so the host's OOM killer has an order (task 39.204): the one-off
jobs (`migrate`, `puzzles`, `data-refresh`, `oom_score_adj: 500`; re-running them is safe) first, then the engine
workers (`300`; a running analysis is lost), then the API (`-200`), PostgreSQL and Redis last (`-500`). The caps of the
services the site stands on - all but the engine workers and the jobs - add up to at most 7 GiB, so killing the
workers and jobs always makes room for their peaks: raise one of those caps only by lowering another, or with a bigger
server. A deploy runs a second API beside the first for its handover, briefly above that sum. The puzzle import and the data refresh connect as the application role, like the API and
the workers - only `migrate` and the backups are the schema owner, and an API that runs as the owner logs an error at
start (`The API connects to PostgreSQL as the owner of the tables`); every container drops all Linux capabilities and cannot gain new privileges (`cap_drop: ALL`,
`no-new-privileges`) - the backend keeps none, the postgres, Redis and nginx images only the few their entrypoints use
as root before they drop to their own user (task 39.104, `tests/test_container_limits.py`). The
API's health check (`scripts/api_healthcheck.py`) restarts an API that has not answered `/health/live` for a minute -
Docker alone never restarts a merely "unhealthy" container; a database or Redis outage only marks it unhealthy. A
restart shows in `docker compose ps` (the uptime resets) and in the API log as
`api_healthcheck: /health/live failed 6 times in a row`.

    docker compose up -d --build
    docker compose ps
    curl http://localhost/health/ready  # {"status": "healthy", "checks": {...}, "info": {"engine", "drain"}}
    curl http://localhost/health/live   # the process answers (no dependencies)

Loading the archive of world champions' games (optional; run it again after an update that adds champions' files to
the load - for example task 29.3, which reads the own files of nine champions skipped before; games already in the
database are not added twice):

    docker compose run --rm -e DB_STATEMENT_TIMEOUT_MS=0 -e DB_IDLE_TX_TIMEOUT_MS=0 api python -m src.db.seed

## 3. Updating

> **Once, with task 40.7 (release 0.20.9):** the API runs three processes and each database pool is 10 + 15; the two go
> together. A server `.env` that sets `WEB_CONCURRENCY` (older ones have `WEB_CONCURRENCY=2`) keeps two processes with
> the smaller pools - 50 connections instead of 60 - so delete that line before the update and the compose default
> follows each release. A rollback to 0.20.8 or older sets `WEB_CONCURRENCY=2` again: three processes at their old
> 15 + 15 would not fit `max_connections` during an update.

> **Once, with task 43.6:** the first update that brings PostgreSQL's `max_connections` (`DB_MAX_CONNECTIONS`) restarts
> the `db` container - a few seconds without the database. Drain first (the manual drain below); the data is safe
> (named volume, WAL archive). A migration that cannot get its lock in 5 s is retried five times; if `migrate` still
> exits 1, the old API and workers keep running - run `bash scripts/deploy/update.sh` again.

An update replaces the API without stopping play (owner decision of 22.12.2026), without losing games (task 35.10) and
without leaving the site unanswered (task 39.113). It may run at any time, a running tournament included:

    git pull
    bash scripts/deploy/update.sh

`scripts/deploy/update.sh` builds the images, runs the migrations while the old API serves and games go on, starts a
second API from the new image beside the old one and stops the old one only when the new one is healthy and nginx has
looked `api` up again (15 s more: nginx learns the new address only when its answer expires), then recreates the workers
and `web`. New games pause only while the old API stops: a drain of a few seconds - players see "the server is
restarting", an arena search waits through it and pairs right after, a lobby search keeps its challenge and joins the
queue again when the drain ends (task 39.130), a round due meanwhile opens on the next minute's pass. Running games go on, and their players' sockets move to the new API (the client resends an unanswered move). A
new API that does not become healthy is removed and the old one keeps serving; whatever step fails, the script ends the
drain on its way out and exits 1 - read its log, fix, run it again. A release that changes the compose entry of `db`
or `redis` (a setting, a limit, the image) recreates that store too: before it builds anything the script compares the
store's running container with its entry (compose's config hash), runs the migrations alone (`--no-deps` - without it
`compose run` recreated a changed `db` first, with no drain) and restarts the store inside the handover's drain, which
then ends only when the new API reads it again - a few seconds more without new games; running games go on (a Redis
restart also fails the moves sent in its seconds; the client resends them). Task 39.222; the 0.19.92 deploy did it by
hand: drain 8.5 s, PostgreSQL back in 6.5 s. The migrations run against the `db` still running, so a new PostgreSQL major
version is a manual procedure (dump and restore), never an update. Until 22.12.2026 the script drained before the
migrations and waited up to `DRAIN_MAX_S` for every running game to end - and as the arenas run around the clock, the
0.19.30 update refused every new game for 10 minutes before it was stopped by hand.

- **Measure the handover on every update** (task 39.190). The pause of new games is what players feel, so each release
  pull request gets its numbers. Before `update.sh`, start the probe on the compose network (it asks the API's own
  `/health` twice a second, bypassing nginx's limit, and sees both APIs while they overlap):

      docker run -d --rm --name deploy-probe --network regence_default --entrypoint python \
          regence-backend:latest scripts/deploy/handover_probe.py probe

  After `update.sh`, save the log before stopping the container (`--rm` deletes the log with it), then read the report:

      docker logs deploy-probe > /tmp/probe-<version>.log 2>&1
      docker stop deploy-probe
      python3 scripts/deploy/handover_probe.py report /tmp/probe-<version>.log

  The report gives the probes and those left without an answer, the longest gap between answers, each version's first
  and last answer, each drain value with its count, and the drain's least and most length. Post it on the release pull
  request with the arena games started per minute around the update. A drain longer than a few seconds is a defect
  (owner decision of 22.12.2026). Never count the drain by hand: the API reports `draining`, and a count of `on` once
  published a pause of zero.
- **Migrations run with games going on.** A migration that holds a lock on a table players write (games, arena players,
  users) for long stalls their moves and game starts meanwhile: add a column as nullable or with a constant default,
  build an index `CONCURRENTLY`, backfill in batches.
- **Clocks.** A socket the old API closes (1012, service restart) comes back to the new API within a fraction of a
  second: the client waits 0.1-0.6 s after that close, spread so the sockets of a whole API do not arrive at once (task
  39.131). The restart of `web` drops every socket once more, without a close frame, until the new nginx listens (0.5-1 s
  in CI); during a live game the client meets that drop the same way, and for 3 s after either one it retries a failed
  attempt within 0.25-0.5 s instead of the doubling pause (task 39.137) - unless the server issued a ticket and still
  refused the socket, which ends the hurry, so a player's tabs never spend their ticket limit on it. Each of the two causes hurries at most once a
  minute (`QUICK_RECONNECT_FROM_MS`, `QUICK_RECONNECT_TO_MS`, `QUICK_WINDOW_MS`, `QUICK_RETRY_FROM_MS`,
  `QUICK_RETRY_TO_MS`, `QUICK_WINDOW_EVERY_MS` in `frontend/src/services/gameSocket.ts`). CI's production stack check
  fails when the new API keeps a socket waiting past `MAX_RESTART_GAP_MS`, or the new nginx past `MAX_WEB_GAP_MS`. The
  clock runs on meanwhile and the server does not give that time back: the lag refund returns only the measured delay of
  a move, not the gap. So a player to move pays about 0.2-0.8 s for the API and, for nginx, its downtime plus up to half
  a second and a ticket (the first attempt comes within 0.6 s, the next ones every 0.25-0.5 s) - and a player with less
  than that on the clock can lose on time in it - both accepted; the outage
  compensation (35.2) covers a stop of every API, not a rolling update.

For up to a few minutes two API versions serve side by side, so a release must read the Redis keys and pub/sub messages
of the previous one (a change of their shape goes out in two releases: first read both, then write the new one), and
both keep their database pools open (`tests/test_db_budget.py`: the steady pools of both fit `max_connections`). With
a plain `docker compose up -d` the 0.19.26 deploy left the site without an API answer for 17 s: the old API stopped
first, and `web` waited for the new one to be healthy (measured on the production stack: 12.7 s with `up -d`, 1.8-3.4 s
with the script; `proxy_connect_timeout 1s` in `frontend/nginx.conf` keeps a request to the stopped API's address from
hanging). CI's production stack job runs this script on the running stack and fails past 5 s without an answer or
past 20 s of refused new games (`scripts/ci/redeploy_gap.sh`, `MAX_GAP_S` and `MAX_PAUSE_S`).

- **The `backup` container keeps the old backup script after an update.** It runs `postgres:16-alpine` with
  `scripts/backup/pg_backup.sh` mounted as a file, so `docker compose build` and `up -d` leave it as it is, and `git pull`
  writes a new file the running container does not see (a file mount follows the old file). When the release changed the
  script (`git diff --stat HEAD@{1} -- scripts/backup` after `git pull` lists it), first check that no snapshot or check
  is running (`docker compose logs --tail 20 backup`), then `docker compose up -d --force-recreate backup`. It does not
  touch the games. The 0.13.0 update needed it (task 51.9).
- **The observability agent reads its changed config.** `ops/alloy` is mounted as a folder, so a pull changes
  `config.alloy` under the running agent, which reads it only when it starts or on SIGHUP. `update.sh` sends it SIGHUP
  after `web` is recreated - a reload, so the metrics have no gap (task 39.133; the 0.19.31 update needed it by hand:
  `docker compose kill -s SIGHUP alloy`). The signal is not the proof: `docker compose logs --tail 5 alloy` says
  "config reloaded"; a config the agent rejects leaves it on the previous one, with an error line instead.
- **The manual drain** is for a planned stop of the whole site (a restart of `db` or Redis, a move to another server),
  never for an update: `docker compose exec api python scripts/deploy/drain.py start`, then `... drain.py wait` until
  the running games end, the work, and `... drain.py stop`.
- `wait` gives up after `DRAIN_MAX_S` seconds (exit code 1, the number of games still running is printed): restart
  anyway or wait more. A game caught by a restart is not lost - its state is in Redis, the clocks are compensated for
  the downtime (35.2), the players reconnect by themselves.
- The drain ends by itself after `DRAIN_MAX_S` (default 15 minutes), so a forgotten `stop` cannot keep new games
  closed for long. `drain.py status` shows the state and the number of running games.
- On `SIGTERM` the API refuses new connections as soon as its processes begin to stop (uvicorn's supervisor reads its
  signals twice a second), so nginx sends them to the other API: its launcher (`src/serve.py`, the image's command)
  closes the listening socket in every process, where uvicorn's own supervisor kept it open until its last process ended
  and new connections waited unanswered for those 2-3 s (task 39.138). Then uvicorn
  finishes open requests for up to 10 s (`timeout_graceful_shutdown`), closes the game sockets with 1012 "service
  restart", and the clients reconnect to the new process; Docker waits `stop_grace_period: 20s` before killing.
- Risky changes ship behind feature flags (`src/core/feature_flags.py`): `FEATURES_OFF=<name>` in `.env` and
  `up -d` switch one off without a new release.

Migrations are applied automatically by the `migrate` service before `api` and `worker` are restarted. The puzzle
import (`puzzles`) runs after it, beside the started site. The rating copied into `puzzle_themes` (task 54.2) is NOT
NULL since migration `a7d2c4e6f8b1`: it fills any row still without one, then proves the rule with a CHECK validated
under a lock that lets puzzle picks and imports go on (the full scan took 0.42 s on production's 9.2 million rows), so
the column turns NOT NULL without the long ACCESS EXCLUSIVE scan; a lock it cannot take within `lock_timeout` fails the
`migrate` run before the API handover - the old API keeps serving, and the deploy is repeated. As the database owner,
`REINDEX INDEX CONCURRENTLY ix_puzzle_themes_pick` gives back the space its entries of the old, unfilled rows hold, and
`VACUUM ANALYZE puzzle_themes` refreshes the visibility map its index-only scans need - PostgreSQL keeps a parallel VACUUM's and a parallel query's shared memory in `/dev/shm`, `DB_SHM_SIZE` (512 MB;
Docker's default 64 MB failed this VACUUM on 28.12, task 39.222; on a server still at 64 MB run `VACUUM (ANALYZE, PARALLEL
0)`): `docker compose ps -a puzzles` shows `Exited (0)` when it
succeeded; on another code read `docker compose logs puzzles`, fix the cause and rerun `docker compose up -d puzzles`.

### The full open puzzle database (task 54.2)

The deploy loads only the shipped files (the subset of 27 thousand puzzles, the own endgame puzzles and the 1560
puzzles of the books, task 48.45) and re-tags at most `RETAG_AT_DEPLOY` puzzles
(`scripts/import_puzzles.py`). The full open database (≈6.2 million puzzles, CC0) is loaded by hand, once, at the
lowest priority: tagging costs ≈4.3 ms of one core per puzzle, so the whole dump takes hours. The load is idempotent and
resumable, so an interrupted run is simply started again.

    cd /opt/regence
    mkdir -p data/lichess && curl -o data/lichess/lichess_db_puzzle.csv.zst https://database.lichess.org/lichess_db_puzzle.csv.zst
    # how many rows pass the quality floor (no database):
    docker compose run --rm --no-deps -v "$PWD/data/lichess:/dump:ro" puzzles \
        python -m scripts.import_lichess_puzzles /dump/lichess_db_puzzle.csv.zst --count
    # the load, in the background (the service's low CPU weight, cpu_shares, keeps it behind the API and the engines;
    # nice only orders work inside its own container); the container is kept after it ends
    # (no --rm), so its output - the final counts or a traceback - stays readable:
    docker compose run --no-deps -d --name puzzle-load -v "$PWD/data/lichess:/dump:ro" puzzles \
        nice -n 19 python -m scripts.import_lichess_puzzles /dump/lichess_db_puzzle.csv.zst
    docker logs -f puzzle-load    # when it has ended: docker rm puzzle-load

While the load runs the puzzle page keeps the previous catalogue summary (marked stale); it is rebuilt at the end
(≈1 minute at 6 million), and a deploy in the middle rebuilds it too - the load waits that rebuild out (up to about
five minutes, task 39.219) instead of dying on its table lock. The API processes pick up the new counts at
their next restart, which is the next deploy. Disk: ≈2 GB in PostgreSQL for ≈4 million puzzles with their themes and
indexes, plus the same again in the WAL archive until the next base backup, and every later dump is larger by it -
check `df -h` before the load (76 GB were free on 27.12.2026). After a `TAG_VERSION` bump, every deploy re-tags its
share; to re-tag all at once instead, run `nice -n 19 python -m scripts.import_lichess_puzzles --retag` the same way.

### What people play: one month counted on the server (task 54.6, stage 1)

Not needed by the site yet: it measures the size of the "what people play" aggregate on one whole month so the owner
can choose its depth and threshold (`docs/RESEARCH.md`, "What people play: one month measured"). It streams the
monthly dump from Lichess (nothing is downloaded first), and writes ≈52 GB of temporary runs for November 2026, deleted
after the merge, and one result file of a few GB. Check `df -h` first. It takes about two days at the lowest priority,
one worker plus the merging process. An interrupted run is not resumed: start it again and delete the old
`run-*.run` files.

    cd /opt/regence
    mkdir -p data/people && chown 10001:10001 data/people    # the image's user writes the runs and the result
    # the cap of the puzzles service (PUZZLES_MEM_LIMIT, 2g) is raised for this run: ≈0.5 GB a worker plus the merge
    PUZZLES_MEM_LIMIT=3g docker compose run --no-deps -d --name people-stats -v "$PWD/data/people:/out" puzzles \
        nice -n 19 python -m scripts.measure_people_stats --month 2026-11 --games 200000000 --workers 1 \
        --build /out/people-2026-11.bin --min-games 5 --run-cells 4000000
    docker logs -f people-stats    # the final JSON names the counts and sizes; then docker rm people-stats

`--variant chess960` does the same for a Chess960 month (≈2 minutes on 6 cores, task 54.7); with `--workers 6` raise
the cap to match (`PUZZLES_MEM_LIMIT=5g`).

### The open evaluation base (task 54.3)

The mentor (move check, advice, hints) and the bots' draw offers answer a position from the open lichess evaluation
dump (CC0) without the engine when the dump holds it searched at least as deep as the mentor's own search. Off until a
file is built and named. The build reads the 22.6 GB dump in one pass (≈110 µs a line, ≈13 hours of one core for 419
million lines) and writes ≈5.9 GB, with the same again of temporary space beside the output:

    cd /opt/regence
    mkdir -p data/lichess data/evals && chown 10001:10001 data/evals    # the image's user writes the output
    curl -o data/lichess/lichess_db_eval.jsonl.zst https://database.lichess.org/lichess_db_eval.jsonl.zst
    docker compose run --no-deps -d --name eval-build \
        -v "$PWD/data/lichess:/dump:ro" -v "$PWD/data/evals:/out" puzzles \
        nice -n 19 python -m scripts.build_eval_store /dump/lichess_db_eval.jsonl.zst /out/evals.bin
    docker logs -f eval-build    # when it has ended: docker rm eval-build

Then set `EVAL_STORE_PATH=/srv/evals/evals.bin` in `.env` (`api` mounts `data/evals` read-only there; the mentor and
the bots' draw offers run in it) and recreate it with the next deploy. A rebuild (a newer dump) runs the same command
beside the running site: the new file replaces the old one only when complete, and `api` reads it after its next
restart. A missing or foreign file is logged once and the engine answers as before. The
dump itself (`data/lichess/lichess_db_eval.jsonl.zst`) can be deleted after the build.

A base built before task 54.10 (header `RGEVAL01`, polyglot keys) is refused (logged once by each API process - expect
that many Sentry events after the update), and the engine answers as without a base until the file is rebuilt by this
version: by the command above, or by the monthly refresh (below), which treats a missing base or one of another format
as due even when the published dump was already imported.

### What people play in the opening explorer (task 54.6)

The explorer can also show the moves people played from a position in Lichess rated games, with counts and results,
filtered by rating band and speed. Off until a file is built and named. One month (≈95 million games) is counted by
`scripts/measure_people_stats.py --build` in ≈43 core-hours with ≈52 GB of temporary run files (figures:
`docs/RESEARCH.md`, "What people play: one month measured"). Put the built file in `data/evals` (already mounted
read-only into `api` at `/srv/evals`) and set `PEOPLE_STATS_PATH=/srv/evals/people.bin` in `.env`; `api` reads it after
the next recreate, and a rebuilt file renamed over it within a minute. A missing or broken file is logged once and the
explorer shows only the site's own games.

The Chess960 explorer (task 54.7) reads its own file the same way: all Chess960 months counted into one file
(`scripts/measure_people_stats.py --build --variant chess960 --month 2013-08..2026-11`, ≈600 MB with the "≥ 5" cut,
figures: `docs/RESEARCH.md`), put in `data/evals` and named by `PEOPLE960_STATS_PATH=/srv/evals/people960.bin`. Empty -
the Chess960 explorer answers the position without people's moves.

### The monthly refresh of the Lichess dumps (task 54.8)

The `data-refresh` service (`scripts/refresh_lichess_data.py`, rules - `src/services/data_refresh.py`) reads
`https://database.lichess.org/sha256sums.txt` once a day. When the puzzle or evaluation dump there has a checksum it has
not imported, it checks the free disk, downloads the dump into `data/lichess`, verifies the SHA-256, loads the puzzles
(new ones added) or rebuilds `data/evals/evals.bin` (the API opens the new file within a minute, no restart), deletes
the dump and records the result in `data/lichess/refresh-state.json`. It runs at the lowest CPU priority on at most one
core with a low CPU weight against the other containers (`cpu_shares`, `JOB_CPU_SHARES`). An evaluation rebuild takes ≈13 hours and ≈35 GB of disk while it runs (the 22.6 GB dump, the output and the same
again of temporary space); a puzzle refresh takes ≈7 hours of one core for a full dump, less when most puzzles are
already loaded.

It starts only with its profile - the owner's switch:

    cd /opt/regence
    mkdir -p data/lichess data/evals && chown 10001:10001 data/lichess data/evals   # the image's user writes there
    echo 'COMPOSE_PROFILES=data-refresh' >> .env          # optional: DATA_REFRESH_SOURCES=puzzles (no evaluation base)
    docker compose up -d data-refresh
    docker compose logs --follow data-refresh            # refresh_lichess source=... outcome=...
    docker compose run --rm --no-deps data-refresh python -m scripts.refresh_lichess_data status

Set `EVAL_STORE_PATH=/srv/evals/evals.bin` so the API reads the base it builds. Outcomes other than `imported` or
`current` (`no_room`, `checksum_mismatch`, `download_failed`, `import_failed`, `sums_unavailable`) are tried again at the
next daily check (`size_unknown` and `disk_error` too; leftovers of an interrupted refresh are removed first). An update
(`scripts/deploy/update.sh`) leaves a refresh that is running on its old image, so the hours of a rebuild are not
lost, and moves the service to the new image at the next update that finds it idle. Set `DATA_REFRESH_ALERT_WEBHOOK_URL` (it can be the same as `BACKUP_ALERT_WEBHOOK_URL`) to be told
of a failure. To stop it, run `docker compose stop data-refresh` and remove the profile from `.env`.

> The release from sprint 7 changes the token format: all users will log in again once.

> **Rename michess → regence (2026-11-19).** In `.env.example` the database and its user are now `regence_db` /
> `regence_user`. If the server already runs with the previous `michess_db` / `michess_user`, you can leave everything as is: the names
> are set by the server's `.env`. To rename (before `up -d`, with `api` and `worker` stopped):
>
>     docker compose stop api worker beat
>     docker compose exec db psql -U michess_user -d postgres >       -c "ALTER DATABASE michess_db RENAME TO regence_db" >       -c "ALTER ROLE michess_user RENAME TO regence_user" >       -c "ALTER ROLE regence_user PASSWORD '<password from .env>'"
>
> (a renamed role loses its password — the last command sets it), then in `.env` set
> `POSTGRES_USER=regence_user`, `POSTGRES_DB=regence_db` and perform the update as above. The migration itself renames the source of own puzzles
> `michess` → `regence`; the login cookie moves over on the first session refresh (section 8b).

## 4. HTTPS

The domain is `regence.club`, DNS and proxy are Cloudflare (Free plan, zone active; records are changed only there, not in GoDaddy).
By default nginx in the `web` image listens only on HTTP (port `HTTP_PORT`): this way it can be put behind any
load balancer, and health checks and the CI build do not require certificates. Any external proxy must pass
`Upgrade`/`Connection` for WebSocket (`/api/v1/ws/`) and replace, not append to, `X-Forwarded-For`: the limits on login
attempts and on engine requests are counted by client IP.

**Scheme with Cloudflare (SSL/TLS mode — Full (strict); do not enable Flexible):**

1. **DNS.** In Cloudflare add an A record `@` → server IP (Proxied); `www` (a CNAME to `regence.club`) already exists.
   WebSockets work through the Cloudflare proxy without separate setup. SSL/TLS → Edge Certificates: enable
   *Always Use HTTPS* and *Automatic HTTPS Rewrites*.
2. **Origin certificate.** SSL/TLS → Origin Server → Create Certificate (up to 15 years, `regence.club` and `*.regence.club`).
   Save on the server `deploy/certs/origin.pem` and `deploy/certs/origin.key` (permissions 600; the `deploy/` folder does not
   go into git, do not publish the key).
3. **Client address.** `scripts/deploy/cloudflare_ips.sh nginx` writes `deploy/cloudflare_real_ip.inc`: nginx takes the client IP
   from `CF-Connecting-IP`, but only from Cloudflare addresses (from other sources `CF-Connecting-IP` is ignored, so it cannot
   be forged). It then goes to the API as `X-Forwarded-For` — for limits, logs and anti-cheat.
4. **Launch.** `docker compose up -d` (the TLS file comes from `COMPOSE_FILE` in `.env`, section 1) — adds port 443
   (`HTTPS_PORT`) with `frontend/nginx-tls.conf`; HSTS is sent only over HTTPS (a year with includeSubDomains since
   task 36.12, `map $hsts_value` in `frontend/nginx.conf`; no `preload` — the owner's decision, it is hard to undo). The
   other headers (CSP with `upgrade-insecure-requests` and violation reports to `/api/v1/csp-report`, COOP, CORP) are in
   `frontend/security_headers.inc`; violations show up in the API log as `csp_violation`.
5. **Close the origin against bypass.** In the Hetzner Cloud Firewall `regence-fw` (section 0) allow TCP 80 and 443
   only from the Cloudflare ranges - `scripts/deploy/cloudflare_ips.sh print` lists them. Not `ufw`: Docker's published
   ports bypass it, so a `ufw` rule would look closed while the origin stays open. The ranges change rarely: once a
   month rerun `cloudflare_ips.sh nginx` (then `docker compose restart web`) and compare `print` with the firewall
   rule. This rule is the origin's only guard: nginx itself serves any address that reaches it (TD-25), so never widen
   it to "any".
6. **Cache.** Rules → Cache Rules: a rule "`/api/*` — Bypass cache" (and everything with authorization); cache only
   the frontend static files (the build's hashed files directly in `/assets/` are served with `immutable`, the unhashed
   pieces and textures in its subfolders for an hour - `frontend/nginx_locations.inc`). Cloudflare itself prepends its own lines to
   `robots.txt` (AI bots: search and agents allowed, training blocked); our own `frontend/public/robots.txt` blocks `/api/`.
7. **Do not enable** without agreement Bot Fight Mode (on Free it breaks API clients and webhooks), Under Attack and Development
   Mode. To protect login and registration, use Rate Limiting rules on `/api/v1/auth/*` instead of Bot Fight Mode; DNSSEC —
   enable it in Cloudflare and add the DS record in GoDaddy (DNS → DNSSEC). We do not put Cloudflare tokens in the repository:
   if API access is needed, use a separate token with only Zone → DNS Edit for `regence.club`, kept in the server's secrets.
8. **"Maintenance" page (502/503/504).** The ready file is `frontend/public/maintenance.html` (self-contained, English
   only, its own artwork). On the Free plan Cloudflare does not allow custom error pages ("Custom Errors" — from the
   Pro plan). After moving to Pro: Rules → Custom Error Rules → a rule on `http.response.code in {502 503 504}`
   (and `cf.response.1xxx_code`/521–524 for a downed server), the response is the HTML from this file, response code 503. Without Pro
   a player sees the standard Cloudflare page during an outage; we do not put a Worker on all traffic for this (an extra hop for
   game WebSockets).
9. **Waiting page before launch.** Until 06.12.2026 `regence.club` and `www` were served by the Worker `regence-landing`
   (`ops/landing`, deployed with `cf deploy` in that folder; the page is English only). At the launch it was detached
   from the domains (Workers & Pages → regence-landing → Domains) and only then the A record `@` (proxied) and the CNAME
   `www` → `regence.club` were added; the Worker itself is kept for a rollback - attach a domain back to it and remove
   the A record to show the waiting page again.

In the server's `.env`: `PUBLIC_BASE_URL=https://regence.club`; `COOKIE_SECURE` turns on by itself when `ENVIRONMENT=production`. Production refuses to start with `COOKIE_SECURE=false`
or with the example `POSTGRES_PASSWORD` of `.env.example` (`scripts/deploy/make_env.py` draws a random one).

## 5. Backups

### Targets: RPO and RTO (task 35.11)

| What is lost | RPO - data that may be lost | RTO - until the site works again |
|---|---|---|
| A mistake in the data (a bad migration, a wrong delete), the server is fine | **≤ 1 minute**: point-in-time recovery to just before the mistake (WAL archive on the server) | **≤ 1 hour** |
| The whole server or its disk, the off-server copy is on (`--profile offsite`) | **≤ 6 minutes**: WAL is archived at least every minute and copied off the server every 5 | **≤ 4 hours** (a new VPS, `git clone`, `.env`, the copy downloaded, `pitr-restore`) |
| The whole server, **no** off-server copy | **everything** | - |

**The off-server copy is mandatory before launch** - without it the third row applies. It needs a storage account and its
keys (the owner, `ToDo.md`, owner section). Games in progress are written to the `games` table on every move (35.1), so they are
covered by the same RPO; only the clocks of the last seconds and the lobby (Redis) are not.

The numbers are checked by the **restore drill**: once every `BACKUP_DRILL_EVERY_DAYS` days (30) the `backup` service
restores the latest snapshot and the latest base backup + WAL on the side (the database itself is not touched), times
both and appends one JSON line to `BACKUP_DIR/drills.log` (`ok`, seconds, user and game counts next to the live
ones). A failure is an `ERROR` line and an alert (`BACKUP_ALERT_WEBHOOK_URL`). Once a month, read the last line of
`drills.log`; if a drill took longer than the RTO, or the counts are far from the live ones, that is an incident.
A backup that the real restore would refuse fails the drill too: a base backup whose archive does not unpack
(a damaged gzip trailer leaves every file unpacked, but tar exits with an error) is `"ok": false`, its reason in
the service's log (task 39.179); so is a drill that cannot read the live counts. CI's production stack job runs the
drill on such a damaged copy. `pitr-restore` reads the base archive through before it touches the database files:
one that does not unpack leaves them in place.

    docker compose run --rm --no-deps backup drill   # a drill right now

The first drill (02.12.2026, a test database on Docker): the dump restored in 1 s, base backup + WAL in 5 s with every
row written after the base backup back; a deleted table was brought back to the second before the delete.

### Snapshots

The `backup` service takes a DB snapshot immediately at start and then every `BACKUP_INTERVAL_HOURS` hours
(24 by default) into the host folder `BACKUP_DIR` (`./backups`): `regence_YYYYmmdd_HHMMSS.dump`,
`pg_dump -Fc` format. Snapshots older than `BACKUP_KEEP_DAYS` days (14) are deleted.

**Copy `BACKUP_DIR` off the server** (rsync, `rclone` to object storage): a copy
on the same disk will not survive the loss of the disk or the server.

**Restore verification runs by itself:** after a snapshot the `backup` service, once every `BACKUP_VERIFY_EVERY_DAYS` days (7;
0 — disabled), restores the latest snapshot into a throwaway side server; a snapshot without a single player counts as failed (task 45.20). A snapshot or verification failure is written to the log as an
`ERROR` line and sent by POST request to `BACKUP_ALERT_WEBHOOK_URL`, if set (the receiver can be anything: Slack, a bridge to Telegram,
a monitoring service).

**The check and the drill never restore into the live database server (task 51.9).** Each restore goes into a
throwaway PostgreSQL server started inside the `backup` container: a fresh `initdb` (or the base backup) in
the container's `/tmp`, its own port and a local socket, no TCP, no WAL archiving, no fsync. It is
stopped and deleted when the check ends, also when it fails. A `docker stop` while the service waits for the next
snapshot stops it at once; one that lands in the middle of a restore may kill the container before the cleanup runs
(the shell handles the signal only when the restore's command returns), and then the next check deletes the leftover
files before it starts. A restore into the live `db` server would write WAL as large as the whole database (archived into `BACKUP_DIR/wal` and shipped off the server),
double its disk for the duration and take the disk I/O of live games. The only query the live server sees is the
drill's read-only count of users and games. What it costs instead: free space on the Docker disk about the size of the
database while a check runs, within the `backup` container's own limits (1 CPU, 512 MB of memory). CI's production stack
job proves it: a database named like the old check's (`<POSTGRES_DB>_restore_check`) comes through `verify` and `drill`
on the live server with the same oid.

**An off-server copy** is the optional service `backup-offsite` (rclone), enabled by a profile:

    docker compose --profile offsite up -d

The storage is described by `BACKUP_OFFSITE_PATH=offsite:<bucket>` in `.env` and by the `RCLONE_CONFIG_OFFSITE_*`
variables in their own file **`.env.offsite`** next to it (an example for an S3-compatible one is in `.env.example`; the list
of storage types is in the rclone documentation). The rclone container gets only that file and its `BACKUP_*` settings,
never the whole `.env` with `SECRET_KEY` and the database passwords (task 39.104); `.env.offsite` is ignored by git like `.env`.
**Upgrading from 0.19.10 or older:** move the `RCLONE_CONFIG_OFFSITE_*` lines from `.env` into `.env.offsite` before
`up -d`, or the copy fails (and alerts). The optional `env_file` entry needs Docker Compose 2.24 or newer. Every `BACKUP_OFFSITE_INTERVAL_MIN`
minutes (5) the new snapshots, base backups and archived WAL are copied (rclone sends only new files;
`scripts/backup/offsite.sh`). Old files are deleted by the storage's own **lifecycle rule**, set to
`BACKUP_OFFSITE_KEEP_DAYS` days (30; at least `BACKUP_KEEP_DAYS`, so `base/` and its `wal/` age out together) - not by the
server: its key needs only the rights to list and write, so a compromised server cannot wipe its own off-server copy.
Once a day the service lists the storage, and files older than `BACKUP_OFFSITE_KEEP_DAYS` + 2 days (a missing or broken
rule - the copy would grow forever) are an `ERROR` line and an alert (task 45.20). A storage account, the key and the
lifecycle rule are on the owner.

**Google Drive (production since 31.12.2026, owner decision):** the copy goes to the folder `REGENCE_DUMPS` at the root of
the owner's Drive, encrypted on the server before it leaves (an rclone `crypt` remote over a `drive` remote; file names
stay readable with a `.bin` ending, contents do not; the crypt password is kept by the owner - without it the copy
cannot be read). Drive has no lifecycle rules, so `BACKUP_OFFSITE_PRUNE=1` makes the service delete the copy's files older
than `BACKUP_OFFSITE_KEEP_DAYS` once a day, right before the check (`offsite.sh prune`), and only when the copy holds a
snapshot and a base backup younger than 2 days and no more than `BACKUP_OFFSITE_PRUNE_MAX_PCT` (50) percent of its files
would go, and no file of it is dated more than an hour ahead of the server's clock. A daily prune takes about one day's
files, so the alert "... more than 50%: nothing was pruned" means: check `date` on the server first (a clock that
jumped ahead makes every file look old). After a deliberate long pause in pruning (a copy that was off for 15 days or
more), prune once by hand, never by putting 100 into `.env`:

    docker compose --profile offsite run --rm --no-deps -e BACKUP_OFFSITE_PRUNE_MAX_PCT=100 backup-offsite prune

The alert "... dated after ...: nothing was pruned" means the clock ran ahead and was set back: the files it names were
copied with future times; once the clock is right, delete them from the copy by hand (`rclone deletefile` on each,
through the crypt remote), as the newer backups replace them. Not caught: a clock jump under about half of
`BACKUP_OFFSITE_KEEP_DAYS`, which trims that many days of history. Set `BACKUP_OFFSITE_KEEP_DAYS` above
`BACKUP_KEEP_DAYS` + 1 (local files live a day past their limit, and a file the copy deletes while the server still keeps it is sent again). The key
holds the right to delete, the price of this storage. Deleted files go to Drive's trash for 30 days (an undo), so the
copy takes up to twice its size on the account.

Access is the scope `drive.file`: only the files rclone creates. Google's shared rclone sign-in is rate-limited, so the
remote uses the owner's own OAuth client (Google Cloud project `regence-backup`, Drive API on, audience External and
**published** - an app in testing loses its token after 7 days - client type Desktop app). The token is made on a machine
with a browser, with the scope given explicitly (a plain `rclone authorize drive` asks for the whole Drive):

    rclone config create gdrive drive scope=drive.file client_id=<id> client_secret=<secret> --config ./gdrive.conf

Do not create `REGENCE_DUMPS` by hand: `drive.file` cannot see a folder rclone did not make, and rclone would make a
second one next to it; the first copy creates it. `.env.offsite` (the token in single quotes, so Compose never reads a
`$` in it; no comment on a value line):

    RCLONE_CONFIG_GDRIVE_TYPE=drive
    RCLONE_CONFIG_GDRIVE_SCOPE=drive.file
    RCLONE_CONFIG_GDRIVE_CLIENT_ID=<id>
    RCLONE_CONFIG_GDRIVE_CLIENT_SECRET=<secret>
    RCLONE_CONFIG_GDRIVE_TOKEN='{"access_token":...}'
    RCLONE_CONFIG_OFFSITE_TYPE=crypt
    RCLONE_CONFIG_OFFSITE_REMOTE=gdrive:REGENCE_DUMPS
    RCLONE_CONFIG_OFFSITE_FILENAME_ENCRYPTION=off
    RCLONE_CONFIG_OFFSITE_DIRECTORY_NAME_ENCRYPTION=false
    RCLONE_CONFIG_OFFSITE_PASSWORD=<the output of rclone obscure>

and in `.env`: `BACKUP_OFFSITE_PATH=offsite:`, `BACKUP_OFFSITE_PRUNE=1`, `BACKUP_OFFSITE_KEEP_DAYS=16`. To read the copy on
any device: rclone with the same two remotes (a token from `rclone config create` as above, the same crypt password),
then `rclone copy offsite: ./backups`.

    # a snapshot right now (for example, before an update with migrations)
    docker compose run --rm --no-deps backup once

    # check: the latest snapshot is restored into a throwaway side server and readable
    docker compose run --rm --no-deps backup verify

Check restoration regularly (at least once a week, for example with a cron job running `verify`):
a snapshot that cannot be restored will be discovered only on the day of the disaster.

### Point-in-time recovery (WAL archive and base backups)

The `db` service archives every finished WAL segment (the database's change log) into `BACKUP_DIR/wal`, at least
every `WAL_ARCHIVE_TIMEOUT_S` seconds (60). After every snapshot the `backup` service also takes a base backup
(`BACKUP_DIR/base/base_YYYYmmdd_HHMMSS`, `pg_basebackup`); base backups older than `BACKUP_KEEP_DAYS` go, and the WAL
older than the oldest kept one with them. A base backup plus the WAL after it restore the database to any second
since that base backup. Each segment is flushed to disk before its rename and the folder after it (`sync`, task
39.213): PostgreSQL drops a segment once it is archived, so a host crash right after must not leave an empty `.gz`.
`BACKUP_DIR` must therefore be a local disk (ext4, xfs, btrfs): some network or FUSE file systems refuse to flush a
folder, every archive attempt then fails and `pg_wal` grows (the `RegenceWalArchiveFailing` alert). Segments are stored gzipped (`<segment>.gz`): the timeout closes a 16 MB segment every minute
while anything is written, mostly empty, so a plain archive grew by about 23 GB a day for 0.15 GB of real WAL
(16.12.2026); compressed, a segment is tens of KB. Plain segments archived before that are still restored and cleaned
up, and can be compressed in place, one at a time and atomically (`gzip -c f > f.gz.tmp && mv f.gz.tmp f.gz && rm f`;
`pg_backup.sh` reads both forms).

    docker compose run --rm --no-deps backup base     # a base backup right now

To undo a mistake or recover after a crash (the time is UTC, just before the mistake; without it - the end of the archive):

    docker compose stop api worker beat db
    docker compose --profile restore run --rm --no-deps backup-restore pitr-restore base_20261202_095632 "2026-12-02 09:57:10+00"
    docker compose up -d

Only the `backup-restore` service (the `restore` profile, started on demand) mounts the live database files; the everyday
`backup` service cannot touch them. After a fresh `initdb` of the database volume (not a restore), move the old
`BACKUP_DIR/wal` aside first: a new cluster numbers its WAL from the start again, and archiving refuses a segment whose
name exists with other content - visibly, but `pg_wal` then grows until it is cleared. `pitr-restore` first saves the current database files to `BACKUP_DIR/pre_restore_<time>.tar.gz`, then replaces them;
the next start of `db` replays the WAL up to that time, logs `recovery stopping before ...` and `archive recovery
complete` and opens the database. Take the newest base backup older than the target time. On a new server, first put
the off-server copy back into `BACKUP_DIR` (`rclone copy offsite:<bucket> ./backups`).

The database's network logins (including the base backups' replication login) require a password:
`scripts/backup/pg_hba.conf`.

### Restoring a snapshot

    docker compose stop api worker
    docker compose run --rm --no-deps backup restore regence_20261111_094729.dump
    docker compose up -d

`restore` replaces the contents of the working database in one transaction (on error the database stays as
it was). If the snapshot was taken on an older schema version, the `migrate` service will catch it up on `up`.
The state of games in progress is stored in Redis (AOF) and is not covered by the DB snapshot.

**Move durability (task 35.1).** Redis runs with `--appendfsync always`: every write reaches the disk before Redis
replies, so a move acknowledged to the players survives a crash of Redis or of the server. The API checks this at
startup and logs an error if Redis runs otherwise (`game_state.check_redis_durability`; a managed Redis that forbids
`CONFIG GET` gets a warning instead). The `games` table is a copy: if writing it fails after a move, the game is queued
in `games:db_sync_pending` and the timeout-loop leader catches it up within a tick; the alert `RegenceDbCopyLagging`
fires if a copy stays behind for a minute.

**Redis memory cap (owner decision of 11.12.2026).** Redis has its own cap `--maxmemory ${REDIS_MAXMEMORY:-600mb}`
(~60% of the container's `REDIS_MEM_LIMIT`; the rest covers fragmentation - RSS runs 10-30% above `used_memory` - and
the AOF rewrite fork) with `--maxmemory-policy
noeviction`: at the cap new writes are refused, no key is ever evicted, and the kernel does not kill the container. The
API checks it at startup (`game_state.check_redis_memory_cap`); `RegenceRedisMemoryHigh` warns at 85% of the cap and
`RegenceRedisNoMemoryCap` when there is no cap at all. The
first deploy with this setting recreates the `redis` container (its command changed): live games pause for the few
seconds of the restart and continue from the AOF. To apply it without waiting for that deploy:
`docker compose exec redis redis-cli CONFIG SET maxmemory 600mb` and `... CONFIG SET maxmemory-policy noeviction`.

**No time lost to an outage (task 35.2).** Every API process writes a heartbeat to Redis every 0.5 s, on a task of its
own (a slow timeout pass is not an outage, task 39.39). A process that starts after a gap of 5 s or more (a crash, a
deploy, a host reboot) first moves the clocks of every running game forward by the gap, before it serves any move; the
same happens on the first beat after Redis was unreachable for 5 s or more; a game recovered from the database after a
Redis loss restarts the mover's clock at that moment. The log line `Server outage of N ms` records each compensation.

## 6. Monitoring

**Grafana Cloud: metrics, logs and alerts (owner decision 09.12.2026).** Logs used to live only in the containers, and
`docker compose logs` lost them on every deploy (a reload report of 09.12 could not be read back); the alert rules had
no Prometheus to run them. The agent `alloy` (Grafana Alloy, `ops/alloy/config.alloy`) now sends three things to a
free Grafana Cloud stack: the metrics of `api:8000` and the three workers (`:9101`), the host's CPU, memory and disk
(job `node`), and the backend's JSON log lines - already masked by `src/core/privacy_scrub.py`; nginx lines with the
players' IP addresses, PostgreSQL and Redis stay on the server. It reads Docker's log files and the host's `/proc` and
`/sys` read-only, not the Docker socket and not the host's root (the free space of `/` is measured through its own data
volume, which lives on that disk); it runs with no capability but `DAC_OVERRIDE`, a read-only root filesystem and is
limited to 0.25 CPU and 256 MB. Setup, once:

1. Grafana Cloud: create a stack in the **EU** region (players' log lines stay in the EU). On its page note the
   Prometheus "Remote Write Endpoint" and "Username", and Loki's URL (append `/loki/api/v1/push`) and "User".
2. Administration -> Access policies: a policy `regence-agent` with `metrics:write` and `logs:write`, a token of it in
   a file outside the repository (`chmod 600`). Administration -> Service accounts: an account `regence-alert-rules`
   with the role Editor (it reads and writes alert rules and folders), a token of it in another file.
3. In `.env`: `COMPOSE_PROFILES=observability`, the four `GRAFANA_CLOUD_*` addresses and users,
   `GRAFANA_CLOUD_TOKEN_FILE` (the file path), `GRAFANA_URL` (`https://<stack>.grafana.net`) and
   `GRAFANA_ALERTING_TOKEN_FILE`, then `docker compose up -d`. A new token needs a minute or two before Grafana accepts it.
4. Alerting -> Contact points: an e-mail receiver; Alerting -> Notification policies: make it the default policy's
   contact point. Then `bash scripts/deploy/load_alert_rules.sh` - the rules of `ops/prometheus/alerts.yml` become
   Grafana-managed rules in the folder `regence` (rerun it after every change of the file). Not the stack's Prometheus
   ruler: its rules notify through the ruler's own Alertmanager, which has no receiver, so they reach nobody (15.12.2026).
5. Explore -> Loki: `{component="api"} |= "client_error"` finds the page error reports; `| json | game_id="20767"`
   follows one game. The developer reads the same data through the Grafana Cloud connector of the owner's claude.ai
   account (WORKFLOW.md section 6).

The agent checks: `docker compose logs alloy` (no "error" lines; "connection refused" means a wrong address), and in
Grafana Cloud `up{job="regence"}` is 1 for four targets and `nginx_up{job="nginx"}` is 1 (the `nginx-exporter`
service, TD-38).

**At launch, before Prometheus** (cold audit 06.12, task 39.36; still true until the Grafana Cloud setup above is done):
the stack has no Prometheus or Alertmanager of its own, so the alerts in `ops/prometheus/alerts.yml` fire only once one
scrapes the server. Until then two alarms must exist:
an outside uptime check (any free monitor, every minute) on `https://regence.club/health/ready` (UptimeRobot since
06.12.2026; the free plan checks every 5 minutes, so an outage shorter than that may pass unreported), and
`BACKUP_ALERT_WEBHOOK_URL` in `.env` for failed backups (section 5).

**Logs and bug analysis.** Each log line is json (in production; `LOG_FORMAT=auto`) with the fields `ts`, `level`,
`component` (api/worker), `msg` and context: `request_id` (an end-to-end request number, also in the response header
`X-Request-ID`), `user_id`, `game_id`, `ws_id`, `task`. Requests are written as an `http_request` line (route template, status,
duration), player actions over WebSocket as `ws_action`, connection and closing as `ws_connected` / `ws_disconnected` (the close
code distinguishes a page reload from a network drop), worker tasks as `task_started` / `task_finished` /
`task_failed`. The page sends error reports (`client_error`: a render error, an unhandled exception,
a page reload with the trail of events before it) — `src/api/client_errors.py`. There are no passwords, tokens or request bodies in the log.
The console of every container (the backend, `db`, `redis`, `web`, the backups and `alloy`) is rotated by the Docker driver (5 files of
20 MB, the `x-logging` anchor of `docker-compose.prod.yml`). Analysis by a key:

    docker compose logs --no-log-prefix api worker \
      | python scripts/trace_logs.py game_id=20767          # or request_id=…, user_id=…, tournament_id=…
    python scripts/trace_logs.py user_id=1 --level WARNING logs/api.jsonl logs/worker.jsonl   # development

The chain for a complaint: find the `client_error`, take `related_request_ids` and analyze each number with the same script.
`LOG_FILE` (optional) writes a json file with rotation — in development `start_dev.ps1` sets it (`logs/`).

**Errors — Sentry** (owner decision 09.12.2026: sentry.io, the free plan, EU data region; two projects - `regence-api`
(Python) and `regence-web` (React)). Set `SENTRY_DSN` in `.env` (a Python project in Sentry or a compatible
GlitchTip) and restart `api` and `worker`. The Sentry connector of the owner's claude.ai account lets the developer
read the same issues. Sentry receives unhandled exceptions and everything that
is logged as an error: failures of WS actions, of the timeout loop, of background analysis. Cookies, authorization
headers, request bodies and IPs are not sent; the user is only a numeric id, and e-mail addresses, IPs, tokens and
link tokens are masked in every message, stack and breadcrumb (`src/core/privacy_scrub.py`, on the page
`frontend/src/services/sentryScrub.ts`). Log lines pass the same masking. `SENTRY_TRACES_SAMPLE_RATE` (for example, `0.05`) enables
sampled performance tracing; it also brings back Sentry's Redis, asyncpg and SQLAlchemy integrations, about 65 us of CPU
per command and query (left out at 0, task 40.7). For the page (project `regence-web`) the DSN is set at image build time:
`VITE_SENTRY_DSN` in `.env` next to compose (passed as a build argument of the `web` service; in development — `frontend/.env`).
**Page source maps** (readable traces instead of `index-4f3a.js:1:20431`): when the `web` image is built with a token, the maps
are uploaded to Sentry (`@sentry/vite-plugin`, `frontend/vite.config.ts`) and removed from the build — the site does not serve them. The token is
Sentry → Settings → Auth Tokens (scopes `project:releases`, `org:read`); save it to a file outside the repository and
specify `SENTRY_AUTH_TOKEN_FILE=/path/to/file` next to compose (passed as a BuildKit secret, it does not end up in the image layers).
Without the file no maps are created and the build is ordinary. Matching is by Debug ID inside the files — no release name is needed.
Screen recording (Session Replay) and personal data are not enabled; the address for Sentry reports is allowed in the CSP
(`frontend/security_headers.inc`). Events carry the tags `request_id`, `user_id`, `game_id` — use them to find the log line.

**Metrics — Prometheus.** The API serves `GET /metrics` (a sum over all uvicorn processes). The
path is not published externally — nginx proxies only `/api/` and `/health`; Prometheus must be on the
compose network (or publish the `api` port only on an internal interface):

    scrape_configs:
      - job_name: regence
        static_configs:
          - targets: ["api:8000", "worker:9101", "worker-simulation:9101", "worker-notify:9101"]

The Celery workers serve their own metrics (port `WORKER_METRICS_PORT`, set by `docker-compose.prod.yml`): these hold the
engine time in background analysis (`kind="analysis"`) and in bot games (`kind="simulation"`). The total engine budget is
`sum(increase(regence_engine_seconds_total[1d]))` over all three targets.

| Metric                                     | What it shows                                               |
|--------------------------------------------|-------------------------------------------------------------|
| `regence_ws_connections`                   | open WebSocket connections                                  |
| `regence_ws_actions_total{action,outcome}` | WS actions: `ok`, `ignored`, `rejected`, `error`, `rate_limited` |
| `regence_ws_action_seconds{action}`        | processing time; `action="make_move"` — move latency        |
| `regence_db_pool_checked_out`              | busy DB pool connections (the limit is `DB_POOL_SIZE + DB_MAX_OVERFLOW` per process) |
| `regence_db_pool_get_seconds`              | time to get a DB connection from the pool: the wait for a free one, opening a new one, the pre-ping (task 40.7) |
| `regence_db_connections_opened_total`      | DB connections the pool opened; growth under load means overflow connections opened and closed again (a reconnect after a failed pre-ping counts too) |
| `regence_game_finish_phase_seconds{phase}` | each step of recording a result (task 40.7): `redis_read`, `game_lock`, `player_locks`, `writes`, `replay` (the PGN in a worker thread, the wait for a thread included), `events`, `commit`, `cleanup` |
| `regence_game_start_phase_seconds{phase}` | each step of starting a game (task 40.7, load run 11): `invite` (taking a private invitation and its contact checks, Redis and PostgreSQL), `challenge` (accepting a lobby challenge up to its take, Redis and PostgreSQL), `reserve` (the reservations and not-in-game checks of a direct start, Redis only), `accounts`, `queues` (off the queues and other games' spectator lists), `create` (the game row and its commit), `redis_state`, `notify` (match_found and the lag-probe pings to both); an arena round's game reports `queues`, `redis_state` and `notify` only (its rows are committed with the round) |
| `regence_http_requests_total`, `regence_http_request_seconds` | HTTP by route template and status    |
| `regence_games_finished_total{termination}`| finished games                                              |
| `regence_timeout_check_failures_total`     | failures of the flag and no-show checks (should be about zero) |
| `regence_db_sync_pending_games`, `regence_db_sync_failures_total` | games whose `games` row lags behind Redis after a failed write, and such failures (task 35.1; should be zero) |
| `regence_engine_seconds_total{kind}`       | time the Stockfish engines are busy: `bot_move`, `analysis`, `coach`, `simulation`, `puzzles`, `other` |
| `regence_engine_acquire_wait_seconds{kind}`, `regence_engine_busy_total{kind}` | waiting for a free engine and "pool busy" refusals |
| `regence_engine_failures_total{kind}`      | engines that died, hung or broke the protocol while in use (the request got 503 `engine_busy`; should be about zero) |
| `regence_active_players_today`             | players who logged in during the UTC day (HyperLogLog in Redis) |
| `regence_celery_queue_length{queue}`       | messages in the Celery queue (`analysis`, `simulation`, `notify`) not yet taken by a worker |
| `regence_moves_rejected_total{reason}`     | moves refused by the game state: `version_mismatch`, `ply_mismatch`, `not_your_turn`, `illegal_move`, `game_inactive` (task 35.17) |
| `regence_lag_refund_ms`                    | lag refunded per accepted move, ms (quota 300 per move, capped by the measured round trip) |
| `regence_game_record_failures_total{kind}` | failed records of a game result with its rating: `constraint` (a database constraint refused it) or `error`; should be zero |
| `regence_active_games`                     | games between people in progress (the Redis set `active_games`) |
| `regence_engine_match_unreviewed_games`    | rated games between people finished 30 min - 7 days ago that the background review never reached: the anti-cheat engine-match check cannot evaluate them (task 58.1). A steady rise means the analysis queue drops reviews |
| `regence_event_loop_lag_seconds`           | how late the event loop of an API process wakes up; a steady p99 above 20 ms is a scaling trigger |

It is worth configuring alerts: p95 of `regence_ws_action_seconds{action="make_move"}` above 0.5 s,
growth of `regence_ws_actions_total{outcome="error"}` and `regence_timeout_check_failures_total`,
`regence_db_pool_checked_out` at the pool limit, `/health` with code 503.

**Engine budget (task 23.3).** CPU per active player per day (at the end of the UTC day):
`increase(regence_engine_seconds_total[1d]) / regence_active_players_today`, by kind of work — with `by (kind)`.
The counters are written by the process where the engine ran: the API (bot moves, analysis, coach) serves them on `/metrics`, while
the Celery workers (background analysis, tournament simulation) do so only if they share `PROMETHEUS_MULTIPROC_DIR` with the API
or have their own exporter. Growth of `regence_engine_busy_total` is a signal to add engines (`ENGINE_POOL_SIZE`) or workers.

**Endgame tablebases (task 14.4).** Owner decision: in production we keep the tables ourselves. Set up our own tablebase
server with the lichess API (the lila-tablebase project: Syzygy 3–5 pieces ≈ 1 GB, plus DTM tables for the "moves to mate" counter)
and specify its address in `TABLEBASE_URL` (by default the public `https://tablebase.lichess.ovh/standard`, for
development only). Responses are cached in each API process's memory (at most `CACHE_MAX_ENTRIES` positions, task
39.202). The trainers ask once per move of the player, so the tablebases have their own request limit,
`RATE_LIMIT_TABLEBASE` (120 a minute per player) and `RATE_LIMIT_TABLEBASE_GUEST` (60 per address), above the fastest
human play (task 48.44); a refusal is waited out by the trainer, which asks again. If the tablebase server does not respond within 1.5 s, the position is evaluated by a Stockfish from the pool
(depth 18, without "moves to mate"; the response is not cached) and the trainer shows a note; 503 `tablebase_unavailable` —
only when there is no engine either.

**Free-tier quotas.** `FREE_TIER_LIMITS=true` enables daily quotas on full game analysis
(`FREE_GAME_ANALYSES_PER_DAY`, 3 by default) and on the coach — advice, a hint, a move check
(`FREE_COACH_REQUESTS_PER_DAY`, 300). Completed work is what counts; over the quota — 429 `daily_limit_reached`.
Off by default — the pricing model (25.1) will turn it on. Bot moves, puzzles and play have no quotas.

**Alerts.** The ready rules are in `ops/prometheus/alerts.yml` (verified with `promtool`): a target not responding, 5xx share > 2%,
95th percentile of a move > 0.5 s, the `analysis` queue > 50 (10 min) and `simulation` > 500 (30 min), the DB pool 80% busy
(of the API's 75 connections: `DB_POOL_SIZE` 10 + `DB_MAX_OVERFLOW` 15 and three processes; the workers keep their own
small pools), engine pool refusals, host CPU > 85%
(needs `node_exporter`, job `node`), failures of the flag check, the DB copy lagging, the event loop lagging, the
`notify` queue backlog, timeout checks failing and game records failing (`RegenceDbCopyLagging`,
`RegenceEventLoopLagHigh`, `CeleryNotifyQueueBacklog`, `RegenceTimeoutChecksFailing`, `RegenceGameRecordFailing`). Include the file in `prometheus.yml`:
`rule_files: ["/etc/prometheus/alerts.yml"]` and add Alertmanager with a receiver (email, Telegram, etc.) — without it
Prometheus only shows the rules that fired. The thresholds are for a single server; adjust them to the load. Check:
`docker run --rm --entrypoint promtool -v "$PWD/ops/prometheus:/r" prom/prometheus check rules /r/alerts.yml`.
Every rule carries `runbook_url` — a link to its runbook below (`tests/test_alert_runbooks.py` checks that each one exists).

### Runbooks

One per alert (task 35.17; the template is Appendix C.4 of `docs/STANDARD.md`). Safe, reversible steps first. After a
serious incident (a wrong result, a lost move, a rating error, a false ban, data loss, downtime) write a post-mortem in
`docs/STANDARD.md`, "Process records".

#### RegenceTargetDown
- **Players:** if it is `api` — the site and games are down; a worker — reviews or tournament bot games wait.
- **Check:** `docker compose ps`; `logs --tail 200 <service>`; `/health/ready`.
- **Mitigate:** `docker compose up -d <service>`; if it restarts in a loop, roll back to the
  previous image (section 3).
- **Follow-up:** downtime → a post-mortem; running games got their time back by the outage compensation (task 35.2).

#### RegenceHigh5xxRate
- **Players:** pages and actions fail with "server error".
- **Check:** Sentry; `python scripts/trace_logs.py --level ERROR`; was there a deploy in the last hour?
- **Mitigate:** a fresh deploy — roll back; the database or Redis — see `/health/ready` and their containers.
  A rollback to a release older than task 39.195 is safe for open tabs: such an API refuses the `command_id` of a
  resignation, abort, claim or draw action, and the newer page sends that action again without it and then sends
  actions plainly (`gameSocket.ts`, `acks`), so no player is stuck with a refused resignation.
- **Follow-up:** a test that reproduces the error before the fix.

#### RegenceDbCopyLagging
- **Players:** nothing yet — moves are safe in Redis; a Redis loss now would lose them.
- **Check:** the database (pool, disk, locks: `pg_stat_activity`); the log line "Catching up the database copy".
- **Mitigate:** free the database (end a stuck query, free disk); the timeout-loop leader catches the copies up by itself.
- **Follow-up:** if it lasted more than minutes — a post-mortem (a near-miss of lost moves).

#### RegenceMoveLatencyHigh
- **Players:** moves feel slow; in bullet the clock suffers.
- **Check:** host CPU, `regence_event_loop_lag_seconds`, `regence_db_pool_checked_out`, Redis latency (`redis-cli --latency`).
- **Mitigate:** stop heavy background work (pause the `simulation` worker); fewer engine processes on the API host.
- **Follow-up:** a load test (section 7) reproducing the load.

#### RegenceEventLoopLagHigh
- **Players:** every move, clock tick and message waits for the loop.
- **Check:** CPU of the host; a synchronous call in an async path (engine, file, heavy loop) — Sentry performance or
  `py-spy dump` of an API process.
- **Mitigate:** move the blocking call to a thread or the worker; more uvicorn processes (`WEB_CONCURRENCY`) if CPU allows.
- **Follow-up:** this is a scaling trigger of the standard — record an ADR if the cause is load, not a bug.

#### CeleryAnalysisQueueBacklog
- **Players:** game reviews arrive late.
- **Check:** `docker compose ... logs worker`; engine pool refusals; CPU.
- **Mitigate:** more worker processes, or move the worker to another host.
- **Follow-up:** the engine budget (task 23.3).

#### CeleryTournamentSimulationBacklog
- **Players:** tournaments with bots finish slowly.
- **Check:** `logs worker-simulation`; how many tournaments are running.
- **Mitigate:** more processes for `worker-simulation`, or pause new simulated tournaments.
- **Follow-up:** none unless it repeats.

#### CeleryNotifyQueueBacklog
- **Players:** password-reset links, guardian consents and move notifications arrive late.
- **Check:** `logs worker-notify` (is it running; mail provider refusals and retries of `send_mail`).
- **Mitigate:** restart `worker-notify`; if the provider refuses, check its status and the sending limits.
- **Follow-up:** the mail queue design (task 41.1).

#### RegenceDbPoolNearLimit
- **Players:** requests start to wait and time out.
- **Check:** slow queries (`pg_stat_activity`, `pg_stat_statements`); a request holding a session across a network call.
- **Mitigate:** end stuck queries; raise `DB_POOL_SIZE` together with `DB_MAX_CONNECTIONS` (PostgreSQL's
  `max_connections`, 120 by default; `tests/test_db_budget.py` checks that every process's pool fits).
- **Limits (task 43.6):** every connection runs under `statement_timeout` (`DB_STATEMENT_TIMEOUT_MS`, 60 s for the API,
  15 min for the workers, none for the migrations and the puzzle import), `lock_timeout` (`DB_LOCK_TIMEOUT_MS`, 10 s) and
  `idle_in_transaction_session_timeout` (`DB_IDLE_TX_TIMEOUT_MS`, 5 min). A migration waits for a lock at most
  `MIGRATION_LOCK_TIMEOUT_MS` (5 s) and the `migrate` service retries it five times, 10 s apart, while the old version
  serves; the workers and beat keep small pools (2 + 3).
- **Follow-up:** fix the query or the session scope; a test for it.

#### RegenceEnginePoolBusy
- **Players:** analysis, hints and bot moves are refused with "engine busy".
- **Check:** `regence_engine_seconds_total` by kind — which work takes the engines.
- **Mitigate:** `ENGINE_POOL_SIZE` if cores allow (memory: about `ENGINE_POOL_SIZE` x `ENGINE_HASH_MB` per process);
  pause the `simulation` worker; pause full game analysis (`scripts/site_switches.py pause game_analysis`, once task
  41.10 is deployed). The background review already runs lighter while more than `ENGINE_FUSE_QUEUE` reviews wait.
- **Follow-up:** the engine budget (task 23.3); ADR-005.

#### HostCpuHigh
- **Players:** everything slows down.
- **Check:** `docker stats` — which container; engine work is the usual cause.
- **Mitigate:** fewer engine processes or workers; move the workers to another host.
- **Follow-up:** a scaling trigger (CPU > 70 % at peaks) — an ADR.

#### HostDiskSpaceLow
- **Players:** nothing yet; at 0 PostgreSQL refuses writes - moves, sign-ins and results fail, and the WAL archive stops.
- **Check:** `df -h`; `du -sh "$BACKUP_DIR"/*` (snapshots, base backups, `wal`); `docker system df`.
- **Mitigate:** `docker image prune -a` (old images), remove snapshots older than the backup retention; never delete
  files from `pg_wal` by hand.
- **Follow-up:** a bigger disk or off-server copies only (`--profile offsite`); a retention that fits the disk.

#### HostMemoryLow
- **Players:** everything slows down; next the kernel kills a container and its players see errors.
- **Check:** `docker stats --no-stream` - which container; `free -m`.
- **Mitigate:** fewer engine processes or workers; restart the container that grows.
- **Follow-up:** the caps of the services the site stands on add up below the host's memory (task 39.204,
  `tests/test_container_limits.py`), so a low host means an engine worker at its peak, a one-off job (`docker ps` -
  `puzzles`, `data-refresh`, a hand-run load) or something outside Docker; the kernel kills the jobs, then the workers.

#### RegenceNginxConnectionsHigh
- **Players:** nothing yet; at the ceiling (4 workers x 16 384 connections, two per proxied player) nginx refuses every
  new connection - the site, sign-in and `/health` stop answering new visitors while open games go on.
- **Check:** Grafana Explore: `nginx_connections_active{job="nginx"}` next to `sum(regence_ws_connections)` - a real
  crowd raises both, a flood of connections that never reach the API raises only nginx's; `docker compose logs --tail
  200 web` for `worker_connections are not enough`.
- **Mitigate:** a flood - Cloudflare's "Under Attack" mode or a rate rule; a real crowd - raise `worker_connections`
  and `worker_rlimit_nofile` in `frontend/nginx-main.conf` together (section 8, "nginx connection limits") and deploy.
- **Follow-up:** a load test at the new size (section 7); a second server if one is not enough.

#### RegenceNginxStatusDown
- **Players:** nothing; the connection counters are blind, so the warning above cannot fire.
- **Check:** `docker compose ps web nginx-exporter`; `docker compose logs --tail 50 nginx-exporter` ("connection
  refused" - web is down or was recreated without `frontend/nginx-status.conf`; "403" - Docker gave the network an
  address range the page's allow list does not hold: compare `docker network inspect regence_default` with the
  `allow` lines and add the range there); inside the network
  `docker compose exec api python -c "import urllib.request as u; print(u.urlopen('http://web:8081/stub_status').read().decode())"`.
- **Mitigate:** `docker compose up -d nginx-exporter`; if web lost the page, redeploy the web image.
- **Follow-up:** none, unless it repeats.

#### RegenceTimeoutChecksFailing
- **Players:** flags, no-shows and abandoned games may not end on time.
- **Check:** the api log for `timeout`; Redis health; who holds `timeouts:leader`.
- **Mitigate:** restart the api processes (leadership moves); fix Redis.
- **Follow-up:** a post-mortem if a game ended late; the reconciliation completes stuck games.

#### RegenceGameRecordFailing
- **Players:** the game is over, but the rating change and the archive entry wait.
- **Check:** the api log around `finish_game`; `kind="constraint"` — which constraint (a second rating application is
  refused by the ledger, task 35.4); `kind="error"` — the database itself.
- **Mitigate:** the reconciliation retries every 30 s (`reconcile_unfinished_games`); fix the database if it is down.
- **Follow-up:** a rating error is a serious incident — a post-mortem.

#### RegenceBeatStopped
- **Players:** nothing breaks at once, but arena reminders, Swiss rounds held back by a restart, awards, the
  correspondence deadlines and the nightly jobs stop (task 43.7).
- **Check:** `docker compose ps beat worker-notify` - the heartbeat is sent by `beat` and recorded by `worker-notify`;
  `docker compose logs --tail 50 beat`.
- **Mitigate:** `docker compose up -d beat worker-notify` (exactly one beat process per stack).
- **Follow-up:** why it stopped (out of memory, a crash loop) - the container's exit code and log.

#### RegenceRedisNoMemoryCap
- **Players:** nothing yet; but without its own cap Redis grows until the kernel kills the container at
  `REDIS_MEM_LIMIT`, and every live game and queue stalls (review of 11.12.2026) - and `RegenceRedisMemoryHigh`, which
  measures against the cap, stays silent.
- **Check:** `docker compose exec redis redis-cli CONFIG GET maxmemory*`; was the container recreated after the command
  changed (`docker compose ps redis`, its start time)?
- **Mitigate:** `redis-cli CONFIG SET maxmemory 600mb` and `CONFIG SET maxmemory-policy noeviction` at once; then
  `docker compose up -d redis` at a quiet moment so the command line holds it.
- **Follow-up:** who or what removed the flag (an override file, a manual `CONFIG SET`).

#### RegenceWalArchiveFailing
- **Players:** nothing yet; point-in-time recovery cannot go past the last archived segment, and `pg_wal` grows until
  `HostDiskSpaceLow` fires.
- **Check:** `docker compose logs db | grep -i archive`; `docker compose exec db psql -U "$POSTGRES_USER" -c "SELECT *
  FROM pg_stat_archiver"`; is `BACKUP_DIR/wal` mounted and writable, is its disk full? A status the API cannot read
  counts as failing too: `docker compose logs api | grep "WAL archive status unreadable"` (the database is down or the
  role cannot read the view).
- **Mitigate:** fix the cause (permissions, a full disk, a missing mount); PostgreSQL retries the same segment by itself
  and the alert clears at the next success.
- **Follow-up:** after a long failure take a fresh base backup (section "Point-in-time recovery").

#### RegenceRedisMemoryHigh
- **Players:** nothing yet; at Redis's own cap (`REDIS_MAXMEMORY`, ~60% of the container's `REDIS_MEM_LIMIT`) Redis
  refuses new writes (`noeviction`, review of 11.12.2026): new games, moves and logins fail with errors until memory is
  freed - nothing is evicted, and the container is not killed by the kernel as it was without a cap.
- **Check:** `docker compose exec redis redis-cli --bigkeys`; `redis-cli info memory`; a growing Celery queue
  (`CeleryAnalysisQueueBacklog`) is the usual cause.
- **Mitigate:** drain the queue (more workers), or raise `REDIS_MAXMEMORY` together with `REDIS_MEM_LIMIT` (keep the cap
  at ~60% of the container: fragmentation and the AOF rewrite fork); live: `redis-cli CONFIG SET maxmemory <bytes>`.
- **Follow-up:** a key without a lifetime (task 45.20, F-14) - give it one.

## 7. Load test

`scripts/loadtest/ws_load.py` plays out N simultaneous PvP games through nginx the same way
real players do (ticket, WebSocket, private challenge, random legal moves, resignation), and measures
move latency — from sending `make_move` to receiving one's own `move_made`.

    # loadtest_NNNN players and their tokens (registration through the API is limited by IP)
    docker compose exec -T api         python -m scripts.loadtest.seed_users --count 400 > tokens.json
    python scripts/loadtest/ws_load.py --base-url http://localhost --tokens tokens.json --games 200
    # cleanup: the players and their games - only once the analysis worker is idle (no task in the output)
    docker compose exec -T worker celery -A src.worker.celery_app inspect active
    docker compose exec -T api python -m scripts.loadtest.seed_users --cleanup

The client needs `websockets`, `httpx` and `chess` (they are in `uv.lock`). Exit code 1 on errors
or when p95 is above `--max-p95-ms`. Run it on a copy, not on the working server: the test creates games
that end up in the analysis queue.

Results of 2026-11-11 (one host: 2 uvicorn processes, PostgreSQL, Redis, a worker in Docker Desktop;
200 games × 40 plies, "thinking" 0.5–1.5 s — ~150 moves/s, 400 WebSockets):

| Configuration                      | p50   | p95    | p99    | errors |
|------------------------------------|-------|--------|--------|--------|
| analysis worker without a CPU limit | 17 ms | 233 ms | 668 ms | 0      |
| worker stopped                      | 16 ms | 72 ms  | 390 ms | 0      |
| worker with `WORKER_CPUS=1.0`       | 18 ms | 136 ms | 499 ms | 0      |

In steady state p95 is 30–55 ms; the tail comes from the synthetic spike — 200 games start
and finish almost simultaneously.

Results of 2027-01-01 on the production server (4 vCPU, 8 GB; two API processes, the analysis worker with
`WORKER_CPUS=1.0`, 14 arenas of house bots playing; the owner allowed this one run on the live server - ask again
every time). The client ran in its own container on the Docker network with `--cpus 1`; 200 games × 40 plies:

| Run                           | client p50 | p95    | p99    | moves ≤ 50 ms (server) | loop wake-ups ≤ 20 ms | errors                          |
|-------------------------------|------------|--------|--------|------------------------|-----------------------|---------------------------------|
| 1                             | 10 ms      | 238 ms | 418 ms | 76.7 %                 | 87.6 %                | 7 WebSocket 403                 |
| 2 (py-spy on both processes)  | 57 ms      | 469 ms | 620 ms | 35.6 %                 | 64.6 %                | 14 WebSocket 403, 1 move failed |
| 3 (0.20.4, Redis pool 500)    | 14 ms      | 315 ms | 446 ms | 69.8 %                 | 90.1 %                | 4 WebSocket 403                 |
| 4 (0.20.5, move copy in background) | 11 ms | 317 ms | 577 ms | 79.7 %                 | 89.7 %                | 5 WebSocket 403                 |

G-8 is missed. Between the spikes a move takes 8 ms (p50) and 21-28 ms (p95). Where the rest goes:
- Spikes at the start and at the end: `accept_invite` p50 576 ms, `resign` (the finish) p50 1 s and up to 3 s, while
  the database pool reached its ceiling (about 30 connections checked out per process) and the host CPU reached 74 %
  over a minute.
- The event loop was busy only 15-20 % of the time (py-spy). So moves wait on the database pool and on a CPU shared
  with Stockfish and PostgreSQL, not on Python code in the loop.
- The failed move: the Redis client's pool was exhausted (`MaxConnectionsError`). redis-py 8 caps a pool at 100; the
  cap is now `REDIS_MAX_CONNECTIONS` (500), and past it the API's pool waits up to `REDIS_POOL_WAIT_S` (1 s) for a
  connection to come back instead of failing the command at once; each such wait is counted in
  `regence_redis_pool_waits_total`, and a wait that ends without a connection is logged as a warning.
- The load-test cleanup failed on `rating_history` (the games are rated); `seed_users --cleanup` now clears it first.
- Run 3, after 0.20.4 (the Redis pool cap, the open-file limit of 65536): no move failed, no `MaxConnectionsError` and no
  ERROR line in the API log; the spikes at the start (0-10 s: p95 269 ms) and at the finish (40-50 s: p95 466 ms)
  remain, between them p95 37-46 ms.
- Run 4, after 0.20.5 (the database copy of a move written by the game's background task, the blocking Redis pool; 2
  arenas playing): no move failed, no ERROR line in the API log, no Redis pool wait (`regence_redis_pool_waits_total`
  0). Between the spikes p95 21-36 ms; the spikes remain: the start (0-10 s: p50 115 ms, p95 183 ms) and the finish
  (40-50 s: p50 261 ms, p95 640 ms, max 2.9 s). By action (`regence_ws_action_seconds`, mean): `make_move` 54 ms,
  `create_invite` 166 ms, `accept_invite` 638 ms, `resign` 1.06 s. A move's database copy took 48 ms on average
  (`regence_db_copy_seconds`, 9132 copies), none superseded. So the start and the finish are what is left of G-8.
- The cleanup ran 30 s after run 4, while the analysis worker was still on a test game: its personal puzzles then
  pointed at a deleted player (Sentry REGENCE-API-H, one event; the same race as REGENCE-API-E after runs 1-3). Real
  accounts are anonymised, never deleted, so only the test's cleanup can do this: wait for an idle worker first.
- Run 5, after 0.20.6 (less CPU at a start and a finish, #1934): no improvement - moves within 50 ms 76.8 % (run 4:
  79.7 %), event-loop wake-ups within 20 ms 88.7 %, `accept_invite` 610 ms and `resign` 1.18 s on average.
- Run 6, the same load under py-spy 0.4.4 on the host (both API processes, 200 samples/s): py-spy itself slowed the
  API about 15 times, so only the profile's shape counts. The event loop was busy 26.6 % of the time: a start and a
  finish wait, they do not compute; `regence_db_pool_checked_out` reached 28. Hence the pool and finish-phase metrics
  above; the next run reads them (`regence_db_pool_get_seconds`, `regence_game_finish_phase_seconds`).
- Run 7, after 0.20.7 (the metrics above): moves within 50 ms 78.3 %, event-loop wake-ups within 20 ms 83.9 %;
  `resign` 1.26 s on average, of it the Redis cleanup 275 ms, the game row's lock 254 ms, the events and arena points
  243 ms; a connection took 37 ms on average to get (p99 up to 1 s) and the pool opened 197 connections in a minute with
  21 in use at once. Redis itself answers in microseconds: every round trip waited for the event loop busy with the
  burst. Hence the cleanup as one Lua script, the finish's Redis reads in one pipeline and the pool at 15 + 15.
- Run 8, after 0.20.8: the Redis cleanup 21 ms (was 275), `resign` 0.81 s (was 1.26), the pool opened 81 connections
  (about 30 of them the warm-up after the deploy), but moves within 50 ms only 79.4 %: the slow moves fall into two
  windows, the first 10 s (200 games starting) and seconds 40-50 (200 games ending), when both API processes' event
  loops are busy and the other games' moves wait; between them a move takes 9-11 ms. Hence a third API process
  (`WEB_CONCURRENCY` 3, each pool 10 + 15: as many permanent connections as before, 25 at most per process). See the
  box at the top of section 3 for the server's `.env`.
- Run 9, after 0.20.9 (three processes): moves within 50 ms 79.2 %, no errors, the API at about 1 GB of its 2. The host's
  CPU was 94-97 % busy in the start and finish windows (the API 2.1-2.3 cores, PostgreSQL up to 1, the load client 1,
  the analysis worker 1), so the third process had no core to run on; the API spends about 8 ms of CPU per move.
- Run 10, py-spy at 25 Hz on one API process (latencies distorted, only the shape counts): the loop idled 30 %, socket
  writes took 22 % (PostgreSQL about 9, Redis about 6, WebSocket about 2) and Sentry 6-10 %. Sentry's Redis and SQL
  integrations cost about 65 us of CPU per command whatever the sample rate. Hence, with a zero rate, no tracing and no
  such integrations, and the move copies written in one statement for every game each 100 ms.
- Run 11, after 0.20.10: moves within 50 ms 92.0 % (was 79.2), event-loop wake-ups within 20 ms 96.6 % (was 85.8), a
  move 16.9 ms on average (was 51.7), `resign` 0.33 s (was 0.73), `accept_invite` 0.38 s (was 0.64), no errors. In the
  steady seconds the API took 1-1.2 cores (was 1.5-1.75) and PostgreSQL 6-12 % (was 20-30 %). The slow moves are left in
  the start window (p95 137 ms) and the finish window (p95 291 ms), where the analysis worker's full core met the API's
  burst. Hence the engine workers' lower CPU weight (`ENGINE_CPU_SHARES`) - a hypothesis until run 12 measures it: a
  weight changes nothing unless the host is actually short, and the demand measured was close to the 4 cores, not
  clearly over.
- Run 12, after 0.20.11: moves within 50 ms 94.2 % (was 92.0), event-loop wake-ups within 20 ms 98.5 % (was 96.6), a
  move 13.0 ms on average, `resign` 0.14 s (was 0.33), no errors. The finish window's p95 fell to 128 ms (was 291) and
  every finish phase halved (`events` 36 ms, was 85); the start window's p95 is 98 ms (was 137). The start phases per
  game: `create` 83 ms, `invite` 70, `notify` 52, `queues` 32, `reserve` 28, `redis_state` 12, `accounts` 8 - with the
  API on 2-2.4 cores and the host 15 % idle in those seconds.
- Run 13, same release, py-spy at 25 Hz on the three API processes (the start window and the rest apart): py-spy slowed
  the API, so its latencies (moves within 50 ms 85.6 %) do not compare with run 12. Nearly all the API's CPU is the main
  thread's (the event loop; `/proc/<pid>/task/*/stat`), yet `--nonblocking` read only 638 of about 1050 expected
  event-loop samples in the start window, 238 of them busy: a busy stack changes while it is read and the sample is
  dropped, so a non-blocking profile shows roughly a third of the loop's work. The visible part has no single hot spot
  (game start 12 %, moves 6 %, socket connect 5 %, logging about 8 %, JWT key preparation 2.5 %); the `create` step's
  90 ms is mostly a wait, as writing the game row is 4.6 % of the samples. An accurate profile needs py-spy's default,
  blocking mode (it pauses the process for each sample).
- Run 14, after 0.20.12, py-spy in its default blocking mode (same windows): the profile is complete - 932 of about 1050
  expected event-loop samples in the start window, 62 % busy, matching `docker stats`. By the library of the deepest frame,
  the Redis client with its socket work takes about 40 % of the loop's busy time in both windows; the database client 20 %
  at the start and 13 % in the moves; `python-chess` 8 % in the moves. The largest single Redis caller at the start is the
  WebSocket action rate limit (`rate_limit._step_in_window`, a MULTI of INCRBY and EXPIRE per action, 7.7 %); in the
  moves it is the move itself (`_apply_move`, 13 %). The game start code is 17 % of the busy time; the rest of a start's
  90-140 ms is waiting. py-spy slowed the API, so the run's latencies do not compare with run 12.
- Run 15, after 0.20.13 (the WebSocket message limits counted in the process), no profiler, with 11 arenas running on
  the site: moves within 50 ms 89.6 % and loop lag within 20 ms 96.2 % - worse than run 12 (94.2 %, 98.5 %), no errors.
  The moves window stayed flat; the start and finish windows got slower, with the database behind them (pool wait 16 ms
  on average, the background move copy 93 ms, the finish `events` phase 88 ms against 36). The change adds no database
  work, so the next step is a repeat run on the same version to tell one run's noise from a regression.
- The WebSocket 403s are the flood cap `WS_MAX_SOCKETS_PER_IP` (200 sockets from one address per API process): all 400
  sockets of the client come from one container, and two processes split them unevenly. Not a defect; a load test from
  one host loses a few sockets to it.

**Launch gate G-8 (task 40.7)** is measured on the server itself, not by the client: at least 99% of moves processed
within 50 ms and 99% of event-loop wake-ups within 20 ms, from the API's own histograms. Take a snapshot before the
load and check what the load added (inside the `api` container):

    python -m scripts.loadtest.slo_check --save /tmp/before.prom
    python scripts/loadtest/ws_load.py --base-url http://web --tokens /tmp/tokens.json --games 200
    python -m scripts.loadtest.slo_check --before /tmp/before.prom     # exit 1 if a target is missed

CI prints the same report after its small load test (`--report-only`: a CI runner is weaker than the server). The worker's Stockfish takes CPU away from the API, so the worker is limited by
`WORKER_CPUS`; as the load grows, move it to a separate machine.

## 8. What is important to know

- **A deploy keeps the previous releases' page files.** The `web` container copies each release's `/assets/` into the
  volume `web_previous_assets` at start and nginx serves an asset from there when the new release no longer has it, so
  a tab opened before the deploy keeps working instead of reloading in the middle of a game (task 44.9). Files no
  release has needed for 14 days are removed (`frontend/docker-entrypoint.d/40-keep-previous-assets.sh`, `KEEP_DAYS`).
  Removing the volume (`docker volume rm regence_web_previous_assets`) is safe: it only costs open tabs one reload.

- **Only `web` is exposed externally.** The API trusts `X-Forwarded-For` from any address of the internal
  compose network (`FORWARDED_ALLOW_IPS=*`) — this is safe as long as the `api` port is not published.
- **Several API processes** are supported: presence, spectators, event broadcast and the timeout
  loop (with leader election) work through Redis.
- **Monitoring:** `GET /health/ready` (old name `/health`) returns 503 if the DB or Redis is unavailable; `GET /health/live`
  only says the process answers.
- **API documentation** (`/docs`) is disabled in production.
- **nginx connection limits** (TD-38): `frontend/nginx-main.conf` (the image's `/etc/nginx/nginx.conf`) gives each
  worker 16 384 connections (`worker_connections`; a live game holds two - the WebSocket and its upstream) and 40 000
  open files (`worker_rlimit_nofile`), one worker per CPU. The master raises the workers' file limit up to the
  container's hard limit (`ulimit -Hn` inside `web`; Docker's default is 524 288 - if a host sets it lower than 40 000,
  workers log `setrlimit(RLIMIT_NOFILE...) failed` and keep the lower limit). Past the ceiling nginx refuses every new
  connection, sign-in and `/health` included: raise both numbers together before a load far above a few thousand players.
  How near the ceiling is: `nginx_connections_active{job="nginx"}` in Grafana Cloud - web's status page on the
  unpublished port 8081 (`frontend/nginx-status.conf`), read by the `nginx-exporter` service (profile `observability`);
  the alert `RegenceNginxConnectionsHigh` fires at half the ceiling.
- **Recreating the API does not require restarting nginx:** the `api` address is re-read from Docker DNS
  every 10 s (`resolver` + `resolve` in `frontend/nginx.conf`). While the old container is gone and the new one is not
  up yet, the server's Docker DNS answers SERVFAIL; nginx keeps the old address and asks again after
  `resolver_timeout 2s` (task 39.109: with nginx's default 30 s the 0.19.25 deploy answered 502 for 27 s after the new
  API was ready). CI's production stack job checks the switch (`scripts/ci/nginx_dns_failover.sh`, at most 5 s).
- **The Celery worker** is required for background game analysis; without it the analysis is still
  computed on demand from the game page button.
- **The simulation worker** (`worker-simulation`) is required for tournaments: bot-vs-bot games are played
  only by it. Without it a tournament will get stuck at the first round — bot games will wait in the `simulation` queue.
  The queues are separate so that a tournament of 8 (up to 28 games) does not delay the analysis of players' games
  (`SIMULATION_CONCURRENCY`, `SIMULATION_CPUS`).
- **The notify worker** (`worker-notify`) delivers letters (`send_mail`) and Web Push. Without it confirmation and
  password-reset letters, guardian consents and push notifications wait in the `notify` queue (alert
  `CeleryNotifyQueueBacklog`). It has its own queue so that they never wait behind game analysis after a big arena
  (task 39.22; `NOTIFY_CONCURRENCY`, `NOTIFY_CPUS`). Letters already queued in `analysis` by the previous release are
  still delivered by `worker`. **After a rollback** to a release without `worker-notify`, letters and pushes left in
  `notify` are kept (Redis list, `send_mail` acknowledges late) but nobody takes them: drain the queue once with
  `docker compose run --rm worker celery -A src.worker.celery_app worker -Q notify --pool=solo`
  (stop it with Ctrl+C when `scripts/site_switches.py status` shows `queue notify: 0 waiting`).
- **Bot strength** is shown as measured if the image contains `src/services/bots/calibration.json`. It is
  updated by `scripts/calibrate_bots.py` (section 9) — after **any** change to the bots' move choice.

## 8b. Login: short token and refresh cookie

The access token lives for `ACCESS_TOKEN_EXPIRE_MINUTES` (15) and is stored only in page memory; a long-lived login is the refresh token
in the `regence_refresh` cookie (HttpOnly, SameSite=Strict, path `/api/v1/auth`, `REFRESH_TOKEN_EXPIRE_DAYS` = 30), and its hash is
in Redis (before 2026-11-19 the cookie had the name `michess_refresh` — it is no longer read under that name: the site was never deployed, so there are no live sessions). The Secure flag is set when `ENVIRONMENT=production` (overridable with `COOKIE_SECURE`): behind nginx HTTPS is required (section 4).
If the frontend and the API are on different addresses, the frontend address must be in `CORS_ORIGINS` — requests go with
`credentials: 'include'`. Resetting Redis logs everyone out of long sessions: they must log in again.

A successful sign-in also sets `regence_known_device` (same flags and path, 180 days; `src/services/known_device.py`,
task 43.15 P2-22): a signed device token with no server state. That browser's failed sign-ins are counted apart from the
account's shared `RATE_LIMIT_LOGIN_FAILURES_PER_ACCOUNT` counter, so a stranger's wrong passwords for a name do not lock
the owner out on their own device. Changing `SECRET_KEY` makes every browser unknown again (nothing else breaks).

## 8i. Incidents: pausing a heavy feature, announcing maintenance

**Players' data may have leaked?** Follow `docs/DATA_BREACH.md` (task 49.2): contain, keep the evidence, the 72-hour
notice to the authority, the letter to players, the record.

Without a deploy or a restart (task 41.10, `src/services/switches.py`):

    docker compose exec api python scripts/site_switches.py status
    docker compose exec api python scripts/site_switches.py pause game_analysis
    docker compose exec api python scripts/site_switches.py resume game_analysis
    docker compose exec api python scripts/site_switches.py announce 2026-12-05T03:00Z
    docker compose exec api python scripts/site_switches.py clear

`status` lists the switches (`game_analysis`, `game_import`, `arenas`, `house_bots`), the announced maintenance and how
many tasks wait in the Celery queues. A paused feature answers 503 `feature_paused` within a few seconds on every process; the rest
of the site keeps working. The announcement shows a banner on every page in the player's language until the moment
passes. Before a planned stop of the whole site use the manual drain (section 3); an update needs none.

**House bots** (task 41.36, `src/services/house_bots.py`). With `HOUSE_BOTS=true` in `.env` (and `docker compose up -d`)
six bots per conference (`PawnBot_C` 750 for newcomers ... `KingBot_C` 2000, measured; the letter is the conference) sit in every conference
arena: a person who finds nobody for about 8 seconds gets a bot within 350 points of their rating (the bots take turns), and the bots play each other
in every arena of the conference in turn (one game an arena, two a conference, always two bots left free for people), so
each table has results and "Playing now" stays alive. Their rating never changes and they take no prizes. To stop new bot pairs at once:
`site_switches.py pause house_bots` (running games are played to the end); for good: `HOUSE_BOTS=false` and a restart.
Their strength is measured (task 41.37) and a beginner level was added (task 41.40, `PawnBot` about 750); the owner
turned them on in production on 15.12.2026.

## 8a. Mail: e-mail confirmation and password reset

> **The provider is Brevo (connected 05.12.2026, owner item 2.5).** DNS in Cloudflare: TXT `@` =
> `brevo-code:…` (domain ownership) and `v=spf1 include:spf.brevo.com ~all`; CNAME `brevo1._domainkey` and
> `brevo2._domainkey` → `b1`/`b2.regence-club.dkim.brevo.com`, **DNS only** (a proxied CNAME breaks DKIM); `_dmarc` =
> `v=DMARC1; p=quarantine; rua=mailto:rua@dmarc.brevo.com` - back to `p=reject` once the reports show no other senders.
> The sender `noreply@regence.club` is verified; transactional tracking is anonymous. SMTP: `smtp-relay.brevo.com:587`,
> the login and a key from Brevo's "SMTP & API" page - one key per machine (`regence-dev` on the owner's PC,
> `regence-prod` on the server), each valid for a year: **renew before it expires**, or mail stops silently.
> **Receiving: `support@regence.club` → the owner's mailbox by Cloudflare Email Routing (free; enabled 27.12.2026, task
> 49.1).** DNS: three MX records `route1/2/3.mx.cloudflare.net`, the DKIM TXT `cf2024-1._domainkey`, and one SPF record
> holding both senders - `v=spf1 include:_spf.mx.cloudflare.net include:spf.brevo.com ~all` (two SPF records fail the
> check). The routing rule forwards only `support@`; the address is the contact of the terms, the privacy summary and
> the help page (`frontend/src/config/operator.ts`).

A player's e-mail is optional; it is linked via a link from an email and is needed to restore access if the password is
forgotten. Emails go out over ordinary SMTP — any transactional mail provider or your own server will do. A letter is
queued for the worker (the Celery task `send_mail`, task 41.1): a temporary failure (network, a 4xx answer) is retried
after 1, 2, 4 ... minutes up to an hour apart, eight times; a permanent refusal (5xx: no such mailbox) is logged once and
dropped. With Redis (the broker) down a letter goes directly. So the `worker-notify` service (queue `notify`) must run for mail to go out.
The letter's body waits in the queue sealed with a key derived from `SECRET_KEY` (task 39.24): Redis's append-only file
never holds a reset or guardian link in the clear. Rotating `SECRET_KEY` drops the letters still waiting (one log line
each; the player asks for a new link). Letters go to the `notify` queue, which only `worker-notify` of the same release
reads (task 39.22), so a worker of an older release never gets a sealed letter during a deploy; a rollback to a release
older than 39.24 would send the letters still waiting unreadable - let the queue empty first.

1. The provider and the domain are set up (Brevo, see the note above). Changing provider later (Amazon SES, Postmark)
   means verifying the domain with it the same way: its **SPF** and **DKIM** records in DNS, plus **DMARC**.
2. In `.env`: `SMTP_HOST`, `SMTP_PORT` (usually 587), `SMTP_USER`, `SMTP_PASSWORD` (the provider's SMTP key),
   `SMTP_STARTTLS=true`, `MAIL_FROM` (an address on the verified domain), `PUBLIC_BASE_URL` (the site address — the links in
   emails are built from it).
3. `docker compose up -d` — the API will re-read the settings. Check: in the settings link
   your address and open the link from the email.
4. **Delivery webhook (task 41.1).** Bounces and spam complaints must stop further mail to the address, or the
   domain's reputation suffers. Make a token (`python -c "import secrets; print(secrets.token_urlsafe(32))"`), put it
   in `.env` as `BREVO_WEBHOOK_TOKEN`, `up -d`. In Brevo: Transactional → Settings → Webhook → add one with the URL
   `https://regence.club/api/v1/mail/brevo`, the events **Hard bounce, Invalid email, Blocked, Complaint/Spam**, and
   authentication **Bearer token** = that token (if the form has no such field, create it through Brevo's API -
   `POST /v3/webhooks` with `"auth": {"type": "bearer", "token": "..."}`). Without the token the route answers 404;
   a wrong one 403. Such an address gets no more letters (`mailer.send` checks first; the log says
   `mail_not_sent_suppressed`, never the address); the table keeps only its SHA-256, and account deletion removes it.

While `SMTP_HOST` is empty, emails are not sent but written to the API log (`docker compose logs api | grep mail`) —
this is convenient in development. The provider becomes a processor of personal data — list it in the privacy
policy (task 23.1).

## 8d. Beta program: invitations, problem reports, community channel

- **Consent at registration.** `REQUIRE_TERMS_CONSENT=true` (default): without the "I accept the rules and privacy policy" checkbox `POST /auth/register` responds 400 `terms_not_accepted`; the version and time of consent are `users.terms_version` / `terms_accepted_at` (`src/services/legal.py`, `TERMS_VERSION`). Change `TERMS_VERSION` with every edit of the documents.
- **Closed registration.** `REGISTRATION_INVITE_ONLY=true` in `.env` — an account is created only with an invitation code;
  by default registration is open (the code is then optional, but a valid one is counted). Codes are created and revoked by a
  moderator on the `/moderation` page: the usage limit and expiry are optional, and for each code you can see
  how many people came through it. The tester is sent the "Copy link" link (`/?invite=CODE`) — it immediately
  opens registration with the code filled in. The first moderator is created with `scripts/make_moderator.py` (section 9).
- **"Report a problem".** A button in the header (for a logged-in user on a phone — in the profile menu), works without login too. The text
  is accompanied by the page path (without URL parameters), the app version, the language and the window size. Reports are on
  `/moderation` with the statuses "new → in progress → done / rejected". The limit is `RATE_LIMIT_FEEDBACK` reports per
  `RATE_LIMIT_FEEDBACK_WINDOW_S` per address (or per player).
- **Weekly digest.** `docker compose exec api python scripts/feedback_digest.py` prints a 7-day summary as
  a block for `ToDo.md`: how many came in and how they were handled, by site section, the unhandled ones as `- [ ]` items.
- **Community channel.** `COMMUNITY_URL=https://t.me/regence_club` (the project's Telegram channel) — the link appears on the "About" page and in
  the "Report a problem" window; empty — there is no link. The label is chosen by the address (Telegram, Discord or just "community").

After editing `.env` — `docker compose up -d` (the API will re-read the settings).

## 8c. Scheduled tasks

The `beat` service (`celery beat`) runs tasks from `src/worker/celery_app.py` (`beat_schedule`) on a schedule:

| Task | When | Queue | What it does |
|---|---|---|---|
| `workout_reminders` | once a day, 16:00 UTC | `analysis` | a warm-up reminder to players with an ongoing streak |
| `beat_heartbeat` | every minute | `notify` | the scheduler's heartbeat (task 43.7): `RegenceBeatStopped` fires when it stops |
| `bot_selfplay` | every 6 hours, at minute 17 | `simulation` | the workshop archetypes play each other and tune their strength |
| `arena_reminders` | every minute | `notify` | a notification of an arena start to those who pressed "remind me" (5 minutes ahead) |
| `arena_rounds` | every minute | `notify` | the next round of a running Swiss or conference match, also after a restart and with nobody on the page |
| `archive_move_telemetry` | once a day, 03:41 UTC | `analysis` | the raw `moves` of games older than 90 days — into the summary `games.telemetry_summary`, then delete |
| `purge_old_records` | once a day, 04:13 UTC | `analysis` | read notifications 90 days after reading and e-mail links one to two days after expiry (a day's grace, then the next daily run) are deleted (`src/services/data_retention.py`, owner decision 15.12) |
| `index_missed_positions` | every hour, minute 47 | `analysis` | finished games the analysis task did not lay out into the position index (it failed or was lost), at most 500 a run |
| `evaluate_missed_telemetry` | every hour, minute 29 | `analysis` | rated games whose anti-cheat telemetry evaluation failed after the game (no mark, no summary), finished 10 minutes to 7 days ago, at most 200 a run (task 39.230) |
| `evaluate_missed_engine_match` | every hour, minute 37 | `analysis` | rated games between two people whose review is stored but whose engine match (task 58.1) was never written, finished 30 minutes to 7 days ago, at most 200 a run; evaluated from the stored review, no engine pass |
| `arena_awards` | every 5 minutes | `analysis` | prize places of finished arenas: record, notification, trophies and achievements |
| `legends_week_start` | Monday 08:11 UTC | `notify` | "the legends week is open" notification to players who finished a legends run in the last 4 weeks |
| `review_win_trading` | once a day, 05:19 UTC | `analysis` | rated games between people of the last 7 days: a pair with one side winning nearly all of mostly short games and taking enough rating points opens a moderator review request on the gainer (task 41.6; thresholds `win_trading_*` in `AC_THRESHOLDS`; one log line per run) |
| `review_cheater_flags` | Monday 06:07 UTC | `analysis` | old unfair-play flags (without a decision for over 60 days) go back into the moderator queue |
| `import_subscriptions` | every hour, at minute 29 | `analysis` | the opt-in daily import from lichess and chess.com: each subscription once a day, at most 50 per run, a busy or unavailable site is left for the next hour; new games go to the background review |
| `purge_deleted_accounts` | once a day, 04:23 UTC | `analysis` | accounts whose deletion was requested more than `ACCOUNT_DELETION_GRACE_DAYS` (10) days ago are anonymised: personal and social data erased, games kept without the name. The setting may not be below 3 (`ACCOUNT_DELETION_MIN_GRACE_DAYS`): a smaller value stops the start, since the 2-day game chat copy in Redis must expire first |
| `expire_correspondence` | every 10 minutes (minute 3, 13, …) | `notify` | correspondence games past the deadline of the side to move end on time (a draw if the opponent cannot mate); simul boards have no deadline |
| `remind_correspondence` | every 10 minutes (minute 8, 18, …) | `notify` | the side to move is reminded once per deadline, a day before it (12 hours in one-day games) - the bell and a system notification |

There must be exactly one beat process per stack: two processes will send every task twice.

**Missed tasks are caught up (review 2, F-15).** beat keeps the last run of every task in its schedule file on the
`beat_state` volume (`/var/lib/regence-beat`), written after every task it sends. A task whose time passed while beat
was down - a deploy, a crash, a stopped stack - runs once when beat starts again; a task that already ran is not
repeated. Removing the volume (`docker volume rm regence_beat_state`) only loses this memory: the next start begins a
fresh schedule and skips what was missed before it.

**Time limits (task 43.9).** Every task has a soft and a hard time limit (`CELERY_TASK_SOFT_TIME_LIMIT_S` 600 s,
`CELERY_TASK_TIME_LIMIT_S` 900 s; the long ones - self-play 55/60 min, a tournament game of two bots and the daily
batches 25/30 min, `LONG_TASK_LIMITS`): a hung task is stopped and its worker child replaced instead of holding the
queue. A task over its limit shows in the worker log as `SoftTimeLimitExceeded` / `TimeLimitExceeded`.

## 8e. Arenas and conferences

Arenas are created by the API itself when the list is requested, 6 hours ahead, per the schedule in `src/services/arena_schedule.py`:
each of the five conferences has its plan set in its local time. Settings in `.env`:

- `ARENA_CONFERENCES` — the conferences for which arenas are created (all five by default:
  `central,western,northern,southern,eastern`). While there are few players, the list should be shortened (for example, `central`):
  in the shared European evening the arenas of three conferences run at the same time and split the players among themselves. Future empty arenas
  of disabled conferences are removed by themselves on the next list request.
- `COUNTRY_HEADER` — the name of the header in which the proxy in front of the server names the visitor's country (for Cloudflare —
  `CF-IPCountry`). The country from it is only suggested to the player when choosing their country and is not stored anywhere. Empty —
  there is no address-based suggestion, the client suggests a country from the browser language. The application has no "address → country" database of its own.

Arena start reminders work only when `beat` is running.

## 8f. Supporting the project (donations and the sponsor badge)

The `/support` page lists the ways to support from `SUPPORT_METHODS` in `.env` — a JSON list:

    SUPPORT_METHODS=[{"kind":"patreon","url":"https://www.patreon.com/..."},{"kind":"crypto","network":"BTC","address":"bc1..."}]

Kinds: `patreon`, `kofi`, `buymeacoffee`, `link` (an `https://` page) and `crypto` (`network` and `address`). A wrong
item is skipped with a warning in the log; an empty list shows "the ways are coming". A player who supported sends a
claim from the page; it appears in the moderators' queue (`/moderation`, "Sponsor claim"): check the transaction or the
platform and press "Confirm: give the badge".

**Patreon without a moderator (optional).** On patreon.com, in the creator's portal (Developers / webhooks), add a
webhook with the address `https://regence.club/api/v1/support/patreon` and the triggers `members:create`,
`members:update`, `members:pledge:create`, `members:pledge:update`; copy the webhook's secret into `.env` as
`PATREON_WEBHOOK_SECRET`. An active patron whose Patreon e-mail equals a player's confirmed e-mail gets the badge at
once; others send a claim as before. The badge stays when a pledge ends. Without the secret the address answers 404.
Every applied delivery is written to the `patreon_events` ledger (member id, status, amount, last charge, result; no
e-mail); the same delivery sent again answers `duplicate` and changes nothing; at most 60 deliveries a minute per
address (task 36.12).

## 8g. System notifications (Web Push)

Players may turn on system notifications in the settings ("Notifications on this device"): a correspondence move, a
challenge, the end of a correspondence game, a simul start, a club's homework and a comment on a post reach the phone or
the desktop even when the site is closed. Push is off while `WEB_PUSH_PRIVATE_KEY` is empty. Make the key once and
keep it in the server's `.env` (a new key ends every subscription):

    uv run python scripts/dev/make_vapid_keys.py
    # WEB_PUSH_PRIVATE_KEY=...      -> .env;  WEB_PUSH_SUBJECT=https://regence.club (or mailto:...)

No account at any push service is needed: the browsers' services (Google, Mozilla, Apple) accept messages signed with
this key. The notify worker sends them (`send_web_push`, queue `notify`, task 39.22), so `worker-notify` must be running. On iPhone and iPad
push works only in the site installed to the home screen (iOS 16.4+).

## 8k. Rotating secrets

Rotate a secret on a schedule the owner sets, and **at once** if it may have leaked (a lost laptop, a log or chat that
showed it, someone who had access leaves). Secrets live only in the server's `.env`; after editing it, recreate the
services that read it: `bash scripts/deploy/update.sh` (section 3: the API is replaced with play going on; a plain
`docker compose up -d` stops it first). Revoke the old value at its issuer only after the new one works.

| Secret | How to rotate | What players notice |
|---|---|---|
| `SECRET_KEY` | section 1 (a new random value); drain first and let the `notify` queue empty | everyone signs in again; two-step secrets need a new setup (recovery codes work); a letter still queued, sealed with the old key, is dropped (logged) |
| `POSTGRES_PASSWORD` (owner role) | `docker compose ... exec db psql -U <owner> -d postgres -c "ALTER ROLE <owner> PASSWORD '<new>'"`, then `.env`, then `up -d` | nothing |
| `POSTGRES_APP_PASSWORD`, `POSTGRES_READONLY_PASSWORD` | change in `.env`, then `up -d`: `migrate` reruns `scripts/db_roles.py`, which sets the new passwords before the API starts | nothing |
| `SMTP_PASSWORD` | a new SMTP key at the provider, `.env`, `up -d`, then delete the old key | nothing (queued letters retry) |
| `GOOGLE_OAUTH_CLIENT_SECRET` | add a second secret in Google Cloud Console, `.env`, `up -d`, then delete the old one | nothing |
| `TURNSTILE_SECRET_KEY` | "Rotate secret key" in the Cloudflare dashboard (the old one keeps working for a grace period), `.env`, `up -d` | nothing |
| `SENTRY_DSN` | a new client key in the Sentry project, `.env`, `up -d`, then disable the old key | nothing |
| `PATREON_WEBHOOK_SECRET` | regenerate it in the Patreon webhook settings, `.env`, `up -d` | nothing |
| `RCLONE_CONFIG_OFFSITE_*` | a new access key at the storage provider, `.env.offsite`, `up -d backup-offsite`, then delete the old key | nothing |
| `WEB_PUSH_PRIVATE_KEY` | only if it leaked: `scripts/dev/make_vapid_keys.py`, `.env`, `up -d` | every push subscription ends; players turn notifications on again |
| `BREVO_WEBHOOK_TOKEN` | a new random value in `.env`, `up -d`, then the same value in the Brevo webhook address | nothing (bounces sent meanwhile are refused and retried by Brevo) |
| Grafana Cloud tokens (`GRAFANA_CLOUD_TOKEN_FILE`; `GRAFANA_ALERTING_TOKEN_FILE` is a service account token) | a new access policy token in Grafana Cloud, write it to the file, `up -d alloy`, then delete the old token | nothing (metrics and logs pause for a minute) |

**Security reports (task 49.5).** Vulnerabilities are reported privately through GitHub (the repository's Security tab,
`SECURITY.md`); the site publishes the contact at `/.well-known/security.txt` (`frontend/public/.well-known/`), whose
`Expires` date `tests/test_security_txt.py` keeps within a year - renew it when that test fails. A confirmed report that
exposes players' data follows the data breach procedure as well.

## 8j. Bot protection of the sign-up (Cloudflare Turnstile)

Task 41.2, owner decision P3. In the Cloudflare dashboard → Turnstile → Add site (`regence.club`, mode "Managed"), then
put both keys into `.env`:

    TURNSTILE_SITE_KEY=0x4AAAA...
    TURNSTILE_SECRET_KEY=0x4AAAA...

and restart `api`. The sign-up form then shows the check, and `POST /auth/register` passes only with a token Cloudflare
confirms (an outage towards Cloudflare refuses, `captcha_failed`). Both empty - off. The page's CSP already allows
`https://challenges.cloudflare.com` (scripts and the widget's frame). The privacy policy should name Turnstile (owner
item 1.5).

## 8h. Sign-in with Google

The "Continue with Google" button appears when both `GOOGLE_OAUTH_CLIENT_ID` and `GOOGLE_OAUTH_CLIENT_SECRET` are in
`.env` (how to get them - `docs/owner-decisions/README.md#113-вхід-через-google-та-apple-що-робите-ви-і-що-роблю-я`, part A). The redirect URI listed
in the Google client must match `GOOGLE_OAUTH_REDIRECT_URI` exactly; empty means
`PUBLIC_BASE_URL/api/v1/auth/oauth/google/callback`, which is right behind nginx (`https://regence.club/api/v1/auth/oauth/google/callback`).
In development the API runs on its own port, so set
`GOOGLE_OAUTH_REDIRECT_URI=http://127.0.0.1:8000/api/v1/auth/oauth/google/callback` and list the same address in the
client. The secret stays in `.env` only. Rules: a known Google account signs in; one whose verified e-mail matches a
player's confirmed e-mail is linked to that player; otherwise the player picks a name and accepts the terms like a
password registration (an invite code too while registration is closed).

### Sign-in with Lichess (task 55.2)

Lichess needs no registered client and no secret. `LICHESS_OAUTH_ENABLED=true` in `.env` shows the "Continue with
Lichess" button and the link in the settings after the next deploy (`LICHESS_OAUTH_CLIENT_ID` defaults to `regence`).
The callback is `PUBLIC_BASE_URL/api/v1/auth/oauth/lichess/callback`; in development set `PUBLIC_BASE_URL` to the API's
address or use the fake (`LICHESS_OAUTH_URL`). Switching it off again hides the button; the players whose only way in
is Lichess (no address, no other provider) should first be asked to add an address:

    docker compose exec db psql -U "$POSTGRES_USER" -d "$POSTGRES_DB" -c \
      "SELECT u.username FROM users u JOIN oauth_identities i ON i.user_id = u.id AND i.provider = 'lichess'
       WHERE u.email IS NULL AND NOT EXISTS (SELECT 1 FROM oauth_identities o WHERE o.user_id = u.id
       AND o.provider <> 'lichess')"

## 9. Utility scripts

The owner's account scripts - `make_moderator.py`, `reset_two_factor.py`, `reset_guardian_code.py`, `verify_coach.py` -
each add a row to the moderation audit log (gate G-9): moderators see it on `/moderation` as "by the site owner".

| Script | What it does | When to run |
|---|---|---|
| `scripts/calibrate_bots.py` | Bot matches against Stockfish references (fixed `UCI_Elo`) and among themselves, ratings of all bots at once with ±95%; writes `calibration.json` and a log into `scripts/calibration_runs/` | After changing the bots, their style or strength; ~1 h, needs Stockfish |
| `scripts/calibrate_bots.py --from-log LOG` | Recomputes ratings from the log of a previous run without playing games; `--reuse-log` mixes in the bots' games among themselves | Only the fitting formula or the references changed |
| `scripts/verify_lessons.py` | Checks the answers of the school lessons against Stockfish: the answer is no worse than the best move, it has no near-equal rival, the "wrong" moves are indeed worse | After editing or adding lessons (CI checks only legality) |
| `scripts/style_metrics.py PGN` | The bots' middlegame character from calibration games (`calibrate_bots.py --pgn`): sacrifices, trades, checks, pressure on the king, attack | After changing the style of the historical bots |
| `scripts/product_metrics.py [--days N]` | An owner's report from our own database (the `product_events` table, no third-party trackers): registrations, activation (first game within 5 min and within a day), retention D1/D7/D30, whether players reach puzzles, lessons, tournaments | Once a week during the beta; in production — `docker compose exec api python scripts/product_metrics.py` (the same numbers are on `/moderation` for the moderators) |
| `scripts/verify_coach.py <name> [--revoke]` | Mark a coach as checked by the owner (task 41.11): children in kid mode join only the clubs of checked coaches. Check the person outside the site first | As needed. In production: `docker compose exec api python scripts/verify_coach.py <name>` |
| `scripts/make_moderator.py <name> [--revoke]` | Grant or revoke the moderator role (task 17.4): the report queue, review of the unfair-play flag and appeals — the `/moderation` page. Granted only once the player has turned on two-step sign-in, and it endorses that very setup (task 39.1): confirm with the person outside the site that it is theirs; after they turn it off and on again, run it again | As needed; after migration `c7f3b1d5e8a2` run it again for every existing moderator. In production: `docker compose exec api python scripts/make_moderator.py <name>` |
| `scripts/feedback_digest.py [--days N] [--until YYYY-MM-DD] [--output file]` | A weekly summary of "Report a problem" messages (task 24.4) in a form ready for `ToDo.md`: totals by status and site section, the unhandled ones as items | Once a week during the beta. In production: `docker compose exec api python scripts/feedback_digest.py` |
| `scripts/build_collections.py` | "Fun collections" of the archive for the "Viewer" page (task 16.3): metrics of all archive games → `collection_entries` (replaces entirely) | After migration `60ae872759c7` and after the archive is extended; 27.6 thousand games ≈ 20 s on 8 processes. In production: `docker compose exec api python scripts/build_collections.py` |
| `scripts/build_position_index.py` | The position index (task 16.1): the first 30 plies of all finished games → `position_stats`, `position_games`; repeating is safe (the `games.positions_indexed` flag) | Once after migration `79ba65cdf46e`; afterwards a Celery task indexes games on completion; 27.6 thousand games ≈ 5 min, ≈ 180 MB in the database. In production: `docker compose exec api python scripts/build_position_index.py`. With `--library` — library games loaded before migration `a8d3f6c2e5b7` (8b), into `position_library_games`: once after it; new games are indexed by the library import |
| `scripts/build_guess_positions.py --games N` | Selection of positions for "Guess the master's move" from the archive games in the database (two Stockfish passes, the rules in `src/services/guess_selection.py`); writes `guess_positions`, skips games already processed | Once after the archive is filled (each database has its own `game_id`s), then top up; ~600 games ≈ 3,000 positions in ~40 min on 8 processes. In production: `docker compose exec api python scripts/build_guess_positions.py --games 600 --workers 4` |
| `scripts/build_guess_positions.py --refilter` | Bring previously selected positions in line with the current rules: remove book openings (the openings table) and technical endgames (≤ 7 pieces), assign themes; no engine | Once after migration `ff534b487153` (position themes), if positions were selected before it |
| `scripts/cbh_to_pgn.py <folder> <pgn-folder>` | Training databases in a closed format (`.cbh`) → PGN in the same subfolders (task 27.3): only headers and the main line; exercise positions and special encoding are skipped, `.cbv` archives and `.cib` databases are listed as unreadable | Locally, before `import_library.py`: its output is loaded by it as ordinary PGN |
| `scripts/import_library.py <folder> --collection <path> [--visibility public\|owner\|staff] [--owner <name>] [--source <code>] [--dry-run]` | The game library (tasks 27.1–27.2): the folder's PGNs recursively → a tree of collections; only headers and the main line, identical games are merged, a repeated run creates no duplicates | After migration `443506f2bd39`, then when topping up. The owner's folders are not in the repository: copy them to the server and run `docker compose exec api python scripts/import_library.py /data/library/structures --collection "Pawn structures" --source structures`; what to load and with what visibility — ToDo, task 27.2 |
| Master games (21.5) | For the masters' books and the "Master games" collection: unpack the players' files from pgnmentor.com (`https://www.pgnmentor.com/players/<Surname>.zip`: Chigorin, Tarrasch, Pillsbury, Marshall, Nimzowitsch, Reti, Tartakower, Botvinnik, Tal, Petrosian) into a folder and load them | `docker compose exec api python scripts/import_library.py /data/library/masters --collection "Master games" --source pgnmentor`; the books are already in the repository (`src/services/bots/books/`) |
| `scripts/annotate_library.py --collection <path part> [--limit N] [--workers 4]` | Draft annotations of the library (task 27.4): coach comments on moves (Stockfish), status auto; does not touch annotations edited by humans | After migration `5c657e5a912e`, starting with "Beautiful games"; slow — run on a worker with an engine |
| `scripts/build_classics.py [--count N] \| --library <moves_hash …> \| --pgn <file>` | Master games with stops (tasks 14.7, 27.6) → `frontend/src/content/classics/<id>.json`: from the champions' archive (needs `guess_positions`), or chosen games of the library (by `moves_hash` or a prefix of ≥ 12 characters) or of a PGN file; stops by the "Guess the move" selection, a game with fewer than 2 is skipped; intro/summary texts (en, uk) are kept on re-run | Locally, with Stockfish; the result is committed as client content |
| `scripts/tag_library.py [--all] [--texts]` | Tagging of the library (tasks 27.5, 27.9): pawn structure and the "ended in mate" mark for already loaded games (`--all` — recompute everything), `--texts` — repair of headings in cp1251 read as Latin and of font figurines | After migrations `af7546925853` and `875b0d34b6be` — once with `--all`, after editing the detector rules — again; new games are tagged by the import itself. `docker compose exec api python scripts/tag_library.py --all` |
| `scripts/loadtest/*` | Load test of WebSocket games (section 7) | Before launching on a new server |
| `scripts/backup/pg_backup.sh` | Backups and restore verification (section 5) | On a schedule (the `backup` service) |
