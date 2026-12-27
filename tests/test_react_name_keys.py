"""
React keys from a player's name alone (task 44.12, lessons of 08.12 into guards): a table the server sends with hidden
children masked (src/services/kid_mode.mask_hidden_players - arena standings, puzzle leaders, simuls, the lobby queue,
open correspondence challenges) has rows without a name, and two such rows keyed by the name alone share the key
`undefined`/`null`: React then mixes their rows up. Such tables key by place, seat or index besides the name
(ArenaPages, TeamsPage). This guard fails on a new `key={...username}` (or another player-name field) that is only the
name; a list that can never hold a masked name is listed below with the reason.
"""

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent / "frontend" / "src"
# A key that is only a player's name: key={username}, key={row.username}, key={g.white_username}, key={c.host} ... (not
# "from"/"to": too common outside names - a route path, a range).
NAME_ONLY_KEY = re.compile(
    r"key=\{\s*(?:[A-Za-z_$][\w$]*\??\.)*(?:username|white_username|black_username|host|opponent|author)\s*\}")

# file -> how many name-only keys it may have, and why its names are never masked (hidden children are left out of the
# list by the server, or the list holds only bots or one row per partner).
ALLOWED: dict[str, tuple[int, str]] = {
    "components/Leaderboard.tsx": (1, "the rating list leaves hidden children out (kid_mode.visible_clause), never masks"),
    "components/clubs/ProgressTable.tsx": (1, "a club's own members, shown to its coach by name"),
    "components/settings/AccountNameField.tsx": (
        1, "not a list: one hidden field keyed by the signed-in player's own name, so it renews when the account does"),
    "components/social/FriendsPage.tsx": (
        1, "the follow list leaves hidden children out (kid_mode.visible_clause in GET /social/following), never masks"),
    "components/social/MessagesPage.tsx": (2, "one conversation per partner; a hidden child is never a partner"),
    "components/social/SocialHeader.tsx": (1, "player search leaves hidden children out (kid_mode.visible_clause)"),
    "components/watch/WatchPage.tsx": (1, "the house bots' games: each bot has one card"),
}


def _name_only_keys() -> dict[str, int]:
    found: dict[str, int] = {}
    for path in sorted(ROOT.rglob("*.tsx")):
        if "__tests__" in path.parts:
            continue
        count = len(NAME_ONLY_KEY.findall(path.read_text(encoding="utf-8")))
        if count:
            found[path.relative_to(ROOT).as_posix()] = count
    return found


def test_no_new_key_is_a_players_name_alone():
    found = _name_only_keys()
    over = {name: count for name, count in found.items() if count > ALLOWED.get(name, (0, ""))[0]}
    assert over == {}, f"key rows by place or index too - a masked child has no name: {over}"


def test_the_allowed_list_holds_no_stale_entries():
    found = _name_only_keys()
    stale = {name for name, (count, _) in ALLOWED.items() if found.get(name, 0) < count}
    assert stale == set(), f"lower or remove these entries: {stale}"


def test_the_pattern_catches_what_it_must():
    assert NAME_ONLY_KEY.search("<tr key={row.username}>")
    assert NAME_ONLY_KEY.search("<li key={g?.white_username}>")
    assert not NAME_ONLY_KEY.search("<tr key={`${row.place}-${row.username ?? ''}`}>")
    assert not NAME_ONLY_KEY.search("<li key={lib.name}>")
