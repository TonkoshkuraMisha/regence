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
from src.models.correspondence import CorrespondenceChallenge, CorrespondenceGame, CorrespondenceVacation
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


async def test_a_double_click_on_vacation_books_it_once(pg, monkeypatch):
    """
    Task 39.125: the player's row orders two bookings (FOR NO KEY UPDATE now, as FOR UPDATE before). Each booking is held
    after its lock at the vacation check until the other arrives (GATE_S): without the lock both see no vacation and
    book two. It also met, by chance, the order of clock readings (#1829): that case has its own deterministic test,
    tests/test_correspondence.py::test_a_booking_stamped_by_an_earlier_clock_still_sees_the_first_vacation.
    """
    async with pg() as db:
        player = User(username="tired_player", hashed_password="pw")
        db.add(player)
        await db.commit()
        player_id = player.id
    arrived: list[int] = []
    both = asyncio.Event()
    original = correspondence.vacation_until

    async def gated(db, user_id, now):
        arrived.append(user_id)
        if len(arrived) >= 2:
            both.set()
        try:
            await asyncio.wait_for(both.wait(), GATE_S)
        except TimeoutError:
            pass
        return await original(db, user_id, now)

    monkeypatch.setattr(correspondence, "vacation_until", gated)

    async def book() -> str:
        async with pg() as db:
            try:
                await correspondence.start_vacation(db, await db.get(User, player_id), 3)
                await db.commit()
                return "ok"
            except DomainError as refused:
                return refused.code

    assert sorted(await asyncio.gather(book(), book())) == ["ok", "vacation_active"]
    async with pg() as db:
        booked = await db.scalar(select(func.count(CorrespondenceVacation.id)).where(
            CorrespondenceVacation.user_id == player_id))
    assert booked == 1


async def test_a_booking_holding_the_player_does_not_keep_a_reference_to_them_waiting(pg, monkeypatch):
    """
    Task 39.125: while a booking holds the player's row, another transaction inserts a row that refers to the player (a
    challenge from them) - its foreign key check takes FOR KEY SHARE, which FOR UPDATE made wait until the booking
    committed (the half of a 40P01 cycle 39.111 met) and FOR NO KEY UPDATE does not.
    """
    async with pg() as db:
        player = User(username="busy_player", hashed_password="pw")
        db.add(player)
        await db.commit()
        player_id = player.id
    holding = asyncio.Event()
    release = asyncio.Event()
    original = correspondence.vacation_until

    async def hold(db, user_id, now):
        holding.set()
        await asyncio.wait_for(release.wait(), GATE_S * 10)
        return await original(db, user_id, now)

    monkeypatch.setattr(correspondence, "vacation_until", hold)

    async def book() -> None:
        async with pg() as db:
            await correspondence.start_vacation(db, await db.get(User, player_id), 2)
            await db.commit()

    booking = asyncio.create_task(book())
    try:
        await asyncio.wait_for(holding.wait(), GATE_S * 5)

        async def refer() -> None:
            async with pg() as db:
                db.add(CorrespondenceChallenge(from_id=player_id, to_id=None, days_per_move=3, color="random"))
                await db.commit()

        await asyncio.wait_for(refer(), GATE_S * 2)  # a TimeoutError here is the old FOR UPDATE wait
        assert not booking.done()
    finally:
        release.set()
        await booking  # awaited on every path, so a failure above leaves no task behind
