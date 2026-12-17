# --- FILE: tests/test_tournament_rating.py ---
"""
All tournaments are rated (owner decision, 15.11): a player's tournament game changes their rating in the tournament's
time-control category; an abandoned started game and a resignation mid-game are a rated loss;
unplayed games do not change the rating. A player with the fair-play flag plays them unrated (owner decision 15.12.2026).
"""

from sqlalchemy import select

from src.models.game import Game
from src.models.user import User
from src.services.rating import classify_time_control
from tests.bot_script import ask_tournament_bot
from tests.test_tournament_play import FOOLS_MATE, SAVE, auth, create, my_game, save_body, start

CATEGORY = classify_time_control(300_000, 2_000)
# Weak opponents (archetypes ~800-1000): losing to them noticeably lowers the player's rating from 1200.
WEAK = [{"kind": "archetype", "id": a} for a in ("rusher", "quiet", "pawn_keeper")]


async def _rating(db, user_id: int) -> tuple[int, int]:
    user = await db.get(User, user_id)
    await db.refresh(user)
    return user.rating_for(CATEGORY), user.games_played_for(CATEGORY)


async def test_win_against_stronger_bot_raises_rating(client, token_user_1, test_user_1, db_session, published_simulations):
    before, games = await _rating(db_session, test_user_1.id)
    t = create(client, token_user_1)
    game, color, opponent = my_game(t)
    start(client, token_user_1, t, game)
    # Fool's mate: playing Black this is a win, playing White a loss.
    ask_tournament_bot(client, token_user_1, opponent, color, FOOLS_MATE)
    saved = client.post(SAVE, headers=auth(token_user_1), json=save_body(game, color, opponent)).json()
    after, games_after = await _rating(db_session, test_user_1.id)
    won = color == "black"
    assert (after > before) is won and (after < before) is not won
    assert games_after == games + 1
    assert (saved["rating_before"], saved["rating_after"], saved["rating_delta"]) == (before, after, after - before)
    record = (await db_session.execute(select(Game).where(Game.id == saved["game_id"]))).scalar_one()
    assert record.is_rated is True
    delta = record.white_rating_delta if color == "white" else record.black_rating_delta
    assert delta == after - before
    # Task 46.7: the change is in the rating ledger too, so the chart and the refunds see it.
    from src.models.rating_history import RatingHistory
    entry = (await db_session.execute(select(RatingHistory).where(RatingHistory.game_id == saved["game_id"]))).scalar_one()
    assert (entry.user_id, entry.kind, entry.rating_before, entry.rating_after) == (test_user_1.id, "game", before, after)


async def test_abandoned_game_is_a_rated_loss(client, token_user_1, test_user_1, db_session):
    before, games = await _rating(db_session, test_user_1.id)
    t = create(client, token_user_1, WEAK)
    game, _, _ = my_game(t)
    start(client, token_user_1, t, game)
    assert start(client, token_user_1, t, game, "report").json()["forfeited"] is False    # not confirmed - nothing changes
    after, games_after = await _rating(db_session, test_user_1.id)
    assert (after, games_after) == (before, games)
    assert start(client, token_user_1, t, game, "forfeit").json()["forfeited"] is True
    after, games_after = await _rating(db_session, test_user_1.id)
    assert after < before and games_after == games + 1
    # Cold audit 16.12.2026, item 5: the forfeit has no game row, and its change is in the ledger all the same.
    assert await _forfeit_rows(db_session, test_user_1.id) == [(game["id"], before, after)]
    # The rating chart shows it: a point without a game that leads to the tournament.
    history = client.get(f"/api/v1/profile/{test_user_1.username}/rating-history", params={"category": CATEGORY},
                         headers=auth(token_user_1)).json()
    forfeit = [p for p in history["points"] if p["kind"] == "forfeit"]
    assert forfeit == [{"game_id": None, "finished_at": forfeit[0]["finished_at"], "rating": after,
                        "delta": after - before, "color": None, "result": None, "kind": "forfeit",
                        "tournament_id": t["id"]}]


