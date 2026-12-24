"""
The review brief and the area packs of the project snapshot (snapshot_brief.py, make_snapshot.py --area; task 48.29):
the inventories read the right things from source text, a secret's default is never printed, the brief quotes all ten
bug classes from docs/STANDARD.md, every area pattern still names a file of the repository (a renamed module would
silently drop out of its pack), the area packs together hold every source file, and every server module of src/ has
a named area (none left to the catch-all "other-server" pack).
"""

import fnmatch
import re
from pathlib import Path

import make_snapshot
import snapshot_brief as brief

ROOT = Path(__file__).resolve().parent.parent


def test_a_module_summary_is_the_first_sentence_of_its_description():
    assert brief.summary_of("a.py", '"""Moves the pieces. Then more."""\nx = 1\n') == "Moves the pieces."
    assert brief.summary_of("a.ts", "// --- FILE: a.ts ---\n// Draws the board, quickly.\n// More.\nexport {}\n") == (
        "Draws the board, quickly.")
    assert brief.summary_of("a.ts", "/* A block\n * comment. Rest */\nexport {}\n") == "A block comment."
    assert brief.summary_of("a.py", "x = 1\n") == "-"
    assert len(brief.summary_of("a.py", '"""' + "word " * 80 + '"""')) == brief.SUMMARY_CHARS


def test_the_catalogue_counts_the_tests_naming_a_module_and_lists_the_gaps(tmp_path):
    files = {"src/services/clock.py": '"""The clock."""\n', "src/services/lonely.py": "x = 1\n",
             "tests/test_clock.py": "from src.services import clock\n"}
    for path, text in files.items():
        (tmp_path / path).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / path).write_text(text, encoding="utf-8")
    lines = brief.module_catalogue(tmp_path, sorted(files), files)
    assert "    clock.py  1 | 1 | The clock." in lines and "    lonely.py  1 | 0 | -" in lines
    gaps = lines[lines.index(next(line for line in lines if "no test file names" in line)):]
    assert "    src/services/lonely.py" in gaps and "    src/services/clock.py" not in gaps


def test_routes_show_the_prefix_the_handler_and_its_dependencies():
    source = '''
from fastapi import APIRouter, Depends
router = APIRouter(prefix="/games")

@router.post("/{id}/move", dependencies=[Depends(forbid_engine_help_during_game)])
async def move(id: int, user=Depends(get_current_user), db=Depends(get_db)):
    pass

@router.websocket("/live")
async def live(ws):
    pass
'''
    lines = brief.api_routes({"src/api/games.py": source})
    assert "    POST      /games/{id}/move -> move [get_current_user, get_db, forbid_engine_help_during_game]" in lines
    assert "    WEBSOCKET /games/live -> live" in lines


def test_tables_list_columns_with_their_foreign_keys():
    source = '''
class Award(Base):
    __tablename__ = "awards"
    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    note = "not a column"
'''
    assert brief.database_tables({"src/models/award.py": source})[1] == (
        "  awards (Award, src/models/award.py): id, user_id->users.id")


def test_a_secret_setting_is_masked_and_the_others_show_their_defaults():
    source = '''
class Settings(BaseSettings):
    SECRET_KEY: str = "real-secret"
    POSTGRES_PASSWORD: str = "hunter2"
    DRAIN_MAX_S: int = 900
    DATABASE_URL: str
'''
    lines = brief.settings_table({"src/core/config.py": source})
    assert "  SECRET_KEY: str = ***" in lines and "  POSTGRES_PASSWORD: str = ***" in lines
    assert "  DRAIN_MAX_S: int = 900" in lines and "  DATABASE_URL: str = (required)" in lines
    assert not any("real-secret" in line or "hunter2" in line for line in lines)


def test_the_instructions_quote_all_ten_bug_classes_from_the_standard():
    lines = brief.review_instructions((ROOT / "docs" / "STANDARD.md").read_text(encoding="utf-8"))
    numbers = [found.group(1) for line in lines if (found := re.match(r"  (\d+)\. \S", line))]
    assert numbers == [str(n) for n in range(1, 11)]


def test_every_area_pattern_still_names_a_file():
    files = brief.tracked_files(ROOT)
    stale = [f"{area}: {pattern}" for area, (_, sources, tests) in brief.AREAS.items()
             for pattern in (*sources, *tests) if not any(fnmatch.fnmatchcase(f, pattern) for f in files)]
    assert not stale, f"area patterns that match no file (renamed or removed?): {stale}"


def test_the_area_packs_together_hold_every_source_file():
    files = brief.tracked_files(ROOT)
    covered = {f for area in (*brief.AREAS, *brief.OTHER_AREAS) for f in brief.area_files(files, area)[0]}
    assert set(brief.source_files(files)) <= covered


def test_every_server_module_belongs_to_a_named_area():
    # 24.12.2026: the map had fallen behind the code - 163 modules of src/ (registration, sign-up, Swiss pairing,
    # presence...) sat in the catch-all "other-server" pack, so the "accounts" pack lacked the sign-up itself. A new
    # module of src/ goes into its area of AREAS.
    files = brief.tracked_files(ROOT)
    loose = [f for f in brief.area_files(files, "other-server")[0]
             if f.startswith("src/") and not f.endswith("__init__.py")]
    assert not loose, f"server modules of no named area (add them to snapshot_brief.AREAS): {loose}"


def test_the_client_test_helpers_are_tests_not_sources():
    assert brief.is_test_path("frontend/src/test/boardMoves.ts")
    assert not brief.is_test_path("frontend/src/services/http.ts")


def test_an_area_pack_holds_its_files_whole_and_the_index_names_them(tmp_path):
    written = make_snapshot.build_area(ROOT, tmp_path, "worker")
    index = make_snapshot.write_index(tmp_path, written).read_text(encoding="utf-8")
    text = "".join(part.read_text(encoding="utf-8") for part in written)
    for path in brief.area_files(brief.tracked_files(ROOT), "worker")[0]:
        assert f"=== FILE: {path}" in text and path in index
    assert all(len(part.read_text(encoding="utf-8").splitlines()) <= make_snapshot.MAX_PART_LINES for part in written)
