# --- FILE: tests/test_conferences.py ---
"""Conferences (task 33.6): countries, choosing a country in the profile, changing it once per season,
arena standings, Conference Cup."""

from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import select

from src.core.config import settings
from src.core.errors import DomainError
from src.models.arena import ARENA_FORMATS, Arena, ArenaPlayer
from src.models.event import Event
from src.models.user import User
from src.services import arena, conferences
from src.services.arena_schedule import CONFERENCE_ZONES

API = "/api/v1/conferences"
NOVEMBER = datetime(2026, 11, 18, 12, 0, tzinfo=UTC)
DECEMBER = datetime(2026, 12, 2, 12, 0, tzinfo=UTC)


def auth(token: str) -> dict:
    return {"Authorization": f"Bearer {token}"}


async def _players(db, count: int, country: str | None, prefix: str) -> list[User]:
    users = [User(username=f"{prefix}{i}", hashed_password="x", country=country) for i in range(count)]
    db.add_all(users)
    await db.commit()
    return users


# --- Country table -------------------------------------------------------------------------------------------


def test_every_country_is_in_exactly_one_conference():
    codes = [code for group in conferences.COUNTRIES.values() for code in group]
    assert len(codes) == len(set(codes)) == 250                                 # 249 ISO 3166-1 codes plus XK (Kosovo)
    assert all(len(code) == 2 and code.isupper() for code in codes)
    assert set(conferences.COUNTRIES) == set(CONFERENCE_ZONES)                  # the same five as in the arena schedule


@pytest.mark.parametrize(("country", "conference"), [
    ("UA", "central"), ("PL", "central"), ("GE", "central"),
    ("FR", "western"), ("US", "western"), ("BR", "western"),
    ("DE", "northern"), ("GB", "northern"), ("NO", "northern"),
    ("IT", "southern"), ("TR", "southern"), ("EG", "southern"), ("ZA", "southern"),
    ("RU", "eastern"), ("BY", "eastern"), ("IN", "eastern"), ("CN", "eastern"), ("AU", "eastern"),
    ("ua", "central"), (None, None), ("ZZ", None), ("", None),
])
def test_conference_of_a_country(country, conference):
    assert conferences.conference_of(country) == conference


# --- Country in the profile ----------------------------------------------------------------------------------


async def test_country_through_the_real_client_path(client, db_session, test_user_1, token_user_1, monkeypatch):
    headers = auth(token_user_1)
    page = client.get(API, headers=headers).json()
    assert page["me"] == {"country": None, "conference": None, "can_change": True}
    assert page["countries"]["UA"] == "central" and len(page["countries"]) == 250
    assert [item["key"] for item in page["conferences"]] == list(CONFERENCE_ZONES)
    assert page["suggested_country"] is None                                    # the address-based suggestion is off
    assert client.get(API).json()["me"] is None                                 # a guest sees the cup without a profile

    # The first choice and a change of country within a conference are free.
    assert client.put(f"{API}/me", json={"country": "ua"}, headers=headers).json() == {
        "country": "UA", "conference": "central", "can_change": True}
    assert client.put(f"{API}/me", json={"country": "PL"}, headers=headers).json()["conference"] == "central"
    me = client.get("/api/v1/profile/me", headers=headers).json()
    assert (me["country"], me["conference"]) == ("PL", "central")

    # Changing conference is allowed once per season: a second attempt in the same month is refused.
    moved = client.put(f"{API}/me", json={"country": "DE"}, headers=headers).json()
    assert moved == {"country": "DE", "conference": "northern", "can_change": False}
    again = client.put(f"{API}/me", json={"country": "IT"}, headers=headers)
    assert again.status_code == 409 and again.json()["detail"]["code"] == "country_change_too_soon"
    assert client.put(f"{API}/me", json={"country": "GB"}, headers=headers).json()["country"] == "GB"   # the same conference

    assert client.put(f"{API}/me", json={"country": "ZZ"}, headers=headers).json()["detail"]["code"] == "country_unknown"
    assert client.put(f"{API}/me", json={"country": "Ukraine"}, headers=headers).status_code == 422
    assert client.put(f"{API}/me", json={"country": "UA"}).status_code == 401

    # A country can always be removed; returning to a conference within the same season is no longer possible.
    assert client.put(f"{API}/me", json={"country": None}, headers=headers).json() == {
        "country": None, "conference": None, "can_change": False}
    assert client.put(f"{API}/me", json={"country": "UA"}, headers=headers).status_code == 409

    # The proxy named the visitor's country - it arrives only as a suggestion.
    monkeypatch.setattr(settings, "COUNTRY_HEADER", "CF-IPCountry")
    assert client.get(API, headers={"CF-IPCountry": "ua"}).json()["suggested_country"] == "UA"
    assert client.get(API, headers={"CF-IPCountry": "T1"}).json()["suggested_country"] is None
    assert (await db_session.get(User, test_user_1.id, populate_existing=True)).country is None


