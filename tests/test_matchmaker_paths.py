# --- FILE: tests/test_matchmaker_paths.py ---
"""
Matchmaker (src/services/matchmaker.py): rare branches: player reservations, stale lobby entries, start failures,
invitations with non-standard values. Complements test_matchmaking_rules.py.
"""

import asyncio
import logging
from unittest.mock import AsyncMock

import pytest

from src.models.user import User
from src.services import matchmaker as mm_module
from src.services.game_state import state_manager
from src.services.matchmaker import MatchmakingError, matchmaker
from src.services.rating import classify_time_control


async def _users(db_session, *ratings: int) -> list[User]:
    users = [User(
        username=f"mp_{i}_{r}", hashed_password="pw", bullet_rating=r, blitz_rating=r, rapid_rating=r, classical_rating=r
    ) for i, r in enumerate(ratings)]
    db_session.add_all(users)
    await db_session.commit()
    return users


async def test_session_without_db_opens_own_short_session():
    async with matchmaker._session(None) as session:
        assert session is not None


async def test_fresh_rating_of_unknown_user_is_none(db_session):
    category = classify_time_control(180000, 0)
    assert await matchmaker._fresh_rating(db_session, 987654, category) is None


async def test_ensure_not_in_game_distinguishes_self_and_opponent(db_session):
    a, b = await _users(db_session, 1500, 1500)
    await state_manager.initialize_game(5001, a.id, b.id, 180000, 0)
    with pytest.raises(MatchmakingError) as own:
        await matchmaker._ensure_not_in_game(a.id, is_self=True)
    with pytest.raises(MatchmakingError) as other:
        await matchmaker._ensure_not_in_game(a.id, is_self=False)
    assert (own.value.code, other.value.code) == ("self_in_game", "opponent_in_game")


async def test_reserve_conflict_rolls_back_taken_reserves():
    token = await matchmaker._reserve_players(1, 2)
    with pytest.raises(MatchmakingError) as err:
        await matchmaker._reserve_players(0, 1, 3)  # 0 taken, 1 busy -> roll back 0
    assert err.value.code == "players_busy"
    assert await matchmaker.redis.get("matchmaking:reserve:0") is None
    await matchmaker._release_players(token, 1, 2)
    assert await matchmaker.redis.get("matchmaking:reserve:1") is None


async def test_start_pvp_game_rejects_same_player(db_session):
    (a,) = await _users(db_session, 1500)
    with pytest.raises(MatchmakingError) as err:
        await matchmaker.start_pvp_game(a.id, a.id, 180000, 0, db=db_session)
    assert err.value.code == "self_play"


async def test_start_pvp_game_with_unknown_player_is_player_not_found(db_session):
    (a,) = await _users(db_session, 1500)
    with pytest.raises(MatchmakingError) as err:
        await matchmaker.start_pvp_game(a.id, 777_777, 180000, 0, db=db_session)
    assert err.value.code == "player_not_found"
    # reservation released: can retry immediately
    assert await matchmaker.redis.get(f"matchmaking:reserve:{a.id}") is None


async def test_accept_challenge_own_gone_and_unknown_acceptor(db_session):
    a, b = await _users(db_session, 1500, 1500)
    with pytest.raises(MatchmakingError) as own:
        await matchmaker.accept_challenge(a.id, a.id, None, db=db_session)
    with pytest.raises(MatchmakingError) as gone:
        await matchmaker.accept_challenge(a.id, b.id, None, db=db_session)
    assert (own.value.code, gone.value.code) == ("own_challenge", "challenge_gone")

    await matchmaker.join_queue(a.id, "a", 1500, 180000, 0, db=db_session)
    with pytest.raises(MatchmakingError) as unknown:
        await matchmaker.accept_challenge(a.id, 888_888, None, db=db_session)
    assert unknown.value.code == "player_not_found"


async def test_accept_challenge_lost_race_for_capture(db_session, monkeypatch):
    a, b = await _users(db_session, 1500, 1500)
    await matchmaker.join_queue(a.id, "a", 1500, 180000, 0, db=db_session)

    async def lost(*args):
        return False  # another accepter took the challenge key (the take is a compare-and-delete since task 39.221)

    monkeypatch.setattr(mm_module, "delete_hash_if_field_equal", lost)
    with pytest.raises(MatchmakingError) as err:
        await matchmaker.accept_challenge(a.id, b.id, None, db=db_session)
    assert err.value.code == "challenge_gone"


async def test_accept_challenge_start_failure_is_player_not_found(db_session, monkeypatch):
    a, b = await _users(db_session, 1500, 1500)
    await matchmaker.join_queue(a.id, "a", 1500, 180000, 0, db=db_session)

    async def no_record(*args, **kwargs):
        return None

    monkeypatch.setattr(matchmaker, "_create_match_record", no_record)
    with pytest.raises(MatchmakingError) as err:
        await matchmaker.accept_challenge(a.id, b.id, None, db=db_session)
    assert err.value.code == "player_not_found"


async def test_join_queue_skips_candidates_without_prefs(db_session):
    a, ghost, b = await _users(db_session, 1500, 1500, 1500)
    queue = mm_module._queue_name(180000, 0, True)
    # the queue has an entry without parameters (inconsistency): it is skipped
    await matchmaker.redis.zadd(queue, {str(ghost.id): 1})
    await matchmaker.redis.sadd("active_queues", queue)
    assert await matchmaker.join_queue(a.id, "a", 1500, 180000, 0, db=db_session) is None
    players = await matchmaker.get_queue_players()
    assert [p["user_id"] for p in players] == [a.id]

    game_id = await matchmaker.join_queue(b.id, "b", 1500, 180000, 0, db=db_session)
    assert game_id is not None


async def test_join_queue_continues_after_challenge_taken(db_session, monkeypatch):
    a, b = await _users(db_session, 1500, 1500)
    await matchmaker.join_queue(a.id, "a", 1500, 180000, 0, db=db_session)

    async def gone(*args, **kwargs):
        raise MatchmakingError("challenge_gone")

    monkeypatch.setattr(matchmaker, "accept_challenge", gone)
    assert await matchmaker.join_queue(b.id, "b", 1500, 180000, 0, db=db_session) is None  # own challenge published


