"""
A counted game against a bot is the server's, not the client's (task 43.5, cold review 08.12, R-03): the server kept
only the legality of the submitted moves and took the winner "on time" from the client, so a client could put moves of
its own into the bot's mouth or claim the bot flagged at once, and the result moved the tournament and ladder rating.
Now a ladder or tournament session keeps every bot reply the server gave, and the save checks the game against them;
a win on the bot's time is possible only once the bot's base time could have run. A forged game is marked like a hint:
a tournament loss, a ladder game without a climb. Over HTTP plus the pure rules (src/services/ladder.py).
"""

import re
import time
from pathlib import Path

import chess
import pytest

from src.services import ladder
from tests.bot_script import ask_bot, ask_tournament_bot
from tests.test_ladder import SCHOLARS_MATE, auth, fake_calibration, save  # noqa: F401 - the fixture, used by name
from tests.test_tournament_play import FOOLS_MATE, SAVE, create, my_game, save_body, start

LADDER = "/api/v1/bots/ladder"


def _session(**changes) -> ladder.LadderSession:
    return ladder.LadderSession(**{"rung_key": "morphy", "color": "white", "started_at": 1000.0, **changes})


# --- pure rules ---------------------------------------------------------------------------------------------------

def test_every_bot_move_must_be_a_reply_the_server_gave():
    # White plays e4, the bot (Black) answered e5 at ply 1; Qh5 is White again.
    session = _session(replies={"1": ["e7e5"]})
    assert not ladder.unverified_bot_move(session, ["e2e4", "e7e5", "d1h5"], "white")
    assert ladder.unverified_bot_move(session, ["e2e4", "d7d5"], "white")          # not what the server gave
    assert ladder.unverified_bot_move(session, ["e2e4", "e7e5", "d1h5", "b8c6"], "white")   # never asked
    assert not ladder.unverified_bot_move(session, [], "white")


def test_a_win_on_the_bots_time_needs_its_base_time_to_have_passed():
    session = _session(started_at=1000.0)
    assert not ladder.time_win_possible(session, 180_000, now=1000.0 + 179)
    assert ladder.time_win_possible(session, 180_000, now=1000.0 + 180)


def test_the_bots_reply_is_noted_only_on_its_turn_and_for_this_opponent():
    session = _session(color="white")
    board = chess.Board()
    assert not ladder._note_reply(session, board, "morphy", "e2e4")             # the player's turn: not the bot's
    board.push_uci("e2e4")
    assert not ladder._note_reply(session, board, "paulsen", "e7e5")             # another opponent
    assert ladder._note_reply(session, board, "morphy", "e7e5") and session.replies == {"1": ["e7e5"]}
    # A repeated request for the same position may get another reply: both are the server's.
    assert ladder._note_reply(session, board, "morphy", "c7c5") and session.replies == {"1": ["e7e5", "c7c5"]}
    assert not ladder._note_reply(session, board, "morphy", "c7c5")
    assert not ladder.unverified_bot_move(session, ["e2e4", "c7c5"], "white")


# --- the client's path --------------------------------------------------------------------------------------------

@pytest.mark.usefixtures("fake_calibration")
def test_a_ladder_game_with_a_forged_bot_move_does_not_count(client, token_user_1):
    opening = client.post(f"{LADDER}/start", headers=auth(token_user_1), json={"color": "white"}).json()
    opponent = opening["opponent"]
    # The bot is asked for its moves, but the saved game has a different reply of its own in their place.
    played = ["e2e4", "e7e5", "d1h5", "b8c6", "f1c4", "g8f6"]
    ask_bot(client, token_user_1, played, "white", config=opponent["config"])
    forged = [*SCHOLARS_MATE[:5], "a7a6", "h5f7"]                               # the bot "played" a6, not Nf6
    outcome = save(client, token_user_1, opponent, forged, "white", "1-0").json()["ladder"]
    assert not outcome["counted"] and outcome["reason"] == ladder.UNVERIFIED_BOT_MOVE


def test_a_tournament_game_with_moves_the_bot_never_gave_is_a_loss(client, token_user_1):
    t = create(client, token_user_1)
    game, color, opponent = my_game(t)
    start(client, token_user_1, t, game)
    saved = client.post(SAVE, headers=auth(token_user_1), json=save_body(game, color, opponent)).json()
    assert saved["tournament_forfeit"] == ladder.UNVERIFIED_BOT_MOVE


