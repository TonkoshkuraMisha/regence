"""
Measures the "what people play" aggregate on the head of one monthly Lichess dump (task 54.6, stage 1; --variant
chess960 - the Chess960 dump, task 54.7): reads the dump of rated games as a stream (database.lichess.org, CC0 1.0; the
reader is build_time_use.batches), counts each game with src/services/people_stats.py in worker processes, and prints
the speed and the aggregate's size at several game counts (--checkpoints), so the growth for a whole month and for all
months can be estimated, and how many start positions were seen (one for standard chess, up to 960). Nothing is written
to the database; with --out the report is saved as JSON for docs/RESEARCH.md.

Run: uv run python -m scripts.measure_people_stats [--variant standard|chess960] [--month 2026-11] [--games 1000000]
     [--workers 6] [--checkpoints 100000,250000,500000,1000000] [--sample 16] [--out report.json]
(--sample keeps 1 position in N, by its key, and scales the totals: 1 million games unsampled need several GB.)
With --build FILE it counts every position instead (no sample, no size report) in bounded memory: the counts go to a
sorted run in --scratch every --run-cells cells, and at the end the runs are merged into FILE, dropping the moves seen
in fewer than --min-games games (src/services/people_stats_store.py). The run files take ≈24 bytes per cell.
--build also takes a range of months, --month 2018-01..2026-11 (task 54.7: the whole Chess960 database): the months are
read one after another into the same runs and merged once, so a rare move is dropped only after every month is summed;
--games then bounds each month.
Low priority on a shared machine: the caller lowers it (nice, or a JOB_CPU_SHARES container); never at deploy time.
"""

from __future__ import annotations

import argparse
import json
import multiprocessing
import re
import sys
import time
from collections import deque
from pathlib import Path

from scripts.build_time_use import DUMP_URL, GAME_START, QUEUE_PER_WORKER, batches
from src.services import people_stats, people_stats_store

# The dumps by variant: the command-line name -> (the dump URL for a month, the Variant header people_stats expects).
DUMPS = {
    "standard": (DUMP_URL, "Standard"),
    "chess960": ("https://database.lichess.org/chess960/lichess_db_chess960_rated_{month}.pgn.zst", "Chess960"),
}
# The PGN headers the rules read; the movetext follows the blank line after the headers.
_HEADER = re.compile(r'\[(\w+) "([^"]*)"\]')


def count_batch(blob: bytes, sample: int = 1, variant: str = "Standard") -> tuple[dict[int, int], dict[int, int], int,
                                                                                int]:
    """
    Counts one batch of PGN text of `variant` (a worker's job), keeping 1 position in `sample` (people_stats): (counts,
    plies, games counted, games skipped).
    """
    counts: dict[int, int] = {}
    plies: dict[int, int] = {}
    counted = skipped = 0
    for game in blob.split(GAME_START):
        if not game.strip():
            continue                     # the empty piece before a batch that starts at a game's first header
        text = game.decode("utf-8", "replace")
        head, _, movetext = text.partition("\n\n")
        headers = dict(_HEADER.findall(head))
        cell = people_stats.game_cell(headers, variant)
        board = people_stats.start_board(headers, variant)
        if cell is None or board is None or not movetext.strip():
            skipped += 1
            continue
        if people_stats.count_game(people_stats.movetext_sans(movetext), cell, counts, plies, sample, board):
            counted += 1
        else:
            skipped += 1                 # its first move does not parse: nothing was counted
    return counts, plies, counted, skipped


def months(spec: str) -> list[str]:
    """The months a --month value names: one month (2026-11) or an inclusive range (2018-01..2026-11), in order."""
    first, _, last = spec.partition("..")
    if not last:
        return [first]
    year, month = (int(part) for part in first.split("-"))
    end = tuple(int(part) for part in last.split("-"))
    if (year, month) > end:
        raise ValueError(f"empty month range {spec}")
    named = []
    while (year, month) <= end:
        named.append(f"{year:04d}-{month:02d}")
        year, month = (year + 1, 1) if month == 12 else (year, month + 1)
    return named


