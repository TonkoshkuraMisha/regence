"""
The client's content files the server reads: frontend/src/content in the repository, at the same place under /app in the
API image (the Dockerfile copies the classic games, endgames.json and the lessons). The sitemap lists their pages
(src/services/sitemap.py, task 48.25) and the skill map counts the endgame steps a player can complete
(src/services/skills.py).

A file that cannot be read, or an item without an id, is logged with the file's name and left out: the caller's other
items are still served (the client's own tests check the content's form). The functions read files: call them off the
event loop, or once per process.
"""

import json
import logging
from pathlib import Path

logger = logging.getLogger(__name__)

# The client's content folder: in the repository, and at the same place under /app in the API image.
CONTENT_ROOT = Path(__file__).resolve().parents[2] / "frontend" / "src" / "content"
# The endgame trainer's exercises, written by scripts/build_endgames.py.
ENDGAMES_FILE = "endgames.json"
# The list of courses beside the lessons (frontend/src/content/lessons/index.ts skips it too): not a lesson.
LESSON_COURSES_FILE = "courses.json"
# The start of an endgame trainer exercise's lesson-progress identifier; the rest is the exercise's id with "_" as "-" -
# the rule of progressId in frontend/src/components/learn/EndgameTrainer.tsx, which writes the records.
ENDGAME_PROGRESS_PREFIX = "endgame-"
# An exercise's own lesson-progress identifier in endgames.json, where the default one is a school lesson's id (task
# 39.175: both wrote one record); scripts/build_endgames.py writes it (PROGRESS_IDS). It starts with the prefix too.
PROGRESS_FIELD = "progress"


def read_json(file: Path) -> object:
    """A content file's JSON, or None when it cannot be read (logged with the file's name)."""
    try:
        return json.loads(file.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        logger.error("A client content file is left out, %s: %s", file, exc)
        return None


def item_ids(file: Path, items: object) -> list[str]:
    """The ids of content items (a list of objects with "id"); an item without one is logged and left out."""
    ids = []
    for item in items if isinstance(items, list) else []:
        if isinstance(item, dict) and isinstance(item.get("id"), str) and item["id"]:
            ids.append(item["id"])
        else:
            logger.error("A client content item without an id is left out, in %s", file)
    return ids


def lesson_files(root: Path = CONTENT_ROOT) -> list[Path]:
    """The lesson files in name order, without the course list."""
    return [file for file in sorted((root / "lessons").glob("*.json")) if file.name != LESSON_COURSES_FILE]


def endgame_progress_id(exercise_id: str, own: object = None) -> str:
    """
    The lesson-progress identifier the client writes for an endgame trainer exercise: the exercise's own (own, its
    "progress" field) when it has one, else kq_center -> endgame-kq-center.
    """
    if isinstance(own, str) and own:
        return own
    return ENDGAME_PROGRESS_PREFIX + exercise_id.replace("_", "-")


def endgame_progress_ids(file: Path, items: object) -> list[str]:
    """The lesson-progress identifiers of the endgame trainer's exercises (the items of endgames.json), in their order."""
    own: dict[str, object] = {}
    if isinstance(items, list):
        own = {item["id"]: item.get(PROGRESS_FIELD) for item in items if isinstance(item, dict) and "id" in item}
    return [endgame_progress_id(exercise_id, own.get(exercise_id)) for exercise_id in item_ids(file, items)]
