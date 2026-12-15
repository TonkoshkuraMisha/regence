"""
A custom Swiss's own round rules, task 47.4a: check-in before the start (round one pairs only those who confirmed),
late entry up to a round of the organiser's choice (paired from the next round), leaving - before the start the seat
is freed, after it no new pairing while the results stay - and coming back while entry is open. Over HTTP plus the
round itself (arena.advance_swiss); the rules are src/services/event_rules.py, the course src/services/events.py.
"""

from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import func, select

from src.core.config import settings
from src.core.errors import DomainError
from src.core.security import create_user_token
from src.models.arena import Arena, ArenaGame, ArenaPlayer
from src.models.event import EventAction
from src.models.user import User
from src.services import arena, event_rules
from src.services.game_state import release_live_slots, state_manager

API = "/api/v1/events"


def auth(token: str) -> dict:
    return {"Authorization": f"Bearer {token}"}


@pytest.fixture(autouse=True)
def events_on(monkeypatch):
    monkeypatch.setattr(settings, "CUSTOM_EVENTS_ENABLED", True)


@pytest.fixture
async def field(db_session) -> list[User]:
    users = [User(username=f"swiss{i}", hashed_password="x") for i in range(4)]
    db_session.add_all(users)
    await db_session.commit()
    return users


def _announce(client, token: str, **changes) -> dict:
    start = datetime.now(UTC) + timedelta(minutes=10)
    body = {"format": "swiss", "title": "Club Friday", "base_time_ms": 180_000, "increment_ms": 2_000,
            "starts_at": start.isoformat(), "max_players": 16, "rounds": 5, **changes}
    made = client.post(API, json=body, headers=auth(token))
    assert made.status_code == 201, made.text
    return made.json()


def _code(response) -> str:
    return response.json()["detail"]["code"]


async def _start(db_session, event: dict) -> Arena:
    """Move the tournament's start into the past and open round one, as the beat task does."""
    row = await db_session.get(Arena, event["arena"]["id"])
    row.starts_at = datetime.now(UTC) - timedelta(seconds=1)
    await db_session.commit()
    await arena.advance_swiss(db_session, row)
    await db_session.commit()
    await db_session.refresh(row)
    return row


async def _paired(db_session, arena_id: int, rnd: int) -> set[int]:
    games = (await db_session.execute(select(ArenaGame).where(ArenaGame.arena_id == arena_id,
                                                              ArenaGame.round == rnd))).scalars()
    return {uid for g in games for uid in (g.white_id, g.black_id)}


# --- pure rules ---------------------------------------------------------------------------------------------------

def test_the_late_entry_default_is_half_the_rounds_and_arenas_have_none():
    spec = event_rules.EventSpec(format="swiss", title="x" * 5, description="", base_time_ms=1, increment_ms=0,
                                 starts_at=datetime.now(UTC), max_players=8, rounds=7)
    assert event_rules.late_rounds(spec) == 3
    assert event_rules.late_rounds(event_rules.EventSpec(**{**spec.__dict__, "late_rounds": 0})) == 0
    assert event_rules.late_rounds(event_rules.EventSpec(**{**spec.__dict__, "format": "arena"})) == 0


def test_the_checkin_window():
    start = datetime(2026, 12, 11, 19, 0, tzinfo=UTC)
    assert not event_rules.checkin_open(start, 15, start - timedelta(minutes=16))
    assert event_rules.checkin_open(start, 15, start - timedelta(minutes=15))
    assert not event_rules.checkin_open(start, 15, start)
    assert not event_rules.checkin_open(start, 0, start - timedelta(minutes=1))


