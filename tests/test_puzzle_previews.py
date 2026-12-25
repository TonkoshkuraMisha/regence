# --- FILE: tests/test_puzzle_previews.py ---
"""
The positions of the puzzle page's mode cards (task 48.31, step 8; src/services/puzzle_previews.py, GET /puzzles/previews):
each previewed mode shows a position it really serves, from the side that solves it; a guest gets the modes open to
guests; a mode with nothing to show is left out; and nothing is written - no attempt, no puzzle or defence session, no
recent list - so a card never changes what its mode serves next.
"""
import datetime as dt
import random
import re
from pathlib import Path

import chess
import pytest
from sqlalchemy import func, select

from src.db import redis as redis_module
from src.models.game import Game, GameStatus
from src.models.puzzle import PersonalPuzzle, Puzzle, PuzzleAttempt
from src.services import defense_drills, generated_drills, puzzle_previews
from src.services import puzzles as service
from src.services.puzzle_import import import_rows

API = "/api/v1/puzzles"
GUEST = {"X-Guest-Id": "7c1d2e3f-4a5b-4c6d-8e9f-0a1b2c3d4e5f"}
PUZZLE_MODES_TS = Path(__file__).resolve().parent.parent / "frontend/src/components/puzzles/puzzleModes.ts"
# The modes a guest sees a position on: the three open to guests that serve positions.
GUEST_PREVIEWS = {"daily", "themes", "save"}
# Where the player erred in their own game (White to move): the position of their next mistake.
MISTAKE_FEN = "r1bqkbnr/pppp1ppp/2n5/4p3/4P3/5N2/PPPP1PPP/RNBQKB1R w KQkq - 2 3"


def _row(puzzle_id: str, fen: str, moves: str, tags: str, rating: int = 1500, popularity: int = 96) -> dict:
    return {"PuzzleId": puzzle_id, "FEN": fen, "Moves": moves, "Rating": str(rating), "RatingDeviation": "75",
            "Popularity": str(popularity), "NbPlays": "1000", "Themes": tags}


BACK_RANK = _row("BR2", "4r1k1/5ppp/8/8/8/8/3R1PPP/3R2K1 b - - 0 1", "e8e2 d2d8 e2e8 d8e8", "mateIn2 backRankMate")
FORK = _row("FK1", "r2q2k1/ppp3pp/8/4N3/8/8/PPP2PPP/R2QK2R b KQ - 0 1", "g8h8 e5f7", "fork short", rating=1450)
# The draw goal ("equality" is a draw theme): the puzzle "Save the game" serves.
LEVEL = _row("EQ1", "6k1/5ppp/8/8/8/8/5PPP/R2R2K1 b - - 0 1", "g8h8 a1a8", "equality", rating=1400)


def _auth(token: str) -> dict:
    return {"Authorization": f"Bearer {token}"}


def _solved_from(row: dict) -> dict:
    """The preview a stored puzzle gives: the position after the opponent's first move, from the solver's side."""
    board = chess.Board(row["FEN"])
    board.push_uci(row["Moves"].split()[0])
    return {"fen": board.fen(), "color": "white" if board.turn == chess.WHITE else "black"}


@pytest.fixture
async def puzzles(db_session):
    await import_rows(db_session, [BACK_RANK, FORK, LEVEL])


@pytest.fixture
async def threat_drill(db_session):
    row = next(row for row in defense_drills.read_drills() if row["Kind"] == "threat")
    await defense_drills.import_drills(db_session, [row])
    return row


@pytest.fixture
async def mistake(db_session, test_user_1, test_user_2):
    game = Game(white_player_id=test_user_1.id, black_player_id=test_user_2.id, status=GameStatus.COMPLETED, result="0-1")
    db_session.add(game)
    await db_session.flush()
    puzzle = PersonalPuzzle(user_id=test_user_1.id, game_id=game.id, ply=5, fen=MISTAKE_FEN, solution="f1c4",
                            played="f1e2", cp_loss=150, themes="", done=False,
                            due_at=dt.datetime.now(dt.UTC) - dt.timedelta(days=1))
    db_session.add(puzzle)
    await db_session.commit()
    return puzzle


async def _nothing_started(solver: service.Solver) -> None:
    """No active puzzle for this solver and, for a player, no defence drill started and none in the recent list."""
    redis = redis_module.redis_client
    assert await redis.get(service._session_key(service.session_owner(solver))) is None
    if not isinstance(solver, service.Guest):
        assert await redis.get(defense_drills._session_key(solver.id)) is None
        assert await redis.lrange(defense_drills._recent_key(solver.id), 0, -1) == []


