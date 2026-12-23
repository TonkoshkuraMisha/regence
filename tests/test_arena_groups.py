# --- FILE: tests/test_arena_groups.py ---
"""
Joining an arena and divisions. Owner decision (17.11.2026): no splitting of players by strength — any
registered player may join any arena, only a player flagged for unfair play is barred. Divisions (33.2) remain: they are
the capacity of one table, not a selection.
"""

from datetime import UTC, datetime, timedelta

from sqlalchemy import select

from src.core.moments import as_utc
from src.models.arena import Arena, ArenaGame, ArenaPlayer
from src.models.user import User
from src.services import arena
from src.services import arena_schedule as plan

API = "/api/v1/arenas"


def auth(token: str) -> dict:
    return {"Authorization": f"Bearer {token}"}


def blitz(now: datetime, **extra) -> Arena:
    return Arena(base_time_ms=180_000, increment_ms=2_000, starts_at=now - timedelta(minutes=5),
                 ends_at=now + timedelta(minutes=55), **extra)


async def test_any_registered_player_may_enter(client, db_session, test_user_1, test_user_2, token_user_1,
                                               token_user_2):
    """A newcomer with no games and the strongest player join the same arena — through real client requests."""
    item = blitz(datetime.now(UTC))
    db_session.add(item)
    test_user_1.blitz_rating, test_user_1.blitz_games_played = 700, 0          # just registered
    test_user_2.blitz_rating, test_user_2.blitz_games_played = 2750, 4000      # the strongest on the platform
    await db_session.commit()

    for token in (token_user_1, token_user_2):
        joined = client.post(f"{API}/{item.id}/join", headers=auth(token))
        assert joined.status_code == 200 and joined.json() == {"joined": True, "arena_id": item.id}
    table = client.get(f"{API}/{item.id}").json()
    assert {row["username"]: row["rating"] for row in table["standings"]} == {"player1": 700, "player2": 2750}
    assert "max_rating" not in table                                            # there are no more arenas with a rating cap

    # And they can meet over the board: a pair is created from those waiting.
    assert client.post(f"{API}/{item.id}/ready", headers=auth(token_user_1)).json() == {"waiting": True}
    assert "game_id" in client.post(f"{API}/{item.id}/ready", headers=auth(token_user_2)).json()


async def test_only_the_fair_play_flag_closes_the_entry(client, db_session, test_user_1, token_user_1):
    item = blitz(datetime.now(UTC))
    db_session.add(item)
    test_user_1.is_cheater = True
    await db_session.commit()
    refused = client.post(f"{API}/{item.id}/join", headers=auth(token_user_1))
    assert refused.status_code == 403 and refused.json()["detail"]["code"] == "arena_fair_play"
    test_user_1.is_cheater = False
    await db_session.commit()
    assert client.post(f"{API}/{item.id}/join", headers=auth(token_user_1)).status_code == 200
    assert client.post(f"{API}/{item.id}/join").status_code == 401             # without login — no way


def test_schedule_has_no_rating_restricted_arenas():
    now = datetime(2026, 11, 15, 10, 20, tzinfo=UTC)
    planned = plan.planned(now, timedelta(hours=6))
    assert planned and all(item.schedule_key == f"{item.conference}:{item.slot.key}" for item in planned)
    assert not hasattr(Arena, "max_rating")


async def test_overflow_opens_a_new_division(client, db_session, test_user_1, token_user_1, monkeypatch):
    monkeypatch.setattr(arena, "DIVISION_SIZE", 2)
    item = blitz(datetime.now(UTC))
    others = [User(username=f"filler{i}", hashed_password="x") for i in range(2)]
    db_session.add_all([item, *others])
    await db_session.commit()
    for user in others:
        await arena.join(db_session, item, user)
    joined = client.post(f"{API}/{item.id}/join", headers=auth(token_user_1)).json()
    second = joined["arena_id"]
    assert second != item.id
    division = await db_session.get(Arena, second)
    assert (division.parent_id, division.division) == (item.id, 2)
    assert as_utc(division.ends_at) == as_utc(item.ends_at)                # same time and rules
    # Joining again — the same place; from the first arena's page the client learns where the player is.
    assert client.post(f"{API}/{item.id}/join", headers=auth(token_user_1)).json()["arena_id"] == second
    me = client.get(f"{API}/{item.id}", headers=auth(token_user_1)).json()["me"]
    assert (me["joined"], me["division_arena_id"]) == (False, second)
    total = (await db_session.execute(select(ArenaPlayer).where(ArenaPlayer.user_id == test_user_1.id))).scalars().all()
    assert len(total) == 1


