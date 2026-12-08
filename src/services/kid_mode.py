# --- FILE: src/services/kid_mode.py ---
"""
Kid mode (task 23.1): what a player in kid mode may not do and how the mode is turned on and off. The rules follow two
public patterns: Lichess kid mode (no chat, messages or forums) and Chess.com Safe Mode / ChessKid (only preset phrases
in the game chat).

Who is in kid mode: users.kid_mode. Registration turns it on for a player under 16 (the owner's decision: the site is for
16+, younger players only in kid mode with a guardian's consent, src/api/auth.py); any player may turn it on in the settings
(src/api/account.py). users.kid_guardian_hash keeps the hash of the guardian code: when it is set, only that code turns
the mode off. Without it, the account password does.

What the mode changes (each check sits where the action is; the codes are in src/core/errors.py):
- the game chat (src/api/websockets.py): free text is refused in a game where either player is in kid mode
  (chat_kid_mode); preset phrases (codes, translated by the client) still work - the ChessKid pattern;
- direct messages (src/services/direct_messages.py): a player in kid mode does not write (dm_kid_mode) and cannot be
  written to (dm_closed, the same answer as a closed setting); the whole /messages section answers dm_kid_mode;
- the feed (src/services/feed.py, src/api/feed.py): no posts, comments or likes (feed_kid_mode); the player's own posts
  and comments are not shown to others while the mode is on;
- the shared study room chat (src/api/study.py): refused (chat_kid_mode);
- the public profile (src/api/profile.py): the country is not shown, and the profile carries kid_mode so the client
  hides the "Message" button.
- strangers (owner decision 9.1 of 02.12.2026, tasks 36.1 and 36.2): a personal invitation - a direct or a correspondence
  challenge - to or from a child needs the child to follow the other player (src/services/contact_rules.py); the player
  search finds a child only for the players the child follows (src/api/social.py); the open API (src/api/public.py) has
  no profile, games or history of a child, leaves the child out of its leaderboard and hides the child's name in the
  games of others;
- a child's live game (task 44.4): only the players the child follows may watch it (spectate_game in
  src/api/websockets.py answers anyone else spectate_unavailable, as for a finished game) or see it in the list of games
  in progress (GET /profile/games/live, src/api/profile.py), nor reach it by its link, summary or PGN while it runs;
  a spectator who was watching before is removed when the player turns kid mode on or the child stops following them
  (src/services/kid_watchers.py); the status dot of task 44.1 (src/services/presence.py) follows the same rule. The
  one rule for "may this viewer see that child" is hidden_kids below.
- attachment cards (task 45.1, src/services/attachments.py): a game or tournament card in a message or a feed post never
  stores a child's name, a child's game in progress cannot be attached by a stranger (live_game_hidden), and a card
  stored earlier hides the child from every reader hidden_kids hides the child from.
- a child's profile (task 44.5, owner decision of 08.12.2026: closed to strangers): the profile and everything under
  /profile/<name> (stats, rating history, games, activity, achievements) answer user_not_found to a viewer the child
  does not follow, exactly as for an unknown name; the site's leaderboard leaves the child out (visible_clause); in the
  finished games of others the child's name and rating are hidden (null in lists, "?" in the PGN headers - hide_in_pgn).
Playing, puzzles, lessons, tournaments and arenas are unchanged: the openness rule (CLAUDE.md, invariant 7) holds.
"""

from __future__ import annotations

import re
from collections.abc import Iterable

from sqlalchemy import ColumnElement, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from src.core.errors import DomainError
from src.models.game import Game, GameStatus
from src.models.social import Follow
from src.models.user import User

# Length of the guardian code: short enough to remember, long enough not to be guessed in the few attempts the
# password limiter allows (RATE_LIMIT_LOGIN_FAILURES_PER_ACCOUNT).
GUARDIAN_CODE_MIN_LENGTH = 4
GUARDIAN_CODE_MAX_LENGTH = 32


def is_kid(user: User | None) -> bool:
    """Whether the player is in kid mode; a guest or a missing player is not."""
    return bool(user is not None and user.kid_mode)


def free_chat_refusal(players: Iterable[User | None]) -> str | None:
    """
    The refusal code for free text in a chat shared by these players: chat_kid_mode when any of them is in kid mode,
    otherwise None. A kid neither writes free text nor reads it from the opponent.
    """
    return "chat_kid_mode" if any(is_kid(p) for p in players) else None


async def kid_ids(db: AsyncSession, user_ids: Iterable[int]) -> set[int]:
    """Which of these players are in kid mode - for example the spectators of a game, who must not get free text."""
    ids = list(user_ids)
    if not ids:
        return set()
    return set((await db.scalars(select(User.id).where(User.id.in_(ids), User.kid_mode.is_(True)))).all())


