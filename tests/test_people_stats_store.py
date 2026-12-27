"""The "what people play" aggregate on disk (tasks 54.6 and 54.7, src/services/people_stats_store.py): sorted runs and
their merge give exactly the in-memory count, and rare moves are dropped only after all parts are summed."""

import random

import chess
import chess.polyglot

from src.services import people_stats, people_stats_store
from src.services.people_stats import GameCell

LINES = [["e4", "e5", "Nf3", "Nc6"], ["e4", "c5", "Nf3", "d6"], ["d4", "d5", "c4", "e6"], ["e4", "e5", "Nf3", "Nf6"],
         ["Nf3", "d5", "d4", "Nf6"], ["c4", "e5", "Nc3", "Nf6"], ["e4", "e6", "d4", "d5"]]


def _games(seed: int, count: int) -> list[tuple[list[str], GameCell]]:
    pick = random.Random(seed)
    return [(pick.choice(LINES), GameCell(pick.randrange(4), pick.randrange(4), pick.randrange(3))) for _ in range(count)]


def _count(games: list[tuple[list[str], GameCell]]) -> dict[int, int]:
    counts: dict[int, int] = {}
    for sans, cell in games:
        people_stats.count_game(sans, cell, counts, {})
    return counts


def _pruned(counts: dict[int, int], min_games: int) -> dict[int, tuple[int, int, int]]:
    games_per_edge: dict[int, int] = {}
    for key, value in counts.items():
        games_per_edge[key >> 4] = games_per_edge.get(key >> 4, 0) + sum(people_stats.unpack_results(value))
    return {key: people_stats.unpack_results(value) for key, value in counts.items()
            if games_per_edge[key >> 4] >= min_games}


def test_a_run_holds_its_counts_sorted_and_reads_back_exactly(tmp_path):
    counts = _count(_games(1, 40))
    path = tmp_path / "a.run"
    assert people_stats_store.write_run(counts, path) == len(counts)
    assert path.stat().st_size == len(counts) * people_stats_store.RECORD.size
    records = list(people_stats_store.read_run(path))
    assert [key for key, *_ in records] == sorted(counts)
    assert {key: tuple(rest) for key, *rest in records} == {k: people_stats.unpack_results(v) for k, v in counts.items()}


def test_merged_runs_equal_one_count_of_all_games_and_rare_moves_go_only_after_the_sum(tmp_path):
    parts = [_games(seed, 30) for seed in range(5)]
    parts[1].append((["b3", "e5"], GameCell(0, 0, 0)))            # a line played twice in all: below 12 after the sum
    parts[3].append((["b3", "d5"], GameCell(0, 0, 2)))
    runs = []
    for index, part in enumerate(parts):
        runs.append(tmp_path / f"{index}.run")
        people_stats_store.write_run(_count(part), runs[-1])
    everything = _count([game for part in parts for game in part])
    out = tmp_path / "merged.bin"
    stats = people_stats_store.merge_runs(runs, out, min_games=12)
    merged = {key: tuple(rest) for key, *rest in people_stats_store.read_run(out)}
    assert merged == _pruned(everything, 12)
    assert stats.cells == len(merged) and stats.bytes == len(merged) * people_stats_store.RECORD.size
    assert stats.edges == len({key >> 4 for key in merged}) and stats.positions == len({key >> 19 for key in merged})
    c4 = people_stats.cell_key(chess.polyglot.zobrist_hash(chess.Board()), chess.Move.from_uci("c2c4"), 0, 0) >> 4
    per_part = [sum(1 for sans, _ in part if sans[0] == "c4") for part in parts]
    assert max(per_part) < 12 <= sum(per_part)                    # 1.c4: rare in every part, frequent in all
    assert any(key >> 4 == c4 for key in merged)                  # kept: dropped only after the parts are summed
    assert all(run.exists() for run in runs)                      # the caller's runs are left in place
    assert len(merged) < len(everything)                          # and some moves were dropped after the sum:
    rare = people_stats.cell_key(chess.polyglot.zobrist_hash(chess.Board()), chess.Move.from_uci("b2b3"), 0, 0) >> 4
    assert all(key >> 4 != rare for key in merged)                # 1.b3, played twice in all, is gone


def test_many_runs_are_merged_in_groups_with_the_same_result(tmp_path, monkeypatch):
    monkeypatch.setattr(people_stats_store, "MAX_FAN_IN", 2)
    parts = [_games(seed, 10) for seed in range(7)]
    runs = []
    for index, part in enumerate(parts):
        runs.append(tmp_path / f"{index}.run")
        people_stats_store.write_run(_count(part), runs[-1])
    scratch = tmp_path / "scratch"
    scratch.mkdir()
    out = tmp_path / "merged.bin"
    people_stats_store.merge_runs(runs, out, min_games=1, scratch=scratch)
    everything = _count([game for part in parts for game in part])
    assert {key: tuple(rest) for key, *rest in people_stats_store.read_run(out)} == _pruned(everything, 1)
    assert list(scratch.iterdir()) == []                          # intermediate runs are removed


def test_no_runs_make_an_empty_aggregate(tmp_path):
    stats = people_stats_store.merge_runs([], tmp_path / "empty.bin", min_games=5)
    assert (stats.positions, stats.edges, stats.cells, stats.bytes) == (0, 0, 0, 0)


def test_the_build_mode_counts_a_dump_into_one_merged_file(tmp_path, monkeypatch, capsys):
    import argparse
    import json

    from scripts import measure_people_stats

    game = ('[Event "Rated Blitz game"]\n[Result "1-0"]\n[WhiteElo "1500"]\n[BlackElo "1500"]\n'
            '[TimeControl "300+0"]\n[Termination "Normal"]\n\n1. e4 e5 2. Nf3 Nc6 1-0\n')
    blobs = [("\n" + game) * 3 + "\n", ("\n" + game) * 2 + "\n"]
    monkeypatch.setattr(measure_people_stats, "batches", lambda url, games: iter(b.encode() for b in blobs))
    out = tmp_path / "people.bin"
    args = argparse.Namespace(variant="standard", month="2026-11", games=10, workers=1, build=out, min_games=5,
                              run_cells=1, scratch=tmp_path / "runs")
    measure_people_stats.build(args, measure_people_stats.DUMPS["standard"][0], "Standard")
    report = json.loads(capsys.readouterr().out)
    assert (report["games"], report["runs"], report["edges"], report["positions"]) == (5, 2, 4, 4)
    assert [white for _, white, _, _ in people_stats_store.read_run(out)] == [5, 5, 5, 5]
    assert list((tmp_path / "runs").iterdir()) == []


def test_a_result_field_at_its_limit_is_refused_rather_than_carried(tmp_path):
    import pytest

    full = (1 << people_stats.RESULT_BITS) - 1
    with pytest.raises(OverflowError):
        people_stats_store.write_run({1 << 19: full}, tmp_path / "over.run")
