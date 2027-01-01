# --- FILE: src/services/league.py ---
"""
Teams and the seasonal league (task 17.2). A season is a calendar month (UTC). Points are given by finished rated games
between humans from DIFFERENT teams played in the season (the team roster is the current one):

* win: 2 + (opponent's rating - own) / 200, rounded, from 1 to 4 -- a win over a strong opponent is worth more;
* draw: 1, and against an opponent stronger by DRAW_BONUS_GAP or more -- 2;
* loss: 0.

Ratings are at the start of the game (games.white_initial_rating / black_initial_rating); if the rating is not recorded in
the game,
1200 is used. A game belongs to a season by its end time (games.finished_at). There are no points tables: points
are computed from the games table and the current rosters (teams, team_members), so a player's move to another team
carries their season points with them. The computed standing of a season is cached in Redis with the league's version
(TD-36, cached_season_points): a rated game between two teams (game_state._after_finish, note_game_finished) and every
roster change (create_team, join_team, leave_team, the account erasure) raise the version after their commit, and a
standing of an older version is computed again. Redis unavailable - computed on every request, as before the cache. The
season key and its bounds (season_bounds) are also used by the Conference Cup (src/services/conferences.py).
"""

import json
import logging
from datetime import UTC, datetime

from sqlalchemy import ColumnElement, SQLColumnExpression, and_, func, or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from src.core.errors import DomainError
from src.core.types import JsonObject
from src.db import redis as redis_module
from src.models.game import Game, GameStatus
from src.models.game_outcome import FINISHED_RESULTS, GameResult
from src.models.team import Team, TeamMember
from src.models.user import User
from src.services import civility, kid_mode, moderation

logger = logging.getLogger(__name__)

# A draw against an opponent stronger by this many rating points or more brings 2 points instead of 1.
DRAW_BONUS_GAP = 200
# The allowed team name length in characters (after collapsing spaces).
NAME_MIN, NAME_MAX = 3, 30


def win_points(mine: int, opponent: int) -> int:
    """
    League points for a win: 2 plus a point for every 200 points of the opponent's rating advantage (minus -- for one's own
    advantage), within 1 to 4. Rounding is Python's round: exactly a half rounds to even.
    """
    return max(1, min(4, 2 + round((opponent - mine) / 200)))


def draw_points(mine: int, opponent: int) -> int:
    """League points for a draw: 1, and against an opponent stronger by DRAW_BONUS_GAP or more -- 2."""
    return 2 if opponent - mine >= DRAW_BONUS_GAP else 1


# A season key in requests: "YYYY-MM" (season_bounds), the one pattern of every route that takes a season (the team
# league, the legends season, the conferences and the arena league). The years are 1900-2099: "0000-01" and "9999-12"
# matched four digits but have no month bounds (datetime refuses year 0 and 10000), so they were a 500, not a 422.
SEASON_PATTERN = r"^(19|20)\d{2}-(0[1-9]|1[0-2])$"


def season_bounds(season: str | None = None, now: datetime | None = None) -> tuple[str, datetime, datetime]:
    """
    (the key "YYYY-MM", start, end) of the season; by default -- the current month. The start is the first day of the month
    at 00:00 UTC,
    the end is the first day of the next month (not part of the season).
    """
    if season:
        year, month = (int(part) for part in season.split("-"))
    else:
        now = now or datetime.now(UTC)
        year, month = now.year, now.month
    start = datetime(year, month, 1, tzinfo=UTC)
    end = datetime(year + (month == 12), month % 12 + 1, 1, tzinfo=UTC)
    return f"{year:04d}-{month:02d}", start, end


def within_season(moment: SQLColumnExpression[datetime], start: datetime, end: datetime) -> ColumnElement[bool]:
    """
    The one season boundary for a query (task 45.17, B-14): from the start inclusive to the end exclusive, as
    season_bounds defines it. The conference matches used an inclusive BETWEEN, so a match at 00:00 on the 1st belonged
    to two seasons while the Cup counted it in one.
    """
    return and_(moment >= start, moment < end)


async def team_of(db: AsyncSession, user_id: int) -> Team | None:
    """The player's team (a player belongs to at most one) or None."""
    return (await db.execute(
        select(Team).join(TeamMember, TeamMember.team_id == Team.id).where(TeamMember.user_id == user_id)
    )).scalar_one_or_none()


