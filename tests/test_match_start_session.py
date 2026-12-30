"""
A match start never holds a database connection while it talks to the players (task 51.4, src/services/matchmaker.py):
every start path - a lobby match from the queue, an accepted challenge, an accepted private link, a rematch and a direct
start (arena "Play") - sends match_found and the start-of-game pings with no transaction open on the session it was given.
Before, the game's commit was followed by a refresh and the players' marks, which opened a new transaction, and the sends
(up to 2 s each) ran inside it.

Also here: a challenge of an account that is closing cannot be accepted, and the game's first clock moment comes from the
injected game clock, not the wall clock.
"""

from datetime import UTC, datetime

import pytest
from sqlalchemy import select, update

from src.models.game import Game
from src.models.user import User
from src.services.connection_manager import manager
from src.services.game_state import state_manager
from src.services.matchmaker import MatchmakingError, matchmaker

START_MS = 1_000_000_000_000


class FixedClock:
    """The game clock pinned at one moment."""

    def __init__(self, now: int):
        self.now = now

    def now_ms(self) -> int:
        return self.now


async def _users(db_session, *names: str) -> list[User]:
    users = [User(username=f"ms_{name}", hashed_password="pw", bullet_rating=1500, blitz_rating=1500,
                  rapid_rating=1500, classical_rating=1500) for name in names]
    db_session.add_all(users)
    await db_session.commit()
    return users


@pytest.fixture
def sends(monkeypatch, db_session) -> list[tuple[int, str, bool]]:
    """Every message to a player during the test: (user, event, whether the test session had a transaction open)."""
    seen: list[tuple[int, str, bool]] = []

    async def spy(message, user_id):
        seen.append((int(user_id), str(message.get("event")), db_session.in_transaction()))

    monkeypatch.setattr(manager, "send_personal_message", spy)
    return seen


def _assert_sent_outside_a_transaction(sends: list[tuple[int, str, bool]], *players: int) -> None:
    assert {(uid, event) for uid, event, _ in sends} >= {(uid, "match_found") for uid in players}
    assert not [s for s in sends if s[2]], f"sent with a transaction open: {sends}"


async def test_a_queue_match_is_announced_with_no_transaction_open(db_session, sends):
    a, b = await _users(db_session, "qa", "qb")
    await matchmaker.join_queue(a.id, "qa", 1500, 180000, 0, db=db_session)
    await db_session.get(User, b.id)                       # the caller's own reads opened a transaction
    assert await matchmaker.join_queue(b.id, "qb", 1500, 180000, 0, db=db_session) is not None
    _assert_sent_outside_a_transaction(sends, a.id, b.id)


async def test_an_accepted_challenge_is_announced_with_no_transaction_open(db_session, sends):
    a, b = await _users(db_session, "ca", "cb")
    await matchmaker.join_queue(a.id, "ca", 1500, 180000, 0, db=db_session)
    await db_session.get(User, b.id)
    await matchmaker.accept_challenge(a.id, b.id, manager, db=db_session)
    _assert_sent_outside_a_transaction(sends, a.id, b.id)


async def test_an_accepted_link_is_announced_with_no_transaction_open(db_session, sends):
    a, b = await _users(db_session, "ia", "ib")
    invite = await matchmaker.create_private_invite(a.id, "ia", 1500, 180000, 0)
    await db_session.get(User, b.id)
    await matchmaker.start_game_from_invite(invite["code"], b.id, manager, db=db_session)
    _assert_sent_outside_a_transaction(sends, a.id, b.id)


async def test_a_rematch_is_announced_with_no_transaction_open(db_session, sends):
    from src.api.websockets import create_rematch_game
    a, b = await _users(db_session, "ra", "rb")
    await db_session.get(User, a.id)
    prev = {"white_id": a.id, "black_id": b.id, "base_time_ms": 180000, "increment_ms": 0, "is_rated": "true",
            "board_fen": "rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR w KQkq - 0 1", "pgn": ""}
    started = await create_rematch_game(db_session, prev, connection_manager=manager)
    assert started["white_id"] == b.id
    _assert_sent_outside_a_transaction(sends, a.id, b.id)


async def test_a_direct_start_with_a_callers_row_is_announced_with_no_transaction_open(db_session, sends):
    a, b = await _users(db_session, "da", "db")
    await db_session.get(User, a.id)
    rows: list[int] = []

    async def remember(_session, game_id: int) -> None:
        rows.append(game_id)

    await matchmaker.start_pvp_game(a.id, b.id, 180000, 0, connection_manager=manager, db=db_session, record=remember)
    assert rows
    _assert_sent_outside_a_transaction(sends, a.id, b.id)