async def test_join_queue_propagates_self_in_game_from_accept(db_session, monkeypatch):
    a, b = await _users(db_session, 1500, 1500)
    await matchmaker.join_queue(a.id, "a", 1500, 180000, 0, db=db_session)

    async def busy(*args, **kwargs):
        raise MatchmakingError("self_in_game")

    monkeypatch.setattr(matchmaker, "accept_challenge", busy)
    with pytest.raises(MatchmakingError) as err:
        await matchmaker.join_queue(b.id, "b", 1500, 180000, 0, db=db_session)
    assert err.value.code == "self_in_game"


async def test_invite_normalizes_unknown_values_and_chess960_drops_odds(db_session):
    (a,) = await _users(db_session, 1500)
    inv = await matchmaker.create_private_invite(
        a.id, "a", 1500, 180000, 0, color_pref="purple", odds_kind="nonsense", odds_giver="nobody", variant="weird",
    )
    assert (inv["color_pref"], inv["odds_kind"], inv["odds_giver"], inv["variant"]) == (
        "random", "", "creator", "standard")
    assert len(inv["code"]) == mm_module.INVITE_CODE_LENGTH

    from src.services.odds import KINDS
    kind = next(iter(KINDS))
    inv960 = await matchmaker.create_private_invite(a.id, "a", 1500, 180000, 0, odds_kind=kind, variant="chess960")
    assert inv960["odds_kind"] == "" and inv960["rated"] is False


async def test_invite_acceptance_colors_and_failure_paths(db_session, monkeypatch):
    a, b = await _users(db_session, 1500, 1500)
    assert await matchmaker.get_private_invite("NOPE") is None
    assert await matchmaker.accept_private_invite("NOPE", b.id) is None

    inv = await matchmaker.create_private_invite(a.id, "a", 1500, 180000, 0, color_pref="black")
    assert await matchmaker.accept_private_invite(inv["code"], a.id) is None  # the author themself
    got = await matchmaker.accept_private_invite(inv["code"], b.id)
    assert got["white_id"] == b.id and got["black_id"] == a.id

    inv = await matchmaker.create_private_invite(a.id, "a", 1500, 180000, 0, color_pref="white")
    got = await matchmaker.accept_private_invite(inv["code"], b.id)
    assert got["white_id"] == a.id

    # coin toss: the matchmaker's own random source (task 35.14) decides the colours
    class _Roll:
        def __init__(self, value: float):
            self.value = value

        def random(self) -> float:
            return self.value

    for roll, white in ((0.1, a.id), (0.9, b.id)):
        monkeypatch.setattr(matchmaker, "rng", _Roll(roll))
        inv = await matchmaker.create_private_invite(a.id, "a", 1500, 180000, 0)
        got = await matchmaker.accept_private_invite(inv["code"], b.id)
        assert got["white_id"] == white

    # another accepter consumed the invite between the read and the delete
    inv = await matchmaker.create_private_invite(a.id, "a", 1500, 180000, 0)

    async def lost(*names):
        return 0

    monkeypatch.setattr(matchmaker.redis, "delete", lost)
    assert await matchmaker.accept_private_invite(inv["code"], b.id) is None


async def test_start_game_from_invite_invalid_code(db_session):
    (a,) = await _users(db_session, 1500)
    with pytest.raises(MatchmakingError) as err:
        await matchmaker.start_game_from_invite("MISSING", a.id, db=db_session)
    assert err.value.code == "invite_invalid"


async def test_blocks_among_candidates_are_found_in_one_query(db_session):
    """Task 39.19: the matchmaker asks once for the whole candidate list, in both directions of a block."""
    from sqlalchemy import event

    from src.models.social import Block
    from src.models.user import User
    from src.services import contact_rules

    users = [User(username=f"mm_block_{i}", hashed_password="pw") for i in range(4)]
    db_session.add_all(users)
    await db_session.commit()
    me, blocked_by_me, blocking_me, free = users
    db_session.add_all([Block(blocker_id=me.id, blocked_id=blocked_by_me.id),
                        Block(blocker_id=blocking_me.id, blocked_id=me.id)])
    await db_session.commit()

    statements: list[str] = []
    engine = db_session.bind.sync_engine
    listener = lambda *args: statements.append(args[2])  # noqa: E731 - (conn, cursor, statement, ...)
    event.listen(engine, "before_cursor_execute", listener)
    try:
        found = await contact_rules.blocked_among(db_session, me.id, [blocked_by_me.id, blocking_me.id, free.id])
    finally:
        event.remove(engine, "before_cursor_execute", listener)
    assert found == {blocked_by_me.id, blocking_me.id}
    assert len(statements) == 1
    assert await contact_rules.blocked_among(db_session, me.id, []) == set()


# --- Task 42.5: the set of active queues holds only queues with someone waiting -------------------------------------------

async def test_queues_leave_the_active_set_when_their_last_challenge_goes(db_session):
    # External review 07.12: every join added queue:{base}:{inc} to active_queues and nothing removed it; with any base and
    # increment allowed, a few accounts could grow the set without bound, and every leave_queue and every lobby read
    # walked all of it.
    from src.services.game_state import state_manager

    (user,) = await _users(db_session, 1500)
    for base_ms in range(60_001, 60_051):                   # fifty different controls, one after another
        await matchmaker.join_queue(user.id, user.username, 1500, base_ms, 0, db=db_session)
    active = await state_manager.redis.smembers("active_queues")
    assert len(active) == 1                                  # only the queue of the current challenge
    await matchmaker.leave_queue(user.id)
    assert await state_manager.redis.smembers("active_queues") == set()


async def test_reading_the_lobby_drops_empty_queues_left_from_before():
    # Queues left by the old code (empty but still listed) are pruned as the lobby is read.
    from src.services.game_state import state_manager

    for n in range(20):
        await state_manager.redis.sadd("active_queues", f"queue:{60_000 + n}:0")
    assert await matchmaker.get_queue_players() == []
    assert await state_manager.redis.smembers("active_queues") == set()


