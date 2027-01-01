# --- FILE: tests/test_arena.py ---
"""Arenas (task 17.2): schedule, joining, pairing from those waiting, points and "fire", game result via normal finish."""

from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import func, select

from src.models.arena import Arena, ArenaGame
from src.services import arena
from src.services.game_state import state_manager
from tests.state_setup import set_state_fields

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


def test_points_and_fire():
    assert [arena.points(s, 0) for s in (1.0, 0.5, 0.0)] == [2, 1, 0]
    assert [arena.points(s, arena.FIRE_AFTER) for s in (1.0, 0.5, 0.0)] == [4, 2, 0]


async def test_schedule_is_created_once(db_session):
    now = datetime(2026, 11, 15, 10, 20, tzinfo=UTC)
    await arena.ensure_schedule(db_session, now)
    first = await db_session.scalar(select(func.count()).select_from(Arena))
    await arena.ensure_schedule(db_session, now)
    assert await db_session.scalar(select(func.count()).select_from(Arena)) == first > 0
    query = select(Arena).where(Arena.schedule_key == "central:blitz-3+0").order_by(Arena.starts_at)
    blitz = (await db_session.execute(query)).scalars().all()
    assert arena.status(blitz[0], now) == "running"           # started at 12:00 Kyiv time (10:00 UTC), runs for an hour
    assert all((b.base_time_ms, b.increment_ms) == (180_000, 0) for b in blitz)


async def test_pairing_and_scores(client, db_session, running, test_user_1, test_user_2, token_user_1, token_user_2):
    assert client.post(f"{API}/{running.id}/ready", headers=auth(token_user_1)).json()["detail"]["code"] == "arena_not_joined"
    for token in (token_user_1, token_user_2):
        assert client.post(f"{API}/{running.id}/join", headers=auth(token)).status_code == 200
    assert client.post(f"{API}/{running.id}/ready", headers=auth(token_user_1)).json() == {"waiting": True}
    view = client.get(f"{API}/{running.id}", headers=auth(token_user_1)).json()
    assert view["me"] == {"username": test_user_1.username, "joined": True, "withdrawn": False, "waiting": True,
                          "current_game_id": None, "versus": None, "division_arena_id": None, "reminder": False,
                          "podium_place": None}

    started = client.post(f"{API}/{running.id}/ready", headers=auth(token_user_2)).json()
    game_id = started["game_id"]
    assert client.get(f"{API}/{running.id}", headers=auth(token_user_1)).json()["me"]["current_game_id"] == game_id
    # The first player's page still repeats "Play": they are already in a game — they get it, not a new wait
    # (otherwise the third player would be paired with the busy opponent).
    assert client.post(f"{API}/{running.id}/ready", headers=auth(token_user_1)).json() == {"game_id": game_id}
    assert await arena.waiting_ids(running.id) == set()
    record = (await db_session.execute(select(ArenaGame).where(ArenaGame.game_id == game_id))).scalar_one()

    # A normal game finish counts it in the arena - a game of at least MIN_DECISIVE_PLIES half-moves (a shorter decisive
    # one brings no points, P2-14; tests/test_arena_fair_end.py).
    opening = ["e2e4", "e7e5", "g1f3", "b8c6", "f1c4", "g8f6", "d2d3", "f8c5", "b1c3", "d7d6"]
    await set_state_fields(game_id, {"moves_uci": " ".join(opening)})
    await state_manager.finish_game(db_session, game_id, "1-0", termination="resignation")
    await db_session.refresh(record)
    assert (record.result, record.white_points, record.black_points) == ("1-0", 2, 0)
    table = client.get(f"{API}/{running.id}").json()["standings"]
    winner = "player1" if record.white_id == test_user_1.id else "player2"
    assert table[0]["username"] == winner and table[0]["score"] == 2 and table[1]["score"] == 0
    # Beside the board, each player sees the score against this opponent in the arena (owner request 19.12.2026).
    won = record.white_id == test_user_1.id
    versus = client.get(f"{API}/{running.id}", headers=auth(token_user_1)).json()["me"]["versus"]
    assert versus == {"username": "player2", "mine": 1.0 if won else 0.0, "theirs": 0.0 if won else 1.0}


