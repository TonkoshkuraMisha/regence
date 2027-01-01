# --- FILE: tests/test_game_end_reconciliation.py ---
"""
Redis/DB reconciliation: a game finished in Redis but not recorded in the DB (the process crashed or the DB
was unavailable between claim_game_end and finish_game) must be completed, and a game
that lost its state in Redis must be restored.
"""

import asyncio
import time

import fakeredis.aioredis
import pytest

from src.db.session import make_session_factory
from src.models.game import Game, GameStatus
from src.models.user import User
from src.services import game_state as game_state_module
from src.services.game_state import GAME_DEADLINES_KEY, PENDING_FINISH_KEY, RECONCILE_GRACE_MS, state_manager
from tests.state_setup import add_move_row, set_state_fields

# How long a test waits for the background analysis publish (it ends as soon as the publish happens).
PUBLISH_WAIT_S = 10


class DummyManager:
    def __init__(self):
        self.sent: list[tuple[int, dict]] = []

    async def send_personal_message(self, message: dict, user_id: int):
        self.sent.append((user_id, message))

    async def broadcast_to_spectators(self, game_id: int, message: dict):
        pass


@pytest.fixture
def real_redis(monkeypatch):
    """fakeredis: real WATCH/MULTI and sorted set semantics."""
    client = fakeredis.aioredis.FakeRedis(decode_responses=True)
    monkeypatch.setattr(state_manager, "redis", client)
    monkeypatch.setattr(state_manager, "_missing_state_seen", set())
    return client


@pytest.fixture
def session_factory(db_session, monkeypatch):
    factory = make_session_factory(db_session.bind)
    monkeypatch.setattr(game_state_module, "AsyncSessionLocal", factory)
    return factory


async def _make_game(db_session, *, init_redis: bool = True) -> tuple[Game, User, User]:
    white = User(
        username="w_reconcile", hashed_password="pw", bullet_rating=1500,
        blitz_rating=1500, rapid_rating=1500, classical_rating=1500
    )
    black = User(
        username="b_reconcile", hashed_password="pw", bullet_rating=1500,
        blitz_rating=1500, rapid_rating=1500, classical_rating=1500
    )
    db_session.add_all([white, black])
    await db_session.commit()
    game = Game(
        white_player_id=white.id, black_player_id=black.id, status=GameStatus.IN_PROGRESS,
        base_time_ms=180000, increment_ms=0, is_rated=True,
    )
    db_session.add(game)
    await db_session.commit()
    if init_redis:
        await state_manager.initialize_game(game.id, white.id, black.id, 180000, 0)
    return game, white, black


async def _db_game(factory, game_id: int) -> Game:
    async with factory() as db:
        return await db.get(Game, game_id)


def _after_grace() -> int:
    return int(time.time() * 1000) + RECONCILE_GRACE_MS + 1


async def test_claim_registers_pending_finish_and_finish_game_clears_it(
        real_redis, session_factory, db_session, no_celery_publish, monkeypatch):
    import threading

    from src.services import task_dispatch

    published = threading.Event()

    def publish(game_id: int) -> None:
        no_celery_publish.append(game_id)
        published.set()

    monkeypatch.setattr(task_dispatch, "_publish_analysis", publish)
    game, _, _ = await _make_game(db_session)

    await state_manager.claim_game_end(game.id, "0-1", "resignation")
    assert await real_redis.zscore(PENDING_FINISH_KEY, str(game.id)) is not None

    async with session_factory() as db:
        await state_manager.finish_game(db, game.id, "0-1", termination="resignation")
    assert await real_redis.zscore(PENDING_FINISH_KEY, str(game.id)) is None

    # Background analysis is queued without delaying finish_game. The wait ends as soon as it is published; the limit only
    # stops a hang (a fixed 0.5 s depended on the runner's speed: the publish runs in a pool thread).
    assert await asyncio.to_thread(published.wait, PUBLISH_WAIT_S)
    assert no_celery_publish == [game.id]


async def test_move_ending_the_game_registers_pending_finish(real_redis, session_factory, db_session):
    """A flag on a move finishes the game in the move transaction; it must also reach the registry."""
    game, white, _ = await _make_game(db_session)
    # Past the first two plies: a flag before the first move is an abort since task 42.4.
    await set_state_fields(game.id, {"last_move_at": int(time.time() * 1000) - 200_000,
                                                    "state_version": 2})

    res = await state_manager.process_atomic_move(game.id, white.id, "cmd-1", "e2e4")
    assert res["status"] == "game_over"
    assert await real_redis.zscore(PENDING_FINISH_KEY, str(game.id)) is not None


