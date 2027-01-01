"""
The rating ledger service (task 35.4): records every rating change as a row of rating_history and compensates the
victims of a cheater.

- record_side: one player's row - a tournament game against a bot (src/api/bots.py), which has no bot side (task 46.7).
- record_forfeit: one player's row for a tournament game with bots lost without a game record - a confirmed restart of
  a started game or a withdrawal with one (src/services/tournaments.py; cold audit 16.12.2026, item 5): kind "forfeit",
  the tournament game instead of a game.
- record_game: the two rows of a finished rated game, added to the session of finish_game (src/services/game_state.py)
  so they commit in the same transaction as the result and the new ratings; UNIQUE(game_id, user_id, kind) refuses a
  second application.
- compensate_cheater_victims: when a moderator marks a player as a cheater (src/services/moderation.py), every opponent
  who lost rating to that player in a rated game gets the lost points back - a "compensation" row and the same change of
  the current rating. Idempotent: a game already compensated for that opponent is skipped - read after the players are
  locked, so two decisions about one player at once give back once and both succeed (task 39.107); the unique key
  refuses a duplicate anyway. History is never rewritten; a later appeal that clears the player does not take
  compensations back (owner decision 7.5: a false ban must not harm the victims twice). It returns the refunds summed per
  opponent and rating category, so the caller can tell each opponent (task 46.6: a rating that changes without a word is
  a silent rule).
Pure arithmetic only; the caller commits.
"""

import itertools
from dataclasses import dataclass

from sqlalchemy import and_, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from src.models.game import Game, GameStatus
from src.models.rating_history import RatingHistory
from src.models.user import RatingCategory, User
from src.services.rating import classify_time_control

# Ids per IN list (task 39.212): asyncpg takes at most 32767 bind parameters a statement, and a cheater of several years
# can have more rated games, or opponents, than that. Chunks of this size stay far below it.
IN_CHUNK = 5000


def record_side(db: AsyncSession, game_id: int, user_id: int, category: str, before: int,
                delta: int) -> None:
    """
    Adds the ledger row of one player's rating change by a game to the session - a game against a bot in a tournament
    has only the player's side (task 46.7: the rating chart reads its games and this ledger).
    """
    db.add(RatingHistory(game_id=game_id, user_id=user_id, kind="game", category=category,
                         rating_before=before, rating_after=before + delta, delta=delta))


def record_forfeit(db: AsyncSession, tournament_game_id: int, user_id: int, category: str, before: int,
                   delta: int) -> None:
    """
    Adds the ledger row of a forfeit in a tournament with bots: no game row exists, so the row names the tournament
    game; UNIQUE(tournament_game_id, user_id, kind) refuses a second one.
    """
    db.add(RatingHistory(tournament_game_id=tournament_game_id, user_id=user_id, kind="forfeit", category=category,
                         rating_before=before, rating_after=before + delta, delta=delta))


def record_game(db: AsyncSession, game: Game, category: RatingCategory,
                white_before: int, white_delta: int, black_before: int, black_delta: int) -> None:
    """Adds the ledger rows of a finished rated game to the session (finish_game commits them with the result)."""
    for user_id, before, delta in ((game.white_player_id, white_before, white_delta),
                                   (game.black_player_id, black_before, black_delta)):
        record_side(db, game.id, user_id, category, before, delta)


@dataclass(frozen=True)
class Refund:
    """The rating points one opponent got back in one category by one compensation run."""
    user_id: int
    username: str
    category: str
    points: int


async def compensate_cheater_victims(db: AsyncSession, cheater_id: int) -> list[Refund]:
    """
    Gives back the rating every opponent lost in rated games against cheater_id (see the module description).
    Returns the refunds added now, one per opponent and category (empty when there was nothing left to give back);
    the caller commits.
    """
    games = (await db.execute(select(Game).where(
        Game.status == GameStatus.COMPLETED,
        Game.is_rated.is_(True),
        or_(
            and_(Game.white_player_id == cheater_id, Game.black_rating_delta < 0),
            and_(Game.black_player_id == cheater_id, Game.white_rating_delta < 0),
        ),
    ).order_by(Game.id))).scalars().all()
    if not games:
        return []

    def victim_of(game: Game) -> int:
        return game.black_player_id if game.white_player_id == cheater_id else game.white_player_id

    # The cheater and every victim are locked at once, in id order - the order finish_game locks players in - so a game
    # finishing meanwhile cannot deadlock with this transaction (review 2, C-07). The caller writes nothing about these
    # players before this call (moderation.resolve sets the mark after it). FOR NO KEY UPDATE, like finish_game: it
    # still orders the rating writers, but a foreign key check (an arena award or a notification for a victim, written
    # by another decision) does not wait for it - with FOR UPDATE that closed a cycle with an arena lock (task 39.111).
    # The lock goes in IN_CHUNK pieces of the sorted ids, one after another: still one ascending order overall.
    victim_ids = sorted({victim_of(g) for g in games})
    locked: dict[int, User] = {}
    for chunk in itertools.batched(sorted({*victim_ids, cheater_id}), IN_CHUNK, strict=False):
        locked.update((user.id, user) for user in (await db.execute(
            select(User).where(User.id.in_(chunk)).order_by(User.id).with_for_update(key_share=True)
            .execution_options(populate_existing=True))).scalars())
    victims = {uid: locked[uid] for uid in victim_ids if uid in locked}
    # Read after the lock (task 39.107): a second decision about the same player waits on it and then sees the rows the
    # first committed. Read before it, the second added the same rows and failed on the unique key - a 500.
    done: set[tuple[int | None, int]] = set()
    for chunk in itertools.batched([g.id for g in games], IN_CHUNK, strict=False):
        done.update((game_id, user_id) for game_id, user_id in (await db.execute(
            select(RatingHistory.game_id, RatingHistory.user_id).where(
                RatingHistory.kind == "compensation", RatingHistory.game_id.in_(chunk))
        )).all())

    added: dict[tuple[int, str], int] = {}
    for game in games:
        victim_id = victim_of(game)
        lost = game.black_rating_delta if game.white_player_id == cheater_id else game.white_rating_delta
        if (game.id, victim_id) in done or not lost:
            continue
        victim = victims.get(victim_id)
        if victim is None:
            continue
        category = classify_time_control(game.base_time_ms, game.increment_ms)
        before = victim.rating_for(category)
        refund = -lost
        setattr(victim, f"{category}_rating", before + refund)
        db.add(RatingHistory(game_id=game.id, user_id=victim_id, kind="compensation", category=category,
                             rating_before=before, rating_after=before + refund, delta=refund))
        added[victim_id, category] = added.get((victim_id, category), 0) + refund
    return [Refund(user_id, victims[user_id].username, category, points) for (user_id, category), points in added.items()]
