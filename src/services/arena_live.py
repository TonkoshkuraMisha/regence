"""
The arena page beside the table (task 48.34, owner request 26.12.2026): when a player finishes a game and looks at the
standings, the page shows the top boards of the tournament live, and a click on a player opens their results here.

Top boards (top_boards): the games of this arena in progress (arena_games rows without a result), ordered by the rule
rank_boards - the leader's game first: the better of the two players' arena scores (arena_players.score), then their sum,
then the older game - at most TOP_BOARDS of them. Each board is read from the live game state in Redis
(GameStateManager.get_game_state: the position, the last move, both clocks at this moment - game_state.live_clock_ms -
and the state version), the players from users and arena_players (the arena score). The database reads end before the
game states are read (session.end_reads), so a poll does not hold a pool connection over Redis. The page polls it
(frontend ArenaTopBoards BOARDS_POLL_MS, with its own request limit RATE_LIMIT_ARENA_BOARDS): the WebSocket watches
one game per player (connection_manager.add_spectator), so several small boards are read over HTTP, and a click opens the
game on the main board, where the spectator gets it live.

Who sees which board - the rules of watching a game (src/api/websockets.py, spectate_game): a game with a child the
viewer may not see (kid_mode.hidden_kids, task 44.4) and a game with a player the viewer has a block with
(contact_rules.blocked_among, task 45.16) are not on the viewer's boards at all, the next game takes the place - the same
games the main board would refuse to show.

A player's results (player_games): every game of this player in this arena, oldest first (the order of the table's score
line, arena_results.score_sheets): the opponent, the colour, the outcome for the player (None - in progress), the points
the game brought them and their berserk. The opponent's name is under "username", so kid_mode.mask_hidden_players hides
a child the viewer may not see as on the table; a child the viewer may not see is no one to ask about
(arena_player_not_found, the same answer as a name that did not play here).
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass

from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from src.core.errors import DomainError
from src.core.types import JsonObject
from src.db.session import end_reads
from src.models.arena import ArenaGame, ArenaPlayer
from src.models.user import User
from src.services import contact_rules, kid_mode
from src.services.game_state import live_clock_ms, state_manager

# How many boards the page shows at most: the leaders' games, small enough to fit beside the chat.
TOP_BOARDS = 3


@dataclass(frozen=True)
class LiveGame:
    """An arena game in progress: its game id and its two players."""
    game_id: int
    white_id: int
    black_id: int


def rank_boards(games: Iterable[LiveGame], scores: dict[int, int], limit: int = TOP_BOARDS) -> list[LiveGame]:
    """
    The top boards in order: the game of the best-placed player first - the higher of the two players' arena scores,
    then the sum of both, then the older game (the smaller game id) - at most `limit`. A player without a score counts 0.
    """
    def key(game: LiveGame) -> tuple[int, int, int]:
        white, black = scores.get(game.white_id, 0), scores.get(game.black_id, 0)
        return -max(white, black), -(white + black), game.game_id

    return sorted(games, key=key)[:limit]


def outcome_for(result: str | None, white: bool) -> str | None:
    """A game's result seen by one side: "win", "draw", "loss"; None - the game is in progress (no result yet)."""
    if result is None:
        return None
    if result == "1/2-1/2":
        return "draw"
    return "win" if (result == "1-0") == white else "loss"


async def _visible(db: AsyncSession, viewer_id: int | None, games: list[LiveGame]) -> list[LiveGame]:
    """The games this viewer may watch: no child hidden from them, no player they have a block with."""
    players = {uid for game in games for uid in (game.white_id, game.black_id)}
    hidden = await kid_mode.hidden_kids(db, viewer_id, players)
    blocked = await contact_rules.blocked_among(db, viewer_id, players) if viewer_id is not None else set()
    unseen = hidden | blocked
    return [game for game in games if game.white_id not in unseen and game.black_id not in unseen]


