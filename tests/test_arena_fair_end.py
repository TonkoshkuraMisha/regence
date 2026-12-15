# --- FILE: tests/test_arena_fair_end.py ---
"""Fair arena end (task 33.1): last start, results after the last game, forfeit, early draw, ordering."""

from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import select

from src.models.arena import Arena, ArenaGame
from src.models.game import Game, GameStatus
from src.services import arena
from src.services.game_state import state_manager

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


async def test_a_decisive_game_under_ten_plies_scores_nothing_for_either_side(db_session, test_user_1, test_user_2):
    # P2-14 (owner decision 15.12.2026): 1.e4 e5 and a resignation must not farm points - nor a berserk bonus, nor the
    # streak that lights the fire. Ten plies is a game; a Swiss round keeps every result.
    now = datetime.now(UTC)
    item = blitz(now, started=timedelta(minutes=5), left=timedelta(minutes=50))
    db_session.add(item)
    await db_session.commit()
    for user in (test_user_1, test_user_2):
        await arena.join(db_session, item, user)
    short = await _game(db_session, item, test_user_1, test_user_2)
    (await db_session.scalar(select(ArenaGame).where(ArenaGame.game_id == short))).white_berserk = True
    await arena.on_game_finished(db_session, short, "1-0", termination="resignation", plies=arena.MIN_DECISIVE_PLIES - 1)
    full = await _game(db_session, item, test_user_2, test_user_1)
    await arena.on_game_finished(db_session, full, "0-1", termination="checkmate", plies=arena.MIN_DECISIVE_PLIES)
    await db_session.commit()
    rows = {g.game_id: (g.white_points, g.black_points)
            for g in (await db_session.execute(select(ArenaGame))).scalars()}
    assert rows[short] == (0, 0)
    assert rows[full] == (0, 2)
    winner = await arena._player(db_session, item.id, test_user_1.id)
    assert (winner.score, winner.wins, winner.streak, winner.games) == (2, 1, 1, 2)


async def test_a_voided_short_win_moves_no_performance(db_session, test_user_1, test_user_2):
    # Performance is the first tie-break: a short win scored 0 must not lift it either (P2-14, review of #1154).
    now = datetime.now(UTC)
    item = blitz(now, started=timedelta(minutes=5), left=timedelta(minutes=50))
    db_session.add(item)
    await db_session.commit()
    for user in (test_user_1, test_user_2):
        await arena.join(db_session, item, user)
    short = await _game(db_session, item, test_user_1, test_user_2)
    await arena.on_game_finished(db_session, short, "1-0", termination="resignation", plies=4)
    full = await _game(db_session, item, test_user_2, test_user_1)
    await arena.on_game_finished(db_session, full, "1-0", termination="checkmate", plies=40)
    await db_session.commit()
    table, _ = await arena.results(db_session, item.id, with_summary=False)
    row = {r["username"]: r for r in table}
    # Only the forty-ply loss counts: the opponent's rating minus 400, not the average of a win and a loss.
    assert row[test_user_1.username]["performance"] == row[test_user_2.username]["rating"] - 400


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
    await state_manager.update_game_state(game_id, {"turn": "black"})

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
