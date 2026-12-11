<!-- --- FILE: README.md --- -->

# Regence ♟️ — a chess club in the browser

*Українською: [README.uk.md](README.uk.md).*

A web platform for playing and learning chess: games against people and against bots modelled on historical masters,
arenas and tournaments, puzzles and trainers, a school and an opening repertoire, game review with a mentor, a game
library and a players' community. The interface is in two languages, English and Ukrainian. Regence is the site's name;
it lives at [regence.club](https://regence.club).

How everything works inside (which files do what, where the data comes from, which tests check it) is described in
**[docs/ARCHITECTURE.md](docs/ARCHITECTURE.md)**.

---

## 🚀 What the site offers

**Play**

* **Games between people:** a lobby with challenges and automatic pairing, invitations by link, rated and casual
  games, four time-control categories (bullet, blitz, rapid, classical) with a separate Elo rating in each, premoves,
  rematch, spectators and chat, odds games, Chess960. The server keeps the clocks; network lag is given back to the
  player within a quota.
* **Arenas and Swiss events between people:** a schedule across five world conferences, a "last start" (every game
  that has started counts), entry open to any registered player with no split by strength, berserk, start reminders.
  A player's points also count for their conference; once a month there is the Conference Cup.
* **Bots:** seven historical masters of the 18th–19th centuries, masters of the late 19th and the 20th century,
  participants of famous tournaments of the past and invented archetypes; players can also build an opponent from
  character sliders. Bot strength is measured in matches against Stockfish references and shown as it is.
* **A club ladder, tournaments with historical masters and the "Time machine":** famous tournaments of the past that
  the player joins as an extra participant.
* **Teams and a seasonal league.**

**Learn**

* **Puzzles:** by tactical theme (a registry of 127 themes), against the clock, the puzzle of the day, puzzles from
  the player's own mistakes, defence, mating patterns, "Guess the master's move".
* **School and the Big course:** the basics, lessons, classic games explained, an endgame trainer checked against
  endgame tablebases, level exams, a diagnostic test, training programmes, a daily workout, a skill map.
* **Trainers** for board vision, memory and calculation, blindfold play, learning mini-games.
* **Openings:** an explorer with game statistics and a personal repertoire with spaced repetition.

**Review and watch**

* **Game review** by the engine and a **mentor** that explains moves in words and gives hints step by step.
* **A game library**, the world champions' archive, live games to watch, import of the player's own games from
  lichess and chess.com.

**Club**

* Follows, notifications, direct messages, a feed of posts, joint analysis with a coach, achievements, moderation.
* Appearance: boards, piece sets, theme packs, sounds; the site installs on a phone as an app.

**Fair play.** During their own rated game a player gets no engine evaluations or moves from the server. An anti-cheat
analyses the rhythm of moves; the automation raises a flag, and a moderator makes the decision.

---

## 🛠 Technology

| Part | Built with |
|---|---|
| Server | Python 3.14, FastAPI (HTTP and WebSocket), SQLAlchemy 2.0 + asyncpg, Alembic, Celery; packages via `uv` |
| Data | PostgreSQL 16; Redis 7.4 (state of games in progress, lobby, rate limits, Celery broker) |
| Chess | `python-chess`, Stockfish (only through a process pool) |
| Client | React 19, TypeScript, Vite 6, Tailwind CSS v4, `chess.js`, `recharts`, `lucide-react` |
| Checks | Pytest (2,700+ tests, no engine or network), Ruff, mypy; Vitest (6,700+ tests), Oxlint, Playwright |

---

## 📦 Quick start (development)

On a Windows PC with Docker Desktop, from the project root:

    git clone https://github.com/TonkoshkuraMisha/regence.git regence
    cd regence
    git checkout dev
    .\start_dev.ps1

`start_dev.ps1` creates `.env` and the `.venv` environment (`uv sync`), downloads Stockfish into `bin/`, installs the
client packages, starts PostgreSQL and Redis, applies the migrations, loads the puzzles and opens the app:

* **Client:** http://127.0.0.1:3000
* **API description (Swagger):** http://127.0.0.1:8000/docs

Manual start and the checks are in `WORKFLOW.md`, section 4.

---

## 📚 Documents

| File | What it covers |
|---|---|
| [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) | Project structure: sections, files, data, tests |
| [WORKFLOW.md](WORKFLOW.md) | Branches, pull requests, migrations, working from several computers; installing from scratch, daily start, checks (section 4) |
| [docs/guide/PLATFORM_GUIDE.md](docs/guide/PLATFORM_GUIDE.md) | The platform guide: what is on the site, where, how to use it and what it does not do |
| [DEPLOY.md](DEPLOY.md) | Production: Docker Compose, settings, backups, monitoring, service scripts |
| [ATTRIBUTION.md](ATTRIBUTION.md) | Licences and sources of data and assets, open questions |
| [CLAUDE.md](CLAUDE.md) | Short rules and a module map for the AI assistant |
| [docs/RESEARCH.md](docs/RESEARCH.md) | The studies behind the sections: arenas, the Big course, the library and annotations, tactical themes, the data model and the database audit |
| [docs/STANDARD.md](docs/STANDARD.md) | The engineering standard every change follows, Regence's profile against it and the audit |
| [SECURITY.md](SECURITY.md) | How to report a vulnerability privately, and what happens next |
| [docs/RULE_GUARDS.md](docs/RULE_GUARDS.md) | Which test guards each project rule, and which rules only review guards |
| `ToDo.md` (with the owner's section), `docs/owner-decisions/` | The owner's working notes and decision papers (in Ukrainian) |

A status summary (git, plan, migrations, bot calibration): `uv run python project_status.py`.