def test_the_settings_are_bounded(client, token_user_1):
    start = (datetime.now(UTC) + timedelta(minutes=10)).isoformat()
    base = {"title": "Club Friday", "base_time_ms": 180_000, "starts_at": start, "max_players": 8}
    too_long = client.post(API, json={**base, "format": "swiss", "rounds": 5, "checkin_minutes": 61},
                           headers=auth(token_user_1))
    assert (_code(too_long), too_long.json()["detail"]["params"]) == ("event_checkin_invalid", {"max": 60})
    arena_checkin = client.post(API, json={**base, "format": "arena", "minutes": 30, "checkin_minutes": 5},
                                headers=auth(token_user_1))
    assert arena_checkin.json()["detail"]["params"] == {"max": 0}
    late = client.post(API, json={**base, "format": "swiss", "rounds": 5, "late_rounds": 5}, headers=auth(token_user_1))
    assert (_code(late), late.json()["detail"]["params"]) == ("event_late_rounds_invalid", {"max": 4})


# --- the client's path and the round --------------------------------------------------------------------------------

async def test_round_one_pairs_only_those_who_checked_in(client, db_session, field, token_user_1):
    event = _announce(client, token_user_1, checkin_minutes=15)
    tokens = [create_user_token(u) for u in field]
    for token in tokens:
        assert client.post(f"{API}/{event['id']}/join", headers=auth(token)).status_code == 200
    for token in tokens[:2]:
        checked = client.post(f"{API}/{event['id']}/check-in", headers=auth(token))
        assert checked.status_code == 200 and checked.json()["me"]["checked_in"] is True
    row = await _start(db_session, event)
    assert await _paired(db_session, row.id, 1) == {field[0].id, field[1].id}
    late = client.post(f"{API}/{event['id']}/check-in", headers=auth(tokens[2]))
    assert (late.status_code, _code(late)) == (409, "event_checkin_closed")


async def test_without_checkin_everyone_who_entered_plays(client, db_session, field, token_user_1):
    event = _announce(client, token_user_1)
    for user in field:
        client.post(f"{API}/{event['id']}/join", headers=auth(create_user_token(user)))
    refused = client.post(f"{API}/{event['id']}/check-in", headers=auth(create_user_token(field[0])))
    assert _code(refused) == "event_checkin_closed"
    row = await _start(db_session, event)
    assert await _paired(db_session, row.id, 1) == {u.id for u in field}


async def test_late_entry_until_the_chosen_round(client, db_session, field, token_user_1):
    event = _announce(client, token_user_1, late_rounds=1)
    for user in field[:2]:
        client.post(f"{API}/{event['id']}/join", headers=auth(create_user_token(user)))
    row = await _start(db_session, event)
    assert row.current_round == 1
    assert client.post(f"{API}/{event['id']}/join", headers=auth(create_user_token(field[2]))).status_code == 200
    row.current_round = 2
    await db_session.commit()
    closed = client.post(f"{API}/{event['id']}/join", headers=auth(create_user_token(field[3])))
    assert (closed.status_code, _code(closed), closed.json()["detail"]["params"]) == (
        409, "event_late_entry_closed", {"round": 1})


async def test_leaving_before_the_start_frees_the_seat(client, db_session, field, token_user_1):
    event = _announce(client, token_user_1, max_players=2)
    first, second, third = (create_user_token(u) for u in field[:3])
    for token in (first, second):
        assert client.post(f"{API}/{event['id']}/join", headers=auth(token)).status_code == 200
    assert _code(client.post(f"{API}/{event['id']}/join", headers=auth(third))) == "event_full"
    left = client.post(f"{API}/{event['id']}/leave", headers=auth(second))
    assert left.status_code == 200 and left.json()["me"]["joined"] is False
    assert client.post(f"{API}/{event['id']}/join", headers=auth(third)).status_code == 200


