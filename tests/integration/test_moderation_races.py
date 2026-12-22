"""
Two moderators deciding one request at the same moment, on a real PostgreSQL (task 45.16, the second cold pass:
"resolve without a lock"). moderation.resolve read the request, checked that it is still open and applied the decision
- two moderators at once both passed the check, so a cheater mark compensated the victims and notified everyone twice
and the audit log had two decisions for one request. The request row is locked first now: the second waits and finds
it closed. SQLite does not enforce FOR UPDATE, so only this test proves it. A gate holds each caller after the check
until the other has passed it too (up to GATE_S): without the lock both get there.
"""

import asyncio
import os
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import func, select

from src.core.errors import DomainError
from src.models.arena import Arena, ArenaAward, ArenaPlayer
from src.models.game import Game, GameStatus
from src.models.moderation import ModerationLogEntry, Report
from src.models.rating_history import RatingHistory
from src.models.social import Notification
from src.models.user import User
from src.services import arena_awards, moderation, rating_ledger
from tests.moderators import ACTING_MODERATOR

pytestmark = [
    pytest.mark.integration,
    pytest.mark.skipif(not os.getenv("TEST_DATABASE_URL"), reason="TEST_DATABASE_URL not set (real PostgreSQL required)"),
]

GATE_S = 1.0
LOCK_WAIT_S = 10.0     # how long a test waits to see the competing session queued on a lock
LOCK_POLL_S = 0.05


async def _another_waits_on_a_lock(pg) -> bool:
    """Whether another session of this database is queued on a lock within LOCK_WAIT_S (pg_stat_activity)."""
    from sqlalchemy import text

    async with pg() as probe:
        for _ in range(int(LOCK_WAIT_S / LOCK_POLL_S)):
            if await probe.scalar(text("SELECT count(*) FROM pg_stat_activity WHERE wait_event_type = 'Lock' "
                                       "AND datname = current_database()")):
                return True
            await asyncio.sleep(LOCK_POLL_S)
    return False


async def test_two_moderators_deciding_one_request_apply_it_once(pg, monkeypatch):
    async with pg() as db:
        first = User(username="mod_first", hashed_password="x", **ACTING_MODERATOR)
        second = User(username="mod_second", hashed_password="x", **ACTING_MODERATOR)
        suspect = User(username="suspect", hashed_password="x")
        db.add_all([first, second, suspect])
        await db.commit()
        item = Report(kind="cheat_review", reporter_id=None, target_id=suspect.id, reason="auto")
        db.add(item)
        await db.commit()
        report_id, moderators = item.id, (first.id, second.id)

    arrived: list[int] = []
    both = asyncio.Event()
    real = rating_ledger.compensate_cheater_victims

    async def gated(db, cheater_id):
        arrived.append(1)
        if len(arrived) >= 2:
            both.set()
        try:
            await asyncio.wait_for(both.wait(), GATE_S)
        except TimeoutError:
            pass
        return await real(db, cheater_id)

    monkeypatch.setattr(rating_ledger, "compensate_cheater_victims", gated)

    async def decide(moderator_id: int) -> str:
        async with pg() as db:
            try:
                await moderation.resolve(db, await db.get(User, moderator_id), report_id, "mark_cheater", "engine")
                return "ok"
            except DomainError as refused:
                return refused.code

    outcomes = await asyncio.gather(*(decide(moderator_id) for moderator_id in moderators))
    assert sorted(outcomes) == ["ok", "report_not_found"]
    async with pg() as db:
        decisions = await db.scalar(select(func.count()).select_from(ModerationLogEntry)
                                    .where(ModerationLogEntry.report_id == report_id))
    assert decisions == 1


