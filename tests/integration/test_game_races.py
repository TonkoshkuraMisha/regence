# --- FILE: tests/integration/test_game_races.py ---
"""
Task 35.12: races inside a game on a real Redis (WATCH/MULTI, not the in-memory mock): two moves for one half-move,
a move against a resignation, a move against accepting a draw, and two copies of one resignation or one accepted draw (a
copy the client sends again on its next socket, task 39.188). Whatever order the server picks, exactly one of the
competing actions wins and the game state stays consistent. Each race is repeated on fresh games so both orders occur.

Run with TEST_DATABASE_URL and TEST_REDIS_URL (tests/integration/conftest.py); CI runs them with the race tests.
"""

import asyncio
import os

import pytest

from src.models.game_outcome import Termination
from src.services.game_state import state_manager
from tests.state_setup import set_state_fields

pytestmark = [
    pytest.mark.integration,
    pytest.mark.skipif(not (os.getenv("TEST_DATABASE_URL") and os.getenv("TEST_REDIS_URL")),
                       reason="TEST_DATABASE_URL / TEST_REDIS_URL not set (real PostgreSQL and Redis required)"),
]

WHITE, BLACK = 7101, 7102
# Each race is run on this many fresh games, so that both orders of the two actions show up.
ROUNDS = 20


async def _game(game_id: int) -> None:
    await state_manager.initialize_game(game_id, WHITE, BLACK, 180_000, 0)


@pytest.mark.parametrize("with_version", [True, False])
async def test_two_moves_for_one_half_move_apply_once(real_redis, with_version):
    for round_ in range(ROUNDS):
        game_id = 7000 + round_
        await _game(game_id)
        version = 0 if with_version else None
        results = await asyncio.gather(
            state_manager.process_atomic_move(game_id, WHITE, f"a{round_}", "e2e4", expected_version=version),
            state_manager.process_atomic_move(game_id, WHITE, f"b{round_}", "d2d4", expected_version=version),
        )
        assert sorted(r["status"] for r in results) == ["error", "success"]
        refused = next(r for r in results if r["status"] == "error")
        assert refused["reason"] in ("version_mismatch", "not_your_turn")
        state = await state_manager.get_game_state(game_id)
        assert int(state["state_version"]) == 1
        assert len(state["moves_uci"].split()) == 1


async def test_a_round_trip_racing_the_clearing_never_leaves_a_stub(real_redis):
    """
    Task 39.10 on real Redis: record_rtt and clear_game_state run together; whatever the order, the game's hash is
    either gone or complete - never a one-field stub without a TTL.
    """
    for round_ in range(ROUNDS):
        game_id = 7300 + round_
        await _game(game_id)
        await asyncio.gather(state_manager.record_rtt(game_id, WHITE, 80), state_manager.clear_game_state(game_id))
        key = state_manager._get_key(game_id)
        state = await state_manager.redis.hgetall(key)
        assert not state or "white_id" in state, state


async def test_move_against_resignation_one_order_wins(real_redis):
    for round_ in range(ROUNDS):
        game_id = 7100 + round_
        await _game(game_id)
        move, claim = await asyncio.gather(
            state_manager.process_atomic_move(game_id, WHITE, f"m{round_}", "e2e4"),
            state_manager.claim_game_end(game_id, "0-1", Termination.RESIGNATION),
        )
        assert claim is not None                       # a resignation always ends a game in progress
        assert move["status"] == "success" or move["reason"] == "game_inactive"
        state = await state_manager.get_game_state(game_id)
        assert state["status"] != "in_progress" and state["termination"] == Termination.RESIGNATION
        # The move is in the record exactly when it was accepted.
        assert (state.get("moves_uci") or "").split() == (["e2e4"] if move["status"] == "success" else [])


async def test_move_against_accepting_a_draw_exactly_one_wins(real_redis):
    def offer_still_there(fresh: dict) -> bool:
        return str(fresh.get("draw_offer") or "") == str(BLACK)

    for round_ in range(ROUNDS):
        game_id = 7200 + round_
        await _game(game_id)
        await real_redis.hset(state_manager._get_key(game_id), "draw_offer", str(BLACK))  # Black offered a draw
        move, claim = await asyncio.gather(
            state_manager.process_atomic_move(game_id, WHITE, f"d{round_}", "e2e4"),   # the reply removes the offer
            state_manager.claim_game_end(game_id, "1/2-1/2", Termination.DRAW_AGREEMENT, guard=offer_still_there),
        )
        assert (move["status"] == "success") != (claim is not None)
        state = await state_manager.get_game_state(game_id)
        if claim is not None:
            assert move["reason"] == "game_inactive" and state["result"] == "1/2-1/2"
        else:
            assert state["status"] == "in_progress" and not state.get("draw_offer")


