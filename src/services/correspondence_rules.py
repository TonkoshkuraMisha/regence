"""
Pure rules of correspondence games (task 17.2), without a database or network, so a simple test checks them: the
allowed days per move and the limits, the colours of a new game, playing a move on the stored line, the result of a
resignation and of a missed deadline, when to remind the side to move of its deadline, the vacation allowance and its
effect on deadlines. The database work is src/services/correspondence.py.
"""

import random
from datetime import datetime, timedelta

import chess

from src.core.errors import DomainValueError
from src.models.game_outcome import GameResult
from src.services.game_engine import flag_outcome, legal_move, terminal_outcome

# Days a player has for each move (the choice of the challenge), as on Lichess and Chess.com.
DAYS_PER_MOVE = (1, 2, 3, 5, 7, 14)
# Games in progress per player: correspondence players keep dozens, the bound protects the lists and the deadline task.
MAX_ACTIVE_GAMES = 50
# Challenges a player may keep waiting at once (personal and open together).
MAX_PENDING_CHALLENGES = 10


def deadline(now: datetime, days: int) -> datetime:
    """When the side to move loses on time: days after the previous move (or the start)."""
    return now + timedelta(days=days)


def overdue(turn_deadline: datetime | None, now: datetime) -> bool:
    """
    Whether the side to move has already lost on time: the deadline has passed, even if the scheduled deadline task
    has not ended the game yet (cold audit 03.12.2026, task 39.3). The same comparison as that task's query.
    """
    return turn_deadline is not None and turn_deadline < now


# Vacation (task 35.19, owner decision 03.12.2026): whole days a player may book per calendar year (UTC); while it
# lasts the player's deadlines do not run.
VACATION_DAYS_PER_YEAR = 14


def vacation_days_left(days_used_this_year: int) -> int:
    """How many vacation days the player may still book this year."""
    return max(0, VACATION_DAYS_PER_YEAR - days_used_this_year)


def deadline_after(now: datetime, days: int, vacation_until: datetime | None) -> datetime:
    """The deadline of a player who must move now: it starts after their vacation, if they are on one."""
    start = vacation_until if vacation_until is not None and vacation_until > now else now
    return start + timedelta(days=days)


# The reminder of a running deadline (task 35.19): at most this long before it, and never earlier than half of the move
# window - a day before in games of 2+ days per move, 12 hours before in one-day games.
REMINDER_LEAD_MAX = timedelta(hours=24)


def reminder_lead(days: int) -> timedelta:
    """How long before the deadline the side to move is reminded."""
    return min(REMINDER_LEAD_MAX, timedelta(days=days) / 2)


def reminder_due(turn_deadline: datetime, days: int, now: datetime) -> bool:
    """The deadline is still ahead and within its reminder lead."""
    return now < turn_deadline <= now + reminder_lead(days)


def hours_left(turn_deadline: datetime, now: datetime) -> int:
    """Whole hours until the deadline, at least 1 - the number the reminder shows."""
    return max(1, int((turn_deadline - now).total_seconds() // 3600))


def colors(preference: str, author_id: int, acceptor_id: int, rng: random.Random | None = None) -> tuple[int, int]:
    """(white id, black id) of a new game: the author's wish, "random" - a coin."""
    if preference == "random":
        preference = (rng or random).choice(("white", "black"))
    return (author_id, acceptor_id) if preference == "white" else (acceptor_id, author_id)


def board_of(moves: str) -> chess.Board:
    """The board after the stored line (with the move stack: repetition counts)."""
    board = chess.Board()
    for uci in moves.split():
        board.push(chess.Move.from_uci(uci))
    return board


def side_to_move(board: chess.Board) -> str:
    """"white" or "black"."""
    return "white" if board.turn == chess.WHITE else "black"


def play(moves: str, uci: str) -> tuple[chess.Board, str, tuple[str, str] | None]:
    """
    The move on the stored line: (board after it, the new line, (result, termination) if the game ended on the board).
    An unreadable or illegal move is the refusal illegal_move.
    """
    board = board_of(moves)
    move = legal_move(board, uci)
    if move is None:
        raise DomainValueError("illegal_move", move=uci)
    board.push(move)
    line = f"{moves} {uci}".strip()
    return board, line, terminal_outcome(board)


def resignation(color: str) -> str:
    """The result when color resigns."""
    return GameResult.BLACK_WINS if color == "white" else GameResult.WHITE_WINS


def timeout(board: chess.Board) -> tuple[str, str]:
    """The side to move missed its deadline: a loss, or a draw if the opponent cannot mate at all (FIDE 6.9)."""
    return flag_outcome(board.fen(), side_to_move(board))