def test_the_http_lobby_join_is_rate_limited(client, monkeypatch):
    # Task 42.5: POST /profile/matchmaking/join had no limit - with any control allowed it fed the queue set at will.
    from src.core.config import settings

    monkeypatch.setattr(settings, "RATE_LIMIT_MATCHMAKING_JOIN", 3)
    client.post("/api/v1/auth/register", json={"username": "lobbyjoin", "password": "secret-test-123"})
    token = client.post("/api/v1/auth/login", data={"username": "lobbyjoin", "password": "secret-test-123"}).json()[
        "access_token"]
    headers = {"Authorization": f"Bearer {token}"}
    codes = [client.post("/api/v1/profile/matchmaking/join", headers=headers,
                         json={"base_time_ms": 60_000 + n, "increment_ms": 0}).status_code for n in range(4)]
    assert codes[:3] == [200, 200, 200] and codes[3] == 429


async def test_a_failed_start_puts_the_challenge_back_in_the_lobby(db_session, monkeypatch):
    """
    Task 43.13 (P2-03): accepting took the challenge before the start was certain, so a failed start left the challenger
    "searching" with no challenge in the lobby and no event. The challenge comes back as it was.
    """
    from src.services.matchmaker import MatchmakingError
    from tests.test_casual_games import _users

    a, b = await _users(db_session, 1500, 1500)
    await matchmaker.join_queue(a.id, "a", 1500, 180000, 2000, db=db_session)
    before = [p for p in await matchmaker.get_queue_players() if p["user_id"] == a.id]

    async def refused(*args, **kwargs):
        raise MatchmakingError("players_busy")

    monkeypatch.setattr(matchmaker, "_create_match_record", refused)
    with pytest.raises(MatchmakingError):
        await matchmaker.accept_challenge(a.id, b.id, None, db=db_session)
    after = [p for p in await matchmaker.get_queue_players() if p["user_id"] == a.id]
    assert after == before and len(after) == 1



async def test_a_challenge_cancelled_during_a_failed_start_stays_cancelled(db_session, monkeypatch):
    """The review of #840: the player's own cancel between the capture and the failure is never undone by the restore."""
    from src.services.matchmaker import MatchmakingError
    from tests.test_casual_games import _users

    a, b = await _users(db_session, 1500, 1500)
    await matchmaker.join_queue(a.id, "a", 1500, 180000, 2000, db=db_session)

    async def cancelled_then_refused(*args, **kwargs):
        await matchmaker.withdraw(a.id)                    # the challenger presses "Cancel" meanwhile
        raise MatchmakingError("players_busy")

    monkeypatch.setattr(matchmaker, "_create_match_record", cancelled_then_refused)
    with pytest.raises(MatchmakingError):
        await matchmaker.accept_challenge(a.id, b.id, None, db=db_session)
    assert [p for p in await matchmaker.get_queue_players() if p["user_id"] == a.id] == []


async def test_a_cancel_landing_inside_the_restore_is_not_undone(db_session, monkeypatch):
    """
    Re-audit of 12.12 (task 52.2): the cancel may land after the restore checked the cancel mark and before it published
    the row again. The restore writes first and checks the mark after, so the challenge never comes back.
    """
    from tests.test_casual_games import _users

    a, b = await _users(db_session, 1500, 1500)
    await matchmaker.join_queue(a.id, "a", 1500, 180000, 2000, db=db_session)
    original_write = mm_module.hset_if_absent
    cancelled = []

    async def cancel_first(client, key, mapping):
        if not cancelled:
            cancelled.append(True)
            await matchmaker.withdraw(a.id)             # "Cancel" between the restore's check and its write
        return await original_write(client, key, mapping)

    async def refused(*args, **kwargs):
        monkeypatch.setattr(mm_module, "hset_if_absent", cancel_first)
        raise MatchmakingError("players_busy")

    monkeypatch.setattr(matchmaker, "_create_match_record", refused)
    with pytest.raises(MatchmakingError):
        await matchmaker.accept_challenge(a.id, b.id, None, db=db_session)
    assert cancelled
    assert [p for p in await matchmaker.get_queue_players() if p["user_id"] == a.id] == []
    assert not await matchmaker.redis.exists(f"queue:prefs:{a.id}")


async def test_a_challenge_published_after_the_cancel_survives_the_put_back(db_session, monkeypatch):
    """
    Review of #884: the put-back sees the cancel mark on its second check, but the player has published a new challenge
    right after - only the row the put-back wrote may go, never the new one.
    """
    from src.services.matchmaker import _withdrawn_key

    a, = await _users(db_session, 1500)
    key = f"queue:prefs:{a.id}"
    prefs = {"user_id": str(a.id), "username": "a", "rating": "1500", "min_rating": "1300", "max_rating": "1700",
             "base_time_ms": "180000", "increment_ms": "2000", "rated": "0", "published_at": "1000"}
    await matchmaker.redis.set(_withdrawn_key(a.id), "1")           # the cancel was pressed
    original_exists = matchmaker.redis.exists
    calls = 0

    async def scripted_exists(name):
        nonlocal calls
        calls += 1
        if calls == 1:
            return 0                                                # the first check ran before the cancel
        found = await original_exists(name)                         # the second one sees the mark...
        await matchmaker.redis.hset(key, mapping={"published_at": "2000"})   # ...and the player published again
        return found

    monkeypatch.setattr(matchmaker.redis, "exists", scripted_exists)
    await matchmaker._restore_challenge(a.id, prefs)
    assert await matchmaker.redis.hget(key, "published_at") == "2000"


