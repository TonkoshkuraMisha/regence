# --- FILE: src/services/eval_store.py ---
"""
The open evaluation base (task 54.3): positions already evaluated by Stockfish, read from a compact file before the
engine is asked. The source is the open lichess evaluation dump (https://database.lichess.org/#evals,
lichess_db_eval.jsonl.zst, CC0 - ATTRIBUTION.md, "Data"): 419 million positions, each with the deepest search players'
browsers ran on the lichess analysis board. scripts/build_eval_store.py turns it into the file this module reads; the
setting EVAL_STORE_PATH names it (empty - the base is off).

The file: a header (MAGIC, then the record count as an unsigned 64-bit number), then fixed records of RECORD (14 bytes)
sorted by key:
- key - the first 8 bytes of BLAKE2b over the position packed by KEY_STATE (pieces, side to move, the castling rights
  the placement allows, and the en-passant square only when the capture is legal: what an EPD says, move counters
  not), read as a little-endian number. The dump writes the en-passant square by the same rule, so a position matches
  whether or not a pawn is pinned.
  Until task 54.10 the key was python-chess's polyglot Zobrist hash: positions sharing it can be crafted (a XOR of 781
  public numbers), and the lichess cloud holds such positions searched deep - built into the base they displaced the
  start position and 1.e4 (the builder keeps the deepest record of a key). A cryptographic hash cannot be steered;
- cp - the evaluation from White's side in centipawns, clamped to the 16-bit range (the dump's own convention: of 520
  mates in one in its first 18 thousand lines, every mate by White is +1 and every mate by Black -1);
- mate - mate in N from White's side (negative - Black mates), NO_MATE when the evaluation is not a mate;
- depth - the depth of the search (the dump goes up to 245);
- move - the best move packed into 16 bits (``pack_move``).
14 bytes a position: the whole dump takes about 5.9 GB, read through mmap - only the pages a lookup touches are loaded.

A lookup is an interpolation search: hash keys are spread evenly over the 64-bit range, so a key's place is estimated
from its value and found in a few probes; a binary search finishes what the estimate leaves. Two different positions
may still share a key by chance (a 64-bit hash over 419 million positions: one false hit in about 40 billion lookups);
a hit whose best move is not legal in the asked position is treated as a miss.

A rebuilt file replaces the old one atomically (scripts/build_eval_store.py writes a temporary file and renames it): a
process keeps reading the file it mapped, never a half-written one, and get_store opens the new one within
EVAL_STORE_RECHECK_S (the monthly refresh, task 54.8); a new file that cannot be opened leaves the old one serving.

Used by src/services/move_check.evaluate_cached before the engine (engine budget, CLAUDE.md rule 2.3); an evaluation is
engine help, and every route that reaches it is covered by the fair-play guard (rule 2.2). Only positions searched at
least as deep as the mentor's own search (move_check.ENGINE_DEPTH) are served from here.
"""

import hashlib
import logging
import mmap
import pathlib
import struct
import time
from dataclasses import dataclass

import chess

from src.core.config import settings
from src.services.mapped_file import ReopeningFile

logger = logging.getLogger(__name__)

MAGIC = b"RGEVAL02"  # file format and version; a different header is refused (01: polyglot keys, before 54.10)
HEADER = struct.Struct("<8sQ")  # MAGIC, record count
KEY_BYTES = 8  # the key: this many bytes of the position's BLAKE2b digest, an unsigned 64-bit number
# What the key hashes: White's pieces, then pawns, knights, bishops, rooks, queens, kings (Black's pieces follow from
# them), the castling rights the king and rook placement still allows, the side to move, the legal en-passant square
# (64: none).
KEY_STATE = struct.Struct("<8Q?B")
RECORD = struct.Struct("<QhbBH")  # key, cp, mate, depth, move - 14 bytes, no padding
NO_MATE = -128  # the mate field of an evaluation that is not a mate (a real mate is at most 127 moves either way)
CP_LIMIT = 32_000  # cp is clamped to +-this, inside the signed 16-bit range
PROMOTIONS = (None, chess.KNIGHT, chess.BISHOP, chess.ROOK, chess.QUEEN)  # promotion piece by its 3-bit code
# A binary search finishes once the interpolation's window is this small.
BINARY_BELOW = 64


@dataclass(frozen=True)
class StoredEval:
    """One position of the base: White's evaluation in centipawns or a mate, the search depth and the best move (UCI)."""
    cp_white: int
    mate: int | None
    depth: int
    best_uci: str


def position_key(board: chess.Board) -> int:
    """The key of a position: BLAKE2b (KEY_BYTES) over what makes it the position - the piece bitboards, the side to
    move, the castling rights the king and rook placement still allows and the en-passant square only when the capture is
    legal (what an
    EPD with legal en passant says, packed instead of written: half the cost) - so move counters are not part of it,
    and no position can be made to share another's key on purpose (task 54.10)."""
    en_passant = board.ep_square if board.ep_square is not None and board.has_legal_en_passant() else 64
    state = KEY_STATE.pack(board.occupied_co[chess.WHITE], board.pawns, board.knights, board.bishops, board.rooks,
                           board.queens, board.kings, board.clean_castling_rights(), board.turn, en_passant)
    return int.from_bytes(hashlib.blake2b(state, digest_size=KEY_BYTES).digest(), "little")


