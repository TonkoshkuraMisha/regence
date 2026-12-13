"""
Leaving an arena (owner report 13.12.2026: a player can always get out of a tournament). Through the client's real
requests: before the start the entry is gone with its reminder; after it the results stay, the lobby refuses a new game
and joining again brings the player back; a player in a numbered division leaves from the root arena's page; a player
tournament is left from its own page; a conference match board and a finished arena cannot be left.
"""

from datetime import UTC, datetime, timedelta

from sqlalchemy import select

from src.models.arena import Arena, ArenaPlayer, ArenaReminder
from src.models.user import User
from src.services import arena

API = "/api/v1/arenas"


def auth(token: str) -> dict:
    return {"Authorization": f"Bearer {token}"}


def blitz(starts_in: timedelta, **extra) -> Arena:
    now = datetime.now(UTC)
    return Arena(base_time_ms=180_000, increment_ms=2_000, starts_at=now + starts_in,
                 ends_at=now + starts_in + timedelta(hours=1), **extra)


async def test_leaving_before_the_start_frees_the_seat_and_the_reminder(client, db_session, test_user_1, token_user_1):
    item = blitz(timedelta(minutes=30))
    db_session.add(item)
    await db_session.commit()
    assert client.post(f"{API}/{item.id}/join", headers=auth(token_user_1)).status_code == 200
    assert client.post(f"{API}/{item.id}/remind", headers=auth(token_user_1)).status_code == 200

    left = client.post(f"{API}/{item.id}/leave", headers=auth(token_user_1))

    assert left.status_code == 200 and left.json() == {"left": True}
    me = client.get(f"{API}/{item.id}", headers=auth(token_user_1)).json()["me"]
    assert (me["joined"], me["withdrawn"], me["reminder"]) == (False, False, False)
    assert await db_session.scalar(select(ArenaReminder.id).where(ArenaReminder.user_id == test_user_1.id)) is None


async def test_leaving_after_the_start_keeps_the_results_and_joining_again_comes_back(client, db_session, test_user_1,
                                                                                       token_user_1):
    item = blitz(-timedelta(minutes=5))
    db_session.add(item)
    await db_session.commit()
    client.post(f"{API}/{item.id}/join", headers=auth(token_user_1))

    assert client.post(f"{API}/{item.id}/leave", headers=auth(token_user_1)).status_code == 200

    me = client.get(f"{API}/{item.id}", headers=auth(token_user_1)).json()["me"]
    assert (me["joined"], me["withdrawn"]) == (True, True)                     # the table keeps the player's games
    refused = client.post(f"{API}/{item.id}/ready", headers=auth(token_user_1))
    assert refused.status_code >= 400 and refused.json()["detail"]["code"] == "event_withdrawn"
    entry = await db_session.scalar(select(ArenaPlayer).where(ArenaPlayer.user_id == test_user_1.id))
    entry.missed_in_row = 1
    await db_session.commit()

    back = client.post(f"{API}/{item.id}/join", headers=auth(token_user_1))

    assert back.status_code == 200
    me = client.get(f"{API}/{item.id}", headers=auth(token_user_1)).json()["me"]
    assert (me["joined"], me["withdrawn"]) == (True, False)
    await db_session.refresh(entry)
    assert entry.missed_in_row == 0
    assert client.post(f"{API}/{item.id}/ready", headers=auth(token_user_1)).json() == {"waiting": True}


async def test_a_player_in_a_numbered_division_leaves_from_the_root_page(client, db_session, test_user_1, token_user_1,
                                                                          monkeypatch):
    monkeypatch.setattr(arena, "DIVISION_SIZE", 1)
    item = blitz(timedelta(minutes=30))
    filler = User(username="filler0", hashed_password="x")
    db_session.add_all([item, filler])
    await db_session.commit()
    await arena.join(db_session, item, filler)
    second = client.post(f"{API}/{item.id}/join", headers=auth(token_user_1)).json()["arena_id"]
    assert second != item.id

    assert client.post(f"{API}/{item.id}/leave", headers=auth(token_user_1)).status_code == 200

    assert await db_session.scalar(select(ArenaPlayer.id).where(ArenaPlayer.user_id == test_user_1.id)) is None
    assert await db_session.scalar(select(ArenaPlayer.id).where(ArenaPlayer.user_id == filler.id)) is not None


async def test_a_reminder_set_from_a_division_page_goes_with_the_leave(client, db_session, test_user_1, token_user_1,
                                                                        monkeypatch):
    monkeypatch.setattr(arena, "DIVISION_SIZE", 1)
    item = blitz(timedelta(minutes=30))
    filler = User(username="filler1", hashed_password="x")
    db_session.add_all([item, filler])
    await db_session.commit()
    await arena.join(db_session, item, filler)
    second = client.post(f"{API}/{item.id}/join", headers=auth(token_user_1)).json()["arena_id"]
    assert client.post(f"{API}/{second}/remind", headers=auth(token_user_1)).status_code == 200

    assert client.post(f"{API}/{second}/leave", headers=auth(token_user_1)).status_code == 200

    assert await db_session.scalar(select(ArenaReminder.id).where(ArenaReminder.user_id == test_user_1.id)) is None


async def test_refusals(client, db_session, test_user_1, token_user_1):
    finished = blitz(-timedelta(hours=2))
    match = blitz(timedelta(minutes=30), format="match")
    nobody = blitz(timedelta(minutes=30))
    db_session.add_all([finished, match, nobody])
    await db_session.commit()
    db_session.add(ArenaPlayer(arena_id=match.id, user_id=test_user_1.id, rating=1500))   # a board of a team
    await db_session.commit()

    def code(arena_id: int) -> str:
        answer = client.post(f"{API}/{arena_id}/leave", headers=auth(token_user_1))
        assert answer.status_code >= 400
        return answer.json()["detail"]["code"]

    assert code(finished.id) == "arena_finished"
    assert code(match.id) == "arena_match_no_leave"
    assert code(nobody.id) == "arena_not_joined"
    assert client.post(f"{API}/{nobody.id}/leave").status_code == 401
