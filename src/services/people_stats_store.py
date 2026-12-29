"""
The "what people play" aggregate on disk (tasks 54.6 and 54.7): an exact count of a whole monthly dump, or of many, in
bounded memory. The counts of src/services/people_stats.py are flushed as sorted runs (files of fixed-size records)
whenever they reach a size, and the runs are merged at the end: equal cells are summed, and a (position, move) seen in
fewer than `min_games` games is dropped only then. Dropping rare moves earlier (per month or per run) would lose moves
that are rare in each part and frequent in all (docs/RESEARCH.md, "What people play: one month measured").

The merged file is the aggregate itself: records sorted by position, and PeopleStatsFile finds a position's moves by
binary search over a read-only mmap, as src/services/eval_store.py does for evaluations. The setting PEOPLE_STATS_PATH
names the file of standard games the site reads, PEOPLE960_STATS_PATH the file of Chess960 games (empty - off;
get_people_stats, reopened when a rebuild replaces it, src/services/mapped_file.py); the opening explorer and the
Chess960 explorer show them (src/services/opening_explorer.py). Nothing here touches the
database or the network; the builder (scripts/measure_people_stats.py --build) chooses the files and runs it at the
lowest priority.

Disk: a merge of more than MAX_FAN_IN runs holds the intermediate runs beside the given ones, about twice the run bytes
plus the output at its peak; an interrupted build leaves its run-*.run and merge-*.run files in the scratch directory.

A record (RECORD, little-endian): the position key (8 bytes), the move, band and speed of people_stats' packed cell key
(4 bytes), and the White wins, draws and Black wins (4 bytes each).
"""

from __future__ import annotations

import heapq
import mmap
import struct
import time
from collections.abc import Collection, Iterable, Iterator, Mapping
from dataclasses import dataclass
from pathlib import Path

import chess
import chess.polyglot

from src.core.config import settings
from src.services import people_stats
from src.services.mapped_file import ReopeningFile

RECORD = struct.Struct("<QI3I")
# Records read from a run at a time: 64 thousand records are 1.5 MB per open run.
READ_RECORDS = 1 << 16
# The most runs merged at once: more are merged in groups into intermediate runs first (open files and read buffers).
MAX_FAN_IN = 128
# The low part of a packed cell key: the move (15 bits), band (2) and speed (2) - people_stats.cell_key.
_LOW_BITS = 19
_LOW_MASK = (1 << _LOW_BITS) - 1


@dataclass(frozen=True, slots=True)
class MergeStats:
    """What a merge kept: positions, (position, move) edges, (band, speed) cells, and the file's bytes."""

    positions: int
    edges: int
    cells: int
    bytes: int


_FIELD_LIMIT = (1 << people_stats.RESULT_BITS) - 1


def write_run(counts: Mapping[int, int], path: Path) -> int:
    """
    Writes counts (people_stats' packed cell key -> packed results) to `path` sorted by key; returns the records. A
    result field at its limit may have carried into the next one, so it is refused (OverflowError: flush runs sooner).
    """
    with path.open("wb") as out:
        buffer = bytearray()
        for key in sorted(counts):
            white, draws, black = people_stats.unpack_results(counts[key])
            if max(white, draws) >= _FIELD_LIMIT or counts[key] >> 3 * people_stats.RESULT_BITS:
                raise OverflowError(f"a packed result of cell {key:#x} reached its {people_stats.RESULT_BITS}-bit limit")
            buffer += RECORD.pack(key >> _LOW_BITS, key & _LOW_MASK, white, draws, black)
            if len(buffer) >= READ_RECORDS * RECORD.size:
                out.write(buffer)
                buffer.clear()
        out.write(buffer)
    return len(counts)


