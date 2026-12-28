"""
The daily purge and a restore at the same moment, on a real PostgreSQL (task 39.118, cold audit 22.12). purge_due read
the due accounts once and then erased each without a lock or a second look, and restore wrote with no condition: a
player restoring while the purge ran signed in and still lost the account for good. The purge now locks the account and
checks again that it is due; restore is one conditional UPDATE. SQLite does not enforce FOR UPDATE, so only these tests
prove it.
"""

import asyncio
import os
from datetime import UTC, datetime, timedelta

import pytest

from src.core.config import settings
from src.core.errors import ApiError
from src.models.user import User
from src.services import account
from tests.lock_probe import LOCK_WAIT_S, another_waits_on_a_lock

pytestmark = [
    pytest.mark.integration,
    pytest.mark.skipif(not os.getenv("TEST_DATABASE_URL"), reason="TEST_DATABASE_URL not set (real PostgreSQL required)"),
]




async def _due_account(pg, name: str) -> int:
    """An account whose grace period ended a day ago."""
    async with pg() as db:
        player = User(username=name, hashed_password="x", email=f"{name}@example.com",
                      deletion_requested_at=datetime.now(UTC)
                      - timedelta(days=settings.ACCOUNT_DELETION_GRACE_DAYS + 1))
        db.add(player)
        await db.commit()
        return player.id


async def _restore(pg, user_id: int) -> str:
    async with pg() as db:
        try:
            await account.restore(db, await db.get(User, user_id))
            return "restored"
        except ApiError as refused:
            return refused.code


async def _purge(pg) -> int:
    async with pg() as db:
        return await account.purge_due(db)


async def _state(pg, user_id: int) -> tuple[datetime | None, datetime | None, str | None]:
    async with pg() as db:
        player = await db.get(User, user_id)
        assert player is not None
        return player.deletion_requested_at, player.deleted_at, player.email


async def test_a_restore_during_the_erasure_waits_and_is_refused(pg, monkeypatch):
    """
    The purge has locked the account and is erasing it when the player restores: the restore waits for the commit and
    then finds the account erased - refused (login_failed), not a session for a row that is gone.
    """
    user_id = await _due_account(pg, "leaving_player")
    real = account.anonymise
    entered = asyncio.Event()
    waited: list[bool] = []

    async def hold_while_erasing(db, user, now=None):
        entered.set()
        waited.append(await another_waits_on_a_lock(pg))
        await real(db, user, now)

    monkeypatch.setattr(account, "anonymise", hold_while_erasing)
    purge = asyncio.create_task(_purge(pg))
    restore: asyncio.Task[str] | None = None
    try:
        await asyncio.wait_for(entered.wait(), LOCK_WAIT_S)
        restore = asyncio.create_task(_restore(pg, user_id))
        outcome = (await purge, await restore)
    finally:
        for task in (purge, restore):  # a failure above leaves no task running into the next test
            if task is not None and not task.done():
                task.cancel()
    assert outcome == (1, "login_failed")
    assert waited == [True]
    _, deleted_at, email = await _state(pg, user_id)
    assert deleted_at is not None and email is None


async def test_a_restore_after_the_list_was_read_keeps_the_account(pg, monkeypatch):
    """
    The purge has read its list of due accounts when the player restores (before the purge reaches the account): the
    purge checks again under the lock and leaves the restored account alone. Without the second check it was erased.
    """
    user_id = await _due_account(pg, "returning_player")
    real = account._lock_due

    async def restore_first(db, locked_id, cutoff):
        assert await _restore(pg, locked_id) == "restored"
        return await real(db, locked_id, cutoff)

    monkeypatch.setattr(account, "_lock_due", restore_first)
    assert await _purge(pg) == 0
    requested, deleted_at, email = await _state(pg, user_id)
    assert requested is None and deleted_at is None and email == "returning_player@example.com"


ROUNDS = 10


async def test_closing_an_account_while_its_challenge_is_accepted_never_leaves_a_game_against_it(pg, real_redis):
    """External review 27.12 (task 39.214): the closing checked for games without a lock, and the accept read the
    account open without one - in between a game started against the closing account. The closing now holds the
    player's start reservation from its check to its commit, and the start reads both accounts with its own held, so
    exactly one of the two goes through: a game (the closing refused with account_in_game) or a closed account (the
    accept refused). Two parallel calls on real PostgreSQL and Redis."""
    from sqlalchemy import or_, select

    from src.models.game import Game
    from src.services.matchmaker import MatchmakingError, matchmaker

    for round_no in range(ROUNDS):
        async with pg() as db:
            challenger = User(username=f"closing_{round_no}", hashed_password="x", blitz_rating=1500)
            acceptor = User(username=f"acceptor_{round_no}", hashed_password="x", blitz_rating=1500)
            db.add_all([challenger, acceptor])
            await db.commit()
            challenger_id, acceptor_id = challenger.id, acceptor.id
            await matchmaker.join_queue(challenger_id, challenger.username, 1500, 180000, 0, db=db)

        async def close_account(challenger_id: int = challenger_id) -> str:
            async with pg() as db:
                try:
                    await account.request_deletion(db, await db.get(User, challenger_id))
                    return "closed"
                except ApiError as refused:
                    return refused.code

        async def accept(challenger_id: int = challenger_id, acceptor_id: int = acceptor_id) -> str:
            async with pg() as db:
                try:
                    await matchmaker.accept_challenge(challenger_id, acceptor_id, None, db=db)
                    return "game"
                except MatchmakingError as refused:
                    return refused.code

        closing, accepting = await asyncio.gather(close_account(), accept())

        async with pg() as db:
            closed = (await db.get(User, challenger_id)).deletion_requested_at is not None
            games = (await db.execute(select(Game.id).where(
                or_(Game.white_player_id == challenger_id, Game.black_player_id == challenger_id)))).all()
        assert not (closed and games), (closing, accepting)
        assert closed or games, (closing, accepting)              # one of the two went through