async def test_a_restored_challenge_is_written_whole_or_not_at_all(db_session):
    """
    Task 52.2, what was left: the put-back claimed the row with its user id alone (HSETNX) and wrote the settings after,
    so an acceptor reading in between saw the default settings. The row is now one write: all of it, or nothing when the
    player has published another challenge meanwhile - that one stays as it is.
    """
    from src.db.redis import hset_if_absent
    from tests.test_casual_games import _users

    a, = await _users(db_session, 1500)
    key = f"queue:prefs:{a.id}"
    prefs = {"user_id": str(a.id), "username": "a", "rating": "1500", "min_rating": "1300", "max_rating": "1700",
             "base_time_ms": "600000", "increment_ms": "5000", "rated": "0", "published_at": "1000"}
    await matchmaker._restore_challenge(a.id, prefs)
    assert await matchmaker.redis.hgetall(key) == prefs

    newer = {**prefs, "base_time_ms": "60000", "increment_ms": "0", "published_at": "2000"}
    await matchmaker.leave_queue(a.id)
    await matchmaker.redis.hset(key, mapping=newer)                 # the player published another challenge
    await matchmaker._restore_challenge(a.id, prefs)
    assert await matchmaker.redis.hgetall(key) == newer

    matchmaker.redis.conflict_next_watched(1)                        # another client touched the key: try again
    assert await hset_if_absent(matchmaker.redis, "queue:prefs:0", {"user_id": "0", "rated": "1"})
    assert await matchmaker.redis.hgetall("queue:prefs:0") == {"user_id": "0", "rated": "1"}


async def test_challenges_of_absent_players_are_pruned_and_present_ones_kept(db_session):
    """Task 43.13 (P2-02): a crashed worker ran no cleanup - its players' challenges stayed and gave games against nobody."""
    from tests.test_casual_games import _users

    gone, here = await _users(db_session, 1500, 1500)
    # Different controls, so the second challenge does not simply accept the first.
    await matchmaker.join_queue(gone.id, "gone", 1500, 180000, 2000, db=db_session)
    await matchmaker.join_queue(here.id, "here", 1500, 600000, 0, db=db_session)

    async def is_online(uid: int) -> bool:
        return uid == here.id

    assert await matchmaker.prune_absent_challengers(is_online) == [gone.id]
    assert [p["user_id"] for p in await matchmaker.get_queue_players()] == [here.id]


async def test_the_leader_pass_prunes_ghost_challenges(db_session, monkeypatch):
    from src.services import game_state as gs
    from src.services.connection_manager import manager
    from tests.test_casual_games import _users

    (ghost,) = await _users(db_session, 1500)
    await matchmaker.join_queue(ghost.id, "ghost", 1500, 180000, 2000, db=db_session)

    async def nothing(*args, **kwargs):
        return {}

    monkeypatch.setattr(gs.state_manager, "reconcile_unfinished_games", nothing)
    monkeypatch.setattr(gs.state_manager, "_last_reconcile_ms", 0)
    await gs.state_manager._maybe_reconcile(manager)       # no socket anywhere: the challenge is a ghost
    assert await matchmaker.get_queue_players() == []


async def test_lobby_reads_challenges_in_one_round_trip(db_session, monkeypatch):
    """
    Audit 39.85: join_queue and get_queue_players read every waiting challenge with its own HGETALL - one Redis round trip
    per challenge on every lobby entry and every lobby refresh. The challenges are now read in one pipeline; the answer
    is the same.
    """
    waiting = await _users(db_session, 1000, 1500, 2000)          # narrow windows: no two of them pair
    for user, rating in zip(waiting, (1000, 1500, 2000), strict=True):
        await matchmaker.join_queue(user.id, user.username, rating, 180000, 0, db=db_session, min_rating=rating - 50,
                                    max_rating=rating + 50)
    joiner, = await _users(db_session, 2500)
    reads: list[str] = []          # HGETALLs sent one by one, each its own round trip
    in_batch = [False]
    real_hgetall, real_pipeline = matchmaker.redis.hgetall, matchmaker.redis.pipeline

    async def counting_hgetall(key, *args, **kwargs):
        if not in_batch[0]:
            reads.append(key)
        return await real_hgetall(key, *args, **kwargs)

    def batch_aware_pipeline(transaction=True):
        pipe = real_pipeline(transaction=transaction)
        real_execute = pipe.execute

        async def execute():
            in_batch[0] = True
            try:
                return await real_execute()
            finally:
                in_batch[0] = False
        pipe.execute = execute
        return pipe

    monkeypatch.setattr(matchmaker.redis, "hgetall", counting_hgetall)
    monkeypatch.setattr(matchmaker.redis, "pipeline", batch_aware_pipeline)
    assert await matchmaker.join_queue(joiner.id, joiner.username, 2500, 180000, 0, db=db_session, min_rating=2400,
                                       max_rating=2600) is None
    players = await matchmaker.get_queue_players()

    assert {p["user_id"] for p in players} == {u.id for u in waiting} | {joiner.id}
    assert [key for key in reads if key != f"queue:prefs:{joiner.id}"] == []



async def _finish_start(player_id, game_id, monkeypatch, *, delay=0.05):
    """The other channel's start: holds the reservation, sets the game (or not, if it failed), then releases it."""
    games: dict[int, int] = {}

    async def active_game(user_id):
        return games.get(user_id)

    monkeypatch.setattr(matchmaker._state_manager, "get_active_game_id", active_game)
    await matchmaker.redis.set(mm_module._reserve_key(player_id), "another-start")

    async def finish():
        await asyncio.sleep(delay)
        if game_id is not None:
            games[player_id] = game_id
        await matchmaker.redis.delete(mm_module._reserve_key(player_id))
    return asyncio.create_task(finish())


async def test_a_join_while_the_players_own_game_is_starting_publishes_no_ghost_challenge(db_session, monkeypatch):
    """
    Audit 39.85: the client sends a join over the socket and over HTTP at once. If one of them is starting a game for the
    player (their reservation is held), the other used to publish a lobby challenge for a player about to be in a game -
    a ghost until someone tried to accept it (opponent_in_game). The start is waited for; it made a game - self_in_game.
    """
    monkeypatch.setattr(mm_module, "START_SETTLE_POLL_S", 0.01)
    player, = await _users(db_session, 1500)
    start = await _finish_start(player.id, 4242, monkeypatch)

    with pytest.raises(MatchmakingError) as err:
        await matchmaker.join_queue(player.id, player.username, 1500, 180000, 0, db=db_session)

    await start
    assert err.value.code == "self_in_game"
    assert await matchmaker.get_queue_players() == []


