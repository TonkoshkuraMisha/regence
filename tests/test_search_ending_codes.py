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


def test_every_search_ending_code_is_a_real_matchmaking_refusal():
    block = re.search(r"SEARCH_ENDING_CODES[^=]*= new Set\(\[(.*?)\]\)", TYPES, re.S)
    assert block, "SEARCH_ENDING_CODES not found"
    codes = re.findall(r"'([a-z_]+)'", block.group(1))
    assert codes
    for code in codes:
        assert code in ERROR_MESSAGES, code
        assert f'MatchmakingError("{code}"' in MATCHMAKING or code == "self_in_game", code