async def test_every_accepted_move_has_exactly_one_telemetry_row(real_redis):
    """
    Task 39.19 on real Redis: the telemetry row is part of the move's MULTI, so two competing moves for one half-move
    and a resent command leave exactly one row per accepted move - never a move without its row.
    """
    for round_ in range(ROUNDS):
        game_id = 7400 + round_
        await _game(game_id)
        results = await asyncio.gather(
            state_manager.process_atomic_move(game_id, WHITE, f"x{round_}", "e2e4", client_facts={"time_taken_ms": 10}),
            state_manager.process_atomic_move(game_id, WHITE, f"y{round_}", "d2d4", client_facts={"time_taken_ms": 10}),
            state_manager.process_atomic_move(game_id, WHITE, f"x{round_}", "e2e4", client_facts={"time_taken_ms": 10}),
        )
        accepted = [r for r in results if r["status"] == "success"]
        rows = (await state_manager.read_finished_game(game_id))[1]
        assert len(accepted) == 1 and len(rows) == 1
        assert rows[0]["notation"] == accepted[0]["move_data"]["uci"]


async def test_a_move_against_the_flag_one_end_and_no_move_after_it(real_redis):
    """
    Launch gate G-5, move vs flag: White's flag fell (past the lag grace) and White's move reaches the server at the
    moment the timeout loop captures the end. Whichever runs first, the game ends once, on time, 0-1, and the late move
    is not in the record - the move path flags it itself or finds the game closed.
    """
    from src.services.game_state import LAG_PER_MOVE_MS, PENDING_FINISH_KEY, evaluate_clock_expiry

    for round_ in range(ROUNDS):
        game_id = 7500 + round_
        await _game(game_id)
        now = state_manager.clock.now_ms()
        await set_state_fields(game_id, {
            "white_time_ms": 1000, "last_move_at": now - 1000 - LAG_PER_MOVE_MS - 500})
        state = await state_manager.get_game_state(game_id)
        decision = evaluate_clock_expiry(state, now)
        assert decision is not None
        result, _winner, reason = decision

        def still_expired(fresh, at=now, expected=decision) -> bool:
            return evaluate_clock_expiry(fresh, at) == expected

        move, claim = await asyncio.gather(
            state_manager.process_atomic_move(game_id, WHITE, f"late{round_}", "e2e4"),
            state_manager.claim_game_end(game_id, result, reason, guard=still_expired),
        )
        # Exactly one side captured the end: the timeout claim, or the move path's own flag.
        move_flagged = move["status"] == "game_over"
        assert move_flagged != (claim is not None)
        assert move_flagged or move["reason"] == "game_inactive"
        final = await state_manager.get_game_state(game_id)
        assert (final["status"], final["result"], final["termination"]) == ("completed", "0-1", reason)
        assert not (final.get("moves_uci") or "").split()
        assert await state_manager.redis.zscore(PENDING_FINISH_KEY, str(game_id)) is not None


async def test_two_copies_of_a_resignation_end_the_game_once(real_redis):
    """Task 39.188 (S7): the first copy and the one sent again on the next socket race - one claim, one result."""
    for round_ in range(ROUNDS):
        game_id = 7400 + round_
        await _game(game_id)
        claims = await asyncio.gather(
            state_manager.claim_game_end(game_id, "0-1", Termination.RESIGNATION),
            state_manager.claim_game_end(game_id, "0-1", Termination.RESIGNATION),
        )
        assert sum(claim is not None for claim in claims) == 1
        state = await state_manager.get_game_state(game_id)
        assert state["status"] != "in_progress" and state["termination"] == Termination.RESIGNATION


async def test_two_copies_of_an_accepted_draw_end_the_game_once(real_redis):
    """Task 39.188 (S7): two copies of accept_draw, each re-checking the offer (websockets._accept_draw) - one claim."""
    def offer_still_there(fresh: dict) -> bool:
        return str(fresh.get("draw_offer") or "") == str(BLACK)

    for round_ in range(ROUNDS):
        game_id = 7500 + round_
        await _game(game_id)
        await real_redis.hset(state_manager._get_key(game_id), "draw_offer", str(BLACK))   # Black offered a draw
        claims = await asyncio.gather(
            state_manager.claim_game_end(game_id, "1/2-1/2", Termination.DRAW_AGREEMENT, guard=offer_still_there),
            state_manager.claim_game_end(game_id, "1/2-1/2", Termination.DRAW_AGREEMENT, guard=offer_still_there),
        )
        assert sum(claim is not None for claim in claims) == 1
        state = await state_manager.get_game_state(game_id)
        assert state["result"] == "1/2-1/2" and state["termination"] == Termination.DRAW_AGREEMENT