# --- task 39.218: the starts without a reservation meet the closing on the account's row lock -----------------------
# Each start is run both ways on real PostgreSQL: the closing holds its own row while the start comes (the start waits,
# then reads the account closed and starts nothing), and the start holds the players' rows while the closing comes (the
# closing waits, then meets the game and is refused). another_waits_on_a_lock proves the wait by the database.

async def _players(pg, *names: str) -> list[int]:
    async with pg() as db:
        users = [User(username=name, hashed_password="x", blitz_rating=1500) for name in names]
        db.add_all(users)
        await db.commit()
        return [user.id for user in users]


async def _close(pg, user_id: int) -> str:
    async with pg() as db:
        try:
            await account.request_deletion(db, await db.get(User, user_id))
            return "closed"
        except ApiError as refused:
            return refused.code


async def _is_closed(pg, user_id: int) -> bool:
    async with pg() as db:
        return (await db.get(User, user_id)).deletion_requested_at is not None


async def _closing_first(pg, monkeypatch, user_id: int, start) -> tuple[str, object, bool]:
    """The closing locks its row and pauses before its game check until the start is seen waiting; returns the closing's
    outcome, the start's and whether the start waited."""
    real = account._ensure_not_in_game
    entered = asyncio.Event()
    waited: list[bool] = []

    async def pause_then_check(db, user):
        entered.set()
        waited.append(await another_waits_on_a_lock(pg))
        await real(db, user)

    monkeypatch.setattr(account, "_ensure_not_in_game", pause_then_check)
    closing = asyncio.create_task(_close(pg, user_id))
    starting: asyncio.Task | None = None
    try:
        await asyncio.wait_for(entered.wait(), LOCK_WAIT_S)
        starting = asyncio.create_task(start())
        outcome = (await closing, await starting)
    finally:
        for task in (closing, starting):
            if task is not None and not task.done():
                task.cancel()
    return outcome[0], outcome[1], waited == [True]


async def _start_first(pg, user_id: int, start, entered: asyncio.Event) -> tuple[str, object]:
    """The start (which sets `entered` once it holds the players' rows and then waits for a waiter itself) runs first, the
    closing comes while it holds them; returns both outcomes."""
    starting = asyncio.create_task(start())
    closing: asyncio.Task | None = None
    try:
        await asyncio.wait_for(entered.wait(), LOCK_WAIT_S)
        closing = asyncio.create_task(_close(pg, user_id))
        outcome = (await closing, await starting)
    finally:
        for task in (starting, closing):
            if task is not None and not task.done():
                task.cancel()
    return outcome


async def _round_start(pg, white: int, black: int, hold: asyncio.Event | None = None) -> str:
    """A round pair started as arena._advance_swiss starts it: the round's players locked and read open once, the pair
    prepared in the round's transaction, then the commit. With hold, it holds the rows until another session waits."""
    from src.services import account_state
    from src.services.matchmaker import MatchmakingError, matchmaker

    async with pg() as db:
        open_players = await account_state.lock_open_accounts(db, [white, black])
        try:
            await matchmaker.prepare_round_game(db, white, black, 180_000, 0, lambda session, game_id: None,
                                                open_players)
        except MatchmakingError as refused:
            return refused.code
        if hold is not None:
            hold.set()
            assert await another_waits_on_a_lock(pg)
        await db.commit()
        return "game"


async def _live_games(pg, user_id: int) -> int:
    from sqlalchemy import func, or_, select

    from src.models.game import Game, GameStatus

    async with pg() as db:
        return await db.scalar(select(func.count()).select_from(Game).where(
            or_(Game.white_player_id == user_id, Game.black_player_id == user_id),
            Game.status == GameStatus.IN_PROGRESS))


async def test_a_round_start_waits_for_a_closing_and_gives_the_closed_player_no_game(pg, real_redis, monkeypatch):
    leaving, other = await _players(pg, "round_leaving", "round_other")
    closing, started, waited = await _closing_first(pg, monkeypatch, leaving, lambda: _round_start(pg, leaving, other))
    assert (closing, started, waited) == ("closed", "player_not_found", True)
    assert await _live_games(pg, leaving) == 0


