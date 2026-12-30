# --- FILE: tests/test_ladder.py ---
"""
Club ladder (task 10.4): opponents by measured strength, a separate rating, rungs, and a
server-side fairness check: engine hints, takebacks and opponent substitution do not count.
Since 18.11 (plan item 7) the ladder holds all bots and archetypes, and progress is the set of beaten rungs (ladder_beaten):
an opponent added below the beaten ones does not push the player back; it is "skipped".
"""

import json
import uuid

import chess
import pytest

from src.api.bots import AVAILABLE_BOTS
from src.db import redis as redis_module
from src.models.ladder import LadderBeaten
from src.services import ladder
from src.services.bots import base as bots_base
from src.services.bots import calibration
from src.services.bots.archetypes import ARCHETYPES
from tests.bot_script import script_line

API = "/api/v1/bots"
FOOLS_MATE = ["f2f3", "e7e5", "g2g4", "d8h4"]  # mate for White on ply 4
# White mates in 4 moves (Scholar's mate): the player as White wins.
SCHOLARS_MATE = ["e2e4", "e7e5", "d1h5", "b8c6", "f1c4", "g8f6", "h5f7"]


def auth(token: str) -> dict:
    return {"Authorization": f"Bearer {token}"}


@pytest.fixture(autouse=True)
def no_engine(monkeypatch):
    monkeypatch.setattr(bots_base, "analyse_with_stockfish", lambda **kwargs: {})


@pytest.fixture
def fake_calibration(monkeypatch):
    """Measured strength: "Rusher" is the weakest, Morphy is stronger than claimed."""
    data = {
        "meta": {"date": "2026-11-12", "games": 10},
        "players": {
            "archetype:rusher": {"rating": 650, "games": 40, "ci95": 90},
            "morphy": {"rating": 2050, "games": 40, "ci95": 80},
        },
    }
    calibration.load_calibration.cache_clear()
    monkeypatch.setattr(calibration, "load_calibration", lambda: data)
    return data


def fens_along(moves: list[str]) -> list[chess.Board]:
    board = chess.Board()
    boards = []
    for uci in moves:
        boards.append(board.copy())
        board.push_uci(uci)
    return boards


def play_ladder_moves(client, token, opponent: dict, moves: list[str], player_color: str):
    """
    Opponent move requests, as the client makes them, for positions where the opponent is to move - the opponent
    answering the line's moves (tests/bot_script.py): the server keeps the replies it gave (task 43.5).
    """
    script_line(moves)
    for board in fens_along(moves):
        bot_to_move = (board.turn == chess.WHITE) != (player_color == "white")
        if not bot_to_move:
            continue
        if opponent["kind"] == "historical":
            body = {"bot_id": opponent["bot_id"], "fen": board.fen()}
            url = f"{API}/move"
        else:
            body = {"config": opponent["config"], "fen": board.fen()}
            url = f"{API}/custom-move"
        assert client.post(url, headers=auth(token), json=body).status_code == 200


def save(client, token, opponent: dict, moves: list[str], color: str, result: str, **extra):
    body = {"player_color": color, "result": result, "moves_uci": moves, "ladder": True, **extra}
    if opponent["kind"] == "historical":
        body["bot_id"] = opponent["bot_id"]
    else:
        body.update(bot_id="custom", personality_name=opponent["key"])
    return client.post(f"{API}/save-game", headers=auth(token), json=body)


# --- Ladder and catalog --------------------------------------------------------------------------

def test_rungs_are_ordered_by_measured_strength(fake_calibration):
    items = ladder.rungs()
    assert len(items) == len(AVAILABLE_BOTS) + len(ARCHETYPES)  # all bots and all archetypes, including the beginner ones
    assert [r.rating for r in items] == sorted(r.rating for r in items)
    rusher = next(r for r in items if r.key == "archetype:rusher")
    assert rusher.measured and rusher.rating == 650
    assert items[0].kind == "archetype" and items[0].rating < 650  # a beginner opponent at the bottom
    morphy = next(r for r in items if r.key == "morphy")
    assert morphy.rating == 2050 and morphy.measured
    assert not next(r for r in items if r.key == "philidor").measured


