# --- FILE: tests/test_fair_play.py ---
"""
Fair play: position evaluation and bot moves are unavailable while the player has a rated game in progress,
neither with his token nor without a token from his address. Another account from the same address is not blocked,
but leaves a signal for the anti-cheat.
"""

import time

import pytest

from src.api import fair_play
from src.core.config import settings
from src.core.errors import ApiError
from src.db import redis as redis_module
from src.models.active_game import ActiveGamePlayer
from src.models.game import Game, GameStatus
from src.models.move import Move
from src.services.anticheat import evaluate_game_telemetry
from src.services.game_state import state_manager

POSITION_URL = "/api/v1/analysis/position"
BOT_MOVE_URL = "/api/v1/bots/move"
START_FEN = "rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR w KQkq - 0 1"
TEST_CLIENT_IP = "testclient"  # address under which the server sees TestClient


def _auth(token: str) -> dict:
    return {"Authorization": f"Bearer {token}"}


@pytest.fixture
async def rated_game(test_user_1, test_user_2):
    await state_manager.initialize_game(
        game_id=501, white_id=test_user_1.id, black_id=test_user_2.id, base_time_ms=180000, increment_ms=0,
    )
    return 501


async def test_player_in_rated_game_gets_no_position_analysis(client, rated_game, token_user_1):
    response = client.post(POSITION_URL, json={"moves": ["e4"]}, headers=_auth(token_user_1))

    assert response.status_code == 409
    assert response.json()["detail"]["code"] == "engine_locked_in_game"


async def test_player_in_rated_game_cannot_ask_a_bot_for_a_move(client, rated_game, token_user_2):
    response = client.post(
        BOT_MOVE_URL, json={"bot_id": "philidor", "fen": START_FEN}, headers=_auth(token_user_2),
    )
    assert response.status_code == 409


async def test_analysis_is_available_again_after_the_game(client, rated_game, token_user_1):
    await state_manager.claim_game_end(rated_game, "1-0", "resignation")
    await state_manager.clear_game_state(rated_game)

    response = client.post(POSITION_URL, json={"moves": ["e4"]}, headers=_auth(token_user_1))
    assert response.status_code == 200


async def test_user_without_a_game_is_not_affected(client, token_user_1):
    assert client.post(POSITION_URL, json={"moves": []}, headers=_auth(token_user_1)).status_code == 200


async def test_dropping_the_token_does_not_bypass_the_ban(client, rated_game, test_user_1):
    """The player is connected from address X: a tokenless request from X during his game is rejected."""
    await fair_play.remember_player_ip(test_user_1.id, TEST_CLIENT_IP)

    response = client.post(POSITION_URL, json={"moves": ["e4"]})

    assert response.status_code == 409
    assert response.json()["detail"]["code"] == "engine_locked_guest_ip"


async def test_guest_from_an_idle_address_is_allowed(client, test_user_1):
    await fair_play.remember_player_ip(test_user_1.id, TEST_CLIENT_IP)  # player exists, no game
    assert client.post(POSITION_URL, json={"moves": []}).status_code == 200


async def test_other_account_on_the_same_address_is_allowed_but_recorded(
        client, db_session, rated_game, test_user_1, test_user_2, token_user_1,
):
    """A third player on the same network uses analysis: not blocked, but the playing user gets a flag."""
    from src.core.security import create_user_token
    from src.models.user import User

    bystander = User(
        username="bystander", hashed_password="x", bullet_rating=1500, blitz_rating=1500,
        rapid_rating=1500, classical_rating=1500,
    )
    db_session.add(bystander)
    await db_session.commit()
    await db_session.refresh(bystander)
    await fair_play.remember_player_ip(test_user_1.id, TEST_CLIENT_IP)

    for _ in range(2):
        response = client.post(POSITION_URL, json={"moves": []}, headers=_auth(create_user_token(bystander)))
        assert response.status_code == 200

    # Counted per requesting account (task 39.58).
    assert await fair_play.engine_requesters_during_game(rated_game, test_user_1.id) == {bystander.id: 2}
    assert await fair_play.engine_requesters_during_game(rated_game, test_user_2.id) == {}


