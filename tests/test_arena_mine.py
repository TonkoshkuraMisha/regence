"""
The running arena a player is in (task 48.24, step 3; owner decision 16.12.2026): GET /arenas/mine names it so the client
warns that another game pauses it. Through the client's real request: nobody's arena, a joined running arena, a left one,
a guest; and with the time as an input (service.running_entry): before the start, after the last start, a Swiss past its
announced end until its last round is recorded.
"""

from datetime import UTC, datetime, timedelta

from src.models.arena import Arena
from src.services import arena

API = "/api/v1/arenas"


def auth(token: str) -> dict:
    return {"Authorization": f"Bearer {token}"}


def blitz(starts_in: timedelta, **extra) -> Arena:
    now = datetime.now(UTC)
    return Arena(base_time_ms=180_000, increment_ms=2_000, starts_at=now + starts_in,
                 ends_at=now + starts_in + timedelta(hours=1), **extra)


async def test_a_joined_running_arena_is_named_and_leaving_it_clears_it(client, db_session, token_user_1):
    item = blitz(-timedelta(minutes=5))
    db_session.add(item)
    await db_session.commit()
    assert client.get(f"{API}/mine", headers=auth(token_user_1)).json() == {"arena": None}

    client.post(f"{API}/{item.id}/join", headers=auth(token_user_1))
    named = client.get(f"{API}/mine", headers=auth(token_user_1)).json()["arena"]
    assert (named["id"], named["status"]) == (item.id, "running")

    client.post(f"{API}/{item.id}/leave", headers=auth(token_user_1))
    assert client.get(f"{API}/mine", headers=auth(token_user_1)).json() == {"arena": None}


def test_a_guest_has_no_arena_of_their_own(client):
    assert client.get(f"{API}/mine").status_code == 401


async def test_only_while_the_pairing_runs(client, db_session, test_user_1, token_user_1):
    item = blitz(timedelta(minutes=10))
    db_session.add(item)
    await db_session.commit()
    client.post(f"{API}/{item.id}/join", headers=auth(token_user_1))
    start = item.starts_at.replace(tzinfo=UTC) if item.starts_at.tzinfo is None else item.starts_at

    assert await arena.running_entry(db_session, test_user_1.id, start - timedelta(seconds=1)) is None
    assert (await arena.running_entry(db_session, test_user_1.id, start + timedelta(minutes=1))).id == item.id
    after_last_start = arena.last_start(item) + timedelta(seconds=1)
    assert await arena.running_entry(db_session, test_user_1.id, after_last_start) is None


async def test_a_swiss_runs_past_its_announced_end_until_its_last_round(client, db_session, test_user_1, token_user_1):
    item = blitz(timedelta(minutes=10), format="swiss", rounds=5)
    db_session.add(item)
    await db_session.commit()
    client.post(f"{API}/{item.id}/join", headers=auth(token_user_1))
    late = item.ends_at + timedelta(hours=2)

    assert (await arena.running_entry(db_session, test_user_1.id, late)).id == item.id
    item.finished_at = late
    await db_session.commit()
    assert await arena.running_entry(db_session, test_user_1.id, late + timedelta(seconds=1)) is None