async def test_a_join_after_a_failed_start_still_publishes(db_session, monkeypatch):
    """Review of #1017: a start that held the reservation and failed (no game) must not end the player's search."""
    monkeypatch.setattr(mm_module, "START_SETTLE_POLL_S", 0.01)
    player, = await _users(db_session, 1500)
    start = await _finish_start(player.id, None, monkeypatch)

    assert await matchmaker.join_queue(player.id, player.username, 1500, 180000, 0, db=db_session) is None
    await start
    assert [p["user_id"] for p in await matchmaker.get_queue_players()] == [player.id]


async def test_a_start_finishing_during_the_publish_takes_the_challenge_down(db_session, monkeypatch):
    """Audit 39.85, the other half: the start finished between the reservation check and the publish (write, then check)."""
    player, = await _users(db_session, 1500)
    answers = iter([None, None, 4242])                 # no game at the entry checks, a game right after the publish

    async def active_game(user_id):
        return next(answers, 4242)

    monkeypatch.setattr(matchmaker._state_manager, "get_active_game_id", active_game)
    assert await matchmaker.join_queue(player.id, player.username, 1500, 180000, 0, db=db_session) == 4242
    assert await matchmaker.get_queue_players() == []



async def test_a_start_begun_during_the_publish_is_waited_for(db_session, monkeypatch):
    """
    Review of #1017: a start that took the reservation after the entry check and had not set the game yet (its DB commit
    was running) when the publish finished - the post-publish check waits for it and takes the challenge down.
    """
    monkeypatch.setattr(mm_module, "START_SETTLE_POLL_S", 0.01)
    player, = await _users(db_session, 1500)
    real_hset = matchmaker.redis.hset
    started: list[asyncio.Task] = []

    async def hset_then_start(*args, **kwargs):
        result = await real_hset(*args, **kwargs)
        if not started:
            started.append(await _finish_start(player.id, 4343, monkeypatch))
        return result

    monkeypatch.setattr(matchmaker._state_manager, "get_active_game_id", AsyncMock(return_value=None))
    monkeypatch.setattr(matchmaker.redis, "hset", hset_then_start)
    assert await matchmaker.join_queue(player.id, player.username, 1500, 180000, 0, db=db_session) == 4343
    await started[0]
    assert await matchmaker.get_queue_players() == []


async def test_waiting_for_another_start_holds_no_transaction(db_session, monkeypatch):
    """
    Task 39.88 (class 3): the join waits up to START_SETTLE_S for the other channel's start; the caller's session had
    an open read transaction (the fresh user), so a pool connection sat idle in a transaction for the whole wait.
    """
    from sqlalchemy import select

    monkeypatch.setattr(mm_module, "START_SETTLE_POLL_S", 0.01)
    player, = await _users(db_session, 1500)
    await db_session.scalar(select(User.id).where(User.id == player.id))   # the caller's read: a transaction is open
    assert db_session.in_transaction()
    seen: list[bool] = []
    real_sleep = asyncio.sleep

    async def watching_sleep(delay):
        if delay == mm_module.START_SETTLE_POLL_S:   # the join's wait, not the other start's own pause
            seen.append(db_session.in_transaction())
        await real_sleep(delay)

    start = await _finish_start(player.id, None, monkeypatch)
    monkeypatch.setattr(mm_module.asyncio, "sleep", watching_sleep)
    assert await matchmaker.join_queue(player.id, player.username, 1500, 180000, 0, db=db_session) is None
    await start
    assert seen and not any(seen)


async def test_a_taken_challenge_goes_back_only_for_an_open_unflagged_account(db_session):
    """External review 27.12 (task 39.206): a failed start put the taken challenge back without reading the account
    again - a deletion request or the fair-play flag that came meanwhile found nothing to take down, so the lobby showed
    a challenge of a closing account, or a "rated" one of a flagged player for a moment."""
    from datetime import UTC, datetime

    from tests.test_casual_games import _users

    flagged, closing, plain = await _users(db_session, 1500, 1500, 1500)
    flagged.is_cheater = True
    closing.deletion_requested_at = datetime.now(UTC)
    await db_session.commit()

    def prefs(uid: int, rated: str) -> dict[str, str]:
        return {"user_id": str(uid), "username": "p", "rating": "1500", "min_rating": "1300", "max_rating": "1700",
                "base_time_ms": "180000", "increment_ms": "0", "rated": rated, "published_at": "1000"}

    await matchmaker._restore_challenge(flagged.id, prefs(flagged.id, "1"))
    await matchmaker._restore_challenge(closing.id, prefs(closing.id, "0"))
    await matchmaker._restore_challenge(plain.id, prefs(plain.id, "1"))
    assert not await matchmaker.redis.hgetall(f"queue:prefs:{flagged.id}")     # rated, and the player is flagged
    assert not await matchmaker.redis.hgetall(f"queue:prefs:{closing.id}")     # the account is closing
    assert await matchmaker.redis.hgetall(f"queue:prefs:{plain.id}")           # an ordinary one goes back

    await matchmaker._restore_challenge(flagged.id, prefs(flagged.id, "0"))
    assert await matchmaker.redis.hgetall(f"queue:prefs:{flagged.id}")         # a casual one of a flagged player may


async def test_a_queue_entry_left_without_its_challenge_is_dropped_on_the_second_pass():
    """Task 39.206: a worker that died between join_queue's writes left a queue entry the lobby skips and nothing
    removed. The prune drops one that two passes in a row found without a challenge row - never one being published."""
    async def online(uid):
        return True

    await matchmaker.redis.zadd("queue:180000:0", {"901": 1500})
    await matchmaker.redis.sadd("active_queues", "queue:180000:0")
    await matchmaker.prune_absent_challengers(online)
    assert await matchmaker.redis.zrange("queue:180000:0", 0, -1)          # first pass: maybe a publication in progress
    await matchmaker.prune_absent_challengers(online)
    assert not await matchmaker.redis.zrange("queue:180000:0", 0, -1)      # second pass: a zombie, dropped


