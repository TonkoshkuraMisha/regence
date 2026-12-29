# --- FILE: tests/test_opening_explorer.py ---
"""Opening explorer (task 16.2): moves with statistics, opening name, master games only from the archive."""

import pytest

from src.models.game import Game, GameStatus
from src.services import position_index
from src.services.game_state import state_manager
from src.services.player_kinds import archive_player

API = "/api/v1/analysis/opening-explorer"


@pytest.fixture
async def indexed(db_session, test_user_1, test_user_2):
    morphy = archive_player("Morphy, Paul")
    anderssen = archive_player("Anderssen, Adolf")
    db_session.add_all([morphy, anderssen])
    await db_session.flush()
    games = [
        (morphy, anderssen, "1. e4 e5 2. Nf3 Nc6 3. Bb5", "1-0", "1858.12.20"),
        (anderssen, morphy, "1. e4 e5 2. Nf3 Nc6 3. Bc4", "0-1", "1858.12.27"),
        (morphy, anderssen, "1. e4 c5", "1/2-1/2", "1859.01.01"),
        (test_user_1, test_user_2, "1. e4 e5 2. Nf3 Nc6 3. Bb5", "1-0", None),  # club players: in the stats, not in "masters"
    ]
    for white, black, moves, result, date in games:
        game = Game(white_player_id=white.id, black_player_id=black.id, status=GameStatus.COMPLETED, result=result,
                    pgn=f'[Result "{result}"]\n\n{moves} {result}\n', pgn_date=date)
        db_session.add(game)
        await db_session.flush()
        await position_index.index_game(db_session, game)
    await db_session.commit()


async def test_moves_with_statistics_and_opening_names(client, indexed):
    body = client.post(API, json={"moves": ["e2e4", "e7e5", "g1f3", "b8c6"]}).json()
    assert body["opening"]["name"].startswith("King's Knight Opening")
    moves = {m["san"]: m for m in body["moves"]}
    assert list(moves) == ["Bb5", "Bc4"]  # from most to least frequent
    assert (moves["Bb5"]["games"], moves["Bb5"]["white_wins"]) == (2, 2)
    assert moves["Bb5"]["opening"]["name"] == "Ruy Lopez"
    assert (moves["Bc4"]["black_wins"], moves["Bc4"]["opening"]["eco"]) == (1, "C50")


async def test_master_games_come_only_from_the_archive(client, indexed):
    body = client.post(API, json={"moves": ["e2e4"]}).json()
    assert [g["year"] for g in body["games"]] == ["1859", "1858", "1858"]
    assert {g["white"] for g in body["games"]} == {"Morphy, Paul", "Anderssen, Adolf"}
    start = client.post(API, json={"moves": []}).json()
    assert start["opening"] is None and start["moves"][0] == {
        "uci": "e2e4", "san": "e4", "games": 4, "white_wins": 2, "draws": 1, "black_wins": 1,
        "opening": {"eco": "B00", "name": "King's Pawn Game"},
    }


async def test_unknown_position_and_illegal_moves(client, indexed):
    empty = client.post(API, json={"moves": ["h2h4"]}).json()
    assert empty["moves"] == [] and empty["games"] == []
    bad = client.post(API, json={"moves": ["e2e5"]})
    assert bad.status_code == 400 and bad.json()["detail"]["code"] == "illegal_move"


async def test_explorer_is_closed_during_a_game_with_a_person(client, test_user_1, test_user_2, token_user_1):
    await state_manager.initialize_game(
        game_id=612, white_id=test_user_1.id, black_id=test_user_2.id, base_time_ms=180000, increment_ms=0,
    )
    response = client.post(API, json={"moves": []}, headers={"Authorization": f"Bearer {token_user_1}"})
    assert response.status_code == 409 and response.json()["detail"]["code"] == "engine_locked_in_game"


@pytest.fixture
def people_file(tmp_path, monkeypatch):
    """A tiny "what people play" aggregate named by PEOPLE_STATS_PATH (task 54.6): three e4 games, one d4 game."""
    from src.core.config import settings
    from src.services import people_stats, people_stats_store
    from src.services.people_stats import GameCell

    counts: dict[int, int] = {}
    for sans, cell in [(["e4", "e5"], GameCell(0, 1, 0)), (["e4", "c5"], GameCell(3, 3, 2)),
                       (["e4", "e5"], GameCell(1, 1, 1)), (["d4"], GameCell(2, 0, 0))]:
        people_stats.count_game(sans, cell, counts, {})
    run = tmp_path / "run.run"
    people_stats_store.write_run(counts, run)
    people_stats_store.merge_runs([run], tmp_path / "people.bin")
    monkeypatch.setattr(settings, "PEOPLE_STATS_PATH", str(tmp_path / "people.bin"))
    people_stats_store.reset_people_stats()
    yield
    people_stats_store.reset_people_stats()


async def test_without_the_aggregate_people_is_null(client, indexed):
    assert client.post(API, json={"moves": []}).json()["people"] is None


async def test_what_people_play_comes_with_the_moves_and_follows_the_filters(client, indexed, people_file):
    body = client.post(API, json={"moves": ["e2e4"]}).json()
    assert body["people"] == {"band_edges": [1600, 2000, 2400], "speeds": ["bullet", "blitz", "rapid", "classical"],
                              "games": 3, "moves": [
        {"uci": "e7e5", "san": "e5", "games": 2, "white_wins": 1, "draws": 1, "black_wins": 0},
        {"uci": "c7c5", "san": "c5", "games": 1, "white_wins": 0, "draws": 0, "black_wins": 1},
    ]}
    start = client.post(API, json={"moves": []}).json()["people"]
    assert [(m["san"], m["games"]) for m in start["moves"]] == [("e4", 3), ("d4", 1)]
    blitz = client.post(API, json={"moves": ["e2e4"], "people_speeds": ["blitz"]}).json()["people"]
    assert [(m["san"], m["games"]) for m in blitz["moves"]] == [("e5", 2)]
    strong = client.post(API, json={"moves": ["e2e4"], "people_bands": [3]}).json()["people"]
    assert [(m["san"], m["games"]) for m in strong["moves"]] == [("c5", 1)]


async def test_an_unknown_speed_or_band_is_refused(client, people_file):
    assert client.post(API, json={"moves": [], "people_speeds": ["hyperbullet"]}).status_code == 422
    assert client.post(API, json={"moves": [], "people_bands": [4]}).status_code == 422