def pack_move(move: chess.Move) -> int:
    """A move in 16 bits: from-square (6 bits), to-square (6 bits), promotion piece (3 bits, PROMOTIONS)."""
    return move.from_square | move.to_square << 6 | PROMOTIONS.index(move.promotion) << 12


def unpack_move(packed: int) -> chess.Move:
    """The move ``pack_move`` packed."""
    return chess.Move(packed & 63, packed >> 6 & 63, PROMOTIONS[packed >> 12 & 7])


def pack_record(key: int, cp_white: int, mate: int | None, depth: int, move: chess.Move) -> bytes:
    """One record of the file (the builder writes them sorted by key)."""
    cp = max(-CP_LIMIT, min(CP_LIMIT, cp_white))
    return RECORD.pack(key, cp, NO_MATE if mate is None else max(-127, min(127, mate)), min(depth, 255), pack_move(move))


class EvalStore:
    """A built evaluation file opened for lookups (read-only mmap; safe to share between threads)."""

    def __init__(self, path: pathlib.Path):
        """Opens and maps the file; raises ValueError when its header is not this format's."""
        self._file = path.open("rb")
        try:
            self._map = mmap.mmap(self._file.fileno(), 0, access=mmap.ACCESS_READ)
        except (OSError, ValueError):
            self._file.close()
            raise
        try:
            if len(self._map) < HEADER.size:
                raise ValueError(f"evaluation store {path} is too short")
            magic, count = HEADER.unpack_from(self._map, 0)
            self.count: int = count
            if magic != MAGIC or len(self._map) != HEADER.size + self.count * RECORD.size:
                raise ValueError(f"evaluation store {path} has an unknown format")
        except ValueError:
            self.close()  # a refused file is released at once (the reopen path meets broken files, task 54.8)
            raise

    def close(self) -> None:
        """Unmaps and closes the file."""
        self._map.close()
        self._file.close()

    def _key_at(self, index: int) -> int:
        key: int = struct.unpack_from("<Q", self._map, HEADER.size + index * RECORD.size)[0]
        return key

    def _find(self, key: int) -> int | None:
        """The index of the record with this key, or None."""
        low, high = 0, self.count - 1
        if high < 0:
            return None
        low_key, high_key = self._key_at(low), self._key_at(high)
        if not low_key <= key <= high_key:
            return None
        while high - low > BINARY_BELOW and low_key < key < high_key:
            guess = low + (key - low_key) * (high - low) // (high_key - low_key)
            guess_key = self._key_at(guess)
            if guess_key == key:
                return guess
            if guess_key < key:
                low, low_key = guess + 1, self._key_at(guess + 1)
            else:
                high, high_key = guess - 1, self._key_at(guess - 1)
        while low <= high:
            middle = (low + high) // 2
            middle_key = self._key_at(middle)
            if middle_key == key:
                return middle
            if middle_key < key:
                low = middle + 1
            else:
                high = middle - 1
        return None

    def lookup(self, board: chess.Board) -> StoredEval | None:
        """The stored evaluation of the position, or None (absent, or a key collision: the best move is not legal)."""
        index = self._find(position_key(board))
        if index is None:
            return None
        _, cp, mate, depth, packed = RECORD.unpack_from(self._map, HEADER.size + index * RECORD.size)
        move = unpack_move(packed)
        if move not in board.legal_moves:
            return None
        return StoredEval(cp_white=cp, mate=None if mate == NO_MATE else mate, depth=depth, best_uci=move.uci())


# How often a process looks whether the file was replaced (a monthly rebuild, task 54.8, renames a new file over it):
# at most this many seconds after the rename the new file answers, without a restart.
EVAL_STORE_RECHECK_S = 60.0


_clock = time.monotonic  # tests move it past EVAL_STORE_RECHECK_S
_files: ReopeningFile[EvalStore] = ReopeningFile(
    "Evaluation store", EvalStore, EvalStore.close, EVAL_STORE_RECHECK_S, lambda: _clock())


def get_store() -> EvalStore | None:
    """
    The store EVAL_STORE_PATH names; None when the setting is empty or the file cannot be opened (logged - the mentor
    then asks the engine, as without the base). Opened once per process and looked at again every EVAL_STORE_RECHECK_S
    (src/services/mapped_file.py): a file renamed over it (the monthly rebuild) or one that appeared since is opened
    then, and a broken new file leaves the old one answering.
    """
    return _files.get(settings.EVAL_STORE_PATH)


def reset_store() -> None:
    """Closes the opened store (tests and a changed setting)."""
    _files.reset()
