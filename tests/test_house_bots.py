"""
House bots in the conference arenas (task 41.36, part 2; src/services/house_bots.py): the bots join a running arena, a
person who found no one for HUMAN_WAIT_S gets the bot nearest to their rating through the arena's own pairing, the bot
plays its move through the same make_move handler as a person, at most one bot-vs-bot game runs per arena and two per
conference (the arena with the fewest bot games first), the
"house_bots" switch stops new pairs, and a house bot's name cannot be registered. A bot thinks by the rules of the bots'
clock (src/services/bots/think_time.py, task 39.135): the game's control, its clock when its turn began, its rating and
the position, the pause counted from the opponent's move; when those rules say it runs out, it makes no move and the
server's clock ends the game - its first move it always makes. Between the passes a look finds a bot's turn without the
database. The game clock is injected where the pauses and the flag are measured (GameClock).
"""

import asyncio
import random
import time
import uuid
from datetime import UTC, datetime, timedelta

import chess
import pytest
from sqlalchemy import func, select

from src.models.active_game import ActiveGamePlayer
from src.models.arena import Arena, ArenaGame, ArenaPlayer
from src.models.game import Game, GameStatus
from src.models.user import User
from src.services import arena, house_bots, switches
from src.services.bots.think_time import Clock, MoveSituation
from src.services.game_state import lag_allowance_ms, side_to_move, state_manager


def no_pause(situation: MoveSituation, clock: Clock, rating: int, rng: random.Random) -> int:
    return 0


class GameClock:
    """The server's game clock (state_manager.clock), moved by hand: the bots' pauses and the flag are counted on it."""

    def __init__(self, now_ms: int):
        self.now = now_ms

    def now_ms(self) -> int:
        return self.now

    def advance(self, ms: int) -> None:
        self.now += ms


@pytest.fixture
def game_clock(monkeypatch):
    fake = GameClock(int(time.time() * 1000))
    monkeypatch.setattr(state_manager, "clock", fake)
    return fake


class Notifier:
    """The timeout pass's notifier: the game_over sends go nowhere."""

    async def send_personal_message(self, message, user_id):
        return None

    async def broadcast_to_spectators(self, game_id, message):
        return None


@pytest.fixture
async def runner(monkeypatch):
    # Only the arena the test creates: the schedule would add the day's real arenas.
    async def no_schedule(db, now=None):
        return None

    monkeypatch.setattr(arena, "ensure_schedule", no_schedule)
    monkeypatch.setattr("src.services.arena_schedule.settings.ARENA_CONFERENCES", "central")
    switches.forget_cache()
    # A clock that stands still: the lead the runner takes here never lapses while a bot thinks, however slow the machine
    # (it lapsed beside parallel test workers - the bot's move was dropped). Tests that need a lapse set _lead_until.
    runner = house_bots.HouseBotRunner(rng=random.Random(7), think=no_pause, monotonic=lambda: 1_000.0)
    assert await runner.lead()             # the only process here: it leads
    return runner


@pytest.fixture
async def running(db_session):
    now = datetime.now(UTC)
    item = Arena(base_time_ms=180_000, increment_ms=2_000, starts_at=now - timedelta(minutes=5),
                 ends_at=now + timedelta(minutes=40), conference="central")
    db_session.add(item)
    await db_session.commit()
    return item


async def _person(db_session, name: str, rating: int) -> User:
    user = User(username=name, hashed_password="pw", bullet_rating=rating, blitz_rating=rating, rapid_rating=rating,
                classical_rating=rating)
    db_session.add(user)
    await db_session.commit()
    return user


def test_the_roster_and_the_choice_of_a_bot():
    bots = house_bots.roster("central")
    assert [(b.username, b.rating) for b in bots] == [
        ("PawnBot_C", 750), ("KnightBot_C", 1150), ("BishopBot_C", 1330), ("RookBot_C", 1520), ("QueenBot_C", 1740),
        ("KingBot_C", 2000)]
    assert [b.rating for b in bots] == sorted(b.rating for b in bots)  # the piece grows with the measured strength
    assert house_bots.nearest(1300, bots).username == "BishopBot_C"
    assert house_bots.nearest(1240, bots).username == "BishopBot_C"    # a tie (90 each way) goes to the stronger bot
    assert house_bots.nearest(600, bots).username == "PawnBot_C"       # a newcomer meets the beginners' bot (41.40)
    assert house_bots.nearest(900, bots).username == "PawnBot_C"
    assert house_bots.nearest(1500, []) is None
    assert house_bots.roster("atlantis") == []
    assert len(set(house_bots.all_usernames())) == 30


def _names(bots: list[house_bots.HouseBot]) -> list[str]:
    return [bot.username for bot in bots]


