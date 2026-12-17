"""
Public game ids (task 35.14b, owner decision 7.7): new game links carry a random short id instead of the sequential
number (/game/k3vq8mx2rt rather than /game/27616), so links cannot be walked one by one; old numeric links keep working
(src/api/profile.py resolves both). The id always starts with a letter, so it never looks like a number.

Pure rules: the alphabet leaves out the look-alikes (0/o, 1/l/i), PUBLIC_ID_LENGTH characters give about 10^14 ids -
a clash is not expected, and the unique index of games.public_id would refuse one anyway.
"""

import re
import secrets

PUBLIC_ID_LENGTH = 10
_LETTERS = "abcdefghjkmnpqrstuvwxyz"
_ALPHABET = _LETTERS + "23456789"
# What a public id looks like (a letter, then letters and digits): used to tell it from a numeric game id.
PUBLIC_ID_RE = re.compile(rf"^[{_LETTERS}][{_ALPHABET}]{{{PUBLIC_ID_LENGTH - 1}}}$")
# The largest id of an INTEGER primary key in PostgreSQL: a longer number in a link or an attachment is no record, and
# looking it up would be a database error (cold audit, task 39.18; attachments, task 45.1).
MAX_NUMERIC_ID = 2**31 - 1
# The smallest INTEGER in PostgreSQL: a number below it in a route is refused before the database (task 39.93).
MIN_NUMERIC_ID = -(2**31)


def new_public_id() -> str:
    """A random public id for a new game."""
    return secrets.choice(_LETTERS) + "".join(secrets.choice(_ALPHABET) for _ in range(PUBLIC_ID_LENGTH - 1))
