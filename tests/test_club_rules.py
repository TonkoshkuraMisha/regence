"""
Pure rules of coaching clubs (task 25.3, src/services/club_rules.py): name and text cleaning, homework items (allowed
kinds, id format, theme codes from the registry, repeats, the limit) and the invite code alphabet.
"""

import re
from pathlib import Path

import pytest

from src.core.errors import DomainError
from src.services import club_rules
from src.services.themes import THEMES_BY_CODE


def _code(fn, *args) -> str:
    with pytest.raises(DomainError) as caught:
        fn(*args)
    return caught.value.code


def test_club_name_is_collapsed_and_bounded():
    assert club_rules.club_name("  Kyiv   juniors ") == "Kyiv juniors"
    assert _code(club_rules.club_name, "ab") == "club_name_invalid"
    assert _code(club_rules.club_name, "x" * (club_rules.NAME_MAX + 1)) == "club_name_invalid"


def test_free_text_is_cut_to_the_limit():
    assert club_rules.free_text(None, 10) == ""
    assert club_rules.free_text("  a b  ", 10) == "a b"
    assert len(club_rules.free_text("y" * 50, 10)) == 10


def test_title_must_not_be_empty():
    assert club_rules.title(" Forks ") == "Forks"
    assert _code(club_rules.title, "   ") == "club_title_invalid"


def test_items_keep_known_kinds_and_drop_repeats():
    items = [{"kind": "lesson", "id": "tactics-pin"}, {"kind": "theme", "id": "fork"},
             {"kind": "lesson", "id": "tactics-pin"}, {"kind": "exam", "id": "level1"}]
    assert club_rules.items(items) == [{"kind": "lesson", "id": "tactics-pin"}, {"kind": "theme", "id": "fork"},
                                       {"kind": "exam", "id": "level1"}]


@pytest.mark.parametrize("items", [
    [],
    [{"kind": "play", "id": "x"}],
    [{"kind": "theme", "id": "no_such_theme"}],
    [{"kind": "lesson", "id": "bad id!"}],
    [{"kind": "lesson"}],
    [{"kind": "lesson", "id": f"l-{i}"} for i in range(club_rules.MAX_ITEMS + 1)],
])
def test_bad_items_are_refused(items):
    assert _code(club_rules.items, items) == "club_assignment_invalid"


def test_invite_codes_use_the_unambiguous_alphabet():
    code = club_rules.new_code()
    assert len(code) == club_rules.CODE_LENGTH and set(code) <= set(club_rules.CODE_ALPHABET)
    assert not set("01OIL") & set(club_rules.CODE_ALPHABET)
    assert club_rules.normal_code(" abcd-efgh ") == "ABCDEFGH"


CONTENT = Path(__file__).resolve().parent.parent / "frontend" / "src" / "content"


def test_client_kinds_match_the_server():
    """content/homework.ts HOMEWORK_KINDS is the same list as club_rules.ITEM_KINDS."""
    source = (CONTENT / "homework.ts").read_text(encoding="utf-8")
    listed = re.search(r"HOMEWORK_KINDS = \[([^\]]+)\]", source)
    assert listed is not None
    assert tuple(re.findall(r"'([a-z]+)'", listed.group(1))) == club_rules.ITEM_KINDS


def test_catalogue_themes_pass_the_server_check():
    """Every puzzle theme a coach can pick (programmes and the Grand Course) is accepted as a homework item."""
    themes = set()
    for name in ("programs.ts", "supercourse.ts"):
        themes |= set(re.findall(r"\bth\('([a-z0-9_]+)'\)", (CONTENT / name).read_text(encoding="utf-8")))
    assert themes
    assert themes <= set(THEMES_BY_CODE), themes - set(THEMES_BY_CODE)
