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
  written to (dm_closed, the same answer as a closed setting); the whole /messages section answers dm_kid_mode; an
  earlier conversation with a child leaves the list and unread count of a player the child does not follow (task 39.163);
- the feed (src/services/feed.py, src/api/feed.py): no posts, comments or likes (feed_kid_mode); the player's own posts
  and comments are not shown to others while the mode is on;
- the shared study room (src/api/study.py): the chat is refused (chat_kid_mode) and not shown; the host's question text
  only from a host the child follows (otherwise text_hidden); a child's name in the room masked as in the tables below;
- the tournament chat (src/api/arenas.py, arena_chat.py): a child neither reads (an empty chat with kid_mode) nor
  writes (arena_chat_kid_mode); a hidden child's name in it is masked as in the tables below;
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
- clubs and teams (task 39.162, src/services/clubs.py, league.py): a child does not lead a club - opening one, changing
  its name or description and giving homework are refused (club_kid_mode) - nor create a team (team_kid_mode): their
  names and texts are read by strangers; joining a club (with the guardian's consent) or a team stays open. A coach whose
  kid mode was turned on after the club was opened is hidden like any child: the club leaves the catalogue and has no
  public page, a card names the coach and shows the description, and the club page the homework's title and note, only
  to the players the child follows, and the invite code (and a guardian's confirmation) lets in only them. A player
  whose kid mode is turned on is a child joining again (task 39.165): every club membership waits for the guardian's
  consent (clubs.hold_for_kid_mode), and the guardian's letters go to the confirmed address (clubs.ask_guardian_for_pending);
- attachment cards (task 45.1, src/services/attachments.py): a game or tournament card in a message or a feed post never
  stores a child's name, a child's game in progress cannot be attached by a stranger (live_game_hidden), and a card
  stored earlier hides the child from every reader hidden_kids hides the child from.
- a child's profile (task 44.5, owner decision of 08.12.2026: closed to strangers): the profile and everything under
  /profile/<name> (stats, rating history, games, activity, achievements) answer user_not_found to a viewer the child
  does not follow, exactly as for an unknown name; the site's leaderboard leaves the child out (visible_clause); in the
  finished games of others the child's name and rating are hidden (null in lists, "?" in the PGN headers - hide_in_pgn);
  in the site's tables - arena standings, match boards and podium, the arena league, the legends week, the timed puzzle
  leaders, team rosters and the league, the lobby's open challenges - the child's row stays in its place but anonymous
  (mask_hidden_players: no name or rating, "hidden": true);
- the account itself (task 44.5, step 3): follow, relation, challenge, the messages routes and the player's feed answer
  user_not_found for such a child (src/api/social.py _player), "following" leaves out a child followed before kid mode,
  a correspondence game of the child is unknown while it runs and anonymous after (src/api/correspondence.py), and
  correspondence challenges and simuls name the child nowhere (mask_hidden_players with their name keys).
Playing, puzzles, lessons, tournaments and arenas are unchanged: the openness rule (CLAUDE.md, invariant 7) holds.
"""

from __future__ import annotations

import re
from collections.abc import Iterable, Iterator
from typing import Any

from sqlalchemy import ColumnElement, func, not_, or_, select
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


# The fields of a table row about the player that a hidden child's row loses besides the name.
# A rating, a stable id, a region or anything a rating can be worked out from (an arena performance, a lobby
# challenge's rating bounds) would let a stranger recognise the child across tables. "id" is the player's id in a
# row named by "username" (a correspondence game's white or black); a game's or team's own id sits in a row without it.
_MASKED_FIELDS = ("rating", "user_id", "id", "conference", "performance", "min_rating", "max_rating", "provisional")


# The key a player's name usually has in a payload; its row's hidden mark is "hidden", other keys get "<key>_hidden".
NAME_KEY = "username"


def _name_slots(value: object, keys: frozenset[str]) -> Iterator[tuple[dict[str, Any] | list[Any], Any, str]]:
    """
    Every place inside a JSON-like value that holds a player's name: (container, key or index, the name key) for a
    string under one of `keys`, or for a string item of a list under one of `keys` (like a simul's "entrants").
    """
    if isinstance(value, dict):
        for key, item in value.items():
            if key in keys and isinstance(item, str):
                yield value, key, key
            elif key in keys and isinstance(item, list):
                yield from ((item, i, key) for i, name in enumerate(item) if isinstance(name, str))
            else:
                yield from _name_slots(item, keys)
    elif isinstance(value, list | tuple):
        for item in value:
            yield from _name_slots(item, keys)


async def mask_hidden_players[T](db: AsyncSession, viewer_id: int | None, payload: T,
                                 name_keys: Iterable[str] = (NAME_KEY,), keep: Iterable[str] = ()) -> T:
    """
    A table or view the site shows - arena standings and match boards, leagues, weekly tables, the lobby (task 44.5,
    step 2), correspondence games and challenges, simuls (step 3) - with every name of a child the viewer may not see
    kept in its place but anonymous: the name becomes None; a "username" row also loses the _MASKED_FIELDS (except
    those in `keep` - the lobby keeps "user_id", the handle to accept the challenge by) and gets "hidden" True, another
    key gets "<key>_hidden" True (in a list of names only the name becomes None). Places, scores and totals stay right
    and the client shows "Hidden player". One query for all the names of the payload; changes it in place.
    """
    slots = list(_name_slots(payload, frozenset(name_keys)))
    kept = frozenset(keep)
    names = {container[at].lower() for container, at, _ in slots}
    if not names:
        return payload
    hidden = set((await db.scalars(select(func.lower(User.username)).where(
        func.lower(User.username).in_(names), User.kid_mode.is_(True), not_(visible_clause(viewer_id))))).all())
    for container, at, key in slots:
        if container[at].lower() not in hidden:
            continue
        container[at] = None
        if isinstance(container, dict):
            container["hidden" if key == NAME_KEY else f"{key}_hidden"] = True
            if key == NAME_KEY:
                for field in _MASKED_FIELDS:
                    if field in container and field not in kept:
                        container[field] = None
    return payload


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
