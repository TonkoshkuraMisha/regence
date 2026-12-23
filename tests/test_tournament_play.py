# --- FILE: tests/test_tournament_play.py ---
"""
The player's game in a tournament (tasks 15.3, A.1-A.3): server-side game start, saving records the result in the tournament,
a repeated start and an unfair game are a loss, leaving the tournament, queueing bot games without an avalanche.
"""

import logging
import time
from datetime import UTC, datetime, timedelta

import chess
import pytest
from sqlalchemy import select, update

from src.models.tournament import TournamentGame
from tests.bot_script import ask_tournament_bot

API = "/api/v1/tournaments"
SAVE = "/api/v1/bots/save-game"
# Black mates: White moves first, so a game where the player has White loses and with Black wins.
FOOLS_MATE = ["f2f3", "e7e5", "g2g4", "d8h4"]
# A publish this slow (seconds) stands for a busy CI runner in the background-queueing test (task 39.159).
SLOW_PUBLISH_S = 0.3


def auth(token: str) -> dict:
    return {"Authorization": f"Bearer {token}"}


def create(client, token, participants=None, fmt="round_robin"):
    participants = participants or [{"kind": "bot", "id": b} for b in ("morphy", "philidor", "staunton")]
    body = {"format": fmt, "size": 4, "participants": participants, "base_time_ms": 300_000, "increment_ms": 2_000}
    return client.post(API, headers=auth(token), json=body).json()


def my_game(t):
    me = t["my_seat"]
    game = next(g for g in t["games"] if g["round"] == t["current_round"] and g["result"] is None
                and me in (g["white_seat"], g["black_seat"]))
    color = "white" if game["white_seat"] == me else "black"
    opponent_seat = game["black_seat"] if color == "white" else game["white_seat"]
    opponent = next(p for p in t["players"] if p["seat"] == opponent_seat)
    return game, color, opponent


def start(client, token, t, game, if_started=None):
    """POST .../start; if_started - "report" or "forfeit" as the client since 41.41 sends it, None - an older client."""
    suffix = f"?if_started={if_started}" if if_started else ""
    return client.post(f"{API}/{t['id']}/games/{game['id']}/start{suffix}", headers=auth(token))


def loss(color):
    return "0-1" if color == "white" else "1-0"


def save_body(game, color, opponent, **extra):
    body = {
        "player_color": color, "result": "0-1", "moves_uci": FOOLS_MATE,
        "base_time_ms": game["base_time_ms"], "increment_ms": game["increment_ms"], "tournament_game_id": game["id"],
    }
    if opponent["kind"] == "bot":
        body["bot_id"] = opponent["bot_key"]
    else:
        body.update(bot_id="custom", personality_name=opponent["bot_key"] or opponent["personality_name"])
    return {**body, **extra}


def test_players_game_result_goes_into_the_tournament(client, token_user_1, published_simulations):
    t = create(client, token_user_1)
    game, color, opponent = my_game(t)
    assert start(client, token_user_1, t, game).json()["forfeited"] is False
    ask_tournament_bot(client, token_user_1, opponent, color, FOOLS_MATE)
    saved = client.post(SAVE, headers=auth(token_user_1), json=save_body(game, color, opponent))
    assert saved.status_code == 200, saved.text
    assert saved.json()["tournament_id"] == t["id"] and saved.json()["tournament_forfeit"] is None

    state = client.get(f"{API}/{t['id']}", headers=auth(token_user_1)).json()
    recorded = next(g for g in state["games"] if g["id"] == game["id"])
    assert recorded["result"] == "0-1" and recorded["game_id"] == saved.json()["game_id"]


def test_archetype_and_personality_opponents_are_playable(client, token_user_1):
    pid = client.post("/api/v1/bots/personalities", headers=auth(token_user_1),
                      json={"name": "Romantic", "config": {"aggression": 80, "target_elo": 2500}}).json()["id"]
    t = create(client, token_user_1, [
        {"kind": "personality", "id": pid}, {"kind": "archetype", "id": "combinator"}, {"kind": "bot", "id": "morphy"},
    ])
    custom = [p for p in t["players"] if p["kind"] in ("personality", "archetype")]
    assert all(p["config"]["target_elo"] for p in custom)  # the client has what it needs to play via /custom-move
    game, color, opponent = my_game(t)
    start(client, token_user_1, t, game)
    saved = client.post(SAVE, headers=auth(token_user_1), json=save_body(game, color, opponent))
    assert saved.status_code == 200, saved.text


