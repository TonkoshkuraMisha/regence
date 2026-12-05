"""
Nickname filter (owner request 30.11.2026): a name must not insult or upset other players, and must not pose as the
site's staff - while everything else stays the player's free choice.

How a name is read. Players glue words together ("KillYourself", "dumb_ass", "f4ckU"), so the name is split into words at
"_", "-" and a lower-to-upper case change, each word is normalised by the message filter (src/services/civility.py:
lower case, digit-letters, Latin lookalikes in a Cyrillic word, repeated letters) and the words are checked three ways:
  1. the words, as a phrase, against the message dictionary (civility_lexicon.txt) - the same insults and threats that
     are held in messages are refused in names;
  2. the whole name glued back together against the strong roots of username_lexicon.txt (slurs, obscenities, hate
     codes) - these are refused wherever they hide, even across word borders ("bigFUCKer", "x_nigg_x");
  3. the words against the staff words of username_lexicon.txt ("admin", "moderator") - a name that looks like the site's
     staff is reserved (registration.is_reserved).

Freedom of expression. Only words aimed at people are refused: insults, slurs, sexual and obscene words, threats and
calls to self-harm, hate codes. Dark, edgy or self-ironic names ("DeathKnight", "Killer_Queen", "ChessLoser",
"DevilsGambit") pass. Harmless words that merely contain a strong root ("Scunthorpe", "Dickens", "Hancock",
"Cockburn") are listed as allowed words and are cut out before the root check, so a family name or a city is never
refused. A refusal is a code from src/core/errors.py (username_offensive); the player can pick another name at once, and
the client explains that a mistake can be reported through the support page.

Data: username_lexicon.txt next to this module (the format is described at its start; read once per process).
Callers: src/schemas/user.py validate_username (registration, Google sign-up, workshop opponents) and
src/services/registration.py is_reserved.
"""

import re
from functools import cache
from pathlib import Path

from src.services import civility

LEXICON = Path(__file__).with_name("username_lexicon.txt")

# Word borders inside a name: the "_" and "-" separators and a change from a lower-case letter or a digit to an upper-case
# letter ("KillYourself" -> "Kill", "Yourself"). Digits stay inside words: they are often letters in disguise ("f4ck").
_WORD_BORDER = re.compile(r"[_-]+|(?<=[a-z\u0430-\u045f\u0491\d])(?=[A-Z\u0400-\u042f\u0490])")


# A run of three or more equal letters is cut to two before the name dictionary is checked ("niggerrr" -> "niggerr"), but
# pairs stay: a slur with a double letter must not collapse into an ordinary word ("nigger" -> "niger").
_LONG_RUN = re.compile(r"(.)\1{2,}")


def _form(piece: str) -> str:
    """A word in the form of the name dictionary: civility normalisation without collapsing pairs of letters."""
    return _LONG_RUN.sub(r"\1\1", civility.norm_word(piece, collapse=False))


@cache
def _lexicon() -> tuple[tuple[str, ...], tuple[str, ...], frozenset[str], tuple[str, ...], frozenset[str]]:
    """
    The name dictionary by kinds of entries, each in the form of a name word (_form): roots anywhere in the glued name
    (*root), word beginnings (word), whole words (=word), allowed harmless words (+word, longest first, so a long word is
    cut out whole before a shorter one inside it) and staff words (!word).
    """
    kinds: dict[str, list[str]] = {"*": [], "": [], "=": [], "+": [], "!": []}
    for line in LEXICON.read_text(encoding="utf-8").splitlines():
        entry = line.strip()
        if not entry or entry.startswith("#"):
            continue
        mark = entry[0] if entry[0] in "*=+!" else ""
        word = _form(entry.lstrip("*=+!"))
        if word:
            kinds[mark].append(word)
    allowed = tuple(sorted(kinds["+"], key=len, reverse=True))
    return tuple(kinds["*"]), tuple(kinds[""]), frozenset(kinds["="]), allowed, frozenset(kinds["!"])


def _pieces(name: str) -> list[tuple[str, str]]:
    """The words of a name as (as written, in the dictionary form), in order; empty pieces are dropped."""
    pairs = ((piece, _form(piece)) for piece in _WORD_BORDER.split(name or ""))
    return [(raw, word) for raw, word in pairs if word]


def _has_root(glued: str, roots: tuple[str, ...]) -> bool:
    """
    A strong root in the glued name. A root without double letters is also looked for with all repeats collapsed
    ("cuuunt"); a root with a double letter only as written, so that it never matches an ordinary word.
    """
    collapsed = civility.norm_word(glued)
    return any(root in glued or (civility.norm_word(root) == root and root in collapsed) for root in roots)


def offensive_name(name: str) -> bool:
    """Whether a name insults or upsets: an insult of the message dictionary, a strong root or a refused word."""
    pieces = _pieces(name)
    roots, prefixes, exact, allowed, _staff = _lexicon()
    free = [(raw, word) for raw, word in pieces if word not in allowed]
    if free and civility.offensive(" ".join(raw for raw, _ in free)):
        return True
    if any(word in exact or word.startswith(prefixes) for _, word in free):
        return True
    glued = "".join(word for _, word in pieces)
    for harmless in allowed:
        glued = glued.replace(harmless, " ")
    return any(_has_root(part, roots) for part in glued.split())


# The name of an anonymised account is this prefix and its id (src/services/account.anonymise). Nobody may register a
# name that starts with it: the purge would collide with it and fail (review 2, C-14), and it would pose as a deleted one.
ANONYMISED_NAME_PREFIX = "deleted_"


def poses_as_staff(name: str) -> bool:
    """Whether a word of the name is a staff word ("Admin_Bob", "RegenceModerator"): such a name is reserved."""
    staff = _lexicon()[4]
    return any(word in staff for _, word in _pieces(name))
