# --- FILE: tests/integration/test_tournament_races.py ---
"""
Arena and Swiss races on a real PostgreSQL (on SQLite SELECT ... FOR UPDATE is silently ignored, so these
checks live here). Each competing "handler" has its own session and connection, like separate server requests:
- one arena game finishes twice at the same time — points are awarded once;
- the last Swiss round ends on all boards at once — the next round opens exactly once;
- several players open the Swiss page at once — again exactly one new round;
- a tournament with bots (tournaments.record_result): one game recorded twice at once — the second is rejected;
  the last games of a round (a player game and a bot game from the worker) recorded at once — the next round is open;
- one owner's share of the simulation queue (tournaments.mark_for_queue, task 45.17 B-8): a page poll and a worker's
  finished game counting it at once never queue more than SIM_IN_FLIGHT_PER_OWNER games between them;
- a withdrawal racing a confirmed restart of its started game (task 39.146): the withdrawal locks the player first and
  writes the mark and every loss in one transaction, so the restart waits and finds the game closed - one rated loss,
  and no game of the player left without a result;
- a withdrawal landing between a start's claim and its fair-play session (task 39.153): the start reads the game again
  once its session is open, finds it closed and takes the session back - no session is left for the closed game;
- a forfeit from another device whose transaction spans that start's session and read (task 39.153): the forfeit removes
  the game's session only after its commit, so the start's session goes with it;
- a start of another game writing the player's session while a cancel before the first move removes its own (task
  39.156): the cancel checks its game under the WATCH it removes under, so the new session stays and the cancel is
  refused.
Starting the round's games is patched out (no Redis or sockets): the advancement rule is tested, not game start.
"""

import asyncio
import os
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import func, select

from src.core.errors import DomainError
from src.models.arena import Arena, ArenaGame, ArenaPlayer
from src.models.game import Game, GameStatus
from src.models.rating_history import RatingHistory
from src.models.tournament import Tournament, TournamentGame
from src.models.user import User
from src.services import arena as arena_service
from src.services import tournaments
from src.services.rating import classify_time_control
from tests.lock_probe import another_waits_on_a_lock

pytestmark = [
    pytest.mark.integration,
    pytest.mark.skipif(not os.getenv("TEST_DATABASE_URL"), reason="TEST_DATABASE_URL not set (real PostgreSQL required)"),
]


async def _setup(pg, players: int, fmt: str, rounds: int = 0) -> tuple[int, list[int]]:
    """An arena (started an hour ago) and its participants; returns (arena id, player ids)."""
    now = datetime.now(UTC)
    async with pg() as db:
        users = [User(username=f"race_{i}", hashed_password="pw") for i in range(players)]
        arena = Arena(base_time_ms=180_000, increment_ms=2_000, starts_at=now - timedelta(hours=1),
                      ends_at=now + timedelta(hours=2), format=fmt, rounds=rounds)
        db.add_all([*users, arena])
        await db.flush()
        db.add_all([ArenaPlayer(arena_id=arena.id, user_id=u.id, rating=1500 + i) for i, u in enumerate(users)])
        await db.commit()
        return arena.id, [u.id for u in users]


async def _add_game(pg, arena_id: int, white: int, black: int, round_no: int = 0) -> int:
    """An arena game without a result; returns the game id in games."""
    async with pg() as db:
        game = Game(white_player_id=white, black_player_id=black, status=GameStatus.IN_PROGRESS, is_rated=True)
        db.add(game)
        await db.flush()
        db.add(ArenaGame(arena_id=arena_id, game_id=game.id, white_id=white, black_id=black, round=round_no))
        await db.commit()
        return game.id


@pytest.fixture
def fake_round_start(monkeypatch):
    """A game of the new round — just a record without a result (instead of starting a PvP game via Redis and sockets)."""

    async def start(db, arena, white, black, open_players):
        game = Game(white_player_id=white, black_player_id=black, status=GameStatus.IN_PROGRESS, is_rated=True)
        db.add(game)
        await db.flush()
        db.add(ArenaGame(arena_id=arena.id, game_id=game.id, white_id=white, black_id=black, round=arena.current_round))
        await db.flush()

    monkeypatch.setattr(arena_service, "_start_swiss_game", start)


