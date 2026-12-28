# --- FILE: src/services/puzzle_import.py ---
"""
Loading puzzles into the database (task 13.1): rows of the data/puzzles/lichess_subset.csv.gz sample -> the puzzles and
puzzle_themes tables. A puzzle's themes are registry codes: from the database tags (``themes_for_lichess_tags``) and from
the motifs that the first solution move creates on the board (``themes_for_motif``: the kind of fork by piece, battery,
interference, etc.). Puzzles already loaded from the same source are skipped - a repeated run is safe. Named mating
patterns, for which the database has no tags, are recognised from the final position of the solution
(src/services/mate_patterns.py).

The tagging is versioned (TAG_VERSION): when the registry, the detector or the mate classifier changes, the version grows and
the import re-tags the already loaded puzzles (``retag_outdated``) - without a repeated load. A load or a re-tagging that
changed something marks the catalogue summary stale as it writes and rebuilds it at the end
(src/services/puzzle_stats.py, task 54.2). Every theme row carries a copy of its puzzle's rating (puzzle_themes.rating,
task 54.2 b: the pick by theme and rating window walks one index); the rows older than that column are filled by
``backfill_theme_ratings``.

The load is run by scripts/import_puzzles.py (on deployment - the puzzles service, after the migrations): the main sample
SUBSET, then, if the file exists, the EXTRA supplement for themes without database tags and the own ENDGAME puzzles,
then the rating backfill and re-tagging. The
row columns are as in the lichess export: PuzzleId, FEN, Moves, Rating, RatingDeviation, Popularity, NbPlays, Themes. The
original database tags are kept in puzzles.source_tags (first 300 characters) - re-tagging works from them.

Own puzzles (source GENERATED_SOURCE) - endgame technique from endgame tablebases
(scripts/dev/build_endgame_puzzles.py, data/puzzles/endgame_generated.csv.gz): the open database has almost none. Their
theme is given by the tag "regence:<registry code>" (own_themes). Until 19.11.2026 the source and tags were called
"michess" - the migration d3a8f1c6e2b7 renamed them.
"""

import asyncio
import csv
import gzip
import itertools
import logging
import pathlib
from collections.abc import Iterable, Iterator
from compression import zstd
from typing import IO

import chess
from sqlalchemy import func, select, update
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import noload

from src.core.types import JsonObject
from src.db.session import db_busy, db_deadlock
from src.models.puzzle import Puzzle, PuzzleTheme
from src.services import puzzle_stats, theme_detectors
from src.services.mate_patterns import patterns_for_solution
from src.services.mentor_service import analyze_move
from src.services.themes import THEMES_BY_CODE, themes_for_lichess_tags, themes_for_motif

SOURCE = "lichess"  # puzzles.source value; with puzzles.source_id (PuzzleId) it identifies already loaded puzzles
GENERATED_SOURCE = "regence"  # puzzles.source of own puzzles (was "michess" until 19.11.2026, see d3a8f1c6e2b7)
OWN_TAG = "regence:"  # prefix of the theme tag of an own puzzle "regence:<code>", as in endgame_generated.csv.gz
TAG_VERSION = 3  # 2: stage by the refined formula; 3: themes without database tags (theme_detectors.py)
SUBSET = pathlib.Path(__file__).resolve().parents[2] / "data" / "puzzles" / "lichess_subset.csv.gz"
EXTRA = SUBSET.with_name("lichess_themes_extra.csv.gz")  # built by scripts/dev/build_theme_extra.py
ENDGAME = SUBSET.with_name("endgame_generated.csv.gz")  # built by scripts/dev/build_endgame_puzzles.py
BATCH = 500  # puzzles per transaction during loading and re-tagging
# Puzzle ids per transaction of backfill_theme_ratings: about 45 thousand theme rows, a second or two of one UPDATE, so
# the backfill of 9 million rows never holds a long transaction beside the live site.
BACKFILL_SPAN = 20_000
# A chunk's stale mark waits out a summary rebuild (task 39.219): a deploy rebuilds the summary under LOCK TABLE ... IN
# EXCLUSIVE MODE (about a minute at 6 million puzzles), and the mark's insert gave up at lock_timeout (10 s) - the whole
# load died on 27.12 at 5.8 of 6.2 million rows. Up to MARK_STALE_ATTEMPTS tries, MARK_STALE_RETRY_S apart: with the
# lock timeout that is about five minutes, several rebuilds' worth.
MARK_STALE_ATTEMPTS = 20
MARK_STALE_RETRY_S = 5.0

