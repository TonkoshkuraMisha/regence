# --- FILE: tests/test_arena_swiss.py ---
"""Swiss between humans (task 17.2): first round with a bye, round advancement on game completion, tournament end."""

from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import select

from src.models.arena import Arena, ArenaGame, ArenaPlayer
from src.models.game import Game, GameStatus
from src.models.user import User
from src.services import arena
from src.services.game_state import state_manager
from tests.state_setup import set_state_fields

API = "/api/v1/arenas"


def auth(token: str) -> dict:
    return {"Authorization": f"Bearer {token}"}


@pytest.fixture
async def swiss(db_session, test_user_1, test_user_2):
    third = User(username="player3", hashed_password="x", blitz_rating=1100, rapid_rating=1100)
    db_session.add(third)
    now = datetime.now(UTC)
    item = Arena(base_time_ms=600_000, increment_ms=5_000, format="swiss", rounds=2,
                 starts_at=now - timedelta(minutes=1), ends_at=now + timedelta(hours=3))
    db_session.add(item)
    await db_session.commit()
    for user in (test_user_1, test_user_2, third):
        await arena.join(db_session, item, user)
    return item, third


async def _games(db, arena_id: int, rnd: int) -> list[ArenaGame]:
    return list((await db.execute(select(ArenaGame).where(ArenaGame.arena_id == arena_id, ArenaGame.round == rnd))).scalars())


async def test_rounds_with_bye_and_finish(client, db_session, swiss):
    item, third = swiss
    view = client.get(f"{API}/{item.id}").json()
    assert (view["format"], view["current_round"], view["rounds"], view["status"]) == ("swiss", 1, 2, "running")
    first = await _games(db_session, item.id, 1)
    assert len(first) == 1
    paired = {first[0].white_id, first[0].black_id}
    bye = next(p for p in (await db_session.execute(select(ArenaPlayer).where(ArenaPlayer.arena_id == item.id))).scalars()
               if p.user_id not in paired)
    assert (bye.byes, bye.score, bye.games) == (1, 2, 1)

    # The round's game finished the normal way — the second round is built, the bye goes to another player.
    await state_manager.finish_game(db_session, first[0].game_id, "1-0", termination="resignation")
    await db_session.refresh(item)
    assert item.current_round == 2
    second = await _games(db_session, item.id, 2)
    assert len(second) == 1 and bye.user_id in {second[0].white_id, second[0].black_id}

    # The second round's game is real (not a draw without play): the first round players are already free.
    second_game = await db_session.get(Game, second[0].game_id)
    assert second_game.status == GameStatus.IN_PROGRESS
    await state_manager.finish_game(db_session, second[0].game_id, "1/2-1/2", termination="agreement")
    await db_session.refresh(item)
    assert item.finished_at is not None
    final = client.get(f"{API}/{item.id}").json()
    assert final["status"] == "finished"
    assert sum(s["score"] for s in final["standings"]) == 2 + 2 + 2 + 2   # a win, a draw (1+1), two bye rounds


async def test_play_button_is_only_for_arenas(client, swiss, token_user_1):
    item, _ = swiss
    response = client.post(f"{API}/{item.id}/ready", headers=auth(token_user_1))
    assert response.status_code == 409 and response.json()["detail"]["code"] == "arena_not_running"


async def test_lonely_swiss_ends_without_games(db_session, test_user_1):
    now = datetime.now(UTC)
    item = Arena(base_time_ms=600_000, increment_ms=5_000, format="swiss", rounds=3,
                 starts_at=now - timedelta(minutes=1), ends_at=now + timedelta(hours=3))
    db_session.add(item)
    await db_session.commit()
    await arena.join(db_session, item, test_user_1)
    await arena.advance_swiss(db_session, item)
    assert item.finished_at is not None and arena.status(item) == "finished"
    assert await _games(db_session, item.id, 1) == []


async def test_schedule_has_a_swiss_slot(db_session):
    await arena.ensure_schedule(db_session, datetime(2026, 11, 15, 11, 0, tzinfo=UTC))
    swiss = (await db_session.execute(select(Arena).where(Arena.format == "swiss"))).scalars().all()
    # Sunday, six hours over five conferences: every Swiss kind of the schedule (task 48.39) - 3+2 of 7 rounds, 5+3 of 6,
    # 10+5 and 15+10 of 5.
    assert {(s.rounds, s.base_time_ms, s.increment_ms) for s in swiss} == {
        (7, 180_000, 2_000), (6, 300_000, 3_000), (5, 600_000, 5_000), (5, 900_000, 10_000)}


