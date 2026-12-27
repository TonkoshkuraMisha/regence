# --- FILE: scripts/build_eval_store.py ---
"""
Building the open evaluation base (task 54.3) from the open lichess evaluation dump as downloaded from
https://database.lichess.org/#evals (lichess_db_eval.jsonl.zst, CC0 - ATTRIBUTION.md, "Data") into the file
src/services/eval_store.py reads (the setting EVAL_STORE_PATH names it).

Each line of the dump is a position (FEN without move counters) with one or more searches; the deepest search is kept,
and of it the first line: White's evaluation (centipawns or mate) and the best move. Positions searched less deeply
than the mentor's own search (move_check.ENGINE_DEPTH) are skipped - they would never be served. A line that does not
parse, or whose best move is not legal in its position, is counted and skipped.

Two passes, so memory stays small whatever the dump's size: the records go to BUCKETS temporary files by the top bits
of their key; then each bucket is sorted, the deepest of equal keys kept, and the buckets are appended in order - the
output is sorted by key, which the lookup's search needs. Temporary space: the output's size again (each bucket is
deleted once it is written). The output is written as "<output>.partial" and renamed over the output at the end, so a
rebuild beside a running site never touches the file the processes have mapped; they open the new one within
eval_store.EVAL_STORE_RECHECK_S. A build that keeps fewer than min_kept records (a dump whose format changed would keep
none) is not renamed over the output: the working base stays (the monthly refresh, task 54.8).
The whole dump (419 million positions) takes hours of one core; run it off the live site's hours or with nice:

    nice -n 19 python -m scripts.build_eval_store lichess_db_eval.jsonl.zst evals.bin [--limit N] [--tmp DIR]
"""

import argparse
import json
import os
import pathlib
import struct
import sys
import tempfile
import time
from collections.abc import Iterator

import chess

from src.services.eval_store import CP_LIMIT, HEADER, MAGIC, RECORD, pack_record, position_key
from src.services.move_check import ENGINE_DEPTH

BUCKET_BITS = 8  # 256 temporary files: each holds ~1/256 of the records, sorted in memory on the second pass
BUCKETS = 1 << BUCKET_BITS
FLUSH_BYTES = 1 << 16  # a bucket's buffer is written out once it holds this many bytes
REPORT_EVERY = 1_000_000  # progress is printed every this many lines read


def read_lines(path: pathlib.Path) -> Iterator[str]:
    """The dump's lines, decompressed by the suffix (".zst" as downloaded, anything else plain)."""
    if path.suffix == ".zst":
        from compression import zstd

        with zstd.open(path, "rt", encoding="utf-8") as source:
            yield from source
    else:
        with path.open(encoding="utf-8") as source:
            yield from source


def record_of(line: str, min_depth: int) -> bytes | None:
    """The packed record of one dump line, or None (too shallow, unreadable, or an illegal best move)."""
    try:
        entry = json.loads(line)
        best = max(entry["evals"], key=lambda search: search["depth"])
        if best["depth"] < min_depth:
            return None
        board = chess.Board(entry["fen"])
        line_ = best["pvs"][0]
        move = board.parse_uci(line_["line"].split()[0])  # also reads castling written as king-takes-rook
        # Inside the try too (cold audit 27.12, task 39.198): a line with neither cp nor mate, or a mate that is not a
        # number, is counted and skipped like any unreadable line instead of ending a build of hours.
        mate = None if line_.get("mate") is None else int(line_["mate"])
        cp = (CP_LIMIT if mate > 0 else -CP_LIMIT) if mate is not None else int(line_["cp"])
        depth = int(best["depth"])
    except (ValueError, KeyError, IndexError, TypeError, AttributeError, OverflowError):  # Infinity parses as JSON
        return None
    return pack_record(position_key(board), cp, mate, depth, move)


class TooFewRecords(ValueError):
    """The build kept fewer records than its floor: the output was left as it was."""


def build(dump: pathlib.Path, output: pathlib.Path, *, tmp: pathlib.Path, limit: int | None = None,
          min_depth: int = ENGINE_DEPTH, min_kept: int = 0) -> dict[str, int]:
    """
    Builds the file; returns the counts (lines read, records kept, skipped lines, duplicate keys dropped). Raises
    TooFewRecords, leaving the output untouched, when fewer than min_kept records were kept.
    """
    counts = {"read": 0, "kept": 0, "skipped": 0, "duplicates": 0}
    started = time.monotonic()
    with tempfile.TemporaryDirectory(dir=tmp) as work:
        paths = [pathlib.Path(work) / f"{index:03d}.bin" for index in range(BUCKETS)]
        buffers = [bytearray() for _ in range(BUCKETS)]
        for line in read_lines(dump):
            if limit is not None and counts["read"] >= limit:
                break
            counts["read"] += 1
            if counts["read"] % REPORT_EVERY == 0:
                print(f"read {counts['read']}, {time.monotonic() - started:.0f}s", flush=True)
            record = record_of(line, min_depth)
            if record is None:
                counts["skipped"] += 1
                continue
            bucket = struct.unpack_from("<Q", record)[0] >> (64 - BUCKET_BITS)
            buffers[bucket] += record
            if len(buffers[bucket]) >= FLUSH_BYTES:
                with paths[bucket].open("ab") as target:
                    target.write(buffers[bucket])
                buffers[bucket].clear()
        # Written beside the output and renamed over it at the end: the api processes may have the old file mapped, and
        # truncating it under them would crash a lookup (SIGBUS) or serve wrong records.
        partial = output.with_name(output.name + ".partial")
        with partial.open("wb") as target:
            target.write(HEADER.pack(MAGIC, 0))
            for path, buffer in zip(paths, buffers, strict=True):
                data = (path.read_bytes() if path.exists() else b"") + bytes(buffer)
                path.unlink(missing_ok=True)  # the temporary space shrinks as the output grows
                records = sorted(RECORD.iter_unpack(data), key=lambda r: (r[0], -r[3]))  # by key, deepest first
                last = None
                for record in records:
                    if record[0] == last:
                        counts["duplicates"] += 1
                        continue
                    last = record[0]
                    target.write(RECORD.pack(*record))
                    counts["kept"] += 1
            target.seek(0)
            target.write(HEADER.pack(MAGIC, counts["kept"]))
            target.flush()
            os.fsync(target.fileno())
        if counts["kept"] < min_kept:
            partial.unlink(missing_ok=True)
            raise TooFewRecords(f"kept {counts['kept']} records, fewer than {min_kept}")
        os.replace(partial, output)
    return counts


def main() -> None:
    """Parses the arguments and builds the file."""
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("dump", type=pathlib.Path, help="lichess_db_eval.jsonl.zst (or a plain .jsonl)")
    parser.add_argument("output", type=pathlib.Path, help="the file to write (EVAL_STORE_PATH)")
    parser.add_argument("--limit", type=int, default=None, help="read at most N lines (a trial)")
    parser.add_argument("--tmp", type=pathlib.Path, default=None, help="the directory for the temporary buckets")
    args = parser.parse_args()
    if args.limit is not None and args.limit < 1:
        parser.error("--limit must be at least 1")
    started = time.monotonic()
    counts = build(args.dump, args.output, tmp=args.tmp or args.output.parent, limit=args.limit)
    print(", ".join(f"{key} {value}" for key, value in counts.items()) + f" in {time.monotonic() - started:.0f}s")
    sys.exit(0)


if __name__ == "__main__":
    main()