logger = logging.getLogger(__name__)
# The quality floor of a puzzle taken from the open database (``meets_quality``): a settled rating (its deviation at most
# this), players who liked it (Popularity is the share of up-votes minus down-votes, -100..100) and enough plays for
# both to mean something. The same floor tops up the shipped subset (scripts/dev/build_puzzle_subset.py) and filters
# the full dump (scripts/import_lichess_puzzles.py, task 54.2).
MAX_RATING_DEVIATION = 90
MIN_POPULARITY = 70
MIN_PLAYS = 100


def read_subset(path: pathlib.Path = SUBSET) -> Iterator[JsonObject]:
    """
    Rows of a puzzle CSV as dicts (keys are column headers), read line by line, never whole in memory. The compression
    is told by the suffix: ".gz" - the samples of data/puzzles/, ".zst" - the open database's dump as downloaded
    (lichess_db_puzzle.csv.zst, read by the standard library's zstd of Python 3.14, task 54.2), anything else - plain.
    """
    with _open_text(path) as source:
        yield from csv.DictReader(source)


def _open_text(path: pathlib.Path) -> IO[str]:
    """Opens a CSV for reading as text, decompressing by the suffix (see ``read_subset``)."""
    if path.suffix == ".gz":
        return gzip.open(path, "rt", encoding="utf-8", newline="")
    if path.suffix == ".zst":
        return zstd.open(path, "rt", encoding="utf-8", newline="")
    return path.open(encoding="utf-8", newline="")


def meets_quality(row: JsonObject) -> bool:
    """A puzzle of the open database good enough to serve: the floor of MAX_RATING_DEVIATION, MIN_POPULARITY, MIN_PLAYS."""
    return (int(row["RatingDeviation"]) <= MAX_RATING_DEVIATION and int(row["Popularity"]) >= MIN_POPULARITY
            and int(row["NbPlays"]) >= MIN_PLAYS)


def stage_for(rating: int, moves: list[str]) -> int:
    """
    Puzzle stage (task 13.4): 1 - introduction (the technique in pure form), 2 - consolidation, 3 - in combination, 4 - master.
    By rating and solution length. The technique "in pure form" is a move and its natural continuation (a fork and the
    capture of a piece), i.e. up to two moves by the solver; length raises the stage from three moves. ``moves`` - as in
    the database: the first move is the opponent's, then alternation. The same formula is in migration c5e7a9b1d3f6.

    Thresholds (one condition is enough): stage 4 - rating from 2000 or from 10 plies (5 solver moves);
    3 - from 1600 or from 8 plies (4 moves); 2 - from 1200 or from 6 plies (3 moves); otherwise 1.
    """
    plies = len(moves)
    if rating >= 2000 or plies >= 10:
        return 4
    if rating >= 1600 or plies >= 8:
        return 3
    if rating >= 1200 or plies >= 6:
        return 2
    return 1


def solver_position(fen: str, moves: list[str]) -> chess.Board:
    """The position the solver sees: after the opponent's move moves[0]."""
    board = chess.Board(fen)
    board.push_uci(moves[0])
    return board


def detected_themes(fen: str, moves: list[str]) -> list[str]:
    """Themes that the detector sees in the first solution move (motifs created by this move in favour of the solver)."""
    board = solver_position(fen, moves)
    move = chess.Move.from_uci(moves[1])
    facts = analyze_move(board, move)
    result: list[str] = []
    for motif in facts.created:
        attacker = board.copy(stack=False)
        attacker.push(move)
        piece = attacker.piece_at(motif.square)
        for code in themes_for_motif(motif.code, piece.symbol().lower() if piece else None):
            if code not in result:
                result.append(code)
    return result


def own_themes(tags: list[str]) -> list[str]:
    """Themes of own puzzles: tags "regence:<code>" with a code from the registry (unknown ones are skipped)."""
    return [code for tag in tags if tag.startswith(OWN_TAG) and (code := tag[len(OWN_TAG):]) in THEMES_BY_CODE]


def themes_for_row(row: JsonObject) -> list[str]:
    """
    All themes of a puzzle without repeats, from four sources in order: database tags (``themes_for_lichess_tags``), motifs
    of the first solution move (``detected_themes``), the mating pattern of the final position (``patterns_for_solution``) and
    detectors of themes without tags (``theme_detectors.detect``).
    """
    moves = row["Moves"].split()
    codes = own_themes(row["Themes"].split())
    for code in themes_for_lichess_tags(row["Themes"].split()):
        if code not in codes:
            codes.append(code)
    extra = theme_detectors.detect(row["FEN"], moves, row["Themes"].split())
    for code in [*detected_themes(row["FEN"], moves), *patterns_for_solution(row["FEN"], moves), *extra]:
        if code not in codes:
            codes.append(code)
    return codes