def test_a_waiting_person_meets_the_bots_of_their_strength_in_turn():
    """
    Task 48.32 (the owner, 26.12: "I always get RookBot"): a 1624 player was handed the nearest bot, the 1520 Rook, every
    game. Now the bots within BOT_PICK_WINDOW take turns - the least played first, never the previous opponent while
    another fits - and a newcomer still meets only the beginners' Pawn.
    """
    bots = house_bots.roster("central")
    rng = random.Random(3)
    pick = house_bots.pick_bot

    window = {bot.username for bot in bots if abs(bot.rating - 1624) <= house_bots.BOT_PICK_WINDOW}
    assert window == {"BishopBot_C", "RookBot_C", "QueenBot_C"}
    # Played one game each with the Bishop and the Rook: the Queen comes next, whatever the seed.
    assert {pick(1624, bots, {"BishopBot_C": 1, "RookBot_C": 1}, "RookBot_C", random.Random(seed)).username
            for seed in range(20)} == {"QueenBot_C"}
    # All three met once and the Rook last: the Rook does not come again at once.
    met = {"BishopBot_C": 1, "RookBot_C": 1, "QueenBot_C": 1}
    assert {pick(1624, bots, met, "RookBot_C", random.Random(seed)).username for seed in range(20)} == {
        "BishopBot_C", "QueenBot_C"}
    # Game after game the person meets every bot of the window before any of them comes twice.
    played: dict[str, int] = {}
    last = None
    seen = []
    for _ in range(6):
        chosen = pick(1624, bots, played, last, rng)
        assert chosen is not None and chosen.username in window
        seen.append(chosen.username)
        played[chosen.username] = played.get(chosen.username, 0) + 1
        last = chosen.username
    assert set(seen[:3]) == window and set(seen[3:]) == window
    assert all(a != b for a, b in zip(seen, seen[1:], strict=False))

    # A newcomer meets the beginners' bot only (41.40): the Knight is 550 points away.
    assert {pick(600, bots, {"PawnBot_C": 5}, "PawnBot_C", random.Random(seed)).username for seed in range(10)} == {
        "PawnBot_C"}
    # The only free bot is the previous opponent: it still comes - a game beats a wait.
    rook = [bot for bot in bots if bot.username == "RookBot_C"]
    assert pick(1624, rook, {"RookBot_C": 3}, "RookBot_C", rng).username == "RookBot_C"
    # No bot of the window is free: the nearest free one comes.
    far = [bot for bot in bots if bot.username in ("PawnBot_C", "KingBot_C")]
    assert pick(1624, far, {}, None, rng).username == "KingBot_C"
    assert pick(1624, [], {}, None, rng) is None
    assert _names(bots) == _names(house_bots.roster("central"))   # the choice never reorders the roster


async def test_a_bot_thinks_on_the_games_clock_by_its_rating_and_the_position(db_session, runner, running,
                                                                              no_celery_publish):
    """Task 39.135: the pause comes from the rules of the bots' clock, asked with the game's real terms."""
    asked = []

    def spy(situation, clock, rating, rng):
        asked.append((situation, clock, rating))
        return 0

    sources = iter(["opening_book", "simulation"])

    async def player(bot):
        class Scripted:
            def choose_move(self, fen):
                board = chess.Board(fen)
                return {"uci": next(iter(board.legal_moves)).uci(), "source": next(sources)}
        return Scripted()

    runner.think = spy
    runner._player = player
    await runner.tick(mono=0.0)                     # a bot-vs-bot game; white plays from its book
    await runner.settle()
    await runner.tick(mono=1.0)                     # black's own choice
    await runner.settle()
    game = (await db_session.execute(select(ArenaGame))).scalar_one()
    (white_move, white_clock, white_rating), (black_move, black_clock, black_rating) = asked
    assert (white_rating, black_rating) == (runner.bots[game.white_id].rating, runner.bots[game.black_id].rating)
    assert (white_clock.base_ms, white_clock.increment_ms) == (180_000, 2_000)
    assert white_clock.left_ms == black_clock.left_ms == 180_000     # each side's clock when its turn began
    assert (white_move.move_number, white_move.legal_moves, white_move.book) == (1, 20, True)
    assert (black_move.move_number, black_move.book) == (1, False)


async def test_a_bot_that_runs_out_makes_no_move_and_the_clock_ends_the_game(db_session, runner, running, game_clock,
                                                                             no_celery_publish):
    """
    Task 39.135: when the rules of the bots' clock say a bot runs out of time (as people of its strength sometimes do), it
    makes no move, no later pass makes it for that position, and the server's clock gives the game to the opponent - no
    sooner and no later than its clock and the lag allowance every side has. Its first move it makes anyway: a missing
    first move would end the game as a no-show, not as a loss on time.
    """
    asked, slept = [], []

    def past_the_clock(situation, clock, rating, rng):
        asked.append(situation)
        return clock.left_ms + 1

    async def at_once(seconds):
        slept.append(seconds)

    runner.think = past_the_clock
    runner.sleep = at_once                          # a pause past the clock must not be waited out by a move
    for second in range(4):                         # white's and black's first moves, then white runs out
        await runner.tick(mono=float(second))
        await runner.settle()
    game = (await db_session.execute(select(ArenaGame))).scalar_one()
    state = await state_manager.get_game_state(game.game_id)
    assert len(state["moves_uci"].split()) == 2
    assert state["status"] == "in_progress"
    assert len(asked) == 3                          # the run-out position was asked once, not again on the next pass
    assert slept == [0.0, 0.0]                      # the two first moves came at once, not after the model's pause

    left, since = int(state["white_time_ms"]), int(state["last_move_at"])
    await state_manager.check_timeouts_once(Notifier(), now_ms=since + left - 1)
    assert (await state_manager.get_game_state(game.game_id))["status"] == "in_progress"
    await state_manager.check_timeouts_once(Notifier(), now_ms=since + left + lag_allowance_ms(state, "white") + 1)
    await state_manager.settle_followups()
    row = await db_session.get(Game, game.game_id)
    await db_session.refresh(row)
    assert (row.result, row.termination) == ("0-1", "timeout")


