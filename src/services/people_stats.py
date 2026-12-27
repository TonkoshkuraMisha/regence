"""
"What people play" statistics from the Lichess open database (task 54.6, stage 1: measure one month; task 54.7: the
same for Chess960 games).

Raw games are never stored. Each game of a monthly dump of rated standard games (database.lichess.org, CC0 1.0) adds
one count to every (position, move) it played in its first MAX_PLY plies, split by the players' rating band and the
game's speed, and by its result for White. Positions are keyed by their Polyglot Zobrist hash, so transpositions merge
into one position, as in the opening explorer (src/services/opening_explorer.py).

This module holds the pure rules (no files, network or database): which games count, how a game's movetext becomes
counts, and how big the aggregate would be once rare moves are dropped. The stage-1 measurement reads a dump with
scripts/measure_people_stats.py; its figures are in docs/RESEARCH.md ("What people play: one month measured"). Stage 2
(all 8.4 billion games) waits for the owner's yes (decisions, section 27).

Chess960 (task 54.7): a game of the Chess960 dump starts from its own position (its FEN header), so the same counts
form one tree per start position, all in one table: a Zobrist key already tells start positions apart, and
python-chess's Polyglot key reads a Chess960 board's castling rights by side (kingside, queenside), wherever its rooks
stand. A standard and a Chess960 aggregate are never merged: start position 518 has the standard start's key, and
Chess960 castling moves are written as the king taking its rook.

Sampling: a measurement of millions of games may keep only the positions whose key is divisible by `sample` (the
Zobrist key's bits are uniform, so that is a uniform 1-in-`sample` choice of positions); every count of a kept
position stays exact, and the size report multiplies its totals by `sample`. Without it one million games need
several gigabytes of memory, nearly all of it positions seen once.

A cell is one int: the position key (64 bits), the move (from, to and promotion: 15 bits), the rating band (2 bits) and
the speed (2 bits) packed together; its value packs the White wins, draws and Black wins in RESULT_BITS bits each.
Packing keeps a cell at about 100 bytes of Python memory instead of several hundred for tuples.
"""

from __future__ import annotations

import bisect
import re
from collections.abc import Iterable, Mapping
from dataclasses import dataclass

import chess
import chess.polyglot

from src.services.rating import classify_time_control

# How deep a game is counted, plies: the measurement records each position's ply, so the size for any shallower cap is
# read off the same run (PLY_CAPS).
MAX_PLY = 30
# Rating bands by the mean rating of the two players: below 1600, 1600-1999, 2000-2399, 2400 and above. A filter of the
# statistics, never a limit on who plays whom (CLAUDE.md, rule 7).
BAND_EDGES = (1600, 2000, 2400)
# Speeds in the site's own categories (src/services/rating.py, classify_time_control); a dump game without a clock
# ("-") is correspondence and is not counted.
SPEEDS = ("bullet", "blitz", "rapid", "classical")
# Results as White's score: index 0 a White win, 1 a draw, 2 a Black win.
RESULTS = {"1-0": 0, "1/2-1/2": 1, "0-1": 2}
# Bits per result count in a packed cell value: up to 2**30 - 1 games of one result per cell, far above any run (a
# month is ≈95 million games); people_stats_store.write_run refuses a field at the limit rather than carry silently.
RESULT_BITS = 30
# Endings that say nothing about the moves: a game abandoned before it started or ended for a rules infraction.
SKIPPED_ENDS = frozenset({"Abandoned", "Rules infraction"})
# The variants the aggregate is built for (task 54.7): the dump's Variant header (no header means standard).
VARIANTS = ("Standard", "Chess960")
# A Lichess engine account playing through the bot API: its moves are not people's.
BOT_TITLE = "BOT"
# The depth caps and the smallest game counts per (position, move) the size report is given for: the owner's choice of
# depth and pruning is made from these.
PLY_CAPS = (12, 16, 20, 24, 30)
MIN_GAMES = (1, 2, 5, 10, 50)
# Estimated bytes of one kept (position, move) in a compact file: the 8-byte position key and a 2-byte move, then per
# non-empty (band, speed) cell a 1-byte cell id and three 4-byte counts.
EDGE_BYTES = 8 + 2
CELL_BYTES = 1 + 3 * 4

_MASK = (1 << RESULT_BITS) - 1
# Movetext tokens: comments, variations' parentheses, move numbers, NAGs and the result are not moves.
_COMMENT = re.compile(r"\{[^}]*\}")
_NOT_MOVE = re.compile(r"^(\d+\.+|\$\d+|1-0|0-1|1/2-1/2|\*)$")


@dataclass(frozen=True, slots=True)
class GameCell:
    """Where a game's counts go: its rating band, speed and result (indices into BAND_EDGES' bands, SPEEDS, RESULTS)."""

    band: int
    speed: int
    result: int