def test_an_instant_win_on_the_bots_time_is_a_loss(client, token_user_1):
    t = create(client, token_user_1)
    game, color, opponent = my_game(t)
    start(client, token_user_1, t, game)
    win = "1-0" if color == "white" else "0-1"
    saved = client.post(SAVE, headers=auth(token_user_1), json=save_body(
        game, color, opponent, moves_uci=[], termination="timeout", result=win)).json()
    assert saved["tournament_forfeit"] == ladder.UNEARNED_TIME_WIN


def test_a_win_on_time_after_the_bots_base_time_counts(client, token_user_1, monkeypatch):
    t = create(client, token_user_1)
    game, color, opponent = my_game(t)
    start(client, token_user_1, t, game)
    line = FOOLS_MATE[:2]
    ask_tournament_bot(client, token_user_1, opponent, color, line)
    later = time.time() + game["base_time_ms"] / 1000 + 1
    monkeypatch.setattr("src.services.ladder.wall_clock", lambda: later)
    win = "1-0" if color == "white" else "0-1"
    saved = client.post(SAVE, headers=auth(token_user_1), json=save_body(
        game, color, opponent, moves_uci=line, termination="timeout", result=win)).json()
    assert saved["tournament_forfeit"] is None


# --- the ladder's time control is the server's, kept from the start (task 39.141, step 2) --------------------------
# The bot's base time a win on its clock is judged by used to come from the save request: a client could play a 3+2 game
# and claim the bot flagged a second in with base_time_ms=1000. Now the start records the hall's control in the session
# (no shorter than LADDER_MIN_BASE_MS, the hall's shortest), the save must match it, and a win on time is judged by it.

THREE_TWO = {"base_time_ms": 180_000, "increment_ms": 2_000}
ONE_ZERO = {"base_time_ms": 60_000, "increment_ms": 0}


def _ladder_start(client, token, **control) -> dict:
    opening = client.post(f"{LADDER}/start", headers=auth(token), json={"color": "white", **control})
    assert opening.status_code == 200, opening.text
    return opening.json()["opponent"]


@pytest.mark.usefixtures("fake_calibration")
def test_a_ladder_save_with_another_time_control_than_its_start_is_refused(client, token_user_1):
    opponent = _ladder_start(client, token_user_1, **THREE_TWO)
    line = SCHOLARS_MATE[:2]
    ask_bot(client, token_user_1, line, "white", config=opponent["config"])
    refused = save(client, token_user_1, opponent, line, "white", "1-0", termination="timeout",
                   base_time_ms=1_000, increment_ms=2_000)
    assert refused.status_code == 409 and refused.json()["detail"]["code"] == "ladder_game_mismatch"
    other_increment = save(client, token_user_1, opponent, line, "white", "1-0", termination="timeout",
                           base_time_ms=180_000, increment_ms=0)
    assert other_increment.status_code == 409 and other_increment.json()["detail"]["code"] == "ladder_game_mismatch"


@pytest.mark.usefixtures("fake_calibration")
def test_a_ladder_save_with_the_other_colour_than_its_start_is_refused(client, token_user_1):
    # The session keeps the colour the game started with, so a game played on with the other side (task 53.12 offers
    # that only outside counted games) can never be saved as a ladder game.
    opponent = _ladder_start(client, token_user_1, **THREE_TWO)
    line = SCHOLARS_MATE[:2]
    ask_bot(client, token_user_1, line, "white", config=opponent["config"])
    refused = save(client, token_user_1, opponent, line, "black", "1-0", termination="resignation", **THREE_TWO)
    assert refused.status_code == 409 and refused.json()["detail"]["code"] == "ladder_game_mismatch"


