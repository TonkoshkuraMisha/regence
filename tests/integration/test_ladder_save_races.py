"""
A ladder game counted once (task 39.232, cold audit of 30.12.2026) on a real PostgreSQL and Redis. A save of a ladder
game (POST /bots/save-game, bots.save_bot_game) used to read the player's ladder session, change the ladder rating and
remove the session only after the commit. So two saves of one game (without a save id, or with different ones) that both
read the session counted the game twice, and a save racing a new start (ladder.forfeit_abandoned takes the session and
writes a loss) counted the same game as a win and a loss. Now the save claims the session (ladder.claim_session, a
compare-and-delete in one WATCH/MULTI) after the game's row is inserted and before the rating changes: one claimant
counts the game, the other is refused (409 ladder_game_missing) and writes nothing. A gate holds each save just after it
has read the session, so the racing request certainly reads the same session first. A failure after the claim and
before the commit puts the session back, so a repeat of the save still counts the game. The in-memory Redis and SQLite
of the unit tests cannot run the requests at once, so only these tests prove it.
"""

import asyncio
import os

import pytest
from sqlalchemy import func, or_, select

from src.api import bots
from src.core.errors import ApiError
from src.models.game import Game
from src.models.user import User
from src.services import ladder
from src.services.bots import calibration

pytestmark = [
    pytest.mark.integration,
    pytest.mark.skipif(not os.getenv("TEST_DATABASE_URL") or not os.getenv("TEST_REDIS_URL"),
                       reason="TEST_DATABASE_URL / TEST_REDIS_URL not set (real PostgreSQL and Redis required)"),
]

GATE_S = 1.0
CALIBRATION = {"meta": {"date": "2026-11-12", "games": 10},
               "players": {"archetype:rusher": {"rating": 650, "games": 40, "ci95": 90}}}


@pytest.fixture
async def started(pg, real_redis, monkeypatch) -> tuple[int, ladder.Rung]:
    """A player with an open ladder game against the first rung, in which they have moved (max_ply 2)."""
    calibration.load_calibration.cache_clear()
    monkeypatch.setattr(calibration, "load_calibration", lambda: CALIBRATION)
    monkeypatch.setattr(bots, "schedule_game_analysis_in_background", lambda game_id: None)
    async with pg() as db:
        player = User(username="ladder_saver", hashed_password="pw")
        db.add(player)
        _index, rung = await ladder.current_rung(db, player)
        # The opponent's user exists, as after its first game (the race of creating it is not this test's).
        await bots._get_or_create_bot_user(db, rung.key if rung.kind == "historical" else bots.CUSTOM_BOT_ID)
        await db.commit()
        player_id = player.id
    session = await ladder.open_session(player_id, rung, "white")
    session.max_ply = 2
    await ladder._store(player_id, session)
    return player_id, rung


def _resignation(rung: ladder.Rung, save_id: str | None, session_id: str | None = None) -> bots.BotGameSaveRequest:
    """The player (White) resigns the ladder game: a counted loss, no moves to verify; session_id - the game it names."""
    opponent = ({"bot_id": rung.key} if rung.kind == "historical"
                else {"bot_id": bots.CUSTOM_BOT_ID, "personality_name": rung.key})
    return bots.BotGameSaveRequest(**opponent, ladder=True, player_color="white", result="0-1",
                                   termination="resignation", moves_uci=[], save_id=save_id,
                                   ladder_session_id=session_id)


async def _save(pg, player_id: int, payload: bots.BotGameSaveRequest) -> bots.BotGameSaveResponse:
    async with pg() as db:
        return await bots.save_bot_game(payload, db, await db.get(User, player_id))


async def _counts(pg, player_id: int) -> tuple[int, int]:
    """(the player's ladder games, the player's games in the archive)."""
    async with pg() as db:
        ladder_games = (await db.get(User, player_id)).ladder_games
        archived = await db.scalar(select(func.count()).select_from(Game).where(
            or_(Game.white_player_id == player_id, Game.black_player_id == player_id)))
    return ladder_games, archived


