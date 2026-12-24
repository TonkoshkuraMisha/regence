# --- FILE: tests/test_make_snapshot_core.py ---
"""
make_snapshot.py: the core of the project for an external review, by default, in parts of at most MAX_PART_LINES (3,500,
owner decision 07.12.2026) - every listed core file present, every line of it in exactly one part, with no limit on the
core's length (owner decision 08.12.2026: the limit is on a part, not on the project); a run clears an older snapshot;
the language catalog rule follows the two-language policy (en.ts is the source, uk.ts only with --all-i18n).
"""

import re
from pathlib import Path

import make_snapshot

ROOT = Path(__file__).resolve().parents[1]
PIECE = re.compile(r"^=== FILE: (?P<path>\S+)(?: \(lines (?P<start>\d+)-(?P<end>\d+) of (?P<total>\d+)\))? ===$")


def test_the_core_is_in_parts_of_at_most_3500_lines_with_every_core_line(tmp_path):
    parts = make_snapshot.build_core(ROOT, tmp_path)
    texts = [p.read_text(encoding="utf-8") for p in parts]
    assert len(parts) >= 2 and all(len(text.splitlines()) <= make_snapshot.MAX_PART_LINES for text in texts)
    assert all(part.stat().st_size <= make_snapshot.MAX_PART_BYTES for part in parts)     # 130-150 KB a part
    assert [p.name for p in parts] == [f"regence_core_{i}_of_{len(parts)}.txt" for i in range(1, len(parts) + 1)]
    assert "MAP OF SOURCE FILES" in texts[0]

    covered: dict[str, set[int]] = {}
    for text in texts:
        for line in text.splitlines():
            if match := PIECE.match(line):
                start = int(match["start"] or 1)
                end = int(match["end"] or 0) or None
                covered.setdefault(match["path"], set()).update(range(start, (end or start) + 1) if end else {0})
    for _, files in make_snapshot.CORE_SECTIONS:
        for name in files:
            path = ROOT / name
            if not path.is_file():
                continue
            assert name in covered, name
            if 0 not in covered[name]:            # split: the pieces cover every line exactly
                lines = len(make_snapshot.decode_file(path).rstrip("\n").split("\n"))
                assert covered[name] == set(range(1, lines + 1)), name


def test_a_file_longer_than_a_part_is_split_with_its_line_numbers():
    content = "\n".join(f"line {i}" for i in range(1, 251))
    pieces = make_snapshot.file_pieces("big.py", content, 103)
    assert [label for label, _ in pieces] == [
        "big.py (lines 1-100 of 250)", "big.py (lines 101-200 of 250)", "big.py (lines 201-250 of 250)"]
    assert all(len(block) <= 103 for _, block in pieces)
    assert [line for _, block in pieces for line in block if line.startswith("line ")] == content.split("\n")
    parts = make_snapshot.pack_by_lines(pieces + make_snapshot.file_pieces("small.py", "x = 1", 103), 103)
    assert [labels for labels, _ in parts][-1][-1] == "small.py" and all(len(lines) <= 103 for _, lines in parts)


def test_a_file_of_long_lines_is_split_by_size_too():
    # Tables in docs/STANDARD.md: few lines, many bytes - a part must still keep to MAX_PART_BYTES.
    lines = ["|" + "x" * 998 for _ in range(400)]                       # ~400 KB in 400 lines
    pieces = make_snapshot.file_pieces("table.md", chr(10).join(lines), 3_500)
    sizes = [sum(len(line) + 1 for line in block) for _, block in pieces]
    assert len(pieces) >= 3 and max(sizes) <= make_snapshot.MAX_PART_BYTES
    assert [line for _, block in pieces for line in block if line.startswith("|")] == lines

def test_a_run_without_flags_writes_only_the_core_and_clears_an_older_snapshot(tmp_path, monkeypatch, capsys):
    # The owner ran the script without flags on 07.12.2026 and got hundreds of 80 KiB parts: the default is the core in
    # parts of 3,500 lines, and the files of an earlier run are cleared first (nothing else in the folder).
    for name in ("snapshot_001.txt", "snapshot_287.txt", "README.txt", "STATUS.md", make_snapshot.CORE_FILE_NAME):
        (tmp_path / name).write_text("old", encoding="utf-8")
    (tmp_path / "notes.md").write_text("mine", encoding="utf-8")
    monkeypatch.setattr("sys.argv", ["make_snapshot.py", "--root", str(ROOT), "--output", str(tmp_path)])

    assert make_snapshot.main() == 0

    names = sorted(p.name for p in tmp_path.iterdir())
    assert "notes.md" in names
    assert all(n in ("notes.md", "INDEX.txt") or re.fullmatch(r"regence_core_\d+_of_\d+\.txt", n) for n in names)
    assert "Cleared 5 files" in capsys.readouterr().out


def test_lock_files_stay_out_of_the_whole_repository_snapshot():
    # uv.lock (~320 KB of hashes) used to open --parts as a priority file and fill two parts.
    assert not make_snapshot.is_text_candidate(ROOT / "uv.lock", "uv.lock")
    assert not make_snapshot.is_text_candidate(ROOT / "frontend" / "package-lock.json", "frontend/package-lock.json")
    assert make_snapshot.is_text_candidate(ROOT / "pyproject.toml", "pyproject.toml")


def test_the_english_catalog_is_the_source_and_uk_needs_all_i18n():
    catalog = ROOT / "frontend" / "src" / "i18n" / "messages"
    assert make_snapshot.is_text_candidate(catalog / "en.ts", "frontend/src/i18n/messages/en.ts")
    assert not make_snapshot.is_text_candidate(catalog / "uk.ts", "frontend/src/i18n/messages/uk.ts")
    assert make_snapshot.is_text_candidate(catalog / "uk.ts", "frontend/src/i18n/messages/uk.ts", include_all_i18n=True)
