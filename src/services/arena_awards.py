# --- FILE: src/services/arena_awards.py ---
"""
Arena awards (task 33.5, task 10 of the owner's plan of 18.11). When the results of an arena or Swiss are final
(arena.status == "finished": time is up and all games are finished; for a Swiss, the last round has been played), the top three
of the
results table (arena.ranked) receive podium places — table arena_awards, notification "arena_podium" to each winner.
A place goes only to a player who has played at least one game. Each arena division has its own table and its own winners.

From the arena_awards records the profile trophies (gold, silver, bronze) and the "arena podium" and
"arena winner" achievements are computed (src/services/achievements.py). Awards are handed out by the scheduled task
arena_awards
(src/worker/tasks.py, schedule — beat_schedule in celery_app.py); an arena is checked until LOOKBACK has passed after its
announced end, and awarded once (an arena that already has records is skipped). place_of is the player's place from
the same records: the arena page uses it to show the podium celebration. When a moderator marks a player for unfair
play, or clears the mark, the podiums of that player's finished arenas are written again (revise_for_player, task 41.5).

Both writers lock the arena row (task 39.112): award_finished one arena at a time, re-reading the awards under the lock
and committing each arena; revise_for_player every arena of the player that has awards or may get them. So a decision
either sees the podium award_finished committed and rewrites it, or holds the arena until it commits, and award_finished
then reads the table with the mark in it - a cheater never stays on a podium written in the moment of the decision. Two
award_finished runs at once award an arena once: the second finds the first's awards under the lock.
"""

from collections.abc import Sequence
from datetime import UTC, datetime, timedelta

from sqlalchemy import ColumnElement, and_, delete, exists, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from src.models.arena import Arena, ArenaAward, ArenaPlayer
from src.services import arena as arena_service
from src.services import notifications
from src.services.rating import classify_time_control

# How many places are awarded.
PODIUM = 3
# How long after the announced end an arena is still checked: an unfinished game could delay the results.
LOOKBACK = timedelta(days=3)
# Profile trophy keys by place (arena_awards.place is stored as a string).
MEDALS = {"1": "gold", "2": "silver", "3": "bronze"}


def _may_be_awarded(now: datetime) -> tuple[ColumnElement[bool], ...]:
    """The arenas award_finished awards, now or once they end: the site's individual arenas still in the look-back."""
    return (
        Arena.ends_at > now - LOOKBACK,
        Arena.format != "match",  # conference match is a team format: no trophies for an individual place in it
        arena_service.site_arena(),  # the site's trophies: a custom tournament (sprint 47) would let friends farm them
    )


async def _lock(db: AsyncSession, arena_ids: Sequence[int]) -> Sequence[Arena]:
    """Locks the arena rows in id order (the order every writer of this module takes) and reads them afresh."""
    return (await db.execute(select(Arena).where(Arena.id.in_(arena_ids)).order_by(Arena.id).with_for_update()
                             .execution_options(populate_existing=True))).scalars().all()


async def award_finished(db: AsyncSession, now: datetime | None = None) -> int:
    """
    Awards all arenas with final results that have not been awarded yet; returns the number of new awards. Each arena
    is locked, checked again under the lock (another run, or a decision's revise_for_player, may have written it since
    the list was read) and committed on its own, so the lock is held for one arena only.
    """
    now = now or datetime.now(UTC)
    candidates = (await db.execute(select(Arena).where(
        or_(Arena.ends_at <= now, Arena.finished_at.is_not(None)), *_may_be_awarded(now),
        ~exists().where(ArenaAward.arena_id == Arena.id)).order_by(Arena.id))).scalars().all()
    finished_ids = [arena.id for arena in candidates
                    if arena_service.status(arena, now, await arena_service.open_games(db, arena.id)) == "finished"]
    added = 0
    for arena_id in finished_ids:  # only these are locked: an arena whose games still run is left alone
        locked = await _lock(db, [arena_id])
        awarded = await db.scalar(select(exists().where(ArenaAward.arena_id == arena_id)))
        if locked and not awarded:
            added += await _award(db, locked[0], {})
        await db.commit()  # writes the podium, or only ends the lock
    return added


