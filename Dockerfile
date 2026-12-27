# --- FILE: Dockerfile ---
# Backend image: the same one for the API (uvicorn), the Celery worker and migrations -
# only the start command differs (see docker-compose.prod.yml).

# Base images are pinned by digest (standard section 10, supply chain): a rebuild gets the exact image CI tested;
# Dependabot (.github/dependabot.yml) proposes a new digest as a pull request.
FROM python:3.14-slim@sha256:f57c4c23b985d95deea5bc5249e2f9c8a512b4cc9d5d3fd31900cbd2f5f0a604

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    UV_PROJECT_ENVIRONMENT=/opt/venv \
    PATH="/opt/venv/bin:$PATH"

# uv is the package manager; it installs dependencies strictly from uv.lock. Its image is pinned by digest like the
# base image (task 51.10): a moved tag cannot swap the binary that installs every dependency.
COPY --from=ghcr.io/astral-sh/uv:0.13.8@sha256:5cc1805e2426484abca4ad46ea783bab281fdb225fd82d8ce6d66a81254bac85 /uv /usr/local/bin/uv

# Stockfish from Debian packages (/usr/games/stockfish - this is where resolve_stockfish_path looks for it). The bots'
# calibration (src/services/bots/calibration.json) was measured on Stockfish 17: a rebuild after a Debian point release
# that brings another major fails here instead of silently changing every bot's strength (task 39.213). A new major is
# taken on purpose: recalibrate, then raise STOCKFISH_MAJOR.
ARG STOCKFISH_MAJOR=17
RUN apt-get update \
    && apt-get install -y --no-install-recommends stockfish \
    && rm -rf /var/lib/apt/lists/* \
    && echo quit | /usr/games/stockfish | head -n 1 | grep -E "^Stockfish ${STOCKFISH_MAJOR}([. ]|$)"

WORKDIR /app

# Manifests first: the package layer is cached while they do not change. No dev group.
COPY pyproject.toml uv.lock .python-version ./
RUN uv sync --frozen --no-dev --no-install-project

COPY alembic.ini .
COPY migrations ./migrations
COPY scripts ./scripts
# Puzzle subset (CC0) - loaded into the database by the migrate service.
COPY data/puzzles ./data/puzzles
# Seed table of generator drills (task 13.7) - positions are restored from it.
COPY data/drills ./data/drills
# The common passwords refused for a new password (src/services/password_policy.py, task 41.30).
COPY data/security ./data/security
# The client's content files the sitemap lists (src/services/sitemap.py, task 48.25): classic games, endgame exercises,
# lessons - only their JSON (.dockerignore), not the client's code.
COPY frontend/src/content/classics ./frontend/src/content/classics
COPY frontend/src/content/endgames.json ./frontend/src/content/endgames.json
COPY frontend/src/content/lessons ./frontend/src/content/lessons
COPY src ./src

# Not root: if the app is compromised, the process has no rights over the container system.
# /var/lib/regence-beat holds beat's schedule file on a volume (docker-compose.prod.yml, beat_state): a new named volume
# takes this directory's owner, so the unprivileged process can write it.
RUN useradd --create-home --uid 10001 regence \
    && mkdir -p /app/src/db/data/pgns /var/lib/regence-beat \
    && chown -R regence:regence /app/src/db/data /var/lib/regence-beat
USER regence

EXPOSE 8000

# The API's launcher (src/serve.py, task 39.138): uvicorn with the settings described there (proxy headers with
# FORWARDED_ALLOW_IPS, the WebSocket frame size and pings, the graceful shutdown, the keep-alive) and WEB_CONCURRENCY
# processes, whose supervisor refuses new connections from SIGTERM on instead of queueing them until it exits.
CMD ["python", "-m", "src.serve"]