async def test_a_closing_waits_for_a_round_start_and_meets_its_game(pg, real_redis):
    leaving, other = await _players(pg, "round_leaving2", "round_other2")
    held = asyncio.Event()
    closing, started = await _start_first(pg, leaving, lambda: _round_start(pg, other, leaving, held), held)
    assert (closing, started) == ("account_in_game", "game")
    assert not await _is_closed(pg, leaving) and await _live_games(pg, leaving) == 1


async def _correspondence_games(pg, user_id: int) -> int:
    from sqlalchemy import func, or_, select

    from src.models.correspondence import CorrespondenceGame

    async with pg() as db:
        return await db.scalar(select(func.count()).select_from(CorrespondenceGame).where(
            or_(CorrespondenceGame.white_id == user_id, CorrespondenceGame.black_id == user_id)))


async def _open_challenge(pg, author_id: int) -> int:
    from src.services import correspondence

    async with pg() as db:
        made = await correspondence.create_challenge(db, await db.get(User, author_id), opponent=None, days=3,
                                                     color="white")
        return int(made["id"])


async def _accept(pg, acceptor_id: int, challenge_id: int) -> str:
    from src.core.errors import DomainError
    from src.services import correspondence

    async with pg() as db:
        try:
            await correspondence.accept(db, await db.get(User, acceptor_id), challenge_id)
            return "game"
        except DomainError as refused:
            return refused.code


async def test_a_correspondence_accept_waits_for_the_authors_closing_and_starts_nothing(pg, real_redis, monkeypatch):
    author, acceptor = await _players(pg, "corr_author", "corr_acceptor")
    challenge_id = await _open_challenge(pg, author)
    closing, accepted, waited = await _closing_first(pg, monkeypatch, author, lambda: _accept(pg, acceptor, challenge_id))
    assert (closing, accepted, waited) == ("closed", "challenge_gone", True)
    assert await _correspondence_games(pg, author) == 0


async def test_a_closing_waits_for_a_correspondence_accept_and_meets_its_game(pg, real_redis, monkeypatch):
    from src.services import correspondence

    author, acceptor = await _players(pg, "corr_author2", "corr_acceptor2")
    challenge_id = await _open_challenge(pg, author)
    real = correspondence._ensure_room
    held = asyncio.Event()

    async def hold_then_count(db, user):
        if not held.is_set():
            held.set()
            assert await another_waits_on_a_lock(pg)
        await real(db, user)

    monkeypatch.setattr(correspondence, "_ensure_room", hold_then_count)
    closing, accepted = await _start_first(pg, author, lambda: _accept(pg, acceptor, challenge_id), held)
    assert (closing, accepted) == ("account_in_correspondence", "game")
    assert not await _is_closed(pg, author) and await _correspondence_games(pg, author) == 1


async def _simul_with(pg, host_id: int, *entrants: int) -> int:
    from src.services import simuls

    async with pg() as db:
        made = await simuls.create(db, await db.get(User, host_id), boards=max(2, len(entrants)), host_color="white")
        for user_id in entrants:
            await simuls.join(db, await db.get(User, user_id), int(made["id"]))
        return int(made["id"])


async def _start_simul(pg, host_id: int, simul_id: int) -> str:
    from src.core.errors import DomainError
    from src.services import simuls

    async with pg() as db:
        try:
            started = await simuls.start(db, await db.get(User, host_id), simul_id)
            return f"boards:{len(started['boards'])}"
        except DomainError as refused:
            return refused.code


async def test_a_simul_start_waits_for_an_entrants_closing_and_gives_them_no_board(pg, real_redis, monkeypatch):
    host, leaving, staying = await _players(pg, "simul_host", "simul_leaving", "simul_staying")
    simul_id = await _simul_with(pg, host, leaving, staying)
    closing, started, waited = await _closing_first(pg, monkeypatch, leaving, lambda: _start_simul(pg, host, simul_id))
    assert (closing, started, waited) == ("closed", "boards:1", True)
    assert await _correspondence_games(pg, leaving) == 0 and await _correspondence_games(pg, staying) == 1


async def test_a_closing_waits_for_a_simul_start_and_meets_its_board(pg, real_redis, monkeypatch):
    from src.services import contact_rules

    host, leaving = await _players(pg, "simul_host2", "simul_leaving2")
    simul_id = await _simul_with(pg, host, leaving)
    real = contact_rules.blocked_among
    held = asyncio.Event()

    async def hold_then_look(db, user_id, others):
        held.set()
        assert await another_waits_on_a_lock(pg)
        return await real(db, user_id, others)

    monkeypatch.setattr(contact_rules, "blocked_among", hold_then_look)
    closing, started = await _start_first(pg, leaving, lambda: _start_simul(pg, host, simul_id), held)
    assert (closing, started) == ("account_in_correspondence", "boards:1")
    assert not await _is_closed(pg, leaving) and await _correspondence_games(pg, leaving) == 1
