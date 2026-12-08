"""
Accepting a correspondence challenge on a real PostgreSQL (task 45.4, finding B-1 of the second cold pass of 08.12.2026):
two players accepting one open challenge at once, or one player double-clicking, start exactly one game - the challenge
row is locked before it is checked and deleted (correspondence.accept), so the second caller finds it gone. SQLite does
not enforce FOR UPDATE, so only this test proves it.

A gate makes the race certain: each accept waits (up to GATE_S) at its block check until the other one has read the
challenge too. With the row lock the second accept never reaches the gate before the first commits - the first waits
out the gate alone, and the second then finds the challenge gone.
"""

import asyncio
import os

import pytest
from sqlalchemy import func, select

from src.core.errors import DomainError
from src.models.correspondence import CorrespondenceChallenge, CorrespondenceGame
from src.models.user import User
from src.services import correspondence

pytestmark = [
    pytest.mark.integration,
    pytest.mark.skipif(not os.getenv("TEST_DATABASE_URL"), reason="TEST_DATABASE_URL not set (real PostgreSQL required)"),
]

# How long an accept waits at the gate for the other one: long enough for both to arrive without the lock, short
# enough that the locked run (where the other never arrives in time) stays quick.
GATE_S = 1.0


@pytest.fixture
def gate(monkeypatch):
    """Holds each accept at its block check until two have arrived (or GATE_S passed)."""
    arrived: list[int] = []
    both = asyncio.Event()
    original = correspondence._ensure_not_blocked

    async def gated(db, first_id: int, second_id: int) -> None:
        arrived.append(second_id)
        if len(arrived) >= 2:
            both.set()
        try:
            await asyncio.wait_for(both.wait(), GATE_S)
        except TimeoutError:
            pass
        await original(db, first_id, second_id)

    monkeypatch.setattr(correspondence, "_ensure_not_blocked", gated)


async def _setup(pg, acceptors: int) -> tuple[int, list[int]]:
    async with pg() as db:
        author = User(username="race_author", hashed_password="pw")
        players = [User(username=f"race_acceptor_{i}", hashed_password="pw") for i in range(acceptors)]
        db.add_all([author, *players])
        await db.commit()
        challenge = CorrespondenceChallenge(from_id=author.id, to_id=None, days_per_move=3, color="random")
        db.add(challenge)
        await db.commit()
        return challenge.id, [p.id for p in players]


async def _accept(pg, user_id: int, challenge_id: int) -> str:
    async with pg() as db:
        try:
            await correspondence.accept(db, await db.get(User, user_id), challenge_id)
            return "accepted"
        except DomainError as refused:
            return refused.code


async def _games(pg) -> int:
    async with pg() as db:
        return int(await db.scalar(select(func.count(CorrespondenceGame.id))) or 0)


async def test_two_players_accepting_one_open_challenge_start_one_game(pg, gate):
    challenge_id, players = await _setup(pg, 2)
    outcomes = await asyncio.gather(*(_accept(pg, player, challenge_id) for player in players))
    assert sorted(outcomes) == ["accepted", "challenge_gone"]
    assert await _games(pg) == 1


async def test_a_double_click_on_accept_starts_one_game(pg, gate):
    challenge_id, (player,) = await _setup(pg, 1)
    outcomes = await asyncio.gather(_accept(pg, player, challenge_id), _accept(pg, player, challenge_id))
    assert sorted(outcomes) == ["accepted", "challenge_gone"]
    assert await _games(pg) == 1


async def _withdraw(pg, user_id: int, challenge_id: int) -> str:
    async with pg() as db:
        try:
            await correspondence.withdraw(db, await db.get(User, user_id), challenge_id)
            return "withdrawn"
        except DomainError as refused:
            return refused.code


async def test_an_accept_racing_a_withdrawal_never_both_succeed(pg, gate):
    challenge_id, (player,) = await _setup(pg, 1)
    async with pg() as db:
        author_id = await db.scalar(select(User.id).where(User.username == "race_author"))
    accepted, withdrawn = await asyncio.gather(_accept(pg, player, challenge_id), _withdraw(pg, author_id, challenge_id))
    assert sorted((accepted, withdrawn)) in (["accepted", "challenge_gone"], ["challenge_gone", "withdrawn"])
    assert await _games(pg) == (1 if accepted == "accepted" else 0)
