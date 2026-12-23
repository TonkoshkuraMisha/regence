"""
Simuls on a real PostgreSQL (task 45.5, finding B-2 of the second cold pass of 08.12.2026). Every change of one simul -
join, leave, start, cancel - takes the simul's row lock, and opening one takes the host's row lock, so:
- a double click on Start creates every board once (it used to create them twice and double the host's score);
- a join racing the start either gets a board or is refused - never an entry without a board;
- two joins for the last place: one gets it;
- two "open a simul" at once: one simul, the other answer simul_limit;
- the host's end racing a player's resignation (task 45.17 B-6): both lock the board, then the simul, so neither waits
  on the other in a circle - the board keeps whichever ending came first and the simul ends once;
- a double click on "End the simul": one ends it, the other answers simul_not_running;
- the last two boards ending at once (task 39.144): each counted the other as still played, and neither closed the
  simul - the closer locks the simul before it counts, so the second counts the first one's board as ended;
- the host's end racing two resignations at once: finish raises the closers' lock on the simul to FOR UPDATE while
  they may be ending their boards - no deadlock, every board ends once, the simul once.
SQLite does not enforce FOR UPDATE, so only these tests prove it. A gate holds each caller after its read until the other
has read too (up to GATE_S): without the lock both act on the same stale read; with it the second never reaches the gate
in time and then reads the first one's result.
"""

import asyncio
import os

import pytest
from sqlalchemy import func, select

from src.core.errors import DomainError
from src.models.correspondence import CorrespondenceGame, Simul, SimulEntry
from src.models.user import User
from src.services import correspondence, simuls

pytestmark = [
    pytest.mark.integration,
    pytest.mark.skipif(not os.getenv("TEST_DATABASE_URL"), reason="TEST_DATABASE_URL not set (real PostgreSQL required)"),
]

# How long a caller waits at the gate for the other: long enough for both to arrive without the lock, short enough that
# the locked run stays quick.
GATE_S = 1.0


def _gate(monkeypatch, name: str, module=simuls) -> None:
    """Hold each caller of <module>.<name> after it returns until two callers have arrived (or GATE_S passed)."""
    arrived: list[int] = []
    both = asyncio.Event()
    original = getattr(module, name)

    async def gated(*args, **kwargs):
        result = await original(*args, **kwargs)
        arrived.append(1)
        if len(arrived) >= 2:
            both.set()
        try:
            await asyncio.wait_for(both.wait(), GATE_S)
        except TimeoutError:
            pass
        return result

    monkeypatch.setattr(module, name, gated)


async def _users(pg, *names: str) -> list[int]:
    async with pg() as db:
        users = [User(username=name, hashed_password="pw") for name in names]
        db.add_all(users)
        await db.commit()
        return [u.id for u in users]


async def _open(pg, host_id: int, boards: int, entrants: list[int]) -> int:
    async with pg() as db:
        simul = Simul(host_id=host_id, host_color="white", max_boards=boards, status="open")
        db.add(simul)
        await db.commit()
        db.add_all([SimulEntry(simul_id=simul.id, user_id=uid) for uid in entrants])
        await db.commit()
        return simul.id


async def _call(pg, action, user_id: int, *args, **kwargs) -> str:
    async with pg() as db:
        try:
            await action(db, await db.get(User, user_id), *args, **kwargs)
            return "ok"
        except DomainError as refused:
            return refused.code


async def _count(pg, column) -> int:
    async with pg() as db:
        return int(await db.scalar(select(func.count(column))) or 0)


async def test_a_double_click_on_start_creates_every_board_once(pg, monkeypatch):
    _gate(monkeypatch, "_entries")
    host, a, b = await _users(pg, "simul_host", "simul_a", "simul_b")
    simul_id = await _open(pg, host, 5, [a, b])
    outcomes = await asyncio.gather(_call(pg, simuls.start, host, simul_id), _call(pg, simuls.start, host, simul_id))
    assert sorted(outcomes) == ["ok", "simul_not_open"]
    assert await _count(pg, CorrespondenceGame.id) == 2


async def test_a_join_racing_the_start_gets_a_board_or_is_refused(pg, monkeypatch):
    _gate(monkeypatch, "_entries")
    host, a, late = await _users(pg, "simul_host", "simul_a", "simul_late")
    simul_id = await _open(pg, host, 5, [a])
    started, joined = await asyncio.gather(_call(pg, simuls.start, host, simul_id),
                                           _call(pg, simuls.join, late, simul_id))
    assert started == "ok" and joined in ("ok", "simul_not_open")
    async with pg() as db:
        entries = await db.scalar(select(func.count(SimulEntry.id)).where(SimulEntry.simul_id == simul_id))
        boards = await db.scalar(select(func.count(CorrespondenceGame.id)).where(CorrespondenceGame.simul_id == simul_id))
    assert entries == boards == (2 if joined == "ok" else 1)