@pytest.mark.parametrize("change", [
    {"bot_id": "paulsen"},  # a different opponent
    {"base_time_ms": 60_000},  # a different time control
    {"start_fen": "8/8/8/8/8/8/8/K6k w - - 0 1"},  # a custom position
])
def test_game_must_match_the_tournament_game(client, token_user_1, change):
    t = create(client, token_user_1)
    game, color, opponent = my_game(t)
    response = client.post(SAVE, headers=auth(token_user_1), json=save_body(game, color, opponent, **change))
    assert response.status_code in (400, 409)
    if response.status_code == 409:
        assert response.json()["detail"]["code"] == "tournament_game_mismatch"


def test_wrong_color_is_rejected(client, token_user_1):
    t = create(client, token_user_1)
    game, color, opponent = my_game(t)
    other = "black" if color == "white" else "white"
    response = client.post(SAVE, headers=auth(token_user_1), json=save_body(game, color, opponent, player_color=other))
    assert response.status_code == 409


def test_cannot_play_someone_elses_or_a_closed_game(client, token_user_1, token_user_2):
    t = create(client, token_user_1)
    game, color, opponent = my_game(t)
    stranger = client.post(SAVE, headers=auth(token_user_2), json=save_body(game, color, opponent))
    assert stranger.status_code == 404 and stranger.json()["detail"]["code"] == "tournament_not_found"
    assert start(client, token_user_2, t, game).status_code == 404

    start(client, token_user_1, t, game)
    assert client.post(SAVE, headers=auth(token_user_1), json=save_body(game, color, opponent)).status_code == 200
    again = client.post(SAVE, headers=auth(token_user_1), json=save_body(game, color, opponent))
    assert again.status_code == 409 and again.json()["detail"]["code"] == "tournament_game_closed"


def test_bot_vs_bot_game_cannot_be_reported_by_the_player(client, token_user_1):
    t = create(client, token_user_1)
    me = t["my_seat"]
    bots_game = next(g for g in t["games"] if g["round"] == 1 and me not in (g["white_seat"], g["black_seat"]))
    response = client.post(SAVE, headers=auth(token_user_1), json={
        "bot_id": "morphy", "player_color": "white", "result": "1-0", "moves_uci": FOOLS_MATE,
        "base_time_ms": 300_000, "increment_ms": 2_000, "tournament_game_id": bots_game["id"],
    })
    assert response.status_code == 409 and response.json()["detail"]["code"] == "tournament_game_mismatch"


# --- A.2: server-side game start, an unfair game is a loss --------------------------------------------------

def test_save_requires_a_started_game(client, token_user_1):
    t = create(client, token_user_1)
    game, color, opponent = my_game(t)
    response = client.post(SAVE, headers=auth(token_user_1), json=save_body(game, color, opponent))
    assert response.status_code == 409 and response.json()["detail"]["code"] == "tournament_game_not_started"


def test_restarting_an_abandoned_game_is_a_loss(client, token_user_1):
    t = create(client, token_user_1)
    game, color, _ = my_game(t)
    first = start(client, token_user_1, t, game).json()
    assert (first["already_started"], first["forfeited"]) == (False, False)
    # The player abandoned a lost game and starts it again, confirming the loss (task A.2).
    again = start(client, token_user_1, t, game, "forfeit").json()
    assert again["forfeited"] is True and again["game"]["result"] == loss(color)


def test_a_repeated_start_without_confirmation_keeps_the_game_and_its_mate(client, token_user_1):
    # Task 41.41: a "Play" from a second tab (or pressed while the game was on the board) recorded a loss, and the mate
    # delivered a minute later was refused with tournament_game_closed.
    t = create(client, token_user_1)
    game, color, opponent = my_game(t)
    start(client, token_user_1, t, game, "report")
    again = start(client, token_user_1, t, game, "report").json()
    assert (again["already_started"], again["forfeited"], again["game"]["result"]) == (True, False, None)
    won = "1-0" if color == "white" else "0-1"
    saved = client.post(SAVE, headers=auth(token_user_1), json=save_body(game, color, opponent, result=won))
    assert saved.status_code == 200, saved.text


def test_a_client_from_before_the_confirmation_keeps_the_old_rule(client, token_user_1):
    # Review of 41.41: an older client ignores already_started and would start a fresh game the server accepts - so without
    # if_started a repeated start is still the A.2 loss.
    t = create(client, token_user_1)
    game, color, _ = my_game(t)
    start(client, token_user_1, t, game)
    again = start(client, token_user_1, t, game).json()
    assert again["forfeited"] is True and again["game"]["result"] == loss(color)


