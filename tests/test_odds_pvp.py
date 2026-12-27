"""
Odds in a game with a person (21.1, network): the position from the invitation, moves from it, PGN with FEN, no rating, time
odds, "hourglass".
"""

import io
import time

import chess
import chess.pgn
import pytest

from src.api.websockets import create_rematch_game
from src.models.game import Game
from src.services import odds
from src.services.game_engine import restore_board
from src.services.game_state import state_manager
from src.services.matchmaker import matchmaker
from tests.state_setup import set_state_fields
from tests.test_casual_games import TC, _users
from tests.test_chess960_pvp import _Recorder


def test_odds_positions_and_times():
    knight = chess.Board(odds.odds_fen("knight", chess.WHITE))
    assert knight.piece_at(chess.B1) is None and knight.piece_at(chess.B8) is not None
    rook = chess.Board(odds.odds_fen("rook", chess.BLACK))
    assert rook.piece_at(chess.A8) is None and not rook.has_queenside_castling_rights(chess.BLACK)
    assert odds.odds_fen("time", chess.WHITE) is None
    assert odds.odds_times("time", chess.WHITE, 180000) == (60000, 180000)
    assert odds.odds_times("knight", chess.WHITE, 180000) == (180000, 180000)


def test_time_odds_never_give_the_giver_more_time_in_short_controls():
    """Task 42.9: with a 30 s or 45 s base the floor of a minute gave the giver more time than the opponent."""
    for base in (30_000, 45_000, 60_000, 90_000, 120_000, 180_000, 300_000, 600_000):
        white, black = odds.odds_times("time", chess.WHITE, base)
        assert black == base and 0 < white <= base / 2, base
    assert odds.odds_times("time", chess.BLACK, 30_000) == (30_000, 15_000)
    assert odds.odds_times("time", chess.WHITE, 90_000) == (45_000, 90_000)
    assert odds.odds_times("time", chess.WHITE, 300_000) == (100_000, 300_000)   # unchanged where it was right


def test_tempo_odds_position():
    """\"Two moves in a row\": the receiver has already played two pawn moves, the giver is to move, the position is legal."""
    for giver, receiver_pawns in ((chess.WHITE, (chess.E5, chess.D5)), (chess.BLACK, (chess.E4, chess.D4))):
        board = chess.Board(odds.odds_fen(odds.TEMPO, giver))
        assert board.is_valid() and board.turn == giver and not board.is_check()
        assert all(board.piece_at(sq) is not None for sq in receiver_pawns)
        assert odds.TEMPO in odds.KINDS


@pytest.mark.parametrize("giver", ["creator", "acceptor"])
async def test_invite_with_material_odds(db_session, giver):
    a, b = await _users(db_session, 1500, 1500)
    invite = await matchmaker.create_private_invite(a.id, "a", 1500, *TC, color_pref="white", rated=True,
                                                    odds_kind="queen", odds_giver=giver)
    assert invite["rated"] is False  # с форой — без рейтинга
    started = await matchmaker.start_game_from_invite(invite["code"], b.id, db=db_session)
    game = await db_session.get(Game, started["game_id"])
    giver_color = chess.WHITE if giver == "creator" else chess.BLACK  # the creator plays white
    assert game.initial_fen == odds.odds_fen("queen", giver_color) and game.is_rated is False
    state = await state_manager.get_game_state(started["game_id"])
    assert state["board_fen"] == game.initial_fen and state["pgn"].startswith('[SetUp "1"]')

    res = await state_manager.process_atomic_move(started["game_id"], a.id, "c1", "e2e4")
    assert res["status"] == "success", res
    state = await state_manager.get_game_state(started["game_id"])
    assert state["pgn"].endswith("\n\n1. e4")
    board = restore_board(state["board_fen"], state["pgn"])
    assert board.move_stack and board.root().fen() == game.initial_fen

    await state_manager.finish_game(db_session, started["game_id"], "0-1", "resignation")
    await db_session.refresh(game)
    assert f'[FEN "{game.initial_fen}"]' in game.pgn and "1. e4" in game.pgn



