"""
The fields a hidden child's row loses (kid_mode._MASKED_FIELDS) are the ones the client's shape-check guard masks
(frontend/src/services/__tests__/maskedRows.test.ts, task 39.191): a field added here and not there would let a page's
check refuse a masked row again unseen.
"""

import re
from pathlib import Path

from src.services import kid_mode

GUARD = Path(__file__).resolve().parents[1] / "frontend" / "src" / "services" / "__tests__" / "maskedRows.test.ts"


def test_the_client_guard_masks_the_same_fields_as_the_server():
    listed = re.search(r"MASKED_FIELDS = \[([^\]]*)\]", GUARD.read_text(encoding="utf-8"))
    assert listed is not None
    assert tuple(re.findall(r"'([a-z_]+)'", listed.group(1))) == kid_mode._MASKED_FIELDS
