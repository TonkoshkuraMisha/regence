"""
Pure rules of coaching clubs (task 25.3, owner decision 28.11.2026: no tariff, free for everyone): the limits, the text
cleaning of a club name, description and homework, the invite code and the homework items. No database and no network,
so tests/test_club_rules.py checks them directly; src/services/clubs.py applies them.

Homework items are the exercises of the training programmes and the Grand Course (frontend/src/content/programs.ts,
type Activity): only the kinds with an objective outcome (ITEM_KINDS) are allowed, so the coach's progress table can mark
every item as done or not by the same norms as the course auto-credit (src/services/course_progress.py on the server,
services/courseProgress.ts activityDone on the client). Item ids are client data (lessons, primer, mates, endgames,
mini-games, trainers, exams, master games) and are checked only by format; puzzle themes are checked against the
registry (src/services/themes.py).
"""

from __future__ import annotations

import re
import secrets
from datetime import timedelta

from src.core.errors import DomainError
from src.core.types import JsonObject
from src.services import civility
from src.services.moderation import HIDDEN_NAME_PREFIX
from src.services.themes import THEMES_BY_CODE

# A club name: from NAME_MIN to NAME_MAX characters after collapsing spaces.
NAME_MIN, NAME_MAX = 3, 40
# The club description and the homework note shown to the students (player text, optional).
ABOUT_MAX = 300
NOTE_MAX = 500
# A homework title.
TITLE_MIN, TITLE_MAX = 1, 80
# How many clubs one coach may lead and how many students one club holds.
MAX_CLUBS_COACHED = 5
MAX_STUDENTS = 60
# How many exercises one homework holds.
MAX_ITEMS = 12
# How many latest homeworks the club page shows.
ASSIGNMENTS_SHOWN = 30
# How many homeworks one club gets in a day (task 39.245): each one notifies (and pushes to) every student, so the cap
# bounds what one coach can send to up to MAX_STUDENTS players; a lesson day rarely needs more than two or three. A
# deleted homework counts too (task 39.248): its notifications were sent.
ASSIGNMENTS_PER_DAY = 10
ASSIGNMENTS_WINDOW = timedelta(days=1)
# How many listed clubs the public catalogue shows, the biggest first (task 26.2).
CATALOG_SHOWN = 50
# The invite code: CODE_LENGTH characters of an alphabet without look-alike letters and digits (no 0/O, 1/I/L), so it
# can be dictated in a lesson.
CODE_ALPHABET = "ABCDEFGHJKMNPQRSTUVWXYZ23456789"
CODE_LENGTH = 8
# Homework exercise kinds: the Activity kinds with a checkable outcome (activityDone in services/courseProgress.ts).
# "classics" needs an id here: the whole collection has no outcome.
ITEM_KINDS = ("lesson", "basics", "mates", "endgame", "mini", "theme", "trainer", "classics", "exam")
ITEM_ID = re.compile(r"^[A-Za-z0-9_-]{1,64}$")


def clean(text: str | None) -> str:
    """Collapse runs of whitespace into one space and trim the ends."""
    return " ".join((text or "").split())


def club_name(text: str) -> str:
    """
    A cleaned club name; club_name_invalid if its length is out of range, name_reserved if it starts with the prefix of
    a name a moderator hid (task 46.2), text_offensive if it is offensive.
    """
    name = clean(text)
    if not NAME_MIN <= len(name) <= NAME_MAX:
        raise DomainError("club_name_invalid", min=NAME_MIN, max=NAME_MAX)
    if name.startswith(HIDDEN_NAME_PREFIX):
        raise DomainError("name_reserved", prefix=HIDDEN_NAME_PREFIX)
    _civil(name)
    return name


def free_text(text: str | None, limit: int) -> str:
    """A cleaned optional text (a description, a note) cut to the limit; text_offensive if it is offensive."""
    value = (text or "").strip()[:limit]
    _civil(value)
    return value


def title(text: str) -> str:
    """A cleaned homework title; club_title_invalid if it is empty or too long."""
    value = clean(text)
    if not TITLE_MIN <= len(value) <= TITLE_MAX:
        raise DomainError("club_title_invalid", max=TITLE_MAX)
    _civil(value)
    return value


def _civil(text: str) -> None:
    # A club is seen by all its students, so offensive text is refused outright (no "send anyway" here).
    civility.refuse_offensive(text)


def items(raw: list[JsonObject]) -> list[JsonObject]:
    """
    Homework exercises as {kind, id}: 1..MAX_ITEMS items of ITEM_KINDS with an id of the client format (a puzzle theme -
    a registry code), without repeats; anything else is club_assignment_invalid.
    """
    result: list[JsonObject] = []
    seen: set[tuple[str, str]] = set()
    if not 1 <= len(raw) <= MAX_ITEMS:
        raise DomainError("club_assignment_invalid", max=MAX_ITEMS)
    for item in raw:
        kind, item_id = item.get("kind"), item.get("id")
        if kind not in ITEM_KINDS or not isinstance(item_id, str) or not ITEM_ID.match(item_id):
            raise DomainError("club_assignment_invalid", max=MAX_ITEMS)
        if kind == "theme" and item_id not in THEMES_BY_CODE:
            raise DomainError("club_assignment_invalid", max=MAX_ITEMS)
        if (kind, item_id) in seen:
            continue
        seen.add((kind, item_id))
        result.append({"kind": kind, "id": item_id})
    return result


def new_code() -> str:
    """A fresh random invite code."""
    return "".join(secrets.choice(CODE_ALPHABET) for _ in range(CODE_LENGTH))


def normal_code(text: str) -> str:
    """The code as typed by a student, upper-cased and without spaces and dashes."""
    return re.sub(r"[\s-]", "", text or "").upper()
