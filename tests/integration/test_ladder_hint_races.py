"""
The "with a hint" mark of a ladder or tournament game on a real Redis (task 39.54, cold audit 09.12): an engine
analysis request and a bot move request of the same player at once used to read the session, change their copy and
write the whole session back - the move request, read before the analysis wrote its mark, erased it, and the game
counted for the ladder and the tournament rating. Now every change is one WATCH/MULTI (ladder._update). A gate holds
each caller's first read (ladder._watched) until the other has read too (up to GATE_S; the test asserts they met), so
both race on the same version; the in-memory Redis of the unit tests cannot prove what a real server's WATCH does. With
the write made non-atomic the first test fails (checked by hand on 09.12: one change is lost). The same WATCH/MULTI
(ladder._apply) takes a closed game's tournament session back (task 39.153): a session another start writes between the
read and the removal stays; a cancel before the first move checks its game under its own WATCH the same way (task
39.156; a ladder game by its session id, task 39.158).
"""

import asyncio
import os

import chess
import pytest

from src.services import ladder

pytestmark = [
    pytest.mark.integration,
    pytest.mark.skipif(not os.getenv("TEST_REDIS_URL"), reason="TEST_REDIS_URL not set (a real Redis is required)"),
]

GATE_S = 1.0
PLAYER_ID = 4242
RUNG = "archetype:rusher"


@pytest.fixture
def gate(monkeypatch):
    """Holds the first two reads of the ladder session until both have happened (or GATE_S passed)."""
    reads: list[int] = []
    both = asyncio.Event()
    original = ladder._watched

    async def gated(pipe, key):
        raw = await original(pipe, key)
        if key.startswith("ladder:") and len(reads) < 2:
            reads.append(1)
            if len(reads) == 2:
                both.set()
            try:
                await asyncio.wait_for(both.wait(), GATE_S)
            except TimeoutError:
                pass
        return raw

    monkeypatch.setattr(ladder, "_watched", gated)
    return both


async def test_a_move_request_racing_an_analysis_keeps_the_hint_mark(real_redis, gate):
    await ladder.open_session(PLAYER_ID, RUNG, "white")
    board = chess.Board()
    board.push_san("e4")                     # the bot (Black) is asked for its reply: a legal, growing ply
    await asyncio.gather(ladder.note_analysis(PLAYER_ID), ladder.note_bot_move_request(PLAYER_ID, board, RUNG))
    assert gate.is_set(), "the two reads did not meet: the race was not exercised"
    session = await ladder.get_session(PLAYER_ID)
    assert session is not None
    assert session.assisted == "engine_analysis"
    assert session.max_ply == 1              # the move request's own change survived too


async def test_parallel_requests_never_lose_the_mark_silently(real_redis):
    await ladder.open_session(PLAYER_ID, RUNG, "white")
    board = chess.Board()
    board.push_san("e4")
    # One move request (it cannot be a takeback) and several analyses at once: only an analysis can set the mark.
    calls = [ladder.note_bot_move_request(PLAYER_ID, board, RUNG)] + [ladder.note_analysis(PLAYER_ID) for _ in range(6)]
    results = await asyncio.gather(*calls, return_exceptions=True)
    # A request that kept losing the race is refused (fail closed), never served without its change.
    assert all(r is None or isinstance(r, ladder.FairSessionBusyError) for r in results)
    session = await ladder.get_session(PLAYER_ID)
    assert session is not None
    if any(r is None for r in results[1:]):
        assert session.assisted == "engine_analysis"
    if results[0] is None:
        assert session.max_ply == 1


async def test_taking_back_a_game_session_never_removes_one_written_meanwhile(real_redis, monkeypatch):
    # Task 39.153: a start whose game closed takes back its own session only. A start of another game writing the
    # session between the read and the removal keeps it: the removal is one WATCH/MULTI on the key (ladder._apply).
    await ladder.open_session(PLAYER_ID, RUNG, "white", scope="tournament", tournament_game_id=1)
    original, written = ladder._watched, []

    async def written_after_the_read(pipe, key):
        raw = await original(pipe, key)
        if not written:
            written.append(1)
            await ladder.open_session(PLAYER_ID, RUNG, "black", scope="tournament", tournament_game_id=2)
        return raw

    monkeypatch.setattr(ladder, "_watched", written_after_the_read)
    assert await ladder.clear_game_session(PLAYER_ID, {1}) is False
    session = await ladder.get_session(PLAYER_ID, "tournament")
    assert written and session is not None and session.tournament_game_id == 2


async def test_a_cancel_never_removes_a_session_written_meanwhile(real_redis, monkeypatch):
    # Task 39.156: a cancel checks its game under the same WATCH it removes under. A start of another game writing the
    # session between the read and the removal keeps it: the WATCH fails, and the fresh read finds another game's.
    await ladder.open_session(PLAYER_ID, RUNG, "white", scope="tournament", tournament_game_id=1)
    original, written = ladder._watched, []

    async def written_after_the_read(pipe, key):
        raw = await original(pipe, key)
        if not written:
            written.append(1)
            await ladder.open_session(PLAYER_ID, RUNG, "black", scope="tournament", tournament_game_id=2)
        return raw

    monkeypatch.setattr(ladder, "_watched", written_after_the_read)
    assert await ladder.abort_unstarted(PLAYER_ID, "tournament", tournament_game_id=1) is None
    session = await ladder.get_session(PLAYER_ID, "tournament")
    assert written and session is not None and session.tournament_game_id == 2


async def test_a_ladder_cancel_never_removes_the_session_of_a_game_started_meanwhile(real_redis, monkeypatch):
    # Task 39.158: the ladder cancel names its game by the session id. A start of another game (another tab) writing the
    # session between the cancel's read and its removal keeps it: the WATCH fails, the fresh read finds another id.
    first = await ladder.open_session(PLAYER_ID, RUNG, "white")
    original, second = ladder._watched, []

    async def written_after_the_read(pipe, key):
        raw = await original(pipe, key)
        if not second:
            second.append(await ladder.open_session(PLAYER_ID, RUNG, "black"))
        return raw

    monkeypatch.setattr(ladder, "_watched", written_after_the_read)
    assert await ladder.abort_unstarted(PLAYER_ID, session_id=first.session_id) is None
    session = await ladder.get_session(PLAYER_ID)
    assert second and session is not None and session.session_id == second[0].session_id