async def test_game_claimed_but_never_written_is_finished_after_grace(real_redis, session_factory, db_session):
    game, white, black = await _make_game(db_session)
    # The resignation was claimed in Redis, but the process died before finish_game.
    await state_manager.claim_game_end(game.id, "0-1", "resignation")
    manager = DummyManager()

    # Until the grace period has passed the regular handler may still be running; leave it alone.
    report = await state_manager.reconcile_unfinished_games(int(time.time() * 1000), manager=manager)
    assert report["finished"] == []
    assert (await _db_game(session_factory, game.id)).status == GameStatus.IN_PROGRESS

    report = await state_manager.reconcile_unfinished_games(_after_grace(), manager=manager)
    assert report["finished"] == [game.id]

    db_game = await _db_game(session_factory, game.id)
    assert db_game.status == GameStatus.COMPLETED
    assert (db_game.result, db_game.termination) == ("0-1", "resignation")
    async with session_factory() as db:
        assert (await db.get(User, black.id)).blitz_rating > 1500  # rating applied

    assert await real_redis.zscore(PENDING_FINISH_KEY, str(game.id)) is None
    assert not await real_redis.hgetall(f"game:{game.id}:state")
    assert {uid for uid, msg in manager.sent if msg["event"] == "game_over"} == {white.id, black.id}

    # A repeated reconciliation does nothing and does not apply rating a second time.
    report = await state_manager.reconcile_unfinished_games(_after_grace(), manager=manager)
    assert report["finished"] == []


async def test_failed_finish_stays_pending_and_is_retried(real_redis, session_factory, db_session, monkeypatch):
    game, _, _ = await _make_game(db_session)
    await state_manager.claim_game_end(game.id, "1-0", "resignation")

    original_finish = state_manager.finish_game_deferred

    async def broken_finish(*args, **kwargs):
        raise RuntimeError("database is down")

    monkeypatch.setattr(state_manager, "finish_game_deferred", broken_finish)
    report = await state_manager.reconcile_unfinished_games(_after_grace())
    assert report["failed"] == [game.id]
    assert await real_redis.zscore(PENDING_FINISH_KEY, str(game.id)) is not None

    monkeypatch.setattr(state_manager, "finish_game_deferred", original_finish)
    report = await state_manager.reconcile_unfinished_games(_after_grace())
    assert report["finished"] == [game.id]
    assert (await _db_game(session_factory, game.id)).status == GameStatus.COMPLETED


async def test_abort_claimed_but_never_written_is_aborted_in_db(real_redis, session_factory, db_session):
    game, white, black = await _make_game(db_session)
    await state_manager.claim_game_end(game.id, "*", "aborted", status="aborted")
    manager = DummyManager()

    report = await state_manager.reconcile_unfinished_games(_after_grace(), manager=manager)

    assert report["aborted"] == [game.id]
    db_game = await _db_game(session_factory, game.id)
    assert db_game.status == GameStatus.ABORTED
    assert db_game.white_rating_delta == 0
    assert {uid for uid, msg in manager.sent if msg["reason"] == "aborted"} == {white.id, black.id}


async def test_game_lost_from_redis_is_restored_on_second_pass(real_redis, session_factory, db_session):
    """Redis restarted without persistence: the game exists only in the DB."""
    game, _, _ = await _make_game(db_session, init_redis=False)

    report = await state_manager.reconcile_unfinished_games(_after_grace())
    assert report["restored"] == []  # could be a game just created before initialize_game

    report = await state_manager.reconcile_unfinished_games(_after_grace())
    assert report["restored"] == [game.id]
    state = await real_redis.hgetall(f"game:{game.id}:state")
    assert state["status"] == "in_progress"
    assert str(game.id) in await real_redis.smembers("active_games")


async def test_in_progress_game_missing_from_active_set_is_readded(real_redis, session_factory, db_session):
    game, _, _ = await _make_game(db_session)
    await real_redis.srem("active_games", str(game.id))

    report = await state_manager.reconcile_unfinished_games(_after_grace())

    assert report["restored"] == [game.id]
    assert str(game.id) in await real_redis.smembers("active_games")