async def test_a_bots_pause_is_counted_from_the_opponents_move(db_session, runner, running, game_clock,
                                                               no_celery_publish):
    """
    Task 39.135: a person's pause runs from the moment the opponent moved, and so does a bot's - the time its runner took
    to see the move and to choose one is part of the pause, not added to it, so its clock pays the pause the rules named.
    A turn seen later than the pause is played at once.
    """
    pauses = iter([0, 0, 4_000, 3_000])             # the first moves at once, then 4 s for white and 3 s for black
    slept = []

    def scripted(situation, clock, rating, rng):
        return next(pauses)

    async def passing(seconds):
        slept.append(seconds)
        game_clock.advance(round(seconds * 1000))

    runner.think = scripted
    runner.sleep = passing
    for second in range(2):                         # the two first moves
        await runner.tick(mono=float(second))
        await runner.settle()
    game = (await db_session.execute(select(ArenaGame))).scalar_one()
    before = await state_manager.get_game_state(game.game_id)

    game_clock.advance(1_500)                       # white's turn is seen 1.5 s after black moved
    await runner.look()
    await runner.settle()
    middle = await state_manager.get_game_state(game.game_id)
    assert slept[-1] == 2.5                         # the rest of its 4 s
    assert int(middle["white_time_ms"]) == int(before["white_time_ms"]) - 4_000 + 2_000

    game_clock.advance(5_000)                       # black's turn is seen 5 s late, past its 3 s
    await runner.look()
    await runner.settle()
    after = await state_manager.get_game_state(game.game_id)
    assert slept[-1] == 0
    assert int(after["black_time_ms"]) == int(middle["black_time_ms"]) - 5_000 + 2_000


async def test_between_passes_a_look_plays_a_bots_turn_without_the_database(db_session, runner, running,
                                                                            no_celery_publish, monkeypatch):
    """
    Task 39.135: every MOVE_POLL_S a look finds a bot's turn in the games the last pass read, with no query, so the bot
    sees the move at once and not at the next pass; a process whose lead lapsed does not look - nor spend the engine.
    """
    await runner.tick(mono=0.0)                     # a bot-vs-bot game and white's first move
    await runner.settle()
    game = (await db_session.execute(select(ArenaGame))).scalar_one()

    async def no_database(db, ids):
        raise AssertionError("a look reads no database")

    chosen = []
    real_player = runner._player

    async def counted(bot):
        chosen.append(bot.username)
        return await real_player(bot)

    monkeypatch.setattr(runner, "_live", no_database)
    monkeypatch.setattr(runner, "_player", counted)
    runner._lead_until = float("-inf")
    await runner.look()
    await runner.settle()
    assert len((await state_manager.get_game_state(game.game_id))["moves_uci"].split()) == 1
    assert chosen == []

    runner._lead_until = float("inf")
    await runner.look()
    await runner.settle()
    assert len((await state_manager.get_game_state(game.game_id))["moves_uci"].split()) == 2


async def test_the_loop_looks_at_the_games_between_its_passes(runner, monkeypatch):
    """Task 39.135: a pass every TICK_S and, between two passes, a look every MOVE_POLL_S."""
    calls, waits = [], []
    per_pass = round(house_bots.TICK_S / house_bots.MOVE_POLL_S)

    async def lead():
        calls.append("lead")
        return True

    async def tick():
        calls.append("tick")

    async def look():
        calls.append("look")

    async def wait(seconds):
        waits.append(seconds)
        if len(waits) == 2 * per_pass:
            raise asyncio.CancelledError                # stop after two passes

    monkeypatch.setattr(runner, "lead", lead)
    monkeypatch.setattr(runner, "tick", tick)
    monkeypatch.setattr(runner, "look", look)
    runner.sleep = wait
    with pytest.raises(asyncio.CancelledError):
        await runner.run()
    assert calls == (["lead", "tick"] + ["look"] * (per_pass - 1)) * 2
    assert waits == [house_bots.MOVE_POLL_S] * (2 * per_pass)