async def test_a_first_move_no_show_in_the_last_game_of_a_round_starts_the_next_round(db_session, swiss):
    """
    Task 42.14 (external review of 07.12): the first-move timeout aborted the round's last game and gave the no-show's
    opponent the win, but the next round waited until somebody opened the arena page (GET /arenas/{id} advances it).
    Now the abort advances the round itself, as a normal finish does. No page is opened in this test.
    """
    item, _third = swiss
    await arena.advance_swiss(db_session, item)   # the first round (here a page view would start it)
    await db_session.commit()
    first = await _games(db_session, item.id, 1)
    assert await state_manager.check_first_move_abort_timeout(db_session, first[0].game_id, timeout_ms=0)
    await db_session.refresh(item)
    assert item.current_round == 2
    assert len(await _games(db_session, item.id, 2)) == 1


async def test_a_reconciled_abort_also_starts_the_next_round(db_session, swiss, monkeypatch):
    """The same for an abort finished by the reconciliation after a crash (the side is unknown: no points)."""
    item, _third = swiss
    await arena.advance_swiss(db_session, item)   # the first round (here a page view would start it)
    await db_session.commit()
    first = await _games(db_session, item.id, 1)
    game_id = first[0].game_id
    assert await state_manager.claim_game_end(game_id, "*", "aborted", status="aborted")
    assert await state_manager._finish_pending_game(game_id) == "aborted"
    await db_session.refresh(item)
    assert item.current_round == 2


@pytest.mark.parametrize("send_fails", [False, True])
async def test_the_next_round_starts_after_game_over_even_if_a_send_fails(db_session, swiss, send_fails, caplog):
    """
    Review of 42.14: with a connection manager the round follows game_over, and a failed send does not stop it. Since task
    39.105 the sends run off the timeout pass, so a failed one is logged rather than raised, and the other player still
    gets game_over.
    """
    item, _third = swiss
    await arena.advance_swiss(db_session, item)
    await db_session.commit()
    first = await _games(db_session, item.id, 1)
    sent: list[str] = []

    class Manager:
        async def send_personal_message(self, payload, user_id):
            sent.append(payload["event"])
            if send_fails:
                raise ConnectionError("socket closed")

        async def broadcast_to_spectators(self, game_id, payload):
            sent.append(payload["event"])

    assert await state_manager.check_first_move_abort_timeout(db_session, first[0].game_id, Manager(), timeout_ms=0)
    assert sent == ["game_over", "game_over", "game_over"]   # both players, then the spectators
    assert ("failed: socket closed" in caplog.text) == send_fails
    await db_session.refresh(item)
    assert item.current_round == 2


async def test_an_arena_no_show_is_told_as_a_win_by_no_show(db_session, swiss):
    """
    Owner's decision of 12.12.2026 (task 46.5): the arena counts a first-move no-show as a win for the other side, so the
    game_over the players and spectators get names the side that did not move - the screen says "win by no-show",
    not "aborted".
    """
    item, _third = swiss
    await arena.advance_swiss(db_session, item)
    await db_session.commit()
    first = await _games(db_session, item.id, 1)
    sent: list[dict] = []

    class Manager:
        async def send_personal_message(self, payload, user_id):
            sent.append(payload)

        async def broadcast_to_spectators(self, game_id, payload):
            sent.append(payload)

    await state_manager.check_first_move_abort_timeout(db_session, first[0].game_id, Manager(), timeout_ms=0)
    assert sent and all(p["event"] == "game_over" and p["reason"] == "aborted" for p in sent)
    assert {p.get("no_show") for p in sent} == {"white"}      # White was to move and did not


