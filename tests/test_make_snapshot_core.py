# --- FILE: tests/test_make_snapshot_core.py ---
"""
make_snapshot.py --core: one file with the core of the project for an external review. Every listed core file that
exists is included whole between separators, the file stays within the size a model analyses without losing detail,
and the language catalog rule follows the two-language policy (en.ts is the source, uk.ts only with --all-i18n).
"""

from pathlib import Path

import make_snapshot

ROOT = Path(__file__).resolve().parents[1]
# The limit for a deep review in one window lives in the script (make_snapshot.MAX_CORE_LINES, owner decision 05.12.2026).
MAX_CORE_LINES = make_snapshot.MAX_CORE_LINES


def test_core_file_holds_every_core_file_whole(tmp_path):
    target = make_snapshot.build_core(ROOT, tmp_path)
    text = target.read_text(encoding="utf-8")
    for _, files in make_snapshot.CORE_SECTIONS:
        for name in files:
            if (ROOT / name).is_file():
                assert f"=== FILE: {name} ===" in text and f"=== END FILE: {name} ===" in text
    assert len(text.splitlines()) <= MAX_CORE_LINES
    assert "MAP OF SOURCE FILES" in text


def test_the_english_catalog_is_the_source_and_uk_needs_all_i18n():
    catalog = ROOT / "frontend" / "src" / "i18n" / "messages"
    assert make_snapshot.is_text_candidate(catalog / "en.ts", "frontend/src/i18n/messages/en.ts")
    assert not make_snapshot.is_text_candidate(catalog / "uk.ts", "frontend/src/i18n/messages/uk.ts")
    assert make_snapshot.is_text_candidate(catalog / "uk.ts", "frontend/src/i18n/messages/uk.ts", include_all_i18n=True)


def test_a_run_without_flags_writes_only_the_core_and_clears_an_older_snapshot(tmp_path, monkeypatch, capsys):
    # The owner ran the script without flags on 07.12.2026 and got hundreds of parts: the default is now the one core
    # file, and the files of an earlier run are cleared first (nothing else in the folder).
    for name in ("snapshot_001.txt", "snapshot_287.txt", "README.txt", "STATUS.md"):
        (tmp_path / name).write_text("old", encoding="utf-8")
    (tmp_path / "notes.md").write_text("mine", encoding="utf-8")
    monkeypatch.setattr("sys.argv", ["make_snapshot.py", "--root", str(ROOT), "--output", str(tmp_path)])

    assert make_snapshot.main() == 0

    assert sorted(p.name for p in tmp_path.iterdir()) == ["notes.md", make_snapshot.CORE_FILE_NAME]
    assert "Cleared 4 files" in capsys.readouterr().out