async def test_a_bot_that_runs_out_against_a_person_loses_as_a_person_would(db_session, runner, running, game_clock,
                                                                            no_celery_publish, monkeypatch):
    """
    Task 39.135: a house bot that runs out against a person loses the rated arena game the ordinary way - the person wins
    on time and takes the arena points and the rating, while the bot's rating stays where its level puts it.
    """
    monkeypatch.setattr(house_bots, "MAX_BOT_GAMES_PER_CONFERENCE", 0)
    person = await _person(db_session, "hb_on_time", 1290)
    await arena.join(db_session, running, person)
    assert await arena.ready(db_session, running, person) == {"waiting": True}
    await runner.tick(mono=1_000.0)
    assert await arena.ready(db_session, running, person) == {"waiting": True}
    runner.think = lambda situation, clock, rating, rng: clock.left_ms + 1      # every move of the bot past its clock

    async def at_once(seconds):
        return None

    runner.sleep = at_once                          # a pause past the clock must not be waited out by a move
    await runner.tick(mono=1_000.0 + house_bots.HUMAN_WAIT_S)                  # the bot takes the pair
    await runner.settle()
    game = (await db_session.execute(select(ArenaGame))).scalar_one()
    side = "white" if game.white_id == person.id else "black"
    bot = await db_session.get(User, game.black_id if side == "white" else game.white_id)
    bot_rating = bot.blitz_rating

    for _ in range(3):                              # the person moves; the bot's first move comes, its next does not
        state = await state_manager.get_game_state(game.game_id)
        if side_to_move(state) == side:
            move = next(iter(chess.Board(state["board_fen"]).legal_moves)).uci()
            done = await state_manager.process_atomic_move(game_id=game.game_id, user_id=person.id,
                                                           command_id=uuid.uuid4().hex, move_str=move,
                                                           expected_version=int(state["state_version"]))
            assert done["status"] == "success"
        await runner.look()
        await runner.settle()
    state = await state_manager.get_game_state(game.game_id)
    assert state["status"] == "in_progress" and side_to_move(state) != side
    assert len(state["moves_uci"].split()) == (3 if side == "white" else 2)

    await state_manager.check_timeouts_once(Notifier(), now_ms=game_clock.now_ms() + 10 * 60_000)
    await state_manager.settle_followups()
    row = await db_session.get(Game, game.game_id)
    await db_session.refresh(row)
    assert (row.result, row.termination) == ("1-0" if side == "white" else "0-1", "timeout")
    await db_session.refresh(game)
    await db_session.refresh(person)
    await db_session.refresh(bot)
    points = (game.white_points, game.black_points) if side == "white" else (game.black_points, game.white_points)
    assert points[0] > 0 and not points[1]
    assert person.blitz_rating > 1290
    assert bot.blitz_rating == bot_rating


def test_bot_vs_bot_games_are_games_seen_twice():
    assert house_bots.bot_games([(1, 10), (2, 10), (3, 11)]) == 1
    assert house_bots.bot_games([(1, 10), (3, 11)]) == 0


@pytest.mark.parametrize(("rating", "history", "expected"), [
    (1290, ("BishopBot_C", "KnightBot_C"), "RookBot_C"),   # the bot of the window not met yet, not the nearest again
    (950, ("PawnBot_C", "KnightBot_C"), "PawnBot_C"),      # both met once: not the latest opponent
])
async def test_the_runner_hands_the_bot_the_person_has_not_met_yet(db_session, runner, running, no_celery_publish,
                                                                    monkeypatch, rating, history, expected):
    """
    Task 48.32 through the runner. A 1290 player who has already played the Bishop and then the Knight in this arena gets
    the Rook - the third bot of their window - not the nearest Bishop again (the old choice handed it every game). A 950
    player, whose window holds the Pawn and the Knight, met each once and the Knight last: the Pawn comes.
    """
    monkeypatch.setattr(house_bots, "MAX_BOT_GAMES_PER_CONFERENCE", 0)
    person = await _person(db_session, "hb_variety", rating)
    await arena.join(db_session, running, person)
    await runner.tick(mono=1_000.0)                       # the bots take their seats
    ids = {bot.username: uid for uid, bot in runner.bots.items()}
    for name in history:                                  # finished games, the last one the latest
        game = Game(white_player_id=person.id, black_player_id=ids[name], status=GameStatus.COMPLETED, result="1/2-1/2")
        db_session.add(game)
        await db_session.flush()
        db_session.add(ArenaGame(arena_id=running.id, game_id=game.id, white_id=person.id, black_id=ids[name],
                                 result="1/2-1/2"))
    await db_session.commit()

    assert await arena.ready(db_session, running, person) == {"waiting": True}
    await runner.tick(mono=1_001.0)
    assert await arena.ready(db_session, running, person) == {"waiting": True}
    await runner.tick(mono=1_001.0 + house_bots.HUMAN_WAIT_S)
    game = (await db_session.execute(select(ArenaGame).where(ArenaGame.result.is_(None)))).scalar_one()
    bot = await db_session.get(User, game.white_id if game.black_id == person.id else game.black_id)
    assert bot.username == expected