async def test_a_swiss_opens_its_next_division_sooner(db_session, monkeypatch):
    # Task 47.3 (owner, 10.12.2026): a Swiss round is paired by a matching that grows with the cube of the field, so a
    # Swiss division holds SWISS_DIVISION_SIZE (256) - "Swiss 1 and Swiss 2" rather than a slow round; arenas keep 500.
    # The size alone, without the slack of task 39.151 (its own tests below).
    monkeypatch.setattr(arena, "SWISS_DIVISION_SIZE", 2)
    monkeypatch.setattr(arena, "SWISS_DIVISION_SLACK", 0)
    now = datetime.now(UTC)
    swiss = blitz(now, format="swiss", rounds=5)
    timed = blitz(now)
    players = [User(username=f"div{i}", hashed_password="x") for i in range(3)]
    db_session.add_all([swiss, timed, *players])
    await db_session.commit()
    placed = [(await arena.join(db_session, swiss, user)).arena_id for user in players]
    assert placed[:2] == [swiss.id, swiss.id] and placed[2] != swiss.id
    assert {(await arena.join(db_session, timed, user)).arena_id for user in players} == {timed.id}


async def test_a_late_entrant_never_lands_in_a_finished_swiss_division(client, db_session, token_user_1, monkeypatch):
    # Task 39.145: a Swiss round finishes a division left with fewer than two players (_open_round); a late entrant
    # used to land in it - the first division with room - and never got a game. They go past it now. Without the slack
    # of task 39.151, which would seat the third player in the first division and leave no lonely one to finish.
    monkeypatch.setattr(arena, "SWISS_DIVISION_SIZE", 2)
    monkeypatch.setattr(arena, "SWISS_DIVISION_SLACK", 0)
    now = datetime.now(UTC)
    swiss = blitz(now, format="swiss", rounds=5)
    players = [User(username=f"late{i}", hashed_password="x") for i in range(3)]
    db_session.add_all([swiss, *players])
    await db_session.commit()
    placed = [(await arena.join(db_session, swiss, user)).arena_id for user in players]
    assert placed[:2] == [swiss.id, swiss.id] and placed[2] != swiss.id
    lonely = await db_session.get(Arena, placed[2])
    assert await arena._open_round(db_session, lonely, now) is None and lonely.finished_at is not None
    await db_session.commit()

    joined = client.post(f"{API}/{swiss.id}/join", headers=auth(token_user_1))
    assert joined.status_code == 200 and joined.json()["arena_id"] not in (swiss.id, lonely.id)
    division = await db_session.get(Arena, joined.json()["arena_id"])
    assert (division.parent_id, division.division, division.finished_at) == (swiss.id, 3, None)


def swiss_soon(now: datetime) -> Arena:
    return Arena(base_time_ms=180_000, increment_ms=2_000, format="swiss", rounds=3,
                 starts_at=now + timedelta(minutes=10), ends_at=now + timedelta(hours=2))


async def _seats(db_session) -> dict[int, int]:
    return dict((await db_session.execute(select(ArenaPlayer.user_id, ArenaPlayer.arena_id))).tuples().all())