def test_engine_hint_during_the_game_turns_it_into_a_loss(client, token_user_1):
    t = create(client, token_user_1)
    game, color, opponent = my_game(t)
    start(client, token_user_1, t, game)
    # An engine move for the player's own side is a hint.
    board = chess.Board()
    if color == "black":
        board.push_san("e4")
    client.post("/api/v1/bots/move", headers=auth(token_user_1), json={"bot_id": "morphy", "fen": board.fen()})
    ask_tournament_bot(client, token_user_1, opponent, color, FOOLS_MATE)
    saved = client.post(SAVE, headers=auth(token_user_1), json=save_body(game, color, opponent)).json()
    assert saved["tournament_forfeit"] == "engine_hint"
    state = client.get(f"{API}/{t['id']}", headers=auth(token_user_1)).json()
    assert next(g for g in state["games"] if g["id"] == game["id"])["result"] == loss(color)


def test_coach_during_a_tournament_game_is_a_loss(client, token_user_1):
    t = create(client, token_user_1)
    game, color, opponent = my_game(t)
    start(client, token_user_1, t, game)
    ask_tournament_bot(client, token_user_1, opponent, color, FOOLS_MATE)
    saved = client.post(SAVE, headers=auth(token_user_1), json=save_body(game, color, opponent, assisted=True)).json()
    assert saved["tournament_forfeit"] == "coach"


# --- A.3: leaving the tournament -------------------------------------------------------------------------------------------

def test_withdraw_loses_remaining_games_and_frees_the_player(client, token_user_1):
    t = create(client, token_user_1)
    me = t["my_seat"]
    after = client.post(f"{API}/{t['id']}/withdraw", headers=auth(token_user_1))
    assert after.status_code == 200, after.text
    mine = [g for g in after.json()["games"] if me in (g["white_seat"], g["black_seat"])]
    assert len(mine) == 3 and all(g["result"] == loss("white" if g["white_seat"] == me else "black") for g in mine)
    # The bot games left are not played any more (task 45.17 B-8), and a new tournament can be started right away.
    assert create(client, token_user_1)["status"] == "active"
    assert client.post(f"{API}/{t['id']}/withdraw", headers=auth(token_user_1)).status_code == 409


def test_withdraw_from_knockout_eliminates_the_player(client, token_user_1):
    t = create(client, token_user_1, fmt="knockout")
    me = t["my_seat"]
    state = client.post(f"{API}/{t['id']}/withdraw", headers=auth(token_user_1)).json()
    # The player's match is lost; they are marked eliminated once the bots finish the round's second pair.
    my_match = next(g for g in state["games"] if me in (g["white_seat"], g["black_seat"]))
    assert my_match["result"] == loss("white" if my_match["white_seat"] == me else "black")
    assert not any(g["result"] is None and me in (g["white_seat"], g["black_seat"]) for g in state["games"])


# --- A.1: bot games are not queued on every page poll ------------------------------------------

def test_a_request_lets_the_queueing_it_started_in_the_background_finish(client, token_user_1, published_simulations,
                                                                           monkeypatch):
    # Task 39.159: a tournament request queues its bot games in the background. The request's own event loop closed
    # after the answer and cancelled that task, so on a busy CI runner nothing was published (train 174). The test
    # client now lets it finish: what it published is there with the answer. A slow publish stands for the busy runner.
    from src.services import task_dispatch

    def slow_publish(game_id: int) -> None:
        time.sleep(SLOW_PUBLISH_S)
        published_simulations.append(game_id)

    monkeypatch.setattr(task_dispatch, "_publish_simulation", slow_publish)
    create(client, token_user_1)
    assert len(published_simulations) == 1


@pytest.mark.asyncio
async def test_polling_does_not_flood_the_queue(client, db_session, token_user_1, published_simulations):
    t = create(client, token_user_1)
    first = list(published_simulations)
    assert len(first) == 1
    for _ in range(5):  # the page polls every 3 s
        client.get(f"{API}/{t['id']}", headers=auth(token_user_1))
    assert published_simulations == first

    # Queued long ago and never started (the broker lost the task) - queued again.
    stale = datetime.now(UTC) - timedelta(minutes=5)
    await db_session.execute(update(TournamentGame).where(TournamentGame.id == first[0]).values(queued_at=stale))
    await db_session.commit()
    client.get(f"{API}/{t['id']}", headers=auth(token_user_1))
    assert published_simulations == first + first


@pytest.mark.asyncio
async def test_a_poll_with_nothing_due_takes_no_lock(client, db_session, token_user_1, published_simulations,
                                                     monkeypatch):
    """
    Audit 39.85: every 3 s poll of the tournament page locked the owner's users row and committed, though nearly always
    nothing was due. Now only a poll that finds something to queue takes the lock.
    """
    from src.services import tournaments as service

    t = create(client, token_user_1)
    locks: list[int] = []
    real_lock = service._lock_owner

    async def counting_lock(db, owner_id):
        locks.append(owner_id)
        await real_lock(db, owner_id)

    monkeypatch.setattr(service, "_lock_owner", counting_lock)
    for _ in range(3):
        client.get(f"{API}/{t['id']}", headers=auth(token_user_1))
    assert locks == []

    first = list(published_simulations)
    stale = datetime.now(UTC) - timedelta(minutes=5)
    await db_session.execute(update(TournamentGame).where(TournamentGame.id == first[0]).values(queued_at=stale))
    await db_session.commit()
    client.get(f"{API}/{t['id']}", headers=auth(token_user_1))
    assert len(locks) == 1 and published_simulations == first + first


