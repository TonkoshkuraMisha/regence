# --- FILE: tests/test_tournament_simulation.py ---
"""Simulation of bot-versus-bot games in a tournament (task 15.2)."""

import chess
import pytest
from sqlalchemy import func, select

from src.models.game import Game
from src.models.tournament import Tournament, TournamentGame, TournamentPlayer
from src.models.user import User
from src.services import tournament_simulation as sim
from src.services import tournaments as service

API = "/api/v1/tournaments"
FOOLS_MATE = ["f2f3", "e7e5", "g2g4", "d8h4"]


def auth(token: str) -> dict:
    return {"Authorization": f"Bearer {token}"}


def create(client, token, fmt="round_robin", size=4):
    bots = [{"kind": "bot", "id": b} for b in ("morphy", "philidor", "staunton")]
    return client.post(API, headers=auth(token), json={"format": fmt, "size": size, "participants": bots}).json()


def fools_mate(white, black):
    return FOOLS_MATE, "0-1", "checkmate"


class FirstMoveBot:
    """Deterministic "bot": the first legal move in alphabetical order."""

    def choose_move(self, fen):
        board = chess.Board(fen)
        return {"uci": min(m.uci() for m in board.legal_moves)}


def test_bot_games_of_the_first_round_are_queued(client, token_user_1, published_simulations):
    t = create(client, token_user_1)
    bot_games = [g for g in t["games"] if g["round"] == 1 and t["my_seat"] not in (g["white_seat"], g["black_seat"])]
    assert published_simulations == [g["id"] for g in bot_games]
    assert len(bot_games) == 1  # in a round of four there is one bot game, the other is the player's


@pytest.mark.asyncio
async def test_simulated_game_is_saved_marked_and_recorded(client, db_session, token_user_1):
    t = create(client, token_user_1)
    tgame_id = next(g["id"] for g in t["games"] if g["round"] == 1 and t["my_seat"] not in (g["white_seat"], g["black_seat"]))

    follow_up = await sim.simulate(db_session, tgame_id, play=fools_mate)
    assert follow_up == []  # the round is not closed: the player's game has not been played

    tgame = await db_session.get(TournamentGame, tgame_id)
    await db_session.refresh(tgame)
    game = await db_session.get(Game, tgame.game_id)
    assert tgame.result == "0-1" and game.is_simulation and not game.is_rated
    players = {p.seat: p for p in (await db_session.execute(
        select(TournamentPlayer).where(TournamentPlayer.tournament_id == t["id"]))).scalars()}
    assert f'[White "{sim._pgn_name(players[tgame.white_seat])}"]' in game.pgn
    assert "Qh4#" in game.pgn and game.termination == "checkmate"

    # Queueing the same game again does not play it a second time.
    assert await sim.simulate(db_session, tgame_id, play=fools_mate) == []
    assert (await db_session.execute(select(func.count(Game.id)))).scalar_one() == 1


@pytest.mark.asyncio
async def test_next_round_bot_games_open_after_the_players_game(
        client, db_session, token_user_1, published_simulations,
):
    t = create(client, token_user_1)
    me = t["my_seat"]
    round1 = [g for g in t["games"] if g["round"] == 1]
    bot_game = next(g for g in round1 if me not in (g["white_seat"], g["black_seat"]))
    my_game = next(g for g in round1 if me in (g["white_seat"], g["black_seat"]))

    await sim.simulate(db_session, bot_game["id"], play=fools_mate)
    tournament = await db_session.get(Tournament, t["id"])
    await service.record_result(db_session, tournament, await db_session.get(TournamentGame, my_game["id"]), "1-0")
    await db_session.refresh(tournament)
    assert tournament.current_round == 2

    published_simulations.clear()
    state = client.get(f"{API}/{t['id']}", headers=auth(token_user_1)).json()
    round2_bots = [g["id"] for g in state["games"] if g["round"] == 2 and me not in (g["white_seat"], g["black_seat"])]
    assert published_simulations == round2_bots