async def test_a_long_draw_counts_its_half_moves_from_the_game_not_the_telemetry(client, db_session, running,
                                                                                 token_user_1, token_user_2):
    """
    Task 39.12: after a Redis loss the telemetry holds only the moves since the recovery; the arena counts the
    half-moves of the authoritative line (moves_uci), so an agreed draw on move 30 is not an "early" one with no points.
    """
    for token in (token_user_1, token_user_2):
        client.post(f"{API}/{running.id}/join", headers=auth(token))
    client.post(f"{API}/{running.id}/ready", headers=auth(token_user_1))
    game_id = client.post(f"{API}/{running.id}/ready", headers=auth(token_user_2)).json()["game_id"]
    shuffle = ["g1f3", "g8f6", "f3g1", "f6g8"] * 15  # 60 half-moves, legal from the start
    await set_state_fields(game_id, {"moves_uci": " ".join(shuffle)})
    assert (await state_manager.read_finished_game(game_id))[1] == []  # no telemetry survived

    await state_manager.finish_game(db_session, game_id, "1/2-1/2", termination="draw_agreement")
    record = (await db_session.execute(select(ArenaGame).where(ArenaGame.game_id == game_id))).scalar_one()
    await db_session.refresh(record)
    assert (record.plies, record.white_points, record.black_points) == (60, 1, 1)


async def test_fire_doubles_after_two_wins(db_session, running, test_user_1, test_user_2):
    for user in (test_user_1, test_user_2):
        await arena.join(db_session, running, user)
    from src.models.game import Game, GameStatus
    for _ in range(3):
        game = Game(white_player_id=test_user_1.id, black_player_id=test_user_2.id, status=GameStatus.COMPLETED, result="1-0")
        db_session.add(game)
        await db_session.flush()
        db_session.add(ArenaGame(arena_id=running.id, game_id=game.id, white_id=test_user_1.id, black_id=test_user_2.id))
        await db_session.flush()
        await arena.on_game_finished(db_session, game.id, "1-0")
    await db_session.commit()
    table, _ = await arena.results(db_session, running.id, with_summary=False)
    assert (table[0]["score"], table[0]["wins"], table[0]["fire"]) == (2 + 2 + 4, 3, True)
    assert await arena.on_game_finished(db_session, 999_999, "1-0") is False


async def test_the_table_says_whose_rating_is_provisional(db_session, running, test_user_1, test_user_2):
    # Task 46.6: in the arena's category (3+2 is blitz); a house bot is never marked.
    test_user_1.blitz_games_played = 30
    for user in (test_user_1, test_user_2):
        await arena.join(db_session, running, user)
    await db_session.commit()
    table, _ = await arena.results(db_session, running.id, with_summary=False)
    assert {row["username"]: row["provisional"] for row in table} == {test_user_1.username: False,
                                                                      test_user_2.username: True}
    test_user_2.is_bot = True
    await db_session.commit()
    assert await arena.provisional_ids(db_session, running.id, [test_user_1.id, test_user_2.id]) == set()


async def test_finished_arena_rejects_join_and_play(client, db_session, token_user_1):
    now = datetime.now(UTC)
    over = Arena(base_time_ms=60_000, increment_ms=0, starts_at=now - timedelta(hours=2), ends_at=now - timedelta(hours=1))
    soon = Arena(base_time_ms=60_000, increment_ms=0, starts_at=now + timedelta(hours=1), ends_at=now + timedelta(hours=2))
    db_session.add_all([over, soon])
    await db_session.commit()
    assert client.post(f"{API}/{over.id}/join", headers=auth(token_user_1)).json()["detail"]["code"] == "arena_finished"
    assert client.post(f"{API}/{soon.id}/join", headers=auth(token_user_1)).status_code == 200
    assert client.post(f"{API}/{soon.id}/ready", headers=auth(token_user_1)).json()["detail"]["code"] == "arena_not_running"
    assert client.get(f"{API}/424242").status_code == 404