async def create_team(db: AsyncSession, user: User, name: str) -> Team:
    """
    Creates a team: a name from NAME_MIN to NAME_MAX characters, unique case-insensitively, without insults (text_offensive);
    the player must not belong to another team. The creator becomes the owner and the first member. A player in kid mode
    does not create one (team_kid_mode, task 39.162): the name is free text everyone reads in the league table; joining a
    team is open to a child as before.
    """
    kid_mode.ensure_not_kid(user, "team_kid_mode")
    moderation.ensure_may_write(user)   # a team name is read by everyone (task 46.9)
    clean = " ".join(name.split())
    if not NAME_MIN <= len(clean) <= NAME_MAX:
        raise DomainError("team_name_invalid", min=NAME_MIN, max=NAME_MAX)
    if clean.startswith(moderation.HIDDEN_NAME_PREFIX):
        # Reserved for a name a moderator hid ("#17", task 46.2): unique by the row id, so never chosen by a player.
        raise DomainError("name_reserved", prefix=moderation.HIDDEN_NAME_PREFIX)
    # A team name is shown to everyone in the league table: the same insult filter as other public texts (task 39.20).
    civility.refuse_offensive(clean)
    if await team_of(db, user.id) is not None:
        raise DomainError("team_already_member")
    if await db.scalar(select(Team.id).where(func.lower(Team.name) == clean.lower())) is not None:
        raise DomainError("team_name_taken")
    user_id = user.id   # a plain value: a lost race rolls the session back and expires the row
    team = Team(name=clean, owner_id=user_id)
    db.add(team)
    try:
        await db.flush()
        db.add(TeamMember(team_id=team.id, user_id=user_id))
        await db.commit()
    except IntegrityError:
        # A parallel request won between the checks above and this write (a double click, two tabs - task 45.17, B-10):
        # the unique name or the one-team-per-player key refused it. The answer says which, instead of a 500.
        await db.rollback()
        raise DomainError("team_already_member" if await team_of(db, user_id) is not None else "team_name_taken") from None
    await standing_changed()    # the creator's season games now count for the new team
    await db.refresh(team)
    return team


async def join_team(db: AsyncSession, user: User, team_id: int) -> Team:
    """Joining a team; a player who already belongs to any team is refused."""
    user_id = user.id
    team = await db.get(Team, team_id)
    if team is None:
        raise DomainError("team_not_found")
    if await team_of(db, user_id) is not None:
        raise DomainError("team_already_member")
    db.add(TeamMember(team_id=team.id, user_id=user_id))
    try:
        await db.commit()
    except IntegrityError:
        # Lost a race (task 45.17, B-10): a parallel join gave the player a team, or the last member's leave deleted
        # this one (the foreign key) - the matching refusal instead of a 500.
        await db.rollback()
        raise DomainError("team_already_member" if await team_of(db, user_id) is not None else "team_not_found") from None
    await standing_changed()
    return team


async def leave_team(db: AsyncSession, user: User) -> None:
    """
    Leave a team. When the last member leaves, the team is deleted; when the owner leaves, the member who joined earlier than
    the others becomes
    the owner. A player without a team -- refusal team_not_member.
    """
    if not await remove_member(db, user.id):
        raise DomainError("team_not_member")
    await db.commit()
    await standing_changed()


# Reads of a leaving player's team before giving up: the membership can move to another team between the unlocked read
# of its team id and the locks (a leave and a join of the same player at once), and then the read starts over.
LEAVE_ATTEMPTS = 3


