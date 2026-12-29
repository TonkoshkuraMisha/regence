# --- FILE: src/services/opening_explorer.py ---
"""
Opening explorer (task 16.2): moves from a position with statistics from the position index (task 16.1), the opening name
(src/services/openings.py) and master games that passed through the position: from the champions archive and from public
collections of the library (8b, owner's decision of 18.11). A library example carries its marks (pawn structure and
tactical themes, task 27.5) so the client can link to the library search by them.

Duplicates between the archive and the library (the same game is often in both places): two games under one position count as
one if the surnames of both players and the year match. The library game is kept - it has markup and explanations;
the archive one is removed. Library games are not included in the move statistics at all (position_stats holds only site
games and archive games), so a game will not be counted twice.

What people play (task 54.6): when PEOPLE_STATS_PATH names a built aggregate of Lichess rated games
(src/services/people_stats_store.py), the answer also carries the moves people played from the position, with counts and
results, summed over the rating bands and speeds the request picks (a filter of statistics, never a limit on who plays
whom - CLAUDE.md, rule 7). The lookup reads a mapped file, so it runs off the event loop. Off - "people" is null.

The Chess960 explorer (task 54.7): the same answer of what people play, from PEOPLE960_STATS_PATH's aggregate of
Lichess's Chess960 games, for a starting setup (0-959, src/services/chess960.py) and the moves played from it (castling
as "the king takes its own rook", e1h1). The site keeps no index of its own Chess960 games, so this answer has only
people's moves.

Data: move statistics are the position_stats table, games through a position are position_games (both are filled by
src/services/position_index.py from the first 30 plies of each finished game, so there are no statistics deeper);
the games themselves and player names are games and users. Library games are position_library_games and library_games,
visibility is the collections (library_collections.visibility = public). Opening names - src/services/data/openings.tsv.
"""

import asyncio
from collections.abc import Collection

import chess
from sqlalchemy import exists, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import aliased

from src.core.errors import DomainValueError
from src.core.types import JsonObject
from src.models.game import Game
from src.models.library import LibraryAnnotation, LibraryCollection, LibraryGame, LibraryGameCollection
from src.models.position import PositionGame, PositionLibraryGame
from src.models.user import User
from src.services import chess960, library, openings, people_stats, people_stats_store, player_kinds, position_index
from src.services.game_themes import decode as decode_themes

MAX_MOVES = 60  # how many plies of the request are taken into account; the rest are silently dropped
MASTER_GAMES = 12  # how many master games (archive and library together) are shown under a position


def board_after(moves_uci: list[str], start: chess.Board | None = None) -> tuple[chess.Board, list[chess.Move]]:
    """
    Board after a list of UCI moves from `start` (the standard starting position when None; no more than MAX_MOVES plies
    are taken into account); an illegal move is refused with illegal_move.
    """
    board = start if start is not None else chess.Board()
    played = []
    for uci in moves_uci[:MAX_MOVES]:
        try:
            move = chess.Move.from_uci(uci)
        except ValueError:
            raise DomainValueError("illegal_move", move=uci) from None
        if move not in board.legal_moves:
            raise DomainValueError("illegal_move", move=uci)
        board.push(move)
        played.append(move)
    return board, played


async def master_games(db: AsyncSession, board: chess.Board, limit: int = MASTER_GAMES) -> list[JsonObject]:
    """
    Archive games (both players from the archive) that passed through the position: newest by date first, undated ones at
    the end. The position is looked up by the hash position_index.position_key; the year is the first four characters of
    the PGN date.
    """
    white, black = aliased(User), aliased(User)
    rows = (await db.execute(
        select(Game.id, white.username, black.username, Game.pgn_date, Game.result, Game.eco)
        .join(PositionGame, PositionGame.game_id == Game.id)
        .join(white, white.id == Game.white_player_id).join(black, black.id == Game.black_player_id)
        .where(PositionGame.position_hash == position_index.position_key(board),
               *player_kinds.archive_game(white, black))
        .order_by(Game.pgn_date.desc().nulls_last(), Game.id.desc()).limit(limit)
    )).all()
    return [
        {"id": gid, "white": w, "black": b, "year": (date or "")[:4] or None, "result": result, "eco": eco,
         "source": "archive"}
        for gid, w, b, date, result, eco in rows
    ]


def player_key(name: str) -> str:
    """
    Player surname for comparing archive and library games: the part before the comma ("Lasker, Emanuel" -> lasker), otherwise
    the last word; lowercase letters only. An empty name gives an empty string (such a game will match nothing).
    """
    if "," in name:
        base = name.split(",")[0]
    else:
        words = name.split()
        base = words[-1] if words else ""
    return "".join(ch for ch in base.lower() if ch.isalpha())


def _same_game(game: JsonObject) -> tuple[str, str, str] | None:
    """The "same game" marker: surnames of both players and the year; without a year or name there is nothing to compare."""
    white, black, year = player_key(game["white"]), player_key(game["black"]), game.get("year")
    return (white, black, str(year)) if white and black and year else None


