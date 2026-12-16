"""
The dates a game stores follow the injected clock (task 39.46): the PGN date of a finished game and the finish time of
an aborted one used to be read from the machine (datetime.now), so a test that moves state_manager.clock - and a server
whose processes share one time line through Redis - saw them disagree with every other time of the game.
"""

from datetime import UTC, datetime

import pytest

from src.models.game import Game, GameStatus
from src.models.user import User
from src.services.game_state import clock_datetime, state_manager

# 15 March 2031, 10:00 UTC: far from the machine's date, so a read of the real clock cannot pass by chance.
FAKE_MS = int(datetime(2031, 3, 15, 10, 0, tzinfo=UTC).timestamp() * 1000)


class _Clock:
    def now_ms(self) -> int:
        return FAKE_MS


@pytest.fixture
def frozen(monkeypatch):
    monkeypatch.setattr(state_manager, "clock", _Clock())


async def _game(db_session, game_id: int) -> Game:
    white, black = (User(username=f"dates_{game_id}_{i}", hashed_password="pw") for i in range(2))
    db_session.add_all([white, black])
    await db_session.commit()
    game = Game(id=game_id, white_player_id=white.id, black_player_id=black.id, status=GameStatus.IN_PROGRESS,
                base_time_ms=180000, increment_ms=0)
    db_session.add(game)
    await db_session.commit()
    return game


def test_clock_datetime_is_the_clocks_moment_in_utc():
    assert clock_datetime(_Clock()) == datetime(2031, 3, 15, 10, 0, tzinfo=UTC)


async def test_an_aborted_games_finish_time_is_the_clocks(db_session, frozen):
    game = await _game(db_session, 8901)
    await state_manager._finalize_abort_in_db(db_session, game.id, game.white_player_id, game.black_player_id)
    await db_session.refresh(game)
    assert game.status == GameStatus.ABORTED
    assert game.finished_at.replace(tzinfo=UTC) == datetime(2031, 3, 15, 10, 0, tzinfo=UTC)


async def test_a_finished_games_pgn_date_is_the_clocks(db_session, frozen):
    game = await _game(db_session, 8902)
    await state_manager.initialize_game(game.id, game.white_player_id, game.black_player_id, 180000, 0)
    await state_manager._record_finish(db_session, game.id, "1-0", "resignation")
    await db_session.refresh(game)
    assert game.pgn_date == "2031.03.15"
    # Cold audit 16.12, #2: the finish time too - it was the database's now(), not the clock the comment promised.
    assert game.finished_at.replace(tzinfo=UTC) == datetime(2031, 3, 15, 10, 0, tzinfo=UTC)