async def test_a_player_who_left_is_not_paired_and_may_come_back(client, db_session, field, token_user_1):
    event = _announce(client, token_user_1, late_rounds=2)
    tokens = [create_user_token(u) for u in field]
    for token in tokens:
        client.post(f"{API}/{event['id']}/join", headers=auth(token))
    row = await _start(db_session, event)
    left = client.post(f"{API}/{event['id']}/leave", headers=auth(tokens[3]))
    assert left.json()["me"]["withdrawn"] is True and left.json()["players"] == 4     # the results stay
    # The arena page says so too: it shows no "Leave" button to one who has left (owner report 13.12.2026).
    page_me = client.get(f"/api/v1/arenas/{row.id}", headers=auth(tokens[3])).json()["me"]
    assert (page_me["joined"], page_me["withdrawn"]) == (True, True)
    assert client.get(f"/api/v1/arenas/{row.id}", headers=auth(tokens[0])).json()["me"]["withdrawn"] is False
    # A player tournament is left on its own page's terms, not through the arena route.
    wrong_door = client.post(f"/api/v1/arenas/{row.id}/leave", headers=auth(tokens[0]))
    assert wrong_door.status_code >= 400 and wrong_door.json()["detail"]["code"] == "event_entry_only"
    for game in (await db_session.execute(select(ArenaGame).where(ArenaGame.arena_id == row.id))).scalars():
        game.result = "1/2-1/2"
    await db_session.commit()
    await arena.advance_swiss(db_session, row)
    await db_session.commit()
    await db_session.refresh(row)
    second = await _paired(db_session, row.id, 2)
    assert row.current_round == 2 and len(second) == 2 and field[3].id not in second   # three left: a pair and a bye
    leaver = await db_session.scalar(select(ArenaPlayer).where(ArenaPlayer.arena_id == row.id,
                                                              ArenaPlayer.user_id == field[3].id))
    assert leaver.byes == 0                                                      # nor the bye
    assert client.get(f"{API}/{event['id']}", headers=auth(tokens[3])).json()["me"]["may_enter"] is True
    back = client.post(f"{API}/{event['id']}/join", headers=auth(tokens[3]))
    assert back.status_code == 200 and back.json()["me"]["withdrawn"] is False
    assert client.get(f"/api/v1/arenas/{row.id}", headers=auth(tokens[3])).json()["me"]["withdrawn"] is False


async def test_an_arena_lobby_refuses_a_player_who_left(db_session, field):
    from src.models.arena import ArenaPlayer
    now = datetime.now(UTC)
    row = Arena(base_time_ms=180_000, increment_ms=2_000, starts_at=now - timedelta(minutes=5),
                ends_at=now + timedelta(minutes=55))
    db_session.add(row)
    await db_session.flush()
    db_session.add(ArenaPlayer(arena_id=row.id, user_id=field[0].id, rating=1500, withdrawn_at=now))
    await db_session.commit()
    with pytest.raises(DomainError) as refused:
        await arena.ready(db_session, row, field[0])
    assert refused.value.code == "event_withdrawn"



async def _finish_round(db_session, row: Arena) -> None:
    for game in (await db_session.execute(select(ArenaGame).where(ArenaGame.arena_id == row.id,
                                                                  ArenaGame.result.is_(None)))).scalars():
        game.result = "1/2-1/2"
    await db_session.commit()
    await arena.advance_swiss(db_session, row)
    await db_session.commit()
    await db_session.refresh(row)


async def test_with_checkin_a_player_who_never_confirmed_gets_no_later_round_or_bye(client, db_session, field,
                                                                                  token_user_1):
    event = _announce(client, token_user_1, checkin_minutes=15)
    tokens = [create_user_token(u) for u in field]
    for token in tokens:
        client.post(f"{API}/{event['id']}/join", headers=auth(token))
    for token in tokens[:3]:
        client.post(f"{API}/{event['id']}/check-in", headers=auth(token))
    row = await _start(db_session, event)
    await _finish_round(db_session, row)
    absent = await db_session.scalar(select(ArenaPlayer).where(ArenaPlayer.arena_id == row.id,
                                                              ArenaPlayer.user_id == field[3].id))
    assert row.current_round == 2 and field[3].id not in await _paired(db_session, row.id, 2) and absent.byes == 0
    # Entering again after the start is being here: from the next round on.
    back = client.post(f"{API}/{event['id']}/join", headers=auth(tokens[3]))
    assert back.json()["me"]["checked_in"] is True


