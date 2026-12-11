"""
Owner's review of 11.12.2026, item 3: any player could name any game id and make the server restore that game from the
database into Redis for six hours (FINISHED_STATE_TTL_S) - through a refusal of a malformed or rate-limited move, or
through a spectator/chat action on someone else's finished game. Now a refusal reads Redis only, a finished game comes
back only for its own players, a running one for anyone (a spectator after a Redis loss), and the PGN replay runs in a
thread.
"""

import threading

from src.models.game import Game, GameStatus
from src.services import game_state as game_state_module
from src.services.game_state import state_manager
from tests.test_ws_rate_limit import _run

PGN = "1. e4 e5 2. Nf3 Nc6"
FEN_AFTER = "r1bqkbnr/pppp1ppp/2n5/4p3/4P3/5N2/PPPP1PPP/RNBQKB1R w KQkq - 2 3"


async def _game(db_session, white, black, status=GameStatus.COMPLETED) -> int:
    game = Game(white_player_id=white.id, black_player_id=black.id, status=status, result="1-0" if status ==
                GameStatus.COMPLETED else None, pgn=PGN, board_fen=FEN_AFTER, state_version=4,
                base_time_ms=180_000, increment_ms=0)
    db_session.add(game)
    await db_session.commit()
    return game.id


async def _in_redis(game_id: int) -> bool:
    return bool(await state_manager.redis.hgetall(f"game:{game_id}:state"))


async def test_a_stranger_cannot_bring_back_a_finished_game(db_session, test_user_1, test_user_2):
    from src.models.user import User

    stranger = User(username="recovery_stranger", hashed_password="x")
    db_session.add(stranger)
    await db_session.commit()
    gid = await _game(db_session, test_user_1, test_user_2)

    assert await state_manager.get_game_state(gid, viewer_id=stranger.id) is None
    assert not await _in_redis(gid)
    # Through the socket too: a stranger's chat history of that game.
    await _run(stranger, [{"action": "chat_history", "game_id": gid}])
    assert not await _in_redis(gid)


async def test_a_player_gets_their_own_finished_game_back(db_session, test_user_1, test_user_2):
    gid = await _game(db_session, test_user_1, test_user_2)
    state = await state_manager.get_game_state(gid, viewer_id=test_user_2.id)
    assert state is not None and state["status"] == "completed"
    assert await _in_redis(gid)


async def test_a_running_game_comes_back_for_a_spectator(db_session, test_user_1, test_user_2):
    from src.models.user import User

    spectator = User(username="recovery_spectator", hashed_password="x")
    db_session.add(spectator)
    await db_session.commit()
    gid = await _game(db_session, test_user_1, test_user_2, status=GameStatus.IN_PROGRESS)
    state = await state_manager.get_game_state(gid, viewer_id=spectator.id)
    assert state is not None and state["status"] == "in_progress"


async def test_a_refused_move_reads_redis_only(db_session, test_user_1, test_user_2):
    """A malformed move naming a game (even one's own) is refused without restoring anything from the database."""
    gid = await _game(db_session, test_user_1, test_user_2)
    socket = await _run(test_user_1, [{"action": "make_move", "game_id": gid, "move": "not a move"}])
    assert socket.events("error")
    assert not await _in_redis(gid)


async def test_the_pgn_replay_runs_off_the_event_loop(db_session, test_user_1, test_user_2, monkeypatch):
    gid = await _game(db_session, test_user_1, test_user_2)
    real = game_state_module.recovered_moves_uci
    threads = []

    def recording(*args):
        threads.append(threading.current_thread())
        return real(*args)

    monkeypatch.setattr(game_state_module, "recovered_moves_uci", recording)
    state = await state_manager.get_game_state(gid)
    assert state is not None and state["moves_uci"] == "e2e4 e7e5 g1f3 b8c6"
    assert threads and threads[0] is not threading.main_thread()
