"""
Avatar codes (task 48.30, src/services/avatars.py): which codes the server accepts, that the client's registry and the
bundled files agree with the server's, and the player's real path - PATCH /profile/me/settings.
"""
import re
from pathlib import Path

import pytest

from src.services.avatars import (
    AVATAR_MAX_LENGTH,
    BACKGROUND_COUNT,
    PIECE_AVATAR_SETS,
    PIECE_ITEMS,
    PORTRAIT_SETS,
    is_valid_avatar,
)

ROOT = Path(__file__).resolve().parents[1]
CLIENT_REGISTRY = ROOT / "frontend/src/config/avatars.ts"
ASSETS = ROOT / "frontend/public/assets"


@pytest.mark.parametrize("code", [
    "wN-3", "bK-0", "bP-7",                            # the short code of task 18.4 - a Lewis piece
    "lewis.wQ-1", "fantasy.bN-5", "firi.wP-7",         # a piece of any free piece set
    "lorelei.01-0", "notionists.24-7", "peeps.12-3",   # a portrait
])
def test_known_pictures_are_accepted(code):
    assert is_valid_avatar(code)


@pytest.mark.parametrize("code", [
    "xN-3", "bZ-1", "bN-8", "bN-9",                    # a wrong colour, piece or background
    "shapes.wN-1", "unknown.wN-1",                     # a set that is not offered
    "lorelei.00-1", "lorelei.25-1", "lorelei.7-1",     # a portrait out of the set, or not two digits
    "fantasy.01-1", "lorelei.wN-1",                    # a portrait number in a piece set and the other way
    "https://evil", "../lorelei.01-1", "LOREL.01-1", "", "lorelei.01-1 ",
    "wN-3\n", "lorelei.07-3\n",                        # a trailing newline ("$" alone would let it through)
    "lorelei.\u0660\u0667-\u0662", "wN-\u0663",         # digits of other scripts (the client reads ASCII only)
])
def test_anything_else_is_refused(code):
    assert not is_valid_avatar(code)


def test_every_code_fits_the_column():
    longest = max(len(f"{name}.{count:02d}-{BACKGROUND_COUNT - 1}") for name, count in PORTRAIT_SETS.items())
    longest = max(longest, *(len(f"{name}.wK-{BACKGROUND_COUNT - 1}") for name in PIECE_AVATAR_SETS))
    assert longest <= AVATAR_MAX_LENGTH
    from src.models.user import User
    assert User.__table__.c.avatar.type.length == AVATAR_MAX_LENGTH


def test_every_registered_picture_is_bundled():
    """Each code the server accepts points to a file the site serves: no broken picture in a game or a chat."""
    for name in PIECE_AVATAR_SETS:
        for item in PIECE_ITEMS:
            assert (ASSETS / "pieces" / name / f"{item}.svg").is_file(), (name, item)
    for name, count in PORTRAIT_SETS.items():
        files = sorted(p.name for p in (ASSETS / "avatars" / name).glob("*.svg"))
        assert files == [f"{n:02d}.svg" for n in range(1, count + 1)], name


def test_the_client_offers_the_same_sets():
    """frontend/src/config/avatars.ts lists the same piece sets, portrait sets with the same counts and backgrounds."""
    text = CLIENT_REGISTRY.read_text(encoding="utf-8")
    pieces = re.search(r"PIECE_AVATAR_SETS = \[([^\]]*)\]", text)
    assert pieces is not None
    assert tuple(re.findall(r"'([a-z]+)'", pieces.group(1))) == PIECE_AVATAR_SETS
    portraits = re.search(r"PORTRAIT_SETS = \{([^}]*)\}", text)
    assert portraits is not None
    assert {k: int(v) for k, v in re.findall(r"([a-z]+): (\d+)", portraits.group(1))} == PORTRAIT_SETS
    backgrounds = re.search(r"AVATAR_BACKGROUNDS = \[([^\]]*)\]", text)
    assert backgrounds is not None
    assert len(re.findall(r"'#[0-9A-Fa-f]{6}'", backgrounds.group(1))) == BACKGROUND_COUNT


def test_a_player_chooses_a_portrait_and_others_see_it(client, token_user_1):
    headers = {"Authorization": f"Bearer {token_user_1}"}
    saved = client.patch("/api/v1/profile/me/settings", json={"avatar": "notionists.24-7"}, headers=headers)
    assert saved.status_code == 200 and saved.json()["avatar"] == "notionists.24-7"
    assert client.get("/api/v1/profile/player1").json()["avatar"] == "notionists.24-7"
    # A piece of another set, then the old short code: both are stored as sent.
    for code in ("fantasy.wN-2", "bN-3"):
        assert client.patch("/api/v1/profile/me/settings", json={"avatar": code}, headers=headers).json()["avatar"] == code
    for bad in ("lorelei.25-1", "shapes.wN-1", "x" * (AVATAR_MAX_LENGTH + 1)):
        refused = client.patch("/api/v1/profile/me/settings", json={"avatar": bad}, headers=headers)
        assert refused.status_code == 422, bad
    assert client.get("/api/v1/profile/me", headers=headers).json()["avatar"] == "bN-3"
