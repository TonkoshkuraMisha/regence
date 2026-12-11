"""
Boards across API processes on a real Redis (task 45.13): the player's board on another worker keeps them at the game when
this worker's board closes; a board whose worker died goes stale after PRESENCE_STALE_MS; leaving the last board anywhere
is a disconnect for the game and the lobby, while a plain tab of the site stays connected.
"""

import os

import pytest

from src.services import connection_manager as cm
from src.services.connection_manager import PRESENCE_STALE_MS, ConnectionManager

pytestmark = [
    pytest.mark.integration,
    pytest.mark.skipif(not os.getenv("TEST_REDIS_URL"), reason="TEST_REDIS_URL not set (real Redis required)"),
]


class _Socket:
    def __init__(self) -> None:
        self.client = type("Client", (), {"host": "10.0.0.1"})()

    async def accept(self) -> None:
        return None

    async def send_text(self, text: str) -> None:
        return None

    async def close(self, code: int = 1000) -> None:
        return None


def _worker(real_redis, monkeypatch) -> ConnectionManager:
    monkeypatch.setattr(cm, "BOARD_GRACE_S", 0)
    worker = ConnectionManager()
    worker.redis = real_redis
    worker.pubsub = real_redis.pubsub()
    monkeypatch.setattr(worker, "_ensure_background_tasks", lambda: None)
    return worker


@pytest.fixture
def heard(monkeypatch):
    log: list[str] = []
    from src.services.game_state import state_manager
    from src.services.matchmaker import matchmaker

    def record(name: str):
        async def call(*args, **kwargs):
            log.append(name)
        return call

    monkeypatch.setattr(state_manager, "handle_player_disconnect", record("left"))
    monkeypatch.setattr(state_manager, "handle_player_reconnect", record("back"))
    monkeypatch.setattr(matchmaker, "leave_queue", record("queue_left"))
    monkeypatch.setattr(ConnectionManager, "remove_user_from_all_spectating", record("spectating_left"))
    return log


async def test_a_board_on_another_worker_keeps_the_player_at_the_game(real_redis, monkeypatch, heard):
    a, b = _worker(real_redis, monkeypatch), _worker(real_redis, monkeypatch)
    board_a, board_b, page_a = _Socket(), _Socket(), _Socket()
    await a.connect(board_a, 7, announces_boards=True)
    await a.connect(page_a, 7, announces_boards=True)
    await b.connect(board_b, 7, announces_boards=True)
    await a.set_board(board_a, 7, True)
    await b.set_board(board_b, 7, True)
    heard.clear()

    await a.disconnect(7, board_a)
    assert heard == []                                   # the board on worker b holds
    await b.disconnect(7, board_b)
    assert heard == ["spectating_left", "queue_left", "left"]   # the last board anywhere - while a plain tab stays
    assert await a.is_user_online(7)


async def test_a_dead_workers_board_goes_stale(real_redis, monkeypatch, heard):
    worker = _worker(real_redis, monkeypatch)
    now = [2_000_000_000]
    monkeypatch.setattr(cm, "_now_ms", lambda: now[0])
    await real_redis.zadd(cm._board_key(7), {"crashed-worker-conn": now[0]})
    assert await worker.is_at_board(7)
    now[0] += PRESENCE_STALE_MS + 1
    assert not await worker.is_at_board(7)
    assert await real_redis.zcard(cm._board_key(7)) == 0
