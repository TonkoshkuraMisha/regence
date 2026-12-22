"""
The client ends a lobby search only on SEARCH_ENDING_CODES (task 41.26, frontend/src/components/chessboard/types.ts)
and pauses it on SEARCH_PAUSING_CODES (task 39.130): each must be a registered code the matchmaker really answers
join_queue with, or the list silently stops working, and no code may both end and pause a search.
"""

import re
from pathlib import Path

from src.core.errors import ERROR_MESSAGES

ROOT = Path(__file__).resolve().parent.parent
TYPES = (ROOT / "frontend/src/components/chessboard/types.ts").read_text(encoding="utf-8")
MATCHMAKING = "".join((ROOT / "src/services" / name).read_text(encoding="utf-8") for name in ("matchmaker.py", "drain.py"))
# Module constants naming a code (DRAINING_CODE = "server_draining"): a refusal may raise the name instead of the text.
NAMED_CODES = dict(re.findall(r'^([A-Z_]+) = "([a-z_]+)"$', MATCHMAKING, flags=re.M))


def _raised(code: str) -> bool:
    names = [name for name, value in NAMED_CODES.items() if value == code]
    return f'MatchmakingError("{code}"' in MATCHMAKING or any(f"MatchmakingError({name})" in MATCHMAKING for name in names)


def _codes_of(name: str) -> list[str]:
    block = re.search(rf"export const {name}[^=]*= new Set\(\[(.*?)\]\)", TYPES, re.S)
    assert block, f"{name} not found"
    codes = re.findall(r"'([a-z_]+)'", block.group(1))
    assert codes
    return codes


def test_every_search_ending_code_is_a_real_matchmaking_refusal():
    for code in _codes_of("SEARCH_ENDING_CODES"):
        assert code in ERROR_MESSAGES, code
        assert _raised(code) or code == "self_in_game", code


def test_every_search_pausing_code_is_a_real_refusal_that_does_not_also_end_the_search():
    pausing = _codes_of("SEARCH_PAUSING_CODES")
    assert set(pausing).isdisjoint(_codes_of("SEARCH_ENDING_CODES"))
    for code in pausing:
        assert code in ERROR_MESSAGES, code
        assert _raised(code), code