async def _award(db: AsyncSession, arena: Arena, before: dict[int, str]) -> int:
    """
    Writes the podium of a finished arena from its ranked table; a player whose place is new or changed (against
    before: user id -> place) gets the arena_podium notification. Returns the number of places written.
    """
    category = classify_time_control(arena.base_time_ms, arena.increment_ms)
    # Places and their cups go to people only (task 41.36, owner decision 06.12.2026): house bots play in the table, but
    # the podium is taken by the best humans.
    ranked_rows = await arena_service.ranked(db, arena.id)
    bots = await arena_service.bot_ids(db, [p.user_id for p, _, _ in ranked_rows])
    winners = [p for p, _, _ in ranked_rows if p.games > 0 and p.user_id not in bots][:PODIUM]
    for place, player in enumerate(winners, 1):
        db.add(ArenaAward(arena_id=arena.id, place=str(place), user_id=player.user_id, category=category))
        if before.get(player.user_id) != str(place):
            await notifications.record(db, player.user_id, "arena_podium",
                                       {"arena_id": arena.id, "place": place, "category": category}, commit=False)
    return len(winners)


async def revise_for_player(db: AsyncSession, user_id: int) -> int:
    """
    Re-awards the finished arenas this player took part in, after a moderator marked them for unfair play or cleared
    the mark (task 41.5): the podium is written again from the ranked table, which leaves marked players out, so the
    others move up (and the profile trophies and the day cups of src/services/player_marks.py follow). Only a player
    whose place is new or changed is notified. Returns how many arenas were revised; the caller commits.

    The arenas are locked first, in id order (task 39.110): two decisions about one player at once - two reports, a
    player already marked (no row update) and without victim games (no ledger lock), so nothing else orders them -
    rewrote one podium side by side, each delete missed the other's new rows and the second insert failed on the award
    keys. The second now waits and rewrites what the first left. A decision locks requests, then users (the ledger),
    then arenas.

    Locked are the arenas with awards and every arena award_finished may award, now or once it ends (task 39.112) - not
    only ended ones: an arena that ends while this decision is open would otherwise be awarded from the table without
    the mark. A podium award_finished is writing right now is not visible yet, so the awards are read again under the
    lock - an arena awarded meanwhile is rewritten, one not awarded yet is held until this decision commits and then
    awarded from the table with the mark in it. The lock is held for the decision's short transaction; a join or a Swiss
    round opening in a running arena of this player waits for it, and so does a lobby game's start (it takes its arena
    row FOR SHARE, task 39.239; its ArenaGame insert waited on the lock before that too); a finish takes no arena row.
    """
    now = datetime.now(UTC)
    arena_ids = (await db.execute(select(ArenaPlayer.arena_id).join(Arena, Arena.id == ArenaPlayer.arena_id).where(
        ArenaPlayer.user_id == user_id, ArenaPlayer.games > 0,
        or_(exists().where(ArenaAward.arena_id == ArenaPlayer.arena_id), and_(*_may_be_awarded(now)))))).scalars().all()
    if not arena_ids:
        return 0
    revised = 0
    for arena in await _lock(db, arena_ids):
        before = {uid: place for uid, place in (await db.execute(
            select(ArenaAward.user_id, ArenaAward.place).where(ArenaAward.arena_id == arena.id))).all()}
        if not before:
            continue  # not awarded yet: award_finished waits on this lock and reads the decision when it commits
        await db.execute(delete(ArenaAward).where(ArenaAward.arena_id == arena.id))
        await _award(db, arena, before)
        revised += 1
    return revised


async def trophies(db: AsyncSession, user_id: int) -> dict[str, int]:
    """Player trophies: {gold, silver, bronze} — the number of first, second and third places in arenas."""
    rows = (await db.execute(select(ArenaAward.place, func.count()).where(ArenaAward.user_id == user_id)
                             .group_by(ArenaAward.place))).all()
    counts = {medal: 0 for medal in MEDALS.values()}
    for place, count in rows:
        counts[MEDALS[place]] = count
    return counts


async def place_of(db: AsyncSession, arena_id: int, user_id: int) -> int | None:
    """The player's podium place in an arena (1-3) from arena_awards; None — not a winner or results not yet final."""
    place = await db.scalar(select(ArenaAward.place).where(ArenaAward.arena_id == arena_id,
                                                          ArenaAward.user_id == user_id))
    return int(place) if place is not None else None