async def test_two_requests_about_one_player_decided_at_once_do_not_deadlock(pg, monkeypatch):
    """
    Review of #748: locking only the decided request made a cycle - each moderator held their own request and the players,
    then closed the other open request of the same player, which the other moderator held. The decision now locks every
    request it closes, in id order, before anything else: the second moderator waits, then finds their request closed.
    """
    async with pg() as db:
        first = User(username="mod_a", hashed_password="x", **ACTING_MODERATOR)
        second = User(username="mod_b", hashed_password="x", **ACTING_MODERATOR)
        suspect = User(username="suspect_two", hashed_password="x")
        db.add_all([first, second, suspect])
        await db.commit()
        # Two open requests about one player that one decision closes together: the automatic review and the player's
        # appeal (one open automatic review per player since task 39.57, uq_reports_open_cheat_review).
        review = Report(kind="cheat_review", reporter_id=None, target_id=suspect.id, reason="auto")
        appeal = Report(kind="appeal", reporter_id=suspect.id, target_id=suspect.id, reason="other")
        db.add_all([review, appeal])
        await db.commit()
        pairs, suspect_id = ((first.id, review.id), (second.id, appeal.id)), suspect.id

    arrived: list[int] = []
    both = asyncio.Event()
    real = rating_ledger.compensate_cheater_victims

    async def gated(db, cheater_id):
        arrived.append(1)
        if len(arrived) >= 2:
            both.set()
        try:
            await asyncio.wait_for(both.wait(), GATE_S)
        except TimeoutError:
            pass
        return await real(db, cheater_id)

    monkeypatch.setattr(rating_ledger, "compensate_cheater_victims", gated)

    async def decide(moderator_id: int, report_id: int) -> str:
        async with pg() as db:
            try:
                await moderation.resolve(db, await db.get(User, moderator_id), report_id, "mark_cheater", "engine")
                return "ok"
            except DomainError as refused:
                return refused.code

    outcomes = await asyncio.gather(*(decide(m, r) for m, r in pairs))
    assert sorted(outcomes) == ["ok", "report_not_found"]          # not a deadlock error
    async with pg() as db:
        assert await db.scalar(select(func.count()).select_from(ModerationLogEntry)
                               .where(ModerationLogEntry.target_id == suspect_id)) == 1


async def test_two_reports_at_once_from_one_player_open_one(pg, monkeypatch):
    """
    Task 39.93: a double click or two tabs - moderation.report checked "no open report" and then added one, so both
    passed and the moderator got two. The reporter's row is locked first now; a gate holds each caller after the check
    until the other has passed it too (up to GATE_S): without the lock both insert.
    """
    async with pg() as db:
        reporter = User(username="reporter", hashed_password="x")
        target = User(username="rude_one", hashed_password="x")
        db.add_all([reporter, target])
        await db.commit()
        ids = (reporter.id, target.id)

    arrived: list[int] = []
    both = asyncio.Event()

    async def report_once() -> str:
        async with pg() as db:
            plain = db.scalar

            async def gated(statement, *args, **kwargs):
                found = await plain(statement, *args, **kwargs)
                if "reports" in str(statement) and found is None:
                    arrived.append(1)
                    if len(arrived) >= 2:
                        both.set()
                    try:
                        await asyncio.wait_for(both.wait(), GATE_S)
                    except TimeoutError:
                        pass
                return found

            monkeypatch.setattr(db, "scalar", gated)
            try:
                await moderation.report(db, await db.get(User, ids[0]), await db.get(User, ids[1]), "player", "abuse", None)
                return "ok"
            except DomainError as refused:
                return refused.code

    outcomes = await asyncio.gather(report_once(), report_once())
    assert sorted(outcomes) == ["ok", "report_duplicate"]
    async with pg() as db:
        opened = await db.scalar(select(func.count()).select_from(Report).where(
            Report.reporter_id == ids[0], Report.status == "open"))
    assert opened == 1


