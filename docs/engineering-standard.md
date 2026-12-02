# Regence project profile for the engineering standard

The engineering standard every change follows is `CHESS_PORTAL_SYSTEM_PROMPT.md` (repository root): universal for any
online chess portal. This file is its **project profile** (the standard's section 2): what Regence is, and the
decisions the standard leaves to the project. Where this profile is silent, the standard's defaults apply. How the code
measured against the standard: `docs/research/engineering-standard-audit.md`; the work to close the gaps is sprint 35
in `ToDo.md`.

## Project

| Field | Regence |
|---|---|
| Product, domain, audience | Regence, `regence.club`; worldwide, English and Ukrainian; children expected (kid mode, guardian consent under 16) |
| Game modes | real-time bullet / blitz / rapid / classical against people and bots, correspondence and simuls, Chess960, odds positions, arenas and tournaments, ladder, puzzles, lessons (School, Big course), trainers, library, studies |
| Rules library | python-chess on the server (`src/services/game_engine.py`); chess.js on the client for UX only |
| Engine | Stockfish (GPL-3.0) as separate processes through `src/services/engine_pool.py`; own engine `regence-engine` later |
| Backend | Python 3.14, FastAPI, Pydantic v2, SQLAlchemy 2.0 async (asyncpg), Alembic, Celery (queues `analysis`, `simulation`) |
| Transport | HTTP (`/api/v1`) + one WebSocket for games, lobby and notifications |
| Storage | PostgreSQL 16, Redis 7.4 (live game state, pub/sub, rate limits, cache, broker) |
| Client | React 19 + TypeScript, Vite, Tailwind v4, own board (`frontend/src/components/Chessboard.tsx`, `puzzles/PuzzleBoard.tsx`), PWA |
| Infrastructure | one server, Docker Compose, nginx, Cloudflare in front, GitHub Actions (`DEPLOY.md`) |
| Load and budget | beta: a handful of players; target 10-100 players a day; one server |
| Languages | UI `en` (source) and `uk`; repository in English; owner-facing files in Ukrainian (`CLAUDE.md`, language policy) |
| Commands | `CLAUDE.md` section 1 |
| Owners | the owner decides product, legal and money (`docs/owner-decisions/`) |

## Decisions (owner, 01.12.2026; details in `docs/owner-decisions/07-engineering-standard.md`)

| Standard's open choice | Regence decision |
|---|---|
| Threefold repetition, 50-move rule | automatic draw; fivefold and 75 moves have their own termination codes |
| Takeback with a person | casual games only, with the opponent's consent; never in rated games |
| Abandonment threshold | bullet 30 s, blitz 60 s, rapid 2 min, classical 3 min |
| Rating system | Elo for now, with a `rating_history` ledger so Glicko-2 later is a recalculation |
| Rated variants | Chess960 unrated until ≥ 50 games a week |
| Cheater mark | the automatic step only files a report; a moderator marks the account |
| Public game ids | random short ids for new links; old numeric links keep working |
| Copyleft piece sets | removed from the picker until a lawyer decides; CC0/MIT sets stay |
| Branch protection | on `dev` and `master`: the three CI jobs are required (enabled 01.12.2026) |
| Clock source | wall-clock ms through the injected `Clock` (`game_state.SystemClock`): deadlines are shared by processes through Redis, so they read one time line; processes of one host share its clock (skew 0), a multi-host setup needs NTP with skew < 50 ms; a forward jump or outage of ≥ 5 s is compensated (task 35.2) |
| Openness | no strength segregation (`CLAUDE.md` rule 7); the only restriction is fair play |
| `LICENSE` holder | Tonkoshkura Mykhailo (owner, 02.12.2026): all rights reserved |