async def test_two_joins_for_the_last_place_one_gets_it(pg, monkeypatch):
    _gate(monkeypatch, "_entries")
    host, a, b, c = await _users(pg, "simul_host", "simul_a", "simul_b", "simul_c")
    simul_id = await _open(pg, host, 2, [a])
    outcomes = await asyncio.gather(_call(pg, simuls.join, b, simul_id), _call(pg, simuls.join, c, simul_id))
    assert sorted(outcomes) == ["ok", "simul_full"]
    assert await _count(pg, SimulEntry.id) == 2


async def test_opening_two_simuls_at_once_opens_one(pg, monkeypatch):
    _gate(monkeypatch, "_open_simul_of")
    (host,) = await _users(pg, "simul_host")
    outcomes = await asyncio.gather(_call(pg, simuls.create, host, boards=4, host_color="white"),
                                    _call(pg, simuls.create, host, boards=4, host_color="black"))
    assert sorted(outcomes) == ["ok", "simul_limit"]
    assert await _count(pg, Simul.id) == 1


async def _running(pg, host_id: int, players: list[int]) -> tuple[int, list[int]]:
    """A started simul of the host against the players: its id and its boards' ids."""
    simul_id = await _open(pg, host_id, len(players) + 1, players)
    assert await _call(pg, simuls.start, host_id, simul_id) == "ok"
    async with pg() as db:
        boards = (await db.execute(select(CorrespondenceGame.id).where(CorrespondenceGame.simul_id == simul_id)
                                   .order_by(CorrespondenceGame.id))).scalars().all()
    return simul_id, list(boards)


async def test_the_end_racing_a_resignation_neither_deadlocks_nor_ends_twice(pg):
    host, a, b = await _users(pg, "simul_host", "simul_a", "simul_b")
    simul_id, boards = await _running(pg, host, [a, b])
    ended, resigned = await asyncio.gather(_call(pg, simuls.finish, host, simul_id),
                                           _call(pg, correspondence.resign, a, boards[0]))
    assert ended == "ok" and resigned in ("ok", "game_not_in_progress")
    async with pg() as db:
        rows = {g.id: g for g in (await db.execute(select(CorrespondenceGame)
                                                    .where(CorrespondenceGame.simul_id == simul_id))).scalars()}
        simul = await db.get(Simul, simul_id)
    assert all(g.status == "finished" and g.game_id is not None for g in rows.values())
    assert rows[boards[1]].result == "1/2-1/2" and rows[boards[1]].termination == "adjudication"
    first = rows[boards[0]]
    assert (first.result, first.termination) == (("1-0", "resignation") if resigned == "ok" else ("1/2-1/2", "adjudication"))
    assert simul.status == "finished" and simul.finished_at is not None


async def test_the_last_two_boards_ending_at_once_close_the_simul(pg, monkeypatch):
    # Task 39.144: each closer counted the other board as still played (it had not committed yet), so the simul stayed
    # "running" for good and its host was refused a new one (simul_limit) until he ended it by hand.
    _gate(monkeypatch, "_close_simul_if_done", module=correspondence)
    host, a, b = await _users(pg, "simul_host", "simul_a", "simul_b")
    simul_id, boards = await _running(pg, host, [a, b])
    outcomes = await asyncio.gather(_call(pg, correspondence.resign, a, boards[0]),
                                    _call(pg, correspondence.resign, b, boards[1]))
    assert outcomes == ["ok", "ok"]
    async with pg() as db:
        simul = await db.get(Simul, simul_id)
    assert simul.status == "finished" and simul.finished_at is not None
    assert await _call(pg, simuls.create, host, boards=4, host_color="white") == "ok"   # the next one opens at once


async def test_the_end_racing_two_resignations_ends_every_board_once(pg):
    host, a, b, c = await _users(pg, "simul_host", "simul_a", "simul_b", "simul_c")
    simul_id, boards = await _running(pg, host, [a, b, c])
    ended, first, second = await asyncio.gather(_call(pg, simuls.finish, host, simul_id),
                                                _call(pg, correspondence.resign, a, boards[0]),
                                                _call(pg, correspondence.resign, b, boards[1]))
    assert ended == "ok" and {first, second} <= {"ok", "game_not_in_progress"}
    async with pg() as db:
        rows = {g.id: g for g in (await db.execute(select(CorrespondenceGame)
                                                    .where(CorrespondenceGame.simul_id == simul_id))).scalars()}
        simul = await db.get(Simul, simul_id)
    assert all(g.status == "finished" and g.game_id is not None for g in rows.values())
    assert rows[boards[2]].termination == "adjudication"
    for outcome, board in ((first, boards[0]), (second, boards[1])):
        assert rows[board].termination == ("resignation" if outcome == "ok" else "adjudication")
    assert simul.status == "finished" and simul.finished_at is not None


async def test_a_double_click_on_end_ends_the_simul_once(pg):
    host, a = await _users(pg, "simul_host", "simul_a")
    simul_id, _ = await _running(pg, host, [a])
    outcomes = await asyncio.gather(_call(pg, simuls.finish, host, simul_id), _call(pg, simuls.finish, host, simul_id))
    assert sorted(outcomes) == ["ok", "simul_not_running"]
    async with pg() as db:
        archived = await db.scalar(select(func.count(CorrespondenceGame.game_id))
                                   .where(CorrespondenceGame.simul_id == simul_id))
    assert archived == 1