@pytest.mark.asyncio
async def test_bots_only_round_continues_by_itself(client, db_session, token_user_1):
    # Knockout of 8: the player (the weakest) plays seed 1, the three other matches are bots against each other.
    bots = ["morphy", "philidor", "staunton", "anderssen", "paulsen", "zukertort"]
    participants = [{"kind": "bot", "id": b} for b in bots] + [{"kind": "archetype", "id": "combinator"}]
    t = client.post(API, headers=auth(token_user_1),
                    json={"format": "knockout", "size": 8, "participants": participants}).json()
    tournament = await db_session.get(Tournament, t["id"])
    queue = [g.id for g in await service.simulatable_games(db_session, tournament)]
    assert len(queue) == 3
    while queue:  # like a worker: every game played returns the next ones
        queue = queue[1:] + await sim.simulate(db_session, queue[0], play=fools_mate)
    await db_session.refresh(tournament)
    assert tournament.current_round == 1  # waiting for the player's game


@pytest.mark.asyncio
async def test_simulated_game_hidden_from_bot_archive(client, db_session, token_user_1):
    t = create(client, token_user_1)
    bot_game = next(g for g in t["games"] if g["round"] == 1 and t["my_seat"] not in (g["white_seat"], g["black_seat"]))
    await sim.simulate(db_session, bot_game["id"], play=fools_mate)
    tgame = await db_session.get(TournamentGame, bot_game["id"])
    await db_session.refresh(tgame)
    game = await db_session.get(Game, tgame.game_id)
    white = (await db_session.get(User, game.white_player_id)).username
    archive = client.get(f"/api/v1/profile/{white}/games").json()
    assert archive["total"] == 0 and archive["items"] == []
    # And the game itself opens via the link from the tournament.
    assert "Qh4#" in client.get(f"/api/v1/profile/games/{game.id}/pgn").text


def test_play_game_limits_length_and_adjudicates():
    judged = []

    def judge(board):
        judged.append(board.ply())
        return "1/2-1/2"

    moves, result, termination = sim.play_game(FirstMoveBot(), FirstMoveBot(), max_plies=6, judge=judge)
    assert len(moves) == 6 and result == "1/2-1/2" and termination == "adjudication" and judged == [6]


def test_adjudication_without_engine_uses_material(monkeypatch):
    monkeypatch.setattr(sim, "analyse_with_stockfish", lambda **kwargs: {})
    assert sim.adjudicate(chess.Board("4k3/8/8/8/8/8/8/3QK3 w - - 0 1")) == "1-0"
    assert sim.adjudicate(chess.Board("3qk3/8/8/8/8/8/8/4K3 w - - 0 1")) == "0-1"
    assert sim.adjudicate(chess.Board("4k3/8/8/8/8/8/8/4K3 w - - 0 1")) == "1/2-1/2"


def test_simulation_bots_search_shallower():
    from src.services.bots import BOT_INSTANCES

    morphy = TournamentPlayer(seat=1, kind="bot", bot_key="morphy", rating=1900)
    bot = sim.bot_for(morphy)
    assert bot is not BOT_INSTANCES["morphy"]  # we do not touch the shared bot instance
    assert bot.search_depth <= sim.SIM_MAX_DEPTH and bot.time_limit <= sim.SIM_TIME_LIMIT_S
    archetype = sim.bot_for(TournamentPlayer(seat=2, kind="archetype", bot_key="archetype:rusher", rating=700))
    assert archetype.search_depth <= sim.SIM_MAX_DEPTH
    with pytest.raises(ValueError):
        sim.bot_for(TournamentPlayer(seat=3, kind="user", rating=1200))



async def _bot_game(client, db_session, token):
    """The round-1 bot-vs-bot game of a fresh tournament, and its two seats."""
    t = create(client, token)
    tgame_id = next(g["id"] for g in t["games"] if g["round"] == 1 and t["my_seat"] not in (g["white_seat"], g["black_seat"]))
    tgame = await db_session.get(TournamentGame, tgame_id)
    seats = {p.seat: p for p in (await db_session.execute(
        select(TournamentPlayer).where(TournamentPlayer.tournament_id == t["id"]))).scalars()}
    return tgame, seats[tgame.white_seat], seats[tgame.black_seat]


