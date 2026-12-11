"""
The player status dot (task 44.1): the pure rules (src/services/presence_rules.py) and the real client path - GET
/api/v1/social/presence and the older player cards of /social - with the kid rule, the "hide my status" setting and time
passing (a connection mark older than PRESENCE_STALE_MS no longer counts).
"""

import pytest
from sqlalchemy import select

from src.models.social import Follow
from src.models.user import User
from src.services import connection_manager as cm
from src.services import presence_rules
from src.services.connection_manager import PRESENCE_STALE_MS, manager
from src.services.game_state import state_manager

API = "/api/v1/social"
NOW_MS = 1_000_000_000


def auth(token: str) -> dict:
    return {"Authorization": f"Bearer {token}"}


@pytest.fixture
def frozen_now(monkeypatch):
    """Presence marks are compared with an injected clock, not the machine's."""
    clock = {"ms": NOW_MS}
    monkeypatch.setattr(cm, "_now_ms", lambda: clock["ms"])
    return clock


async def connect(user_id: int, at_ms: int = NOW_MS) -> None:
    """A live connection of the player on some worker: a fresh mark in presence:user:{id}."""
    await manager.redis.zadd(f"presence:user:{user_id}", {f"conn-{user_id}": at_ms})


async def start_game(game_id: int, white_id: int, black_id: int) -> None:
    """A live game in Redis, as state_manager.initialize_game leaves it."""
    await state_manager.redis.hset(f"game:{game_id}:state",
                                   mapping={"status": "in_progress", "white_id": white_id, "black_id": black_id})
    for uid in (white_id, black_id):
        await state_manager.redis.set(f"user:{uid}:current_game", str(game_id))


def statuses(client, token: str, *names: str) -> dict:
    response = client.get(f"{API}/presence", params=[("u", name) for name in names], headers=auth(token))
    assert response.status_code == 200, response.text
    return response.json()["players"]


# --- pure rules ---------------------------------------------------------------------------------------------------

@pytest.mark.parametrize(("online", "playing", "expected"), [
    (False, False, "offline"), (True, False, "online"), (True, True, "playing"), (False, True, "playing"),
])
def test_status_precedence(online, playing, expected):
    assert presence_rules.status_of(online=online, playing=playing) == expected


@pytest.mark.parametrize(("is_self", "shows", "kid", "kid_follows", "expected"), [
    (True, False, True, False, True),      # oneself - always
    (False, True, False, False, True),     # an adult who shows the dot - everyone
    (False, False, False, False, False),   # hidden in the settings - nobody else
    (False, True, True, False, False),     # a child - not a stranger
    (False, True, True, True, True),       # a child - a player the child follows
    (False, False, True, True, False),     # a child who hid the dot - nobody, followed or not
])
def test_who_may_see(is_self, shows, kid, kid_follows, expected):
    assert presence_rules.may_see(is_self=is_self, shows_presence=shows, is_kid=kid,
                                  kid_follows_viewer=kid_follows) is expected


# --- the client path ----------------------------------------------------------------------------------------------

async def test_offline_online_playing(client, token_user_1, test_user_1, test_user_2, frozen_now):
    assert statuses(client, token_user_1, "player2") == {"player2": {"status": "offline", "game_id": None}}
    await connect(test_user_2.id)
    assert statuses(client, token_user_1, "PLAYER2")["player2"] == {"status": "online", "game_id": None}
    await start_game(77, test_user_1.id, test_user_2.id)
    assert statuses(client, token_user_1, "player2", "player1") == {
        "player2": {"status": "playing", "game_id": 77},
        "player1": {"status": "playing", "game_id": 77},   # oneself, with no socket in this test: the game decides
    }


async def test_a_finished_game_is_not_playing(client, token_user_1, test_user_1, test_user_2, frozen_now):
    await start_game(78, test_user_1.id, test_user_2.id)
    await state_manager.redis.hset("game:78:state", mapping={"status": "completed"})
    assert statuses(client, token_user_1, "player2")["player2"]["status"] == "offline"


async def test_a_mark_past_its_lifetime_is_offline(client, token_user_1, test_user_2, frozen_now):
    await connect(test_user_2.id, at_ms=NOW_MS)
    frozen_now["ms"] = NOW_MS + PRESENCE_STALE_MS - 1
    assert statuses(client, token_user_1, "player2")["player2"]["status"] == "online"
    frozen_now["ms"] = NOW_MS + PRESENCE_STALE_MS + 1      # the worker died: no heartbeat for 35 s
    assert statuses(client, token_user_1, "player2")["player2"]["status"] == "offline"
    assert manager.redis.zsets[f"presence:user:{test_user_2.id}"] == {}   # the stale mark is pruned