async def test_a_lost_player_link_is_restored_and_another_game_link_is_kept(real_redis, session_factory, db_session):
    """External review 27.12 (task 39.209): the reconciliation repaired the deadline and active_games but not
    user:{id}:current_game - the player looked free to the lobby and their reconnect found no game. A link naming
    another game is never overwritten."""
    game, white, black = await _make_game(db_session)
    await real_redis.delete(f"user:{white.id}:current_game")
    await real_redis.set(f"user:{black.id}:current_game", "999999")

    await state_manager.reconcile_unfinished_games(_after_grace())

    assert await real_redis.get(f"user:{white.id}:current_game") == str(game.id)
    assert await real_redis.get(f"user:{black.id}:current_game") == "999999"


async def test_a_game_start_writes_all_or_nothing(real_redis, monkeypatch):
    """Task 39.209: initialize_game made five separate writes; a drop between them left a game with no deadline or no
    player links. Now one MULTI: a failed one writes nothing."""
    from redis.exceptions import ConnectionError as RedisConnectionError

    real_pipeline = real_redis.pipeline

    def failing_pipeline(transaction=True):
        pipe = real_pipeline(transaction)

        async def execute(*args, **kwargs):
            raise RedisConnectionError("dropped")

        pipe.execute = execute
        return pipe

    monkeypatch.setattr(real_redis, "pipeline", failing_pipeline)
    with pytest.raises(RedisConnectionError):
        await state_manager.initialize_game(77001, 1, 2, 180000, 0)
    assert not await real_redis.exists(state_manager._get_key(77001), "user:1:current_game", "user:2:current_game")
    assert not await real_redis.sismember("active_games", "77001")
    assert await real_redis.zscore(GAME_DEADLINES_KEY, "77001") is None


async def test_two_parallel_returns_tell_the_opponent_once(real_redis, monkeypatch):
    """Task 39.209: handle_player_reconnect wrote without a guard - two returns at once (two tabs) both cleared the mark
    and the opponent got opponent_reconnected twice."""
    await state_manager.initialize_game(77002, 31, 32, 180000, 0)
    await set_state_fields(77002, {"white_disconnected": "true", "white_disconnect_started_at": "1000",
                                   "white_departure": "d1"})
    manager = DummyManager()
    read = state_manager.get_game_state
    both_read = asyncio.Barrier(2)
    first_reads = [0]

    async def read_together(game_id):
        state = await read(game_id)
        first_reads[0] += 1
        if first_reads[0] <= 2:
            await both_read.wait()      # both returns have read the mark before either writes
        return state

    monkeypatch.setattr(state_manager, "get_game_state", read_together)
    await asyncio.gather(state_manager.handle_player_reconnect(31, manager),
                         state_manager.handle_player_reconnect(31, manager))

    assert [m["event"] for _, m in manager.sent] == ["opponent_reconnected"]
    assert (await state_manager.get_game_state(77002))["white_disconnected"] == "false"


@pytest.mark.parametrize("meanwhile, stays", [
    ({"white_disconnect_started_at": "5000", "white_departure": "d2"}, True),    # cleared and left again: a new one
    ({"white_disconnect_started_at": "4000"}, False),                            # an outage shift of the same one
])
async def test_a_return_clears_only_the_departure_it_read(real_redis, monkeypatch, meanwhile, stays):
    """Task 39.209: a return read the old mark, the player left again meanwhile, and the return's write wiped the new
    departure out - the player was gone but shown present. The departure is told by its own id: an outage
    compensation shifts the start moment of the same departure (Opus review: comparing the moment left a connected
    player marked gone, and the abandonment claim could fire against them)."""
    await state_manager.initialize_game(77003, 41, 42, 180000, 0)
    await set_state_fields(77003, {"white_disconnected": "true", "white_disconnect_started_at": "1000",
                                   "white_departure": "d1"})
    read = state_manager.get_game_state

    async def read_then_change(game_id):
        state = await read(game_id)
        await set_state_fields(game_id, meanwhile)
        return state

    monkeypatch.setattr(state_manager, "get_game_state", read_then_change)
    manager = DummyManager()
    await state_manager.handle_player_reconnect(41, manager)
    monkeypatch.setattr(state_manager, "get_game_state", read)

    state = await state_manager.get_game_state(77003)
    assert (state["white_disconnected"] == "true") is stays
    assert bool(manager.sent) is not stays


