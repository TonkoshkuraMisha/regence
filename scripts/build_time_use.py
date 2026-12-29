"""
Builds src/services/bots/time_use.json: how people spend their clock, move by move, in the time controls of Lichess's
quick pairing - counted from the Lichess open database (database.lichess.org, CC0 1.0): the head of one monthly dump of
rated standard games, read as a stream (task 39.134; a dropped connection is resumed with an HTTP Range request
from the byte where it broke, so the hours-long passes of tasks 54.6 and 54.7 survive a network error). The bot thinking model (src/services/bots/think_time.py) samples
from it.

What it counts. Every move a player makes with their clock running (their second move on: Lichess starts a side's
clock only after its first move) is one sample:
- the share phi of the clock the mover had that the move took: phi = spent / remaining, where spent = remaining +
  increment - the clock after the move ([%clk] is the clock after the increment is added, in whole seconds - a clock
  reads as the middle of its second, and a spent time is spread uniformly over the second it was cut to, so quick moves
  are not all 0 or 1 s);
- the state it was made in: the time control (POOLS), the mover's rating band (BAND_EDGES), the number of the mover's
  move (MOVE_EDGES) and the clock left as a share of the base time (CLOCK_EDGES).
A game lost on time ("Time forfeit") is a flag in the state the loser was in when its clock ran out. A loser with more
than LEFT_SHARE of the base time on its clock did not run out thinking but left the game: such a game counts for
neither side. Games that were abandoned or ended for a rules infraction are not counted, nor any game of a BOT account
(an engine playing through Lichess's bot API, titled BOT): an engine's clock is not a person's.

Output, per pool:
- cells: per state with at least MIN_MOVES samples - [moves, flags, phi at QUANTILES];
- clock: per clock share (CLOCK_EDGES), every rating and move together - [moves, flags]: the chance to run out;
- bands: per rating band - [side-games, side-games lost on time, the clock left at the end of the games not lost on
  time as a share of the base, the mean number of own moves];
- lengths: per rating band, how many side-games had 0, 1, 2, ... own moves (MAX_LENGTH and more in the last): the
  model's tests play games of the people's lengths.
It also prints a summary (the shares lost on time per band, the mean seconds per move) for docs/RESEARCH.md.

Run: uv run python scripts/build_time_use.py [--month 2026-11] [--games 2500000] [--workers 8] [--counts FILE]
(--counts keeps the raw counts in a pickle; --from-counts FILE builds the JSON from it without reading the dump again).
"""

from __future__ import annotations

import argparse
import bisect
import contextlib
import http.client
import json
import math
import multiprocessing
import pickle
import random
import re
import sys
import time
import urllib.error
import urllib.request
from collections import deque
from collections.abc import Callable, Iterator
from compression import zstd
from pathlib import Path
from typing import Any

DUMP_URL = "https://database.lichess.org/standard/lichess_db_standard_rated_{month}.pgn.zst"
OUT = Path(__file__).resolve().parents[1] / "src" / "services" / "bots" / "time_use.json"
# The time controls of Lichess's quick pairing ("base+increment", seconds): each gets its own tables, since a share of
# the clock means different seconds in each (5% is 3 s in 1+0 and 90 s in 30+0).
POOLS = ("60+0", "120+1", "180+0", "180+2", "300+0", "300+3", "600+0", "600+5", "900+10", "1800+0", "1800+20")
# Rating bands of the mover (Lichess ratings): below 1200, 1200-1499, ..., 2400 and above.
BAND_EDGES = (1200, 1500, 1800, 2100, 2400)
# The number of the mover's own move: [2, 4), [4, 7), ..., 81 and later (the first move is not timed).
MOVE_EDGES = (2, 4, 7, 11, 16, 21, 26, 31, 41, 51, 61, 81)
# The clock left before the move, a share of the base time: below 1%, 1-2.5%, ..., 90-100%, 100% and more (increments).
CLOCK_EDGES = (0.01, 0.025, 0.05, 0.1, 0.2, 0.35, 0.5, 0.7, 0.9, 1.0)
# The quantiles of phi kept per state: dense at the ends, where the quick replies and the long thinks are.
QUANTILES = (0.02, 0.1, 0.25, 0.5, 0.75, 0.9, 0.97, 0.995)
# A state with fewer samples is not written: the model takes its neighbour (think_time.py).
MIN_MOVES = 100
# A loser on time with more than this share of the base left had left the game, not run out thinking.
LEFT_SHARE = 0.2
# The phi histogram: PHI_BINS log-spaced bins from 10^PHI_LOG_MIN to 1.
PHI_BINS = 160
PHI_LOG_MIN = -4.0
# A batch handed to a worker, bytes of PGN text, and how many batches may wait for a worker at once.
BATCH_BYTES = 8 << 20
QUEUE_PER_WORKER = 2
# The longest game length counted on its own, own moves; longer ones count in this last place.
MAX_LENGTH = 150
# A dump is read for hours (a 960 pass streams 160 months): a dropped connection is reopened from the byte where it
# broke (an HTTP Range request). RESUME_TRIES reconnects in a row that bring no new byte end the run; the wait before
# the n-th of them is n * RESUME_WAIT_S seconds, so a busy server is not hammered.
RESUME_TRIES = 8
RESUME_WAIT_S = 30.0
# The shortest spent time a move is counted with, s: a premove still takes a moment.
MIN_SPENT_S = 0.05
GAME_START = b"\n\n[Event "
HEADER = re.compile(rb'\[(WhiteElo|BlackElo|TimeControl|Termination|WhiteTitle|BlackTitle) "([^"]*)"\]')
# The title of a Lichess account that is an engine playing through the bot API: its games are not people's.
BOT_TITLE = b"BOT"
CLOCK = re.compile(rb"\[%clk (\d+):(\d\d):(\d\d)\]")
COUNTED_ENDS = {b"Normal", b"Time forfeit"}
POOL_INDEX = {pool.encode(): i for i, pool in enumerate(POOLS)}