def test_catalog_lists_archetypes_with_configs(client, fake_calibration):
    body = client.get(f"{API}/catalog").json()
    assert len(body["archetypes"]) == len(ARCHETYPES)
    first = next(a for a in body["archetypes"] if a["id"] == "rusher")
    assert first["measured"] and first["rating"] == 650 and first["declared_rating"] == 700
    assert first["config"]["target_elo"] == 700
    assert {h["id"] for h in body["historical"]} >= {"morphy", "philidor"}
    assert body["calibration"]["games"] == 10


def test_new_player_starts_at_the_bottom(client, token_user_1, fake_calibration):
    state = client.get(f"{API}/ladder", headers=auth(token_user_1)).json()
    assert state["rating"] == 1000 and state["step"] == 0 and state["games"] == 0
    assert state["rungs"][0]["status"] == "current"
    assert all(r["status"] == "locked" for r in state["rungs"][1:])
    assert client.get(f"{API}/ladder").status_code == 401


# --- Fair win ------------------------------------------------------------------------------

def test_clean_win_raises_rating_and_unlocks_next_rung(client, token_user_1, fake_calibration):
    start = client.post(f"{API}/ladder/start", headers=auth(token_user_1), json={"color": "white"}).json()
    opponent = start["opponent"]
    assert opponent["key"] == ladder.rungs()[0].key and opponent["kind"] == "archetype" and start["color"] == "white"

    play_ladder_moves(client, token_user_1, opponent, SCHOLARS_MATE, "white")
    saved = save(client, token_user_1, opponent, SCHOLARS_MATE, "white", "1-0")
    assert saved.status_code == 200, saved.text
    outcome = saved.json()["ladder"]
    assert outcome["counted"] and outcome["delta"] > 0 and outcome["promoted"] and outcome["step"] == 1

    state = client.get(f"{API}/ladder", headers=auth(token_user_1)).json()
    assert state["rating"] == 1000 + outcome["delta"] and state["games"] == 1
    assert state["rungs"][0]["status"] == "beaten" and state["rungs"][1]["status"] == "current"
    assert state["active_opponent"] is None

    profile = client.get("/api/v1/profile/player1").json()
    assert profile["ladder"] == {"rating": state["rating"], "games": 1, "step": 1, "total": len(state["rungs"])}


def test_loss_lowers_rating_and_keeps_the_rung(client, token_user_1, fake_calibration):
    start = client.post(f"{API}/ladder/start", headers=auth(token_user_1), json={"color": "white"}).json()
    play_ladder_moves(client, token_user_1, start["opponent"], FOOLS_MATE, "white")
    outcome = save(client, token_user_1, start["opponent"], FOOLS_MATE, "white", "0-1").json()["ladder"]
    assert outcome["counted"] and outcome["delta"] < 0 and not outcome["promoted"] and outcome["step"] == 0


# --- An unfair game does not count -----------------------------------------------------------

def test_engine_hint_for_players_side_voids_the_game(client, token_user_1, fake_calibration):
    start = client.post(f"{API}/ladder/start", headers=auth(token_user_1), json={"color": "white"}).json()
    # The player asks the engine for a move in his own position (White to move).
    client.post(f"{API}/move", headers=auth(token_user_1), json={"bot_id": "morphy", "fen": chess.STARTING_FEN})
    play_ladder_moves(client, token_user_1, start["opponent"], SCHOLARS_MATE, "white")

    outcome = save(client, token_user_1, start["opponent"], SCHOLARS_MATE, "white", "1-0").json()["ladder"]
    assert not outcome["counted"] and outcome["reason"] == "engine_hint"
    assert client.get(f"{API}/ladder", headers=auth(token_user_1)).json()["rating"] == 1000