async def test_conference_changes_once_a_season(db_session, test_user_1):
    assert (await conferences.set_country(db_session, test_user_1, "UA", NOVEMBER))["can_change"] is True
    assert (await conferences.set_country(db_session, test_user_1, "US", NOVEMBER))["can_change"] is False
    with pytest.raises(DomainError) as refused:
        await conferences.set_country(db_session, test_user_1, "RU", NOVEMBER)
    assert refused.value.code == "country_change_too_soon"
    assert test_user_1.country == "US"
    # Next season is a new month: changing is possible again.
    assert conferences.membership(test_user_1, DECEMBER)["can_change"] is True
    moved = await conferences.set_country(db_session, test_user_1, "RU", DECEMBER)
    assert moved == {"country": "RU", "conference": "eastern", "can_change": False}
    assert test_user_1.country_season == "2026-12"


# --- Arena standings and the Cup -----------------------------------------------------------------------------


def test_team_score_is_the_sum_of_the_ten_best():
    rows = [("central", score) for score in range(1, 13)] + [("eastern", 30), ("eastern", 0), (None, 99), ("lunar", 50)]
    assert conferences.team_scores(rows) == [
        {"conference": "central", "score": sum(range(3, 13)), "counted": 10, "players": 12},   # 1 and 2 points - not counted
        {"conference": "eastern", "score": 30, "counted": 2, "players": 2},
    ]
    assert conferences.team_scores([("western", 4), ("central", 4)])[0]["conference"] == "central"   # a tie - by order


async def test_arena_remembers_the_conference_at_entry(client, db_session, test_user_1, test_user_2, token_user_1):
    now = datetime.now(UTC)
    item = Arena(base_time_ms=180_000, increment_ms=2_000, starts_at=now - timedelta(minutes=5),
                 ends_at=now + timedelta(minutes=50), conference="western")
    db_session.add(item)
    await db_session.commit()
    await conferences.set_country(db_session, test_user_1, "UA")
    assert client.post(f"/api/v1/arenas/{item.id}/join", headers=auth(token_user_1)).status_code == 200
    await arena.join(db_session, item, test_user_2)                             # no country - no conference

    # A Central player plays in a Western arena: points go to their conference. Changing country later does not
    # alter the standings.
    await conferences.set_country(db_session, test_user_1, "DE")
    rows = {p.user_id: p for p in (await db_session.execute(select(ArenaPlayer))).scalars()}
    assert (rows[test_user_1.id].conference, rows[test_user_2.id].conference) == ("central", None)
    rows[test_user_1.id].score, rows[test_user_2.id].score = 6, 9
    await db_session.commit()
    view = client.get(f"/api/v1/arenas/{item.id}").json()
    assert view["conferences"] == [{"conference": "central", "score": 6, "counted": 1, "players": 1}]
    assert {row["username"]: row["conference"] for row in view["standings"]} == {"player1": "central", "player2": None}