def read_run(path: Path) -> Iterator[tuple[int, int, int, int]]:
    """The records of a run or a merged file as (packed cell key, White wins, draws, Black wins), in key order."""
    with path.open("rb") as source:
        while chunk := source.read(READ_RECORDS * RECORD.size):
            for position, low, white, draws, black in RECORD.iter_unpack(chunk):
                yield position << _LOW_BITS | low, white, draws, black


def _summed(paths: Iterable[Path]) -> Iterator[tuple[int, int, int, int]]:
    """The runs merged in key order with equal keys summed."""
    current: list[int] | None = None
    for key, white, draws, black in heapq.merge(*(read_run(path) for path in paths)):
        if current is not None and current[0] == key:
            current[1] += white
            current[2] += draws
            current[3] += black
            continue
        if current is not None:
            yield current[0], current[1], current[2], current[3]
        current = [key, white, draws, black]
    if current is not None:
        yield current[0], current[1], current[2], current[3]


def _write_records(records: Iterable[tuple[int, int, int, int]], path: Path) -> None:
    with path.open("wb") as out:
        buffer = bytearray()
        for key, white, draws, black in records:
            buffer += RECORD.pack(key >> _LOW_BITS, key & _LOW_MASK, white, draws, black)
            if len(buffer) >= READ_RECORDS * RECORD.size:
                out.write(buffer)
                buffer.clear()
        out.write(buffer)


def merge_runs(paths: list[Path], out: Path, min_games: int = 1, scratch: Path | None = None) -> MergeStats:
    """
    Merges sorted runs into `out`, summing equal cells and keeping only the (position, move) edges played in at least
    `min_games` games (all their band and speed cells together). Over MAX_FAN_IN runs are first merged in groups into
    intermediate runs in `scratch` (default: next to `out`), unpruned; the runs given are left in place.
    """
    scratch = scratch if scratch is not None else out.parent
    level = 0
    while len(paths) > MAX_FAN_IN:
        grouped: list[Path] = []
        for start in range(0, len(paths), MAX_FAN_IN):
            group_path = scratch / f"merge-{level}-{start // MAX_FAN_IN}.run"
            _write_records(_summed(paths[start:start + MAX_FAN_IN]), group_path)
            grouped.append(group_path)
        if level > 0:
            for path in paths:
                path.unlink()
        paths, level = grouped, level + 1
    positions = edges = cells = 0
    last_position = -1
    with out.open("wb") as sink:
        buffer = bytearray()
        edge_key = -1
        edge_cells: list[tuple[int, int, int, int]] = []

        def flush_edge() -> None:
            nonlocal positions, edges, cells, last_position
            if not edge_cells or sum(w + d + b for _, w, d, b in edge_cells) < min_games:
                return
            position = edge_key >> 15
            if position != last_position:
                positions += 1
                last_position = position
            edges += 1
            cells += len(edge_cells)
            for key, white, draws, black in edge_cells:
                buffer.extend(RECORD.pack(key >> _LOW_BITS, key & _LOW_MASK, white, draws, black))

        for record in _summed(paths):
            if record[0] >> 4 != edge_key:
                flush_edge()
                edge_key = record[0] >> 4
                edge_cells = []
                if len(buffer) >= READ_RECORDS * RECORD.size:
                    sink.write(buffer)
                    buffer.clear()
            edge_cells.append(record)
        flush_edge()
        sink.write(buffer)
    if level > 0:
        for path in paths:
            path.unlink()
    return MergeStats(positions=positions, edges=edges, cells=cells, bytes=out.stat().st_size)


@dataclass(frozen=True, slots=True)
class PeopleMove:
    """One move people played from a position, summed over the chosen rating bands and speeds."""

    move: chess.Move
    white_wins: int
    draws: int
    black_wins: int

    @property
    def games(self) -> int:
        """Games the move was played in."""
        return self.white_wins + self.draws + self.black_wins


def _move_of(code: int) -> chess.Move:
    """The move of people_stats' 15-bit move code (from square, to square, promotion piece)."""
    return chess.Move(code & 63, code >> 6 & 63, (code >> 12) or None)


