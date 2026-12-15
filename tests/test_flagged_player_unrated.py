"""
A flagged player's lobby games are never rated (task 39.83, owner decision 15.12.2026, option "c"): the player with
is_cheater still plays in the lobby, but the challenge is published as casual - the opponent sees it before the start -
and the game record is created unrated on every lobby path (a challenge taken, a link, a rematch), even when the flag came
after the challenge was published. The pure rule is rating.rated_game; the real paths are the HTTP challenge and accept.
"""

from httpx import ASGITransport, AsyncClient
from sqlalchemy import select

from src.core.security import create_user_token
from src.main import app
from src.models.game import Game
from src.models.user import User
from src.services import matchmaker as mm_module
from src.services.matchmaker import matchmaker
from src.services.rating import rated_game

API = "/api/v1/profile/matchmaking"


async def _players(db_session, *names: str, flagged: str = "") -> list[User]:
    users = [User(username=name, hashed_password="pw", blitz_rating=1500, is_cheater=name == flagged) for name in names]
    db_session.add_all(users)
    await db_session.commit()
    return users


def _auth(user: User) -> dict:
    return {"Authorization": f"Bearer {create_user_token(user)}"}


def test_the_rule():
    fair, flagged = User(is_cheater=False), User(is_cheater=True)
    assert rated_game(True, fair, fair) is True
    assert rated_game(True, fair, flagged) is False
    assert rated_game(True, flagged) is False
    assert rated_game(False, fair) is False


async def test_a_flagged_players_challenge_is_casual_and_the_game_unrated(db_session):
    flagged, opponent = await _players(db_session, "fl_cheat", "fl_fair", flagged="fl_cheat")
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as ac:
        joined = await ac.post(
            f"{API}/join", json={"base_time_ms": 180000, "increment_ms": 2000, "rated": True}, headers=_auth(flagged)
        )
        assert joined.status_code == 200 and joined.json()["queued"] is True
        # The lobby shows it as casual: the opponent knows before accepting.
        listed = [p for p in await matchmaker.get_queue_players() if p["user_id"] == flagged.id]
        assert [p["rated"] for p in listed] == [False]
        assert await matchmaker.redis.zscore(mm_module._queue_name(180000, 2000, True), str(flagged.id)) is None
        accepted = await ac.post(f"{API}/accept/{flagged.id}", headers=_auth(opponent))
        assert accepted.status_code == 200 and accepted.json()["active"] is True
    game = await db_session.scalar(select(Game).where(Game.id == accepted.json()["game_id"]))
    assert game.is_rated is False


async def test_a_flag_set_after_the_challenge_still_makes_the_game_unrated(db_session):
    # The challenge was rated when published; the moderator's flag came before the start - the record decides.
    flagged, opponent = await _players(db_session, "fl_late", "fl_other")
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as ac:
        joined = await ac.post(
            f"{API}/join", json={"base_time_ms": 180000, "increment_ms": 2000, "rated": True}, headers=_auth(flagged)
        )
        assert joined.status_code == 200
        flagged.is_cheater = True
        await db_session.commit()
        accepted = await ac.post(f"{API}/accept/{flagged.id}", headers=_auth(opponent))
        assert accepted.status_code == 200
    game = await db_session.scalar(select(Game).where(Game.id == accepted.json()["game_id"]))
    assert game.is_rated is False


async def test_two_fair_players_still_play_rated(db_session):
    a, b = await _players(db_session, "fl_a", "fl_b")
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as ac:
        await ac.post(f"{API}/join", json={"base_time_ms": 180000, "increment_ms": 2000, "rated": True}, headers=_auth(a))
        accepted = await ac.post(f"{API}/accept/{a.id}", headers=_auth(b))
    game = await db_session.scalar(select(Game).where(Game.id == accepted.json()["game_id"]))
    assert game.is_rated is True
