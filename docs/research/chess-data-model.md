# Chess data: how games, positions and players are stored (task 29.2)

Written 28.11.2026 after the schema audit (`docs/db-audit-2026-11-17.md`, finding 2 "Four representations of a game").
It records what is decided, why, and what to do as the database grows.

## 1. Where a game lives

| Table | What | Moves are stored as | Why it is separate |
|---|---|---|---|
| `games` | own games against people and bots, tournament games, the masters' archive | a PGN string (`pgn`), the start position in `initial_fen` or the PGN `FEN` header, the review in `analysis_json` | references players (`users`), carries ratings, clocks, fair-play telemetry and the game's live state |
| `library_games` | the library (books, collections, up to millions of games) | UCI moves separated by spaces (`moves`) plus `start_fen`; duplicates are recognised by `moves_hash` | compact for a mass import; players are names, not accounts |
| `imported_games` | games from lichess, chess.com and PGN files, one copy per player | a PGN string and the review | belongs to one player (`user_id`), keyed by the source's id |
| `moves` | not a game representation: the anti-cheat telemetry buffer (pre-move, latency, rhythm, focus) | one row per move | raw rows older than 90 days are deleted after the summary goes to `games.telemetry_summary` (`telemetry_retention.py`) |

**Decision:** the three game tables stay apart (they differ in owners, keys and size), and code reads a game through one
interface instead of parsing each table its own way. That interface is `src/services/game_record.py`: `GameRecord`
(source, id, names, result, ECO, event, date, start FEN, chess960, main line in UCI, PGN, review) built by `from_game`,
`from_library`, `from_imported`. Personal puzzles (own and imported games through one path), repertoire deviations and
the "guess the move" caption read it; a new reader of game moves takes a `GameRecord` too.

A single merged table was rejected: the library would carry empty player references and clocks for millions of rows,
and imported games would mix with the games that ratings and fair play are computed from.

## 2. PGN string or separate tables

- **The game itself** is one string: PGN (`games`, `imported_games`) or UCI (`library_games`). A game is always read and
  written whole, so a row per move would only multiply the rows by about 80.
- **Positions for search** are separate tables: `position_stats` (move statistics per position hash) and
  `position_games` (which game passed through a position), built by `position_index.py`. Searching "games through this
  position" needs an index, not a PGN scan.
- **The review** is JSON text (`analysis_json`). It becomes `JSONB` only when a query searches inside it (for example,
  "games with a blunder on move 20"), as the audit notes.

## 3. Archive players

The 4,529 masters of the past and their opponents are rows of `users`. They used to be recognised by comparing the
password field with a marker string copied into three modules. Now (migration `b5e2c8f1a7d3`) they have the explicit
flag `users.is_archive`, set from that marker. A `CHECK` keeps the flag only on non-playing (`is_bot`) rows. The rules
"live player", "ranked player" and "archive game" live in one module, `src/services/player_kinds.py`, and the seed
creates archive players through `player_kinds.archive_player`.

**Why not a separate `archive_players` table:** archive games are ordinary `games` rows with two player references, and
the game viewer, the opening explorer, "Watch", the position index and the champions' pages read them like any game.
A separate table would need a second, nullable pair of references in `games` (or a polymorphic reference) and a branch
in each of those readers. That is a large change for 4.5 thousand rows. The cost the audit named, rankings having to
skip these rows, is covered by four partial indexes `ix_users_ranked_{bullet,blitz,rapid,classical}` over ranked
players only: the leaderboard reads the top of the index instead of sorting the whole table.

## 4. Growth plan

The numbers are thresholds to act on, not forecasts. Check them on the production server
(`SELECT relname, n_live_tup, pg_size_pretty(pg_total_relation_size(relid)) FROM pg_stat_user_tables ORDER BY 3 DESC`).

| Table | Grows with | Action, and when |
|---|---|---|
| `position_games` | every indexed game times its plies (the largest table, 65% of the audited database) | at ~100 million rows: partition by hash of `position_hash` (8-16 parts); the lookups always give the hash |
| `games` | games played and the archive | at ~10 million rows or 50 GB: partition by `finished_at` (yearly), keeping games in progress in the current part; old reviews (`analysis_json`) can move to object storage and be loaded on demand |
| `moves` | moves of games of the last 90 days | already bounded by `archive_move_telemetry`; no partitioning needed |
| `library_games` | imports by the owner | no action below ~10 million rows; the indexes are on the filtered columns |
| `imported_games` | players' imports | bounded per import and by the import rate limit (`GAME_IMPORT_*`, `RATE_LIMIT_GAME_IMPORT*`); deleted with the account (`ON DELETE CASCADE`) |
| `users` | registrations | the partial indexes above keep rankings off bot and archive rows |

Partitioning needs a migration written by hand (Alembic does not generate it). Do it on a copy restored from a snapshot
first (section 5).

## 5. Restore from a snapshot: the drill of 28.11.2026

Snapshots are made by the `backup` service (`scripts/backup/pg_backup.sh`, `pg_dump -Fc`), and every
`BACKUP_VERIFY_EVERY_DAYS` days it restores the latest snapshot into a temporary database (DEPLOY.md, section 5). The drill
checked more than that automatic check does. It took a fresh snapshot of the local database, restored it into an empty
database and compared the row count of every table with the live database.

| | Result |
|---|---|
| `pg_backup.sh once` + `verify` | snapshot 7.9 MB, verified: revision `f7b3d9e1a5c2`, users 4,530, games 27,597 |
| Full comparison | 62 tables, 0 differ |
| Restore time | about 1 s (database 52 MB; the local copy has no position index and no library) |
| Restored revision | `f7b3d9e1a5c2`, the head before this task's migration |

The local database is small. Repeat the drill on the production server after the archive, the library and the
position index are loaded, and record the restore time: it is the real recovery time after a disaster.