def test_position_analysis_voids_the_game(client, token_user_1, fake_calibration):
    start = client.post(f"{API}/ladder/start", headers=auth(token_user_1), json={"color": "white"}).json()
    client.post("/api/v1/analysis/position", headers=auth(token_user_1), json={"moves": ["e2e4"]})
    play_ladder_moves(client, token_user_1, start["opponent"], SCHOLARS_MATE, "white")
    outcome = save(client, token_user_1, start["opponent"], SCHOLARS_MATE, "white", "1-0").json()["ladder"]
    assert not outcome["counted"] and outcome["reason"] == "engine_analysis"


def test_analysis_that_cannot_mark_the_session_is_refused(client, token_user_1, fake_calibration, monkeypatch):
    """
    A session change that keeps losing the race (task 39.54) refuses the analysis with 503 game_session_busy: the help
    is never served without its mark - the fair-play check fails closed.
    """
    from redis.exceptions import WatchError

    client.post(f"{API}/ladder/start", headers=auth(token_user_1), json={"color": "white"})

    async def always_raced(pipe, key):
        raise WatchError(key)

    monkeypatch.setattr(ladder, "_watched", always_raced)
    monkeypatch.setattr(ladder, "UPDATE_BACKOFF_S", 0)
    refused = client.post("/api/v1/analysis/position", headers=auth(token_user_1), json={"moves": ["e2e4"]})
    assert (refused.status_code, refused.json()["detail"]["code"]) == (503, "game_session_busy")


def test_takeback_voids_the_game(client, token_user_1, fake_calibration):
    start = client.post(f"{API}/ladder/start", headers=auth(token_user_1), json={"color": "white"}).json()
    opponent = start["opponent"]
    play_ladder_moves(client, token_user_1, opponent, SCHOLARS_MATE[:4], "white")
    # Takeback: the opponent is asked again about a position it has already passed.
    play_ladder_moves(client, token_user_1, opponent, SCHOLARS_MATE, "white")
    outcome = save(client, token_user_1, opponent, SCHOLARS_MATE, "white", "1-0").json()["ladder"]
    assert not outcome["counted"] and outcome["reason"] == "takeback"


def test_retried_request_for_the_same_position_is_not_a_takeback(client, token_user_1, fake_calibration):
    start = client.post(f"{API}/ladder/start", headers=auth(token_user_1), json={"color": "white"}).json()
    opponent = start["opponent"]
    # The opponent's move after 1.e4 was requested twice (a retry after a connection failure), then the game goes on.
    play_ladder_moves(client, token_user_1, opponent, SCHOLARS_MATE[:2], "white")
    play_ladder_moves(client, token_user_1, opponent, SCHOLARS_MATE[:2], "white")
    play_ladder_moves(client, token_user_1, opponent, SCHOLARS_MATE, "white")
    outcome = save(client, token_user_1, opponent, SCHOLARS_MATE, "white", "1-0").json()["ladder"]
    assert outcome["counted"], outcome


def test_weakened_opponent_voids_the_game(client, token_user_1, fake_calibration):
    start = client.post(f"{API}/ladder/start", headers=auth(token_user_1), json={"color": "white"}).json()
    weakened = {**start["opponent"], "config": {**start["opponent"]["config"], "target_elo": 600}}
    play_ladder_moves(client, token_user_1, weakened, SCHOLARS_MATE, "white")
    outcome = save(client, token_user_1, start["opponent"], SCHOLARS_MATE, "white", "1-0").json()["ladder"]
    assert not outcome["counted"] and outcome["reason"] == "opponent_swapped"


def test_save_must_match_the_open_ladder_game(client, token_user_1, fake_calibration):
    no_session = save(client, token_user_1, {"kind": "historical", "bot_id": "morphy"}, FOOLS_MATE, "white", "0-1")
    assert no_session.status_code == 409

    start = client.post(f"{API}/ladder/start", headers=auth(token_user_1), json={"color": "white"}).json()
    wrong_color = save(client, token_user_1, start["opponent"], FOOLS_MATE, "black", "0-1")
    assert wrong_color.status_code == 409
    wrong_bot = save(client, token_user_1, {"kind": "historical", "bot_id": "morphy"}, FOOLS_MATE, "white", "0-1")
    assert wrong_bot.status_code == 409