@pytest.mark.asyncio
async def test_the_quick_check_sees_exactly_the_simulatable_games(client, db_session, token_user_1, test_user_1):
    """The column query of the quick check matches simulatable_games: the player's own games are not bot games."""
    from src.models.tournament import Tournament
    from src.services import tournaments as service

    t = create(client, token_user_1)
    tournament = await db_session.get(Tournament, t["id"])
    await db_session.refresh(tournament)
    games = await service.simulatable_games(db_session, tournament)
    moments = await service._owner_bot_game_moments(db_session, test_user_1.id)
    assert games and len(games) < len([g for g in t["games"] if g["round"] == t["current_round"]])
    assert sorted(moments, key=str) == sorted(((g.queued_at, g.started_at) for g in games), key=str)


def test_resigning_before_the_first_move_is_recorded(client, token_user_1, published_simulations):
    t = create(client, token_user_1)
    game, color, opponent = my_game(t)
    start(client, token_user_1, t, game)
    saved = client.post(SAVE, headers=auth(token_user_1),
                        json=save_body(game, color, opponent, moves_uci=[], termination="resignation"))
    assert saved.status_code == 200, saved.text
    state = client.get(f"{API}/{t['id']}", headers=auth(token_user_1)).json()
    assert next(g for g in state["games"] if g["id"] == game["id"])["result"] == loss(color)


def test_an_ordinary_empty_game_is_still_rejected(client, token_user_1):
    body = {"bot_id": "morphy", "player_color": "white", "result": "0-1", "moves_uci": [],
            "termination": "resignation", "base_time_ms": 300_000, "increment_ms": 0}
    response = client.post(SAVE, headers=auth(token_user_1), json=body)
    assert response.status_code == 400 and response.json()["detail"]["code"] == "empty_moves"


async def test_a_tournament_game_can_be_aborted_until_the_players_first_move(client, token_user_1, test_user_1):
    """
    Task 44.7 (owner decision of 08.12.2026: if no move has been made, a game can always be cancelled): a started
    tournament game with no move of the player becomes unstarted again - no result, no rating, and the next start is a
    fresh one, not a forfeit. Once the player has moved, the cancel is refused (abort_too_late).
    """
    from src.services import ladder

    t = create(client, token_user_1)
    game, _color, _ = my_game(t)
    assert start(client, token_user_1, t, game, "report").json()["already_started"] is False
    aborted = client.post(f"{API}/{t['id']}/games/{game['id']}/abort", headers=auth(token_user_1))
    assert aborted.status_code == 200 and aborted.json() == {"aborted": True}
    fresh = start(client, token_user_1, t, game, "report").json()
    assert (fresh["already_started"], fresh["forfeited"], fresh["game"]["result"]) == (False, False, None)

    session = await ladder.get_session(test_user_1.id, "tournament")
    session.max_ply = 2                                                           # the player has made a move
    await ladder._store(test_user_1.id, session, "tournament")
    late = client.post(f"{API}/{t['id']}/games/{game['id']}/abort", headers=auth(token_user_1))
    assert late.status_code == 409 and late.json()["detail"]["code"] == "abort_too_late"


def test_the_table_says_how_equal_points_are_decided(client, token_user_1):
    # Task 46.6: the order the table uses (tournament_rules.TIEBREAKS) is sent, so the page can name it.
    from tests.test_tournaments import body, eight

    assert create(client, token_user_1)["tiebreaks"] == ["direct_encounter", "sonneborn_berger", "seed"]
    swiss = client.post(API, headers=auth(token_user_1), json=body("swiss", 8, eight())).json()
    assert swiss["tiebreaks"] == ["buchholz", "sonneborn_berger", "seed"]


def _withdrawal_before_the_session(monkeypatch, tournament_id: int, user_id: int) -> None:
    """
    A withdrawal from another tab landing between a start's claim and its fair-play session (task 39.153):
    ladder.open_session runs the withdrawal first, in a session of its own as that request would, then opens the session.
    """
    from src.db.session import get_session_factory
    from src.main import app
    from src.models.tournament import Tournament
    from src.models.user import User
    from src.services import ladder, tournaments

    real_open = ladder.open_session
    sessions = app.dependency_overrides[get_session_factory]()

    async def withdrawn_first(*args, **kwargs):
        async with sessions() as db:
            await tournaments.withdraw(db, await db.get(User, user_id), await db.get(Tournament, tournament_id))
        return await real_open(*args, **kwargs)

    monkeypatch.setattr(ladder, "open_session", withdrawn_first)


