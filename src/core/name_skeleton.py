"""
The "skeleton" of a player's name (task 35.13, standard section 10: confusables): what the name looks like on the screen.

Mixing alphabets inside one name is already refused (src/schemas/user.validate_username), but a name written wholly in
Cyrillic letters that look Latin ("Coco" typed with Cyrillic C and o) passes that rule and looks exactly like another
player's Latin name. The skeleton folds the case and replaces every Cyrillic letter that looks like a Latin one with that
Latin letter; two names with the same skeleton look alike, so registration refuses the second one
(src/services/registration.py, code username_confusable). It is stored in users.username_skeleton, set from the name by
the User model itself, so every way of creating a row (registration, bots, the archive) fills it.

Pure rules, no database: the source of the letter pairs is the Unicode confusables table (UTS #39), narrowed to the
Ukrainian letters a name may contain. Code points are written as escapes, so this file stays free of Cyrillic.
"""

import unicodedata

# Cyrillic lowercase letter -> the Latin letter it looks like (in lowercase or, after case folding, in uppercase):
# a, ve (B), ie, i, yi, ka, em (M), en (H), o, er, es, te (T), u, ha.
_CYRILLIC_LOOKALIKES = {
    "\u0430": "a",
    "\u0432": "b",
    "\u0435": "e",
    "\u0456": "i",
    "\u0457": "i",
    "\u043a": "k",
    "\u043c": "m",
    "\u043d": "h",
    "\u043e": "o",
    "\u0440": "p",
    "\u0441": "c",
    "\u0442": "t",
    "\u0443": "y",
    "\u0445": "x",
}
_FOLD = str.maketrans(_CYRILLIC_LOOKALIKES)


def name_skeleton(name: str) -> str:
    """The name as it looks: NFKC, trimmed, case-folded, Cyrillic look-alikes replaced with their Latin letters."""
    return unicodedata.normalize("NFKC", name).strip().casefold().translate(_FOLD)
