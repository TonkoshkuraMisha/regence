"""
Forbidden pairs of a custom Swiss, task 47.3c (sections 15.2 and 15.4 of docs/owner-decisions/README.md): the organiser
keeps up to event_rules.FORBIDDEN_PAIRS_MAX pairs of entered players apart, never with their own entry; players with a
block between them (either direction) are kept apart too; both only while another complete pairing exists
(swiss_pairing criterion 0). The pure rules, the organiser's HTTP path (the list, the log without names, the refusals,
the limit) and the round itself (arena.advance_swiss). On a real PostgreSQL (tests/integration/test_event_races.py): the
race at the limit and a player leaving before the start taking their pairs (a foreign key cascade SQLite does not
enforce).
"""

from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import select

from src.core.config import settings
from src.core.errors import DomainError
from src.core.security import create_user_token
from src.models.arena import Arena, ArenaGame, ArenaPlayer
from src.models.social import Block
from src.models.user import User
from src.services import arena, event_rules

API = "/api/v1/events"


def auth(token: str) -> dict:
    return {"Authorization": f"Bearer {token}"}


@pytest.fixture(autouse=True)
def events_on(monkeypatch):
    monkeypatch.setattr(settings, "CUSTOM_EVENTS_ENABLED", True)


@pytest.fixture
async def field(db_session) -> list[User]:
    users = [User(username=f"apart{i}", hashed_password="x") for i in range(6)]
    db_session.add_all(users)
    await db_session.commit()
    return users


def _announce(client, token: str, **changes) -> dict:
    start = datetime.now(UTC) + timedelta(minutes=10)
    body = {
        "format": "swiss",
        "title": "Club Friday",
        "base_time_ms": 180_000,
        "increment_ms": 2_000,
        "starts_at": start.isoformat(),
        "max_players": 16,
        "rounds": 5,
        **changes,
    }
    made = client.post(API, json=body, headers=auth(token))
    assert made.status_code == 201, made.text
    return made.json()


def _code(response) -> str:
    return response.json()["detail"]["code"]


def _enter(client, event: dict, users: list[User]) -> None:
    for user in users:
        assert client.post(f"{API}/{event['id']}/join", headers=auth(create_user_token(user))).status_code == 200


def _entries(client, event: dict, token: str) -> dict[str, int]:
    listed = client.get(f"{API}/{event['id']}/players", headers=auth(token))
    assert listed.status_code == 200, listed.text
    return {p["username"]: p["entry"] for p in listed.json()["players"]}


def _forbid(client, event: dict, token: str, first: int, second: int):
    return client.post(f"{API}/{event['id']}/forbidden-pairs", json={"first": first, "second": second}, headers=auth(token))


def _allow(client, event: dict, token: str, first: int, second: int):
    return client.post(
        f"{API}/{event['id']}/forbidden-pairs/remove", json={"first": first, "second": second}, headers=auth(token)
    )


async def _start(db_session, event: dict) -> Arena:
    """Move the tournament's start into the past and open round one, as the beat task does."""
    row = await db_session.get(Arena, event["arena"]["id"])
    row.starts_at = datetime.now(UTC) - timedelta(seconds=1)
    await db_session.commit()
    await arena.advance_swiss(db_session, row)
    await db_session.commit()
    await db_session.refresh(row)
    return row


async def _pairs(db_session, arena_id: int, rnd: int) -> set[frozenset[int]]:
    games = (
        await db_session.execute(select(ArenaGame).where(ArenaGame.arena_id == arena_id, ArenaGame.round == rnd))
    ).scalars()
    return {frozenset((g.white_id, g.black_id)) for g in games}


# --- pure rules ---------------------------------------------------------------------------------------------------


def test_a_pair_is_stored_smaller_entry_first_and_refused_when_wrong():
    assert event_rules.check_forbidden_pair("swiss", 9, 4, organiser_entry=None) == (4, 9)
    for args, code in [
        (("arena", 1, 2, None), "event_pairs_swiss_only"),
        (("swiss", 3, 3, None), "event_pair_invalid"),
        (("swiss", 3, 7, 7), "event_pair_self"),
    ]:
        with pytest.raises(DomainError) as refused:
            event_rules.check_forbidden_pair(*args)
        assert refused.value.code == code


def test_at_most_a_few_pairs():
    event_rules.check_forbidden_count(event_rules.FORBIDDEN_PAIRS_MAX - 1)
    with pytest.raises(DomainError) as refused:
        event_rules.check_forbidden_count(event_rules.FORBIDDEN_PAIRS_MAX)
    assert (refused.value.code, refused.value.params) == ("event_pairs_limit", {"max": event_rules.FORBIDDEN_PAIRS_MAX})


