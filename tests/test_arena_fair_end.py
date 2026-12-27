# --- FILE: tests/test_arena_fair_end.py ---
"""Fair arena end (task 33.1): last start, results after the last game, forfeit, early draw, ordering."""

from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import select

from src.models.arena import Arena, ArenaGame
from src.models.game import Game, GameStatus
from src.services import arena
from src.services.game_state import state_manager
from tests.state_setup import set_state_fields

API = "/api/v1/arenas"


def auth(token: str) -> dict:
    return {"Authorization": f"Bearer {token}"}


def blitz(now: datetime, *, started: timedelta, left: timedelta) -> Arena:
    return Arena(base_time_ms=180_000, increment_ms=2_000, starts_at=now - started, ends_at=now + left)


async def _game(db, item: Arena, white, black) -> int:
    game = Game(white_player_id=white.id, black_player_id=black.id, status=GameStatus.IN_PROGRESS)
    db.add(game)
    await db.flush()
    db.add(ArenaGame(arena_id=item.id, game_id=game.id, white_id=white.id, black_id=black.id))
    await db.flush()
    return game.id


def test_last_start_leaves_time_for_one_game():
    now = datetime(2026, 11, 17, 19, 0, tzinfo=UTC)
    item = Arena(base_time_ms=180_000, increment_ms=2_000, starts_at=now, ends_at=now + timedelta(minutes=60))
    # 3+2: 2 x (3 min + 40 x 2 s) = 8 min 40 s until the end.
    assert arena.last_start(item) == now + timedelta(minutes=60) - timedelta(minutes=8, seconds=40)
    assert arena.pairing_open(item, now + timedelta(minutes=51)) is True
    assert arena.pairing_open(item, now + timedelta(minutes=52)) is False
    assert arena.status(item, now + timedelta(minutes=52)) == "closing"
    assert arena.status(item, now + timedelta(minutes=61), open_games=1) == "closing"   # waiting for the last game
    assert arena.status(item, now + timedelta(minutes=61), open_games=0) == "finished"


async def test_no_pairs_after_last_start_but_open_games_still_count(client, db_session, test_user_1, test_user_2,
                                                                     token_user_1):
    now = datetime.now(UTC)
    item = blitz(now, started=timedelta(minutes=5), left=timedelta(minutes=50))
    db_session.add(item)
    await db_session.commit()
    for user in (test_user_1, test_user_2):
        await arena.join(db_session, item, user)
    item.ends_at = now + timedelta(minutes=5)                                          # the last start has already passed
    await db_session.commit()
    closed = client.post(f"{API}/{item.id}/ready", headers=auth(token_user_1))
    assert closed.status_code == 409 and closed.json()["detail"]["code"] == "arena_pairing_closed"

    # A game started before the last start runs past the arena end — the results wait for it and count it.
    item.ends_at = now - timedelta(minutes=1)
    game_id = await _game(db_session, item, test_user_1, test_user_2)
    await db_session.commit()
    view = client.get(f"{API}/{item.id}").json()
    assert (view["status"], view["open_games"]) == ("closing", 1)
    await arena.on_game_finished(db_session, game_id, "1-0", termination="resignation", plies=60)
    await db_session.commit()
    final = client.get(f"{API}/{item.id}").json()
    assert final["status"] == "finished"
    assert [(s["username"], s["score"]) for s in final["standings"]] == [("player1", 2), ("player2", 0)]