async def test_a_withdrawal_landing_before_the_starts_session_leaves_no_session(client, token_user_1, test_user_1,
                                                                                 monkeypatch):
    """
    Task 39.153: the start claims the game (a commit) and opens the fair-play session after it. A withdrawal landing in
    between wrote the loss and cleared the player's session before the start wrote its own, which then stayed for the
    closed game until its lifetime ended (4 hours). The start reads the game again once its session is open: the game is
    closed, so the session goes and the start is refused.
    """
    from src.services import ladder

    t = create(client, token_user_1)
    game, _color, _ = my_game(t)
    _withdrawal_before_the_session(monkeypatch, t["id"], test_user_1.id)
    started = start(client, token_user_1, t, game, "report")
    assert started.status_code == 409 and started.json()["detail"]["code"] == "tournament_game_closed"
    assert await ladder.get_session(test_user_1.id, "tournament") is None
    after = client.get(f"{API}/{t['id']}", headers=auth(token_user_1)).json()
    assert next(g for g in after["games"] if g["id"] == game["id"])["result"] is not None  # the withdrawal's loss stands


async def test_a_session_that_cannot_be_taken_back_is_logged_and_the_start_still_refused(client, token_user_1,
                                                                                         test_user_1, monkeypatch,
                                                                                         caplog):
    # Task 39.153: Redis failing as the start takes its session back - the session then ends with its lifetime; the
    # failure is in the log (and Sentry), and the closed game is refused all the same.
    from redis.exceptions import RedisError

    from src.services import ladder

    async def redis_down(user_id, tournament_game_ids):
        raise RedisError("connection lost")

    t = create(client, token_user_1)
    game, _color, _ = my_game(t)
    _withdrawal_before_the_session(monkeypatch, t["id"], test_user_1.id)
    monkeypatch.setattr(ladder, "clear_game_session", redis_down)
    with caplog.at_level(logging.ERROR, logger="src.services.tournaments"):
        started = start(client, token_user_1, t, game, "report")
    assert started.status_code == 409 and started.json()["detail"]["code"] == "tournament_game_closed"
    assert f"tournament games [{game['id']}]: the fair-play session of user {test_user_1.id} not taken back" in caplog.text


async def test_a_forfeit_takes_back_only_its_own_games_session(client, token_user_1, test_user_1):
    # Task 39.153: a confirmed restart of an abandoned game takes back that game's session only, after the loss is
    # committed. The player has one tournament session: the game of another tournament started since keeps it.
    from src.services import ladder

    first = create(client, token_user_1)
    abandoned, _, _ = my_game(first)
    assert start(client, token_user_1, first, abandoned, "report").json()["already_started"] is False
    second = create(client, token_user_1)
    playing, _, _ = my_game(second)
    assert start(client, token_user_1, second, playing, "report").json()["already_started"] is False
    assert start(client, token_user_1, first, abandoned, "forfeit").json()["forfeited"] is True
    session = await ladder.get_session(test_user_1.id, "tournament")
    assert session is not None and session.tournament_game_id == playing["id"]
    assert start(client, token_user_1, second, playing, "forfeit").json()["forfeited"] is True
    assert await ladder.get_session(test_user_1.id, "tournament") is None      # its own session goes with the loss


async def test_the_take_back_runs_with_no_transaction_open(client, token_user_1, test_user_1, db_session, monkeypatch):
    # Task 39.153, the review: the Redis call that takes the session back holds no pool connection - the read that found
    # the game closed is ended first (end_reads).
    from src.core.errors import DomainError
    from src.services import tournaments

    t = create(client, token_user_1)
    game, _color, _ = my_game(t)
    _withdrawal_before_the_session(monkeypatch, t["id"], test_user_1.id)
    calls = []

    async def record(user_id, tournament_game_ids):
        calls.append((sorted(tournament_game_ids), db_session.in_transaction()))

    monkeypatch.setattr(tournaments, "take_back_sessions", record)
    with pytest.raises(DomainError) as refused:
        await tournaments.start_player_game(db_session, test_user_1, game["id"])
    assert refused.value.code == "tournament_game_closed"
    # The withdrawal takes back the sessions of every game it closed, in a session of its own; then the start takes back
    # its own game's session - neither with the start's transaction open.
    (withdrawal_games, withdrawal_in_transaction), start_call = calls
    assert game["id"] in withdrawal_games and withdrawal_in_transaction is False
    assert start_call == ([game["id"]], False)