def test_the_seats_to_avoid_skip_players_without_a_seat():
    seat_of = {10: 1, 20: 2, 30: 3}
    assert event_rules.seats_to_avoid([(10, 30), (20, 99), (30, 10), (20, 20)], seat_of) == {frozenset((1, 3))}


# --- the organiser's path -----------------------------------------------------------------------------------------


async def test_the_organiser_forbids_and_allows_a_pair_and_the_log_names_nobody(client, field, token_user_1):
    event = _announce(client, token_user_1)
    _enter(client, event, field[:3])
    entry = _entries(client, event, token_user_1)
    first, second = entry["apart0"], entry["apart2"]
    made = _forbid(client, event, token_user_1, second, first)
    assert made.status_code == 200, made.text
    assert made.json()["forbidden_pairs"] == [[min(first, second), max(first, second)]]
    assert made.json()["forbidden_max"] == event_rules.FORBIDDEN_PAIRS_MAX
    again = _forbid(client, event, token_user_1, first, second)  # a repeat changes nothing
    assert again.json()["forbidden_pairs"] == made.json()["forbidden_pairs"]
    allowed = _allow(client, event, token_user_1, first, second)
    assert allowed.status_code == 200 and allowed.json()["forbidden_pairs"] == []
    assert _allow(client, event, token_user_1, first, second).status_code == 200  # nothing left to allow
    log = client.get(f"{API}/{event['id']}/log", headers=auth(create_user_token(field[1]))).json()["entries"]
    assert [(e["kind"], e["username"]) for e in log[:2]] == [("pair_allowed", None), ("pair_forbidden", None)]
    assert [e["kind"] for e in log].count("pair_forbidden") == 1


async def test_only_the_organiser_and_never_with_their_own_entry(client, db_session, field, token_user_1):
    event = _announce(client, token_user_1)
    assert client.post(f"{API}/{event['id']}/join", headers=auth(token_user_1)).status_code == 200
    _enter(client, event, field[:2])
    entry = _entries(client, event, token_user_1)
    stranger = _forbid(client, event, create_user_token(field[0]), entry["apart0"], entry["apart1"])
    assert (stranger.status_code, _code(stranger)) == (403, "event_organizer_only")
    own = await _own_entry(db_session, event, entry)
    assert own is not None
    refused = _forbid(client, event, token_user_1, own, entry["apart0"])
    assert (refused.status_code, _code(refused)) == (409, "event_pair_self")
    twice = _forbid(client, event, token_user_1, entry["apart0"], entry["apart0"])
    assert (twice.status_code, _code(twice)) == (400, "event_pair_invalid")


async def _own_entry(db_session, event: dict, others: dict[str, int]) -> int | None:
    """The organiser's own entry id: the organiser's list leaves them out, the arena row holds every entry."""
    ids = (await db_session.execute(select(ArenaPlayer.id).where(ArenaPlayer.arena_id == event["arena"]["id"]))).scalars()
    return next((i for i in ids if i not in others.values()), None)


async def test_an_arena_has_no_forbidden_pairs_and_foreign_entries_are_refused(client, field, token_user_1,
                                                                                token_user_2):
    hour = _announce(client, token_user_1, format="arena", minutes=60, rounds=0)
    _enter(client, hour, field[:2])
    entry = _entries(client, hour, token_user_1)
    refused = _forbid(client, hour, token_user_1, entry["apart0"], entry["apart1"])
    assert (refused.status_code, _code(refused)) == (409, "event_pairs_swiss_only")
    swiss = _announce(client, token_user_2)                     # another organiser's Swiss: those entries are not in it
    foreign = _forbid(client, swiss, token_user_2, entry["apart0"], entry["apart1"])
    assert (foreign.status_code, _code(foreign)) == (409, "arena_not_joined")


async def test_the_limit_of_pairs(client, field, token_user_1, monkeypatch):
    monkeypatch.setattr(event_rules, "FORBIDDEN_PAIRS_MAX", 2)
    event = _announce(client, token_user_1)
    _enter(client, event, field[:4])
    e = _entries(client, event, token_user_1)
    assert _forbid(client, event, token_user_1, e["apart0"], e["apart1"]).status_code == 200
    assert _forbid(client, event, token_user_1, e["apart2"], e["apart3"]).status_code == 200
    third = _forbid(client, event, token_user_1, e["apart0"], e["apart2"])
    assert (third.status_code, _code(third), third.json()["detail"]["params"]) == (409, "event_pairs_limit", {"max": 2})