def test_list_and_current(client):
    arenas = client.get(API).json()["arenas"]
    assert arenas and {a["status"] for a in arenas} <= {"running", "closing", "scheduled", "finished"}
    current = client.get(f"{API}/current").json()["arena"]
    assert current is not None and current["status"] in ("running", "closing", "scheduled")


async def test_arena_never_pairs_two_players_one_of_whom_blocked_the_other(client, db_session, running, test_user_1,
                                                                           test_user_2, token_user_1, token_user_2):
    """
    Task 42.7 (external review of 07.12): arena.ready paired whoever was waiting, so a player who had blocked another met
    them on the board (accepting a challenge checks the block). A block is not a ban from the arena - both keep playing,
    each with somebody else.
    """
    from src.models.social import Block

    db_session.add(Block(blocker_id=test_user_1.id, blocked_id=test_user_2.id))
    await db_session.commit()
    for token in (token_user_1, token_user_2):
        assert client.post(f"{API}/{running.id}/join", headers=auth(token)).status_code == 200
    assert client.post(f"{API}/{running.id}/ready", headers=auth(token_user_1)).json() == {"waiting": True}
    assert client.post(f"{API}/{running.id}/ready", headers=auth(token_user_2)).json() == {"waiting": True}
    assert await arena.waiting_ids(running.id) == {test_user_1.id, test_user_2.id}


@pytest.mark.parametrize(("code", "opponent_waits"), [("players_busy", True), ("opponent_in_game", False)])
async def test_a_pair_that_cannot_start_keeps_the_players_waiting(client, db_session, running, test_user_1, test_user_2,
                                                                  token_user_1, token_user_2, monkeypatch, code,
                                                                  opponent_waits):
    """
    Task 42.7: both players left the waiting list before the game started, so a refusal (a reservation clash, the
    opponent already in another game) dropped the opponent from it and stopped the presser's search with an error. Now the
    presser gets "waiting" (their page repeats "Play", which puts them back on the list - task 42.23 found that putting
    them back on the server left a player both playing and waiting), and the opponent is back on the list unless busy.
    """
    from src.services.matchmaker import MatchmakingError, matchmaker

    for token in (token_user_1, token_user_2):
        assert client.post(f"{API}/{running.id}/join", headers=auth(token)).status_code == 200
    assert client.post(f"{API}/{running.id}/ready", headers=auth(token_user_1)).json() == {"waiting": True}

    async def refused(*args, **kwargs):
        raise MatchmakingError(code)

    monkeypatch.setattr(matchmaker, "start_pvp_game", refused)
    assert client.post(f"{API}/{running.id}/ready", headers=auth(token_user_2)).json() == {"waiting": True}
    assert await arena.waiting_ids(running.id) == ({test_user_1.id} if opponent_waits else set())


async def test_the_arena_game_row_exists_before_the_game_goes_live(client, db_session, running, test_user_1,
                                                                    token_user_1, token_user_2, monkeypatch):
    """
    Task 42.6 (external review of 07.12): the game was committed, made live in Redis and announced (match_found) before
    its ArenaGame row was written in a second transaction. In that window berserk answered berserk_unavailable and an
    abort passed (is_arena_game reads the row); had the second commit failed, the game would have been played for no
    points. Now the row is in the game's own commit: it is there when the Redis state is made.
    """
    from src.services import game_state
    from src.services.matchmaker import matchmaker

    seen: list[bool] = []
    real_launch = matchmaker._launch

    async def launch(created, *args, **kwargs):
        async with game_state.AsyncSessionLocal() as other:   # another session: sees only what is committed
            seen.append(await arena.is_arena_game(other, int(created["game_id"])))
        return await real_launch(created, *args, **kwargs)

    monkeypatch.setattr(matchmaker, "_launch", launch)
    for token in (token_user_1, token_user_2):
        assert client.post(f"{API}/{running.id}/join", headers=auth(token)).status_code == 200
    assert client.post(f"{API}/{running.id}/ready", headers=auth(token_user_1)).json() == {"waiting": True}
    assert "game_id" in client.post(f"{API}/{running.id}/ready", headers=auth(token_user_2)).json()
    assert seen == [True]


