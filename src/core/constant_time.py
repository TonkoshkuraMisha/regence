"""
Comparing a secret with a value that came from outside, in constant time (task 39.88).

hmac.compare_digest (and secrets.compare_digest, the same function) raises TypeError when either argument is a str with
a non-ASCII character - a typed code of Arabic-Indic digits, a header or cookie with a Latin-1 letter - so a player's
input turned into a 500 instead of a refusal. same() compares the UTF-8 bytes instead: any text compares, and a
mismatch is just False. tests/test_constant_time.py keeps every other compare_digest call out of src/.
"""

import hmac


def same(expected: str, given: str) -> bool:
    """Whether the two texts are equal, in time that does not depend on where they differ; never raises on any text."""
    return hmac.compare_digest(expected.encode("utf-8", "surrogatepass"), given.encode("utf-8", "surrogatepass"))