async def remove_member(db: AsyncSession, user_id: int) -> bool:
    """
    Takes the player out of their team without committing - leave_team, and the account erasure (task 45.14, which used
    to delete the membership row and leave the team with an erased owner and its name taken forever). The last member
    takes the team with them; an owner hands it to the member who joined earliest. False - the player has no team. The
    caller raises the league's version after its commit (standing_changed), never before it.
    """
    # The team's row is locked first, then the membership (task 39.238, cold audit of 31.12.2026). The membership lock
    # alone (task 45.17, B-10) kept a second leave of the same player from deleting the row twice, but two members
    # leaving at once each saw the other's uncommitted-deleted row as still there: nobody deleted the team (an empty
    # team kept its name forever), or an owner who had left kept the team. Leaves of one team now run one after another,
    # and the second sees the first's commit. FOR UPDATE, not FOR NO KEY UPDATE as the users locks are: the row may be
    # deleted, and FOR UPDATE also holds back a join's insert (its foreign key check takes FOR KEY SHARE on the team), so
    # a join racing the last leave either finds the team gone or is seen as the heir. The team id is read before the
    # lock, so a membership that moved meanwhile is read again.
    for _ in range(LEAVE_ATTEMPTS):
        team_id = await db.scalar(select(TeamMember.team_id).where(TeamMember.user_id == user_id))
        if team_id is None:
            return False
        team = (await db.execute(select(Team).where(Team.id == team_id).with_for_update()
                                 .execution_options(populate_existing=True))).scalar_one_or_none()
        member = (await db.execute(select(TeamMember)
                                   .where(TeamMember.user_id == user_id, TeamMember.team_id == team_id)
                                   .with_for_update().execution_options(populate_existing=True))
                  ).scalar_one_or_none()
        if member is not None:
            break
    else:
        logger.warning("team leave gave up: the membership of user %s kept moving between teams", user_id)
        return False
    await db.delete(member)
    await db.flush()
    rest = (await db.execute(
        select(TeamMember).where(TeamMember.team_id == member.team_id).order_by(TeamMember.joined_at, TeamMember.id)
    )).scalars().first()
    if team is not None:
        if rest is None:
            await db.delete(team)
        elif team.owner_id == user_id:
            team.owner_id = rest.user_id
    # Flushed before the caller reads on: the account erasure re-reads teams under a lock (populate_existing), which
    # would drop an unflushed new owner (src/db/reread_guard.py caught it).
    await db.flush()
    return True


async def season_points(db: AsyncSession, season: str | None = None) -> tuple[str, dict[int, int], dict[int, int]]:
    """
    (season, points by teams, points by players) -- from the season's games between different teams. Finished rated
    games (not simulations) are taken where both players currently belong to teams; games within one team and
    games without an ordinary result are skipped.
    """
    key, start, end = season_bounds(season)
    team_by_user = {uid: tid for uid, tid in (await db.execute(select(TeamMember.user_id, TeamMember.team_id))).all()}
    if not team_by_user:
        return key, {}, {}
    rows = (await db.execute(
        select(Game.white_player_id, Game.black_player_id, Game.result, Game.white_initial_rating,
               Game.black_initial_rating)
        .where(Game.status == GameStatus.COMPLETED, Game.is_rated.is_(True), Game.is_simulation.is_(False),
               Game.finished_at >= start, Game.finished_at < end,
               Game.white_player_id.in_(team_by_user), Game.black_player_id.in_(team_by_user))
    )).all()
    teams: dict[int, int] = {}
    players: dict[int, int] = {}
    for white, black, result, white_rating, black_rating in rows:
        if team_by_user[white] == team_by_user[black] or result not in FINISHED_RESULTS:
            continue
        wr, br = white_rating or 1200, black_rating or 1200
        if result == GameResult.WHITE_WINS:
            earned = {white: win_points(wr, br)}
        elif result == GameResult.BLACK_WINS:
            earned = {black: win_points(br, wr)}
        else:
            earned = {white: draw_points(wr, br), black: draw_points(br, wr)}
        for user_id, value in earned.items():
            players[user_id] = players.get(user_id, 0) + value
            teams[team_by_user[user_id]] = teams.get(team_by_user[user_id], 0) + value
    return key, teams, players


# The cached standing of a season (TD-36): the points of season_points, with the league's version they were computed at.
STANDING_KEY = "league:standing:{season}"
# The league's version: raised after every commit that can change season points (standing_changed).
STANDING_VERSION_KEY = "league:standing_version"
# A backstop for a lost raise - Redis down at that moment, or a process that died between a commit and its raise: no
# cached standing is served longer than this, seconds.
STANDING_TTL_S = 300