async def test_a_withdrawal_takes_back_its_started_games_session(client, token_user_1, test_user_1):
    # Task 39.154 (39.146 cleared it unconditionally): the session of the started game the withdrawal made a loss goes
    # with it.
    from src.services import ladder

    t = create(client, token_user_1)
    game, _, _ = my_game(t)
    assert start(client, token_user_1, t, game).status_code == 200
    assert (await ladder.get_session(test_user_1.id, "tournament")).tournament_game_id == game["id"]
    withdrawn = client.post(f"{API}/{t['id']}/withdraw", headers=auth(token_user_1))
    assert withdrawn.status_code == 200, withdrawn.text
    assert await ladder.get_session(test_user_1.id, "tournament") is None


async def test_a_withdrawal_keeps_the_session_of_another_tournaments_game(client, token_user_1, test_user_1):
    # Task 39.154: a withdrawal takes back the session of the games it closed only. The player's game of another
    # tournament, started since and postponed (its snapshot in the browser), keeps its session and can still be saved.
    from src.services import ladder

    left = create(client, token_user_1)
    abandoned, _, _ = my_game(left)
    assert start(client, token_user_1, left, abandoned).status_code == 200
    kept = create(client, token_user_1)
    playing, color, opponent = my_game(kept)
    assert start(client, token_user_1, kept, playing).status_code == 200
    withdrawn = client.post(f"{API}/{left['id']}/withdraw", headers=auth(token_user_1))
    assert withdrawn.status_code == 200, withdrawn.text
    session = await ladder.get_session(test_user_1.id, "tournament")
    assert session is not None and session.tournament_game_id == playing["id"]
    ask_tournament_bot(client, token_user_1, opponent, color, FOOLS_MATE)
    saved = client.post(SAVE, headers=auth(token_user_1), json=save_body(playing, color, opponent))
    assert saved.status_code == 200, saved.text
    assert await ladder.get_session(test_user_1.id, "tournament") is None      # the save took its own session back


async def test_a_save_keeps_the_session_of_a_game_started_meanwhile(client, token_user_1, test_user_1, monkeypatch):
    # Task 39.154: a save takes back its own game's session only. A start of another tournament's game on another device
    # landing after the save's check, while it writes its result, keeps the session that start opened.
    from src.db.session import get_session_factory
    from src.main import app
    from src.models.user import User
    from src.services import ladder, tournaments

    first = create(client, token_user_1)
    game, color, opponent = my_game(first)
    assert start(client, token_user_1, first, game).status_code == 200
    other = create(client, token_user_1)
    other_game, _, _ = my_game(other)
    real_record = tournaments.record_result
    sessions = app.dependency_overrides[get_session_factory]()

    async def started_elsewhere_meanwhile(*args, **kwargs):
        recorded = await real_record(*args, **kwargs)                  # the result is committed here
        async with sessions() as db:
            await tournaments.start_player_game(db, await db.get(User, test_user_1.id), other_game["id"])
        return recorded

    monkeypatch.setattr(tournaments, "record_result", started_elsewhere_meanwhile)
    ask_tournament_bot(client, token_user_1, opponent, color, FOOLS_MATE)
    saved = client.post(SAVE, headers=auth(token_user_1), json=save_body(game, color, opponent))
    assert saved.status_code == 200, saved.text
    session = await ladder.get_session(test_user_1.id, "tournament")
    assert session is not None and session.tournament_game_id == other_game["id"]


def test_a_save_answers_its_result_when_its_session_cannot_be_taken_back(client, token_user_1, test_user_1,
                                                                          monkeypatch, caplog):
    # Task 39.154: the result is committed before the session is taken back, so a Redis failure there is logged and the
    # save answers its result - it used to answer 500 for a game already saved, and a repeat finds the game closed.
    from redis.exceptions import RedisError

    from src.services import ladder

    t = create(client, token_user_1)
    game, color, opponent = my_game(t)
    assert start(client, token_user_1, t, game).status_code == 200
    ask_tournament_bot(client, token_user_1, opponent, color, FOOLS_MATE)

    async def redis_down(*args, **kwargs):
        raise RedisError("connection lost")

    monkeypatch.setattr(ladder, "clear_game_session", redis_down)
    with caplog.at_level(logging.ERROR, logger="src.services.tournaments"):
        saved = client.post(SAVE, headers=auth(token_user_1), json=save_body(game, color, opponent))
    assert saved.status_code == 200, saved.text
    assert f"tournament games [{game['id']}]: the fair-play session of user {test_user_1.id} not taken back" in caplog.text
    state = client.get(f"{API}/{t['id']}", headers=auth(token_user_1)).json()
    assert next(g for g in state["games"] if g["id"] == game["id"])["result"] == "0-1"


