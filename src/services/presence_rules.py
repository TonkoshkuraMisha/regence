"""
Rules of the player status dot (task 44.1, owner request of 08.12.2026) - pure, without a database or Redis, so a plain
test checks them; src/services/presence.py feeds them the facts.

A player's status is one of:
- "playing" - in a live game (game_state's user:{id}:current_game points at a game in progress); it wins over online,
  because a player who lost the connection mid-game is still in that game until it ends;
- "online" - a live WebSocket connection on any worker (connection_manager's presence:user:{id});
- "offline" - neither.

Who sees it (the same rule as the player search and personal invitations, src/api/social.py and contact_rules.py):
- the player themselves - always;
- a player who turned the dot off in the settings (users.show_presence) - nobody else;
- a child in kid mode - only the players the child follows (owner decision 9.1 of 02.12.2026: a stranger learns nothing
  about a child, the presence of a child included);
- two players with a block between them (either way) - not each other (task 45.16, A-8: a blocked player kept seeing
  when the blocker was online and which game they played - the "watch" link included);
- anyone else - every signed-in player. Guests see no dots: the presence endpoint needs a login.
A hidden status is None, and the client draws no dot - never "offline", which would be a false fact.

The id of the live game (the "watch" link of a playing player's dot) is given only when the viewer may see the opponent
too: a game against a child the viewer may not see is shown as "playing" without the link, so the dot does not lead a
stranger to the child's board.
"""

from __future__ import annotations

from typing import Literal

PresenceStatus = Literal["playing", "online", "offline"]

# The most names one presence request may ask about: a full leaderboard or arena page (100 rows), no more.
MAX_PRESENCE_BATCH = 100


def status_of(*, online: bool, playing: bool) -> PresenceStatus:
    """The status from the two facts: a live game wins over a connection, a connection over nothing."""
    if playing:
        return "playing"
    return "online" if online else "offline"


def may_see(*, is_self: bool, shows_presence: bool, is_kid: bool, kid_follows_viewer: bool, blocked: bool = False) -> bool:
    """Whether the viewer may see this player's status (the module description has the rule and its reasons)."""
    if is_self:
        return True
    if not shows_presence or blocked:
        return False
    return kid_follows_viewer if is_kid else True
