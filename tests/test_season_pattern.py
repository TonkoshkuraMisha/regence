# --- FILE: tests/test_season_pattern.py ---
"""
Every route that takes a season ("YYYY-MM") checks it with the one pattern, league.SEASON_PATTERN: a season without
month bounds ("0000-01" - datetime has no year 0; "9999-12" - its end would be in the year 10000) is a 422 like any
other malformed season, not a 500 from season_bounds.
"""

import pytest

from src.services import league

# The routes that take a season, with a season-independent rest of the request.
SEASON_ROUTES = (
    "/api/v1/teams/league",
    "/api/v1/tournaments/legends-week/season",
    "/api/v1/conferences",
    "/api/v1/arenas/league",
)


@pytest.mark.parametrize("route", [*SEASON_ROUTES, "/api/v1/teams/1"])   # a team page takes a season too
@pytest.mark.parametrize("season", ["0000-01", "9999-12", "2026-13", "26-12"])
def test_a_season_without_month_bounds_is_refused_like_any_malformed_one(client, route, season):
    assert client.get(route, params={"season": season}).status_code == 422


@pytest.mark.parametrize("route", SEASON_ROUTES)
def test_a_real_season_is_answered(client, route):
    answer = client.get(route, params={"season": "2026-12"})
    assert answer.status_code == 200 and answer.json()["season"] == "2026-12"


def test_every_year_the_pattern_admits_has_month_bounds():
    for year in (1900, 2026, 2099):
        for month in (1, 12):
            key, start, end = league.season_bounds(f"{year}-{month:02d}")
            assert start < end and key == f"{year}-{month:02d}"