async def test_old_sightings_are_not_taken_for_the_previous_pass(monkeypatch):
    """Review of 39.206 (task 39.217): a process that lost the leader's pass kept its sightings, and winning the pass
    back hours later it took them for the previous pass - an entry being published right then was dropped."""
    from src.services import game_state
    from src.services import matchmaker as matchmaker_module

    assert matchmaker_module.SIGHTING_MAX_AGE_S == 2 * game_state.RECONCILE_INTERVAL_MS / 1000

    async def online(uid):
        return True

    now = [1000.0]
    monkeypatch.setattr(matchmaker, "clock", lambda: now[0])
    await matchmaker.redis.zadd("queue:180000:0", {"902": 1500})
    await matchmaker.redis.sadd("active_queues", "queue:180000:0")
    await matchmaker.prune_absent_challengers(online)                     # seen once, then the pass moves elsewhere
    now[0] += 3 * 3600
    await matchmaker.prune_absent_challengers(online)
    assert await matchmaker.redis.zrange("queue:180000:0", 0, -1)          # an old sighting is not a second one
    now[0] += 30
    await matchmaker.prune_absent_challengers(online)
    assert not await matchmaker.redis.zrange("queue:180000:0", 0, -1)      # two recent passes: a zombie


@pytest.mark.parametrize("code, skipped", [
    ("opponent_in_game", True),        # stays true for the rest of the join: not tried again
    ("players_busy", False),           # a start in progress: the second look, after it settles, tries again
    ("challenge_gone", False),         # a failed start puts the challenge back
])
async def test_the_second_look_skips_only_the_candidates_lost_for_good(monkeypatch, code, skipped):
    """Review of 39.206 (task 39.217): the second look of a join tried again every candidate the first look had just
    lost for good - work for nothing on a crowded lobby; one lost to a start in progress must be tried again (Opus
    review of 39.217: skipping it brought back two waiting challenges that never meet)."""
    tried: list[int] = []
    refused: set[int] = set()

    async def challenges_of(members):
        return {cand: {"rating": "1500", "min_rating": "1300", "max_rating": "1700"} for cand in members}

    async def taken(cand_id, *args, **kwargs):
        tried.append(cand_id)
        raise MatchmakingError(code)

    monkeypatch.setattr(matchmaker, "_challenges_of", challenges_of)
    monkeypatch.setattr(matchmaker, "accept_challenge", taken)
    await matchmaker.redis.zadd("queue:180000:0", {"903": 1500, "904": 1500})
    for _ in range(2):
        assert await matchmaker._accept_a_waiting_challenge(1, 1500, (1300, 1700), "queue:180000:0", None,
                                                            refused=refused) is None
    assert sorted(tried) == ([903, 904] if skipped else [903, 903, 904, 904])
    assert refused == ({903, 904} if skipped else set())


async def test_a_flagged_player_whose_rated_challenge_is_not_put_back_is_told(db_session, monkeypatch):
    """Review of 39.206: the flag's withdrawal found no row while the challenge was taken, and the put-back now refuses
    it - the tabs get challenge_withdrawn, or their page searches for ever."""
    from src.services.connection_manager import manager
    from tests.test_casual_games import _users

    (flagged,) = await _users(db_session, 1500)
    flagged.is_cheater = True
    await db_session.commit()
    told: list[tuple[int, dict]] = []

    async def record(message, user_id):
        told.append((int(user_id), message))

    monkeypatch.setattr(manager, "send_personal_message", record)
    prefs = {"user_id": str(flagged.id), "username": "p", "rating": "1500", "min_rating": "1300", "max_rating": "1700",
             "base_time_ms": "180000", "increment_ms": "0", "rated": "1", "published_at": "1000"}
    await matchmaker._restore_challenge(flagged.id, prefs)
    assert [(uid, m["event"]) for uid, m in told] == [(flagged.id, "challenge_withdrawn")]


async def test_a_queue_entry_whose_row_appears_between_passes_is_kept():
    """Task 39.206, the safe side: an entry seen without its row once (a publication in progress) stays once the row
    is there by the next pass."""
    async def online(uid):
        return True

    await matchmaker.redis.zadd("queue:180000:0", {"902": 1500})
    await matchmaker.redis.sadd("active_queues", "queue:180000:0")
    await matchmaker.prune_absent_challengers(online)
    await matchmaker.redis.hset("queue:prefs:902", mapping={"user_id": "902", "rating": "1500", "rated": "1"})
    await matchmaker.prune_absent_challengers(online)
    await matchmaker.prune_absent_challengers(online)
    assert await matchmaker.redis.zrange("queue:180000:0", 0, -1) == ["902"]


BULLET = (60_000, 0)          # the first tab's challenge
CLASSICAL = (1_800_000, 0)    # the second tab's, published at the same moment


async def _two_tabs_publish_at_once(player, monkeypatch, db_session) -> None:
    """Task 39.220: one player's two tabs publish different challenges at the same moment. join_queue's writes are
    separate steps; the first tab's row is held back until the second tab has written its own, so both have removed the
    old challenge before either row exists, and the first tab's row, written last, wins - a ghost in the second queue."""
    real_hset = matchmaker.redis.hset
    second_written = asyncio.Event()

    async def hset(name, *args, mapping=None, **kwargs):
        if mapping and mapping.get("base_time_ms") == str(BULLET[0]):
            await second_written.wait()
        result = await real_hset(name, *args, mapping=mapping, **kwargs)
        if mapping and mapping.get("base_time_ms") == str(CLASSICAL[0]):
            second_written.set()
        return result

    monkeypatch.setattr(matchmaker.redis, "hset", hset)
    await asyncio.gather(matchmaker.join_queue(player.id, "tabs", 1500, *BULLET, db=db_session),
                         matchmaker.join_queue(player.id, "tabs", 1500, *CLASSICAL, db=db_session))
    monkeypatch.setattr(matchmaker.redis, "hset", real_hset)