@pytest.mark.parametrize("giver", ["creator", "acceptor"])
async def test_tempo_odds_given_by_black_start_with_black_to_move(db_session, giver):
    # Task 42.1 (external review 07.12): the game row and the Redis state said White to move while the position had Black
    # to move - Black's move was refused as not_your_turn, White's was illegal, and the game stood until its abort.
    a, b = await _users(db_session, 1500, 1500)
    creator_colour = "black" if giver == "creator" else "white"      # the giver plays Black
    invite = await matchmaker.create_private_invite(a.id, "a", 1500, *TC, color_pref=creator_colour,
                                                    odds_kind=odds.TEMPO, odds_giver=giver)
    started = await matchmaker.start_game_from_invite(invite["code"], b.id, db=db_session)
    game = await db_session.get(Game, started["game_id"])
    black_id = game.black_player_id
    assert game.initial_fen == odds.TEMPO_FEN[chess.BLACK] and game.turn == "b"
    state = await state_manager.get_game_state(started["game_id"])
    assert state["turn"] == "black"

    refused = await state_manager.process_atomic_move(started["game_id"], game.white_player_id, "c1", "g1f3")
    assert refused["status"] != "success"
    res = await state_manager.process_atomic_move(started["game_id"], black_id, "c2", "e7e5")
    assert res["status"] == "success", res
    state = await state_manager.get_game_state(started["game_id"])
    assert state["pgn"].endswith("\n\n1... e5") and state["turn"] == "white"

    await state_manager.finish_game(db_session, started["game_id"], "1-0", "resignation")
    await db_session.refresh(game)
    replay = chess.pgn.read_game(io.StringIO(game.pgn))
    assert [m.uci() for m in replay.mainline_moves()] == ["e7e5"] and "1... e5" in game.pgn


def test_the_first_mover_and_the_first_black_move_number():
    from src.services.game_engine import engine, starting_side

    assert starting_side(None) == "white" and starting_side(chess.STARTING_FEN) == "white"
    assert starting_side(odds.TEMPO_FEN[chess.BLACK]) == "black" and starting_side(odds.TEMPO_FEN[chess.WHITE]) == "white"
    header = odds.pgn_header(odds.TEMPO_FEN[chess.BLACK])
    ok, data = engine.process_move(odds.TEMPO_FEN[chess.BLACK], "e7e5", header)
    assert ok and data["new_pgn"].endswith("\n\n1... e5")             # numbered after the headers (it was a bare "e5")
    ok, data = engine.process_move(data["new_fen"], "g1f3", data["new_pgn"])
    assert ok and data["new_pgn"].endswith("1... e5 2. Nf3")


def test_the_clock_and_the_first_moves_follow_the_side_that_started():
    # Review of 42.1: nothing on the clock path may assume White moves first.
    from src.services.game_state import evaluate_clock_expiry, moves_made_by, next_timeout_deadline_ms

    state = {"turn": "black", "state_version": 0, "last_move_at": 1_000, "white_time_ms": 60_000,
             "black_time_ms": 5_000, "white_id": 1, "black_id": 2, "status": "in_progress"}
    assert next_timeout_deadline_ms(state) <= 1_000 + 5_000 + 1_000           # Black's clock is the one running
    assert evaluate_clock_expiry(state, 1_000 + 4_000) is None
    assert evaluate_clock_expiry(state, 1_000 + 5_000 + 5_000)[1] == 1        # Black flagged: White wins
    assert (moves_made_by(state, "black"), moves_made_by(state, "white")) == (0, 0)
    after_black = {**state, "turn": "white", "state_version": 1}
    assert (moves_made_by(after_black, "black"), moves_made_by(after_black, "white")) == (1, 0)
    white_first = {**state, "turn": "black", "state_version": 1}
    assert (moves_made_by(white_first, "white"), moves_made_by(white_first, "black")) == (1, 0)

