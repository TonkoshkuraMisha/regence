# --- FILE: tests/test_league.py ---
"""Teams and the seasonal league (task 17.2): rating-aware points, season, teams, standings."""

import inspect
from datetime import UTC, datetime
from types import SimpleNamespace

from src.db import redis as redis_module
from src.models.game import Game, GameStatus
from src.models.team import TeamMember
from src.models.user import User
from src.services import account, league
from src.services.game_state import state_manager

API = "/api/v1/teams"


def auth(token: str) -> dict:
    return {"Authorization": f"Bearer {token}"}


def test_points_rules():
    assert league.win_points(1500, 1500) == 2
    assert league.win_points(1500, 1900) == 4          # a win over a stronger player gives more, capped at 4
    assert league.win_points(1900, 1500) == 1          # over a weaker one, at least 1
    assert (league.draw_points(1500, 1700), league.draw_points(1700, 1500)) == (2, 1)


def test_season_bounds():
    key, start, end = league.season_bounds(now=datetime(2026, 12, 15, tzinfo=UTC))
    assert key == "2026-12" and start == datetime(2026, 12, 1, tzinfo=UTC) and end == datetime(2027, 1, 1, tzinfo=UTC)
    assert league.season_bounds("2026-02")[0] == "2026-02"


async def test_teams_and_league_table(client, db_session, token_user_1, token_user_2, test_user_1, test_user_2):
    created = client.post(API, json={"name": "  Kings   of  Rook "}, headers=auth(token_user_1))
    assert created.status_code == 201 and created.json()["name"] == "Kings of Rook"
    again = client.post(API, json={"name": "kings of rook"}, headers=auth(token_user_2))
    assert again.json()["detail"]["code"] == "team_name_taken"
    assert client.post(API, json={"name": "ab"}, headers=auth(token_user_2)).json()["detail"]["code"] == "team_name_invalid"
    other = client.post(API, json={"name": "Pawn Storm"}, headers=auth(token_user_2)).json()
    joined = client.post(f"{API}/{other['id']}/join", headers=auth(token_user_1)).json()
    assert joined["detail"]["code"] == "team_already_member"

    # Two rated games this season between teams and one with a player without a team (does not count).
    third = User(username="lonely", hashed_password="x")
    db_session.add(third)
    await db_session.flush()
    now = datetime.now(UTC)
    games = [Game(white_player_id=white.id, black_player_id=black.id, status=GameStatus.COMPLETED, is_rated=True,
                  result=result, white_initial_rating=wr, black_initial_rating=br, finished_at=now)
             for white, black, result, wr, br in ((test_user_1, test_user_2, "1-0", 1500, 1900),
                                                  (test_user_2, test_user_1, "1/2-1/2", 1900, 1500),
                                                  (test_user_1, third, "1-0", 1500, 1500))]
    db_session.add_all(games)
    await db_session.commit()
    # Written straight to the table, so each game gets what game_state._after_finish does after recording one (TD-36).
    for recorded in games:
        await league.note_game_finished(db_session, recorded.id)

    table = client.get(f"{API}/league").json()
    rows = [(t["name"], t["points"], t["place"]) for t in table["teams"]]
    assert rows == [("Kings of Rook", 4 + 2, 1), ("Pawn Storm", 1, 2)]
    mine = client.get(f"{API}/mine", headers=auth(token_user_1)).json()["team"]
    assert mine["members"] == [{"username": "player1", "points": 6, "owner": True}]


async def test_join_leave_and_ownership(client, token_user_1, token_user_2):
    team = client.post(API, json={"name": "Endgame Club"}, headers=auth(token_user_1)).json()
    joined = client.post(f"{API}/{team['id']}/join", headers=auth(token_user_2)).json()
    assert {m["username"] for m in joined["members"]} == {"player1", "player2"}
    assert client.post(f"{API}/leave", headers=auth(token_user_1)).json() == {"team": None}
    after = client.get(f"{API}/{team['id']}").json()
    assert after["members"] == [{"username": "player2", "points": 0, "owner": True}]   # ownership transferred
    client.post(f"{API}/leave", headers=auth(token_user_2))
    assert client.get(f"{API}/{team['id']}").status_code == 404                    # the last member left: no team
    assert client.post(f"{API}/leave", headers=auth(token_user_2)).json()["detail"]["code"] == "team_not_member"


def test_a_team_name_passes_the_insult_filter(client, token_user_1):
    """Task 39.20: a team name is public in the league table - the same filter as every public text."""
    refused = client.post(API, json={"name": "Idiot squad"}, headers={"Authorization": f"Bearer {token_user_1}"})
    assert refused.status_code == 409 and refused.json()["detail"]["code"] == "text_offensive"


# The cached standing (TD-36): served until a game between teams or a roster change raises the league's version.

async def _version() -> int:
    return int(await redis_module.redis_client.get(league.STANDING_VERSION_KEY) or 0)


async def _rated_game_won_by(db_session, winner: User, loser: User) -> None:
    """A rated game recorded through the real finish path (game_state), with its follow-up run inline (conftest)."""
    game = Game(white_player_id=winner.id, black_player_id=loser.id, status=GameStatus.IN_PROGRESS,
                base_time_ms=180000, increment_ms=0, is_rated=True)
    db_session.add(game)
    await db_session.commit()
    await db_session.refresh(game)
    await state_manager.initialize_game(game.id, winner.id, loser.id, 180000, 0)
    await state_manager.finish_game(db_session, game.id, "1-0", termination="resignation")