async def test_a_black_no_show_after_whites_move_is_a_black_no_show(db_session, swiss):
    """Task 46.5, review: White moved, Black never did - the words and the arena both name Black."""
    item, _third = swiss
    await arena.advance_swiss(db_session, item)
    await db_session.commit()
    first = await _games(db_session, item.id, 1)
    await set_state_fields(first[0].game_id, {"turn": "black", "state_version": "1"})
    sent: list[dict] = []

    class Manager:
        async def send_personal_message(self, payload, user_id):
            sent.append(payload)

        async def broadcast_to_spectators(self, game_id, payload):
            sent.append(payload)

    await state_manager.check_first_move_abort_timeout(db_session, first[0].game_id, Manager(), timeout_ms=0)
    assert {p.get("no_show") for p in sent} == {"black"}
    record = (await db_session.execute(select(ArenaGame).where(ArenaGame.game_id == first[0].game_id))).scalar_one()
    await db_session.refresh(record)
    assert record.result == "1-0"                              # and the arena gave the win to White


async def test_a_drain_met_while_pairing_defers_the_round_instead_of_draws(client, db_session, swiss, monkeypatch):
    """
    Owner's review of 11.12.2026: a drain that began after advance_swiss's own check made every remaining pair a draw
    without play. Now the round is not opened at all (no number, no bye point, no game), the page still answers, and
    the next advance after the restart opens it whole. On a real PostgreSQL: tests/integration/test_arena_round_races.py.
    """
    from src.services import drain
    from src.services.matchmaker import MatchmakingError

    item, _ = swiss

    async def draining() -> None:
        raise MatchmakingError("server_draining")

    restarted = drain.ensure_accepting_games
    monkeypatch.setattr(drain, "ensure_accepting_games", draining)
    view = client.get(f"{API}/{item.id}")
    assert view.status_code == 200 and view.json()["current_round"] == 0
    assert await _games(db_session, item.id, 1) == []
    players = (await db_session.execute(select(ArenaPlayer).where(ArenaPlayer.arena_id == item.id))).scalars().all()
    assert all((p.byes, p.score, p.games) == (0, 0, 0) for p in players)

    monkeypatch.setattr(drain, "ensure_accepting_games", restarted)   # the restart is over
    assert client.get(f"{API}/{item.id}").json()["current_round"] == 1
    assert len(await _games(db_session, item.id, 1)) == 1


async def test_a_refused_start_with_nobody_busy_is_still_a_draw_without_play(db_session, swiss, monkeypatch):
    """Any other refusal of a pair's start keeps the old rule: that pair is a draw without play, the round goes on."""
    from src.services.matchmaker import MatchmakingError, matchmaker

    item, _ = swiss

    async def busy(*args, **kwargs):
        raise MatchmakingError("player_not_found")

    monkeypatch.setattr(matchmaker, "prepare_round_game", busy)
    await arena.advance_swiss(db_session, item)
    await db_session.commit()
    await db_session.refresh(item)
    assert item.current_round == 1
    (drawn,) = await _games(db_session, item.id, 1)
    assert drawn.result == "1/2-1/2"


async def test_a_round_game_against_a_player_the_round_did_not_read_open_is_refused(db_session, test_user_1,
                                                                                 test_user_2):
    """Task 39.218: the round reads its players open under their account locks once (account_state.lock_open_accounts) and
    hands the set to every pair's start; a player missing from it - their closing committed first - gets no game, and
    nothing of the pair is written."""
    from src.services.matchmaker import MatchmakingError, matchmaker

    def no_row(session, game_id):
        raise AssertionError("the pair's own row must not be written")

    with pytest.raises(MatchmakingError) as refused:
        await matchmaker.prepare_round_game(db_session, test_user_1.id, test_user_2.id, 180_000, 0, no_row,
                                            {test_user_1.id})
    assert refused.value.code == "player_not_found"
    assert (await db_session.execute(select(Game.id))).first() is None


async def _busy_in_a_casual_game(db, *user_ids: int) -> None:
    """Each player holds a live casual game against someone outside the arena: in progress in the database and in Redis."""
    for n, user_id in enumerate(user_ids):
        outsider = User(username=f"casual{n}", hashed_password="x")
        db.add(outsider)
        await db.flush()
        game = Game(white_player_id=user_id, black_player_id=outsider.id, status=GameStatus.IN_PROGRESS, is_rated=False)
        db.add(game)
        await db.commit()
        await state_manager.initialize_game(game_id=game.id, white_id=user_id, black_id=outsider.id,
                                            base_time_ms=180_000, increment_ms=0)


