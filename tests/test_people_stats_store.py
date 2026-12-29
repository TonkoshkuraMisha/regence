"""The "what people play" aggregate on disk (tasks 54.6 and 54.7, src/services/people_stats_store.py): sorted runs and
their merge give exactly the in-memory count, and rare moves are dropped only after all parts are summed."""

import random

import chess
import chess.polyglot
import pytest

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


def test_month_ranges_name_every_month_in_order():
    from scripts.measure_people_stats import months

    assert months("2026-11") == ["2026-11"]
    assert months("2025-11..2026-02") == ["2025-11", "2025-12", "2026-01", "2026-02"]
    assert months("2026-03..2026-03") == ["2026-03"]
    with pytest.raises(ValueError):
        months("2026-03..2026-01")


def test_a_month_range_is_counted_into_one_aggregate_and_pruned_after_the_sum(tmp_path, monkeypatch, capsys):
    import argparse
    import json

    from scripts import measure_people_stats

    game = ('[Event "Rated Blitz game"]\n[Result "1-0"]\n[WhiteElo "1500"]\n[BlackElo "1500"]\n'
            '[TimeControl "300+0"]\n[Termination "Normal"]\n\n1. e4 e5 2. Nf3 Nc6 1-0\n')
    # Three games in each month: under the threshold of 5 alone, kept once both months are summed.
    read: list[str] = []

    def per_month(url, games):
        read.append(url)
        return iter([(("\n" + game) * 3 + "\n").encode()])

    monkeypatch.setattr(measure_people_stats, "batches", per_month)
    out = tmp_path / "people.bin"
    args = argparse.Namespace(variant="standard", month="2026-10..2026-11", games=10, workers=1, build=out, min_games=5,
                              run_cells=10**6, scratch=tmp_path / "runs")
    measure_people_stats.build(args, "https://example.test/{month}.pgn.zst", "Standard")
    report = json.loads(capsys.readouterr().out)
    assert read == ["https://example.test/2026-10.pgn.zst", "https://example.test/2026-11.pgn.zst"]
    assert (report["games"], report["edges"]) == (6, 4)
    assert [white for _, white, _, _ in people_stats_store.read_run(out)] == [6, 6, 6, 6]


def test_a_result_field_at_its_limit_is_refused_rather_than_carried(tmp_path):
    import pytest

    full = (1 << people_stats.RESULT_BITS) - 1
    with pytest.raises(OverflowError):
        people_stats_store.write_run({1 << 19: full}, tmp_path / "over.run")


# The reader (task 54.6): the opening explorer's "what people play" reads a position's moves from the merged file.

def _built(tmp_path, games: list[tuple[list[str], GameCell]], min_games: int = 1):
    run = tmp_path / "run.run"
    people_stats_store.write_run(_count(games), run)
    out = tmp_path / "people.bin"
    people_stats_store.merge_runs([run], out, min_games)
    return people_stats_store.PeopleStatsFile(out)


def test_the_reader_sums_a_positions_moves_over_bands_and_speeds_most_played_first(tmp_path):
    games = [(["e4", "e5"], GameCell(0, 1, 0)), (["e4", "c5"], GameCell(3, 2, 2)), (["e4", "e5"], GameCell(1, 1, 1)),
             (["d4", "d5"], GameCell(2, 0, 0))]
    stats = _built(tmp_path, games)
    start = [(m.move.uci(), m.white_wins, m.draws, m.black_wins) for m in stats.moves(chess.Board())]
    assert start == [("e2e4", 1, 1, 1), ("d2d4", 1, 0, 0)]
    after_e4 = chess.Board()
    after_e4.push_san("e4")
    assert [(m.move.uci(), m.games) for m in stats.moves(after_e4)] == [("e7e5", 2), ("c7c5", 1)]
    # Filters: the band <1600 holds one e4-e5 game; blitz holds both e4-e5 games; classical (3) none.
    assert [(m.move.uci(), m.games) for m in stats.moves(after_e4, bands={0})] == [("e7e5", 1)]
    assert [(m.move.uci(), m.games) for m in stats.moves(after_e4, speeds={1})] == [("e7e5", 2)]
    assert stats.moves(after_e4, speeds={3}) == []
    assert stats.moves(chess.Board("8/8/8/8/8/8/k7/K7 w - - 0 1")) == []    # a position no game reached
    stats.close()


def test_a_move_not_legal_in_the_asked_position_is_a_key_collision_and_is_left_out(tmp_path, monkeypatch):
    stats = _built(tmp_path, [(["e4"], GameCell(0, 0, 0))])
    start_key = chess.polyglot.zobrist_hash(chess.Board())
    other = chess.Board("4k3/8/8/8/8/8/8/4K3 w - - 0 1")     # no pawn on e2: e2e4 cannot be its move
    monkeypatch.setattr(chess.polyglot, "zobrist_hash", lambda board: start_key)
    assert stats.moves(other) == []
    stats.close()


def test_an_empty_aggregate_answers_nothing_and_a_cut_file_is_refused(tmp_path):
    empty = tmp_path / "empty.bin"
    empty.write_bytes(b"")
    stats = people_stats_store.PeopleStatsFile(empty)
    assert stats.moves(chess.Board()) == []
    stats.close()
    cut = tmp_path / "cut.bin"
    cut.write_bytes(b"\0" * (people_stats_store.RECORD.size + 3))
    with pytest.raises(ValueError):
        people_stats_store.PeopleStatsFile(cut)


def test_the_setting_names_the_file_and_an_empty_one_turns_it_off(tmp_path, monkeypatch):
    from src.core.config import settings

    stats = _built(tmp_path, [(["e4"], GameCell(0, 0, 0))])
    stats.close()
    people_stats_store.reset_people_stats()
    monkeypatch.setattr(settings, "PEOPLE_STATS_PATH", "")
    assert people_stats_store.get_people_stats() is None
    monkeypatch.setattr(settings, "PEOPLE_STATS_PATH", str(tmp_path / "missing.bin"))
    assert people_stats_store.get_people_stats() is None          # logged; the explorer shows the site's games only
    people_stats_store.reset_people_stats()
    monkeypatch.setattr(settings, "PEOPLE_STATS_PATH", str(tmp_path / "people.bin"))
    assert [m.move.uci() for m in people_stats_store.get_people_stats().moves(chess.Board())] == ["e2e4"]
    people_stats_store.reset_people_stats()