async def test_signal_is_reported_by_anticheat_without_penalty(db_session, test_user_1, test_user_2):
    game = Game(
        white_player_id=test_user_1.id, black_player_id=test_user_2.id, status=GameStatus.COMPLETED,
        result="1-0", is_rated=True,
    )
    db_session.add(game)
    await db_session.commit()
    db_session.add_all([
        Move(game_id=game.id, player_id=test_user_1.id, move_number=1, notation="e2e4", san="e4",
             fen_after="", time_taken_ms=900, window_blurred_before_move=False, is_premove=False, network_lag_ms=0),
        Move(game_id=game.id, player_id=test_user_2.id, move_number=1, notation="e7e5", san="e5",
             fen_after="", time_taken_ms=1100, window_blurred_before_move=False, is_premove=False, network_lag_ms=0),
    ])
    await db_session.commit()
    await fair_play._record_engine_signal(game.id, test_user_1.id, 4242)

    report = await evaluate_game_telemetry(db_session, game.id)

    assert report[test_user_1.id]["engine_requests_same_ip"] == 1
    assert report[test_user_2.id]["engine_requests_same_ip"] == 0
    assert report[test_user_1.id]["trust_factor"] == 100  # the signal alone does not penalize


async def test_guests_have_a_stricter_rate_limit(client, monkeypatch, token_user_1, freeze_rate_limit_window):
    monkeypatch.setattr(settings, "RATE_LIMIT_POSITION_ANALYSIS", 5)
    monkeypatch.setattr(settings, "RATE_LIMIT_POSITION_ANALYSIS_GUEST", 1)

    assert client.post(POSITION_URL, json={"moves": []}).status_code == 200
    assert client.post(POSITION_URL, json={"moves": []}).status_code == 429
    # A logged-in user has their own, more generous limit.
    codes = [client.post(POSITION_URL, json={"moves": []}, headers=_auth(token_user_1)).status_code for _ in range(5)]
    assert codes == [200] * 5


@pytest.fixture
def redis_down(monkeypatch):
    """Every Redis read of the fair-play check fails, as when the Redis server is unreachable."""
    async def broken(*args, **kwargs):
        raise ConnectionError("redis is down")

    monkeypatch.setattr(fair_play, "active_rated_game_id", broken)


async def test_redis_down_player_without_a_game_is_answered_from_the_database(client, redis_down, token_user_1):
    assert client.post(POSITION_URL, json={"moves": []}, headers=_auth(token_user_1)).status_code == 200


async def test_redis_down_player_in_a_game_is_still_refused(
        client, db_session, redis_down, test_user_1, test_user_2, token_user_1,
):
    game = Game(white_player_id=test_user_1.id, black_player_id=test_user_2.id, status=GameStatus.IN_PROGRESS,
                is_rated=True)
    db_session.add(game)
    await db_session.flush()
    db_session.add(ActiveGamePlayer(user_id=test_user_1.id, game_id=game.id))
    await db_session.commit()

    response = client.post(POSITION_URL, json={"moves": []}, headers=_auth(token_user_1))
    assert response.status_code == 409
    assert response.json()["detail"]["code"] == "engine_locked_in_game"


async def test_redis_down_guest_is_refused_because_the_address_cannot_be_checked(client, monkeypatch):
    async def broken(*args, **kwargs):
        raise ConnectionError("redis is down")

    monkeypatch.setattr(redis_module.redis_client, "zrangebyscore", broken)   # the read of the address memory
    response = client.post(POSITION_URL, json={"moves": []})
    assert response.status_code == 503
    assert response.json()["detail"]["code"] == "engine_check_unavailable"


async def test_both_stores_down_refuses_rather_than_lets_through():
    class BrokenDb:
        async def scalar(self, *args, **kwargs):
            raise ConnectionError("database is down")

    with pytest.raises(ApiError) as refused:
        await fair_play._check_without_redis(BrokenDb(), requester_id=7)  # type: ignore[arg-type]
    assert refused.value.status_code == 503 and refused.value.code == "engine_check_unavailable"