async def test_a_full_swiss_never_opens_a_division_of_one(client, db_session, token_user_1, test_user_1, monkeypatch):
    # Task 39.151: a division of one player ends at its first round without a game (_open_round). A full Swiss division
    # takes SWISS_DIVISION_SLACK more first; past the slack, before the start, the new division takes the latest entrants
    # of the full one with the next entrant - so at the start every division pairs and nobody is left without a game.
    from src.core.security import create_user_token

    monkeypatch.setattr(arena, "SWISS_DIVISION_SIZE", 2)
    monkeypatch.setattr(arena, "SWISS_DIVISION_SLACK", 1)
    now = datetime.now(UTC)
    swiss = swiss_soon(now)
    players = [User(username=f"slack{i}", hashed_password="x") for i in range(3)]
    db_session.add_all([swiss, *players])
    await db_session.commit()
    assert [(await arena.join(db_session, swiss, user)).arena_id for user in players] == [swiss.id] * 3

    joined = client.post(f"{API}/{swiss.id}/join", headers=auth(token_user_1))   # the fourth, past the slack
    second = joined.json()["arena_id"]
    assert joined.status_code == 200 and second != swiss.id
    seats = await _seats(db_session)
    assert [seats[p.id] for p in players] + [seats[test_user_1.id]] == [swiss.id, swiss.id, second, second]
    # The player who moved on finds their division from the page of the one they joined (task 33.2).
    page = client.get(f"{API}/{swiss.id}", headers=auth(create_user_token(players[2]))).json()
    assert (page["me"]["joined"], page["me"]["division_arena_id"]) == (False, second)

    # The start: each division's page opens its round one, and every division pairs.
    monkeypatch.setattr(arena, "_now", lambda: now + timedelta(minutes=11))
    for division_id in (swiss.id, second):
        assert client.get(f"{API}/{division_id}").json()["current_round"] == 1
        paired = (await db_session.execute(select(ArenaGame).where(ArenaGame.arena_id == division_id))).scalars().all()
        assert len(paired) == 1
        assert (await db_session.get(Arena, division_id)).finished_at is None


async def test_before_the_start_swiss_divisions_fill_in_the_order_of_entry(db_session, monkeypatch):
    # Task 39.151: before the start only the last division takes the overflow, and it moves on as one block, so the
    # divisions hold the entrants in their order of entry, SWISS_DIVISION_SIZE each - the earlier ones keep their slack
    # for late entrants after the start. The old code placed them so too: this test guards the new rule's order (the
    # slack anywhere, or the earliest entries moving, fails it).
    monkeypatch.setattr(arena, "SWISS_DIVISION_SIZE", 2)
    monkeypatch.setattr(arena, "SWISS_DIVISION_SLACK", 1)
    now = datetime.now(UTC)
    swiss = swiss_soon(now)
    players = [User(username=f"order{i}", hashed_password="x") for i in range(6)]
    db_session.add_all([swiss, *players])
    await db_session.commit()
    for user in players:
        await arena.join(db_session, swiss, user)
    seats = await _seats(db_session)
    numbers = {a.id: a.division for a in await arena.divisions(db_session, swiss)}
    assert [numbers[seats[p.id]] for p in players] == [1, 1, 2, 2, 3, 3]


async def test_a_late_swiss_entrant_takes_a_running_division_s_slack(client, db_session, token_user_1, test_user_1,
                                                                     monkeypatch):
    # Task 39.151: after the start a late entrant used to open a division of their own past a full one, and it ended at
    # once (its round: fewer than two players). They take a running division's slack now. Past every slack a round has
    # started, so nobody moves: the next one opens a division as before.
    monkeypatch.setattr(arena, "SWISS_DIVISION_SIZE", 2)
    monkeypatch.setattr(arena, "SWISS_DIVISION_SLACK", 1)
    now = datetime.now(UTC)
    swiss = blitz(now, format="swiss", rounds=5)
    players = [User(username=f"run{i}", hashed_password="x") for i in range(3)]
    db_session.add_all([swiss, *players])
    await db_session.commit()
    for user in players[:2]:
        await arena.join(db_session, swiss, user)
    assert client.get(f"{API}/{swiss.id}").json()["current_round"] == 1

    joined = client.post(f"{API}/{swiss.id}/join", headers=auth(token_user_1))
    assert joined.status_code == 200 and joined.json()["arena_id"] == swiss.id
    late = await arena.join(db_session, swiss, players[2])
    seats = await _seats(db_session)
    assert late.arena_id != swiss.id and [seats[p.id] for p in players[:2]] + [seats[test_user_1.id]] == [swiss.id] * 3


async def test_no_entry_after_last_start(client, db_session, token_user_1):
    now = datetime.now(UTC)
    late = Arena(base_time_ms=180_000, increment_ms=2_000, starts_at=now - timedelta(minutes=55),
                 ends_at=now + timedelta(minutes=5))
    db_session.add(late)
    await db_session.commit()
    refused = client.post(f"{API}/{late.id}/join", headers=auth(token_user_1))
    assert refused.status_code == 409 and refused.json()["detail"]["code"] == "arena_pairing_closed"
