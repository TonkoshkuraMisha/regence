"""
Players' names are never cut with "..." (owner request of 08.12.2026): a name that does not fit wraps onto the next line
(frontend/src/components/PlayerNameLink.tsx, NAME_WRAP). The client had about twenty places where a name was truncated -
the header ("Kosh_from_V..."), the board's player bars, lobby, arena, tournament, leaderboard, messages, feed lists - and a
written rule alone did not keep them from coming back, so this guard reads every client component: an element whose
class list has "truncate" or "text-ellipsis" must not hold a player's name.

The check is textual: the opening tag with the class and the two lines after it are searched for the expressions that
carry a player's or a bot opponent's name in this code base (NAME_EXPRESSIONS). A new way of naming a player joins the list.
"""

import re
from pathlib import Path

CLIENT = Path(__file__).resolve().parent.parent / "frontend" / "src"
# What carries a player's (or a bot opponent's) name in the client's JSX.
NAME_EXPRESSIONS = re.compile(
    r"username|PlayerNameLink|playerInfo\.|\.opponent\b|post\.author|white_username|black_username|"
    r"\{r\.name\}|botItem\.shortName|selectedBotProfile\.name|game\.white|game\.black|name\(r\.seat\)|ladderOpponentName|"
    r"\{name\}|topName|bottomName"
)
CUT = re.compile(r"\btruncate\b|\btext-ellipsis\b")


def _truncated_names() -> list[str]:
    found = []
    for path in CLIENT.rglob("*.tsx"):
        if "__tests__" in path.parts:
            continue
        lines = path.read_text(encoding="utf-8").splitlines()
        for index, line in enumerate(lines):
            if "className" in line and CUT.search(line) and NAME_EXPRESSIONS.search(" ".join(lines[index:index + 3])):
                found.append(f"{path.relative_to(CLIENT.parent)}:{index + 1}")
    return found


def test_no_player_name_is_cut_with_an_ellipsis():
    assert _truncated_names() == []