async def test_cup_sums_the_arenas_of_the_season(client, db_session):
    def arena_at(moment: datetime) -> Arena:
        return Arena(base_time_ms=180_000, increment_ms=2_000, starts_at=moment, ends_at=moment + timedelta(hours=1))

    first, second = arena_at(NOVEMBER), arena_at(NOVEMBER + timedelta(days=3))
    october = arena_at(datetime(2026, 10, 30, tzinfo=UTC))
    db_session.add_all([first, second, october])
    central = await _players(db_session, 12, "UA", "c")
    eastern = await _players(db_session, 2, "IN", "e")

    def entry(item: Arena, user: User, score: int) -> ArenaPlayer:
        return ArenaPlayer(arena_id=item.id, user_id=user.id, rating=1500, score=score,
                           conference=conferences.conference_of(user.country))

    db_session.add_all([entry(first, user, 2) for user in central]                # 12 players with 2 points: 10 counted
                       + [entry(first, eastern[0], 7), entry(second, eastern[0], 5), entry(second, eastern[1], 0)]
                       + [entry(october, central[0], 50)])                       # previous season - to its own cup
    await db_session.commit()

    cup = await conferences.cup(db_session, None, NOVEMBER)
    assert (cup["season"], cup["top_players"]) == ("2026-11", 10)
    assert cup["table"] == [
        {"conference": "central", "score": 20, "arenas": 1},
        {"conference": "eastern", "score": 12, "arenas": 2},
        {"conference": "western", "score": 0, "arenas": 0},
        {"conference": "northern", "score": 0, "arenas": 0},
        {"conference": "southern", "score": 0, "arenas": 0},
    ]
    past = client.get(f"{API}?season=2026-10").json()
    assert past["season"] == "2026-10" and past["table"][0] == {"conference": "central", "score": 50, "arenas": 1}
    assert client.get(f"{API}?season=2026-13").status_code == 422


async def test_the_cup_counts_the_site_tournaments_of_every_format_and_no_custom_one(client, db_session, monkeypatch):
    """
    Task 46.7 R-10 (consistency review of 09.12): one season rule, arena.season_arena, for the Cup and the player league.
    The Cup takes the site's arenas, Swisses and conference matches; a custom tournament (sprint 47) - and a division of
    one - adds nothing, as it adds nothing to the league: two friends would farm their country's Cup in it.
    """
    monkeypatch.setattr(conferences, "MIN_CONFERENCE_PLAYERS", 0)

    def tournament(form: str, **extra) -> Arena:
        return Arena(base_time_ms=180_000, increment_ms=2_000, format=form, starts_at=NOVEMBER,
                     ends_at=NOVEMBER + timedelta(hours=1), **extra)

    site = [tournament("arena"), tournament("swiss", rounds=5),
            tournament("match", rounds=2, conference="central", opponent_conference="eastern")]
    custom = tournament("swiss", rounds=5)
    db_session.add_all([*site, custom])
    await db_session.commit()
    division = tournament("swiss", rounds=5, parent_id=custom.id)
    db_session.add(division)
    organiser = (await _players(db_session, 1, "UA", "org"))[0]
    db_session.add(Event(arena_id=custom.id, organizer_id=organiser.id, title="Friends", max_players=2))
    player = (await _players(db_session, 1, "UA", "cupper"))[0]
    db_session.add_all([ArenaPlayer(arena_id=item.id, user_id=player.id, rating=1500, score=score, conference="central")
                        for item, score in ((site[0], 1), (site[1], 2), (site[2], 4), (custom, 100), (division, 1000))])
    await db_session.commit()

    central = next(row for row in (await conferences.cup(db_session, None, NOVEMBER))["table"]
                   if row["conference"] == "central")
    assert central == {"conference": "central", "score": 1 + 2 + 4, "arenas": 3}
    assert set(arena.CUP_FORMATS) == set(ARENA_FORMATS) and arena.LEAGUE_FORMATS == ("arena",)


async def test_only_conferences_with_eight_players_show_in_the_cup(client, db_session):
    """Task 41.14 (owner decision P7): a conference shows once MIN_CONFERENCE_PLAYERS players chose one of its countries."""
    from src.models.user import User
    from src.services import conferences as service

    by_conference: dict[str, list[str]] = {}
    for country, conference in service.CONFERENCE_OF.items():
        by_conference.setdefault(conference, []).append(country)
    full, gathering = sorted(by_conference)[:2]
    players = [User(username=f"conf_full_{i}", hashed_password="pw", country=by_conference[full][i % len(by_conference[full])])
               for i in range(service.MIN_CONFERENCE_PLAYERS)]
    players += [User(username="conf_alone", hashed_password="pw", country=by_conference[gathering][0]),
                User(username="conf_cheater", hashed_password="pw", country=by_conference[gathering][0], is_cheater=True)]
    db_session.add_all(players)
    await db_session.commit()

    counts = await service.players_by_conference(db_session)
    assert counts[full] == service.MIN_CONFERENCE_PLAYERS and counts[gathering] == 1  # a cheater does not count
    assert service.open_conferences(counts) == {full}

    page = client.get("/api/v1/conferences").json()
    assert {row["conference"] for row in page["table"]} <= {full}
    assert all(m["home"] == full and m["guest"] == full for m in page["matches"])
    listed = {c["key"]: c for c in page["conferences"]}
    assert listed[full]["open"] and not listed[gathering]["open"] and listed[gathering]["players"] == 1
    assert page["min_players"] == service.MIN_CONFERENCE_PLAYERS