async def hidden_kids(db: AsyncSession, viewer_id: int | None, user_ids: Iterable[int]) -> set[int]:
    """
    Which of these players are children the viewer may not see (owner decision 9.1): in kid mode, not the viewer
    themselves and not following the viewer. A guest (viewer_id None) may see no child. One query for the children,
    one for their follows - for a whole list.
    """
    kids = await kid_ids(db, {int(uid) for uid in user_ids} - ({viewer_id} if viewer_id is not None else set()))
    if not kids or viewer_id is None:
        return kids
    following = await db.scalars(select(Follow.follower_id).where(Follow.follower_id.in_(kids),
                                                                  Follow.followee_id == viewer_id))
    return kids - set(following.all())


async def live_game_hidden(db: AsyncSession, viewer_id: int | None, game: Game) -> bool:
    """
    Whether a child's game in progress is unknown to this viewer (task 44.4): the child is hidden from the viewer
    (hidden_kids) and the viewer is not one of the players. A finished game is not affected here - its child's name is
    hidden where it is shown (hide_in_pgn, the game lists). Used by the game link, summary and PGN (src/api/profile.py)
    and by attachment cards (src/services/attachments.py).
    """
    if game.status != GameStatus.IN_PROGRESS:
        return False
    players = (game.white_player_id, game.black_player_id)
    if viewer_id is not None and viewer_id in players:
        return False
    return bool(await hidden_kids(db, viewer_id, players))


def visible_clause(viewer_id: int | None) -> ColumnElement[bool]:
    """
    The SQL form of hidden_kids for a query over users: a row is visible unless it is a child who does not follow the
    viewer (the viewer themselves always). For lists built in SQL - the player search, the leaderboard.
    """
    if viewer_id is None:
        return User.kid_mode.is_(False)
    chosen_by_kid = select(Follow.follower_id).where(Follow.followee_id == viewer_id)
    return or_(User.kid_mode.is_(False), User.id == viewer_id, User.id.in_(chosen_by_kid))


# A PGN tag pair of a side's name or rating, e.g. [White "kid_k"] or [BlackElo "1500"]: any spacing, a value with escaped
# quotes (\") - an imported or hand-made PGN is not always written the way the server writes it.
_TAG_VALUE = r'"((?:[^"\\\n]|\\.)*)"'
_SIDE_TAG = re.compile(r'^[ \t]*\[(White|Black)(Elo)?\s+' + _TAG_VALUE + r'\s*\]', re.MULTILINE)
# A PGN tag pair of a side's name only, with the name captured.
_NAME_TAG = re.compile(r'^[ \t]*\[(White|Black)\s+' + _TAG_VALUE + r'\s*\]', re.MULTILINE)


def hide_in_pgn(pgn: str, sides: set[str], names: Iterable[str] = ()) -> str:
    """
    The PGN with the name and rating of the given sides ("white", "black") replaced by "?" - the PGN standard's
    "unknown" - so a stranger downloading a game against a child learns neither who the child is nor their rating. A
    side whose name header is one of `names` is hidden too: a stored PGN whose headers do not follow the colours of the
    games table (an old or imported record) still does not show the child.
    """
    named = set(names)
    hide = set(sides) | {match.group(1).lower() for match in _NAME_TAG.finditer(pgn) if match.group(2) in named}
    if not hide:
        return pgn

    def replace(match: re.Match[str]) -> str:
        color, elo = match.group(1), match.group(2) or ""
        return f'[{color}{elo} "?"]' if color.lower() in hide else match.group(0)

    return _SIDE_TAG.sub(replace, pgn)


def ensure_not_kid(user: User | None, code: str) -> None:
    """A DomainError with the given code when the player is in kid mode (a section closed to kids)."""
    if is_kid(user):
        raise DomainError(code)


def enable(user: User, guardian_code_hash: str | None) -> None:
    """
    Turns kid mode on. With a guardian code, only that code turns it off later (the caller passes the code already
    hashed, like a password - security.hash_password, off the event loop). Turning it on again with a new code replaces
    the old one; without a code the old one is kept.
    """
    user.kid_mode = True
    if guardian_code_hash:
        user.kid_guardian_hash = guardian_code_hash


def set_guardian_code(user: User, guardian_code_hash: str) -> None:
    """
    A new guardian code from the guardian's e-mail link (task 41.11, src/services/email_links.py): the code is replaced
    and kid mode stays on (the forgotten code must not be a way out of it). The caller passes it hashed and commits.
    """
    user.kid_mode = True
    user.kid_guardian_hash = guardian_code_hash


def disable(user: User) -> None:
    """Turns kid mode off and forgets the guardian code (the caller has already checked the code or the password)."""
    user.kid_mode = False
    user.kid_guardian_hash = None