def test_abandoned_started_game_counts_as_loss(client, token_user_1, fake_calibration):
    start = client.post(f"{API}/ladder/start", headers=auth(token_user_1), json={"color": "black"}).json()
    # The player (Black) answered the opponent's first move: the game started, and the player abandoned it.
    play_ladder_moves(client, token_user_1, start["opponent"], ["e2e4", "e7e5", "g1f3"], "black")

    restart = client.post(f"{API}/ladder/start", headers=auth(token_user_1), json={"color": "white"}).json()
    assert restart["forfeited"]["counted"] and restart["forfeited"]["delta"] < 0
    assert client.get(f"{API}/ladder", headers=auth(token_user_1)).json()["games"] == 1


def test_a_restart_before_blacks_first_move_forfeits_nothing(client, token_user_1, fake_calibration):
    """
    Cold audit 23.12.2026, task 39.142: playing Black, the opponent's first move is not the player's, and by the owner's
    rule of 08.12.2026 (task 44.7: a game with no move of the player can always be cancelled) a new start then cancels
    it - as "Cancel" does - instead of taking ladder rating. White in the same place (no move yet) never lost any.
    """
    start = client.post(f"{API}/ladder/start", headers=auth(token_user_1), json={"color": "black"}).json()
    play_ladder_moves(client, token_user_1, start["opponent"], ["e2e4"], "black")   # only the bot (White) has moved

    restart = client.post(f"{API}/ladder/start", headers=auth(token_user_1), json={"color": "black"}).json()
    assert restart["forfeited"] is None
    assert client.get(f"{API}/ladder", headers=auth(token_user_1)).json()["games"] == 0


def test_unstarted_session_can_be_reopened_for_free(client, token_user_1, fake_calibration):
    client.post(f"{API}/ladder/start", headers=auth(token_user_1), json={"color": "black"})
    restart = client.post(f"{API}/ladder/start", headers=auth(token_user_1), json={"color": "white"}).json()
    assert restart["forfeited"] is None


def test_regular_bot_games_do_not_touch_the_ladder(client, token_user_1, fake_calibration):
    saved = client.post(f"{API}/save-game", headers=auth(token_user_1), json={
        "bot_id": "morphy", "player_color": "white", "result": "0-1", "moves_uci": FOOLS_MATE,
    })
    assert saved.status_code == 200 and saved.json()["ladder"] is None
    assert client.get(f"{API}/ladder", headers=auth(token_user_1)).json()["games"] == 0


def test_current_rung_is_above_the_strongest_beaten():
    items = [ladder.Rung(k, "archetype", k, r, False) for k, r in (("a", 400), ("b", 600), ("c", 800), ("d", 1000))]
    assert ladder.current_index(items, set()) == 0
    assert ladder.current_index(items, {"a", "b"}) == 2
    # "a" was added to the ladder after the player beat "b": the current one is "c", "a" is skipped, not current.
    assert ladder.current_index(items, {"b"}) == 2
    assert [ladder.rung_status(i, r, 2, {"b"}) for i, r in enumerate(items)] == ["skipped", "beaten", "current", "locked"]
    assert ladder.current_index(items, {"a", "b", "c", "d"}) == 3  # all beaten: the last one


async def test_progress_carried_over_from_the_old_ladder_stays(client, db_session, test_user_1, token_user_1,
                                                               fake_calibration):
    # As after migration b4d2e8f1a6c3: the first five rungs of the old ladder are beaten.
    old = ["archetype:rusher", "archetype:quiet", "archetype:pawn_keeper", "archetype:cavalier", "archetype:centralist"]
    db_session.add_all(LadderBeaten(user_id=test_user_1.id, rung_key=key) for key in old)
    await db_session.commit()
    state = client.get(f"{API}/ladder", headers=auth(token_user_1)).json()
    statuses = {r["key"]: r["status"] for r in state["rungs"]}
    assert all(statuses[key] == "beaten" for key in old)
    current = next(r for r in state["rungs"] if r["status"] == "current")
    strongest = max(r["rating"] for r in state["rungs"] if r["status"] == "beaten")
    assert current["rating"] >= strongest  # not pushed down to beginner opponents
    assert "skipped" in statuses.values() and statuses[ladder.rungs()[0].key] == "skipped"
    start = client.post(f"{API}/ladder/start", headers=auth(token_user_1), json={"color": "white"}).json()
    assert start["opponent"]["key"] == current["key"] and start["step"] == state["step"]


