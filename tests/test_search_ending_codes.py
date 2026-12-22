"""
The client ends a lobby search only on SEARCH_ENDING_CODES (task 41.26, frontend/src/components/chessboard/types.ts):
each must be a registered code the matchmaker really answers join_queue with, or the list silently stops working.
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


def test_every_search_ending_code_is_a_real_matchmaking_refusal():
    block = re.search(r"SEARCH_ENDING_CODES[^=]*= new Set\(\[(.*?)\]\)", TYPES, re.S)
    assert block, "SEARCH_ENDING_CODES not found"
    codes = re.findall(r"'([a-z_]+)'", block.group(1))
    assert codes
    for code in codes:
        assert code in ERROR_MESSAGES, code
        assert _raised(code) or code == "self_in_game", code