async def test_double_finish_of_one_arena_game_scores_once(pg):
    arena_id, (white, black) = await _setup(pg, 2, "arena")
    game_id = await _add_game(pg, arena_id, white, black)

    async def finish() -> bool:
        async with pg() as db:
            counted = await arena_service.on_game_finished(db, game_id, "1-0")
            await db.commit()
            return counted

    results = await asyncio.gather(*(finish() for _ in range(4)))

    assert sorted(results) == [False, False, False, True]
    async with pg() as db:
        winner = (await db.execute(select(ArenaPlayer).where(ArenaPlayer.user_id == white))).scalar_one()
        loser = (await db.execute(select(ArenaPlayer).where(ArenaPlayer.user_id == black))).scalar_one()
    assert (winner.score, winner.games, winner.wins, winner.streak) == (2, 1, 1, 1)
    assert (loser.score, loser.games) == (0, 1)


async def test_round_finishing_on_every_board_opens_the_next_round_once(pg, fake_round_start):
    arena_id, users = await _setup(pg, 8, "swiss", rounds=3)
    async with pg() as db:
        arena = await db.get(Arena, arena_id)
        arena.current_round = 1
        await db.commit()
    pairs = [(users[i], users[i + 4]) for i in range(4)]
    game_ids = [await _add_game(pg, arena_id, w, b, round_no=1) for w, b in pairs]

    async def finish_and_advance(game_id: int) -> None:
        # Like game_state.finish_game: game result and points — commit, then round advancement.
        async with pg() as db:
            await arena_service.on_game_finished(db, game_id, "1-0")
            await db.commit()
            await arena_service.advance_after_game(db, game_id)

    await asyncio.gather(*(finish_and_advance(gid) for gid in game_ids))

    async with pg() as db:
        arena = await db.get(Arena, arena_id)
        second_round = await db.scalar(select(func.count()).select_from(ArenaGame).where(
            ArenaGame.arena_id == arena_id, ArenaGame.round == 2))
    assert arena.current_round == 2
    assert second_round == 4


async def _round_robin(pg) -> tuple[int, list[int]]:
    """A round-robin tournament of a player with three bots; returns (tournament id, ids of the first round games)."""
    async with pg() as db:
        owner = User(username="race_owner", hashed_password="pw")
        db.add(owner)
        await db.commit()
        specs = [tournaments.ParticipantSpec("bot", key) for key in ("morphy", "philidor", "staunton")]
        tournament = await tournaments.create_tournament(db, owner, "round_robin", 4, specs, 300_000, 0)
        first = [g.id for g in await tournaments.games_of(db, tournament.id) if g.round == 1]
        return tournament.id, first


async def _record(pg, tournament_id: int, tgame_id: int) -> str:
    """Records a tournament game result in its own session; returns "ok" or a rejection code."""
    async with pg() as db:
        tournament = await db.get(Tournament, tournament_id)
        tgame = await db.get(TournamentGame, tgame_id)
        try:
            await tournaments.record_result(db, tournament, tgame, "1-0")
        except DomainError as exc:
            return exc.code
        return "ok"


async def test_tournament_game_recorded_twice_at_once_counts_once(pg):
    tournament_id, (first, _) = await _round_robin(pg)
    outcomes = await asyncio.gather(*(_record(pg, tournament_id, first) for _ in range(3)))
    assert sorted(outcomes) == ["ok", "tournament_game_closed", "tournament_game_closed"]


async def test_last_games_of_a_tournament_round_finishing_together_open_the_next_round(pg):
    # Without locking each transaction sees the other round game as unplayed — and the round never opens.
    tournament_id, round_one = await _round_robin(pg)
    assert await asyncio.gather(*(_record(pg, tournament_id, gid) for gid in round_one)) == ["ok", "ok"]
    async with pg() as db:
        assert (await db.get(Tournament, tournament_id)).current_round == 2


async def test_simultaneous_page_views_open_one_round(pg, fake_round_start):
    arena_id, _ = await _setup(pg, 6, "swiss", rounds=5)

    async def view() -> None:
        # Like GET /arenas/{id}: the page advances the Swiss.
        async with pg() as db:
            arena = await db.get(Arena, arena_id)
            await arena_service.advance_swiss(db, arena)
            await db.commit()

    await asyncio.gather(*(view() for _ in range(6)))

    async with pg() as db:
        arena = await db.get(Arena, arena_id)
        games = await db.scalar(select(func.count()).select_from(ArenaGame).where(ArenaGame.arena_id == arena_id))
    assert arena.current_round == 1
    assert games == 3