def merge_examples(archive: list[JsonObject], library: list[JsonObject], limit: int = MASTER_GAMES) -> list[JsonObject]:
    """
    Games under a position from the archive and the library in one list: an archive game duplicated in the library (the
    same surnames and year - both already passed through this position) is removed from the archive. Sorting - newest by
    year first, undated at the end; with an equal year the library game ranks higher.
    """
    in_library = {key for key in map(_same_game, library) if key}
    merged = [*library, *(g for g in archive if _same_game(g) not in in_library)]
    merged.sort(key=lambda g: (-int(g["year"]) if g.get("year") else 1, g["source"] != "library"))
    return merged[:limit]


async def library_games(db: AsyncSession, board: chess.Board, limit: int = MASTER_GAMES) -> list[JsonObject]:
    """
    Games of public library collections that passed through the position (position_library_games): newest by year
    first. annotated - the game has explanations visible to the player (library_annotations); structure and themes are
    the game's library marks (task 27.5: library_games.structure, library_games.themes), so the explorer can lead to
    "library games with this structure / theme".
    """
    public = exists().where(
        LibraryGameCollection.game_id == LibraryGame.id,
        LibraryCollection.id == LibraryGameCollection.collection_id,
        LibraryCollection.visibility == "public",
    )
    # Explanations the player sees: the same statuses that the game viewer shows (library.PUBLIC_ANNOTATION).
    annotated = exists().where(LibraryAnnotation.game_id == LibraryGame.id,
                               LibraryAnnotation.status.in_(library.PUBLIC_ANNOTATION))
    rows = (await db.execute(
        select(LibraryGame.id, LibraryGame.white, LibraryGame.black, LibraryGame.year, LibraryGame.result,
               LibraryGame.eco, annotated, LibraryGame.structure, LibraryGame.themes)
        .join(PositionLibraryGame, PositionLibraryGame.library_game_id == LibraryGame.id)
        .where(PositionLibraryGame.position_hash == position_index.position_key(board), public)
        .order_by(LibraryGame.year.desc().nulls_last(), LibraryGame.id.desc()).limit(limit)
    )).all()
    return [
        {"id": gid, "white": w, "black": b, "year": str(year) if year else None, "result": result, "eco": eco or None,
         "source": "library", "annotated": bool(has_notes), "structure": structure,
         "themes": decode_themes(themes or "")}
        for gid, w, b, year, result, eco, has_notes, structure, themes in rows
    ]


def people_moves(board: chess.Board, bands: Collection[int] | None = None,
                 speeds: Collection[str] | None = None, variant: str = "Standard") -> JsonObject | None:
    """
    What people play from the position (see the module), or None when the aggregate of `variant` (people_stats.VARIANTS)
    is off. `bands` are indexes of people_stats' rating bands, `speeds` names of people_stats.SPEEDS; None - all.
    """
    stats = people_stats_store.get_people_stats(variant)
    if stats is None:
        return None
    speed_ids = None if speeds is None else {people_stats.SPEEDS.index(speed) for speed in speeds}
    found = stats.moves(board, bands, speed_ids)
    return {
        # The filters' choices, so the client labels them from the one source (rating band edges, speed names).
        "band_edges": list(people_stats.BAND_EDGES),
        "speeds": list(people_stats.SPEEDS),
        "games": sum(move.games for move in found),
        "moves": [{"uci": move.move.uci(), "san": board.san(move.move), "games": move.games,
                   "white_wins": move.white_wins, "draws": move.draws, "black_wins": move.black_wins} for move in found],
    }


async def explore(db: AsyncSession, moves_uci: list[str], bands: Collection[int] | None = None,
                  speeds: Collection[str] | None = None) -> JsonObject:
    """
    Position reference: the opening name, moves from the position with game statistics (the position index), master games
    that passed through it (archive and library without duplicates - merge_examples) and what people play (people_moves,
    filtered by `bands` and `speeds`). For a move the opening is given only if the name changes after it.
    """
    board, played = board_after(moves_uci)
    opening = openings.classify_board_line(chess.Board(), played)
    stats = await position_index.moves_from(db, board)
    moves = []
    for stat in stats:
        move = chess.Move.from_uci(stat.move_uci)
        if move not in board.legal_moves:
            continue  # hash collision - there is no such move in the position
        after = openings.classify_board_line(chess.Board(), [*played, move])
        moves.append({
            "uci": stat.move_uci, "san": board.san(move), "games": stat.games, "white_wins": stat.white_wins,
            "draws": stat.draws, "black_wins": stat.black_wins,
            "opening": {"eco": after.eco, "name": after.name} if after and after != opening else None,
        })
    return {
        "fen": board.fen(),
        "opening": {"eco": opening.eco, "name": opening.name} if opening else None,
        "moves": moves,
        "games": merge_examples(await master_games(db, board), await library_games(db, board)),
        "people": await asyncio.to_thread(people_moves, board.copy(stack=False), bands, speeds),
    }


async def explore_chess960(number: int, moves_uci: list[str], bands: Collection[int] | None = None,
                           speeds: Collection[str] | None = None) -> JsonObject:
    """
    The Chess960 explorer (see the module): the position after `moves_uci` from setup `number` and what people play from
    it. A setup outside 0-959 is chess960_bad_position, an illegal move illegal_move.
    """
    board, _ = board_after(moves_uci, chess960.start_board(number))
    return {
        "number": number,
        "fen": board.fen(),
        "people": await asyncio.to_thread(people_moves, board.copy(stack=False), bands, speeds, "Chess960"),
    }