async def test_endless_forbid_and_allow_cannot_flood_the_log(client, field, token_user_1, monkeypatch):
    # Review of 47.3c: the players see the newest lines of the log; forbid-and-allow without end would push the
    # organiser's earlier actions out. The changes a tournament takes are limited; the pairs already kept stay.
    monkeypatch.setattr(event_rules, "PAIR_CHANGES_MAX", 3)
    event = _announce(client, token_user_1)
    _enter(client, event, field[:3])
    e = _entries(client, event, token_user_1)
    assert _forbid(client, event, token_user_1, e["apart0"], e["apart1"]).status_code == 200
    assert _allow(client, event, token_user_1, e["apart0"], e["apart1"]).status_code == 200
    assert _forbid(client, event, token_user_1, e["apart0"], e["apart1"]).status_code == 200
    again = _allow(client, event, token_user_1, e["apart0"], e["apart1"])
    assert (again.status_code, _code(again), again.json()["detail"]["params"]) == (429, "event_pairs_changes", {"max": 3})
    more = _forbid(client, event, token_user_1, e["apart1"], e["apart2"])
    assert (more.status_code, _code(more)) == (429, "event_pairs_changes")
    kept = client.get(f"{API}/{event['id']}/players", headers=auth(token_user_1)).json()["forbidden_pairs"]
    assert kept == [sorted((e["apart0"], e["apart1"]))]
    assert _forbid(client, event, token_user_1, e["apart0"], e["apart1"]).status_code == 200   # a repeat is no change
    log = client.get(f"{API}/{event['id']}/log", headers=auth(token_user_1)).json()["entries"]
    assert sum(entry["kind"].startswith("pair_") for entry in log) == 3


async def test_nothing_changes_in_a_cancelled_tournament(client, field, token_user_1):
    event = _announce(client, token_user_1)
    _enter(client, event, field[:2])
    e = _entries(client, event, token_user_1)
    assert client.post(f"{API}/{event['id']}/cancel", headers=auth(token_user_1)).status_code == 200
    refused = _forbid(client, event, token_user_1, e["apart0"], e["apart1"])
    assert (refused.status_code, _code(refused)) == (409, "event_cancelled")


# --- the round ----------------------------------------------------------------------------------------------------


async def test_round_one_keeps_a_forbidden_pair_apart(client, db_session, field, token_user_1):
    # Four players with the same rating, seeded in the order they entered: round one would pair 1-3 and 2-4.
    event = _announce(client, token_user_1)
    _enter(client, event, field[:4])
    e = _entries(client, event, token_user_1)
    assert _forbid(client, event, token_user_1, e["apart0"], e["apart2"]).status_code == 200
    row = await _start(db_session, event)
    pairs = await _pairs(db_session, row.id, 1)
    assert len(pairs) == 2 and frozenset((field[0].id, field[2].id)) not in pairs


async def test_round_one_without_constraints_pairs_by_the_halves(client, db_session, field, token_user_1):
    # The control of the test above: without the forbidden pair the same field pairs 1-3 and 2-4.
    event = _announce(client, token_user_1)
    _enter(client, event, field[:4])
    row = await _start(db_session, event)
    assert frozenset((field[0].id, field[2].id)) in await _pairs(db_session, row.id, 1)


async def test_players_with_a_block_between_them_are_kept_apart(client, db_session, field, token_user_1):
    event = _announce(client, token_user_1)
    _enter(client, event, field[:4])
    db_session.add(Block(blocker_id=field[2].id, blocked_id=field[0].id))  # one side blocked is enough
    await db_session.commit()
    row = await _start(db_session, event)
    pairs = await _pairs(db_session, row.id, 1)
    assert len(pairs) == 2 and frozenset((field[0].id, field[2].id)) not in pairs


async def test_a_pair_that_cannot_be_avoided_still_plays(client, db_session, field, token_user_1):
    # Two players only: "not paired, if it is possible" - it is not, so the round still has its game.
    event = _announce(client, token_user_1)
    _enter(client, event, field[:2])
    e = _entries(client, event, token_user_1)
    assert _forbid(client, event, token_user_1, e["apart0"], e["apart1"]).status_code == 200
    row = await _start(db_session, event)
    assert await _pairs(db_session, row.id, 1) == {frozenset((field[0].id, field[1].id))}


async def test_blocked_pairs_of_a_field_one_query_and_no_pair_below_two_players(db_session, test_user_1, test_user_2):
    """contact_rules.blocked_pairs (task 47.3c): both directions as stored; a field of one or none has no pair."""
    from src.services import contact_rules
    db_session.add(Block(blocker_id=test_user_2.id, blocked_id=test_user_1.id))
    await db_session.commit()
    assert await contact_rules.blocked_pairs(db_session, [test_user_1.id, test_user_2.id]) == {
        (test_user_2.id, test_user_1.id)}
    assert await contact_rules.blocked_pairs(db_session, [test_user_1.id]) == set()
    assert await contact_rules.blocked_pairs(db_session, []) == set()