async def test_two_reports_about_one_cheater_decided_at_once_compensate_once(pg, monkeypatch):
    """
    Task 39.107 (cold audit 21.12): two player reports about one player lock disjoint request groups, so two mark_cheater
    decisions run the compensation at once. The ledger read the compensations already given before it locked the
    players: the second saw none, waited for the lock, added the same rows and failed on the unique key at commit - a
    500 for the moderator. It reads them after the lock now and skips what the first gave back. The gate holds each
    caller at the start of the compensation until the other has arrived too (up to GATE_S).
    """
    async with pg() as db:
        first = User(username="mod_c", hashed_password="x", **ACTING_MODERATOR)
        second = User(username="mod_d", hashed_password="x", **ACTING_MODERATOR)
        cheater = User(username="engine_user", hashed_password="x")
        victim = User(username="victim", hashed_password="x", blitz_rating=1490)
        reporters = [User(username=f"witness_{n}", hashed_password="x") for n in range(2)]
        db.add_all([first, second, cheater, victim, *reporters])
        await db.commit()
        db.add(Game(white_player_id=cheater.id, black_player_id=victim.id, status=GameStatus.COMPLETED, result="1-0",
                    base_time_ms=180000, increment_ms=0, is_rated=True, white_rating_delta=10, black_rating_delta=-10))
        reports = [Report(kind="player", reporter_id=reporter.id, target_id=cheater.id, reason="cheating")
                   for reporter in reporters]
        db.add_all(reports)
        await db.commit()
        pairs = ((first.id, reports[0].id), (second.id, reports[1].id))
        victim_id = victim.id

    arrived: list[int] = []
    both = asyncio.Event()
    real = rating_ledger.compensate_cheater_victims

    async def gated(db, cheater_id):
        arrived.append(1)
        if len(arrived) >= 2:
            both.set()
        try:
            await asyncio.wait_for(both.wait(), GATE_S)
        except TimeoutError:
            pass
        return await real(db, cheater_id)

    monkeypatch.setattr(rating_ledger, "compensate_cheater_victims", gated)

    async def decide(moderator_id: int, report_id: int) -> str:
        async with pg() as db:
            await moderation.resolve(db, await db.get(User, moderator_id), report_id, "mark_cheater", "engine")
            return "ok"

    assert await asyncio.gather(*(decide(m, r) for m, r in pairs)) == ["ok", "ok"]
    assert both.is_set()                     # both read the ledger before either locked: the race really happened
    async with pg() as db:
        refunds = (await db.execute(select(RatingHistory.delta).where(
            RatingHistory.user_id == victim_id, RatingHistory.kind == "compensation"))).scalars().all()
        assert refunds == [10]
        assert (await db.get(User, victim_id)).blitz_rating == 1500
        assert await db.scalar(select(func.count()).select_from(Notification).where(
            Notification.user_id == victim_id, Notification.kind == "rating_returned")) == 1
        assert {item.status for item in (await db.execute(select(Report).where(
            Report.id.in_([report_id for _, report_id in pairs])))).scalars()} == {"resolved"}


async def test_two_reports_about_a_podium_cheater_decided_at_once_rewrite_the_podium_once(pg, monkeypatch):
    """
    Task 39.110 (review of 39.107): a player without games that cost anyone rating is not locked by the ledger, and one
    already marked gets no row update either, so two mark_cheater decisions on two new reports rewrote the same arena
    podium side by side - each delete missed the other's
    new rows and the second insert failed on the award keys (a 500). The arenas are locked in id order now: the second
    waits and rewrites the podium the first left. The first writer is held after its delete for GATE_S, so the second
    has issued its own delete by then - it waits until PostgreSQL shows the second queued on a lock.
    """
    now = datetime.now(UTC)
    async with pg() as db:
        first = User(username="mod_e", hashed_password="x", **ACTING_MODERATOR)
        second = User(username="mod_f", hashed_password="x", **ACTING_MODERATOR)
        # Already marked: the decision then writes nothing to the player's row, so that row's lock does not order them.
        cheater = User(username="podium_engine", hashed_password="x", is_cheater=True)
        others = [User(username=f"honest_{n}", hashed_password="x") for n in range(3)]
        reporters = [User(username=f"spotter_{n}", hashed_password="x") for n in range(2)]
        arena = Arena(base_time_ms=180_000, increment_ms=2_000, starts_at=now - timedelta(hours=2),
                      ends_at=now - timedelta(hours=1), finished_at=now - timedelta(hours=1))
        db.add_all([first, second, cheater, *others, *reporters, arena])
        await db.flush()
        for score, player in zip((9, 6, 4, 2), (cheater, *others), strict=True):
            db.add(ArenaPlayer(arena_id=arena.id, user_id=player.id, score=score, games=3, wins=score // 2,
                               rating=1500))
        for place, player in enumerate(others, 1):
            db.add(ArenaAward(arena_id=arena.id, place=str(place), user_id=player.id, category="blitz"))
        reports = [Report(kind="player", reporter_id=reporter.id, target_id=cheater.id, reason="cheating")
                   for reporter in reporters]
        db.add_all(reports)
        await db.commit()
        pairs = ((first.id, reports[0].id), (second.id, reports[1].id))
        arena_id, podium = arena.id, [player.id for player in others]

    real = arena_awards._award
    held: list[int] = []
    waited: list[bool] = []

    async def slow_first(db, arena, before):
        # The first writer waits after its delete until the second is queued on a lock - on the award rows without the
        # fix, on the arena with it - so the test does not depend on the runner's speed.
        held.append(1)
        if len(held) == 1:
            waited.append(await _another_waits_on_a_lock(pg))
        return await real(db, arena, before)

    monkeypatch.setattr(arena_awards, "_award", slow_first)

    async def decide(moderator_id: int, report_id: int) -> str:
        async with pg() as db:
            await moderation.resolve(db, await db.get(User, moderator_id), report_id, "mark_cheater", "engine")
            return "ok"

    assert await asyncio.gather(*(decide(m, r) for m, r in pairs)) == ["ok", "ok"]
    assert len(held) == 2 and waited == [True]
    async with pg() as db:
        awards = (await db.execute(select(ArenaAward.user_id).where(ArenaAward.arena_id == arena_id)
                                   .order_by(ArenaAward.place))).scalars().all()
    assert awards == podium


