"""
Variant matrix on the real path (task 42.23, owner decision 07.12.2026): the external review found defects that lived in
combinations nobody ran - odds x giver x colour (42.1: tempo odds given by Black stood at move 0). Every combination of
the registries below goes the whole way: invitation -> start -> the side to move moves -> the other side answers ->
resignation -> the stored PGN replays to the final position. The matrix is data: odds.KINDS and odds.GIVERS, so a new
kind or giver enters the matrix by itself. (Part 1: odds. Time controls and arena formats are the next parts of 42.23.)
"""

import io
import itertools
import time

import chess
import chess.pgn
import pytest

from src.models.game import Game, GameStatus
from src.services import odds
from src.services.game_engine import board_from_start_fen
from src.services.game_state import GAME_DEADLINES_KEY, first_move_abort_ms, state_manager
from src.services.matchmaker import MAX_BASE_TIME_MS, MIN_BASE_TIME_MS, matchmaker
from tests.state_setup import set_state_fields
from tests.test_casual_games import TC, _users

COLOURS = ("white", "black")
# How far past a deadline the timeout check runs: past the first-move window, past the clock and its lag allowance.
NO_SHOW_MARGIN_MS = 400
FLAG_MARGIN_MS = 60_000
MATRIX = list(itertools.product(odds.KINDS, odds.GIVERS, COLOURS))


@pytest.mark.parametrize(("kind", "giver", "creator_colour"), MATRIX, ids=["-".join(case) for case in MATRIX])
async def test_every_odds_combination_starts_plays_and_records(db_session, kind, giver, creator_colour):
    creator, acceptor = await _users(db_session, 1500, 1500)
    invite = await matchmaker.create_private_invite(creator.id, "c", 1500, *TC, color_pref=creator_colour,
                                                    odds_kind=kind, odds_giver=giver)
    assert invite["rated"] is False                                  # odds never change a rating
    started = await matchmaker.start_game_from_invite(invite["code"], acceptor.id, db=db_session)
    game_id = started["game_id"]
    game = await db_session.get(Game, game_id)
    giver_id = creator.id if giver == "creator" else acceptor.id
    giver_colour = chess.WHITE if game.white_player_id == giver_id else chess.BLACK
    assert game.white_player_id == (creator.id if creator_colour == "white" else acceptor.id)

    # The start: the position of the kind for the giver's colour, the side to move of that position everywhere.
    assert game.initial_fen == odds.odds_fen(kind, giver_colour)
    board = board_from_start_fen(game.initial_fen)
    state = await state_manager.get_game_state(game_id)
    mover = "white" if board.turn == chess.WHITE else "black"
    assert state["turn"] == mover and game.turn == mover[0]
    white_ms, black_ms = odds.odds_times(kind, giver_colour, TC[0])
    assert (int(state["white_time_ms"]), int(state["black_time_ms"])) == (white_ms, black_ms)
    assert game.hourglass == (kind == odds.HOURGLASS)

    # Two moves: the side to move, then the other side; a move out of turn is refused.
    players = {chess.WHITE: game.white_player_id, chess.BLACK: game.black_player_id}
    waiting = await state_manager.process_atomic_move(game_id, players[not board.turn], "early",
                                                      next(iter(board.legal_moves)).uci())
    assert waiting["status"] != "success"
    for ply in range(2):
        move = sorted(board.legal_moves, key=lambda m: m.uci())[0]
        res = await state_manager.process_atomic_move(game_id, players[board.turn], f"m{ply}", move.uci())
        assert res["status"] == "success", (ply, move.uci(), res)
        board.push(move)

    # The record: the resignation of the side to move; the PGN replays from its start to the position reached.
    loser = "1-0" if board.turn == chess.BLACK else "0-1"
    await state_manager.finish_game(db_session, game_id, loser, "resignation")
    await db_session.refresh(game)
    replay = chess.pgn.read_game(io.StringIO(game.pgn))
    final = replay.end().board()
    assert final.board_fen() == board.board_fen() and len(list(replay.mainline_moves())) == 2
    if game.initial_fen:
        assert f'[FEN "{game.initial_fen}"]' in game.pgn
    assert game.is_rated is False and game.white_rating_delta == 0 and game.black_rating_delta == 0


# --- Part 2: every time control - a no-show on the first move is only an abort, a flag after the first moves is a loss ---

# From the shortest base the server accepts to the longest, with the edges of the 30 s first-move window around it
# (task 42.4: a 15 s game used to be lost on the flag at move 0).
BASES_MS = sorted({MIN_BASE_TIME_MS, 20_000, 29_000, 30_000, 31_000, 45_000, 60_000, 180_000, 600_000, 1_800_000,
                   MAX_BASE_TIME_MS})


class _Recorder:
    """A connection manager that only records what would be sent."""

    def __init__(self):
        self.sent: list[tuple[int, dict]] = []

    async def send_personal_message(self, payload, user_id):
        self.sent.append((user_id, payload))

    async def broadcast_to_spectators(self, game_id, payload):
        self.sent.append((0, payload))


async def _rated_game(db_session, base_ms: int) -> tuple[Game, int, int]:
    white, black = await _users(db_session, 1500, 1500)
    game = Game(white_player_id=white.id, black_player_id=black.id, status=GameStatus.IN_PROGRESS,
                base_time_ms=base_ms, increment_ms=0, is_rated=True)
    db_session.add(game)
    await db_session.commit()
    await state_manager.initialize_game(game.id, white.id, black.id, base_ms, 0)
    return game, white.id, black.id


async def _expire(game_id: int, idle_ms: int) -> None:
    now = int(time.time() * 1000)
    await set_state_fields(game_id, {"last_move_at": str(now - idle_ms)})
    await state_manager.redis.zadd(GAME_DEADLINES_KEY, {str(game_id): 1})
    await state_manager.check_timeouts_once(_Recorder(), now_ms=now)


@pytest.mark.parametrize("base_ms", BASES_MS, ids=[f"{b // 1000}s" for b in BASES_MS])
async def test_a_first_move_no_show_is_only_an_abort_in_every_control(db_session, base_ms):
    game, _white, _black = await _rated_game(db_session, base_ms)
    state = await state_manager.get_game_state(game.id)
    await _expire(game.id, first_move_abort_ms(state) + NO_SHOW_MARGIN_MS)
    await db_session.refresh(game)
    assert game.status == GameStatus.ABORTED and game.result in (None, "*")
    assert (game.white_rating_delta or 0, game.black_rating_delta or 0) == (0, 0)


@pytest.mark.parametrize("base_ms", BASES_MS, ids=[f"{b // 1000}s" for b in BASES_MS])
async def test_a_flag_after_the_first_moves_is_a_loss_in_every_control(db_session, base_ms):
    game, white, black = await _rated_game(db_session, base_ms)
    for player, command, move in ((white, "w1", "e2e4"), (black, "b1", "e7e5")):
        res = await state_manager.process_atomic_move(game.id, player, command, move)
        assert res["status"] == "success", res
    state = await state_manager.get_game_state(game.id)
    await _expire(game.id, int(state["white_time_ms"]) + FLAG_MARGIN_MS)   # White to move, out of time
    await db_session.refresh(game)
    assert game.status == GameStatus.COMPLETED and game.result == "0-1"
    assert game.white_rating_delta < 0 < game.black_rating_delta
