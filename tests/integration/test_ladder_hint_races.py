"""
The "with a hint" mark of a ladder or tournament game on a real Redis (task 39.54, cold audit 09.12): an engine
analysis request and a bot move request of the same player at once used to read the session, change their copy and
write the whole session back - the move request, read before the analysis wrote its mark, erased it, and the game
counted for the ladder and the tournament rating. Now every change is one WATCH/MULTI (ladder._update). A gate holds
each caller's first read (ladder._watched) until the other has read too (up to GATE_S), so both race on the same
version; the in-memory Redis of the unit tests cannot prove what a real server's WATCH does.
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


async def test_a_move_request_racing_an_analysis_keeps_the_hint_mark(real_redis, gate):
    await ladder.open_session(PLAYER_ID, RUNG, "white")
    board = chess.Board()
    board.push_san("e4")                     # the bot (Black) is asked for its reply: a legal, growing ply
    await asyncio.gather(ladder.note_analysis(PLAYER_ID), ladder.note_bot_move_request(PLAYER_ID, board, RUNG))
    session = await ladder.get_session(PLAYER_ID)
    assert session is not None
    assert session.assisted == "engine_analysis"
    assert session.max_ply == 1              # the move request's own change survived too


async def test_parallel_requests_never_lose_the_mark_silently(real_redis):
    await ladder.open_session(PLAYER_ID, RUNG, "white")
    board = chess.Board()
    bot_turns = []
    for san in ("e4", "e5", "Nf3", "Nc6", "Bc4", "Bc5"):
        board.push_san(san)
        if board.turn == chess.BLACK:
            bot_turns.append(board.copy())
    calls = [ladder.note_bot_move_request(PLAYER_ID, b, RUNG) for b in bot_turns] + [ladder.note_analysis(PLAYER_ID)]
    results = await asyncio.gather(*calls, return_exceptions=True)
    # A request that kept losing the race is refused (fail closed), never served without its change.
    assert all(r is None or isinstance(r, ladder.FairSessionBusyError) for r in results)
    session = await ladder.get_session(PLAYER_ID)
    assert session is not None
    assert isinstance(results[-1], ladder.FairSessionBusyError) or session.assisted is not None