async def test_invite_with_time_odds(db_session):
    a, b = await _users(db_session, 1500, 1500)
    invite = await matchmaker.create_private_invite(a.id, "a", 1500, 300000, 0, color_pref="black",
                                                    odds_kind="time", odds_giver="creator")
    started = await matchmaker.start_game_from_invite(invite["code"], b.id, db=db_session)
    state = await state_manager.get_game_state(started["game_id"])
    assert (int(state["white_time_ms"]), int(state["black_time_ms"])) == (300000, 100000)
    assert state["board_fen"] == chess.STARTING_FEN and state["pgn"] == ""


async def test_unknown_odds_are_ignored(db_session):
    a, _ = await _users(db_session, 1500, 1500)
    invite = await matchmaker.create_private_invite(a.id, "a", 1500, *TC, odds_kind="two_queens")
    assert invite["odds_kind"] == "" and invite["rated"] is True

def test_hourglass_clock_rules():
    """\"Hourglass\": the time spent by the mover goes to the opponent; without it - only the increment to the mover."""
    from src.services.game_state import clocks_after_move, live_clock_ms

    assert clocks_after_move(60000, 60000, 7000, 2000, hourglass=True) == (55000, 67000)
    assert clocks_after_move(60000, 60000, 7000, 2000, hourglass=False) == (55000, 60000)
    state = {"white_time_ms": "60000", "black_time_ms": "50000", "last_move_at": "1000", "turn": "white",
             "hourglass": "1"}
    assert (live_clock_ms(state, "white", 5000), live_clock_ms(state, "black", 5000)) == (56000, 54000)
    state["hourglass"] = "0"
    assert live_clock_ms(state, "black", 5000) == 50000


async def test_invite_with_hourglass(db_session):
    a, b = await _users(db_session, 1500, 1500)
    invite = await matchmaker.create_private_invite(a.id, "a", 1500, 180000, 0, color_pref="white", rated=True,
                                                    odds_kind="hourglass")
    assert invite["rated"] is False
    started = await matchmaker.start_game_from_invite(invite["code"], b.id, db=db_session)
    game = await db_session.get(Game, started["game_id"])
    assert game.hourglass is True and game.initial_fen is None and game.is_rated is False

    # White thought for 10 seconds: black got the same amount added.
    now_ms = int(time.time() * 1000)
    await set_state_fields(started["game_id"], {"last_move_at": now_ms - 10000})
    res = await state_manager.process_atomic_move(started["game_id"], a.id, "c1", "e2e4")
    assert res["status"] == "success", res
    white, black = res["white_time_ms"], res["black_time_ms"]
    assert 169000 <= white <= 170000 and 190000 <= black <= 191000 and white + black == 360000


async def test_match_found_and_rematch_keep_hourglass(db_session):
    a, b = await _users(db_session, 1500, 1500)
    recorder = _Recorder()
    invite = await matchmaker.create_private_invite(a.id, "a", 1500, *TC, odds_kind="hourglass")
    first = await matchmaker.start_game_from_invite(invite["code"], b.id, connection_manager=recorder, db=db_session)
    found = [m for _, m in recorder.sent if m.get("event") == "match_found"]
    assert len(found) == 2 and all(m["hourglass"] is True for m in found)

    prev_state = await state_manager.get_game_state(first["game_id"])
    await state_manager.claim_game_end(first["game_id"], "1-0", "resignation")
    await state_manager.finish_game(db_session, first["game_id"], "1-0", termination="resignation")
    rematch = await create_rematch_game(db_session, prev_state)
    game = await db_session.get(Game, rematch["game_id"])
    assert game.hourglass is True and game.is_rated is False