async def test_the_arena_page_counts_a_conference_match_as_the_conference_page_does(client, db_session):
    """
    Cold audit 23.12.2026, task 39.143: the arena page (match_view) summed every player's points and heads, while the
    conference page (conferences.matches) leaves out a player marked for unfair play and a closed account (_counted) -
    the two pages showed different scores, even different winners, for one match. Both now give the same numbers.
    """
    match = Arena(base_time_ms=300_000, increment_ms=3_000, format="match", rounds=2, conference="central",
                  opponent_conference="eastern", starts_at=NOVEMBER - timedelta(hours=1),
                  ends_at=NOVEMBER + timedelta(hours=1))
    db_session.add(match)
    honest, cheater, closed = (await _players(db_session, 1, "UA", "fair"), await _players(db_session, 1, "UA", "cheat"),
                               await _players(db_session, 1, "UA", "gone"))
    rival = await _players(db_session, 1, "IN", "rival")
    cheater[0].is_cheater = True
    closed[0].deletion_requested_at = NOVEMBER
    db_session.add_all([ArenaPlayer(arena_id=match.id, user_id=user.id, rating=1500, score=score,
                                    conference=conferences.conference_of(user.country))
                        for user, score in ((honest[0], 2), (cheater[0], 40), (closed[0], 20), (rival[0], 4))])
    await db_session.commit()

    page = client.get(f"/api/v1/arenas/{match.id}").json()["match"]
    listed = next(m for m in await conferences.matches(db_session, None, NOVEMBER) if m["arena_id"] == match.id)
    assert (page["home_score"], page["guest_score"]) == (listed["home_score"], listed["guest_score"]) == (1, 2)
    assert (page["home_players"], page["guest_players"]) == (1, 1)
    assert page["home_players"] + page["guest_players"] == listed["players"]


async def test_a_cheater_adds_nothing_to_the_cup_or_a_conference_match(client, db_session, monkeypatch):
    """
    Task 45.3 (finding B-3 of the second cold pass): the arena's conference table left a player marked for unfair play
    out (task 41.5), but the season Cup and the conference matches still counted their points. One rule now, on the
    client's real path: the cheater's points reach neither the Cup, nor the match score, nor the match's player count.
    """
    monkeypatch.setattr(conferences, "MIN_CONFERENCE_PLAYERS", 0)  # the Cup table itself is checked, not the 8-player rule
    item = Arena(base_time_ms=180_000, increment_ms=2_000, starts_at=NOVEMBER, ends_at=NOVEMBER + timedelta(hours=1))
    match = Arena(base_time_ms=300_000, increment_ms=3_000, format="match", rounds=2, conference="central",
                  opponent_conference="eastern", starts_at=NOVEMBER + timedelta(days=1),
                  ends_at=NOVEMBER + timedelta(days=1, hours=2))
    db_session.add_all([item, match])
    honest, cheater = await _players(db_session, 1, "UA", "fair"), await _players(db_session, 1, "UA", "cheat")
    rival = await _players(db_session, 1, "IN", "rival")
    cheater[0].is_cheater = True
    db_session.add_all([ArenaPlayer(arena_id=arena_id, user_id=user.id, rating=1500, score=score,
                                    conference=conferences.conference_of(user.country))
                        for arena_id, user, score in ((item.id, honest[0], 2), (item.id, cheater[0], 40),
                                                      (match.id, honest[0], 2), (match.id, cheater[0], 40),
                                                      (match.id, rival[0], 4))])
    await db_session.commit()

    cup = {row["conference"]: row["score"] for row in (await conferences.cup(db_session, None, NOVEMBER))["table"]}
    assert cup["central"] == 2 + 2 and cup["eastern"] == 4
    played = next(m for m in await conferences.matches(db_session, None, NOVEMBER) if m["arena_id"] == match.id)
    assert (played["home_score"], played["guest_score"], played["players"]) == (1, 2, 2)
    assert {row["conference"]: row["score"] for row in await conferences.arena_table(db_session, item.id)} == {"central": 2}
    page = client.get(f"{API}?season=2026-11").json()
    assert {row["conference"]: row["score"] for row in page["table"]}["central"] == 4