def build(args: argparse.Namespace, url: str, variant: str) -> None:
    """
    The exact count of the head of a dump, or of every dump of a month range, into a merged file (--build): runs
    flushed by size, merged once at the end.
    """
    scratch: Path = args.scratch or args.build.parent
    scratch.mkdir(parents=True, exist_ok=True)
    counts: dict[int, int] = {}
    runs: list[Path] = []
    counted = skipped = 0
    started = time.monotonic()

    def flush() -> None:
        if counts:
            runs.append(scratch / f"run-{len(runs):05d}.run")
            people_stats_store.write_run(counts, runs[-1])
            counts.clear()

    def absorb(result: tuple[dict[int, int], dict[int, int], int, int]) -> None:
        nonlocal counted, skipped
        people_stats.merge(counts, result[0])
        counted += result[2]
        skipped += result[3]
        if len(counts) >= args.run_cells:
            flush()
            print(f"{counted} games, {len(runs)} runs, {time.monotonic() - started:.0f} s", file=sys.stderr)

    with multiprocessing.Pool(args.workers) as pool:
        pending: deque[multiprocessing.pool.AsyncResult[tuple[dict[int, int], dict[int, int], int, int]]] = deque()
        for month in months(args.month):
            for blob in batches(url.format(month=month), args.games):
                pending.append(pool.apply_async(count_batch, (blob, 1, variant)))
                while len(pending) >= QUEUE_PER_WORKER * args.workers:
                    absorb(pending.popleft().get())
            print(f"{month} read: {counted} games so far, {time.monotonic() - started:.0f} s", file=sys.stderr)
        while pending:
            absorb(pending.popleft().get())
    flush()
    counting_s = time.monotonic() - started
    run_bytes = sum(path.stat().st_size for path in runs)
    stats = people_stats_store.merge_runs(runs, args.build, args.min_games, scratch)
    for path in runs:
        path.unlink()
    report = {"variant": args.variant, "month": args.month, "games": counted, "skipped": skipped,
              "counting_seconds": round(counting_s), "merge_seconds": round(time.monotonic() - started - counting_s),
              "runs": len(runs), "run_bytes": run_bytes, "min_games": args.min_games, "positions": stats.positions,
              "edges": stats.edges, "cells": stats.cells, "bytes": stats.bytes}
    print(json.dumps(report, indent=1))


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--variant", choices=sorted(DUMPS), default="standard")
    parser.add_argument("--month", default="2026-11", help="a month, or with --build a range: 2018-01..2026-11")
    parser.add_argument("--games", type=int, default=1_000_000)
    parser.add_argument("--workers", type=int, default=6)
    parser.add_argument("--checkpoints", default="100000,250000,500000,1000000")
    parser.add_argument("--sample", type=int, default=16, help="keep 1 position in N (memory); totals are scaled")
    parser.add_argument("--out", type=Path)
    parser.add_argument("--build", type=Path, help="count exactly into this merged file (no sample)")
    parser.add_argument("--min-games", type=int, default=5, help="--build: drop moves seen in fewer games")
    parser.add_argument("--run-cells", type=int, default=4_000_000, help="--build: cells per run (≈100 B each in RAM)")
    parser.add_argument("--scratch", type=Path, help="--build: where the runs go (default: next to the file)")
    args = parser.parse_args()
    url, variant = DUMPS[args.variant]
    if args.build:
        build(args, url, variant)
        return
    checkpoints = sorted(int(n) for n in args.checkpoints.split(","))
    counts: dict[int, int] = {}
    plies: dict[int, int] = {}
    counted = skipped = 0
    started = time.monotonic()
    reports: list[dict[str, object]] = []

    def snapshot() -> dict[str, object]:
        elapsed = max(time.monotonic() - started, 1e-9)
        starts = sum(1 for ply in plies.values() if ply == 0) * args.sample
        return {"games": counted, "skipped": skipped, "seconds": round(elapsed),
                "games_per_second": round(counted / elapsed), "start_positions": starts,
                **people_stats.size_report(counts, plies, args.sample)}

    def absorb(result: tuple[dict[int, int], dict[int, int], int, int]) -> None:
        nonlocal counted, skipped
        batch_counts, batch_plies, batch_counted, batch_skipped = result
        people_stats.merge(counts, batch_counts)
        for position, ply in batch_plies.items():
            if ply < plies.get(position, people_stats.MAX_PLY + 1):
                plies[position] = ply
        counted += batch_counted
        skipped += batch_skipped
        while checkpoints and counted >= checkpoints[0]:
            checkpoints.pop(0)
            reports.append(snapshot())
            print(json.dumps({k: v for k, v in reports[-1].items() if k != "kept"}), file=sys.stderr)

    with multiprocessing.Pool(args.workers) as pool:
        pending: deque[multiprocessing.pool.AsyncResult[tuple[dict[int, int], dict[int, int], int, int]]] = deque()
        for blob in batches(url.format(month=args.month), args.games):
            pending.append(pool.apply_async(count_batch, (blob, args.sample, variant)))
            while len(pending) >= QUEUE_PER_WORKER * args.workers:
                absorb(pending.popleft().get())
        while pending:
            absorb(pending.popleft().get())
    if not reports or reports[-1]["games"] != counted:
        reports.append(snapshot())
    text = json.dumps({"variant": args.variant, "month": args.month, "workers": args.workers, "reports": reports},
                      indent=1)
    if args.out:
        args.out.write_text(text + "\n", encoding="utf-8")
    print(text)


if __name__ == "__main__":
    main()