def game_cell(headers: Mapping[str, str], variant: str = "Standard") -> GameCell | None:
    """
    The band, speed and result of a dump game from its PGN headers, or None when the game does not count: another
    variant than `variant`, a game without both ratings, a clock or a result, an abandoned game or a rules infraction,
    or a BOT account's game.
    """
    if headers.get("Variant", "Standard") != variant or headers.get("Termination") in SKIPPED_ENDS:
        return None
    if BOT_TITLE in (headers.get("WhiteTitle"), headers.get("BlackTitle")):
        return None
    result = RESULTS.get(headers.get("Result", ""))
    try:
        mean = (int(headers["WhiteElo"]) + int(headers["BlackElo"])) // 2
        base, increment = (int(part) for part in headers["TimeControl"].split("+"))
    except (KeyError, ValueError):
        return None
    if result is None:
        return None
    speed = SPEEDS.index(classify_time_control(base * 1000, increment * 1000))
    return GameCell(band=bisect.bisect_right(BAND_EDGES, mean), speed=speed, result=result)


def start_board(headers: Mapping[str, str], variant: str = "Standard") -> chess.Board | None:
    """
    The board a game starts from: the standard start, or for Chess960 the position of its FEN header (None if the
    header is missing or not a legal Chess960 start).
    """
    if variant != "Chess960":
        return chess.Board()
    try:
        board = chess.Board(headers["FEN"], chess960=True)
    except (KeyError, ValueError):
        return None
    return board if board.is_valid() and board.chess960_pos() is not None else None


def movetext_sans(movetext: str, limit: int = MAX_PLY) -> list[str]:
    """The first `limit` moves of a movetext in SAN, without comments, move numbers, NAGs or the result."""
    sans: list[str] = []
    for token in _COMMENT.sub(" ", movetext).split():
        if _NOT_MOVE.match(token):
            continue
        sans.append(token.rstrip("!?"))
        if len(sans) == limit:
            break
    return sans


def _move_code(move: chess.Move) -> int:
    return move.from_square | move.to_square << 6 | (move.promotion or 0) << 12


def cell_key(position: int, move: chess.Move, band: int, speed: int) -> int:
    """The packed key of one (position, move, band, speed) cell."""
    return position << 19 | _move_code(move) << 4 | band << 2 | speed


def unpack_key(key: int) -> tuple[int, int, int, int]:
    """(position key, move code, band, speed) of a packed cell key."""
    return key >> 19, key >> 4 & 0x7FFF, key >> 2 & 3, key & 3


def unpack_results(value: int) -> tuple[int, int, int]:
    """(White wins, draws, Black wins) of a packed cell value."""
    return value & _MASK, value >> RESULT_BITS & _MASK, value >> 2 * RESULT_BITS


def count_game(sans: Iterable[str], cell: GameCell, counts: dict[int, int], plies: dict[int, int],
               sample: int = 1, board: chess.Board | None = None) -> int:
    """
    Adds one game to `counts` (packed cell key -> packed results) and records each position's ply in `plies` (the first
    ply it was seen at), for the positions the sample keeps (module docstring). The game starts from `board` (a Chess960
    start, start_board) or the standard start; the board is played on. Stops at the first move that is not legal (a
    damaged movetext). Returns the plies played.
    """
    board = board if board is not None else chess.Board()
    one = 1 << cell.result * RESULT_BITS
    ply = 0
    for san in sans:
        try:
            move = board.parse_san(san)
        except ValueError:
            break
        position = chess.polyglot.zobrist_hash(board)
        if position % sample == 0:
            plies.setdefault(position, ply)
            key = cell_key(position, move, cell.band, cell.speed)
            counts[key] = counts.get(key, 0) + one
        board.push(move)
        ply += 1
    return ply


def merge(into: dict[int, int], other: Mapping[int, int]) -> None:
    """Adds the counts of `other` to `into` (packed values add field by field, no field reaches its limit)."""
    for key, value in other.items():
        into[key] = into.get(key, 0) + value


def size_report(counts: Mapping[int, int], plies: Mapping[int, int], sample: int = 1) -> dict[str, object]:
    """
    How big the aggregate is: per depth cap (PLY_CAPS) and smallest game count of a (position, move) (MIN_GAMES), the
    kept positions, (position, move) edges, non-empty (band, speed) cells and the estimated compact bytes - each
    multiplied by `sample`, the share of positions the counts kept.
    """
    edges: dict[int, list[int]] = {}           # (position, move) -> [games, non-empty cells]
    for key, value in counts.items():
        edge = key >> 4
        entry = edges.setdefault(edge, [0, 0])
        white, draws, black = unpack_results(value)
        entry[0] += white + draws + black
        entry[1] += 1
    report: dict[str, object] = {"sample": sample, "cells": len(counts) * sample, "edges": len(edges) * sample,
                                 "positions": len(plies) * sample}
    table: list[dict[str, int]] = []
    for cap in PLY_CAPS:
        for least in MIN_GAMES:
            positions: set[int] = set()
            kept_edges = kept_cells = 0
            for edge, (games, cells) in edges.items():
                position = edge >> 15
                if games < least or plies.get(position, MAX_PLY) >= cap:
                    continue
                positions.add(position)
                kept_edges += 1
                kept_cells += cells
            table.append({"ply_cap": cap, "min_games": least, "positions": len(positions) * sample,
                          "edges": kept_edges * sample, "cells": kept_cells * sample,
                          "bytes": (kept_edges * EDGE_BYTES + kept_cells * CELL_BYTES) * sample})
    report["kept"] = table
    return report
