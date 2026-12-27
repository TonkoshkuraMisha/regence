# --- FILE: src/services/eval_store.py ---
"""
The open evaluation base (task 54.3): positions already evaluated by Stockfish, read from a compact file before the
engine is asked. The source is the open lichess evaluation dump (https://database.lichess.org/#evals,
lichess_db_eval.jsonl.zst, CC0 - ATTRIBUTION.md, "Data"): 419 million positions, each with the deepest search players'
browsers ran on the lichess analysis board. scripts/build_eval_store.py turns it into the file this module reads; the
setting EVAL_STORE_PATH names it (empty - the base is off).

The file: a header (MAGIC, then the record count as an unsigned 64-bit number), then fixed records of RECORD (14 bytes)
sorted by key:
- key - the position's Zobrist hash (python-chess polyglot hashing: pieces, side to move, castling rights, and the
  en-passant file when an enemy pawn stands beside the pawn that just moved, legal capture or not), so move counters do
  not matter. The dump writes the en-passant square only when the capture is legal, so a position whose capturing pawn
  is pinned misses the base - a miss, never a false hit;
- cp - the evaluation from White's side in centipawns, clamped to the 16-bit range (the dump's own convention: of 520
  mates in one in its first 18 thousand lines, every mate by White is +1 and every mate by Black -1);
- mate - mate in N from White's side (negative - Black mates), NO_MATE when the evaluation is not a mate;
- depth - the depth of the search (the dump goes up to 245);
- move - the best move packed into 16 bits (``pack_move``).
14 bytes a position: the whole dump takes about 5.9 GB, read through mmap - only the pages a lookup touches are loaded.

A lookup is an interpolation search: Zobrist keys are spread evenly over the 64-bit range, so a key's place is
estimated from its value and found in a few probes; a binary search finishes what the estimate leaves. Two different
positions may share a key (a 64-bit hash over 419 million positions: one false hit in about 40 billion lookups); a hit
whose best move is not legal in the asked position is treated as a miss.

A rebuilt file replaces the old one atomically (scripts/build_eval_store.py writes a temporary file and renames it): a
process keeps reading the file it mapped, never a half-written one, and get_store opens the new one within
EVAL_STORE_RECHECK_S (the monthly refresh, task 54.8); a new file that cannot be opened leaves the old one serving.

Used by src/services/move_check.evaluate_cached before the engine (engine budget, CLAUDE.md rule 2.3); an evaluation is
engine help, and every route that reaches it is covered by the fair-play guard (rule 2.2). Only positions searched at
least as deep as the mentor's own search (move_check.ENGINE_DEPTH) are served from here.
"""

import logging
import mmap
import os
import pathlib
import struct
import threading
import time
from dataclasses import dataclass

import chess
import chess.polyglot

from src.core.config import settings

logger = logging.getLogger(__name__)

MAGIC = b"RGEVAL01"  # file format and version; a different header is refused
HEADER = struct.Struct("<8sQ")  # MAGIC, record count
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
    """The key of a position: its polyglot Zobrist hash (move counters are not part of it)."""
    return chess.polyglot.zobrist_hash(board)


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


@dataclass
class _Opened:
    """A path's store in this process (None - could not be opened), the file it was opened from, and when last checked."""

    store: EvalStore | None
    identity: tuple[int, int, int] | None
    checked_at: float


_lock = threading.Lock()
_opened: dict[str, _Opened] = {}
_clock = time.monotonic  # tests move it past EVAL_STORE_RECHECK_S


def _identity(path: str) -> tuple[int, int, int] | None:
    """Which file the path names now (inode, modification time, size); None when there is none."""
    try:
        found = os.stat(path)
    except OSError:
        return None
    return found.st_ino, found.st_mtime_ns, found.st_size


def get_store() -> EvalStore | None:
    """
    The store EVAL_STORE_PATH names; None when the setting is empty or the file cannot be opened (logged - the mentor
    then asks the engine, as without the base). Opened once per process and looked at again every EVAL_STORE_RECHECK_S:
    a file renamed over it (the monthly rebuild) or one that appeared since is opened then. The old store is not closed
    here - a lookup in another thread may still hold it; its mapping is released with the last reference.
    """
    path = settings.EVAL_STORE_PATH
    if not path:
        return None
    with _lock:
        now = _clock()
        current = _opened.get(path)
        if current is not None and now - current.checked_at < EVAL_STORE_RECHECK_S:
            return current.store
        identity = _identity(path)
        if current is not None and identity == current.identity:
            current.checked_at = now
            return current.store
        store: EvalStore | None
        try:
            store = EvalStore(pathlib.Path(path))
        except (OSError, ValueError) as exc:
            # A broken new file never replaces a working one: the old mapping still holds the previous month's base.
            store = current.store if current is not None else None
            logger.error("Evaluation store %s unavailable (%s); %s", path, exc,
                         "the previous file keeps answering" if store is not None else "the engine answers instead")
        else:
            if current is not None:
                logger.info("Evaluation store %s reopened: %s positions", path, store.count)
        _opened[path] = _Opened(store, identity, now)
        return store


def reset_store() -> None:
    """Closes the opened store (tests and a changed setting)."""
    with _lock:
        for opened in _opened.values():
            if opened.store is not None:
                opened.store.close()
        _opened.clear()
