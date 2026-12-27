"""
Endgame exercises' lesson-progress identifiers (task 39.175). The trainer wrote an exercise as the lesson "endgame-<id>",
and four school lessons had those very ids, so a passed lesson marked the exercise passed and a course module with both
counted them as one. Guards: no exercise's identifier is a lesson's or another exercise's; each is one the server
accepts and counts as an endgame; the catalogue, its builder and the migration that split the records name the same
identifiers.
"""

import importlib.util
import re
from pathlib import Path
from types import ModuleType

from src.api.learn import LESSON_ID_PATTERN
from src.services.client_content import (
    CONTENT_ROOT,
    ENDGAME_PROGRESS_PREFIX,
    ENDGAMES_FILE,
    PROGRESS_FIELD,
    endgame_progress_id,
    endgame_progress_ids,
    item_ids,
    lesson_files,
    read_json,
)

ROOT = Path(__file__).resolve().parent.parent
CATALOGUE = CONTENT_ROOT / ENDGAMES_FILE


def _module(path: Path, name: str) -> ModuleType:
    spec = importlib.util.spec_from_file_location(name, path)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _exercise_records() -> list[str]:
    return endgame_progress_ids(CATALOGUE, read_json(CATALOGUE))


def test_no_exercise_writes_a_lesson_record_or_another_exercise_record():
    lessons = {lesson for file in lesson_files() for lesson in item_ids(file, [read_json(file)])}
    records = _exercise_records()
    assert len(records) == len(set(records))
    assert not set(records) & lessons


def test_every_exercise_record_is_one_the_server_accepts_and_counts_as_an_endgame():
    for record in _exercise_records():
        assert re.fullmatch(LESSON_ID_PATTERN, record), record
        assert record.startswith(ENDGAME_PROGRESS_PREFIX), record


def test_the_catalogue_its_builder_and_the_split_migration_name_the_same_records():
    builder = _module(ROOT / "scripts" / "build_endgames.py", "build_endgames")
    migration = _module(next((ROOT / "migrations" / "versions").glob("e4b9c2d7a1f6_*.py")), "endgame_progress_split")
    catalogue = read_json(CATALOGUE)
    assert isinstance(catalogue, list)
    own = {item["id"]: item[PROGRESS_FIELD] for item in catalogue if PROGRESS_FIELD in item}
    assert own == builder.PROGRESS_IDS
    # The migration is frozen. Renaming an exercise's own identifier later takes a migration of its own, and this line
    # then checks only the exercises this one split, against the identifiers it copied to.
    assert dict(migration.PAIRS) == {endgame_progress_id(exercise): record for exercise, record in own.items()}