async def test_a_player_busy_at_the_round_boundary_forfeits_and_the_opponent_scores_as_for_a_bye(db_session, swiss):
    """
    P2-13 (owner decision 15.12.2026): a player who keeps a casual game open over the round boundary gets 0, the free
    opponent a full point (2 arena points, as the bye); before, both got half a point and keeping a game open paid.
    """
    item, third = swiss
    players = (await db_session.execute(select(ArenaPlayer).where(ArenaPlayer.arena_id == item.id))).scalars().all()
    await _busy_in_a_casual_game(db_session, players[0].user_id)      # one player busy, the others free
    busy_id = players[0].user_id
    await arena.advance_swiss(db_session, item)
    await db_session.commit()
    (pair,) = await _games(db_session, item.id, 1)
    assert busy_id in (pair.white_id, pair.black_id)            # the seeding pairs the busy player (not the bye)
    free_id = pair.black_id if pair.white_id == busy_id else pair.white_id
    assert pair.result == ("0-1" if pair.white_id == busy_id else "1-0")
    earned = {pair.white_id: pair.white_points, pair.black_id: pair.black_points}
    assert (earned[busy_id], earned[free_id]) == (0, 2)
    rows = {p.user_id: p for p in (await db_session.execute(
        select(ArenaPlayer).where(ArenaPlayer.arena_id == item.id))).scalars()}
    for row in rows.values():
        await db_session.refresh(row)
    assert (rows[busy_id].score, rows[busy_id].games, rows[busy_id].wins) == (0, 1, 0)
    assert (rows[free_id].score, rows[free_id].games, rows[free_id].byes) == (2, 1, 0)   # a point, not a bye
    assert rows[free_id].wins == 1      # recorded as a win, counted as one (task 39.211)
    assert (await db_session.get(Game, pair.game_id)).status == GameStatus.ABORTED


async def test_both_players_busy_score_nothing(db_session, swiss):
    item, _ = swiss
    players = (await db_session.execute(select(ArenaPlayer).where(ArenaPlayer.arena_id == item.id))).scalars().all()
    await _busy_in_a_casual_game(db_session, *(p.user_id for p in players))
    await arena.advance_swiss(db_session, item)
    await db_session.commit()
    (pair,) = await _games(db_session, item.id, 1)
    assert (pair.result, pair.white_points, pair.black_points) == ("*", 0, 0)   # closed without a result


async def test_a_stale_current_game_key_does_not_make_a_free_player_forfeit(db_session, swiss, monkeypatch):
    """A Redis key whose game has finished in the database is not "busy" (review of #1155): the old draw without play."""
    from src.services.matchmaker import MatchmakingError, matchmaker

    item, _ = swiss
    players = (await db_session.execute(select(ArenaPlayer).where(ArenaPlayer.arena_id == item.id))).scalars().all()
    finished = Game(white_player_id=players[0].user_id, black_player_id=players[1].user_id,
                    status=GameStatus.COMPLETED, result="1-0")
    db_session.add(finished)
    await db_session.commit()
    for player in players:
        await state_manager.initialize_game(game_id=finished.id, white_id=player.user_id, black_id=99_500,
                                            base_time_ms=180_000, increment_ms=0)

    async def refused(*args, **kwargs):
        raise MatchmakingError("self_in_game")

    monkeypatch.setattr(matchmaker, "prepare_round_game", refused)
    assert await matchmaker.busy_ids(db_session, *(p.user_id for p in players)) == set()
    await arena.advance_swiss(db_session, item)
    await db_session.commit()
    (pair,) = await _games(db_session, item.id, 1)
    assert (pair.result, pair.white_points, pair.black_points) == ("1/2-1/2", 1, 1)


async def test_a_live_slot_of_a_game_in_progress_is_busy_without_a_redis_key(db_session, swiss):
    from src.models.active_game import ActiveGamePlayer
    from src.services.matchmaker import matchmaker

    item, third = swiss
    outsider = User(username="slot_only", hashed_password="x")
    db_session.add(outsider)
    await db_session.flush()
    live = Game(white_player_id=third.id, black_player_id=outsider.id, status=GameStatus.IN_PROGRESS, is_rated=False)
    db_session.add(live)
    await db_session.flush()
    db_session.add(ActiveGamePlayer(user_id=third.id, game_id=live.id))
    await db_session.commit()
    assert await matchmaker.busy_ids(db_session, third.id, outsider.id) == {third.id}

