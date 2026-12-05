# --- FILE: tests/test_make_snapshot_core.py ---
"""
make_snapshot.py --core: one file with the core of the project for an external review. Every listed core file that
exists is included whole between separators, the file stays within the size a model analyses without losing detail,
and the language catalog rule follows the two-language policy (en.ts is the source, uk.ts only with --all-i18n).
"""

from pathlib import Path

import make_snapshot

ROOT = Path(__file__).resolve().parents[1]
# The comfortable limit for a deep review in one window (about 15k lines, see the owner's note of 02.12.2026); raised
# to 17k on 03.12.2026 when the review-2 fixes (session lifecycle, one-channel actions) grew the live-game core, and to
# 17.5k by the owner's decision of 05.12.2026 when the cold-audit fixes of the live client (39.28-39.31) did again.
MAX_CORE_LINES = 17_500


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
