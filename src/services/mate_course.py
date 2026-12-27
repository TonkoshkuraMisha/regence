# --- FILE: src/services/mate_course.py ---
"""
The mating pattern course (task 14.6): 20 patterns of catalogue section F in teaching order. Each has an explanation and two
demonstrations (catalogue texts and /puzzles/demo) and TASKS theme puzzles of increasing difficulty: theme puzzles by rating,
taken
evenly from the easiest to the hardest -- the set is constant while the database does not change. The course result is a
mixed check:
EXAM_SIZE puzzles of different patterns from the harder half of their sets.

The course puzzles are solved by the ordinary /puzzles/{id}/move but do not change the solver's rating: they can be taken
repeatedly.
The attempt is recorded in the history (puzzle_attempts) as for an ordinary puzzle.

The course list shows each pattern as a card with a diagram (task 48.31, owner request of 24.12.2026): the overview gives
the mate of the pattern's first demonstration, from the solver's side. The pattern page shows that demonstration with its
solution, so the card gives away none of the course puzzles.

Data: the puzzles and puzzle_themes tables (puzzles of the open lichess database, loaded by scripts/import_puzzles.py); the
course has no
tables of its own; the ten puzzles of each pattern are cached in Redis (mate_course:tasks:<theme>, TASK_CACHE_S). Routes
are in src/api/puzzles.py.
"""

import json
import logging
import random
from collections.abc import Sequence

import chess
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from src.core.types import JsonObject
from src.db import redis as redis_module
from src.models.puzzle import Puzzle, PuzzleTheme
from src.models.user import User
from src.services import puzzles as puzzles_service
from src.services.themes import THEMES_BY_CODE

logger = logging.getLogger(__name__)

# Codes of section F themes of the registry src/services/themes.py in study order: from simple mates to named ones.
COURSE: tuple[str, ...] = (
    "back_rank_mate", "corridor_mate", "smothered_mate", "arabian_mate", "anastasia_mate", "hook_mate",
    "epaulette_mate", "dovetail_mate", "queen_kiss_mate", "opera_mate", "boden_mate", "double_bishop_mate",
    "legal_mate", "greco_mate", "damiano_mate", "lolli_mate", "pillsbury_mate", "morphy_mate", "blackburne_mate",
    "vukovic_mate",
)
TASK_CACHE_S = 3600  # how long a pattern's set stays in Redis (task_ids); new puzzles join it at most this late
TASKS = 10  # puzzles in the set of one pattern (fewer if the database does not have that many for the theme)
EXAM_SIZE = 10  # puzzles in the final check: one per pattern, no more than the number of patterns with puzzles
EXAM_MINUTES = 10  # time for the check; the server only reports it to the client, the countdown is kept by the client

# Protection against a typo and against moving a theme to another registry section: the module will not load.
assert all(THEMES_BY_CODE[code].section == "F" for code in COURSE)


async def theme_counts(db: AsyncSession) -> dict[str, int]:
    """How many puzzles each course pattern has: one grouped count over the theme index, no puzzle rows read."""
    rows = (await db.execute(
        select(PuzzleTheme.theme, func.count()).where(PuzzleTheme.theme.in_(COURSE)).group_by(PuzzleTheme.theme)
    )).all()
    return {theme: int(count) for theme, count in rows}


def _tasks_key(theme: str) -> str:
    return f"mate_course:tasks:{theme}"


async def task_ids(db: AsyncSession, theme: str) -> list[int]:
    """
    Pattern puzzles from easy to hard: TASKS of them, evenly by theme rating. Kept in Redis for TASK_CACHE_S, shared by
    the API workers: ranking a theme of the full open database costs seconds (181 thousand puzzles of queen_kiss_mate:
    2.1 s on the 27.12 dump), and every course puzzle opens through this list. A cache miss or an unreachable Redis
    ranks again; puzzles imported meanwhile join the set when the entry expires.
    """
    try:
        raw = await redis_module.redis_client.get(_tasks_key(theme))
        if raw:
            return [int(pid) for pid in json.loads(raw)]
    except Exception as exc:  # the cache is an optimisation, not a condition of operation
        logger.warning("Mate course cache unavailable: %s", exc)
    ids = await _ranked_ids(db, theme)
    try:
        await redis_module.redis_client.set(_tasks_key(theme), json.dumps(ids), ex=TASK_CACHE_S)
    except Exception as exc:
        logger.warning("Mate course cache unavailable: %s", exc)
    return ids