def _band(rating: int) -> int:
    return bisect.bisect_right(BAND_EDGES, rating)


def _move_index(move: int) -> int:
    return bisect.bisect_right(MOVE_EDGES, move) - 1


def _clock_index(share: float) -> int:
    return bisect.bisect_right(CLOCK_EDGES, share)


def _phi_bin(phi: float) -> int:
    position = (math.log10(phi) - PHI_LOG_MIN) / -PHI_LOG_MIN * PHI_BINS
    return min(PHI_BINS - 1, max(0, int(position)))


def _phi_of_bin(position: float) -> float:
    return 10 ** (PHI_LOG_MIN + position / PHI_BINS * -PHI_LOG_MIN)


class Totals:
    """The counts of one batch or of all of them: merged in the main process."""

    def __init__(self) -> None:
        self.cells: dict[tuple[int, int, int, int], list[int]] = {}   # key -> histogram + [flags]
        self.bands: dict[tuple[int, int], list[float]] = {}            # key -> [sides, lost, end share sum, ends, moves]
        self.spent: dict[tuple[int, int, int], list[float]] = {}       # (pool, band, move) -> [seconds, moves]
        self.flag_shares: dict[int, list[int]] = {}                    # pool -> loser's clock share histogram
        self.lengths: dict[tuple[int, int], list[int]] = {}            # (pool, band) -> own moves histogram
        self.games = 0
        self.left = 0
        self.bots = 0                                                  # games of a BOT account, not counted

    def cell(self, key: tuple[int, int, int, int]) -> list[int]:
        found = self.cells.get(key)
        if found is None:
            found = self.cells[key] = [0] * (PHI_BINS + 1)
        return found

    def band(self, key: tuple[int, int]) -> list[float]:
        found = self.bands.get(key)
        if found is None:
            found = self.bands[key] = [0.0] * 5
        return found

    def merge(self, other: Totals) -> None:
        for key, counts in other.cells.items():
            mine = self.cell(key)
            for i, value in enumerate(counts):
                mine[i] += value
        for key, values in other.bands.items():
            mine_b = self.band(key)
            for i, value in enumerate(values):
                mine_b[i] += value
        for key, (seconds, moves) in other.spent.items():
            mine_s = self.spent.setdefault(key, [0.0, 0.0])
            mine_s[0] += seconds
            mine_s[1] += moves
        for pool, counts in other.flag_shares.items():
            mine_f = self.flag_shares.setdefault(pool, [0] * (len(CLOCK_EDGES) + 1))
            for i, value in enumerate(counts):
                mine_f[i] += value
        for key, counts in other.lengths.items():
            mine_l = self.lengths.setdefault(key, [0] * (MAX_LENGTH + 1))
            for i, value in enumerate(counts):
                mine_l[i] += value
        self.games += other.games
        self.left += other.left
        self.bots += other.bots