def test_expected_score_and_k_factor():
    assert ladder.expected_score(1500, 1500) == pytest.approx(0.5)
    assert ladder.expected_score(1900, 1500) == pytest.approx(0.909, abs=0.01)


def test_a_start_retried_after_a_failure_forfeits_the_abandoned_game_once(client, token_user_1, fake_calibration,
                                                                         monkeypatch):
    """
    Task 45.6 (finding B-4 of the second cold pass): the forfeit used to be committed before the session was replaced,
    so a start that failed in between (Redis down at open_session) left the old session in place and the next start
    forfeited the same game again. The session is taken in one step (GETDEL) before the loss is written.
    """
    start = client.post(f"{API}/ladder/start", headers=auth(token_user_1), json={"color": "black"}).json()
    play_ladder_moves(client, token_user_1, start["opponent"], ["e2e4", "e7e5", "g1f3"], "black")   # the player moved

    def broken(*_args, **_kwargs):
        raise RuntimeError("redis is down")

    with monkeypatch.context() as patched:
        patched.setattr(ladder, "open_session", broken)
        failed = client.post(f"{API}/ladder/start", headers=auth(token_user_1), json={"color": "white"})
        assert failed.status_code == 500
    retried = client.post(f"{API}/ladder/start", headers=auth(token_user_1), json={"color": "white"}).json()
    assert retried["forfeited"] is None
    assert client.get(f"{API}/ladder", headers=auth(token_user_1)).json()["games"] == 1


def test_a_ladder_game_can_be_aborted_until_the_players_first_move(client, token_user_1, fake_calibration):
    """
    Task 44.7 (owner decision of 08.12.2026: if no move has been made, a game can always be cancelled). Playing Black,
    the opponent's first move is not the player's: the game is still cancellable - no result, no rating, and the next
    start forfeits nothing. After the player's own first move the cancel is refused (abort_too_late) and the session
    stays, so leaving still counts as a loss.
    """
    start = client.post(f"{API}/ladder/start", headers=auth(token_user_1), json={"color": "black"}).json()
    play_ladder_moves(client, token_user_1, start["opponent"], ["e2e4"], "black")   # the bot (White) opens
    aborted = client.post(f"{API}/ladder/abort", headers=auth(token_user_1))
    assert aborted.status_code == 200 and aborted.json() == {"aborted": True}
    restart = client.post(f"{API}/ladder/start", headers=auth(token_user_1), json={"color": "white"}).json()
    assert restart["forfeited"] is None
    assert client.get(f"{API}/ladder", headers=auth(token_user_1)).json()["games"] == 0

    play_ladder_moves(client, token_user_1, restart["opponent"], ["e2e4", "e7e5"], "white")   # the player has moved
    late = client.post(f"{API}/ladder/abort", headers=auth(token_user_1))
    assert late.status_code == 409 and late.json()["detail"]["code"] == "abort_too_late"
    again = client.post(f"{API}/ladder/start", headers=auth(token_user_1), json={"color": "white"}).json()
    assert again["forfeited"]["counted"] is True                                  # leaving after a move is a loss