async def test_early_agreed_draw_scores_nothing(db_session, test_user_1, test_user_2):
    now = datetime.now(UTC)
    item = blitz(now, started=timedelta(minutes=5), left=timedelta(minutes=50))
    db_session.add(item)
    await db_session.commit()
    for user in (test_user_1, test_user_2):
        await arena.join(db_session, item, user)
    quick = await _game(db_session, item, test_user_1, test_user_2)
    await arena.on_game_finished(db_session, quick, "1/2-1/2", termination="draw_agreement", plies=6)
    played = await _game(db_session, item, test_user_2, test_user_1)
    await arena.on_game_finished(db_session, played, "1/2-1/2", termination="draw_agreement", plies=60)
    by_rule = await _game(db_session, item, test_user_1, test_user_2)
    await arena.on_game_finished(db_session, by_rule, "1/2-1/2", termination="stalemate", plies=8)
    await db_session.commit()
    rows = {g.game_id: (g.white_points, g.black_points)
            for g in (await db_session.execute(select(ArenaGame))).scalars()}
    assert rows[quick] == (0, 0)            # agreed draw before move 10
    assert rows[played] == (1, 1)
    assert rows[by_rule] == (1, 1)          # a draw by the rules — as usual


async def test_only_a_repeated_short_game_of_a_pair_scores_nothing(db_session, test_user_1, test_user_2):
    # P2-14 and TD-34 (owner decisions 15.12 and 16.12.2026, option "c"): the first short decisive game of a pair counts
    # as usual (a quick mate, an opponent resigning to cost the leader a win), a repeat scores nothing for either side -
    # no berserk bonus, no win, no streak - and an abandoned game always counts. A Swiss round keeps every result.
    now = datetime.now(UTC)
    item = blitz(now, started=timedelta(minutes=5), left=timedelta(minutes=50))
    db_session.add(item)
    await db_session.commit()
    for user in (test_user_1, test_user_2):
        await arena.join(db_session, item, user)
    first = await _game(db_session, item, test_user_1, test_user_2)
    (await db_session.scalar(select(ArenaGame).where(ArenaGame.game_id == first))).white_berserk = True
    await db_session.flush()        # berserk is its own request in the game; the sessions do not autoflush (39.140)
    await arena.on_game_finished(db_session, first, "1-0", termination="resignation", plies=arena.MIN_DECISIVE_PLIES - 1)
    repeat = await _game(db_session, item, test_user_2, test_user_1)
    (await db_session.scalar(select(ArenaGame).where(ArenaGame.game_id == repeat))).black_berserk = True
    await db_session.flush()
    await arena.on_game_finished(db_session, repeat, "0-1", termination="checkmate", plies=7)
    dropped = await _game(db_session, item, test_user_1, test_user_2)
    await arena.on_game_finished(db_session, dropped, "1-0", termination="abandoned", plies=4)
    await db_session.commit()
    rows = {g.game_id: (g.white_points, g.black_points)
            for g in (await db_session.execute(select(ArenaGame))).scalars()}
    assert rows[first] == (arena.points(1.0, 0) + arena.BERSERK_BONUS, 0)
    assert rows[repeat] == (0, 0)
    assert rows[dropped] == (arena.points(1.0, 0), 0)
    winner = await arena._player(db_session, item.id, test_user_1.id)
    assert (winner.wins, winner.streak, winner.games) == (2, 1, 3)


@pytest.mark.parametrize("earlier_ending, honest_win_counts", [
    ("abandoned", True), ("fair_play", True), ("resignation", False), (None, False),
])
async def test_an_earlier_short_game_that_always_counts_does_not_void_the_next(
        db_session, test_user_1, test_user_2, earlier_ending, honest_win_counts):
    """Task 39.211: the pair's earlier short game ended by an abandoned game or a fair-play decision - its win stands
    (SHORT_WIN_ALWAYS_COUNTS), and it no longer voids the pair's next honest short win as a "repeat". The ending is the
    game row's termination, as finish_game writes it; an old row without one keeps the rule as it was."""
    now = datetime.now(UTC)
    item = blitz(now, started=timedelta(minutes=5), left=timedelta(minutes=50))
    db_session.add(item)
    await db_session.commit()
    for user in (test_user_1, test_user_2):
        await arena.join(db_session, item, user)
    earlier = await _game(db_session, item, test_user_1, test_user_2)
    (await db_session.get(Game, earlier)).termination = earlier_ending
    await db_session.flush()
    await arena.on_game_finished(db_session, earlier, "1-0", termination=earlier_ending, plies=4)
    honest = await _game(db_session, item, test_user_2, test_user_1)
    await arena.on_game_finished(db_session, honest, "1-0", termination="resignation", plies=6)
    await db_session.commit()
    row = await db_session.scalar(select(ArenaGame).where(ArenaGame.game_id == honest))
    assert (row.white_points > 0) is honest_win_counts