def _another_start_after_the_check(monkeypatch, user_id: int, other_game_id: int) -> list[int]:
    """
    A start of another tournament's game on another device landing right after the save checked its session (task
    39.155): the player's one tournament session becomes that game's, as ladder.open_session in that start makes it.
    Returns the list of games whose start landed, for the test to see the hook ran.
    """
    from src.api import bots
    from src.services import ladder

    real_check = bots._tournament_game_for_save
    landed: list[int] = []

    async def replaced_after_the_check(*args, **kwargs):
        checked = await real_check(*args, **kwargs)
        await ladder.open_session(user_id, "custom:other", "white", scope="tournament", tournament_game_id=other_game_id)
        landed.append(other_game_id)
        return checked

    monkeypatch.setattr(bots, "_tournament_game_for_save", replaced_after_the_check)
    return landed


def test_an_analysis_mark_survives_another_start_landing_during_the_save(client, token_user_1, test_user_1, monkeypatch):
    # Task 39.155: an engine analysis during a tournament game is a loss even when a start of another tournament's game
    # replaces the player's session while the save runs - the save takes its marks from the session it checked.
    t = create(client, token_user_1)
    game, color, opponent = my_game(t)
    assert start(client, token_user_1, t, game).status_code == 200
    ask_tournament_bot(client, token_user_1, opponent, color, FOOLS_MATE)
    assert client.post("/api/v1/analysis/position", json={"moves": []}, headers=auth(token_user_1)).status_code == 200
    other_game, _, _ = my_game(create(client, token_user_1))
    landed = _another_start_after_the_check(monkeypatch, test_user_1.id, other_game["id"])
    saved = client.post(SAVE, headers=auth(token_user_1), json=save_body(game, color, opponent))
    assert saved.status_code == 200, saved.text
    assert landed == [other_game["id"]] and saved.json()["tournament_forfeit"] == "engine_analysis"


def test_an_honest_game_is_not_marked_by_a_session_another_start_opened(client, token_user_1, test_user_1, monkeypatch):
    # Task 39.155: the bot's replies are checked against the session the save checked. Read from the session another
    # start opened meanwhile (no replies in it), every bot move would look unverified, and an honest win a loss.
    t = create(client, token_user_1)
    game, color, opponent = my_game(t)
    assert start(client, token_user_1, t, game).status_code == 200
    ask_tournament_bot(client, token_user_1, opponent, color, FOOLS_MATE)
    other_game, _, _ = my_game(create(client, token_user_1))
    landed = _another_start_after_the_check(monkeypatch, test_user_1.id, other_game["id"])
    saved = client.post(SAVE, headers=auth(token_user_1), json=save_body(game, color, opponent))
    assert saved.status_code == 200, saved.text
    assert landed == [other_game["id"]] and saved.json()["tournament_forfeit"] is None
    state = client.get(f"{API}/{t['id']}", headers=auth(token_user_1)).json()
    assert next(g for g in state["games"] if g["id"] == game["id"])["result"] == "0-1"


def test_aborting_a_game_a_withdrawal_closed_is_refused_as_closed(client, token_user_1):
    # Task 39.156: the board shows any 200 as a cancelled game, so a cancel with nothing to cancel is refused with a code.
    # A withdrawal on another device closed the game (and took its session back): the cancel says the game is finished.
    t = create(client, token_user_1)
    game, _, _ = my_game(t)
    assert start(client, token_user_1, t, game).status_code == 200
    assert client.post(f"{API}/{t['id']}/withdraw", headers=auth(token_user_1)).status_code == 200
    refused = client.post(f"{API}/{t['id']}/games/{game['id']}/abort", headers=auth(token_user_1))
    assert refused.status_code == 409 and refused.json()["detail"]["code"] == "tournament_game_closed"


async def test_aborting_a_game_whose_session_outlived_its_result_is_refused_and_the_session_goes(
        client, token_user_1, test_user_1, monkeypatch):
    # Task 39.156: a withdrawal whose take-back failed (Redis) leaves the session of a game that has its result, the
    # player not having moved yet. A cancel used to remove it and answer "cancelled"; now the session goes and the
    # cancel is refused - the loss stands.
    from redis.exceptions import RedisError

    from src.services import ladder

    t = create(client, token_user_1)
    game, color, _ = my_game(t)
    assert start(client, token_user_1, t, game).status_code == 200

    async def redis_down(*args, **kwargs):
        raise RedisError("connection lost")

    with monkeypatch.context() as during_the_withdrawal:
        during_the_withdrawal.setattr(ladder, "clear_game_session", redis_down)
        assert client.post(f"{API}/{t['id']}/withdraw", headers=auth(token_user_1)).status_code == 200
    assert (await ladder.get_session(test_user_1.id, "tournament")).tournament_game_id == game["id"]
    refused = client.post(f"{API}/{t['id']}/games/{game['id']}/abort", headers=auth(token_user_1))
    assert refused.status_code == 409 and refused.json()["detail"]["code"] == "tournament_game_closed"
    assert await ladder.get_session(test_user_1.id, "tournament") is None
    state = client.get(f"{API}/{t['id']}", headers=auth(token_user_1)).json()
    assert next(g for g in state["games"] if g["id"] == game["id"])["result"] == loss(color)