async def test_guest_sees_the_guest_modes_positions_and_nothing_starts(client, puzzles, threat_drill, mistake, db_session):
    # A drill and a player's mistake exist, yet a guest gets only the modes open to guests.
    response = client.get(f"{API}/previews", headers=GUEST)
    assert response.status_code == 200, response.text
    previews = response.json()["previews"]
    assert set(previews) == GUEST_PREVIEWS
    daily = await service.daily_puzzle(db_session, dt.datetime.now(dt.UTC).date())
    assert previews["daily"] == _solved_from(next(r for r in (BACK_RANK, FORK, LEVEL) if r["FEN"] == daily.fen))
    assert previews["themes"] == _solved_from(FORK)  # the showcase of "fork", the path's first technique
    assert previews["save"] == _solved_from(LEVEL)
    await _nothing_started(service.Guest(guest_id=GUEST["X-Guest-Id"]))
    assert await db_session.scalar(select(func.count()).select_from(PuzzleAttempt)) == 0


async def test_signed_in_player_sees_every_previewed_mode_and_nothing_changes(client, token_user_1, test_user_1, puzzles,
                                                                             threat_drill, mistake, db_session):
    due_before = mistake.due_at
    previews = client.get(f"{API}/previews", headers=_auth(token_user_1)).json()["previews"]
    assert set(previews) == set(puzzle_previews.PREVIEW_SOURCES)
    assert previews["defense"]["fen"] == threat_drill["FEN"]
    assert previews["personal"] == {"fen": MISTAKE_FEN, "color": "white"}
    drill = chess.Board(previews["drills"]["fen"])
    assert drill.is_valid() and previews["drills"]["color"] == ("white" if drill.turn == chess.WHITE else "black")
    # Showing the cards started nothing: no attempt, no session, the recent list empty, the mistake not moved.
    await _nothing_started(test_user_1)
    assert await db_session.scalar(select(func.count()).select_from(PuzzleAttempt)) == 0
    await db_session.refresh(mistake)
    # (SQLite reads the time back without its zone.)
    assert mistake.attempts == 0 and mistake.due_at.replace(tzinfo=None) == due_before.replace(tzinfo=None)


async def test_a_stored_row_that_does_not_replay_costs_only_its_own_card(client, puzzles, monkeypatch, caplog):
    broken = Puzzle(fen=BACK_RANK["FEN"], moves="a1a8 a8a1")  # no piece on a1: the first move does not replay

    async def daily(_db, _day):
        return broken

    monkeypatch.setattr(puzzle_previews, "daily_puzzle", daily)
    previews = client.get(f"{API}/previews", headers=GUEST).json()["previews"]
    assert set(previews) == GUEST_PREVIEWS - {"daily"}
    assert "Puzzle card preview skipped (daily)" in caplog.text


async def test_a_mode_with_nothing_to_show_is_left_out(client, token_user_1):
    # An empty database: no puzzle, no drill, no mistake - only the generator still has a position.
    assert client.get(f"{API}/previews", headers=GUEST).json() == {"previews": {}}
    assert set(client.get(f"{API}/previews", headers=_auth(token_user_1)).json()["previews"]) == {"drills"}


def test_random_drill_takes_a_combination_of_the_level():
    drill = generated_drills.random_drill(1, random.Random(5))
    assert drill.level == 1 and f"{drill.kind}.{drill.piece}.1" in generated_drills.seeds()
    with pytest.raises(service.PuzzleError) as refused:
        generated_drills.random_drill(99)
    assert refused.value.code == "no_puzzles_available"


def test_previewed_modes_are_modes_of_the_page():
    """
    The server previews exactly the modes the page draws a position for (puzzleModes.ts PREVIEWED_MODES), all of them modes
    of the page; what a guest sees a position on is open to guests, the rest needs an account.
    """
    source = PUZZLE_MODES_TS.read_text(encoding="utf-8")
    modes = set(re.findall(r"'(\w+)'", re.search(r"export type Mode = ([^;]+);", source).group(1)))
    guest_modes = set(re.findall(r"'(\w+)'", re.search(r"GUEST_MODES[^\[]+\[([^\]]+)\]", source).group(1)))
    previewed = set(re.findall(r"'(\w+)'", re.search(r"PREVIEWED_MODES[^\[]+\[([^\]]+)\]", source).group(1)))
    assert set(puzzle_previews.PREVIEW_SOURCES) == previewed
    assert previewed <= modes
    assert guest_modes >= GUEST_PREVIEWS
    assert set(puzzle_previews.PREVIEW_SOURCES) - GUEST_PREVIEWS <= modes - guest_modes