async def test_a_waiting_person_gets_a_bot_of_their_strength_and_the_bot_moves(db_session, runner, running, no_celery_publish,
                                                                       monkeypatch):
    # No bot-vs-bot game here: this test is about the person.
    monkeypatch.setattr(house_bots, "MAX_BOT_GAMES_PER_CONFERENCE", 0)
    person = await _person(db_session, "hb_newcomer", 1290)
    await arena.join(db_session, running, person)
    assert await arena.ready(db_session, running, person) == {"waiting": True}

    await runner.tick(mono=1_000.0)
    seated = await db_session.scalar(select(func.count()).select_from(ArenaPlayer).where(
        ArenaPlayer.arena_id == running.id))
    assert seated == 7                                   # the six bots joined, the person waits a little longer
    assert await db_session.scalar(select(func.count()).select_from(ArenaGame)) == 0

    assert await arena.ready(db_session, running, person) == {"waiting": True}    # the page repeats "Play"
    await runner.tick(mono=1_000.0 + house_bots.HUMAN_WAIT_S)
    game = (await db_session.execute(select(ArenaGame))).scalar_one()
    bot = await db_session.get(User, game.white_id if game.black_id == person.id else game.black_id)
    # A bot of about the person's strength (task 48.32: one of those within BOT_PICK_WINDOW, not always the nearest).
    assert bot.username in {"KnightBot_C", "BishopBot_C", "RookBot_C"} and bot.is_bot

    # The bot plays its move through make_move, like a person (white moves at once; as black it answers a move).
    if game.black_id == person.id:
        await runner.settle()
    else:
        state = await state_manager.get_game_state(game.game_id)
        res = await state_manager.process_atomic_move(game_id=game.game_id, user_id=person.id, command_id="c1",
                                                      move_str="e2e4", expected_version=int(state["state_version"]))
        assert res["status"] == "success"
        await runner.tick(mono=1_020.0)
        await runner.settle()
    state = await state_manager.get_game_state(game.game_id)
    color = "white" if game.white_id == bot.id else "black"
    assert state["status"] == "in_progress"
    assert len(state["moves_uci"].split()) == (1 if color == "white" else 2)


async def test_a_person_who_left_the_page_is_not_handed_a_bot(db_session, runner, running, no_celery_publish,
                                                              monkeypatch):
    import time

    from src.db import redis as redis_module

    monkeypatch.setattr(house_bots, "MAX_BOT_GAMES_PER_CONFERENCE", 0)
    person = await _person(db_session, "hb_gone", 1500)
    await arena.join(db_session, running, person)
    await arena.ready(db_session, running, person)
    # The page was closed 10 s ago: the mark stays in the waiting list (120 s), but nobody repeats "Play".
    await redis_module.redis_client.hset(arena._wait_key(running.id), mapping={str(person.id): str(time.time() - 10)})
    await runner.tick(mono=0.0)
    await runner.tick(mono=60.0)
    assert await db_session.scalar(select(func.count()).select_from(ArenaGame)) == 0


async def test_with_nobody_waiting_two_bots_play_once_per_arena(db_session, runner, running, no_celery_publish):
    await runner.tick(mono=0.0)
    await runner.settle()
    games = (await db_session.execute(select(ArenaGame))).scalars().all()
    assert len(games) == 1
    bots = set(runner.bots)
    assert games[0].white_id in bots and games[0].black_id in bots
    state = await state_manager.get_game_state(games[0].game_id)
    assert len(state["moves_uci"].split()) == 1          # white (a bot) has played its first move

    await runner.tick(mono=5.0)          # the arena's cap: no second bot-vs-bot game here while the first runs
    await runner.settle()
    assert await db_session.scalar(select(func.count()).select_from(ArenaGame)) == 1
    playing = await db_session.scalar(select(func.count()).select_from(ActiveGamePlayer))
    assert playing == 2


async def _another_arena(db_session, minutes: int = 5) -> Arena:
    """A second running arena of the same conference (task 48.39 a runs several controls at once)."""
    now = datetime.now(UTC)
    item = Arena(base_time_ms=60_000, increment_ms=0, starts_at=now - timedelta(minutes=minutes),
                 ends_at=now + timedelta(minutes=30), conference="central")
    db_session.add(item)
    await db_session.commit()
    return item


