"""
The Lichess dump reader of the import scripts (scripts/build_time_use.batches, also used by
scripts/measure_people_stats.py): a dropped connection is resumed from the byte where it broke with an HTTP Range
request, so an hours-long pass (task 54.7 streams 160 monthly dumps) does not die on one network error, and the PGN it
yields is the same as from an unbroken read. A server that ignores Range stops the run instead of counting the head
twice; a connection that keeps failing ends it after RESUME_TRIES reconnects.
"""

from __future__ import annotations

import random
from compression import zstd

import pytest

from scripts import build_time_use
from scripts.build_time_use import GAME_START, RESUME_TRIES, batches

URL = "https://example.test/dump.pgn.zst"


def _pgn(games: int) -> bytes:
    """A PGN text of `games` games; a seeded random comment in each keeps the compressed dump several MiB long, so the
    reader needs many 1 MiB reads and a cut can fall between them."""
    rng = random.Random(54_7)
    return b"".join(GAME_START + f' "Game {i}"]\n[Result "1-0"]\n\n{{{rng.randbytes(32_000).hex()}}} 1. e4 e5 1-0\n\n'.encode()
                    for i in range(games))


def _dump(text: bytes) -> bytes:
    """Two zstd frames, as Lichess dumps are multi-frame."""
    half = len(text) // 2
    return zstd.compress(text[:half]) + zstd.compress(text[half:])


class _Response:
    """One HTTP answer: `body` from the requested offset, cut with ConnectionAbortedError after `cut_after` bytes."""

    def __init__(self, body: bytes, status: int, cut_after: int | None) -> None:
        self.body, self.status, self.cut_after, self.sent = body, status, cut_after, 0

    def __enter__(self) -> _Response:
        return self

    def __exit__(self, *exc: object) -> None:
        return None

    def read(self, size: int) -> bytes:
        if self.cut_after is not None and self.sent >= self.cut_after:
            raise ConnectionAbortedError(10053, "An established connection was aborted")
        end = len(self.body) if self.cut_after is None else min(len(self.body), self.cut_after)
        chunk = self.body[self.sent:min(end, self.sent + size)]
        self.sent += len(chunk)
        return chunk


class _Server:
    """Serves `data`; the n-th request is cut after cuts[n] bytes (None: whole answer). Records each Range header."""

    def __init__(self, data: bytes, cuts: list[int | None], honour_range: bool = True) -> None:
        self.data, self.cuts, self.honour_range = data, cuts, honour_range
        self.ranges: list[str | None] = []

    def __call__(self, request: object) -> _Response:
        header = request.get_header("Range")  # type: ignore[attr-defined]
        self.ranges.append(header)
        cut = self.cuts[len(self.ranges) - 1] if len(self.ranges) <= len(self.cuts) else None
        if header and self.honour_range:
            start = int(header.removeprefix("bytes=").removesuffix("-"))
            return _Response(self.data[start:], 206, cut)
        return _Response(self.data, 200, cut)


def _read(server: _Server, games: int = 10**9) -> tuple[bytes, list[float]]:
    waits: list[float] = []
    text = b"".join(batches(URL, games, opener=server, sleep=waits.append))
    return text, waits


def test_a_dropped_connection_resumes_from_the_byte_where_it_broke() -> None:
    text = _pgn(120)
    data = _dump(text)
    first_cut = (1 << 20) + 12345                      # mid-way through the second read
    server = _Server(data, [first_cut, None])
    got, waits = _read(server)
    assert got == text
    assert server.ranges == [None, f"bytes={first_cut}-"]  # every byte received before the drop was used once
    assert waits == [build_time_use.RESUME_WAIT_S]


def test_several_drops_in_one_read_still_give_the_same_text() -> None:
    text = _pgn(120)
    data = _dump(text)
    server = _Server(data, [1 << 20, 1 << 20, 0, 1 << 20, None])
    got, _ = _read(server)
    assert got == text
    assert len(server.ranges) == 5


def test_a_server_that_ignores_range_stops_the_run() -> None:
    data = _dump(_pgn(120))
    server = _Server(data, [(1 << 20) + 1, None], honour_range=False)
    with pytest.raises(RuntimeError, match="ignored Range"):
        _read(server)


def test_a_connection_that_keeps_failing_ends_the_run_after_the_retries() -> None:
    data = _dump(_pgn(120))
    server = _Server(data, [(1 << 20) + 1] + [0] * (RESUME_TRIES + 1))
    with pytest.raises(ConnectionAbortedError):
        _read(server)
    assert len(server.ranges) == 1 + RESUME_TRIES       # the first request, then RESUME_TRIES reconnects in vain


def test_the_game_limit_stops_reading_without_a_reconnect() -> None:
    text = _pgn(400)
    server = _Server(_dump(text), [None])
    got, waits = _read(server, games=5)
    assert 0 < len(got) < len(text) and waits == []
    assert len(server.ranges) == 1