async def test_fewer_than_two_confirmed_pairs_everyone_who_entered(client, db_session, field, token_user_1):
    event = _announce(client, token_user_1, checkin_minutes=15)
    tokens = [create_user_token(u) for u in field]
    for token in tokens:
        client.post(f"{API}/{event['id']}/join", headers=auth(token))
    client.post(f"{API}/{event['id']}/check-in", headers=auth(tokens[0]))
    row = await _start(db_session, event)
    assert row.finished_at is None and await _paired(db_session, row.id, 1) == {u.id for u in field}


async def test_a_late_entrant_is_paired_from_the_next_round(client, db_session, field, token_user_1):
    event = _announce(client, token_user_1, late_rounds=1)
    for user in field[:2]:
        client.post(f"{API}/{event['id']}/join", headers=auth(create_user_token(user)))
    row = await _start(db_session, event)
    assert client.post(f"{API}/{event['id']}/join", headers=auth(create_user_token(field[2]))).status_code == 200
    await _finish_round(db_session, row)
    late = await db_session.scalar(select(ArenaPlayer).where(ArenaPlayer.arena_id == row.id,
                                                            ArenaPlayer.user_id == field[2].id))
    assert row.current_round == 2 and (field[2].id in await _paired(db_session, row.id, 2) or late.byes == 1)


async def test_the_lobby_does_not_pair_a_waiting_player_who_left(db_session, field):
    now = datetime.now(UTC)
    row = Arena(base_time_ms=180_000, increment_ms=2_000, starts_at=now - timedelta(minutes=5),
                ends_at=now + timedelta(minutes=55))
    db_session.add(row)
    await db_session.commit()
    for user in field[:2]:
        await arena.join(db_session, row, user)
    assert await arena.ready(db_session, row, field[0]) == {"waiting": True}
    gone = await db_session.scalar(select(ArenaPlayer).where(ArenaPlayer.arena_id == row.id,
                                                            ArenaPlayer.user_id == field[0].id))
    gone.withdrawn_at = now
    await db_session.commit()
    assert await arena.ready(db_session, row, field[1]) == {"waiting": True}
    assert field[0].id not in await arena.waiting_ids(row.id)


# --- task 47.4b: requested byes, no-shows in a row, the pause between rounds ---------------------------------------

def test_the_skip_rules():
    assert event_rules.check_skip(current_round=0, rounds=5, granted=0, pending=False) == 1
    assert event_rules.check_skip(current_round=2, rounds=5, granted=1, pending=False) == 3
    assert event_rules.check_skip(current_round=2, rounds=5, granted=2, pending=True) == 3     # a repeat
    for current, granted in ((5, 0), (2, 2)):
        with pytest.raises(DomainError) as refused:
            event_rules.check_skip(current_round=current, rounds=5, granted=granted, pending=False)
        assert refused.value.code == ("event_skip_closed" if current == 5 else "event_byes_used")


async def _entry(db_session, arena_id: int, user_id: int) -> ArenaPlayer:
    return await db_session.scalar(select(ArenaPlayer).where(ArenaPlayer.arena_id == arena_id,
                                                            ArenaPlayer.user_id == user_id)
                                   .execution_options(populate_existing=True))


async def test_a_requested_bye_is_half_a_point_and_no_game(client, db_session, field, token_user_1):
    event = _announce(client, token_user_1)
    tokens = [create_user_token(u) for u in field]
    for token in tokens:
        client.post(f"{API}/{event['id']}/join", headers=auth(token))
    asked = client.post(f"{API}/{event['id']}/skip", headers=auth(tokens[0]))
    assert asked.status_code == 200 and asked.json()["me"]["skip_round"] == 1
    row = await _start(db_session, event)
    sitting = await _entry(db_session, row.id, field[0].id)
    assert field[0].id not in await _paired(db_session, row.id, 1)
    assert (sitting.score, sitting.requested_byes, sitting.byes, sitting.skip_round) == (1, 1, 0, None)
    # Taken back before its round, a request costs nothing.
    client.post(f"{API}/{event['id']}/skip", headers=auth(tokens[1]))
    assert client.delete(f"{API}/{event['id']}/skip", headers=auth(tokens[1])).json()["me"]["skip_round"] is None