async def test_two_devices_starting_one_tournament_game_start_it_once(pg, real_redis, monkeypatch):
    """
    Task 45.17 (B-7 of the second cold pass): the first start read started_at, found it empty and wrote it - two devices
    at once both did, both opened a fair-play session and played the game, and one result was lost. The start now
    claims the game with one conditional UPDATE: one device starts it, the other gets "already started".
    """
    tournament_id, _ = await _round_robin(pg)
    async with pg() as db:
        owner_id = (await db.get(Tournament, tournament_id)).owner_id
        mine = None
        for game in await tournaments.games_of(db, tournament_id):
            if game.round == 1 and game.result is None and await _is_players(db, game, owner_id):
                mine = game
                break
        assert mine is not None
    arrived: list[int] = []
    both = asyncio.Event()
    real = tournaments.player_game

    async def gated(db, user, tournament_game_id):
        played = await real(db, user, tournament_game_id)
        arrived.append(1)
        if len(arrived) >= 2:
            both.set()
        try:
            await asyncio.wait_for(both.wait(), 1.0)
        except TimeoutError:
            pass
        return played

    monkeypatch.setattr(tournaments, "player_game", gated)

    async def start() -> bool:
        async with pg() as db:
            return (await tournaments.start_player_game(db, await db.get(User, owner_id), mine.id)).already_started

    assert sorted(await asyncio.gather(start(), start())) == [False, True]


async def _is_players(db, game: TournamentGame, user_id: int) -> bool:
    seats = {p.seat: p.user_id for p in await tournaments.players_of(db, game.tournament_id)}
    return user_id in (seats.get(game.white_seat), seats.get(game.black_seat))


async def test_a_withdrawal_racing_a_restart_of_its_started_game_ends_every_game_once(pg, real_redis, monkeypatch):
    """
    Task 39.146 (cold audit 23.12): the withdrawal committed its mark first and chose each game's fate from a read
    without locks. A confirmed restart of the started game (a rated forfeit, another tab) landing after that read
    closed the game; the withdrawal then failed on it (tournament_game_closed), the rest of the player's games were
    left without a result, and a repeat was refused. Here the restart arrives while the withdrawal holds its read.
    """
    tournament_id, _ = await _round_robin(pg)
    category = classify_time_control(300_000, 0)
    async with pg() as db:
        owner_id = (await db.get(Tournament, tournament_id)).owner_id
        mine = [g for g in await tournaments.games_of(db, tournament_id) if await _is_players(db, g, owner_id)]
        started = next(g for g in mine if g.round == 1)
        started.started_at = datetime.now(UTC)
        await db.commit()
        started_id, played_before = started.id, (await db.get(User, owner_id)).games_played_for(category)
    at_read, restarted = asyncio.Event(), asyncio.Event()
    real, held = tournaments.games_of, []

    async def holding_the_read(db, tid, **kwargs):
        rows = await real(db, tid, **kwargs)
        if not held:
            # The withdrawal's first read of the games: it goes on only once the restart has finished (nothing held
            # it - the old order) or is seen queued on a row lock (the withdrawal holds the player's row) - never on a
            # timer, so a slow restart cannot make the test pass without the race.
            held.append(1)
            at_read.set()
            waited = asyncio.ensure_future(another_waits_on_a_lock(pg))
            finished = asyncio.ensure_future(restarted.wait())
            done, pending = await asyncio.wait({waited, finished}, return_when=asyncio.FIRST_COMPLETED)
            for task in pending:
                task.cancel()
            assert finished in done or waited.result(), "the restart neither finished nor waited on a lock"
        return rows

    monkeypatch.setattr(tournaments, "games_of", holding_the_read)

    async def withdraw() -> str:
        async with pg() as db:
            try:
                await tournaments.withdraw(db, await db.get(User, owner_id), await db.get(Tournament, tournament_id))
                return "ok"
            except DomainError as exc:
                return exc.code

    async def restart() -> str:
        await asyncio.wait_for(at_read.wait(), 10)
        try:
            async with pg() as db:
                user = await db.get(User, owner_id)
                await tournaments.record_forfeit(db, owner_id, await tournaments.player_game(db, user, started_id))
                return "ok"
        except DomainError as exc:
            return exc.code
        finally:
            restarted.set()

    assert await asyncio.gather(withdraw(), restart()) == ["ok", "tournament_game_closed"]
    async with pg() as db:
        tournament = await db.get(Tournament, tournament_id)
        results = {g.id: g.result for g in await real(db, tournament_id) if g.id in {m.id for m in mine}}
        forfeits = await db.scalar(select(func.count()).select_from(RatingHistory).where(
            RatingHistory.tournament_game_id == started_id, RatingHistory.kind == "forfeit"))
        played_after = (await db.get(User, owner_id)).games_played_for(category)
    assert tournament.withdrawn_at is not None and None not in results.values()
    assert forfeits == 1 and played_after == played_before + 1