async def test_every_running_arena_of_a_conference_gets_its_bot_game(db_session, runner, running, no_celery_publish):
    """
    Owner, 28.12.2026: in the 1+1 arena of a conference the bots had 0 games - since task 48.39 (a) a conference runs
    several arenas at once, and one bot-vs-bot game for the whole conference always went to the lowest-numbered arena.
    Now each arena gets one, up to the conference's cap, which keeps bots idle for people.
    """
    second = await _another_arena(db_session)
    third = await _another_arena(db_session, minutes=3)
    await runner.tick(mono=0.0)
    await runner.settle()
    games = (await db_session.execute(select(ArenaGame))).scalars().all()
    # The two 1+0 arenas: as many bot games (none), so the quickest controls go first, the 3+2 of `running` waits.
    assert sorted(game.arena_id for game in games) == sorted([second.id, third.id])[:house_bots.MAX_BOT_GAMES_PER_CONFERENCE]
    assert len({game.arena_id for game in games}) == len(games) == house_bots.MAX_BOT_GAMES_PER_CONFERENCE  # one an arena
    bots = set(runner.bots)
    assert all(game.white_id in bots and game.black_id in bots for game in games)
    playing = await db_session.scalar(select(func.count()).select_from(ActiveGamePlayer))
    assert playing == 4 and len(runner.bots) - playing >= house_bots.BOTS_KEPT_FOR_PEOPLE   # two stay free for people
    await runner.tick(mono=5.0)                        # the conference's cap: the 3+2 waits its turn
    await runner.settle()
    assert await db_session.scalar(select(func.count()).select_from(ArenaGame).where(ArenaGame.arena_id == running.id)) == 0


async def test_the_arena_with_the_fewest_bot_games_takes_the_next_pair(db_session, runner, running, no_celery_publish,
                                                                     monkeypatch):
    """The pass is ordered by the bot-vs-bot games each arena has had, not by its number: every table fills in turn."""
    monkeypatch.setattr(house_bots, "MAX_BOT_GAMES_PER_CONFERENCE", 1)
    await runner.tick(mono=0.0)                         # the only arena: its first bot game
    await runner.settle()
    first = (await db_session.execute(select(ArenaGame))).scalars().one()
    assert first.arena_id == running.id
    # That game is over: its bots are free again (the arena's row of the game stays).
    await db_session.execute(ActiveGamePlayer.__table__.delete())
    await db_session.commit()
    second = await _another_arena(db_session)
    assert second.id > running.id
    await runner.tick(mono=5.0)
    await runner.settle()
    newest = (await db_session.execute(select(ArenaGame).order_by(ArenaGame.id.desc()))).scalars().first()
    assert newest.id != first.id and newest.arena_id == second.id


async def test_among_arenas_with_as_many_bot_games_the_quickest_control_goes_first(db_session, runner, running,
                                                                                    no_celery_publish, monkeypatch):
    """
    Owner, 28.12.2026: three arenas started together and the 1+0 stayed empty - the 5+3 and the 5+0 took the games by
    their lower ids. Among equals the quickest control goes first (its game frees the bots soonest).
    """
    monkeypatch.setattr(house_bots, "MAX_BOT_GAMES_PER_CONFERENCE", 1)
    bullet = await _another_arena(db_session)            # 1+0, a higher id than the 3+2 of `running`
    assert bullet.id > running.id
    await runner.tick(mono=0.0)
    await runner.settle()
    game = (await db_session.execute(select(ArenaGame))).scalars().one()
    assert game.arena_id == bullet.id


async def test_bots_stay_free_for_people_when_a_person_is_already_playing_a_bot(db_session, runner, running,
                                                                                 no_celery_publish):
    """
    Independent review: a bot-vs-bot game is never cut short, so the conference starts one only while
    BOTS_KEPT_FOR_PEOPLE of its bots stay free after it, people's games counted - one bot game and one person-vs-bot
    game leave three free, and a second bot game would leave one for every person who comes in any arena.
    """
    person = await _person(db_session, "hb_reserve_person", 1400)
    await arena.join(db_session, running, person)
    assert await arena.ready(db_session, running, person) == {"waiting": True}
    second = await _another_arena(db_session)
    await runner.tick(mono=1_000.0)                     # the person waits a little; the second arena: a bot game
    # The bot's first move ends before the next pass (task 39.223): the tests' in-memory SQLite is one connection for
    # every session, so when the move's write to the games table failed beside the pass, its rollback undid the pass's
    # open transaction - the person's game lost its arena_games row (1 run in 4). On PostgreSQL each session has its own.
    await runner.settle()
    assert await arena.ready(db_session, running, person) == {"waiting": True}
    await runner.tick(mono=1_000.0 + house_bots.HUMAN_WAIT_S)     # the person gets a bot
    await runner.settle()
    games = (await db_session.execute(select(ArenaGame))).scalars().all()
    assert sorted(game.arena_id for game in games) == sorted([running.id, second.id])
    assert await db_session.scalar(select(func.count()).select_from(ActiveGamePlayer)) == 4
    await _another_arena(db_session, minutes=2)
    await runner.tick(mono=1_020.0)                     # under the conference's cap of 2, but only 2 bots would stay free
    await runner.settle()
    # No new game anywhere - not in the new arena, nor in the person's arena, which has had no bot-vs-bot game yet.
    assert await db_session.scalar(select(func.count()).select_from(ArenaGame)) == 2