async def cached_season_points(db: AsyncSession,
                               season: str | None = None) -> tuple[str, dict[int, int], dict[int, int]]:
    """
    season_points from the season's cached standing when it was computed at the league's current version, otherwise
    computed and stored with the version read before computing (TD-36). A reader that computed before a raise stores
    its standing under the old version, which no later reader accepts, so a raise after a commit is never hidden. An
    empty standing is not stored: a season without games costs little to compute, and the seasons anyone may name must
    not fill Redis, which refuses writes when full (noeviction, docker-compose.prod.yml). Redis unavailable - computed,
    as before the cache; the cache is an optimisation, not a condition of operation.
    """
    key = season_bounds(season)[0]
    cache_key = STANDING_KEY.format(season=key)
    version: str | None = None
    try:
        raw_version, cached = await redis_module.redis_client.mget([STANDING_VERSION_KEY, cache_key])
        version = str(int(raw_version or 0))
        if cached:
            stored = json.loads(cached)
            if stored.get("version") == version:
                return (key, {int(team): points for team, points in stored["teams"]},
                        {int(user): points for user, points in stored["players"]})
    except Exception as exc:
        logger.warning("League standing cache unavailable: %s", exc)
    result = await season_points(db, key)
    _, team_points, player_points = result
    if version is not None and (team_points or player_points):
        standing = {"version": version, "teams": list(team_points.items()), "players": list(player_points.items())}
        try:
            await redis_module.redis_client.set(cache_key, json.dumps(standing), ex=STANDING_TTL_S)
        except Exception as exc:
            logger.warning("League standing cache unavailable: %s", exc)
    return result


async def standing_changed() -> None:
    """
    Raises the league's version after a commit that can change season points (TD-36), so every season's cached standing
    is computed again. Only after the commit: a raise before it could let a reader cache the old points under the new
    version. Redis unavailable - logged; a cached standing then lives out its STANDING_TTL_S.
    """
    try:
        await redis_module.redis_client.incr(STANDING_VERSION_KEY)
    except Exception as exc:
        logger.warning("League standing version not raised: %s", exc)


async def note_game_finished(db: AsyncSession, game_id: int) -> None:
    """
    A rated game has just been recorded (game_state._after_finish, after its commit): when its players belong to two
    different teams, the season points changed (TD-36). A game with a player outside the teams, or within one team,
    changes nothing.
    """
    teams = (await db.execute(
        select(TeamMember.team_id).join(Game, or_(Game.white_player_id == TeamMember.user_id,
                                                  Game.black_player_id == TeamMember.user_id))
        .where(Game.id == game_id)
    )).scalars().all()
    if len(teams) == 2 and teams[0] != teams[1]:
        await standing_changed()


async def table(db: AsyncSession, season: str | None = None) -> JsonObject:
    """The league table for a season: teams by descending points, with the number of members and the place."""
    key, team_points, _ = await cached_season_points(db, season)
    rows = (await db.execute(
        select(Team.id, Team.name, func.count(TeamMember.id)).join(TeamMember, TeamMember.team_id == Team.id)
        .group_by(Team.id, Team.name)
    )).all()
    standings: list[JsonObject] = [
        {"id": tid, "name": name, "members": count, "points": team_points.get(tid, 0)}
        for tid, name, count in sorted(rows, key=lambda r: (-team_points.get(r[0], 0), r[1].lower()))]
    for place, row in enumerate(standings, 1):
        row["place"] = place
    return {"season": key, "teams": standings}


async def team_view(db: AsyncSession, team_id: int, season: str | None = None) -> JsonObject:
    """A team page: the roster by descending season points and the team's total points."""
    team = await db.get(Team, team_id)
    if team is None:
        raise DomainError("team_not_found")
    key, team_points, player_points = await cached_season_points(db, season)
    members = (await db.execute(
        select(User.id, User.username).join(TeamMember, TeamMember.user_id == User.id)
        .where(TeamMember.team_id == team_id).order_by(User.username)
    )).all()
    roster = [{"username": name, "points": player_points.get(uid, 0), "owner": uid == team.owner_id}
              for uid, name in sorted(members, key=lambda m: (-player_points.get(m[0], 0), m[1].lower()))]
    return {"id": team.id, "name": team.name, "season": key, "points": team_points.get(team.id, 0), "members": roster}