async def test_two_cheater_decisions_sharing_an_arena_do_not_deadlock(pg, monkeypatch):
    """
    Task 39.111 (review of 39.110): A marks X, who took rating from V, so the ledger locks X and V; B marks Y, who played
    in X's arena R. B locks R and writes the new podium, where V moves up: the award row's foreign key takes FOR KEY SHARE
    on V's users row. With the ledger's FOR UPDATE that waited for A, while A waited for R - PostgreSQL broke the cycle
    and one moderator got a 500. The ledger (and finish_game) lock players FOR NO KEY UPDATE now, which a foreign key
    check does not wait for. B is held after locking R until A is queued on it, so the cycle is set up every time.
    """
    now = datetime.now(UTC)
    async with pg() as db:
        first = User(username="mod_g", hashed_password="x", **ACTING_MODERATOR)
        second = User(username="mod_h", hashed_password="x", **ACTING_MODERATOR)
        x = User(username="engine_x", hashed_password="x")
        y = User(username="engine_y", hashed_password="x")
        third = User(username="steady", hashed_password="x")
        victim = User(username="robbed", hashed_password="x", blitz_rating=1490)
        reporters = [User(username=f"onlooker_{n}", hashed_password="x") for n in range(2)]
        arena = Arena(base_time_ms=180_000, increment_ms=2_000, starts_at=now - timedelta(hours=2),
                      ends_at=now - timedelta(hours=1), finished_at=now - timedelta(hours=1))
        db.add_all([first, second, x, y, third, victim, *reporters, arena])
        await db.flush()
        for score, player in zip((9, 6, 4, 2), (y, x, third, victim), strict=True):
            db.add(ArenaPlayer(arena_id=arena.id, user_id=player.id, score=score, games=3, wins=score // 2,
                               rating=1500))
        for place, player in enumerate((y, x, third), 1):
            db.add(ArenaAward(arena_id=arena.id, place=str(place), user_id=player.id, category="blitz"))
        db.add(Game(white_player_id=x.id, black_player_id=victim.id, status=GameStatus.COMPLETED, result="1-0",
                    base_time_ms=180000, increment_ms=0, is_rated=True, white_rating_delta=10, black_rating_delta=-10))
        reports = [Report(kind="player", reporter_id=reporters[0].id, target_id=x.id, reason="cheating"),
                   Report(kind="player", reporter_id=reporters[1].id, target_id=y.id, reason="cheating")]
        db.add_all(reports)
        await db.commit()
        arena_id, podium = arena.id, [third.id, victim.id]
        mark_x, mark_y = (first.id, reports[0].id), (second.id, reports[1].id)

    real = arena_awards._award
    entered = asyncio.Event()
    waited: list[bool] = []

    async def hold_the_arena(db, arena, before):
        # B, holding R, waits until A is queued on a lock (R) - A has locked X and V by then - and only then writes V's
        # award, so the order that closed the cycle is the one the test runs.
        if not entered.is_set():
            entered.set()
            waited.append(await _another_waits_on_a_lock(pg))
        return await real(db, arena, before)

    monkeypatch.setattr(arena_awards, "_award", hold_the_arena)

    async def decide(moderator_id: int, report_id: int) -> str:
        async with pg() as db:
            await moderation.resolve(db, await db.get(User, moderator_id), report_id, "mark_cheater", "engine")
            return "ok"

    b = asyncio.create_task(decide(*mark_y))
    await asyncio.wait_for(entered.wait(), LOCK_WAIT_S)
    a = asyncio.create_task(decide(*mark_x))
    assert await asyncio.gather(b, a) == ["ok", "ok"]
    assert waited == [True]
    async with pg() as db:
        awards = (await db.execute(select(ArenaAward.user_id).where(ArenaAward.arena_id == arena_id)
                                   .order_by(ArenaAward.place))).scalars().all()
        refunded = await db.scalar(select(func.count()).select_from(RatingHistory).where(
            RatingHistory.kind == "compensation", RatingHistory.user_id == podium[1]))
    assert awards == podium and refunded == 1