async def test_the_switch_stops_new_pairs(db_session, runner, running, no_celery_publish):
    await switches.pause(house_bots.SWITCH)
    person = await _person(db_session, "hb_paused_wait", 1500)
    await arena.join(db_session, running, person)
    await arena.ready(db_session, running, person)
    await runner.tick(mono=0.0)
    await runner.tick(mono=60.0)
    assert await db_session.scalar(select(func.count()).select_from(ArenaGame)) == 0
    await switches.resume(house_bots.SWITCH)


async def test_a_name_a_person_holds_is_never_played(db_session, runner):
    await _person(db_session, "QueenBot_C", 1800)          # registered before the names were reserved
    bots = await house_bots.bot_users(db_session, ["central"])
    assert "QueenBot_C" not in {bot.username for bot in bots.values()} and len(bots) == 5


async def test_a_failing_arena_step_never_stops_the_bots_moves(db_session, runner, running, no_celery_publish,
                                                                 monkeypatch):
    await runner.tick(mono=0.0)                     # a bot-vs-bot game starts, white (a bot) moves
    await runner.settle()

    async def broken(*args, **kwargs):
        raise RuntimeError("the waiting list is unreachable")

    monkeypatch.setattr(arena, "waiting_ids", broken)
    await runner.tick(mono=5.0)                     # the pairing fails, black (a bot) still answers
    await runner.settle()
    game = (await db_session.execute(select(ArenaGame))).scalar_one()
    state = await state_manager.get_game_state(game.game_id)
    assert len(state["moves_uci"].split()) == 2


async def test_a_failed_roster_refresh_keeps_the_known_bots(db_session, runner, running, monkeypatch):
    await runner.tick(mono=0.0)
    known = dict(runner.bots)
    assert len(known) == len(house_bots.HOUSE_BOT_LEVELS)

    async def raced(db, conferences):
        return None                                 # another process was creating a bot at the same moment

    monkeypatch.setattr(house_bots, "bot_users", raced)
    await runner.tick(mono=house_bots.SCHEDULE_EVERY_S + 1)
    assert runner.bots == known
    assert runner._last_refresh == 0.0              # the refresh is tried again on the next pass


async def test_a_bot_is_paired_only_with_the_person_it_was_sent_to(db_session, running, no_celery_publish):
    from src.db import redis as redis_module

    closer, sent_to = await _person(db_session, "hb_closer", 1000), await _person(db_session, "hb_sent_to", 1400)
    bots = await house_bots.bot_users(db_session, ["central"])
    pawn = next(uid for uid, bot in bots.items() if bot.username == "PawnBot_C")
    for user_id in (closer.id, sent_to.id, pawn):
        await arena.join(db_session, running, await db_session.get(User, user_id))
    now = str(datetime.now(UTC).timestamp())
    await redis_module.redis_client.hset(arena._wait_key(running.id), mapping={str(closer.id): now, str(sent_to.id): now})

    await arena.ready(db_session, running, await db_session.get(User, pawn), partners={sent_to.id})
    game = (await db_session.execute(select(ArenaGame))).scalar_one()
    assert {game.white_id, game.black_id} == {pawn, sent_to.id}      # not the 1000 player, though nearer to the bot


async def test_a_process_that_does_not_lead_neither_pairs_nor_moves(db_session, runner, running, no_celery_publish):
    await runner.tick(mono=0.0)                     # under the lead: a bot-vs-bot game, white moves
    await runner.settle()
    game = (await db_session.execute(select(ArenaGame))).scalar_one()
    await runner.tick(mono=1.0)                     # black's move is being thought over...
    runner._lead_until = float("-inf")              # ...when the lead lapses (a slow pass, Redis gone)
    await runner.settle()
    state = await state_manager.get_game_state(game.game_id)
    assert len(state["moves_uci"].split()) == 1     # the new leader plays it, not this process
    assert game.game_id not in runner._thinking


async def test_a_stored_bot_rating_follows_its_level(db_session, monkeypatch):
    # A new measurement (task 41.37) changes a level's rating: the bot's user row takes it on the next refresh.
    first = await house_bots.bot_users(db_session, ["central"])
    pawn_id = next(uid for uid, bot in first.items() if bot.username == "PawnBot_C")
    levels = tuple((piece, 940 if piece == "Pawn" else rating, strength, style, slip)
                   for piece, rating, strength, style, slip in house_bots.HOUSE_BOT_LEVELS)
    monkeypatch.setattr(house_bots, "HOUSE_BOT_LEVELS", levels)
    await house_bots.bot_users(db_session, ["central"])
    pawn = await db_session.get(User, pawn_id)
    await db_session.refresh(pawn)
    assert (pawn.bullet_rating, pawn.blitz_rating, pawn.rapid_rating, pawn.classical_rating) == (940, 940, 940, 940)