async def test_a_real_live_slot_clash_keeps_both_waiting_without_an_error(client, db_session, running, test_user_1,
                                                                          test_user_2, token_user_1, token_user_2):
    """
    Review of 42.7: players_busy from the live-slot key comes after a session rollback, which expires every loaded row;
    reading arena.id or user.id after it in async code raised MissingGreenlet - a 500 instead of "waiting". A real clash:
    the opponent still holds a live slot of a game in progress that Redis no longer knows.
    """
    from src.models.active_game import ActiveGamePlayer
    from src.models.game import Game, GameStatus

    for token in (token_user_1, token_user_2):
        assert client.post(f"{API}/{running.id}/join", headers=auth(token)).status_code == 200
    stale = Game(white_player_id=test_user_1.id, black_player_id=test_user_2.id, status=GameStatus.IN_PROGRESS,
                 base_time_ms=180_000, increment_ms=0)
    db_session.add(stale)
    await db_session.commit()
    db_session.add(ActiveGamePlayer(user_id=test_user_1.id, game_id=stale.id))
    await db_session.commit()
    assert client.post(f"{API}/{running.id}/ready", headers=auth(token_user_1)).json() == {"waiting": True}
    response = client.post(f"{API}/{running.id}/ready", headers=auth(token_user_2))
    assert response.status_code == 200 and response.json() == {"waiting": True}
    assert await arena.waiting_ids(running.id) == {test_user_1.id}   # the presser's page puts them back on its next repeat


async def test_a_page_that_stopped_asking_is_not_given_a_game(client, db_session, running, test_user_1, test_user_2,
                                                              token_user_1, token_user_2):
    """
    Task 41.38: the waiting mark lives WAIT_TTL_S, but a player whose page has not repeated "Play" for PAGE_PRESENT_S
    (closed, frozen) is no longer paired - they would lose the game by the first-move abort and the other would wait in
    vain. Once their page asks again, the pair forms.
    """
    from src.db import redis as redis_module

    for token in (token_user_1, token_user_2):
        assert client.post(f"{API}/{running.id}/join", headers=auth(token)).status_code == 200
    assert client.post(f"{API}/{running.id}/ready", headers=auth(token_user_2)).json() == {"waiting": True}
    gone = datetime.now(UTC).timestamp() - arena.PAGE_PRESENT_S - 5
    await redis_module.redis_client.hset(f"arena:{running.id}:waiting", mapping={str(test_user_2.id): str(gone)})
    assert test_user_2.id in await arena.waiting_ids(running.id)        # still on the line (the mark has not expired)
    assert client.post(f"{API}/{running.id}/ready", headers=auth(token_user_1)).json() == {"waiting": True}
    paired = client.post(f"{API}/{running.id}/ready", headers=auth(token_user_2)).json()   # the page is back
    assert "game_id" in paired


async def test_leaving_the_page_leaves_the_line(client, db_session, running, test_user_2, token_user_2):
    assert client.post(f"{API}/{running.id}/join", headers=auth(token_user_2)).status_code == 200
    client.post(f"{API}/{running.id}/ready", headers=auth(token_user_2))
    assert client.post(f"{API}/{running.id}/leave-waiting", headers=auth(token_user_2)).status_code == 200
    assert await arena.waiting_ids(running.id) == set()


async def test_stopping_to_wait_in_an_arena_one_never_joined_writes_nothing(client, running, test_user_2,
                                                                            token_user_2):
    """Review of 39.207 (task 39.217): the route wrote a cancel mark for any user and any arena id. Only a player of the
    arena leaves one."""
    from src.db import redis as redis_module

    assert client.post(f"{API}/{running.id}/leave-waiting", headers=auth(token_user_2)).json() == {"waiting": False}
    assert not await redis_module.redis_client.exists(arena._wait_cancel_key(running.id, test_user_2.id))
    assert client.post(f"{API}/{running.id}/join", headers=auth(token_user_2)).status_code == 200
    client.post(f"{API}/{running.id}/leave-waiting", headers=auth(token_user_2))
    assert await redis_module.redis_client.exists(arena._wait_cancel_key(running.id, test_user_2.id))