def _refused_as_missing(outcome: object) -> bool:
    return isinstance(outcome, ApiError) and outcome.status_code == 409 and outcome.code == "ladder_game_missing"


@pytest.mark.parametrize("save_ids", [(None, None), ("save-one-0001", "save-two-0001")])
async def test_two_saves_of_one_ladder_game_count_it_once(pg, started, monkeypatch, save_ids):
    player_id, rung = started
    arrived: list[int] = []
    both = asyncio.Event()
    original = bots._ladder_game_for_save

    async def read_then_wait(user, payload):
        found = await original(user, payload)
        arrived.append(1)
        if len(arrived) == 2:
            both.set()
        try:
            await asyncio.wait_for(both.wait(), GATE_S)
        except TimeoutError:
            pass
        return found

    monkeypatch.setattr(bots, "_ladder_game_for_save", read_then_wait)
    outcomes = await asyncio.gather(*(_save(pg, player_id, _resignation(rung, save_id)) for save_id in save_ids),
                                    return_exceptions=True)
    assert both.is_set(), "both saves read the open session"
    assert sum(isinstance(outcome, bots.BotGameSaveResponse) for outcome in outcomes) == 1
    assert sum(_refused_as_missing(outcome) for outcome in outcomes) == 1
    assert await _counts(pg, player_id) == (1, 1)     # the line that proves the claim: rated once, archived once
    assert await ladder.get_session(player_id) is None


async def test_a_save_racing_a_new_start_counts_the_game_once(pg, started, monkeypatch):
    """The save has read the session; a new start (another tab) forfeits the same game meanwhile and opens the next one,
    as POST /bots/ladder/start does. The game is a loss once - by the start - and the save is refused, not counted as a
    second result of the same game; nor does it take the next game's session, which stays open."""
    player_id, rung = started
    read, forfeited = asyncio.Event(), asyncio.Event()
    original = bots._ladder_game_for_save

    async def read_then_let_the_start_run(user, payload):
        found = await original(user, payload)
        read.set()
        try:
            await asyncio.wait_for(forfeited.wait(), GATE_S)
        except TimeoutError:
            pass
        return found

    monkeypatch.setattr(bots, "_ladder_game_for_save", read_then_let_the_start_run)

    async def new_start() -> ladder.LadderOutcome | None:
        await read.wait()
        try:
            async with pg() as db:
                outcome = await ladder.forfeit_abandoned(db, await db.get(User, player_id))
            await ladder.open_session(player_id, rung, "white")
            return outcome
        finally:
            forfeited.set()

    saved, forfeit = await asyncio.gather(_save(pg, player_id, _resignation(rung, None)), new_start(),
                                          return_exceptions=True)
    assert isinstance(forfeit, ladder.LadderOutcome) and forfeit.counted
    assert _refused_as_missing(saved)
    assert await _counts(pg, player_id) == (1, 0)     # one loss, by the start; the refused save wrote no game
    following = await ladder.get_session(player_id)
    assert following is not None and following.max_ply <= ladder.NO_PLAYER_MOVE_MAX_PLY   # the next game, untouched


async def test_a_failure_after_the_claim_puts_the_session_back_for_the_repeat(pg, started, monkeypatch):
    """A save that fails after it claimed the session and before its commit rolls back and returns the session, so the
    repeat of the save (task 41.44) still finds the game open and counts it once."""
    player_id, rung = started
    real = bots.product_metrics.record_event
    failures: list[int] = []

    async def fails_once(db, user_id, event):
        if not failures:
            failures.append(1)
            raise ConnectionError("lost")
        return await real(db, user_id, event)

    monkeypatch.setattr(bots.product_metrics, "record_event", fails_once)
    payload = _resignation(rung, "save-repeat-0001")
    with pytest.raises(ConnectionError):
        await _save(pg, player_id, payload)
    assert await ladder.get_session(player_id) is not None
    assert await _counts(pg, player_id) == (0, 0)
    first = await _save(pg, player_id, payload)
    assert first.ladder is not None and first.ladder.counted
    assert await _counts(pg, player_id) == (1, 1)
    assert (await _save(pg, player_id, payload)).game_id == first.game_id   # a later repeat answers the same game
    assert await _counts(pg, player_id) == (1, 1)