@pytest.mark.usefixtures("fake_calibration")
def test_a_ladder_win_on_the_bots_time_before_its_kept_base_time_does_not_count(client, token_user_1, monkeypatch):
    opponent = _ladder_start(client, token_user_1, **ONE_ZERO)
    line = SCHOLARS_MATE[:2]
    ask_bot(client, token_user_1, line, "white", config=opponent["config"])
    monkeypatch.setattr("src.services.ladder.wall_clock", lambda: time.time() + 30)
    outcome = save(client, token_user_1, opponent, line, "white", "1-0", termination="timeout", **ONE_ZERO).json()
    assert not outcome["ladder"]["counted"] and outcome["ladder"]["reason"] == ladder.UNEARNED_TIME_WIN


@pytest.mark.usefixtures("fake_calibration")
def test_a_ladder_win_on_the_bots_time_after_its_kept_base_time_counts(client, token_user_1, monkeypatch):
    opponent = _ladder_start(client, token_user_1, **ONE_ZERO)
    line = SCHOLARS_MATE[:2]
    ask_bot(client, token_user_1, line, "white", config=opponent["config"])
    monkeypatch.setattr("src.services.ladder.wall_clock", lambda: time.time() + 61)
    outcome = save(client, token_user_1, opponent, line, "white", "1-0", termination="timeout", **ONE_ZERO).json()
    assert outcome["ladder"]["counted"]


@pytest.mark.usefixtures("fake_calibration")
def test_a_ladder_session_without_a_control_never_counts_a_win_on_time_but_counts_a_mate(
        client, token_user_1, monkeypatch):
    # A tab opened before the release starts without a control (or the old API rewrote the session during the update):
    # the bot's base time is unknown, so a win on its clock does not count however late - never judged by the request's.
    opponent = _ladder_start(client, token_user_1)
    line = SCHOLARS_MATE[:2]
    ask_bot(client, token_user_1, line, "white", config=opponent["config"])
    monkeypatch.setattr("src.services.ladder.wall_clock", lambda: time.time() + 3_600)
    outcome = save(client, token_user_1, opponent, line, "white", "1-0", termination="timeout", **THREE_TWO).json()
    assert not outcome["ladder"]["counted"] and outcome["ladder"]["reason"] == ladder.UNEARNED_TIME_WIN
    # Any other result of such a session counts as before.
    opponent = _ladder_start(client, token_user_1)
    ask_bot(client, token_user_1, SCHOLARS_MATE, "white", config=opponent["config"])
    mate = save(client, token_user_1, opponent, SCHOLARS_MATE, "white", "1-0", **THREE_TWO).json()
    assert mate["ladder"]["counted"]


@pytest.mark.usefixtures("fake_calibration")
@pytest.mark.parametrize("control", [
    {"base_time_ms": 59_999},                                   # shorter than the hall's shortest control
    {"base_time_ms": 1_000, "increment_ms": 0},
    {"base_time_ms": 180_000, "increment_ms": -1},
    {"base_time_ms": 14_400_001},                               # longer than the hall's longest
    {"base_time_ms": 180_000, "increment_ms": 180_001},
])
def test_a_ladder_start_refuses_a_control_the_hall_cannot_set(client, token_user_1, control):
    refused = client.post(f"{LADDER}/start", headers=auth(token_user_1), json={"color": "white", **control})
    assert refused.status_code == 422


@pytest.mark.usefixtures("fake_calibration")
async def test_the_kept_time_control_survives_every_session_update(client, test_user_1, token_user_1):
    # Every bot reply noted is a rewrite of the session (_update, WATCH/MULTI): one that dropped the control would make
    # no win on the bot's time count again, while every other result still would - unseen (independent review, 39.141).
    opponent = _ladder_start(client, token_user_1, **THREE_TWO)
    ask_bot(client, token_user_1, SCHOLARS_MATE[:4], "white", config=opponent["config"])
    session = await ladder.get_session(test_user_1.id)
    assert session is not None and session.replies.keys() == {"1", "3"}
    assert (session.base_time_ms, session.increment_ms) == (180_000, 2_000)