def count_batch(blob: bytes) -> Totals:
    """Counts the games of one batch of PGN text (a worker's job)."""
    totals = Totals()
    jitter = random.Random(len(blob)).random
    for game in blob.split(GAME_START):
        headers = dict(HEADER.findall(game))
        pool = POOL_INDEX.get(headers.get(b"TimeControl", b""))
        ending = headers.get(b"Termination")
        if pool is None or ending not in COUNTED_ENDS:
            continue
        if BOT_TITLE in (headers.get(b"WhiteTitle"), headers.get(b"BlackTitle")):
            totals.bots += 1
            continue
        try:
            ratings = (int(headers[b"WhiteElo"]), int(headers[b"BlackElo"]))
        except (KeyError, ValueError):
            continue
        clocks = [int(h) * 3600 + int(m) * 60 + int(s) for h, m, s in CLOCK.findall(game)]
        if len(clocks) < 2:
            continue
        base, increment = (int(part) for part in POOLS[pool].split("+"))
        loser = -1
        if ending == b"Time forfeit":
            loser = len(clocks) % 2                   # the side to move ran out
            own = clocks[loser::2]
            left = (own[-1] + 0.5) if own else base
            if left > LEFT_SHARE * base:
                totals.left += 1
                continue
            shares = totals.flag_shares.setdefault(pool, [0] * (len(CLOCK_EDGES) + 1))
            shares[_clock_index(left / base)] += 1
            totals.cell((pool, _band(ratings[loser]), _move_index(min(len(own) + 1, MOVE_EDGES[-1])),
                         _clock_index(left / base)))[PHI_BINS] += 1
        totals.games += 1
        for side in (0, 1):
            own = clocks[side::2]
            band = _band(ratings[side])
            summary = totals.band((pool, band))
            summary[0] += 1
            summary[4] += len(own)
            totals.lengths.setdefault((pool, band), [0] * (MAX_LENGTH + 1))[min(len(own), MAX_LENGTH)] += 1
            if side == loser:
                summary[1] += 1
            else:
                summary[2] += own[-1] / base
                summary[3] += 1
            for k in range(1, len(own)):
                remaining = own[k - 1] + 0.5
                spent = own[k - 1] + increment - own[k] + jitter() - 0.5
                spent = min(remaining, max(MIN_SPENT_S, spent))
                move = min(k + 1, MOVE_EDGES[-1])
                key = (pool, band, _move_index(move), _clock_index(remaining / base))
                totals.cell(key)[_phi_bin(spent / remaining)] += 1
                curve = totals.spent.setdefault((pool, band, _move_index(move)), [0.0, 0.0])
                curve[0] += spent
                curve[1] += 1
    return totals


def _dump_bytes(url: str, opener: Callable[..., Any], sleep: Callable[[float], None]) -> Iterator[bytes]:
    """The dump file's raw bytes in order. A dropped connection (a network error, a cut-off body, a 5xx or 429 answer)
    is reopened with a Range request from the next byte, so the reader sees one unbroken stream; a server that answers
    a Range request with the whole file again (status 200) stops the run, since the head would be counted twice."""
    offset = 0
    failures = 0
    while True:
        headers = {"User-Agent": "chess-time-research/0.1"}
        if offset:
            headers["Range"] = f"bytes={offset}-"
        try:
            with opener(urllib.request.Request(url, headers=headers)) as response:
                if offset and response.status != 206:
                    raise RuntimeError(f"{url}: the server ignored Range at byte {offset} (status {response.status})")
                while chunk := response.read(1 << 20):
                    offset += len(chunk)
                    failures = 0
                    yield chunk
                return
        except urllib.error.HTTPError as exc:
            if exc.code < 500 and exc.code != 429:
                raise
            error: Exception = exc
        except (OSError, http.client.HTTPException) as exc:
            error = exc
        failures += 1
        if failures > RESUME_TRIES:
            raise error
        print(f"\n{url}: {error!r} at byte {offset}; reconnect {failures} of {RESUME_TRIES}", file=sys.stderr)
        sleep(RESUME_WAIT_S * failures)


def batches(url: str, games: int, *, opener: Callable[..., Any] = urllib.request.urlopen,
            sleep: Callable[[float], None] = time.sleep) -> Iterator[bytes]:
    """The dump's PGN text in batches cut at game starts, up to `games` games (a multi-frame zstd stream). The bytes come
    from `_dump_bytes`, which survives a dropped connection; `opener` and `sleep` are swapped in tests."""
    decoder = zstd.ZstdDecompressor()
    buffer = b""
    seen = 0
    with contextlib.closing(_dump_bytes(url, opener, sleep)) as stream:
        for raw in stream:
            chunk = raw
            while chunk:
                buffer += decoder.decompress(chunk)
                if decoder.eof:
                    chunk, decoder = decoder.unused_data, zstd.ZstdDecompressor()
                else:
                    chunk = b""
            if len(buffer) >= BATCH_BYTES:
                cut = buffer.rfind(GAME_START)
                if cut > 0:
                    blob, buffer = buffer[:cut], buffer[cut:]
                    seen += blob.count(GAME_START) + 1
                    yield blob
            if seen >= games:
                break
    if buffer and seen < games:
        yield buffer


def _quantile(histogram: list[int], total: int, q: float) -> float:
    target = q * total
    running = 0
    for i, count in enumerate(histogram):
        if count and running + count >= target:
            return _phi_of_bin(i + (target - running) / count)
        running += count
    return 1.0


def _significant(value: float) -> float:
    return float(f"{value:.4g}")