async def _finished_arena_with_a_cheater_on_top(pg, name: str, running: bool = False) -> tuple[int, int, int, list[int]]:
    """
    A finished arena not awarded yet (running - one that ends in an hour), where `name` (soon marked) leads; returns
    moderator, report, arena, podium.
    """
    now = datetime.now(UTC) + (timedelta(hours=2) if running else timedelta())
    async with pg() as db:
        moderator = User(username=f"mod_{name}", hashed_password="x", **ACTING_MODERATOR)
        cheater = User(username=name, hashed_password="x")
        others = [User(username=f"{name}_rival_{n}", hashed_password="x") for n in range(3)]
        reporter = User(username=f"{name}_spotter", hashed_password="x")
        arena = Arena(base_time_ms=180_000, increment_ms=2_000, starts_at=now - timedelta(hours=2),
                      ends_at=now - timedelta(hours=1), finished_at=None if running else now - timedelta(hours=1))
        db.add_all([moderator, cheater, *others, reporter, arena])
        await db.flush()
        for score, player in zip((9, 6, 4, 2), (cheater, *others), strict=True):
            db.add(ArenaPlayer(arena_id=arena.id, user_id=player.id, score=score, games=3, wins=score // 2,
                               rating=1500))
        report = Report(kind="player", reporter_id=reporter.id, target_id=cheater.id, reason="cheating")
        db.add(report)
        await db.commit()
        return moderator.id, report.id, arena.id, [player.id for player in others]


async def _podium(pg, arena_id: int) -> list[int]:
    async with pg() as db:
        return list((await db.execute(select(ArenaAward.user_id).where(ArenaAward.arena_id == arena_id)
                                      .order_by(ArenaAward.place))).scalars().all())


async def _mark(pg, moderator_id: int, report_id: int) -> str:
    async with pg() as db:
        await moderation.resolve(db, await db.get(User, moderator_id), report_id, "mark_cheater", "engine")
        return "ok"


async def _award_all(pg, now: datetime | None = None) -> int:
    async with pg() as db:
        return await arena_awards.award_finished(db, now)


async def test_a_decision_during_the_award_run_rewrites_the_podium_it_writes(pg, monkeypatch):
    """
    Task 39.112 (review of 39.110): award_finished wrote a podium with the cheater-to-be and committed only later; the
    decision in between found no awards, skipped the arena, and the podium stayed with the cheater for good. The award
    run is held after computing the podium until the decision is queued on the arena lock (without the fix it never
    queues: the hold times out, the decision ends first and the podium keeps the cheater).
    """
    moderator_id, report_id, arena_id, podium = await _finished_arena_with_a_cheater_on_top(pg, "late_engine")
    real = arena_awards._award
    entered = asyncio.Event()
    waited: list[bool] = []

    async def hold_after_writing(db, arena, before):
        written = await real(db, arena, before)
        if not entered.is_set():
            entered.set()
            waited.append(await _another_waits_on_a_lock(pg))
        return written

    monkeypatch.setattr(arena_awards, "_award", hold_after_writing)
    run = asyncio.create_task(_award_all(pg))
    await asyncio.wait_for(entered.wait(), LOCK_WAIT_S)
    decision = asyncio.create_task(_mark(pg, moderator_id, report_id))
    assert await asyncio.gather(run, decision) == [3, "ok"]
    assert waited == [True]
    assert await _podium(pg, arena_id) == podium