async def test_aborting_a_game_keeps_the_session_of_a_game_started_since(client, token_user_1, test_user_1):
    # Task 39.156: the player started a game of another tournament since; cancelling the first game finds its session
    # gone - refused (tournament_game_abort_unavailable, it was started), and the other game keeps its session.
    from src.services import ladder

    first = create(client, token_user_1)
    game, _, _ = my_game(first)
    assert start(client, token_user_1, first, game).status_code == 200
    second = create(client, token_user_1)
    playing, _, _ = my_game(second)
    assert start(client, token_user_1, second, playing).status_code == 200
    refused = client.post(f"{API}/{first['id']}/games/{game['id']}/abort", headers=auth(token_user_1))
    assert refused.status_code == 409 and refused.json()["detail"]["code"] == "tournament_game_abort_unavailable"
    session = await ladder.get_session(test_user_1.id, "tournament")
    assert session is not None and session.tournament_game_id == playing["id"]


def test_aborting_a_game_never_started_is_refused_as_not_started(client, token_user_1):
    # Task 39.156: a cancel of a game the player never started is refused with the code that says to start it.
    t = create(client, token_user_1)
    game, _, _ = my_game(t)
    refused = client.post(f"{API}/{t['id']}/games/{game['id']}/abort", headers=auth(token_user_1))
    assert refused.status_code == 409 and refused.json()["detail"]["code"] == "tournament_game_not_started"


async def test_a_start_through_another_tournaments_address_starts_nothing(client, db_session, token_user_1, test_user_1):
    # Task 39.160: a game id of one of the player's tournaments sent with the address of another of their tournaments
    # was started - the game claimed, its fair-play session opened - and only then refused with 404.
    from src.services import ladder

    first, second = create(client, token_user_1), create(client, token_user_1)
    game, _, _ = my_game(first)
    refused = client.post(f"{API}/{second['id']}/games/{game['id']}/start", headers=auth(token_user_1))
    assert refused.status_code == 404 and refused.json()["detail"]["code"] == "tournament_not_found"
    assert await db_session.scalar(select(TournamentGame.started_at).where(TournamentGame.id == game["id"])) is None
    assert await ladder.get_session(test_user_1.id, "tournament") is None


async def test_a_cancel_through_another_tournaments_address_cancels_nothing(client, token_user_1, test_user_1):
    # Task 39.160: the cancel did not check the game's tournament at all.
    from src.services import ladder

    first, second = create(client, token_user_1), create(client, token_user_1)
    game, _, _ = my_game(first)
    assert start(client, token_user_1, first, game).status_code == 200
    refused = client.post(f"{API}/{second['id']}/games/{game['id']}/abort", headers=auth(token_user_1))
    assert refused.status_code == 404 and refused.json()["detail"]["code"] == "tournament_not_found"
    session = await ladder.get_session(test_user_1.id, "tournament")
    assert session is not None and session.tournament_game_id == game["id"]


async def test_the_cancel_ends_its_reads_before_the_redis_work(client, monkeypatch, token_user_1):
    # Task 39.160: the route's checks read the database; the cancel's WATCH runs with that read transaction ended, so no
    # pool connection is held during the Redis round trips.
    from src.services import ladder
    from src.services import tournaments as service

    t = create(client, token_user_1)
    game, _, _ = my_game(t)
    assert start(client, token_user_1, t, game).status_code == 200
    request_db: list = []
    in_transaction: list[bool | None] = []
    real_end, real_abort = service.end_reads, ladder.abort_unstarted

    async def end_spy(db):
        request_db.append(db)
        await real_end(db)

    async def abort_spy(*args, **kwargs):
        in_transaction.append(request_db[-1].in_transaction() if request_db else None)
        return await real_abort(*args, **kwargs)

    monkeypatch.setattr(service, "end_reads", end_spy)
    monkeypatch.setattr(ladder, "abort_unstarted", abort_spy)
    assert client.post(f"{API}/{t['id']}/games/{game['id']}/abort", headers=auth(token_user_1)).status_code == 200
    assert in_transaction == [False]