async def test_a_withdrawal_landing_between_a_start_and_its_session_leaves_no_session(pg, real_redis, monkeypatch):
    """
    Task 39.153: the start claims the game (a commit) and opens the fair-play session after it. A withdrawal from another
    tab landing in between wrote the loss and cleared the player's session before the start wrote its own, which stayed
    for the closed game until its lifetime ended. Here the start is held between its claim and its session until the
    withdrawal has finished - signals, never a timer.
    """
    from src.services import ladder

    tournament_id, _ = await _round_robin(pg)
    async with pg() as db:
        owner_id = (await db.get(Tournament, tournament_id)).owner_id
        game_id = [g.id for g in await tournaments.games_of(db, tournament_id)
                   if g.round == 1 and await _is_players(db, g, owner_id)][0]
    claimed, withdrawn = asyncio.Event(), asyncio.Event()
    real_open = ladder.open_session

    async def held_after_the_claim(*args, **kwargs):
        claimed.set()
        await asyncio.wait_for(withdrawn.wait(), 10)
        return await real_open(*args, **kwargs)

    monkeypatch.setattr(ladder, "open_session", held_after_the_claim)

    async def start() -> str:
        async with pg() as db:
            try:
                await tournaments.start_player_game(db, await db.get(User, owner_id), game_id)
                return "ok"
            except DomainError as exc:
                return exc.code

    async def withdraw() -> str:
        await asyncio.wait_for(claimed.wait(), 10)
        try:
            async with pg() as db:
                await tournaments.withdraw(db, await db.get(User, owner_id), await db.get(Tournament, tournament_id))
                return "ok"
        finally:
            withdrawn.set()

    assert await asyncio.gather(start(), withdraw()) == ["tournament_game_closed", "ok"]
    assert await ladder.get_session(owner_id, "tournament") is None
    async with pg() as db:
        game = await db.get(TournamentGame, game_id)
        forfeits = await db.scalar(select(func.count()).select_from(RatingHistory).where(
            RatingHistory.tournament_game_id == game_id, RatingHistory.kind == "forfeit"))
    assert game.started_at is not None and game.result is not None and forfeits == 1   # the claimed game: a rated loss