def test_the_short_game_rule():
    short = arena.MIN_DECISIVE_PLIES - 1
    assert not arena.short_game_voided("1-0", short, "resignation", None, pair_had_short_game=False)
    assert arena.short_game_voided("1-0", short, "resignation", None, pair_had_short_game=True)
    assert arena.short_game_voided("0-1", short, "checkmate", None, pair_had_short_game=True)
    assert not arena.short_game_voided("1-0", short, "fair_play", None, pair_had_short_game=True)
    assert not arena.short_game_voided("1-0", short, "abandoned", None, pair_had_short_game=True)
    assert not arena.short_game_voided("1-0", arena.MIN_DECISIVE_PLIES, "resignation", None, pair_had_short_game=True)
    assert not arena.short_game_voided("1/2-1/2", short, "draw_agreement", None, pair_had_short_game=True)
    assert not arena.short_game_voided("1-0", None, "timeout", "black", pair_had_short_game=True)


async def test_a_voided_short_win_moves_no_performance(db_session, test_user_1, test_user_2):
    # Performance is the first tie-break: a short win scored 0 must not lift it either (P2-14, review of #1154).
    now = datetime.now(UTC)
    item = blitz(now, started=timedelta(minutes=5), left=timedelta(minutes=50))
    db_session.add(item)
    await db_session.commit()
    for user in (test_user_1, test_user_2):
        await arena.join(db_session, item, user)
    counted = await _game(db_session, item, test_user_1, test_user_2)
    await arena.on_game_finished(db_session, counted, "1-0", termination="resignation", plies=4)
    voided = await _game(db_session, item, test_user_1, test_user_2)
    await arena.on_game_finished(db_session, voided, "1-0", termination="resignation", plies=4)
    full = await _game(db_session, item, test_user_2, test_user_1)
    await arena.on_game_finished(db_session, full, "1-0", termination="checkmate", plies=40)
    await db_session.commit()
    table, _ = await arena.results(db_session, item.id, with_summary=False)
    row = {r["username"]: r for r in table}
    # The first short win and the forty-ply loss count (+400 and -400 around the opponent's rating); the repeat does not.
    assert row[test_user_1.username]["performance"] == row[test_user_2.username]["rating"]


async def test_no_show_loses_and_unknown_abort_closes_without_points(client, db_session, test_user_1, test_user_2,
                                                                      token_user_1, token_user_2):
    now = datetime.now(UTC)
    item = blitz(now, started=timedelta(minutes=5), left=timedelta(minutes=50))
    db_session.add(item)
    await db_session.commit()
    for token in (token_user_1, token_user_2):
        client.post(f"{API}/{item.id}/join", headers=auth(token))
    client.post(f"{API}/{item.id}/ready", headers=auth(token_user_1))
    game_id = client.post(f"{API}/{item.id}/ready", headers=auth(token_user_2)).json()["game_id"]
    assert await arena.is_arena_game(db_session, game_id) is True

    # White did not make a first move — the timeout cancels the game: in the arena it is a loss for White.
    aborted = await state_manager.abort_game(db_session, game_id)
    assert aborted["status"] == "aborted"
    record = (await db_session.execute(select(ArenaGame).where(ArenaGame.game_id == game_id))).scalar_one()
    await db_session.refresh(record)
    assert (record.result, record.white_points, record.black_points) == ("0-1", 0, 2)

    # Cancellation during reconciliation after a failure (side unknown) — game closed without points, results do not hang.
    other = await _game(db_session, item, test_user_1, test_user_2)
    assert await arena.on_game_aborted(db_session, other, None) is True
    await db_session.commit()
    assert await arena.open_games(db_session, item.id) == 0