class PeopleStatsFile:
    """A merged aggregate opened for lookups (read-only mmap; safe to share between threads)."""

    def __init__(self, path: Path):
        """Opens and maps the file; raises ValueError when its size is not a whole number of records."""
        self._file = path.open("rb")
        size = path.stat().st_size
        if size % RECORD.size:
            self._file.close()
            raise ValueError(f"people statistics {path}: {size} bytes is not a whole number of records")
        self.count = size // RECORD.size
        try:
            # An empty aggregate (every move pruned) cannot be mapped: an empty buffer, it simply answers nothing.
            self._map: mmap.mmap | bytes = mmap.mmap(self._file.fileno(), 0, access=mmap.ACCESS_READ) if size else b""
        except (OSError, ValueError):
            self._file.close()
            raise

    def close(self) -> None:
        """Unmaps and closes the file."""
        if isinstance(self._map, mmap.mmap):
            self._map.close()
        self._file.close()

    def _position_at(self, index: int) -> int:
        position: int = struct.unpack_from("<Q", self._map, index * RECORD.size)[0]
        return position

    def _first(self, position: int) -> int:
        """The index of the first record of this position or after it (binary search)."""
        low, high = 0, self.count
        while low < high:
            middle = (low + high) // 2
            if self._position_at(middle) < position:
                low = middle + 1
            else:
                high = middle
        return low

    def moves(self, board: chess.Board, bands: Collection[int] | None = None,
              speeds: Collection[int] | None = None) -> list[PeopleMove]:
        """
        The moves people played from this position, most played first, summed over `bands` and `speeds` (indexes of
        people_stats.BAND_EDGES' bands and people_stats.SPEEDS; None - all). A stored move that is not legal here is a
        key collision with another position and is left out.
        """
        position = chess.polyglot.zobrist_hash(board)
        totals: dict[int, list[int]] = {}
        index = self._first(position)
        while index < self.count and self._position_at(index) == position:
            _, low, white, draws, black = RECORD.unpack_from(self._map, index * RECORD.size)
            index += 1
            code, band, speed = low >> 4 & 0x7FFF, low >> 2 & 3, low & 3
            if (bands is not None and band not in bands) or (speeds is not None and speed not in speeds):
                continue
            total = totals.setdefault(code, [0, 0, 0])
            total[0] += white
            total[1] += draws
            total[2] += black
        found = [PeopleMove(_move_of(code), *total) for code, total in totals.items()]
        legal = [move for move in found if move.move in board.legal_moves]
        return sorted(legal, key=lambda move: (-move.games, move.move.uci()))


# How often a process looks whether the file was replaced by a rebuild: at most this many seconds after the rename the
# new file answers, without a restart (the same rule as the evaluation base, src/services/mapped_file.py).
PEOPLE_STATS_RECHECK_S = 60.0

_clock = time.monotonic  # tests move it past PEOPLE_STATS_RECHECK_S
_files: ReopeningFile[PeopleStatsFile] = ReopeningFile(
    "People statistics", PeopleStatsFile, PeopleStatsFile.close, PEOPLE_STATS_RECHECK_S, lambda: _clock())


def people_stats_path(variant: str) -> str:
    """The path the settings name for the aggregate of a variant of people_stats.VARIANTS (empty - off)."""
    paths = {"Standard": settings.PEOPLE_STATS_PATH, "Chess960": settings.PEOPLE960_STATS_PATH}
    return paths[variant]


def get_people_stats(variant: str = "Standard") -> PeopleStatsFile | None:
    """
    The aggregate of a variant (people_stats_path); None when its setting is empty or the file cannot be opened
    (logged). One ReopeningFile serves both files: it keeps an opened file per path.
    """
    return _files.get(people_stats_path(variant))


def reset_people_stats() -> None:
    """Closes the opened aggregates (tests and a changed setting)."""
    _files.reset()
