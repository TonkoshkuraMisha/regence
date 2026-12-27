# --- FILE: src/services/puzzle_previews.py ---
"""
The positions the puzzle page's mode cards show (task 48.31, step 8; owner decision of 24.12.2026, docs/owner-decisions
section 24: every item of a learning section is a card with its position). Before the first puzzle the page lists its
modes as cards (frontend/src/components/puzzles/PuzzleModeCard.tsx); a mode that serves positions shows one it really
serves, from the side that solves it:

- daily - the puzzle of the day (puzzles.daily_puzzle), after the opponent's first move;
- themes - the showcase of the path's first technique (puzzles.demo_puzzles, the first example its page demonstrates);
- save - the showcase of the draw goal, the puzzles "Save the game" serves (puzzles.goal_clause, task 27.9);
- drills - a generator exercise of a random kind and piece at level 1, new on every visit (generated_drills.random_drill);
- defense - a "What is threatened?" drill at the player's stage (defense_drills.preview);
- personal - the player's next mistake due for review (personal_puzzles.next_due).

"By rating" and "Timed" show their emblem: every choice of their puzzle starts an attempt. Everything here only reads -
no attempt, session, recent list or history is written - so a card never changes what its mode serves next, nor a
rating. A guest gets the modes open to guests (the client's GUEST_MODES): the three of a signed-in player answer None
for a guest. A mode with nothing to show (an empty database, no mistake due) is left out, and its card shows the emblem;
so is a mode whose stored row does not replay (no moves, an illegal first move) - logged, the other cards still come.
Data: the puzzles, puzzle_themes, defense_drills and personal_puzzles tables, the generator's seed table
(data/drills/seeds.json). Route - GET /api/v1/puzzles/previews (src/api/puzzles.py).
"""

import asyncio
import datetime as dt
import logging
import random
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from typing import TypedDict

import chess
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from src.models.puzzle import Puzzle
from src.models.user import User
from src.services import defense_drills, generated_drills, personal_puzzles
from src.services.puzzle_stats import showcase_order
from src.services.puzzles import PuzzleError, Solver, daily_puzzle, demo_puzzles, goal_clause, solver_color
from src.services.themes import THEMES

logger = logging.getLogger(__name__)

# The technique whose showcase the "Techniques" card shows: the first of the path (the theme registry's order).
PATH_FIRST_THEME = THEMES[0].code
# The goal of the puzzles "Save the game" serves (task 27.9).
SAVE_GOAL = "draw"
# The defence drill kind of the "Defence" card: the one the defence page opens with.
DEFENSE_KIND = "threat"
# Generator exercises on the card come from their first level, as on the trainers' cards (task 48.31, step 7).
DRILL_LEVEL = 1


class Preview(TypedDict):
    """A card's position: the FEN and the side at the bottom of the diagram, the one that solves."""

    fen: str
    color: str


@dataclass(frozen=True)
class PreviewRequest:
    """What a preview is built from: the database, who looks, the day of the daily puzzle, the source of chance."""

    db: AsyncSession
    solver: Solver
    day: dt.date
    rng: random.Random


def _side_to_move(fen: str) -> str:
    return "white" if chess.Board(fen).turn == chess.WHITE else "black"


def _after_first_move(fen: str, first_move: str) -> str:
    """The position a puzzle is solved from: a stored puzzle starts before the opponent's first move."""
    board = chess.Board(fen)
    board.push_uci(first_move)
    return board.fen()


def _puzzle_preview(puzzle: Puzzle) -> Preview:
    return {"fen": _after_first_move(puzzle.fen, puzzle.moves.split()[0]), "color": solver_color(puzzle)}


async def _daily(request: PreviewRequest) -> Preview | None:
    return _puzzle_preview(await daily_puzzle(request.db, request.day))


async def _first_technique(request: PreviewRequest) -> Preview | None:
    demos = await demo_puzzles(request.db, PATH_FIRST_THEME, count=1)
    return {"fen": _after_first_move(demos[0]["fen"], demos[0]["moves"][0]), "color": demos[0]["color"]} if demos else None


async def _save_the_game(request: PreviewRequest) -> Preview | None:
    puzzle = await request.db.scalar(select(Puzzle).where(goal_clause(SAVE_GOAL)).order_by(*showcase_order()).limit(1))
    return _puzzle_preview(puzzle) if puzzle else None


async def _generated_drill(request: PreviewRequest) -> Preview | None:
    if not isinstance(request.solver, User):
        return None
    # Building a mate in two searches the position (up to ~15 ms): off the event loop. The request's own Random is not
    # shared with another thread.
    drill = await asyncio.to_thread(generated_drills.random_drill, DRILL_LEVEL, request.rng)
    return {"fen": drill.fen, "color": _side_to_move(drill.fen)}


async def _defense_drill(request: PreviewRequest) -> Preview | None:
    if not isinstance(request.solver, User):
        return None
    drill = await defense_drills.preview(request.db, request.solver, DEFENSE_KIND)
    return {"fen": drill.fen, "color": defense_drills.defender_color(drill)} if drill else None


async def _next_mistake(request: PreviewRequest) -> Preview | None:
    if not isinstance(request.solver, User):
        return None
    puzzle = await personal_puzzles.next_due(request.db, request.solver)
    return {"fen": puzzle.fen, "color": _side_to_move(puzzle.fen)} if puzzle else None


# The preview of each mode, by the page's mode code (frontend/src/components/puzzles/puzzleModes.ts); a mode not listed
# ("rated", "timed") shows its emblem. A new previewed mode is one entry here.
PREVIEW_SOURCES: dict[str, Callable[[PreviewRequest], Awaitable[Preview | None]]] = {
    "daily": _daily,
    "themes": _first_technique,
    "save": _save_the_game,
    "drills": _generated_drill,
    "defense": _defense_drill,
    "personal": _next_mistake,
}


async def hub_previews(db: AsyncSession, solver: Solver, *, day: dt.date,
                       rng: random.Random | None = None) -> dict[str, Preview]:
    """
    The previews of the puzzle page's mode cards, by mode code: only the modes this viewer sees that have a position to
    show. Read only (see the module docstring). The sources run one after another: they share one database session.
    """
    request = PreviewRequest(db=db, solver=solver, day=day, rng=rng or random.Random())
    previews: dict[str, Preview] = {}
    for mode, build in PREVIEW_SOURCES.items():
        try:
            preview = await build(request)
        except PuzzleError:
            continue  # nothing to show (no puzzle, no usable seed): the card keeps its emblem
        except (ValueError, IndexError) as exc:
            # A stored row that does not replay (no moves, an illegal first move): this card keeps its emblem and the
            # others still come; the log names the mode so the row can be found.
            logger.warning("Puzzle card preview skipped (%s): %s", mode, exc)
            continue
        if preview is not None:
            previews[mode] = preview
    return previews
