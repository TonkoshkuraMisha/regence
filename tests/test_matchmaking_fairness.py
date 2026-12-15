"""
Fair pairing (task 35.14): blocked players are never paired - not by auto-matching, not by accepting a lobby challenge,
not by an invitation link; a waiting challenge's rating window widens with its wait; colours come from the matchmaker's
own random source, so a seed repeats them.
"""

import random

import pytest

from src.models.social import Block
from src.models.user import User
from src.services.matchmaker import MatchmakingError, matchmaker
from src.services.matchmaking_rules import WIDEN_EVERY_S, WIDEN_MAX, WIDEN_STEP, widened

BLITZ = (180000, 0)


async def _users(db_session, *ratings: int) -> list[User]:
    users = [User(username=f"fair_{i}", hashed_password="pw", bullet_rating=r, blitz_rating=r, rapid_rating=r,
                  classical_rating=r) for i, r in enumerate(ratings)]
    db_session.add_all(users)
    await db_session.commit()
    return users


async def _block(db_session, blocker: User, blocked: User) -> None:
    db_session.add(Block(blocker_id=blocker.id, blocked_id=blocked.id))
    await db_session.commit()


# --- The widening rule --------------------------------------------------------------------------

def test_the_window_widens_step_by_step_and_stops_at_the_cap():
    assert widened((1400, 1600), 0, 10_000) == (1400, 1600)
    assert widened((1400, 1600), WIDEN_EVERY_S - 1, 10_000) == (1400, 1600)
    assert widened((1400, 1600), 3 * WIDEN_EVERY_S, 10_000) == (1400 - 3 * WIDEN_STEP, 1600 + 3 * WIDEN_STEP)
    assert widened((1400, 1600), 10_000, 10_000) == (1400 - WIDEN_MAX, 1600 + WIDEN_MAX)
    assert widened((100, 9_900), 10_000, 10_000) == (0, 10_000)


async def test_a_waiting_challenge_takes_a_farther_opponent_after_a_while(db_session, monkeypatch):
    challenger, newcomer = await _users(db_session, 1500, 1800)
    now = [1_000_000.0]
    monkeypatch.setattr(matchmaker, "clock", lambda: now[0])
    # The challenger asks for 1400-1600; the newcomer (1800) accepts anyone.
    assert await matchmaker.join_queue(challenger.id, "c", 1500, *BLITZ, 1400, 1600, db=db_session) is None
    with pytest.raises(MatchmakingError) as early:
        await matchmaker.accept_challenge(challenger.id, newcomer.id, None, db=db_session)
    assert early.value.code == "rating_out_of_range"
    now[0] += 4 * WIDEN_EVERY_S          # +200 on each side: 1200-1800
    game_id = await matchmaker.join_queue(newcomer.id, "n", 1800, *BLITZ, 0, 10_000, db=db_session)
    assert game_id is not None


# --- Blocks -----------------------------------------------------------------------------------

async def test_auto_matching_skips_a_blocked_challenge(db_session):
    a, b = await _users(db_session, 1500, 1500)
    await _block(db_session, a, b)
    assert await matchmaker.join_queue(a.id, "a", 1500, *BLITZ, db=db_session) is None
    # b would match a perfectly, but they are blocked: b publishes its own challenge instead.
    assert await matchmaker.join_queue(b.id, "b", 1500, *BLITZ, db=db_session) is None


async def test_accepting_a_blocked_players_challenge_is_refused(db_session):
    a, b = await _users(db_session, 1500, 1500)
    await _block(db_session, b, a)
    await matchmaker.join_queue(a.id, "a", 1500, *BLITZ, db=db_session)
    with pytest.raises(MatchmakingError) as refused:
        await matchmaker.accept_challenge(a.id, b.id, None, db=db_session)
    assert refused.value.code == "contact_you_blocked"   # b blocked a: b is told so, and how to undo it (46.8)


async def test_an_invitation_link_is_closed_between_blocked_players_and_kept_for_others(db_session):
    a, b, c = await _users(db_session, 1500, 1500, 1500)
    await _block(db_session, a, b)
    invite = await matchmaker.create_private_invite(a.id, "a", 1500, *BLITZ)
    with pytest.raises(MatchmakingError) as refused:
        await matchmaker.start_game_from_invite(invite["code"], b.id, None, db=db_session)
    assert refused.value.code == "challenge_closed"
    assert await matchmaker.get_private_invite(invite["code"]) is not None   # still open for someone else
    started = await matchmaker.start_game_from_invite(invite["code"], c.id, None, db=db_session)
    assert started["game_id"]


# --- Colours ----------------------------------------------------------------------------------

async def test_a_seed_repeats_the_colours(monkeypatch):
    async def colours() -> list[int]:
        monkeypatch.setattr(matchmaker, "rng", random.Random(7))
        whites = []
        for _ in range(6):
            invite = await matchmaker.create_private_invite(1, "a", 1500, *BLITZ)
            whites.append((await matchmaker.accept_private_invite(invite["code"], 2))["white_id"])
        return whites

    first = await colours()
    assert first == await colours() and set(first) == {1, 2}