async def test_a_no_show_keeps_the_berserk_marks_of_the_game_state(client, db_session, test_user_1, test_user_2,
                                                                  token_user_1, token_user_2):
    """Review of 39.207 (task 39.217): the no-show path closed the arena game without copying the state's berserk marks,
    so a berserk lost from the row stayed lost. The mark is copied; the win by no-show still brings no bonus."""
    now = datetime.now(UTC)
    item = blitz(now, started=timedelta(minutes=5), left=timedelta(minutes=50))
    db_session.add(item)
    await db_session.commit()
    for token in (token_user_1, token_user_2):
        client.post(f"{API}/{item.id}/join", headers=auth(token))
    client.post(f"{API}/{item.id}/ready", headers=auth(token_user_1))
    game_id = client.post(f"{API}/{item.id}/ready", headers=auth(token_user_2)).json()["game_id"]
    await state_manager.redis.hset(state_manager._get_key(game_id), mapping={"black_berserk": "1"})   # the state only

    assert (await state_manager.abort_game(db_session, game_id))["status"] == "aborted"
    record = (await db_session.execute(select(ArenaGame).where(ArenaGame.game_id == game_id))).scalar_one()
    await db_session.refresh(record)
    assert record.black_berserk is True and not record.white_berserk
    assert (record.result, record.black_points) == ("0-1", 2)


async def test_the_no_show_is_the_side_to_move_even_when_black_starts(client, db_session, test_user_1, test_user_2,
                                                                       token_user_1, token_user_2):
    # Task 42.1: the no-show was "White at version 0" - in a game from a position with Black to move it blamed White.
    now = datetime.now(UTC)
    item = blitz(now, started=timedelta(minutes=5), left=timedelta(minutes=50))
    db_session.add(item)
    await db_session.commit()
    for token in (token_user_1, token_user_2):
        client.post(f"{API}/{item.id}/join", headers=auth(token))
    client.post(f"{API}/{item.id}/ready", headers=auth(token_user_1))
    game_id = client.post(f"{API}/{item.id}/ready", headers=auth(token_user_2)).json()["game_id"]
    await set_state_fields(game_id, {"turn": "black"})

    assert (await state_manager.abort_game(db_session, game_id))["status"] == "aborted"
    record = (await db_session.execute(select(ArenaGame).where(ArenaGame.game_id == game_id))).scalar_one()
    await db_session.refresh(record)
    assert (record.result, record.white_points, record.black_points) == ("1-0", 2, 0)

@pytest.mark.parametrize("results, expected", [
    ([], None),
    ([(1500, 1.0), (1500, 0.0)], 1500),
    ([(1600, 1.0), (1400, 1.0)], 1900),
])
def test_performance(results, expected):
    assert arena.performance(results) == expected


async def test_equal_points_ranked_by_performance(db_session, test_user_1, test_user_2):
    from src.models.user import User

    now = datetime.now(UTC)
    item = blitz(now, started=timedelta(minutes=5), left=timedelta(minutes=50))
    strong = User(username="strong", hashed_password="x")
    weak = User(username="weak", hashed_password="x")
    db_session.add_all([item, strong, weak])
    await db_session.commit()
    for user, rating in ((test_user_1, 1500), (test_user_2, 1500), (strong, 2200), (weak, 900)):
        player = await arena.join(db_session, item, user)
        player.rating = rating
    await db_session.commit()
    # Both score 2 points, but player1 with a win over a strong player, player2 over a weak one.
    g1 = await _game(db_session, item, test_user_1, strong)
    await arena.on_game_finished(db_session, g1, "1-0", termination="resignation", plies=50)
    g2 = await _game(db_session, item, test_user_2, weak)
    await arena.on_game_finished(db_session, g2, "1-0", termination="resignation", plies=50)
    await db_session.commit()
    table, _ = await arena.results(db_session, item.id, with_summary=False)
    assert [row["username"] for row in table[:2]] == ["player1", "player2"]
    assert table[0]["performance"] > table[1]["performance"]