async def test_a_forfeit_from_another_device_spanning_a_starts_session_leaves_no_session(pg, real_redis, monkeypatch):
    """
    Task 39.153, the independent review's case: a confirmed restart on another device - a rated forfeit - removed the
    player's session before its loss was committed. A start of the same game opening its session and reading the game
    in between found it open and kept the session, and the forfeit then closed the game under it. The forfeit now removes
    the game's session after its commit. Here the forfeit holds its transaction open until the start has finished.
    """
    from src.services import ladder

    tournament_id, _ = await _round_robin(pg)
    async with pg() as db:
        owner_id = (await db.get(Tournament, tournament_id)).owner_id
        game_id = [g.id for g in await tournaments.games_of(db, tournament_id)
                   if g.round == 1 and await _is_players(db, g, owner_id)][0]
    claimed, forfeit_written, started = asyncio.Event(), asyncio.Event(), asyncio.Event()
    real_open, real_write = ladder.open_session, tournaments._write_forfeit

    async def held_after_the_claim(*args, **kwargs):
        claimed.set()
        await asyncio.wait_for(forfeit_written.wait(), 10)
        return await real_open(*args, **kwargs)

    async def held_before_the_commit(*args, **kwargs):
        await real_write(*args, **kwargs)
        forfeit_written.set()
        await asyncio.wait_for(started.wait(), 10)

    monkeypatch.setattr(ladder, "open_session", held_after_the_claim)
    monkeypatch.setattr(tournaments, "_write_forfeit", held_before_the_commit)

    async def start() -> str:
        try:
            async with pg() as db:
                done = await tournaments.start_player_game(db, await db.get(User, owner_id), game_id)
                return "already_started" if done.already_started else "ok"
        except DomainError as exc:
            return exc.code
        finally:
            started.set()

    async def forfeit() -> str:
        await asyncio.wait_for(claimed.wait(), 10)
        async with pg() as db:
            done = await tournaments.start_player_game(db, await db.get(User, owner_id), game_id, forfeit=True)
            return "forfeited" if done.forfeited else "not forfeited"

    # The start read the game before the forfeit's commit: it answered a started game, and the forfeit closed it.
    assert await asyncio.gather(start(), forfeit()) == ["ok", "forfeited"]
    assert await ladder.get_session(owner_id, "tournament") is None
    async with pg() as db:
        assert (await db.get(TournamentGame, game_id)).result is not None


async def test_a_cancel_never_removes_the_session_of_a_game_started_meanwhile(pg, real_redis, monkeypatch):
    """
    Task 39.156: a cancel before the first move used to read the player's session, then remove whatever session was
    there. A start of another game writing it in between lost its session to that cancel. The check is now under the
    WATCH the removal runs under: the write fails the WATCH, the fresh read finds another game's session, and the cancel
    is refused (tournament_game_abort_unavailable: the game was started) with that session kept.
    """
    from src.services import ladder

    tournament_id, _ = await _round_robin(pg)
    async with pg() as db:
        owner_id = (await db.get(Tournament, tournament_id)).owner_id
        game_id = [g.id for g in await tournaments.games_of(db, tournament_id)
                   if g.round == 1 and await _is_players(db, g, owner_id)][0]
        await tournaments.start_player_game(db, await db.get(User, owner_id), game_id)
    other_game_id = game_id + 1000             # a game of another tournament: only its id is in the session
    original, written = ladder._watched, []

    async def started_meanwhile(pipe, key):
        raw = await original(pipe, key)
        if not written:
            written.append(other_game_id)
            await ladder.open_session(owner_id, "custom:other", "white", scope="tournament",
                                      tournament_game_id=other_game_id)
        return raw

    monkeypatch.setattr(ladder, "_watched", started_meanwhile)
    async with pg() as db:
        with pytest.raises(DomainError) as refused:
            await tournaments.abort_unstarted_game(db, await db.get(User, owner_id), game_id)
    assert written == [other_game_id] and refused.value.code == "tournament_game_abort_unavailable"
    assert (await ladder.get_session(owner_id, "tournament")).tournament_game_id == other_game_id


async def test_two_callers_counting_one_owners_queue_share_at_once_never_exceed_it(pg):
    async with pg() as db:
        owner = User(username="share_owner", hashed_password="pw")
        db.add(owner)
        await db.commit()
        bots = ["morphy", "philidor", "staunton", "anderssen", "paulsen", "zukertort"]
        specs = [tournaments.ParticipantSpec("bot", key) for key in bots]
        specs.append(tournaments.ParticipantSpec("archetype", "combinator"))
        ids = []
        for _ in range(2):  # two knockouts of 8: three bot games each in the first round
            ids.append((await tournaments.create_tournament(db, owner, "knockout", 8, specs, 300_000, 0)).id)

    async def mark(tournament_id: int) -> list[int]:
        async with pg() as db:
            return await tournaments.mark_for_queue(db, await db.get(Tournament, tournament_id))

    first, second = await asyncio.gather(mark(ids[0]), mark(ids[1]))
    assert len(set(first) | set(second)) == tournaments.SIM_IN_FLIGHT_PER_OWNER
    async with pg() as db:
        queued = await db.scalar(select(func.count(TournamentGame.id)).where(TournamentGame.queued_at.is_not(None)))
    assert queued == tournaments.SIM_IN_FLIGHT_PER_OWNER