@pytest.mark.asyncio
async def test_no_transaction_is_open_while_the_engine_plays(client, db_session, token_user_1):
    """Task 43.14 (P2-17): a whole engine game used to run inside the session's open transaction."""
    tgame, _, _ = await _bot_game(client, db_session, token_user_1)
    seen: list[bool] = []

    def play(white, black):
        seen.append(db_session.in_transaction())
        return fools_mate(white, black)

    await sim.simulate(db_session, tgame.id, play=play)
    assert seen == [False]
    await db_session.refresh(tgame)
    assert tgame.result == "0-1"


@pytest.mark.asyncio
async def test_a_broken_bot_loses_by_decision_instead_of_coming_back_forever(client, db_session, token_user_1):
    """Task 43.14 (P2-17): an unbuildable bot left the game claimed, retried every CLAIM_TIMEOUT, the round open."""
    tgame, white, _ = await _bot_game(client, db_session, token_user_1)
    white.kind, white.config_json = "personality", "{not json"
    await db_session.commit()

    def must_not_play(white, black):
        raise AssertionError("a game with a broken seat is not played")

    assert await sim.simulate(db_session, tgame.id, play=must_not_play) == []
    await db_session.refresh(tgame)
    game = await db_session.get(Game, tgame.game_id)
    assert tgame.result == "0-1" and game.termination == "adjudication" and game.is_simulation


def test_the_forfeit_result_of_broken_seats():
    assert sim.forfeit_result(white_ok=True, black_ok=False) == "1-0"
    assert sim.forfeit_result(white_ok=False, black_ok=True) == "0-1"
    assert sim.forfeit_result(white_ok=False, black_ok=False) == "1/2-1/2"


# --- task 45.17 B-8, owner decision of 13.12.2026: as many tournaments as one likes, but a fair share of the queue --------

def _knockout(client, token):
    """A knockout of 8: in the first round the player has one game and three bot games are played by the server."""
    bots = ["morphy", "philidor", "staunton", "anderssen", "paulsen", "zukertort"]
    participants = [{"kind": "bot", "id": b} for b in bots] + [{"kind": "archetype", "id": "combinator"}]
    return client.post(API, headers=auth(token), json={"format": "knockout", "size": 8, "participants": participants}).json()


@pytest.mark.asyncio
async def test_one_players_tournaments_hold_only_their_share_of_the_shared_queue(
        client, db_session, token_user_1, token_user_2, published_simulations,
):
    # Three tournaments of one player have nine bot games ready; the shared queue gets only the player's share.
    for _ in range(3):
        _knockout(client, token_user_1)
    first = list(published_simulations)
    assert len(first) == service.SIM_IN_FLIGHT_PER_OWNER
    # Polling the pages does not add more while the share is taken.
    for tournament_id in (await db_session.execute(select(Tournament.id))).scalars().all():
        client.get(f"{API}/{tournament_id}", headers=auth(token_user_1))
    assert len(set(published_simulations)) == service.SIM_IN_FLIGHT_PER_OWNER
    # Another player's tournament is not stuck behind them: its games go into the queue at once.
    published_simulations.clear()
    _knockout(client, token_user_2)
    assert len(published_simulations) == service.SIM_IN_FLIGHT_PER_OWNER
    # A finished game of the first player frees one place - and their next game takes it.
    follow = await sim.simulate(db_session, first[0], play=fools_mate)
    assert len(follow) == 1 and follow[0] not in first