async def test_a_child_is_hidden_from_strangers(client, token_user_1, test_user_1, test_user_2, db_session,
                                                frozen_now):
    test_user_2.kid_mode = True
    await db_session.commit()
    await connect(test_user_2.id)
    assert statuses(client, token_user_1, "player2") == {}      # left out, as if no such player
    # The same rule on every older card: search does not find the child; relation and follow do not know the child
    # (task 44.5, owner decision 08.12.2026), and an earlier follow keeps the child out of "following".
    assert client.get(f"{API}/relation/player2", headers=auth(token_user_1)).status_code == 404
    assert client.post(f"{API}/follow/player2", headers=auth(token_user_1)).status_code == 404
    db_session.add(Follow(follower_id=test_user_1.id, followee_id=test_user_2.id))   # a follow from before kid mode
    await db_session.commit()
    assert client.get(f"{API}/following", headers=auth(token_user_1)).json()["players"] == []

    db_session.add(Follow(follower_id=test_user_2.id, followee_id=test_user_1.id))   # the child chose this player
    await db_session.commit()
    assert statuses(client, token_user_1, "player2")["player2"]["status"] == "online"
    assert client.get(f"{API}/relation/player2", headers=auth(token_user_1)).json()["online"] is True


async def test_a_hidden_status_is_seen_only_by_its_owner(client, token_user_1, token_user_2, test_user_2, frozen_now,
                                                         db_session):
    answer = client.patch("/api/v1/profile/me/settings", json={"show_presence": False}, headers=auth(token_user_2))
    assert answer.status_code == 200 and answer.json()["show_presence"] is False
    assert client.get("/api/v1/profile/me", headers=auth(token_user_2)).json()["show_presence"] is False
    await connect(test_user_2.id)
    assert statuses(client, token_user_1, "player2") == {}
    assert statuses(client, token_user_2, "player2")["player2"]["status"] == "online"
    stored = await db_session.scalar(select(User.show_presence).where(User.id == test_user_2.id))
    assert stored is False


async def test_unknown_names_bots_and_limits(client, token_user_1, db_session):
    db_session.add(User(username="some_bot", hashed_password="x", is_bot=True))
    await db_session.commit()
    assert statuses(client, token_user_1, "nobody_here", "some_bot", " ") == {}
    too_many = [("u", f"name{i}") for i in range(presence_rules.MAX_PRESENCE_BATCH + 1)]
    assert client.get(f"{API}/presence", params=too_many, headers=auth(token_user_1)).status_code == 422
    assert client.get(f"{API}/presence", headers=auth(token_user_1)).status_code == 422


async def test_a_game_against_a_hidden_child_has_no_watch_link(client, token_user_1, test_user_1, test_user_2,
                                                               db_session, frozen_now):
    adult = User(username="adult3", hashed_password="x")
    db_session.add(adult)
    test_user_2.kid_mode = True
    await db_session.commit()
    await start_game(90, adult.id, test_user_2.id)
    assert statuses(client, token_user_1, "adult3")["adult3"] == {"status": "playing", "game_id": None}
    db_session.add(Follow(follower_id=test_user_2.id, followee_id=test_user_1.id))   # the child chose this viewer
    await db_session.commit()
    assert statuses(client, token_user_1, "adult3")["adult3"] == {"status": "playing", "game_id": 90}


def test_guests_see_no_dots(client):
    assert client.get(f"{API}/presence", params={"u": "player2"}).status_code == 401


async def test_redis_failure_reads_as_offline(client, token_user_1, test_user_2, frozen_now, monkeypatch, caplog):
    from redis.exceptions import ConnectionError as RedisConnectionError

    class DownPipeline:
        def __getattr__(self, name):
            return lambda *args, **kwargs: self

        async def execute(self):
            raise RedisConnectionError("down")

    monkeypatch.setattr(manager.redis, "pipeline", lambda transaction=True: DownPipeline())
    assert statuses(client, token_user_1, "player2")["player2"] == {"status": "offline", "game_id": None}
    assert "unreadable" in caplog.text and "Presence check failed" in caplog.text


async def test_the_status_poll_holds_no_db_connection_across_redis(client, token_user_1, test_user_2, frozen_now,
                                                                   monkeypatch):
    """
    Task 45.20 (class 3 of the cold audit): every open page asks for the status dots every few seconds; the read
    transaction of the request stayed open across the Redis reads. The read now ends first.
    """
    from src.services import presence

    order: list[str] = []
    real_end, real_online = presence.end_reads, manager.online_among

    async def end_reads(db):
        order.append("end_reads")
        await real_end(db)

    async def online_among(ids):
        order.append("redis")
        return await real_online(ids)

    monkeypatch.setattr(presence, "end_reads", end_reads)
    monkeypatch.setattr(manager, "online_among", online_among)
    statuses(client, token_user_1, "player2")
    assert order == ["end_reads", "redis"]


async def test_a_block_hides_the_status_and_the_game_both_ways(client, token_user_1, test_user_1, test_user_2, db_session,
                                                              frozen_now):
    """Task 45.16 (A-8): a blocked player saw when the blocker was online, and the "watch" link of their game."""
    from src.models.social import Block

    await connect(test_user_2.id)
    await start_game(91, test_user_2.id, 999)
    db_session.add(Block(blocker_id=test_user_2.id, blocked_id=test_user_1.id))
    await db_session.commit()
    assert statuses(client, token_user_1, "player2") == {}                # hidden, exactly like an unknown name


def test_the_rule_hides_across_a_block():
    assert not presence_rules.may_see(is_self=False, shows_presence=True, is_kid=False, kid_follows_viewer=True,
                                      blocked=True)
    assert presence_rules.may_see(is_self=True, shows_presence=True, is_kid=False, kid_follows_viewer=True, blocked=True)