async def test_in_progress_game_without_deadline_gets_one_backfilled(real_redis, session_factory, db_session):
    """
    A game in_progress but without an entry in GAME_DEADLINES_KEY (this scheme deployed over games already
    in progress, or the deadline was lost for another reason): reconciliation must restore it,
    otherwise its flag would not fire until the next move/disconnect.
    """
    game, _, _ = await _make_game(db_session)
    await real_redis.zrem(GAME_DEADLINES_KEY, str(game.id))
    assert await real_redis.zscore(GAME_DEADLINES_KEY, str(game.id)) is None

    await state_manager.reconcile_unfinished_games(_after_grace())

    assert await real_redis.zscore(GAME_DEADLINES_KEY, str(game.id)) is not None


async def test_move_telemetry_survives_until_result_is_committed(real_redis, session_factory, db_session):
    """Telemetry is not deleted before the commit: after a failure the retry will not be left without moves."""
    game, _, _ = await _make_game(db_session)
    await add_move_row(game.id, {"notation": "e2e4"})

    assert await state_manager.read_all_moves(game.id) == [{"notation": "e2e4"}]
    assert await state_manager.read_all_moves(game.id) == [{"notation": "e2e4"}]

    await state_manager.clear_game_state(game.id)
    assert await state_manager.read_all_moves(game.id) == []


async def test_a_reconciled_arena_no_show_scores_the_winner_and_counts_the_no_show(real_redis, session_factory,
                                                                                   db_session):
    """
    Task 51.6: a crash between claim_game_end("aborted") and the DB write left the arena game to reconciliation, which
    closed it without the side that never moved - the winner got no points and the no-show was not counted (a custom
    tournament withdraws a player after NO_SHOWS_TO_WITHDRAW of them). The side to move of the claimed state decides, as
    on the normal path.
    """
    from datetime import UTC, datetime, timedelta

    from sqlalchemy import select

    from src.models.arena import Arena, ArenaGame, ArenaPlayer
    from src.services import arena

    game, white, black = await _make_game(db_session)
    now = datetime.now(UTC)
    item = Arena(base_time_ms=180_000, increment_ms=0, starts_at=now - timedelta(minutes=5),
                 ends_at=now + timedelta(minutes=50))
    db_session.add(item)
    await db_session.commit()
    for user in (white, black):
        await arena.join(db_session, item, user)
    db_session.add(ArenaGame(arena_id=item.id, game_id=game.id, white_id=white.id, black_id=black.id))
    await db_session.commit()
    await state_manager.claim_game_end(game.id, "*", "aborted", status="aborted")   # White never moved; then a crash

    manager = DummyManager()
    report = await state_manager.reconcile_unfinished_games(_after_grace(), manager=manager)
    # The players are told it is a no-show, as the arena counted it (task 46.5), not a plain abort.
    assert {msg.get("no_show") for _, msg in manager.sent if msg["event"] == "game_over"} == {"white"}

    assert report["aborted"] == [game.id]
    async with session_factory() as db:
        record = (await db.execute(select(ArenaGame).where(ArenaGame.game_id == game.id))).scalar_one()
        rows = {p.user_id: p for p in (await db.execute(
            select(ArenaPlayer).where(ArenaPlayer.arena_id == item.id))).scalars()}
    assert (record.result, record.white_points, record.black_points) == ("0-1", 0, arena.points(1.0, 0))
    assert rows[black.id].score == arena.points(1.0, 0) and rows[black.id].missed_in_row == 0
    assert rows[white.id].score == 0 and rows[white.id].missed_in_row == 1