async def test_two_tabs_leave_a_ghost_that_auto_match_does_not_take(db_session, monkeypatch):
    from src.models.game import Game

    tabs, classical_seeker, bullet_seeker = await _users(db_session, 1500, 1500, 1500)
    await _two_tabs_publish_at_once(tabs, monkeypatch, db_session)
    classical = mm_module._queue_name(*CLASSICAL, True)
    assert str(tabs.id) in await matchmaker.redis.zrange(classical, 0, -1)                  # the ghost is there
    assert mm_module._prefs_queue(await matchmaker.redis.hgetall(f"queue:prefs:{tabs.id}")) != classical

    # Someone asking for classical does not get the bullet game the ghost's row describes: they publish their own.
    assert await matchmaker.join_queue(classical_seeker.id, "c", 1500, *CLASSICAL, db=db_session) is None
    # The real challenge is still accepted, on its own time control.
    game_id = await matchmaker.join_queue(bullet_seeker.id, "b", 1500, *BULLET, db=db_session)
    assert game_id is not None
    game = await db_session.get(Game, game_id)
    assert (game.base_time_ms, {game.white_player_id, game.black_player_id}) == (BULLET[0], {tabs.id, bullet_seeker.id})


async def test_a_challenge_moved_to_another_queue_under_the_reservation_is_gone(db_session):
    """Task 39.220: the candidate list is read before the reservations; a challenge whose row names another queue by the
    time they are held is refused, never started on the other time control."""
    challenger, acceptor = await _users(db_session, 1500, 1500)
    await matchmaker.join_queue(challenger.id, "c", 1500, *CLASSICAL, db=db_session)
    with pytest.raises(MatchmakingError) as err:
        await matchmaker.accept_challenge(challenger.id, acceptor.id, None, db=db_session,
                                          queue_name=mm_module._queue_name(*BULLET, True))
    assert err.value.code == "challenge_gone"
    assert await matchmaker.redis.hgetall(f"queue:prefs:{challenger.id}")                    # the challenge stays


async def test_the_prune_drops_a_ghost_on_the_second_pass_and_keeps_the_real_entry(db_session, monkeypatch):
    async def online(uid):
        return True

    (tabs,) = await _users(db_session, 1500)
    await _two_tabs_publish_at_once(tabs, monkeypatch, db_session)
    queues = [mm_module._queue_name(*tc, True) for tc in (BULLET, CLASSICAL)]
    real = mm_module._prefs_queue(await matchmaker.redis.hgetall(f"queue:prefs:{tabs.id}"))
    await matchmaker.prune_absent_challengers(online)
    assert [q for q in queues if str(tabs.id) in await matchmaker.redis.zrange(q, 0, -1)] == queues  # once: maybe in progress
    await matchmaker.prune_absent_challengers(online)
    assert [q for q in queues if str(tabs.id) in await matchmaker.redis.zrange(q, 0, -1)] == [real]
    assert [p["base_time_ms"] for p in await matchmaker.get_queue_players()] == [int(real.split(":")[1])]


async def test_a_ghost_rewritten_while_it_is_dropped_keeps_its_entry():
    """The drop is under WATCH on the challenge row: a join that rewrites it between the read and the removal (here,
    another client touching the key) aborts the removal; the next passes judge the entry afresh."""
    queue = mm_module._queue_name(*CLASSICAL, True)
    await matchmaker.redis.zadd(queue, {"905": 1500})
    await matchmaker.redis.hset("queue:prefs:905", mapping={"user_id": "905", "rating": "1500",
                                                            "base_time_ms": str(BULLET[0]), "increment_ms": "0"})
    matchmaker.redis.conflict_next_watched(1)
    await matchmaker._drop_stray_entry(queue, 905)
    assert await matchmaker.redis.zrange(queue, 0, -1) == ["905"]
    await matchmaker._drop_stray_entry(queue, 905)
    assert await matchmaker.redis.zrange(queue, 0, -1) == []
    assert await matchmaker.redis.hgetall("queue:prefs:905")                    # the row itself is not touched



async def test_an_entry_whose_row_names_its_own_queue_is_never_dropped():
    """The drop re-reads the row under WATCH: an entry that became consistent since the sightings (a join finished
    publishing) stays."""
    queue = mm_module._queue_name(*CLASSICAL, True)
    await matchmaker.redis.zadd(queue, {"906": 1500})
    await matchmaker.redis.hset("queue:prefs:906", mapping={"user_id": "906", "rating": "1500",
                                                            "base_time_ms": str(CLASSICAL[0]), "increment_ms": "0"})
    await matchmaker._drop_stray_entry(queue, 906)
    assert await matchmaker.redis.zrange(queue, 0, -1) == ["906"]


async def test_auto_match_does_not_even_try_a_ghost(monkeypatch):
    """The candidate list itself leaves the ghost out (task 39.220), not only the re-check under the reservations: a
    ghost in a busy lobby would cost a reservation round per join."""
    tried: list[int] = []

    async def taken(cand_id, *args, **kwargs):
        tried.append(cand_id)
        raise MatchmakingError("challenge_gone")

    monkeypatch.setattr(matchmaker, "accept_challenge", taken)
    queue = mm_module._queue_name(*CLASSICAL, True)
    for uid, base in ((907, BULLET[0]), (908, CLASSICAL[0])):
        await matchmaker.redis.zadd(queue, {str(uid): 1500})
        await matchmaker.redis.hset(f"queue:prefs:{uid}", mapping={"user_id": str(uid), "rating": "1500",
                                                                  "base_time_ms": str(base), "increment_ms": "0"})
    assert await matchmaker._accept_a_waiting_challenge(1, 1500, (1300, 1700), queue, None) is None
    assert tried == [908]