@pytest.mark.parametrize("kind", ["queen", "time", "tempo"])
async def test_a_rematch_gives_the_same_odds_to_the_same_player(db_session, kind):
    """Task 43.13 (P2-07): a rematch of an odds game started from the standard position with equal clocks."""
    a, b = await _users(db_session, 1500, 1500)
    invite = await matchmaker.create_private_invite(a.id, "a", 1500, *TC, color_pref="white", odds_kind=kind,
                                                    odds_giver="creator")      # a gives the odds, playing white
    first = await matchmaker.start_game_from_invite(invite["code"], b.id, db=db_session)
    prev_state = await state_manager.get_game_state(first["game_id"])
    assert (prev_state["odds_kind"], prev_state["odds_giver"]) == (kind, "white")
    await state_manager.claim_game_end(first["game_id"], "1-0", "resignation")
    await state_manager.finish_game(db_session, first["game_id"], "1-0", termination="resignation")

    rematch = await create_rematch_game(db_session, prev_state)
    game = await db_session.get(Game, rematch["game_id"])
    assert (game.white_player_id, game.black_player_id) == (b.id, a.id)          # colours swapped
    state = await state_manager.get_game_state(rematch["game_id"])
    assert state["odds_giver"] == "black"                                          # a still gives them, now as black
    expected_white, expected_black = odds.odds_times(kind, chess.BLACK, TC[0])
    assert (int(state["white_time_ms"]), int(state["black_time_ms"])) == (expected_white, expected_black)
    assert (game.initial_fen or chess.STARTING_FEN) == (odds.odds_fen(kind, chess.BLACK) or chess.STARTING_FEN)
    assert game.is_rated is False


@pytest.mark.parametrize("kind", ["queen", "time", "tempo"])
async def test_a_rematch_after_the_finish_still_gives_the_same_odds(db_session, kind):
    """
    The real path (re-audit of 12.12): finishing a game removes its Redis state, and accept_rematch reloads it from the
    games row (_load_game -> _recover_state_from_db). The odds must survive that, not only a state read before the end.
    """
    a, b = await _users(db_session, 1500, 1500)
    invite = await matchmaker.create_private_invite(a.id, "a", 1500, *TC, color_pref="white", odds_kind=kind,
                                                    odds_giver="creator")      # a gives the odds, playing white
    first = await matchmaker.start_game_from_invite(invite["code"], b.id, db=db_session)
    await state_manager.claim_game_end(first["game_id"], "1-0", "resignation")
    await state_manager.finish_game(db_session, first["game_id"], "1-0", termination="resignation")

    reloaded = await state_manager.get_game_state(first["game_id"], viewer_id=b.id)   # what accept_rematch sees
    assert (reloaded["odds_kind"], reloaded["odds_giver"]) == (kind, "white")
    rematch = await create_rematch_game(db_session, reloaded)
    state = await state_manager.get_game_state(rematch["game_id"])
    assert state["odds_giver"] == "black"                                          # a still gives them, now as black
    expected_white, expected_black = odds.odds_times(kind, chess.BLACK, TC[0])
    assert (int(state["white_time_ms"]), int(state["black_time_ms"])) == (expected_white, expected_black)


async def test_my_active_gives_an_hourglass_waiting_clock_as_it_is_now(client, db_session, monkeypatch):
    """
    Task 39.71 (review of #1162): the client reconciles a drifted clock from my-active, so its clocks must be live for
    both sides - in an hourglass game the waiting side gains what the mover spends (game_state.live_clock_ms). It was
    left at its stored value, and a poll would have pulled the waiting clock back.
    """
    from src.core.security import create_user_token

    a, b = await _users(db_session, 1500, 1500)
    invite = await matchmaker.create_private_invite(a.id, "a", 1500, 180000, 0, color_pref="white", rated=True,
                                                    odds_kind="hourglass")
    started = await matchmaker.start_game_from_invite(invite["code"], b.id, db=db_session)
    now_ms = state_manager.clock.now_ms()
    await set_state_fields(started["game_id"], {"last_move_at": now_ms - 10_000})   # white thinks 10 s

    polled = client.get("/api/v1/profile/games/my-active",
                        headers={"Authorization": f"Bearer {create_user_token(b)}"}).json()
    assert polled["game_id"] == started["game_id"]
    assert 169_000 <= polled["white_time_ms"] <= 170_000       # the mover's clock ran down
    assert 190_000 <= polled["black_time_ms"] <= 191_000       # the waiting side gained the same: live, not stored