async def test_the_standing_is_served_from_the_cache_until_the_league_version_rises(
        client, db_session, token_user_1, token_user_2, test_user_1, test_user_2, monkeypatch):
    client.post(API, json={"name": "Kings of Rook"}, headers=auth(token_user_1))
    client.post(API, json={"name": "Pawn Storm"}, headers=auth(token_user_2))
    await _rated_game_won_by(db_session, test_user_1, test_user_2)
    computed: list[str | None] = []
    real = league.season_points

    async def counting(db, season=None):
        computed.append(season)
        return await real(db, season)

    monkeypatch.setattr(league, "season_points", counting)
    first = client.get(f"{API}/league").json()
    assert [t["points"] for t in first["teams"]] == [2, 0] and len(computed) == 1
    assert client.get(f"{API}/league").json() == first and len(computed) == 1   # the second answer is the cached one
    await league.standing_changed()
    assert client.get(f"{API}/league").json() == first and len(computed) == 2   # each raise computes it again
    client.get(f"{API}/league", params={"season": "2026-01"})
    assert computed[-1] == "2026-01"                                             # another season has its own standing


async def test_a_rated_game_between_two_teams_shows_in_the_table_at_once(
        client, db_session, token_user_1, token_user_2, test_user_1, test_user_2):
    kings = client.post(API, json={"name": "Kings of Rook"}, headers=auth(token_user_1)).json()
    client.post(API, json={"name": "Pawn Storm"}, headers=auth(token_user_2))
    await _rated_game_won_by(db_session, test_user_1, test_user_2)
    cached = client.get(f"{API}/league").json()
    assert [(t["name"], t["points"]) for t in cached["teams"]] == [("Kings of Rook", 2), ("Pawn Storm", 0)]
    loner = User(username="lonely", hashed_password="x")
    db_session.add(loner)
    await db_session.commit()

    before = await _version()
    await _rated_game_won_by(db_session, test_user_1, loner)              # a player outside the teams: nothing changes
    assert await _version() == before
    db_session.add(TeamMember(team_id=kings["id"], user_id=loner.id))
    await db_session.commit()
    await _rated_game_won_by(db_session, test_user_1, loner)              # nor a game within one team
    assert await _version() == before
    await _rated_game_won_by(db_session, test_user_2, test_user_1)        # a game between teams: the cached one goes
    assert await _version() == before + 1
    table = client.get(f"{API}/league").json()
    assert table != cached and {t["name"]: t["points"] for t in table["teams"]}["Pawn Storm"] > 0
    assert client.get(f"{API}/league").json() == table                     # and served from the cache again


async def test_every_roster_change_raises_the_version_after_its_commit(
        client, db_session, token_user_1, token_user_2, test_user_2):
    team = client.post(API, json={"name": "Endgame Club"}, headers=auth(token_user_1)).json()
    created = await _version()
    assert created >= 1
    client.post(f"{API}/{team['id']}/join", headers=auth(token_user_2))
    joined = await _version()
    assert joined == created + 1
    client.post(f"{API}/leave", headers=auth(token_user_2))
    left = await _version()
    assert left == joined + 1
    refused = client.post(f"{API}/leave", headers=auth(token_user_2))     # no team: refused, nothing committed
    assert refused.json()["detail"]["code"] == "team_not_member" and await _version() == left
    await account.anonymise(db_session, test_user_2)                       # the account erasure leaves the team too
    assert await _version() == left + 1


async def test_with_redis_down_the_table_is_computed_as_before(client, token_user_1, monkeypatch):
    async def down(*_args, **_kwargs):
        raise ConnectionError("redis is down")

    monkeypatch.setattr(league, "redis_module", SimpleNamespace(redis_client=SimpleNamespace(mget=down, set=down, incr=down)))
    created = client.post(API, json={"name": "Kings of Rook"}, headers=auth(token_user_1))
    assert created.status_code == 201                                      # a lost raise never fails the commit
    table = client.get(f"{API}/league").json()
    assert [(t["name"], t["points"]) for t in table["teams"]] == [("Kings of Rook", 0)]


async def test_a_failed_standing_refresh_is_logged_and_the_rest_of_the_follow_up_runs(
        db_session, test_user_1, test_user_2, monkeypatch, caplog):
    async def broken(_db, _game_id):
        raise RuntimeError("league unavailable")

    evaluated: list[int] = []

    async def evaluate(_db, game_id):
        evaluated.append(game_id)

    monkeypatch.setattr(league, "note_game_finished", broken)
    monkeypatch.setattr("src.services.game_state.evaluate_game_telemetry", evaluate)
    await _rated_game_won_by(db_session, test_user_1, test_user_2)
    assert len(evaluated) == 1 and "League standing refresh failed" in caplog.text   # the anti-cheat still ran


async def test_an_empty_season_is_computed_and_never_stored(client, token_user_1):
    client.post(API, json={"name": "Kings of Rook"}, headers=auth(token_user_1))
    for season in ("2026-01", "2031-07"):                                  # any season a guest may name
        assert client.get(f"{API}/league", params={"season": season}).json()["teams"][0]["points"] == 0
        assert await redis_module.redis_client.get(league.STANDING_KEY.format(season=season)) is None


def test_every_raise_follows_its_last_commit():
    """
    A raise before the commit could let a reader cache the old points under the new version (TD-36). The in-memory
    Redis of the tests cannot show that order, so the writers' source pins it: the raise comes after the last commit.
    """
    for writer in (league.create_team, league.join_team, league.leave_team, account.anonymise):
        source = inspect.getsource(writer)
        assert 0 <= source.rfind("db.commit()") < source.find("standing_changed()"), writer.__name__