async def test_a_republish_landing_inside_the_drop_of_its_old_ghost_stays_listed(db_session, monkeypatch):
    """Opus review of 39.220: the prune, holding a sighting of the player's ghost in a queue, re-reads the row while the
    player publishes into that very queue - after leave_queue removed the old row, before the new one. join_queue writes
    the row before the entry, so the drop that read no row finds no entry to remove, and the new challenge is listed."""
    (player,) = await _users(db_session, 1500)
    queue = mm_module._queue_name(*CLASSICAL, True)
    await matchmaker.redis.zadd(queue, {str(player.id): 1500})                       # the ghost: entry here, row elsewhere
    await matchmaker.redis.hset(f"queue:prefs:{player.id}", mapping={
        "user_id": str(player.id), "rating": "1500", "base_time_ms": str(BULLET[0]), "increment_ms": "0"})
    real_hset = matchmaker.redis.hset

    async def hset_after_a_drop(name, *args, **kwargs):
        if name == f"queue:prefs:{player.id}":
            await matchmaker._drop_stray_entry(queue, player.id)                      # the row is gone: a stray entry
        return await real_hset(name, *args, **kwargs)

    monkeypatch.setattr(matchmaker.redis, "hset", hset_after_a_drop)
    await matchmaker.join_queue(player.id, "again", 1500, *CLASSICAL, db=db_session)
    monkeypatch.setattr(matchmaker.redis, "hset", real_hset)
    assert await matchmaker.redis.zrange(queue, 0, -1) == [str(player.id)]
    assert [p["user_id"] for p in await matchmaker.get_queue_players()] == [player.id]


async def test_a_challenge_republished_between_the_read_and_the_take_is_not_taken(db_session, monkeypatch):
    """Task 39.221 (Opus review of 39.220): join_queue's writes take no reservation. A second tab republishing between
    accept_challenge's read of the row and its take had its new challenge deleted, and the game started on the old
    terms. The take now deletes only the row that was read: challenge_gone, and the new challenge stays in the lobby."""
    challenger, acceptor = await _users(db_session, 1500, 1500)
    await matchmaker.join_queue(challenger.id, "c", 1500, *BULLET, db=db_session)
    key = f"queue:prefs:{challenger.id}"
    real_take = mm_module.delete_hash_if_field_equal

    async def republished_first(client, name, *args):
        await matchmaker.redis.hset(key, mapping={"base_time_ms": str(CLASSICAL[0]), "published_at": "later"})
        return await real_take(client, name, *args)

    monkeypatch.setattr(mm_module, "delete_hash_if_field_equal", republished_first)
    with pytest.raises(MatchmakingError) as err:
        await matchmaker.accept_challenge(challenger.id, acceptor.id, None, db=db_session)
    assert err.value.code == "challenge_gone"
    assert (await matchmaker.redis.hgetall(key))["published_at"] == "later"
    assert await state_manager.get_active_game_id(acceptor.id) is None



def _start_phase_counts() -> dict[str, float]:
    from prometheus_client import REGISTRY

    from src.services.matchmaker import START_PHASES
    return {phase: REGISTRY.get_sample_value("regence_game_start_phase_seconds_count", {"phase": phase}) or 0.0
            for phase in START_PHASES}


async def test_an_invitation_start_times_each_of_its_phases_once(db_session):
    # Task 40.7 (load run 11): the slow moves were left in the seconds 200 games start at once, with no split of the
    # start; each step is timed once per start - the invitation's start_pvp_game laps into the same timer.
    a, b = await _users(db_session, 1500, 1500)
    before = _start_phase_counts()
    inv = await matchmaker.create_private_invite(a.id, "a", 1500, 180000, 0, color_pref="white")
    started = await matchmaker.start_game_from_invite(inv["code"], b.id, db=db_session)
    assert started["white_id"] == a.id
    assert _start_phase_counts() == {phase: count + (phase != "challenge") for phase, count in before.items()}


async def test_a_start_refused_after_a_lap_times_nothing_and_leaves_no_timer(db_session):
    # The invitation is taken (the invite lap is noted), then its author turns out to be in another game: the start is
    # refused and the noted lap is dropped with the timer.
    a, b, c = await _users(db_session, 1500, 1500, 1500)
    inv = await matchmaker.create_private_invite(a.id, "a", 1500, 180000, 0, color_pref="white")
    await state_manager.initialize_game(5002, a.id, c.id, 180000, 0)
    before = _start_phase_counts()
    with pytest.raises(MatchmakingError) as refused:
        await matchmaker.start_game_from_invite(inv["code"], b.id, db=db_session)
    assert refused.value.code == "opponent_in_game"
    assert _start_phase_counts() == before
    assert mm_module._start_phases.get() is None


async def test_a_start_whose_phase_metrics_fail_still_returns_its_game(db_session, monkeypatch, caplog):
    # Audit 39.254: the report runs after the game is created and match_found is sent; a metrics failure (a multiprocess
    # metrics file that cannot grow) must not reach the player who accepted as a failed start.
    from src.core.observability import PhaseTimer

    def broken_report(self):
        raise OSError("metrics file cannot grow")

    monkeypatch.setattr(PhaseTimer, "report", broken_report)
    a, b = await _users(db_session, 1500, 1500)
    inv = await matchmaker.create_private_invite(a.id, "a", 1500, 180000, 0, color_pref="white")
    with caplog.at_level(logging.ERROR, logger=mm_module.logger.name):
        started = await matchmaker.start_game_from_invite(inv["code"], b.id, db=db_session)
    assert started["white_id"] == a.id
    assert await state_manager.get_active_game_id(b.id) == started["game_id"]
    assert "start-phase metrics failed" in caplog.text
    assert mm_module._start_phases.get() is None


async def test_a_challenge_start_times_its_own_phases_once(db_session):
    a, b = await _users(db_session, 1500, 1500)
    await matchmaker.join_queue(a.id, "a", 1500, 180000, 0, db=db_session)
    before = _start_phase_counts()
    await matchmaker.accept_challenge(a.id, b.id, None, db=db_session)
    skipped = {"invite", "reserve"}
    assert _start_phase_counts() == {phase: count + (phase not in skipped) for phase, count in before.items()}


async def test_a_task_begun_inside_a_start_never_laps_into_it_later():
    from src.core.observability import GAME_START_PHASE_SECONDS, PhaseTimer

    timer = PhaseTimer(GAME_START_PHASE_SECONDS)
    token = mm_module._start_phases.set(timer)
    try:
        timer.close()                    # the start ended; a task it began still holds the timer through its context
        mm_module._start_lap("queues")
        assert timer.closed and timer._laps == []
    finally:
        mm_module._start_phases.reset(token)