def validate_row(row: JsonObject) -> bool:
    """Moves are legal from the position, a solution exists (an opponent move + at least one solver move)."""
    moves = row["Moves"].split()
    if len(moves) < 2:
        return False
    try:
        board = chess.Board(row["FEN"])
        for uci in moves:
            move = chess.Move.from_uci(uci)
            if move not in board.legal_moves:
                return False
            board.push(move)
    except ValueError:
        return False
    return True


async def retag_outdated(db: AsyncSession, *, refresh_summary: bool = True, limit: int | None = None) -> int:
    """
    Re-tag puzzles whose tagging version is below TAG_VERSION (themes and stage). Returns the number of puzzles. Goes in
    batches of BATCH with a commit after each: an interrupted run continues from the remaining ones. Every batch also
    marks the catalogue summary stale (puzzle_stats.mark_stale, same transaction) and a run that re-tagged something
    rebuilds it at the end (refresh_summary=False leaves that to the caller - the scripts rebuild once after all their
    steps); an interrupted run leaves the mark, and the next deploy rebuilds. limit - re-tag at most about that many
    (whole batches) and leave the rest to the next run: the deploy caps its share (scripts/import_puzzles.py,
    RETAG_AT_DEPLOY), since re-tagging the full database costs hours of CPU (task 54.2). At the end the cache of puzzle
    counts by stage is reset (puzzles.reset_stage_counts).

    Each batch starts after the last id of the previous one (a cursor on the primary key), so a pass over millions of
    puzzles never walks again past what it already re-tagged; and it locks its rows FOR NO KEY UPDATE SKIP LOCKED, so two
    passes at once - the deploy's job beside a hand-run --retag - take different batches instead of the same one, where
    the second broke the (puzzle_id, theme) key (cold audit 27.12, task 39.197;
    tests/integration/test_puzzle_retag_races_pg.py).
    The NO KEY strength leaves a player's answer free: its attempt row's foreign key takes FOR KEY SHARE on the puzzle,
    which a FOR UPDATE would block for the whole batch (re-tagging never changes the key). A row the other pass holds is
    its to finish; if that pass fails, the row stays outdated for the next run. The batch's old themes are deleted in bulk,
    so they are not loaded (noload).
    """
    from sqlalchemy import delete

    from src.services.puzzles import reset_stage_counts

    count = 0
    last_id = 0
    while limit is None or count < limit:
        batch = (await db.execute(
            select(Puzzle).where(Puzzle.id > last_id, Puzzle.tag_version < TAG_VERSION).order_by(Puzzle.id)
            .limit(BATCH).with_for_update(skip_locked=True, key_share=True).options(noload(Puzzle.themes))
        )).scalars().all()
        if not batch:
            break
        last_id = batch[-1].id
        await puzzle_stats.mark_stale(db)
        ids = [p.id for p in batch]
        await db.execute(delete(PuzzleTheme).where(PuzzleTheme.puzzle_id.in_(ids)))
        for puzzle in batch:
            row = {"FEN": puzzle.fen, "Moves": puzzle.moves, "Themes": puzzle.source_tags}
            db.add_all(PuzzleTheme(puzzle_id=puzzle.id, theme=code, rating=puzzle.rating) for code in themes_for_row(row))
            puzzle.stage = stage_for(puzzle.rating, puzzle.moves.split())
            puzzle.tag_version = TAG_VERSION
        await db.commit()
        db.expire_all()
        count += len(batch)
    if count and refresh_summary:
        await puzzle_stats.refresh(db)
    reset_stage_counts()
    return count


async def backfill_theme_ratings(db: AsyncSession) -> int:
    """
    Copies each puzzle's rating into its puzzle_themes rows still without one (the column came with task 54.2 b; the
    import and re-tagging write it themselves since). Runs in the deploy's puzzles job, beside the started site: spans of
    BACKFILL_SPAN puzzle ids, one short transaction each, the next span found from the first unfilled row past the last
    one along the primary key - idempotent and resumable, an interrupted run simply goes on next time. Until it ends a
    pick by theme only reaches the filled rows within its rating windows (puzzles.pick_puzzle). Returns the rows filled.
    A span refused by a lock (a hand-run --retag holding the same puzzles' theme rows: a lock timeout or 40P01) is rolled
    back and tried again, as _mark_stale_waiting does, so the rest of the puzzles job still runs.
    """
    filled = 0
    last = 0
    while True:
        start = await db.scalar(select(func.min(PuzzleTheme.puzzle_id))
                                .where(PuzzleTheme.puzzle_id > last, PuzzleTheme.rating.is_(None)))
        if start is None:
            break
        end = start + BACKFILL_SPAN
        filled += await _fill_span(db, start, end)
        last = end - 1
    return filled


