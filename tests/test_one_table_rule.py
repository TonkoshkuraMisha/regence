"""
One rule for who keeps a place in a table (task 46.1, R-1 of the consistency review of 09.12.2026).
- player_kinds.standing_players(): an open account without the cheater flag - arena places, conference tables, the Cup;
- player_kinds.ranked_players(): the same and not a bot - the rating leaderboard, the season league, puzzle tables,
  the legends week.
The season league filtered bots alone, so a cheater or a closed account kept scoring there while the arena table and the
Cup dropped them; closed accounts kept their place by name in arena standings and the Cup. A guard checks that every
table builder goes through one of the two rules, so a new table cannot forget it. (A child is not excluded: kid mode
masks the row - task 44.5.)
"""

import inspect
from datetime import UTC, datetime, timedelta

from src.models.arena import Arena, ArenaPlayer
from src.models.user import User
from src.services import arena, arena_league, conferences, legends_week, player_kinds, puzzle_leaders

NOVEMBER = datetime(2026, 11, 5, 18, 0, tzinfo=UTC)

# Every function that builds a table of players, and the rule it must apply. A new table goes here.
TABLE_BUILDERS = [
    (arena_league.league, "ranked_players"),
    # 47.3b: the arena table is built by ranked_with_tiebreaks; ranked returns its rows without the tie-break values.
    (arena.ranked_with_tiebreaks, "standing_players"),
    (conferences._counted, "standing_players"),
    (legends_week, "ranked_players"),
    (puzzle_leaders, "ranked_players"),
]


def test_every_table_builder_applies_the_shared_rule():
    for builder, rule in TABLE_BUILDERS:
        assert f"player_kinds.{rule}(" in inspect.getsource(builder), builder


def test_ranked_is_standing_without_bots():
    assert len(player_kinds.ranked_players()) == len(player_kinds.standing_players()) + 1


async def _season_arena(db_session) -> Arena:
    item = Arena(base_time_ms=180_000, increment_ms=2_000, starts_at=NOVEMBER, ends_at=NOVEMBER + timedelta(hours=1))
    db_session.add(item)
    await db_session.commit()
    return item


async def test_a_cheater_or_a_closed_account_leaves_the_season_league_and_the_arena_places(db_session, test_user_1):
    cheater = User(username="league_cheat", hashed_password="x", is_cheater=True)
    closed = User(username="league_closed", hashed_password="x", deletion_requested_at=NOVEMBER)
    db_session.add_all([cheater, closed])
    await db_session.commit()
    item = await _season_arena(db_session)
    db_session.add_all([ArenaPlayer(arena_id=item.id, user_id=u.id, score=s, games=3, rating=1500)
                        for u, s in ((test_user_1, 4), (cheater, 9), (closed, 7))])
    await db_session.commit()

    table = (await arena_league.league(db_session, "blitz", "2026-11"))["table"]
    assert [row["username"] for row in table] == [test_user_1.username]
    places = await arena.ranked(db_session, item.id)
    assert [name for _, name, _ in places] == [test_user_1.username]