async def test_a_callers_row_that_refuses_the_pair_leaves_no_game_and_a_usable_session(db_session, sends):
    """Task 39.234: the caller's hook may refuse the pair (an arena entry that left) - the game is rolled back with it,
    nothing is announced, and the caller's session goes on (the arena press tries the next opponent on it)."""
    a, b = await _users(db_session, "refuse_a", "refuse_b")
    a_id, b_id = a.id, b.id               # plain values: the refusal rolls the session back and expires the rows

    async def refuse(_session, _game_id: int) -> None:
        raise MatchmakingError("event_withdrawn")

    with pytest.raises(MatchmakingError) as err:
        await matchmaker.start_pvp_game(a_id, b_id, 180000, 0, connection_manager=manager, db=db_session, record=refuse)
    assert err.value.code == "event_withdrawn"
    assert not sends
    assert (await db_session.execute(select(Game.id))).first() is None
    assert await state_manager.get_active_game_id(a_id) is None
    started = await matchmaker.start_pvp_game(a_id, b_id, 180000, 0, connection_manager=manager, db=db_session)
    assert (await db_session.execute(select(Game.id))).scalars().all() == [started["game_id"]]


async def test_the_challenge_of_a_closing_account_cannot_be_accepted(db_session, sends):
    a, b = await _users(db_session, "close_a", "close_b")
    await matchmaker.join_queue(a.id, "close_a", 1500, 180000, 0, db=db_session)
    # account.request_deletion commits the request before it takes the challenge down: the window an acceptor can hit.
    a.deletion_requested_at = datetime.now(UTC)
    await db_session.commit()

    with pytest.raises(MatchmakingError) as err:
        await matchmaker.accept_challenge(a.id, b.id, manager, db=db_session)
    assert err.value.code == "challenge_gone"
    assert not sends
    assert await state_manager.get_active_game_id(b.id) is None
    assert a.id not in [p["user_id"] for p in await matchmaker.get_queue_players()]   # taken down, not left for others
    # A queue join of the other player skips it too and publishes their own challenge.
    assert await matchmaker.join_queue(b.id, "close_b", 1500, 180000, 0, db=db_session) is None


async def test_a_deletion_committed_between_the_check_and_the_take_still_refuses(db_session, sends, monkeypatch):
    """Review of #858: the first open-account read passes, the deletion commits, then the acceptor takes the challenge."""
    a, b = await _users(db_session, "late_a", "late_b")
    await matchmaker.join_queue(a.id, "late_a", 1500, 180000, 0, db=db_session)
    from src.services import matchmaker as matchmaker_module

    real_take = matchmaker_module.delete_hash_if_field_equal

    async def deletion_lands_before_the_take(client, key, *args):
        if key == f"queue:prefs:{a.id}":
            # account.request_deletion's commit (the in-memory SQLite has one connection, so it is written through it).
            await db_session.execute(update(User).where(User.id == a.id).values(deletion_requested_at=datetime.now(UTC)))
            await db_session.commit()
        return await real_take(client, key, *args)

    # The take is a compare-and-delete since task 39.221.
    monkeypatch.setattr(matchmaker_module, "delete_hash_if_field_equal", deletion_lands_before_the_take)
    with pytest.raises(MatchmakingError) as err:
        await matchmaker.accept_challenge(a.id, b.id, manager, db=db_session)
    assert err.value.code == "challenge_gone"
    assert not sends
    assert await state_manager.get_active_game_id(b.id) is None
    assert a.id not in [p["user_id"] for p in await matchmaker.get_queue_players()]   # not put back in the lobby
    assert await matchmaker.redis.get(f"matchmaking:reserve:{b.id}") is None         # the reservation is released


async def test_the_game_starts_at_the_injected_clock(db_session, monkeypatch):
    monkeypatch.setattr(state_manager, "clock", FixedClock(START_MS))
    a, b = await _users(db_session, "ta", "tb")
    await matchmaker.join_queue(a.id, "ta", 1500, 180000, 0, db=db_session)
    game_id = await matchmaker.accept_challenge(a.id, b.id, None, db=db_session)
    game = (await db_session.execute(select(Game).where(Game.id == game_id))).scalar_one()
    assert game.last_move_at == START_MS