async def _entrants(db_session, item: Arena, *ratings: int) -> list:
    """Players with these blitz ratings, joined to the arena."""
    from src.models.user import User

    users = [User(username=f"entrant{i}", hashed_password="fakehash", bullet_rating=r, blitz_rating=r, rapid_rating=r,
                  classical_rating=r) for i, r in enumerate(ratings)]
    db_session.add_all(users)
    await db_session.commit()
    for user in users:
        await arena.join(db_session, item, user)
    return users


async def _waiting(item: Arena, *users) -> None:
    """Puts these players on the arena's line as if their page had just pressed "Play"."""
    for user in users:
        await arena._mark_waiting(item.id, user.id, str(datetime.now(UTC).timestamp()))


async def test_an_opponent_closing_the_account_during_the_start_is_skipped_not_put_back(
        client, db_session, running, test_user_1, token_user_1, monkeypatch):
    """Opus review of 39.214: the start now refuses a closing account with player_not_found - the presser got an error,
    and the closing opponent went back on the line. The presser waits for the next one; the opponent stays off."""
    from src.services.matchmaker import matchmaker

    assert client.post(f"{API}/{running.id}/join", headers=auth(token_user_1)).status_code == 200
    (closing,) = await _entrants(db_session, running, 1200)
    await _waiting(running, closing)
    real_open, real_all_open = matchmaker._account_open, matchmaker._accounts_open

    async def closed_meanwhile(session, user_id):
        return False if int(user_id) == closing.id else await real_open(session, user_id)

    async def all_open_but_the_closing(session, user_ids):
        # The start reads both accounts in one query (task 40.7).
        ids = {int(uid) for uid in user_ids}
        return closing.id not in ids and await real_all_open(session, ids)

    monkeypatch.setattr(matchmaker, "_account_open", closed_meanwhile)
    monkeypatch.setattr(matchmaker, "_accounts_open", all_open_but_the_closing)
    assert client.post(f"{API}/{running.id}/ready", headers=auth(token_user_1)).json() == {"waiting": True}
    assert closing.id not in await arena.waiting_ids(running.id)


async def test_a_player_in_a_lobby_game_is_refused_and_does_not_wait(client, db_session, running, test_user_1,
                                                                    token_user_1):
    """
    Task 51.6: "Play" checked only for a game of this arena, so a player in a lobby game was put on the line; the next
    press paired them and its start failed on them. They are refused with the start's own code and stay off the line.
    """
    from src.core.security import create_user_token

    assert client.post(f"{API}/{running.id}/join", headers=auth(token_user_1)).status_code == 200
    (lobby_opponent,) = await _entrants(db_session, running, 1200)
    await state_manager.initialize_game(90_001, test_user_1.id, lobby_opponent.id, 180_000, 0)   # a lobby game

    refused = client.post(f"{API}/{running.id}/ready", headers=auth(token_user_1))
    assert refused.status_code == 409 and refused.json()["detail"]["code"] == arena.SELF_BUSY
    assert await arena.waiting_ids(running.id) == set()
    second = client.post(f"{API}/{running.id}/ready", headers=auth(create_user_token(lobby_opponent)))
    assert second.json()["detail"]["code"] == arena.SELF_BUSY       # the other player of that game too
    assert await arena.waiting_ids(running.id) == set()


async def test_a_busy_nearest_opponent_gives_way_to_the_next_one(client, db_session, running, test_user_1, token_user_1):
    """
    Task 51.6: "Play" tried only the nearest waiting opponent; one who had meanwhile sat down to a lobby game refused the
    start and the presser was left waiting although another opponent was waiting too. The next one is tried now.
    """
    assert client.post(f"{API}/{running.id}/join", headers=auth(token_user_1)).status_code == 200
    busy, free, outsider = await _entrants(db_session, running, 1200, 1700, 1300)
    await _waiting(running, busy, free)
    await state_manager.initialize_game(90_002, busy.id, outsider.id, 180_000, 0)   # the nearest one is in a lobby game

    started = client.post(f"{API}/{running.id}/ready", headers=auth(token_user_1)).json()
    record = (await db_session.execute(select(ArenaGame).where(ArenaGame.game_id == started["game_id"]))).scalar_one()
    assert {record.white_id, record.black_id} == {test_user_1.id, free.id}
    assert await arena.waiting_ids(running.id) == set()        # the busy one is not put back on the line


