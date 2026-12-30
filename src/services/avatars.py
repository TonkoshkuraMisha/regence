"""
Player avatars: which codes the server accepts (task 18.4, extended by task 48.30 on the owner's request of 22.12.2026).

An avatar is a picture from a set bundled with the site and a background colour; the server stores only its code in
users.avatar and never a picture or an outside address. Two kinds of sets:

- piece sets - a piece of one of the site's free piece sets (frontend/public/assets/pieces/<set>/<piece>.svg);
- portrait sets - illustrated people from free avatar styles, drawn once by frontend/scripts/build-avatars.mjs into
  frontend/public/assets/avatars/<set>/<NN>.svg.

The code is "<set>.<item>-<background>", for example "fantasy.wN-3" or "lorelei.07-2"; the short form "wN-3" of task 18.4
(a piece of the Lewis set) stays valid, so avatars chosen before 22.12 keep working. The client keeps the same registry
in frontend/src/config/avatars.ts; tests/test_avatars.py checks that both and the files on disk agree.

Pure rules, no database or network: src/api/profile.py validates a new choice with is_valid_avatar.
"""
import re
from typing import Final

# The pieces a piece set offers as avatars: the colour and the kind (the SVG file name without the extension).
PIECE_ITEMS: Final[tuple[str, ...]] = tuple(f"{colour}{kind}" for colour in "wb" for kind in "KQRBNP")

# Piece sets usable as avatars (frontend/public/assets/pieces/<set>/): every illustrated set of the site with a free
# licence (ATTRIBUTION.md); "shapes" is left out - flat geometric signs, not pictures. "lewis" is the set of the short
# code of task 18.4.
PIECE_AVATAR_SETS: Final[tuple[str, ...]] = (
    "lewis", "fantasy", "celtic", "spatial", "chessnut", "rhosgfx", "papercut", "totoy", "firi")

# Portrait sets (frontend/public/assets/avatars/<set>/01.svg ... NN.svg) -> how many portraits each has; the number is
# PER_SET of frontend/scripts/build-avatars.mjs.
PORTRAIT_SETS: Final[dict[str, int]] = {
    "lorelei": 24, "notionists": 24, "peeps": 24, "adventurer": 24, "micah": 24}

# How many background colours an avatar can have (AVATAR_BACKGROUNDS of the client); the code stores the index.
BACKGROUND_COUNT: Final = 8

# The width of users.avatar: the longest code today has 15 characters ("notionists.24-7"), so a new set with a longer name
# fits without a migration.
AVATAR_MAX_LENGTH: Final = 32

# The short code of task 18.4 and the full code; the item and the background are checked against the registry after.
# Matched whole (fullmatch: "$" alone would let a trailing newline through) and ASCII only ([0-9], not \d, which takes
# any Unicode digit): exactly the codes the client's regular expressions read (config/avatars.ts), no more.
_SHORT_RE: Final = re.compile(r"([wb][KQRBNP])-([0-9])", re.ASCII)
_FULL_RE: Final = re.compile(r"([a-z]+)\.([wb][KQRBNP]|[0-9]{2})-([0-9])", re.ASCII)


def is_valid_avatar(code: str) -> bool:
    """Whether the code names an existing picture of a registered set and an existing background colour."""
    if len(code) > AVATAR_MAX_LENGTH:
        return False
    short = _SHORT_RE.fullmatch(code)
    if short:
        set_name, item, background = "lewis", short.group(1), short.group(2)
    else:
        full = _FULL_RE.fullmatch(code)
        if not full:
            return False
        set_name, item, background = full.groups()
    if int(background) >= BACKGROUND_COUNT:
        return False
    if set_name in PIECE_AVATAR_SETS:
        return item in PIECE_ITEMS
    count = PORTRAIT_SETS.get(set_name)
    return count is not None and item.isascii() and item.isdigit() and 1 <= int(item) <= count
