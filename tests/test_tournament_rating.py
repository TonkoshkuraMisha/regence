# --- FILE: tests/test_tournament_rating.py ---
"""
All tournaments are rated (owner decision, 15.11): a player's tournament game changes their rating in the tournament's
time-control category; an abandoned started game and a resignation mid-game are a rated loss;
unplayed games do not change the rating. A player with the fair-play flag plays them unrated (owner decision 15.12.2026).
A withdrawal is one transaction (task 39.146): cut midway it leaves nothing and can be repeated, and each game is decided
under its own lock.
"""

from datetime import UTC, datetime

from sqlalchemy import select, update

from src.core.errors import DomainError
from src.core.moments import as_utc
from src.models.game import Game
from src.models.tournament import Tournament, TournamentGame
from src.models.user import User
from src.services import tournaments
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


async def _results(db, tournament_id: int) -> dict[int, str | None]:
    """The tournament's game results as the database has them now (a column query: no stale rows of this session)."""
    rows = await db.execute(select(TournamentGame.id, TournamentGame.result)
                            .where(TournamentGame.tournament_id == tournament_id))
    return {game_id: result for game_id, result in rows.all()}


async def test_a_withdrawal_cut_midway_leaves_nothing_and_can_be_repeated(client, token_user_1, test_user_1, db_session,
                                                                          monkeypatch):
    # Task 39.146 (cold audit 23.12): the mark was committed before the losses, so a withdrawal cut midway (a game
    # closed by a parallel save, a dropped request) left the player's games without a result - the started one without
    # its rated loss - and a repeat was refused (tournament_game_closed). The mark and every loss commit together now.
    before, games = await _rating(db_session, test_user_1.id)
    t = create(client, token_user_1, WEAK)
    game, _, _ = my_game(t)
    start(client, token_user_1, t, game)
    results = await _results(db_session, t["id"])
    real, calls = tournaments._advance_round_robin, []

    async def cut_on_the_second_loss(db, tournament):
        calls.append(1)
        if len(calls) == 2:
            raise DomainError("tournament_game_closed")
        await real(db, tournament)

    monkeypatch.setattr(tournaments, "_advance_round_robin", cut_on_the_second_loss)
    assert client.post(f"/api/v1/tournaments/{t['id']}/withdraw", headers=auth(token_user_1)).status_code == 409
    assert len(calls) == 2                                       # cut after the started game's forfeit
    withdrawn = await db_session.scalar(select(Tournament.withdrawn_at).where(Tournament.id == t["id"]))
    assert withdrawn is None and await _results(db_session, t["id"]) == results
    assert await _rating(db_session, test_user_1.id) == (before, games)
    assert await _forfeit_rows(db_session, test_user_1.id) == []

    monkeypatch.setattr(tournaments, "_advance_round_robin", real)
    done = client.post(f"/api/v1/tournaments/{t['id']}/withdraw", headers=auth(token_user_1))
    assert done.status_code == 200, done.text
    me = t["my_seat"]
    assert all(g["result"] is not None for g in done.json()["games"] if me in (g["white_seat"], g["black_seat"]))
    # The forfeit re-reads the tournament under its lock: the mark set before it is kept (Session.refresh drops it).
    assert await db_session.scalar(select(Tournament.withdrawn_at).where(Tournament.id == t["id"])) is not None
    after, games_after = await _rating(db_session, test_user_1.id)
    assert after < before and games_after == games + 1
    assert await _forfeit_rows(db_session, test_user_1.id) == [(game["id"], before, after)]


async def test_a_start_landing_before_the_withdrawal_locks_the_game_makes_it_a_rated_loss(
        client, token_user_1, test_user_1, db_session, monkeypatch):
    # Task 39.146: the withdrawal decided "started or not" from a read without the game's lock, so a start (one
    # conditional UPDATE, task 45.17 B-7) landing in between gave an unrated loss for a game the player had started.
    # Here the start's UPDATE lands right after the withdrawal's read, in the withdrawal's own session but not
    # synchronised into its rows - they stay stale, as another transaction's commit would leave them. Lock contention
    # itself is proved on a real PostgreSQL (tests/integration/test_tournament_races.py).
    before, games = await _rating(db_session, test_user_1.id)
    t = create(client, token_user_1, WEAK)
    game, _, _ = my_game(t)
    real, landed = tournaments.games_of, []

    async def start_lands_after_the_read(db, tournament_id, **kwargs):
        rows = await real(db, tournament_id, **kwargs)
        if not landed:
            landed.append(1)
            # Not synchronised into the session's rows: like another transaction's commit, the rows read stay stale.
            await db.execute(update(TournamentGame).where(TournamentGame.id == game["id"])
                             .values(started_at=datetime.now(UTC)).execution_options(synchronize_session=False))
        return rows

    monkeypatch.setattr(tournaments, "games_of", start_lands_after_the_read)
    assert client.post(f"/api/v1/tournaments/{t['id']}/withdraw", headers=auth(token_user_1)).status_code == 200
    assert landed
    assert await db_session.scalar(select(Tournament.withdrawn_at).where(Tournament.id == t["id"])) is not None
    after, games_after = await _rating(db_session, test_user_1.id)
    assert after < before and games_after == games + 1
    assert await _forfeit_rows(db_session, test_user_1.id) == [(game["id"], before, after)]


async def test_a_start_that_read_the_game_open_does_not_claim_it_after_the_withdrawal(client, token_user_1, test_user_1,
                                                                                      db_session, monkeypatch):
    # Task 39.146: a start reads the game open (player_game), then claims it with one conditional UPDATE. One that
    # waited on the withdrawal's lock of the game claimed it once the withdrawal had closed it: a fair-play session for
    # a game whose result was already written. The claim now also requires the game to have no result.
    # The start runs in the test's session, whose rows were read before the withdrawal (the stale read of a start
    # that then waited on the game's lock); the withdrawal is a request of its own.
    t = create(client, token_user_1, WEAK)
    game, _, _ = my_game(t)
    user = await db_session.get(User, test_user_1.id)
    stale = await tournaments.player_game(db_session, user, game["id"])
    assert client.post(f"/api/v1/tournaments/{t['id']}/withdraw", headers=auth(token_user_1)).status_code == 200

    async def read_before_the_withdrawal(db, user, tournament_game_id):
        return stale

    monkeypatch.setattr(tournaments, "player_game", read_before_the_withdrawal)
    started = await tournaments.start_player_game(db_session, user, game["id"])
    assert (started.already_started, started.forfeited) == (True, False)
    claimed = await db_session.scalar(select(TournamentGame.started_at).where(TournamentGame.id == game["id"]))
    assert claimed is None


async def test_the_withdrawal_moment_comes_from_the_modules_clock(client, token_user_1, db_session, monkeypatch):
    # Bug class 7 (task 39.146): the moment of a withdrawal is read through tournaments._now, which a test can set.
    moment = datetime(2026, 12, 23, 18, 0, tzinfo=UTC)
    t = create(client, token_user_1, WEAK)
    monkeypatch.setattr(tournaments, "_now", lambda: moment)
    assert client.post(f"/api/v1/tournaments/{t['id']}/withdraw", headers=auth(token_user_1)).status_code == 200
    withdrawn = await db_session.scalar(select(Tournament.withdrawn_at).where(Tournament.id == t["id"]))
    assert as_utc(withdrawn) == moment