async def test_websocket_connection_remembers_the_player_address(test_user_1):
    from tests.test_ws_rate_limit import _CLOSE, QueueSocket, _NoDbSession, matchmaking_endpoint

    class Client:
        host = "203.0.113.7"

    socket = QueueSocket()
    socket.client = Client()
    socket.incoming.put_nowait(_CLOSE)
    await matchmaking_endpoint(socket, test_user_1, _NoDbSession)

    assert test_user_1.id in await fair_play.players_seen_at("203.0.113.7")


async def test_the_check_frees_the_db_connection_before_the_engine_works(client, monkeypatch, token_user_1):
    """Review 2, C-10: the engine work after the check needs no database; the request's transaction ends first."""
    ended: list[bool] = []
    real = fair_play.end_reads

    async def spy(db):
        ended.append(True)
        await real(db)

    monkeypatch.setattr(fair_play, "end_reads", spy)
    assert client.post(POSITION_URL, json={"moves": []}, headers=_auth(token_user_1)).status_code == 200
    assert ended == [True, True]          # after the token read, before the Redis work (task 51.8); again in finally


async def test_the_db_reads_end_before_the_redis_work_of_the_check(client, monkeypatch, token_user_1):
    """Task 51.8: the address members were looked up one by one while the request's transaction was still open."""
    events: list[str] = []
    real_end, real_players_at = fair_play.end_reads, fair_play._players_at

    async def end_spy(db):
        events.append("end_reads")
        await real_end(db)

    async def players_spy(ip, now):
        events.append("redis")
        return await real_players_at(ip, now)

    monkeypatch.setattr(fair_play, "end_reads", end_spy)
    monkeypatch.setattr(fair_play, "_players_at", players_spy)
    assert client.post(POSITION_URL, json={"moves": []}, headers=_auth(token_user_1)).status_code == 200
    assert events[:2] == ["end_reads", "redis"]


# --- Task 51.8: each player at an address counts on their own clock ----------------------------------------------------

async def test_a_player_seen_beyond_the_window_no_longer_locks_a_guest(client, rated_game, test_user_1):
    # Before: any connection renewed the whole set, so a player of a week ago still locked the address.
    long_ago = time.time() - fair_play.PLAYER_IP_TTL_S - 60
    await fair_play.remember_player_ip(test_user_1.id, TEST_CLIENT_IP, now=long_ago)
    await fair_play.remember_player_ip(4242, TEST_CLIENT_IP)              # someone else connects from there now

    assert client.post(POSITION_URL, json={"moves": []}).status_code == 200
    assert await fair_play.players_seen_at(TEST_CLIENT_IP) == {4242}


async def test_a_player_seen_beyond_the_window_produces_no_same_ip_signal(
        client, db_session, rated_game, test_user_1,
):
    from src.core.security import create_user_token
    from src.models.user import User

    bystander = User(username="late_bystander", hashed_password="x")
    db_session.add(bystander)
    await db_session.commit()
    await fair_play.remember_player_ip(test_user_1.id, TEST_CLIENT_IP, now=time.time() - fair_play.PLAYER_IP_TTL_S)

    response = client.post(POSITION_URL, json={"moves": []}, headers=_auth(create_user_token(bystander)))
    assert response.status_code == 200
    assert await fair_play.engine_requesters_during_game(rated_game, test_user_1.id) == {}


async def test_a_player_counts_for_the_window_after_their_own_last_connection():
    t0 = 1_000_000.0
    await fair_play.remember_player_ip(1, "198.51.100.4", now=t0)
    await fair_play.remember_player_ip(2, "198.51.100.4", now=t0 + 600)
    window = fair_play.PLAYER_IP_TTL_S
    assert await fair_play.players_seen_at("198.51.100.4", now=t0 + window - 1) == {1, 2}
    assert await fair_play.players_seen_at("198.51.100.4", now=t0 + window) == {2}        # player 1's window is over
    await fair_play.remember_player_ip(1, "198.51.100.4", now=t0 + window + 10)          # back on that network
    assert await fair_play.players_seen_at("198.51.100.4", now=t0 + window + 600) == {1}
    # Pruned on the way, not only filtered: the old member is gone from the key.
    assert await redis_module.redis_client.zrange("fairplay:ip_seen:198.51.100.4", 0, -1) == ["1"]