def test_the_strength_measurement_schedule():
    from scripts.calibrate_bots import HOUSE_NEIGHBOURS, house_level, house_schedule

    knight = house_level("house:Knight")
    assert (knight.rating, knight.strength, knight.slip) == (1150, 800, 0.0)
    assert house_level("house:Knight@1000").strength == 1000
    tried = house_level("house:Pawn@750/0.3")                     # a strength and a slip share to try (41.40)
    assert (tried.rating, tried.strength, tried.slip) == (house_level("house:Pawn").rating, 750, 0.3)
    measured = {"archetype:a": 950, "archetype:b": 1010, "archetype:c": 1300, "archetype:d": 600, "archetype:e": 2200}
    specs = house_schedule(["house:Knight"], measured, rounds=2, anchor_movetime=1.0)
    opponents = {spec.black if spec.white == "house:Knight" else spec.white for spec in specs}
    # The anchors within HOUSE_ANCHOR_SPAN of 1150 and the four bots measured nearest to it.
    assert opponents == {"anchor:1350", "anchor:1600", "archetype:a", "archetype:b", "archetype:c", "archetype:d"}
    assert len(opponents) == 2 + HOUSE_NEIGHBOURS
    assert len(specs) == len(opponents) * 2 * 2                   # both colours, two rounds


def test_house_bot_names_are_reserved():
    from src.services.registration import is_reserved

    assert is_reserved("RookBot_W") and is_reserved("rookbot_w")


async def test_a_bot_already_in_a_live_game_is_refused_quietly(db_session, runner, running, no_celery_publish):
    """
    Task 51.6: arena.ready refuses a presser in a live game outside the arena (self_in_game). The bot's own press is
    caught like any refusal: no exception for the runner's loop, no game, and the bot does not stay on the line; the
    person it was sent to keeps waiting for someone else.
    """
    from src.db import redis as redis_module

    person = await _person(db_session, "hb_person", 1200)
    bots = await house_bots.bot_users(db_session, ["central"])
    pawn = next(uid for uid, bot in bots.items() if bot.username == "PawnBot_C")
    for user_id in (person.id, pawn):
        await arena.join(db_session, running, await db_session.get(User, user_id))
    await redis_module.redis_client.hset(arena._wait_key(running.id),
                                         mapping={str(person.id): str(datetime.now(UTC).timestamp())})
    await state_manager.initialize_game(90_003, pawn, person.id + 1000, 180_000, 0)   # the bot is busy elsewhere

    person_id = person.id                       # the refusal rolls the session back and expires loaded rows

    await runner._ready(db_session, running, pawn, person_id)

    assert await db_session.scalar(select(func.count()).select_from(ArenaGame)) == 0
    assert await arena.waiting_ids(running.id) == {person_id}   # the row the runner goes on with is still readable


async def test_a_bot_raced_in_by_another_process_fails_the_flush_and_is_read_next_pass(db_session, monkeypatch):
    """
    Task 39.49: the insert of a new bot reaches the database at the flush inside the loop, so a duplicate name created by
    another process meanwhile fails there; bot_users catches it (None, rolled back), and the next pass reads the rows.
    """
    from sqlalchemy import insert

    wanted = house_bots.roster("central")[0].username
    real_flush = db_session.flush
    raced: list[bool] = []

    async def flush_after_a_rival(*args, **kwargs):
        if not raced:   # the other process wins the name between our read and our insert
            raced.append(True)
            await db_session.execute(insert(User).values(username=wanted, hashed_password=house_bots.NO_LOGIN,
                                                          is_bot=True))
        return await real_flush(*args, **kwargs)

    monkeypatch.setattr(db_session, "flush", flush_after_a_rival)
    assert await house_bots.bot_users(db_session, ["central"]) is None
    monkeypatch.setattr(db_session, "flush", real_flush)
    db_session.expire_all()
    bots = await house_bots.bot_users(db_session, ["central"])
    assert bots is not None and len(bots) == len(house_bots.roster("central"))


async def test_a_refusal_in_one_arena_does_not_skip_the_next_arenas(db_session, runner, running, monkeypatch):
    """
    Production 16.12.2026, right after a restart: a refusal in one arena's step rolls the shared session back, which
    expires every loaded Arena row, and reading the next row's id was a lazy load - MissingGreenlet, so the whole pairing
    pass failed and every later arena waited for the next pass. Each arena is read again by id before its step.
    """
    now = datetime.now(UTC)
    second = Arena(base_time_ms=60_000, increment_ms=0, starts_at=now - timedelta(minutes=5),
                   ends_at=now + timedelta(minutes=40), conference="central")
    db_session.add(second)
    await db_session.commit()
    first_id, second_id = running.id, second.id
    stepped: list[int] = []

    async def refusing_step(db, row, clock):
        stepped.append(row.id)
        await db.rollback()                         # what a refusal in _ready does to the shared session

    monkeypatch.setattr(runner, "_arena_step", refusing_step)
    monkeypatch.setattr(runner, "_play_moves", _nothing)
    failures: list[str] = []
    monkeypatch.setattr(house_bots.logger, "exception", lambda msg, *args: failures.append(msg % args))

    await runner.tick(mono=0.0)

    assert stepped == [second_id, first_id]           # both stepped; the 1+0 first (the quickest control, 28.12)
    assert failures == []


async def _nothing() -> None:
    return None