async def test_a_redis_failure_after_the_commit_keeps_the_follow_up(real_redis, session_factory, db_session, monkeypatch):
    """
    Audit 39.84: the Redis cleanup after the result's commit (_mark_finished_in_db, clear_game_state) was unguarded. A
    Redis error there surfaced as "the record failed"; the retry took the already-recorded branch without _recorded, so
    the follow-up - the anti-cheat and the analysis of the game - never ran. The cleanup failure is logged, the result
    counts as recorded, and the leftover stays in the pending registry for the reconciliation to clear.
    """
    game, _, _ = await _make_game(db_session)
    await state_manager.claim_game_end(game.id, "1-0", "resignation")
    followed: list[int] = []

    async def after_finish(game_id, rated):
        followed.append(game_id)

    async def redis_down(*args, **kwargs):
        raise ConnectionError("redis is down")

    monkeypatch.setattr(state_manager, "followups_inline", True)
    monkeypatch.setattr(state_manager, "_after_finish", after_finish)
    monkeypatch.setattr(state_manager, "clear_game_state", redis_down)
    async with session_factory() as db:
        updates, followup = await state_manager.finish_game_deferred(db, game.id, "1-0", termination="resignation")
    await followup()

    assert followed == [game.id]
    assert updates["white_delta"] > 0
    assert (await _db_game(session_factory, game.id)).status == GameStatus.COMPLETED
    # The leftover stays in the registry, so the reconciliation retries the cleanup (review of #1008).
    assert await real_redis.zscore(PENDING_FINISH_KEY, str(game.id)) is not None


async def test_a_pending_finish_without_a_database_row_is_dropped_at_once(real_redis, session_factory, db_session,
                                                                        caplog):
    """Redis key audit 27.12 (39.216): an entry whose game has no row was "finished" again on every reconciliation pass,
    re-sending game_over to both players forever. The first pass drops the entry, with an error; the state expires."""
    ghost = 990_001
    await set_state_fields(ghost, {"status": "completed", "result": "1-0", "termination": "resignation",
                                   "white_id": "1", "black_id": "2", "ended_at": "1"})
    await real_redis.zadd(PENDING_FINISH_KEY, {str(ghost): 1})
    await state_manager.reconcile_unfinished_games(now_ms=_after_grace())
    assert await real_redis.zscore(PENDING_FINISH_KEY, str(ghost)) is None
    assert 0 < await real_redis.ttl(state_manager._get_key(ghost)) <= game_state_module.FINISHED_STATE_TTL_S
    assert any("has no row in the database" in r.getMessage() for r in caplog.records)


async def test_a_pending_finish_whose_game_has_its_row_keeps_being_retried(real_redis, session_factory, db_session,
                                                                         monkeypatch):
    """The drop is only for a game with nowhere to write: a game with its row keeps its entry through failures."""
    game, _, _ = await _make_game(db_session)
    await state_manager.claim_game_end(game.id, "0-1", "resignation")

    async def db_fails(game_id, manager=None):
        raise RuntimeError("database briefly gone")

    monkeypatch.setattr(state_manager, "_finish_pending_game", db_fails)
    for _ in range(5):
        await state_manager.reconcile_unfinished_games(now_ms=_after_grace())
    assert await real_redis.zscore(PENDING_FINISH_KEY, str(game.id)) is not None


async def test_a_finished_game_restored_from_its_row_carries_its_recorded_end(real_redis, session_factory, db_session):
    """
    A finished game brought back from its row (post-game chat, rematch, a reconnect) carried status "completed" and no
    result (Sentry REGENCE-API-D, 01.01.2027). The restored hash has the recorded end and the mark that it is recorded.
    """
    from src.services.game_state import DB_RECORDED_FIELD
    game, white, _ = await _make_game(db_session, init_redis=False)
    game.status, game.result, game.termination = GameStatus.COMPLETED, "1-0", "resignation"
    await db_session.commit()

    restored = await state_manager.get_game_state(game.id, viewer_id=white.id)
    assert restored["status"] == "completed" and restored["result"] == "1-0"
    raw = await real_redis.hgetall(state_manager._get_key(game.id))
    assert (raw["result"], raw["termination"], raw[DB_RECORDED_FIELD]) == ("1-0", "resignation", "1")


def _fail_the_cleanup_transaction(monkeypatch, client):
    """Makes the MULTI that removes the reconciliation entry fail once, as a dropped Redis connection would."""
    original = client.pipeline
    failed: list[bool] = []

    def pipeline(*args, **kwargs):
        pipe = original(*args, **kwargs)
        execute = pipe.execute

        async def failing_execute(*a, **k):
            if not failed and any(cmd[0][0] == "ZREM" and cmd[0][1] == PENDING_FINISH_KEY for cmd in pipe.command_stack):
                failed.append(True)
                await pipe.reset()
                raise ConnectionError("redis dropped the connection")
            return await execute(*a, **k)

        pipe.execute = failing_execute
        return pipe

    monkeypatch.setattr(client, "pipeline", pipeline)
    return failed