def test_the_ladder_control_bounds_are_the_halls():
    # The ladder start takes exactly the controls the hall can set: a picker widened (a 30-second preset, a longer manual
    # base) without the server would make the start refuse the player's choice - this test fails first, and the minimum
    # is then moved on purpose, not by accident.
    client_src = Path(__file__).resolve().parents[1] / "frontend" / "src"
    picker = (client_src / "components" / "chessboard" / "TimeControlPicker.tsx").read_text(encoding="utf-8")
    manual_base = re.search(r"min=\{(\d+)\}\s+max=\{(\d+)\}\s+value=\{manualBaseMinutes\}", picker)
    manual_inc = re.search(r"min=\{(\d+)\}\s+max=\{(\d+)\}\s+value=\{manualIncSeconds\}", picker)
    assert manual_base and manual_inc
    presets = re.findall(r"option\('\w+', ([\d.]+), ([\d.]+)",
                         (client_src / "config" / "timeControls.ts").read_text(encoding="utf-8"))
    minutes = [float(base) for base, _ in presets] + [float(manual_base[1]), float(manual_base[2])]
    seconds = [float(inc) for _, inc in presets] + [float(manual_inc[1]), float(manual_inc[2])]
    assert min(minutes) * 60_000 == ladder.LADDER_MIN_BASE_MS
    assert max(minutes) * 60_000 == ladder.LADDER_MAX_BASE_MS
    assert (min(seconds), max(seconds) * 1000) == (0, ladder.LADDER_MAX_INCREMENT_MS)


def test_a_session_written_before_the_control_was_kept_loads_without_one():
    old = '{"rung_key": "morphy", "color": "white", "started_at": 1000.0, "max_ply": 3}'
    session = ladder._load(old)
    assert (session.base_time_ms, session.increment_ms) == (None, None)
    assert not ladder.time_win_possible(session, session.base_time_ms, now=1000.0 + 86_400)


@pytest.mark.usefixtures("fake_calibration")
def test_the_session_start_and_the_time_win_check_read_one_clock(client, token_user_1, monkeypatch):
    """Task 39.236: the session's started_at read the global time.time while the save's check read the module clock - a
    clock set before the start (a test, or any time source but the system one) put the two minutes or years apart."""
    start_at = 1_000_000.0
    monkeypatch.setattr("src.services.ladder.wall_clock", lambda: start_at)
    opponent = _ladder_start(client, token_user_1, **ONE_ZERO)
    line = SCHOLARS_MATE[:2]
    ask_bot(client, token_user_1, line, "white", config=opponent["config"])
    monkeypatch.setattr("src.services.ladder.wall_clock", lambda: start_at + 61)
    outcome = save(client, token_user_1, opponent, line, "white", "1-0", termination="timeout", **ONE_ZERO).json()
    assert outcome["ladder"]["counted"]


# --- the save names its ladder game (task 39.237) -------------------------------------------------------------------

def _named_start(client, token) -> tuple[dict, str]:
    """A ladder start through the client's request: the opponent and the session_id the save names."""
    opening = client.post(f"{LADDER}/start", headers=auth(token), json={"color": "white", **THREE_TWO})
    assert opening.status_code == 200, opening.text
    return opening.json()["opponent"], opening.json()["session_id"]


@pytest.mark.usefixtures("fake_calibration")
def test_a_ladder_save_naming_another_game_is_refused_and_writes_nothing(client, token_user_1):
    opponent, session_id = _named_start(client, token_user_1)
    other = "f" * 32 if session_id != "f" * 32 else "e" * 32
    refused = save(client, token_user_1, opponent, [], "white", "0-1", termination="resignation",
                   ladder_session_id=other, **THREE_TWO)
    assert refused.status_code == 409 and refused.json()["detail"]["code"] == "ladder_game_missing"
    malformed = save(client, token_user_1, opponent, [], "white", "0-1", termination="resignation",
                     ladder_session_id="not-a-session", **THREE_TWO)
    assert malformed.status_code == 422
    # Neither wrote anything: the game is still open, and its own save counts it.
    counted = save(client, token_user_1, opponent, [], "white", "0-1", termination="resignation",
                   ladder_session_id=session_id, **THREE_TWO)
    assert counted.status_code == 200 and counted.json()["ladder"]["counted"], counted.text


@pytest.mark.usefixtures("fake_calibration")
def test_a_ladder_save_from_a_client_that_names_no_game_still_counts(client, token_user_1):
    opponent, _session_id = _named_start(client, token_user_1)
    counted = save(client, token_user_1, opponent, [], "white", "0-1", termination="resignation", **THREE_TWO)
    assert counted.status_code == 200 and counted.json()["ladder"]["counted"], counted.text