async def test_a_commit_whose_answer_was_lost_does_not_put_the_session_back(pg, started, monkeypatch):
    """Review of 39.232: COMMIT reached the server and only its acknowledgement was lost. The game is counted, so the
    session stays taken - put back, the next start would forfeit the counted game as a second result."""
    from sqlalchemy.ext.asyncio import AsyncSession

    player_id, rung = started
    real_commit = AsyncSession.commit

    async def committed_but_lost(self):
        await real_commit(self)
        raise ConnectionError("acknowledgement lost")

    monkeypatch.setattr(AsyncSession, "commit", committed_but_lost)
    with pytest.raises(ConnectionError):
        await _save(pg, player_id, _resignation(rung, "save-lost-ack-01"))
    monkeypatch.setattr(AsyncSession, "commit", real_commit)
    assert await _counts(pg, player_id) == (1, 1)
    assert await ladder.get_session(player_id) is None
    async with pg() as db:                               # the next start forfeits nothing
        assert await ladder.forfeit_abandoned(db, await db.get(User, player_id)) is None
    assert await _counts(pg, player_id) == (1, 1)


async def test_a_cancelled_save_still_puts_the_session_back(pg, started, monkeypatch):
    """Review of 39.232: a request cancelled after the claim (a shutdown, a timeout) gives the session back - the put-back
    is shielded, so the cancellation that is still pending does not cancel it too."""
    import anyio

    player_id, rung = started
    scope = anyio.CancelScope()

    async def cancelled_meanwhile(db, user_id, event):
        scope.cancel()
        await anyio.sleep(10)

    monkeypatch.setattr(bots.product_metrics, "record_event", cancelled_meanwhile)
    real_restore = ladder.restore_session

    async def waits_first(user_id, session):
        await anyio.sleep(0.01)          # a put-back that must wait before it sends (a pool connection, a reconnect)
        await real_restore(user_id, session)

    monkeypatch.setattr(ladder, "restore_session", waits_first)
    with scope:
        await _save(pg, player_id, _resignation(rung, "save-cancelled-1"))
    assert scope.cancelled_caught
    assert await ladder.get_session(player_id) is not None
    assert await _counts(pg, player_id) == (0, 0)


async def test_a_stale_tabs_save_does_not_count_its_game_against_the_newer_one(pg, started):
    """Task 39.237 (review of 39.232): tab A has game 1 open; tab B starts game 2 - the start forfeits game 1 as a loss and
    opens a session with the same opponent, colour and control; then tab A saves game 1. Matching only those, the save
    took game 2's session and counted game 1 a second time (two losses), and game 2 could no longer be saved. The save now
    names its game (the session_id of its start): the stale one is refused and game 2 stays open and counts once."""
    player_id, rung = started
    first = await ladder.get_session(player_id)
    async with pg() as db:                                       # tab B: POST /bots/ladder/start
        assert await ladder.forfeit_abandoned(db, await db.get(User, player_id)) is not None
    second = await ladder.open_session(player_id, rung, "white")
    assert first is not None and second.session_id != first.session_id
    assert await _counts(pg, player_id) == (1, 0)                # game 1: one loss, by the forfeit

    with pytest.raises(ApiError) as stale:                       # tab A saves game 1
        await _save(pg, player_id, _resignation(rung, "stale-tab-save-1", first.session_id))
    assert (stale.value.status_code, stale.value.code) == (409, "ladder_game_mismatch")
    assert await _counts(pg, player_id) == (1, 0)                # nothing counted, nothing archived
    assert (await ladder.get_session(player_id)).session_id == second.session_id

    saved = await _save(pg, player_id, _resignation(rung, "fresh-tab-save-1", second.session_id))
    assert saved.ladder is not None and saved.ladder.counted
    assert await _counts(pg, player_id) == (2, 1)                # game 2 counted once, by its own save