def build(totals: Totals, source: str) -> dict[str, object]:
    """The JSON document of the counts."""
    pools: dict[str, object] = {}
    for p, name in enumerate(POOLS):
        cells: dict[str, list[float]] = {}
        for (pool, band, move, clock), counts in sorted(totals.cells.items()):
            moves = sum(counts[:PHI_BINS])
            if pool != p or moves < MIN_MOVES:
                continue
            quantiles = [_significant(_quantile(counts[:PHI_BINS], moves, q)) for q in QUANTILES]
            cells[f"{band},{move},{clock}"] = [moves, counts[PHI_BINS], *quantiles]
        bands = []
        for band in range(len(BAND_EDGES) + 1):
            sides, lost, end_sum, ends, own_moves = totals.bands.get((p, band), [0.0] * 5)
            bands.append([int(sides), int(lost), _significant(end_sum / ends) if ends else 0.0,
                          _significant(own_moves / sides) if sides else 0.0])
        clock = [[0, 0] for _ in range(len(CLOCK_EDGES) + 1)]
        for (pool, _band_index, _move, share), counts in totals.cells.items():
            if pool == p:
                clock[share][0] += sum(counts[:PHI_BINS])
                clock[share][1] += counts[PHI_BINS]
        lengths = []
        for band in range(len(BAND_EDGES) + 1):
            counts = list(totals.lengths.get((p, band), [0]))
            while counts and not counts[-1]:
                counts.pop()
            lengths.append(counts)
        pools[name] = {"cells": cells, "clock": clock, "bands": bands, "lengths": lengths}
    return {
        "source": source,
        "license": "CC0 1.0 (Lichess open database)",
        "games": totals.games,
        "left_games": totals.left,
        "bot_games": totals.bots,
        "band_edges": list(BAND_EDGES),
        "move_edges": list(MOVE_EDGES),
        "clock_edges": list(CLOCK_EDGES),
        "quantiles": list(QUANTILES),
        "pools": pools,
    }


def report(totals: Totals) -> None:
    """The summary for docs/RESEARCH.md: shares lost on time and mean seconds per move."""
    for p, name in enumerate(POOLS):
        rows = []
        for band in range(len(BAND_EDGES) + 1):
            sides, lost, end_sum, ends, own_moves = totals.bands.get((p, band), [0.0] * 5)
            if sides:
                rows.append(f"b{band}: n={int(sides)} lost={lost / sides:.2%} end={end_sum / max(ends, 1):.2f} "
                            f"moves={own_moves / sides:.1f}")
        print(f"{name}: " + " | ".join(rows))
        shares = totals.flag_shares.get(p)
        if shares:
            print(f"  loser's clock share at the flag by CLOCK_EDGES: {shares}")
        for band in (2, 4):
            curve = []
            for move in range(len(MOVE_EDGES)):
                seconds, moves = totals.spent.get((p, band, move), [0.0, 0.0])
                curve.append(f"{seconds / moves:.1f}" if moves else "-")
            print(f"  b{band} mean s per move by MOVE_EDGES: {' '.join(curve)}")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--month", default="2026-11")
    parser.add_argument("--games", type=int, default=2_500_000)
    parser.add_argument("--workers", type=int, default=8)
    parser.add_argument("--out", type=Path, default=OUT)
    parser.add_argument("--counts", type=Path, help="keep the raw counts in this pickle")
    parser.add_argument("--from-counts", type=Path, help="build from a pickle of raw counts, not the dump")
    args = parser.parse_args()
    source = f"lichess_db_standard_rated_{args.month}.pgn.zst, the first {args.games} games of the dump"
    if args.from_counts:
        totals = pickle.loads(args.from_counts.read_bytes())
        args.out.write_text(json.dumps(build(totals, source), separators=(",", ":")) + "\n", encoding="utf-8")
        report(totals)
        return
    url = DUMP_URL.format(month=args.month)
    started = time.monotonic()
    totals = Totals()
    with multiprocessing.Pool(args.workers) as pool:
        pending: deque[multiprocessing.pool.AsyncResult[Totals]] = deque()
        for blob in batches(url, args.games):
            pending.append(pool.apply_async(count_batch, (blob,)))
            while len(pending) >= QUEUE_PER_WORKER * args.workers:
                totals.merge(pending.popleft().get())
                print(f"\r{totals.games} games, {time.monotonic() - started:.0f} s", end="", file=sys.stderr)
        while pending:
            totals.merge(pending.popleft().get())
    print(f"\n{totals.games} games counted, {totals.left} left, {totals.bots} of BOT accounts skipped, "
          f"{time.monotonic() - started:.0f} s", file=sys.stderr)
    if args.counts:
        args.counts.write_bytes(pickle.dumps(totals))
    args.out.write_text(json.dumps(build(totals, source), separators=(",", ":")) + "\n", encoding="utf-8")
    report(totals)


if __name__ == "__main__":
    main()
