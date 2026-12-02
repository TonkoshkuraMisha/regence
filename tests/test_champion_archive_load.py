"""
The champions' archive load (src/db/seed.ensure_champion_seeded, ledger archive_loads).

The bug this guards: a champion who already had games from another champion's file (Tal-Botvinnik from Tal's file)
was treated as loaded, so their own file was never read and the page showed only those games.
"""

import pytest
from sqlalchemy import func, or_, select

from src.db import seed
from src.models.archive_load import ArchiveLoad
from src.models.game import Game, GameStatus
from src.services.player_kinds import archive_player

SHARED_MOVES = "1. d4 d5 2. c4 e6 3. Nc3 Nf6 1-0"


def _game(white: str, black: str, event: str, moves: str) -> str:
    return (f'[Event "{event}"]\n[Site "?"]\n[Date "1960.03.15"]\n[White "{white}"]\n[Black "{black}"]\n'
            f'[Result "{moves.split()[-1]}"]\n\n{moves}\n')


BOTVINNIK_FILE = "\n".join((
    # The game that is already in the database from Tal's file, here with another Event header.
    _game("Botvinnik, Mikhail", "Tal, Mikhail", "World Championship 25th", SHARED_MOVES),
    _game("Botvinnik, Mikhail", "Smith, John", "Moscow", "1. e4 e5 2. Nf3 Nc6 1-0"),
    _game("Jones, Peter", "Botvinnik, M.", "Leningrad", "1. c4 c5 2. Nc3 Nc6 0-1"),
))


@pytest.fixture
def pgn_dir(tmp_path, monkeypatch):
    """Champion files are read from a temporary folder; downloads are counted, never made; no retry pause left over."""
    monkeypatch.setattr(seed, "PGNS_DIRS", [tmp_path])
    monkeypatch.setattr(seed, "PRIMARY_PGNS_DIR", tmp_path)
    monkeypatch.setattr(seed, "_DOWNLOAD_FAILED_AT", {})
    downloads: list[str] = []

    def fake_download(champ_id: str):
        downloads.append(champ_id)
        return None

    monkeypatch.setattr(seed, "_download_champion_pgn_sync", fake_download)
    return tmp_path, downloads


@pytest.fixture
async def botvinnik_from_tals_file(db_session):
    """The state before the fix: Botvinnik exists with one game that came from Tal's file."""
    tal = archive_player("Tal, Mikhail")
    botvinnik = archive_player("Botvinnik, Mikhail")
    db_session.add_all([tal, botvinnik])
    await db_session.flush()
    db_session.add(Game(white_player_id=botvinnik.id, black_player_id=tal.id, status=GameStatus.COMPLETED,
                        result="1-0", pgn=_game("Botvinnik, Mikhail", "Tal, Mikhail", "Tal file", SHARED_MOVES)))
    await db_session.commit()
    return botvinnik


async def _games_of(db_session, user_id: int) -> int:
    query = select(func.count(Game.id)).where(or_(Game.white_player_id == user_id, Game.black_player_id == user_id))
    return (await db_session.execute(query)).scalar() or 0


async def test_own_file_is_read_although_the_champion_has_games(db_session, pgn_dir, botvinnik_from_tals_file):
    folder, _ = pgn_dir
    (folder / "Botvinnik.pgn").write_text(BOTVINNIK_FILE, encoding="utf-8")

    user = await seed.ensure_champion_seeded(db_session, "botvinnik")

    assert user is not None and user.id == botvinnik_from_tals_file.id
    # The shared game is not doubled although its headers differ; the two others are added.
    assert await _games_of(db_session, user.id) == 3
    load = await db_session.get(ArchiveLoad, "Botvinnik")
    assert load is not None and load.games_added == 2 and load.source_file == "Botvinnik.pgn"


async def test_a_recorded_read_is_not_repeated(db_session, pgn_dir, botvinnik_from_tals_file, monkeypatch):
    folder, _ = pgn_dir
    (folder / "Botvinnik.pgn").write_text(BOTVINNIK_FILE, encoding="utf-8")
    await seed.ensure_champion_seeded(db_session, "botvinnik")

    def must_not_read(_content: str):
        raise AssertionError("the file was read again")

    monkeypatch.setattr(seed, "_split_pgn_games", must_not_read)
    user = await seed.ensure_champion_seeded(db_session, "botvinnik")
    assert user is not None and await _games_of(db_session, user.id) == 3


async def test_failed_download_waits_before_retrying(db_session, pgn_dir, botvinnik_from_tals_file, monkeypatch):
    _, downloads = pgn_dir
    clock = [1000.0]
    monkeypatch.setattr(seed, "_now", lambda: clock[0])

    await seed.ensure_champion_seeded(db_session, "botvinnik")
    await seed.ensure_champion_seeded(db_session, "botvinnik")
    assert downloads == ["Botvinnik"]

    clock[0] += seed.DOWNLOAD_RETRY_S
    user = await seed.ensure_champion_seeded(db_session, "botvinnik")
    assert downloads == ["Botvinnik", "Botvinnik"]
    # Without a file nothing is recorded: the read is still due, and the page keeps the games it has.
    assert await db_session.get(ArchiveLoad, "Botvinnik") is None
    assert user is not None and await _games_of(db_session, user.id) == 1


async def test_champion_page_shows_the_games_of_the_own_file(client, pgn_dir, botvinnik_from_tals_file):
    folder, _ = pgn_dir
    (folder / "Botvinnik.pgn").write_text(BOTVINNIK_FILE, encoding="utf-8")

    response = client.get("/api/v1/profile/botvinnik/games", params={"limit": 10, "sort": "asc"})

    assert response.status_code == 200
    assert response.json()["total"] == 3