async def top_boards(db: AsyncSession, arena_id: int, viewer_id: int | None) -> list[JsonObject]:
    """The arena's top boards for this viewer, best first (see the module docstring)."""
    rows = (await db.execute(select(ArenaGame.game_id, ArenaGame.white_id, ArenaGame.black_id).where(
        ArenaGame.arena_id == arena_id, ArenaGame.result.is_(None)))).tuples().all()
    games = await _visible(db, viewer_id, [LiveGame(int(g), int(w), int(b)) for g, w, b in rows])
    if not games:
        return []
    players = {uid for game in games for uid in (game.white_id, game.black_id)}
    scores = {int(uid): int(score or 0) for uid, score in (await db.execute(
        select(ArenaPlayer.user_id, ArenaPlayer.score).where(
            ArenaPlayer.arena_id == arena_id, ArenaPlayer.user_id.in_(players)))).tuples().all()}
    ranked = rank_boards(games, scores, limit=len(games))
    users = {int(uid): (name, bool(bot)) for uid, name, bot in (await db.execute(
        select(User.id, User.username, User.is_bot).where(User.id.in_(players)))).tuples().all()}
    await end_reads(db)     # the pool connection is not held while the game states are read from Redis
    now_ms = state_manager.clock.now_ms()   # the injected clock (ADR-002), as every clock read
    boards: list[JsonObject] = []
    for game in ranked:
        if len(boards) == TOP_BOARDS:
            break
        state = await state_manager.get_game_state(game.game_id, recover=False)
        if not state or state.get("status") != "in_progress" or not state.get("board_fen"):
            continue    # finished a moment ago: the next game takes the place
        fen = str(state["board_fen"])
        moves = str(state.get("moves_uci") or "").split()

        sides = {color: {"username": users.get(uid, ("", False))[0], "bot": users.get(uid, ("", False))[1],
                         "score": scores.get(uid, 0),
                         "time_ms": max(0, live_clock_ms(state, color, now_ms))}
                 for color, uid in (("white", game.white_id), ("black", game.black_id))}
        boards.append({"game_id": game.game_id, "fen": fen, "last_move": moves[-1] if moves else None,
                       "turn": "black" if fen.split(" ")[1:2] == ["b"] else "white",
                       "state_version": int(state.get("state_version", 0)), **sides})
    return boards


async def player_games(db: AsyncSession, arena_id: int, username: str, viewer_id: int | None) -> JsonObject:
    """
    One player's games in this arena for this viewer (see the module docstring): {"username", "games": [...]}, each game
    with the opponent ("username", "rating", "bot"), the player's colour, outcome, points and berserk, and the game id
    (its page /game/{id}). arena_player_not_found - nobody of that name plays here, or a child hidden from the viewer.
    """
    player = (await db.execute(select(User.id, User.username).join(
        ArenaPlayer, (ArenaPlayer.user_id == User.id) & (ArenaPlayer.arena_id == arena_id)).where(
        func.lower(User.username) == username.lower()))).first()
    if player is None or await kid_mode.hidden_kids(db, viewer_id, (int(player[0]),)):
        raise DomainError("arena_player_not_found")
    user_id, name = int(player[0]), str(player[1])
    rows = (await db.execute(select(ArenaGame).where(
        ArenaGame.arena_id == arena_id, or_(ArenaGame.white_id == user_id, ArenaGame.black_id == user_id),
    ).order_by(ArenaGame.id))).scalars().all()
    opponents = {row.black_id if row.white_id == user_id else row.white_id for row in rows}
    names = {int(uid): (uname, bool(bot)) for uid, uname, bot in (await db.execute(
        select(User.id, User.username, User.is_bot).where(User.id.in_(opponents)))).tuples().all()} if opponents else {}
    ratings = {int(uid): int(rating or 0) for uid, rating in (await db.execute(
        select(ArenaPlayer.user_id, ArenaPlayer.rating).where(
            ArenaPlayer.arena_id == arena_id, ArenaPlayer.user_id.in_(opponents)))).tuples().all()} if opponents else {}
    games: list[JsonObject] = []
    for row in rows:
        white = row.white_id == user_id
        opponent = row.black_id if white else row.white_id
        opponent_name, bot = names.get(opponent, ("", False))
        games.append({"game_id": row.game_id, "color": "white" if white else "black",
                      "outcome": outcome_for(row.result, white),
                      "points": row.white_points if white else row.black_points,
                      "berserk": row.white_berserk if white else row.black_berserk,
                      "opponent": {"username": opponent_name, "rating": ratings.get(opponent), "bot": bot}})
    return await kid_mode.mask_hidden_players(db, viewer_id, {"username": name, "games": games})
