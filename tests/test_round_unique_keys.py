"""
Database backstops for round generation (task 35.19): a tournament slot (round, board, stage) holds one game, and in a
Swiss round a player has at most one game; an arena (round 0) keeps any number of games per player. The row locks in
src/services/tournaments.py and src/services/arena.py are the first line; these keys refuse a double generation even
if a lock is bypassed.
"""

from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy.exc import IntegrityError

from src.models.arena import Arena, ArenaGame
from src.models.game import Game, GameStatus
from src.models.tournament import Tournament, TournamentGame


def _slot(tournament_id: int, board: int = 1, stage: str = "main") -> TournamentGame:
    return TournamentGame(tournament_id=tournament_id, round=1, board=board, stage=stage, white_seat=1, black_seat=2,
                          base_time_ms=60_000, increment_ms=0)


async def _arena_with_games(db, test_user_1, test_user_2, rounds: tuple[int, int]) -> None:
    now = datetime.now(UTC)
    arena = Arena(base_time_ms=60_000, increment_ms=0, starts_at=now, ends_at=now + timedelta(hours=1))
    games = [Game(white_player_id=test_user_1.id, black_player_id=test_user_2.id, status=GameStatus.IN_PROGRESS)
             for _ in rounds]
    db.add_all([arena, *games])
    await db.flush()
    db.add_all([ArenaGame(arena_id=arena.id, game_id=game.id, white_id=test_user_1.id, black_id=test_user_2.id,
                          round=rnd) for game, rnd in zip(games, rounds, strict=True)])
    await db.flush()


async def test_a_tournament_slot_holds_one_game(db_session, test_user_1):
    tournament = Tournament(owner_id=test_user_1.id, format="swiss", size=4, status="active", base_time_ms=60_000,
                            increment_ms=0)
    db_session.add(tournament)
    await db_session.flush()
    db_session.add_all([_slot(tournament.id), _slot(tournament.id, board=2), _slot(tournament.id, stage="rematch")])
    await db_session.flush()  # other boards and stages of the same round are fine

    db_session.add(_slot(tournament.id))
    with pytest.raises(IntegrityError):
        await db_session.flush()


async def test_a_player_has_one_game_per_swiss_round(db_session, test_user_1, test_user_2):
    with pytest.raises(IntegrityError):
        await _arena_with_games(db_session, test_user_1, test_user_2, rounds=(1, 1))


async def test_an_arena_keeps_many_games_per_player(db_session, test_user_1, test_user_2):
    await _arena_with_games(db_session, test_user_1, test_user_2, rounds=(0, 0))