async def test_a_session_written_by_a_newer_release_is_read_without_its_unknown_fields(client, test_user_1,
                                                                                         token_user_1, fake_calibration):
    """
    Task 39.141: during an update the old and the new API serve side by side for seconds. A session the newer one wrote
    with a field this release does not know used to fail every read here with a TypeError - a 500 for the player's bot
    move. The unknown field is dropped and the game goes on. (The first such field, the time control, is known since
    step 2 of 39.141, so the test writes one no release knows.)
    """
    start = client.post(f"{API}/ladder/start", headers=auth(token_user_1), json={"color": "black"}).json()
    key = ladder._key(test_user_1.id, "ladder")   # the one place the key's format lives: not copied here
    stored = json.loads(await redis_module.redis_client.get(key))
    await redis_module.redis_client.set(key, json.dumps({**stored, "a_field_of_a_newer_release": {"added": "later"}}))

    play_ladder_moves(client, token_user_1, start["opponent"], ["e2e4"], "black")   # a bot move request reads and writes
    session = await ladder.get_session(test_user_1.id)
    assert session is not None and session.max_ply == 0 and session.rung_key == start["opponent"]["key"]
    aborted = client.post(f"{API}/ladder/abort", headers=auth(token_user_1))
    assert aborted.status_code == 200 and aborted.json() == {"aborted": True}


def start_ladder(client, token) -> dict:
    """POST /ladder/start with White: the start's answer, its session_id included."""
    return client.post(f"{API}/ladder/start", headers=auth(token), json={"color": "white"}).json()


def abort_ladder(client, token, session_id: str | None):
    """POST /ladder/abort, naming the game by its session id as the board does since 39.158 (None - an older client)."""
    params = {"session_id": session_id} if session_id is not None else {}
    return client.post(f"{API}/ladder/abort", params=params, headers=auth(token))


async def test_a_ladder_cancel_names_its_game_and_keeps_another_games_session(client, test_user_1, token_user_1,
                                                                               fake_calibration):
    """
    Task 39.158: "Cancel" in one tab named no game, so it removed the session of the game the player had just started in
    another tab, before their first move - that game could no longer be saved. The start returns its game's session id
    and the cancel names it: another game's session stays, and the cancel is refused with a code - never a 200, which
    the board shows as a cancelled game.
    """
    first, second = start_ladder(client, token_user_1), start_ladder(client, token_user_1)
    assert first["session_id"] and second["session_id"] and first["session_id"] != second["session_id"]
    stale = abort_ladder(client, token_user_1, first["session_id"])
    assert stale.status_code == 409 and stale.json()["detail"]["code"] == "ladder_game_abort_unavailable"
    kept = await ladder.get_session(test_user_1.id)
    assert kept is not None and kept.session_id == second["session_id"]
    own = abort_ladder(client, token_user_1, second["session_id"])
    assert own.status_code == 200 and own.json() == {"aborted": True}
    assert await ladder.get_session(test_user_1.id) is None


@pytest.mark.parametrize("named", [False, True])
def test_a_ladder_cancel_with_nothing_to_cancel_is_refused(client, token_user_1, fake_calibration, named):
    # Task 39.158: with no open game the cancel answered 200 {"aborted": false}, and the board showed a cancelled game.
    refused = abort_ladder(client, token_user_1, uuid.uuid4().hex if named else None)
    assert refused.status_code == 409 and refused.json()["detail"]["code"] == "ladder_game_abort_unavailable"


async def test_a_ladder_cancel_without_an_id_keeps_the_rule_of_older_clients(client, test_user_1, token_user_1,
                                                                              fake_calibration):
    # Task 39.158: a client from before the release names no game - its cancel still cancels the open one.
    start_ladder(client, token_user_1)
    assert abort_ladder(client, token_user_1, None).json() == {"aborted": True}
    assert await ladder.get_session(test_user_1.id) is None


async def test_a_session_an_older_release_rewrote_is_taken_as_the_named_games(client, test_user_1, token_user_1,
                                                                               fake_calibration):
    # Task 39.158: during an update the older API rewrites a session without the id it does not know (ladder._load); the
    # game is still the one the board names, so its cancel goes on.
    start = start_ladder(client, token_user_1)
    key = ladder._key(test_user_1.id, "ladder")
    stored = json.loads(await redis_module.redis_client.get(key))
    await redis_module.redis_client.set(key, json.dumps({k: v for k, v in stored.items() if k != "session_id"}))
    assert abort_ladder(client, token_user_1, start["session_id"]).json() == {"aborted": True}
    assert await ladder.get_session(test_user_1.id) is None