@pytest.mark.asyncio
async def test_a_tournament_the_player_left_queues_and_plays_no_more_bot_games(
        client, db_session, token_user_1, published_simulations,
):
    t = _knockout(client, token_user_1)
    queued = list(published_simulations)
    assert client.post(f"{API}/{t['id']}/withdraw", headers=auth(token_user_1)).status_code == 200
    tournament = await db_session.get(Tournament, t["id"])
    await db_session.refresh(tournament)
    assert await service.simulatable_games(db_session, tournament) == []
    published_simulations.clear()
    client.get(f"{API}/{t['id']}", headers=auth(token_user_1))
    assert published_simulations == []
    # A game queued before the withdrawal is not played when the worker reaches it.
    assert await sim.simulate(db_session, queued[0], play=fools_mate) == []
    assert (await db_session.execute(select(func.count(Game.id)))).scalar_one() == 0


@pytest.mark.asyncio
async def test_the_share_is_counted_on_fresh_rows_not_on_games_the_session_already_holds(
        client, db_session, token_user_1, published_simulations,
):
    """
    Task 39.88: the worker's session had loaded the round's games before it counted the share; a game another worker had
    queued meanwhile still looked waiting in its identity map, so the owner got more than SIM_IN_FLIGHT_PER_OWNER.
    """
    from datetime import UTC, datetime

    from sqlalchemy import update

    from src.db.session import make_session_factory

    _knockout(client, token_user_1)
    tournament_id = await db_session.scalar(select(Tournament.id))
    other = make_session_factory(db_session.bind)()
    async with other:
        await other.execute(update(TournamentGame).values(queued_at=None))
        await other.commit()
    tournament = await db_session.get(Tournament, tournament_id)
    held = await service.simulatable_games(db_session, tournament)       # this session now holds the games, unqueued
    await db_session.commit()
    async with other:                                                     # meanwhile another worker queued one
        await other.execute(update(TournamentGame).where(TournamentGame.id == held[0].id)
                            .values(queued_at=datetime.now(UTC)))
        await other.commit()

    marked = await service.mark_for_queue(db_session, tournament)
    queued = await db_session.scalar(select(func.count(TournamentGame.id)).where(TournamentGame.queued_at.is_not(None)))
    assert len(marked) == 1 and queued == service.SIM_IN_FLIGHT_PER_OWNER


@pytest.mark.asyncio
async def test_the_fresh_count_keeps_the_callers_unflushed_changes(client, db_session, token_user_1, published_simulations):
    """Review of 39.88: the app's sessions do not autoflush; the fresh read must not overwrite what the caller set."""
    from sqlalchemy import update

    _knockout(client, token_user_1)
    await db_session.execute(update(TournamentGame).values(queued_at=None))   # free places: the fresh count is reached
    await db_session.commit()
    tournament = await db_session.get(Tournament, await db_session.scalar(select(Tournament.id)))
    game = (await service.simulatable_games(db_session, tournament))[0]
    with db_session.no_autoflush:
        game.increment_ms = 7_000                                      # set, not flushed, as in the app's sessions
        assert await service.mark_for_queue(db_session, tournament)
    stored = await db_session.scalar(select(TournamentGame.increment_ms).where(TournamentGame.id == game.id))
    assert stored == 7_000


@pytest.mark.asyncio
async def test_the_simulation_reads_the_tournaments_clock(client, db_session, token_user_1, monkeypatch):
    """Task 39.236: claim and the saved game read datetime.now beside tournaments._now - a test setting the tournament's
    clock saw a claim and a finish at the real time."""
    from datetime import UTC, datetime
    moment = datetime(2030, 1, 2, 3, 4, 5, tzinfo=UTC)
    monkeypatch.setattr(service, "_now", lambda: moment)
    t = create(client, token_user_1)
    tgame_id = next(g["id"] for g in t["games"] if g["round"] == 1 and t["my_seat"] not in (g["white_seat"], g["black_seat"]))
    await sim.simulate(db_session, tgame_id, play=fools_mate)
    tgame = await db_session.get(TournamentGame, tgame_id)
    await db_session.refresh(tgame)
    game = await db_session.get(Game, tgame.game_id)
    assert tgame.started_at.replace(tzinfo=UTC) == moment
    assert game.finished_at.replace(tzinfo=UTC) == moment