async def test_at_most_two_requested_byes(client, db_session, field, token_user_1):
    event = _announce(client, token_user_1)
    token = create_user_token(field[0])
    client.post(f"{API}/{event['id']}/join", headers=auth(token))
    entry = await _entry(db_session, event["arena"]["id"], field[0].id)
    entry.requested_byes = 2
    await db_session.commit()
    refused = client.post(f"{API}/{event['id']}/skip", headers=auth(token))
    assert (refused.status_code, _code(refused), refused.json()["detail"]["params"]) == (409, "event_byes_used",
                                                                                         {"max": 2})


async def test_two_no_shows_in_a_row_withdraw_a_player_of_a_custom_tournament(client, db_session, field,
                                                                              token_user_1):
    event = _announce(client, token_user_1)
    for user in field[:2]:
        client.post(f"{API}/{event['id']}/join", headers=auth(create_user_token(user)))
    row = await _start(db_session, event)
    for rnd in (1, 2):
        game = await db_session.scalar(select(ArenaGame).where(ArenaGame.arena_id == row.id, ArenaGame.round == rnd))
        absent_side = "white" if game.white_id == field[0].id else "black"
        assert await arena.on_game_aborted(db_session, game.game_id, absent_side), (rnd, game.result, game.game_id)
        await db_session.commit()
        await release_live_slots(db_session, game.game_id)       # the players are free, as after a real abort
        await db_session.commit()
        await state_manager.clear_game_state(game.game_id)
        if rnd == 1:
            assert (await _entry(db_session, row.id, field[0].id)).withdrawn_at is None
            await arena.advance_swiss(db_session, row)
            await db_session.commit()
    absent = await _entry(db_session, row.id, field[0].id)
    present = await _entry(db_session, row.id, field[1].id)
    assert (absent.missed_in_row, absent.withdrawn_at is not None) == (2, True)
    assert (present.missed_in_row, present.withdrawn_at) == (0, None)
    # 47.5e: the organiser's log tells the players why the player left the table - the site did it, not the organiser.
    for token in (token_user_1, create_user_token(field[0]), create_user_token(field[1])):
        entries = client.get(f"{API}/{event['id']}/log", headers=auth(token)).json()["entries"]
        assert entries[0] == {"kind": "withdrawn", "at": entries[0]["at"], "username": field[0].username,
                              "reason": "no_show"}
    withdrawn = (await db_session.execute(select(EventAction).where(EventAction.kind == "withdrawn"))).scalars().all()
    assert [(a.actor_id, a.target_id) for a in withdrawn] == [(None, field[0].id)]


async def test_the_pause_between_rounds(client, db_session, field, token_user_1):
    event = _announce(client, token_user_1, round_gap_s=300)
    for user in field[:2]:
        client.post(f"{API}/{event['id']}/join", headers=auth(create_user_token(user)))
    row = await _start(db_session, event)
    for game in (await db_session.execute(select(ArenaGame).where(ArenaGame.arena_id == row.id))).scalars():
        game.result = "1/2-1/2"
    await db_session.commit()
    played_at = datetime.now(UTC)
    await arena.advance_swiss(db_session, row, now=played_at)
    await db_session.commit()
    assert row.current_round == 1 and row.next_round_at is not None
    await arena.advance_swiss(db_session, row, now=played_at + timedelta(seconds=299))
    assert row.current_round == 1
    await arena.advance_swiss(db_session, row, now=played_at + timedelta(seconds=301))
    await db_session.commit()
    assert row.current_round == 2 and row.next_round_at is None