def test_a_ladder_cancel_refuses_a_malformed_id(client, token_user_1, fake_calibration):
    # Task 39.158: the id is validated - only open_session's uuid4 hex is accepted.
    start_ladder(client, token_user_1)
    assert abort_ladder(client, token_user_1, "not-a-session-id").status_code == 422


async def test_the_ladder_cancel_ends_its_reads_before_the_redis_work(client, monkeypatch, token_user_1,
                                                                      fake_calibration):
    # Task 39.158: the user's read ends before the cancel's WATCH, so no pool connection is held during the Redis trips.
    from src.api import ladder as ladder_api

    start = start_ladder(client, token_user_1)
    request_db: list = []
    in_transaction: list[bool | None] = []
    real_end, real_abort = ladder_api.end_reads, ladder.abort_unstarted

    async def end_spy(db):
        request_db.append(db)
        await real_end(db)

    async def abort_spy(*args, **kwargs):
        in_transaction.append(request_db[-1].in_transaction() if request_db else None)
        return await real_abort(*args, **kwargs)

    monkeypatch.setattr(ladder_api, "end_reads", end_spy)
    monkeypatch.setattr(ladder, "abort_unstarted", abort_spy)
    assert abort_ladder(client, token_user_1, start["session_id"]).status_code == 200
    assert in_transaction == [False]


async def test_a_tournament_session_is_taken_back_only_while_it_is_that_games(test_user_1):
    # Task 39.153: a start whose game closed meanwhile takes back its own session, never one another start wrote since.
    # Task 39.154: whatever closed several games (a withdrawal) takes the session back when it is one of theirs.
    await ladder.open_session(test_user_1.id, "archetype:rusher", "white", scope="tournament", tournament_game_id=7)
    assert await ladder.clear_game_session(test_user_1.id, {8}) is False
    assert await ladder.clear_game_session(test_user_1.id, {3, 8, 9}) is False
    assert (await ladder.get_session(test_user_1.id, "tournament")).tournament_game_id == 7
    assert await ladder.clear_game_session(test_user_1.id, {3, 7, 9}) is True
    assert await ladder.get_session(test_user_1.id, "tournament") is None
    assert await ladder.clear_game_session(test_user_1.id, {7}) is False      # no session left: nothing to remove


async def test_an_abort_of_a_tournament_game_leaves_another_games_session(test_user_1):
    # Task 39.156: the check of the game is under the abort's own WATCH - the session of another game stays.
    await ladder.open_session(test_user_1.id, "archetype:rusher", "white", scope="tournament", tournament_game_id=7)
    assert await ladder.abort_unstarted(test_user_1.id, "tournament", tournament_game_id=8) is None
    assert (await ladder.get_session(test_user_1.id, "tournament")).tournament_game_id == 7
    removed = await ladder.abort_unstarted(test_user_1.id, "tournament", tournament_game_id=7)
    assert removed is not None and removed.tournament_game_id == 7
    assert await ladder.get_session(test_user_1.id, "tournament") is None


async def test_a_claim_takes_only_the_same_game_and_a_restore_never_replaces_a_newer_one(fake_calibration):
    """Task 39.232: a save claims the session of the game it checked - with every mark added after its read - and only
    that game's; putting a claimed session back fills only an empty slot, so a game started since keeps its own."""
    rung = ladder.rungs()[0]
    first = await ladder.open_session(7, rung, "white")
    await ladder.note_analysis(7)                                  # a mark written after the save's read
    claimed = await ladder.claim_session(7, first)
    assert claimed is not None and claimed.assisted == "engine_analysis"
    assert await ladder.get_session(7) is None
    assert await ladder.claim_session(7, first) is None            # claimed already: a second save gets nothing
    second = await ladder.open_session(7, rung, "white")
    assert await ladder.claim_session(7, first) is None            # another game's session is never taken
    await ladder.restore_session(7, claimed)
    assert (await ladder.get_session(7)).session_id == second.session_id
    await ladder.clear_session(7)
    await ladder.restore_session(7, claimed)
    assert (await ladder.get_session(7)).session_id == first.session_id