@pytest.mark.parametrize(("code", "presser_engaged", "attempts"), [
    ("opponent_in_game", False, arena.MAX_PAIRING_ATTEMPTS),
    ("players_busy", False, arena.MAX_PAIRING_ATTEMPTS),
    ("players_busy", True, 1),                    # the presser is the one being started elsewhere: no next opponent
])
async def test_one_press_tries_a_bounded_number_of_opponents(client, db_session, running, test_user_1, token_user_1,
                                                             monkeypatch, code, presser_engaged, attempts):
    """Task 51.6: the next opponent is tried only when the last one could not start, and at most MAX_PAIRING_ATTEMPTS."""
    from src.services.matchmaker import MatchmakingError, matchmaker

    assert client.post(f"{API}/{running.id}/join", headers=auth(token_user_1)).status_code == 200
    crowd = await _entrants(db_session, running, *([1200] * (arena.MAX_PAIRING_ATTEMPTS + 2)))
    await _waiting(running, *crowd)
    tried: list[int] = []

    async def refused(white, black, *args, **kwargs):
        tried.append(black if white == test_user_1.id else white)
        raise MatchmakingError(code)

    async def engaged(user_id):
        return presser_engaged and user_id == test_user_1.id

    monkeypatch.setattr(matchmaker, "start_pvp_game", refused)
    monkeypatch.setattr(matchmaker, "is_engaged", engaged)
    assert client.post(f"{API}/{running.id}/ready", headers=auth(token_user_1)).json() == {"waiting": True}
    assert len(tried) == len(set(tried)) == attempts


async def test_the_page_says_how_equal_points_are_decided(client, running):
    # Task 46.6: after points every arena orders by performance, fewer games, the earlier entry (arena.ARENA_TIEBREAKS);
    # the page sends that order so the table can name it.
    assert client.get(f"{API}/{running.id}").json()["tiebreaks"] == ["performance", "fewer_games", "joined_first"]


def test_versus_score_counts_only_the_pair_s_finished_games():
    # Game points, not arena points: a win 1, a draw a half; a running or voided game and another pair's game count for
    # nobody (owner request 19.12.2026, the score beside the board).
    games = [(1, 2, "1-0"), (2, 1, "1/2-1/2"), (1, 2, None), (2, 1, "*"), (1, 3, "0-1"), (2, 1, "1-0")]
    assert arena.versus_score(games, 1, 2) == (1.5, 1.5)
    assert arena.versus_score(games, 2, 1) == (1.5, 1.5)
    assert arena.versus_score(games, 1, 3) == (0.0, 1.0)
    assert arena.versus_score([], 1, 2) == (0.0, 0.0)


async def test_a_play_during_an_update_handover_keeps_both_searching_and_the_pair_starts_after(
        client, db_session, running, test_user_1, test_user_2, token_user_1, token_user_2):
    """
    Owner decision of 22.12.2026: an update must not stop a tournament. While the update hands the old API over
    (scripts/deploy/update.sh: a drain of a few seconds), a "Play" neither fails nor takes anyone off the line: both stay
    waiting, the page repeats "Play" every WAIT_POLL_MS, and the first repeat after the drain pairs them. Until then the
    presser got server_draining and the page stopped searching - a player had to notice and press "Play" again.
    """
    from src.services import drain
    from src.services.connection_manager import manager

    for token in (token_user_1, token_user_2):
        assert client.post(f"{API}/{running.id}/join", headers=auth(token)).status_code == 200
    assert client.post(f"{API}/{running.id}/ready", headers=auth(token_user_1)).json() == {"waiting": True}
    await drain.start(manager, 60)
    try:
        assert client.post(f"{API}/{running.id}/ready", headers=auth(token_user_2)).json() == {"waiting": True}
        assert client.post(f"{API}/{running.id}/ready", headers=auth(token_user_1)).json() == {"waiting": True}
        assert await arena.waiting_ids(running.id) == {test_user_1.id, test_user_2.id}
    finally:
        await drain.stop(manager)
    started = client.post(f"{API}/{running.id}/ready", headers=auth(token_user_2)).json()
    assert "game_id" in started
    assert client.post(f"{API}/{running.id}/ready", headers=auth(token_user_1)).json() == {"game_id": started["game_id"]}