def test_an_arena_has_no_pause_between_rounds(client, token_user_1):
    start = (datetime.now(UTC) + timedelta(minutes=10)).isoformat()
    refused = client.post(API, json={"format": "arena", "title": "Club Friday", "base_time_ms": 180_000,
                                     "starts_at": start, "max_players": 8, "minutes": 30, "round_gap_s": 60},
                          headers=auth(token_user_1))
    assert (_code(refused), refused.json()["detail"]["params"]) == ("event_round_gap_invalid", {"max": 0})


async def test_a_site_swiss_keeps_its_rules_after_two_no_shows(db_session, field):
    now = datetime.now(UTC)
    row = Arena(base_time_ms=180_000, increment_ms=2_000, format="swiss", rounds=3,
                starts_at=now - timedelta(minutes=1), ends_at=now + timedelta(hours=2))
    db_session.add(row)
    await db_session.commit()
    for user in field[:2]:
        await arena.join(db_session, row, user)
    for rnd in (1, 2):
        await arena.advance_swiss(db_session, row)
        await db_session.commit()
        game = await db_session.scalar(select(ArenaGame).where(ArenaGame.arena_id == row.id, ArenaGame.round == rnd))
        await arena.on_game_aborted(db_session, game.game_id, "white" if game.white_id == field[0].id else "black")
        await release_live_slots(db_session, game.game_id)
        await db_session.commit()
        await state_manager.clear_game_state(game.game_id)
    absent = await _entry(db_session, row.id, field[0].id)
    assert (absent.missed_in_row, absent.withdrawn_at) == (2, None)
    assert await db_session.scalar(select(func.count()).select_from(EventAction)) == 0


async def test_a_withdrawn_requester_gets_no_half_point_and_the_request_lapses(client, db_session, field,
                                                                               token_user_1):
    event = _announce(client, token_user_1)
    tokens = [create_user_token(u) for u in field]
    for token in tokens:
        client.post(f"{API}/{event['id']}/join", headers=auth(token))
    row = await _start(db_session, event)
    client.post(f"{API}/{event['id']}/skip", headers=auth(tokens[0]))          # round 2
    client.post(f"{API}/{event['id']}/leave", headers=auth(tokens[0]))
    before = (await _entry(db_session, row.id, field[0].id)).score
    await _finish_round(db_session, row)
    entry = await _entry(db_session, row.id, field[0].id)
    assert row.current_round == 2 and (entry.score, entry.requested_byes) == (before, 0)
    assert client.get(f"{API}/{event['id']}", headers=auth(tokens[0])).json()["me"]["skip_round"] is None


async def test_no_pause_after_the_last_round(client, db_session, field, token_user_1):
    event = _announce(client, token_user_1, round_gap_s=300, rounds=3)
    for user in field[:2]:
        client.post(f"{API}/{event['id']}/join", headers=auth(create_user_token(user)))
    row = await _start(db_session, event)
    row.current_round = 3                       # the last round has been played
    for game in (await db_session.execute(select(ArenaGame).where(ArenaGame.arena_id == row.id))).scalars():
        game.result = "1/2-1/2"
    await db_session.commit()
    await arena.advance_swiss(db_session, row)
    assert row.finished_at is not None and row.next_round_at is None


async def test_coming_back_after_two_no_shows_starts_the_count_again(client, db_session, field, token_user_1):
    event = _announce(client, token_user_1, late_rounds=3)
    token = create_user_token(field[0])
    client.post(f"{API}/{event['id']}/join", headers=auth(token))
    entry = await _entry(db_session, event["arena"]["id"], field[0].id)
    entry.missed_in_row, entry.withdrawn_at = 2, datetime.now(UTC)
    await db_session.commit()
    assert client.post(f"{API}/{event['id']}/join", headers=auth(token)).json()["me"]["withdrawn"] is False
    entry = await _entry(db_session, event["arena"]["id"], field[0].id)
    assert entry.missed_in_row == 0