async def test_a_failed_cleanup_after_the_finish_leaves_the_state_with_its_entry(
        real_redis, session_factory, db_session, no_celery_publish, monkeypatch, caplog):
    """
    The chain of Sentry REGENCE-API-D: the finish committed, then its Redis cleanup failed between removing the state
    and removing the reconciliation entry; a read restored the finished game with no result, and the pass announced a
    second game_over with a draw by adjudication. The cleanup is one transaction now: a failure leaves the state and
    its entry together, and the pass clears both with the real result, without the "not a registered outcome" error.
    """
    import logging

    game, white, _ = await _make_game(db_session)
    await state_manager.claim_game_end(game.id, "1-0", "resignation")
    failed = _fail_the_cleanup_transaction(monkeypatch, real_redis)
    async with session_factory() as db:
        await state_manager.finish_game(db, game.id, "1-0", termination="resignation")
    assert failed == [True]
    assert await real_redis.zscore(PENDING_FINISH_KEY, str(game.id)) is not None
    assert (await real_redis.hgetall(state_manager._get_key(game.id)))["result"] == "1-0"

    manager = DummyManager()
    with caplog.at_level(logging.ERROR):
        await state_manager.get_game_state(game.id, viewer_id=white.id)
        await state_manager.reconcile_unfinished_games(_after_grace(), manager=manager)
        await state_manager.settle_followups()
    assert "not a registered outcome" not in caplog.text
    assert {m["result"] for _, m in manager.sent if m.get("event") == "game_over"} <= {"1-0"}
    assert await real_redis.zscore(PENDING_FINISH_KEY, str(game.id)) is None
    assert not await real_redis.exists(state_manager._get_key(game.id))
    row = await _db_game(session_factory, game.id)
    assert (row.result, row.termination) == ("1-0", "resignation")


@pytest.mark.parametrize(("status", "result", "termination"), [
    (GameStatus.COMPLETED, "0-1", "checkmate"),
    (GameStatus.ABORTED, "*", "aborted"),
])
async def test_a_recorded_hash_left_in_the_finish_queue_is_dropped_quietly(
        real_redis, session_factory, db_session, caplog, status, result, termination):
    """
    The state an older release could leave (the entry outlived the state, then a read restored the game from its row):
    the entry is dropped - no second game_over, no "not a registered outcome" error - and the restored hash stays for
    the post-game chat.
    """
    import logging

    from src.services.game_state import DB_RECORDED_FIELD
    game, _, black = await _make_game(db_session, init_redis=False)
    game.status, game.result, game.termination = status, result, termination
    await db_session.commit()
    await state_manager.get_game_state(game.id, viewer_id=black.id)
    await real_redis.zadd(PENDING_FINISH_KEY, {str(game.id): 1})
    manager = DummyManager()
    with caplog.at_level(logging.ERROR):
        report = await state_manager.reconcile_unfinished_games(_after_grace(), manager=manager)
        await state_manager.settle_followups()
    assert report["finished"] == [] and report["aborted"] == [] and manager.sent == []
    assert "not a registered outcome" not in caplog.text
    assert await real_redis.zscore(PENDING_FINISH_KEY, str(game.id)) is None
    assert (await real_redis.hgetall(state_manager._get_key(game.id)))[DB_RECORDED_FIELD] == "1"


async def test_a_flagged_sides_zero_clock_is_written_to_the_row(real_redis, session_factory, db_session,
                                                                no_celery_publish):
    """
    Cold audit 01.01.2027 (task 39.251) feared the finish copies a clock only when truthy, so the loser's 0 ms would
    never reach the row. The finish reads the Redis hash, where 0 is the string "0": it is written.
    """
    game, _, _ = await _make_game(db_session)
    await real_redis.hset(state_manager._get_key(game.id), mapping={"white_time_ms": "0", "black_time_ms": "41234"})
    await state_manager.claim_game_end(game.id, "0-1", "timeout")
    async with session_factory() as db:
        await state_manager.finish_game(db, game.id, "0-1", termination="timeout")
    row = await _db_game(session_factory, game.id)
    assert (row.white_time_ms, row.black_time_ms) == (0, 41234)