async def test_two_tabs_confirming_the_same_restart_lose_once(client, token_user_1, test_user_1, db_session):
    # Review of 17.12: both tabs read the game before either wrote the loss. The second, once it holds the lock, finds
    # the result already written and gets tournament_game_closed - not a second ledger row and a 500.
    import pytest

    from src.core.errors import DomainError
    from src.services import tournaments as tournament_service

    user_id = test_user_1.id
    before, games = await _rating(db_session, user_id)
    t = create(client, token_user_1, WEAK)
    game, _, _ = my_game(t)
    start(client, token_user_1, t, game)
    user = await db_session.get(User, user_id)
    first = await tournament_service.player_game(db_session, user, game["id"])
    second = await tournament_service.player_game(db_session, user, game["id"])   # read before the first wrote
    await tournament_service.record_forfeit(db_session, user_id, first)
    with pytest.raises(DomainError) as refused:
        await tournament_service.record_forfeit(db_session, user_id, second)
    assert refused.value.code == "tournament_game_closed"
    await db_session.rollback()
    after, games_after = await _rating(db_session, user_id)
    assert after < before and games_after == games + 1
    assert len(await _forfeit_rows(db_session, user_id)) == 1


async def _forfeit_rows(db, user_id: int) -> list[tuple[int, int, int]]:
    """The player's forfeit rows of the ledger: (tournament game, rating before, rating after)."""
    from src.models.rating_history import RatingHistory
    rows = (await db.execute(select(RatingHistory).where(RatingHistory.user_id == user_id,
                                                         RatingHistory.kind == "forfeit"))).scalars().all()
    assert all(row.game_id is None and row.category == CATEGORY for row in rows)
    return [(row.tournament_game_id, row.rating_before, row.rating_after) for row in rows]


async def test_withdrawal_rates_only_the_started_game(client, token_user_1, test_user_1, db_session):
    before, games = await _rating(db_session, test_user_1.id)
    t = create(client, token_user_1, WEAK)
    client.post(f"/api/v1/tournaments/{t['id']}/withdraw", headers=auth(token_user_1))
    unchanged, games_unchanged = await _rating(db_session, test_user_1.id)
    assert (unchanged, games_unchanged) == (before, games)       # no game was started - the rating is unchanged

    t2 = create(client, token_user_1, WEAK)
    game, _, _ = my_game(t2)
    start(client, token_user_1, t2, game)
    client.post(f"/api/v1/tournaments/{t2['id']}/withdraw", headers=auth(token_user_1))
    after, games_after = await _rating(db_session, test_user_1.id)
    assert after < before and games_after == games + 1          # only the started game counts
    assert await _forfeit_rows(db_session, test_user_1.id) == [(game["id"], before, after)]


async def test_a_flagged_players_bot_tournament_games_are_unrated(client, token_user_1, test_user_1, db_session,
                                                                  published_simulations):
    # Owner decision 15.12.2026 (task 39.83): a player with the fair-play flag plays unrated - against bots too. The
    # game, the forfeit and the withdrawal leave the rating, the game count and the ledger as they were.
    from src.models.rating_history import RatingHistory

    test_user_1.is_cheater = True
    await db_session.commit()
    before = await _rating(db_session, test_user_1.id)
    t = create(client, token_user_1)
    game, color, opponent = my_game(t)
    start(client, token_user_1, t, game)
    ask_tournament_bot(client, token_user_1, opponent, color, FOOLS_MATE)
    saved = client.post(SAVE, headers=auth(token_user_1), json=save_body(game, color, opponent)).json()
    assert saved["rating_delta"] is None and saved["rating_after"] is None
    record = (await db_session.execute(select(Game).where(Game.id == saved["game_id"]))).scalar_one()
    assert record.is_rated is False
    assert (await db_session.execute(select(RatingHistory).where(RatingHistory.user_id == test_user_1.id))).first() is None

    t2 = create(client, token_user_1, WEAK)
    game2, _, _ = my_game(t2)
    start(client, token_user_1, t2, game2)
    assert start(client, token_user_1, t2, game2, "forfeit").json()["forfeited"] is True
    t3 = create(client, token_user_1, WEAK)
    game3, _, _ = my_game(t3)
    start(client, token_user_1, t3, game3)
    client.post(f"/api/v1/tournaments/{t3['id']}/withdraw", headers=auth(token_user_1))
    assert await _rating(db_session, test_user_1.id) == before