async def _fill_span(db: AsyncSession, start: int, end: int) -> int:
    """One span of backfill_theme_ratings in its own transaction, retried while a lock refuses it."""
    for attempt in range(1, MARK_STALE_ATTEMPTS + 1):
        try:
            result = await db.execute(
                update(PuzzleTheme)
                .where(PuzzleTheme.puzzle_id >= start, PuzzleTheme.puzzle_id < end, PuzzleTheme.rating.is_(None))
                .values(rating=select(Puzzle.rating).where(Puzzle.id == PuzzleTheme.puzzle_id).scalar_subquery())
                .execution_options(synchronize_session=False))
            await db.commit()
            return int(result.rowcount)  # type: ignore[attr-defined]
        except DBAPIError as exc:
            await db.rollback()
            if not (db_busy(exc) or db_deadlock(exc)) or attempt == MARK_STALE_ATTEMPTS:
                raise
            logger.warning("Theme ratings %s-%s: refused by a lock, tried again (attempt %s of %s)", start, end,
                           attempt, MARK_STALE_ATTEMPTS)
            await asyncio.sleep(MARK_STALE_RETRY_S)
    raise AssertionError("unreachable: the last attempt raises")


async def _mark_stale_waiting(db: AsyncSession) -> None:
    """
    puzzle_stats.mark_stale, retried while a summary rebuild holds the table (db_busy: the lock or statement timeout
    refused it): the transaction is rolled back - the caller has added nothing yet - and the mark is tried again after
    MARK_STALE_RETRY_S, at most MARK_STALE_ATTEMPTS times; any other error, or the last refusal, is raised.
    """
    for attempt in range(1, MARK_STALE_ATTEMPTS + 1):
        try:
            await puzzle_stats.mark_stale(db)
            return
        except DBAPIError as exc:
            if not db_busy(exc) or attempt == MARK_STALE_ATTEMPTS:
                raise
            await db.rollback()
            logger.warning("The puzzle summary is being rebuilt; the load waits (attempt %s of %s)", attempt,
                           MARK_STALE_ATTEMPTS)
            await asyncio.sleep(MARK_STALE_RETRY_S)


async def import_rows(
        db: AsyncSession, rows: Iterable[JsonObject], source: str = SOURCE, *, refresh_summary: bool = True,
) -> tuple[int, int]:
    """
    Loads rows; returns (added, skipped - already present or invalid). "Already present" is by the pair
    puzzles.source (source: SOURCE or GENERATED_SOURCE) and puzzles.source_id; a repeated PuzzleId within one run
    is also skipped. The rows go in chunks of BATCH: the ids of a chunk are looked up in one query and its new puzzles
    are committed together, so memory does not grow with the database (the full open database has 6.2 million
    puzzles, task 54.2) and an interrupted run resumes where it stopped; a chunk without new puzzles ends its read
    transaction too, so a rerun over millions of present rows holds no snapshot for minutes. A chunk with new puzzles
    marks the catalogue summary stale in its transaction - waiting out a rebuild that holds the summary table, such as a
    deploy's (_mark_stale_waiting, task 39.219) - and a run that added something rebuilds it at the end
    (refresh_summary=False leaves that to the caller), as in ``retag_outdated``.
    """
    added = skipped = 0
    for chunk in itertools.batched(rows, BATCH, strict=False):
        ids = {row["PuzzleId"] for row in chunk}
        present = set((await db.execute(
            select(Puzzle.source_id).where(Puzzle.source == source, Puzzle.source_id.in_(ids))
        )).scalars())
        new: list[Puzzle] = []
        for row in chunk:
            if row["PuzzleId"] in present or not validate_row(row):
                skipped += 1
                continue
            puzzle = Puzzle(
                source=source, source_id=row["PuzzleId"], fen=row["FEN"], moves=row["Moves"],
                rating=int(row["Rating"]), rating_deviation=int(row["RatingDeviation"]),
                popularity=int(row["Popularity"]), plays=int(row["NbPlays"]), source_tags=row["Themes"][:300],
                stage=stage_for(int(row["Rating"]), row["Moves"].split()), tag_version=TAG_VERSION,
            )
            puzzle.themes = [PuzzleTheme(theme=code, rating=puzzle.rating) for code in themes_for_row(row)]
            present.add(row["PuzzleId"])
            added += 1
            new.append(puzzle)
        if new:
            await _mark_stale_waiting(db)   # first, with nothing pending: a retry's rollback loses no puzzle
            db.add_all(new)
        await db.commit()
        for puzzle in new:  # the session does not keep millions of loaded puzzles (the caller's objects stay)
            db.expunge(puzzle)
    if added and refresh_summary:
        await puzzle_stats.refresh(db)
    from src.services.puzzles import reset_stage_counts

    reset_stage_counts()
    return added, skipped