async def test_a_drain_that_begins_while_a_pair_starts_leaves_both_searching(
        client, db_session, running, test_user_1, test_user_2, token_user_1, token_user_2, monkeypatch):
    """
    The race behind that check: the drain begins after "Play" saw none, so the start itself refuses. The presser is told
    to wait, the opponent goes back to the line, and no next waiting player is tried - the drain refuses every pair alike.
    """
    from src.core.security import create_user_token
    from src.models.user import User
    from src.services import drain
    from src.services.connection_manager import manager
    from src.services.matchmaker import MatchmakingError, matchmaker

    third = User(username="player3", hashed_password="fakehash", bullet_rating=1200, blitz_rating=1200,
                 rapid_rating=1200, classical_rating=1200)
    db_session.add(third)
    await db_session.commit()
    token_third = create_user_token(third)
    for token in (token_user_1, token_user_2, token_third):
        assert client.post(f"{API}/{running.id}/join", headers=auth(token)).status_code == 200
    # Two players wait side by side, as after a drain: their presses came while it was on.
    await drain.start(manager, 60)
    try:
        for token in (token_user_1, token_third):
            assert client.post(f"{API}/{running.id}/ready", headers=auth(token)).json() == {"waiting": True}
    finally:
        await drain.stop(manager)
    starts = []

    async def start_meets_the_drain(*args, **kwargs):
        starts.append(args[:2])
        raise MatchmakingError(drain.DRAINING_CODE)

    monkeypatch.setattr(matchmaker, "start_pvp_game", start_meets_the_drain)
    assert client.post(f"{API}/{running.id}/ready", headers=auth(token_user_2)).json() == {"waiting": True}
    assert len(starts) == 1
    # Both waiting ones keep their place; the presser's page repeats "Play" and joins the line again.
    assert await arena.waiting_ids(running.id) == {test_user_1.id, third.id}


async def test_an_opponent_who_stops_waiting_during_a_failed_start_is_not_put_back(
        client, db_session, running, test_user_1, token_user_1, monkeypatch):
    """External review 27.12 (task 39.207): a failed pair start put the opponent back on the line with their old time,
    although they pressed "stop waiting" while it ran (their removal found nothing) - a pair for someone who left."""
    from src.api import arenas as arenas_api
    from src.services.matchmaker import MatchmakingError, matchmaker

    assert client.post(f"{API}/{running.id}/join", headers=auth(token_user_1)).status_code == 200
    (other,) = await _entrants(db_session, running, 1200)
    await _waiting(running, other)

    from src.db.session import make_session_factory

    async def refused_while_the_opponent_leaves(white, black, *args, **kwargs):
        async with make_session_factory(db_session.bind)() as their_request:    # their page's "stop waiting" lands now
            await arenas_api.leave_waiting(running.id, db=their_request, user=other)
        raise MatchmakingError("players_busy")

    async def engaged(user_id):
        return False

    monkeypatch.setattr(matchmaker, "start_pvp_game", refused_while_the_opponent_leaves)
    monkeypatch.setattr(matchmaker, "is_engaged", engaged)
    assert client.post(f"{API}/{running.id}/ready", headers=auth(token_user_1)).json() == {"waiting": True}
    assert other.id not in await arena.waiting_ids(running.id)



