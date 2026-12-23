"""
A player flagged for unfair play during a running arena gets no new game (task 39.55, cold audit 09.12): join checks
the flag only at entry, and before this fix the lobby (POST /arenas/{id}/ready), the Swiss rounds and the match boards
kept pairing such a player with honest ones until the arena ended. Each format is driven past the moment the moderator
sets the flag: the flagged player's "Play" is refused and they leave the waiting line, a waiting flagged player is
skipped by an honest one, a Swiss round leaves them without a game or the bye, a match board with them gets no game.
"""

from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import select

from src.models.arena import Arena, ArenaGame
from src.models.user import User
from src.services import arena

API = "/api/v1/arenas"


def auth(token: str) -> dict:
    return {"Authorization": f"Bearer {token}"}


@pytest.fixture
async def running(db_session):
    now = datetime.now(UTC)
    item = Arena(base_time_ms=180_000, increment_ms=2_000, starts_at=now - timedelta(minutes=5),
                 ends_at=now + timedelta(minutes=40))
    db_session.add(item)
    await db_session.commit()
    return item


async def _flag(db_session, user: User) -> None:
    user.is_cheater = True
    await db_session.commit()


async def test_flagged_player_play_is_refused_and_leaves_the_line(client, db_session, running, test_user_1,
                                                                   token_user_1, token_user_2):
    for token in (token_user_1, token_user_2):
        assert client.post(f"{API}/{running.id}/join", headers=auth(token)).status_code == 200
    assert client.post(f"{API}/{running.id}/ready", headers=auth(token_user_1)).json() == {"waiting": True}
    await _flag(db_session, test_user_1)
    refused = client.post(f"{API}/{running.id}/ready", headers=auth(token_user_1))
    assert (refused.status_code, refused.json()["detail"]["code"]) == (403, "arena_fair_play")
    assert test_user_1.id not in await arena.waiting_ids(running.id)


async def test_honest_player_skips_a_player_flagged_while_waiting(client, db_session, running, test_user_1, test_user_2,
                                                                 token_user_1, token_user_2):
    for token in (token_user_1, token_user_2):
        client.post(f"{API}/{running.id}/join", headers=auth(token))
    client.post(f"{API}/{running.id}/ready", headers=auth(token_user_1))
    await _flag(db_session, test_user_1)
    # The honest player is not paired with the flagged one, who is dropped from the waiting line.
    assert client.post(f"{API}/{running.id}/ready", headers=auth(token_user_2)).json() == {"waiting": True}
    assert await arena.waiting_ids(running.id) == {test_user_2.id}
    assert await db_session.scalar(select(ArenaGame.id).where(ArenaGame.arena_id == running.id)) is None


async def test_swiss_round_leaves_out_a_flagged_player(db_session, test_user_1, test_user_2):
    third = User(username="player3", hashed_password="x", blitz_rating=1100, rapid_rating=1100)
    db_session.add(third)
    now = datetime.now(UTC)
    item = Arena(base_time_ms=600_000, increment_ms=5_000, format="swiss", rounds=2,
                 starts_at=now + timedelta(minutes=5), ends_at=now + timedelta(hours=3))
    db_session.add(item)
    await db_session.commit()
    for user in (test_user_1, test_user_2, third):
        await arena.join(db_session, item, user)
    await _flag(db_session, third)
    item.starts_at = now - timedelta(minutes=1)
    await db_session.commit()  # stored before the round task runs, as in production (task 39.150)
    await arena.advance_swiss(db_session, item)
    await db_session.commit()
    [game] = (await db_session.execute(select(ArenaGame).where(ArenaGame.arena_id == item.id))).scalars().all()
    assert {game.white_id, game.black_id} == {test_user_1.id, test_user_2.id}
    players = await arena.pairable_ids(db_session, [test_user_1.id, test_user_2.id, third.id])
    assert players == {test_user_1.id, test_user_2.id}


async def test_lonely_honest_player_ends_the_swiss(db_session, test_user_1, test_user_2):
    now = datetime.now(UTC)
    item = Arena(base_time_ms=600_000, increment_ms=5_000, format="swiss", rounds=3,
                 starts_at=now + timedelta(minutes=5), ends_at=now + timedelta(hours=3))
    db_session.add(item)
    await db_session.commit()
    for user in (test_user_1, test_user_2):
        await arena.join(db_session, item, user)
    await _flag(db_session, test_user_2)
    item.starts_at = now - timedelta(minutes=1)
    await db_session.commit()  # stored before the round task runs, as in production (task 39.150)
    await arena.advance_swiss(db_session, item)
    await db_session.commit()
    assert item.finished_at is not None
    assert await db_session.scalar(select(ArenaGame.id).where(ArenaGame.arena_id == item.id)) is None


async def test_match_board_with_a_flagged_player_gets_no_game(db_session, test_user_1, test_user_2, monkeypatch):
    from src.services import conferences

    monkeypatch.setattr(conferences, "MIN_CONFERENCE_PLAYERS", 0)
    test_user_1.country, test_user_1.blitz_rating = "UA", 1600
    test_user_2.country, test_user_2.blitz_rating = "US", 1700
    central2 = User(username="central2", hashed_password="x", country="PL", blitz_rating=1400)
    western2 = User(username="western2", hashed_password="x", country="CA", blitz_rating=1300)
    db_session.add_all([central2, western2])
    now = datetime.now(UTC)
    item = Arena(base_time_ms=300_000, increment_ms=3_000, format="match", rounds=2, conference="central",
                 opponent_conference="western", starts_at=now + timedelta(hours=2), ends_at=now + timedelta(hours=4))
    db_session.add(item)
    await db_session.commit()
    for user in (test_user_1, test_user_2, central2, western2):
        await arena.join(db_session, item, user)
    await _flag(db_session, western2)
    item.starts_at = now - timedelta(minutes=1)
    await db_session.commit()  # stored before the round task runs, as in production (task 39.150)
    await arena.advance_swiss(db_session, item)
    await db_session.commit()
    games = (await db_session.execute(select(ArenaGame).where(ArenaGame.arena_id == item.id))).scalars().all()
    assert [{g.white_id, g.black_id} for g in games] == [{test_user_1.id, test_user_2.id}]


async def test_match_with_no_board_left_to_play_ends(db_session, test_user_1, test_user_2, monkeypatch):
    from src.services import conferences

    monkeypatch.setattr(conferences, "MIN_CONFERENCE_PLAYERS", 0)
    test_user_1.country, test_user_2.country = "UA", "US"
    now = datetime.now(UTC)
    item = Arena(base_time_ms=300_000, increment_ms=3_000, format="match", rounds=2, conference="central",
                 opponent_conference="western", starts_at=now + timedelta(hours=2), ends_at=now + timedelta(hours=4))
    db_session.add(item)
    await db_session.commit()
    for user in (test_user_1, test_user_2):
        await arena.join(db_session, item, user)
    await _flag(db_session, test_user_2)
    item.starts_at = now - timedelta(minutes=1)
    await db_session.commit()  # stored before the round task runs, as in production (task 39.150)
    await arena.advance_swiss(db_session, item)
    await db_session.commit()
    # The only board has a flagged player: the match ends at once instead of an empty round nothing would advance.
    assert item.finished_at is not None
    assert await db_session.scalar(select(ArenaGame.id).where(ArenaGame.arena_id == item.id)) is None
