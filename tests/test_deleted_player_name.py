"""
The client recognises a deleted account by the same name prefix the server gives it (task 46.9): the purge renames an
account to username_policy.ANONYMISED_NAME_PREFIX + id, and frontend/src/config/players.ts shows such a name as "Deleted
player" with no profile link. If the two prefixes drifted apart, opponents would see the raw "deleted_17" again.
"""

import re
from pathlib import Path

from src.services.username_policy import ANONYMISED_NAME_PREFIX

PLAYERS_TS = Path(__file__).resolve().parents[1] / "frontend" / "src" / "config" / "players.ts"


def test_the_client_knows_the_servers_prefix_of_a_deleted_account():
    found = re.search(r"export const ANONYMISED_NAME_PREFIX = '([^']*)';", PLAYERS_TS.read_text(encoding="utf-8"))
    assert found is not None, "frontend/src/config/players.ts must export ANONYMISED_NAME_PREFIX"
    assert found.group(1) == ANONYMISED_NAME_PREFIX