async def test_a_game_finished_with_berserk_only_in_its_state_still_pays_the_bonus(
        client, db_session, running, test_user_1, test_user_2, token_user_1, token_user_2):
    """Review of 39.207: the finish passes the game state's berserk marks - a row whose own mark failed to commit still
    pays the +1 for a win, through the real finish path."""
    from src.services.game_state import state_manager

    for token in (token_user_1, token_user_2):
        assert client.post(f"{API}/{running.id}/join", headers=auth(token)).status_code == 200
    client.post(f"{API}/{running.id}/ready", headers=auth(token_user_1))
    game_id = client.post(f"{API}/{running.id}/ready", headers=auth(token_user_2)).json()["game_id"]
    record = (await db_session.execute(select(ArenaGame).where(ArenaGame.game_id == game_id))).scalar_one()
    assert record.white_berserk is False                   # the row never got the mark (its commit failed)
    opening = ["e2e4", "e7e5", "g1f3", "b8c6", "f1c4", "g8f6", "d2d3", "f8c5", "b1c3", "d7d6"]
    await set_state_fields(game_id, {"moves_uci": " ".join(opening), "white_berserk": "1"})
    await state_manager.finish_game(db_session, game_id, "1-0", termination="resignation")
    await db_session.refresh(record)
    assert record.white_berserk is True
    assert record.white_points == arena.points(1.0, 0) + arena.BERSERK_BONUS


async def test_a_new_play_lifts_the_player_s_own_earlier_stop_waiting(client, db_session, running, test_user_1,
                                                                      token_user_1, monkeypatch):
    """Review of 39.207: a player who stopped waiting and pressed "Play" again is put back by a failed start like anyone -
    the new "Play" lifts their cancel mark."""
    from src.services.matchmaker import MatchmakingError, matchmaker

    assert client.post(f"{API}/{running.id}/join", headers=auth(token_user_1)).status_code == 200
    (other,) = await _entrants(db_session, running, 1200)
    await arena.cancel_waiting(running.id, other.id)        # they stopped waiting earlier...
    await arena.ready(db_session, running, other)           # ...and pressed "Play" again: on the line, mark lifted

    async def refused(white, black, *args, **kwargs):
        raise MatchmakingError("players_busy")

    async def engaged(user_id):
        return False

    monkeypatch.setattr(matchmaker, "start_pvp_game", refused)
    monkeypatch.setattr(matchmaker, "is_engaged", engaged)
    assert client.post(f"{API}/{running.id}/ready", headers=auth(token_user_1)).json() == {"waiting": True}
    assert other.id in await arena.waiting_ids(running.id)  # put back after the failed start


@pytest.fixture
def request_sessions():
    """The database sessions the requests of a test open, in order (the app's get_db, wrapped)."""
    from src.db.session import get_db
    from src.main import app
    original = app.dependency_overrides[get_db]
    opened = []

    async def tracked():
        async for session in original():
            opened.append(session)
            yield session

    app.dependency_overrides[get_db] = tracked
    yield opened
    app.dependency_overrides[get_db] = original


async def test_play_holds_no_database_transaction_across_its_redis_calls(client, running, token_user_1, monkeypatch,
                                                                         request_sessions):
    """Task 39.236: every waiting player asks "Play" every few seconds; after its reads the press went on to Redis
    (the waiting mark, the drain flag, the waiting line) inside the open read transaction - a slow Redis held a pool
    connection per waiting player. Now the reads end first, as in leave-waiting."""
    seen = []
    real_mark, real_waiting = arena._mark_waiting, arena.waiting_ids

    async def mark(*args, **kwargs):
        seen.append(("mark", request_sessions[-1].in_transaction()))
        return await real_mark(*args, **kwargs)

    async def waiting(*args, **kwargs):
        seen.append(("waiting", request_sessions[-1].in_transaction()))
        return await real_waiting(*args, **kwargs)

    assert client.post(f"{API}/{running.id}/join", headers=auth(token_user_1)).status_code == 200
    monkeypatch.setattr(arena, "_mark_waiting", mark)
    monkeypatch.setattr(arena, "waiting_ids", waiting)
    assert client.post(f"{API}/{running.id}/ready", headers=auth(token_user_1)).json() == {"waiting": True}
    assert seen == [("mark", False), ("waiting", False)]