async def _ranked_ids(db: AsyncSession, theme: str) -> list[int]:
    """
    The TASKS evenly spread puzzles, ranked by the database: only the chosen rows reach the API (cold audit 27.12, task
    39.196) - a frequent theme of the full open database holds tens of thousands of puzzles.
    """
    total = await theme_count(db, theme)
    ordered = (Puzzle.rating, Puzzle.id)
    if total <= TASKS:
        rows = (await db.execute(
            select(Puzzle.id).join(PuzzleTheme).where(PuzzleTheme.theme == theme).order_by(*ordered))).scalars().all()
        return list(rows)
    positions = sorted({round(i * (total - 1) / (TASKS - 1)) + 1 for i in range(TASKS)})  # 1-based ranks
    ranked = (select(Puzzle.id, func.row_number().over(order_by=ordered).label("rank"))
              .join(PuzzleTheme).where(PuzzleTheme.theme == theme).subquery())
    rows = (await db.execute(
        select(ranked.c.id).where(ranked.c.rank.in_(positions)).order_by(ranked.c.rank))).scalars().all()
    return list(rows)


async def theme_count(db: AsyncSession, theme: str) -> int:
    """How many puzzles one pattern has (an index-only count)."""
    return int(await db.scalar(select(func.count()).select_from(PuzzleTheme).where(PuzzleTheme.theme == theme)) or 0)


def mate_position(fen: str, moves: Sequence[str]) -> str:
    """The position after the whole line of a puzzle (UCI moves from its FEN): for a mating pattern, the mate itself."""
    board = chess.Board(fen)
    for uci in moves:
        board.push_uci(uci)
    return board.fen()


async def overview(db: AsyncSession) -> JsonObject:
    """
    The course patterns in order. Each pattern has:
    - how many puzzles it has (0: none yet);
    - the preview of its card: the mate of its first demonstration (puzzles.demo_puzzles, the most popular puzzle of the
      easiest stage) and the solver's colour, the side at the bottom of the diagram; None when it has no puzzles.
    """
    counts = await theme_counts(db)
    constructions: list[JsonObject] = []
    for code in COURSE:
        demos = await puzzles_service.demo_puzzles(db, code, 1)
        preview = ({"fen": mate_position(demos[0]["fen"], demos[0]["moves"]), "color": demos[0]["color"]}
                   if demos else None)
        constructions.append({"code": code, "available": min(counts.get(code, 0), TASKS), "preview": preview})
    return {"tasks": TASKS, "exam_size": EXAM_SIZE, "exam_minutes": EXAM_MINUTES, "constructions": constructions}


async def start_task(db: AsyncSession, user: User, theme: str, index: int) -> Puzzle:
    """
    Opens a mating pattern course puzzle by its number in the theme set. It is solved by an ordinary puzzle move
    (/puzzles/{id}/move) but does not change the solver's rating.
    """
    if theme not in COURSE:
        raise puzzles_service.PuzzleError("unknown_theme", 400, theme=theme)
    ids = await task_ids(db, theme)
    if not 0 <= index < len(ids):
        raise puzzles_service.PuzzleError("no_puzzles_available", 404)
    puzzle = await db.get(Puzzle, ids[index])
    if puzzle is None:  # a cached set naming a puzzle that is gone: rank again
        await redis_module.redis_client.delete(_tasks_key(theme))
        ids = await task_ids(db, theme)
        puzzle = await db.get(Puzzle, ids[index]) if index < len(ids) else None
        if puzzle is None:
            raise puzzles_service.PuzzleError("no_puzzles_available", 404)
    await puzzles_service.start(user, puzzle, course=theme)
    return puzzle


async def exam_plan(db: AsyncSession, rng: random.Random | None = None) -> list[JsonObject]:
    """
    A mixed check: puzzles of different patterns (one each), from the harder half of each set. Patterns
    are chosen at random; if some of them have no puzzles, the check is shorter than EXAM_SIZE. Returns pairs "theme, puzzle
    number in the set" -- the client opens the puzzle itself via ``start_task``.
    """
    rng = rng or random.Random()
    counts = await theme_counts(db)
    pool = []
    for code in COURSE:
        count = min(counts.get(code, 0), TASKS)
        if count:
            pool.append((code, count))
    rng.shuffle(pool)
    return [{"theme": code, "index": rng.randrange(count // 2, count)} for code, count in pool[:EXAM_SIZE]]