async def test_an_award_run_during_a_decision_waits_and_leaves_the_cheater_out(pg, monkeypatch):
    """
    Task 39.112, the other order: the decision is under way (its arena list was read before any award existed) when the
    award run starts. The decision now holds the arena until it commits, so the run reads the table with the mark in it.
    The decision is held after its revision until the run is queued on the arena lock.
    """
    moderator_id, report_id, arena_id, podium = await _finished_arena_with_a_cheater_on_top(pg, "early_engine")
    real = arena_awards.revise_for_player
    entered = asyncio.Event()
    waited: list[bool] = []

    async def hold_after_revising(db, user_id):
        revised = await real(db, user_id)
        entered.set()
        waited.append(await _another_waits_on_a_lock(pg))
        return revised

    monkeypatch.setattr(arena_awards, "revise_for_player", hold_after_revising)
    decision = asyncio.create_task(_mark(pg, moderator_id, report_id))
    await asyncio.wait_for(entered.wait(), LOCK_WAIT_S)
    run = asyncio.create_task(_award_all(pg))
    assert await asyncio.gather(decision, run) == ["ok", 3]
    assert waited == [True]
    assert await _podium(pg, arena_id) == podium


async def test_two_award_runs_at_once_award_an_arena_once(pg, monkeypatch):
    """Task 39.112: two award runs read the same unawarded arena; the second used to fail on arena_awards_pkey."""
    _, _, arena_id, rivals = await _finished_arena_with_a_cheater_on_top(pg, "fair_leader")
    async with pg() as db:
        leader = await db.scalar(select(ArenaPlayer.user_id).where(ArenaPlayer.arena_id == arena_id,
                                                                   ArenaPlayer.score == 9))
    real = arena_awards._award
    entered = asyncio.Event()
    waited: list[bool] = []

    async def hold_the_first(db, arena, before):
        written = await real(db, arena, before)
        if not entered.is_set():
            entered.set()
            waited.append(await _another_waits_on_a_lock(pg))
        return written

    monkeypatch.setattr(arena_awards, "_award", hold_the_first)
    first = asyncio.create_task(_award_all(pg))
    await asyncio.wait_for(entered.wait(), LOCK_WAIT_S)
    second = asyncio.create_task(_award_all(pg))
    assert sorted(await asyncio.gather(first, second)) == [0, 3]
    assert waited == [True]
    assert await _podium(pg, arena_id) == [leader, *rivals[:2]]


async def test_an_arena_that_ends_during_a_decision_is_awarded_with_the_mark(pg, monkeypatch):
    """
    Review of 39.112: the decision locked only arenas already ended when it read the time, so one that ended while the
    decision was open was awarded from the table without the uncommitted mark. It locks every arena of the player still
    in the look-back now. The award run comes "after the end" (its now is two hours on) while the decision holds the
    still-running arena; it waits, then leaves the cheater out.
    """
    moderator_id, report_id, arena_id, podium = await _finished_arena_with_a_cheater_on_top(pg, "ending_engine", True)
    real = arena_awards.revise_for_player
    entered = asyncio.Event()
    waited: list[bool] = []

    async def hold_after_revising(db, user_id):
        revised = await real(db, user_id)
        entered.set()
        waited.append(await _another_waits_on_a_lock(pg))
        return revised

    monkeypatch.setattr(arena_awards, "revise_for_player", hold_after_revising)
    decision = asyncio.create_task(_mark(pg, moderator_id, report_id))
    await asyncio.wait_for(entered.wait(), LOCK_WAIT_S)
    run = asyncio.create_task(_award_all(pg, datetime.now(UTC) + timedelta(hours=2)))
    assert await asyncio.gather(decision, run) == ["ok", 3]
    assert waited == [True]
    assert await _podium(pg, arena_id) == podium
