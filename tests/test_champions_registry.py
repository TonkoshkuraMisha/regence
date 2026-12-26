"""The champions archive (src/db/seed.py, CHAMPIONS_META) and the legends page (frontend/src/config/champions.ts) list
the same players (task 48.38, owner decision 26.12.2026).

A card leads to /champions/<id>, and the server finds the player by that id, so the two lists must not drift apart.
A key must be the id in lower case, because the profile address is matched by it. The namesakes found in the PGN files
must not be taken for the player. Every card needs a portrait and its credit.
"""

from __future__ import annotations

import json
import re
from pathlib import Path

import pytest

from src.db.seed import CHAMPIONS_META, _is_target_champion_name, get_champion_meta

ROOT = Path(__file__).resolve().parent.parent
CHAMPIONS_TS = ROOT / "frontend" / "src" / "config" / "champions.ts"
PORTRAITS = ROOT / "frontend" / "public" / "assets" / "champions"
CREDITS = ROOT / "frontend" / "src" / "config" / "portraitCredits.json"


def _page_ids() -> list[str]:
    text = CHAMPIONS_TS.read_text(encoding="utf-8")
    body = text[text.index("export const CHAMPIONS_LIST") :]
    return re.findall(r"(?:span|challenger)\('([A-Za-z]+)'", body)


def test_the_page_and_the_archive_list_the_same_players() -> None:
    ids = _page_ids()
    assert len(ids) == len(set(ids)) == 38
    assert sorted(ids) == sorted(meta["id"] for meta in CHAMPIONS_META.values())


def test_a_key_is_the_id_in_lower_case() -> None:
    for key, meta in CHAMPIONS_META.items():
        assert key == meta["id"].lower()
        assert get_champion_meta(meta["id"]) is meta


def test_every_card_has_a_portrait_with_a_credit() -> None:
    credits = json.loads(CREDITS.read_text(encoding="utf-8"))
    for player_id in _page_ids():
        assert (PORTRAITS / f"{player_id}.jpg").is_file(), player_id
        assert credits[player_id]["license"], player_id


@pytest.mark.parametrize(
    ("player", "pgn_name", "is_player"),
    [
        ("ponomariov", "Ponomariov,R", True),
        ("ponomariov", "Ponomariov, Boris", False),
        ("sindarov", "Sindarov,Javokhir", True),
        ("sindarov", "Sindarov,Islombek", False),
        ("short", "Short, Nigel D", True),
        ("short", "Short,P", False),
        ("timman", "Timman, Jan H", True),
        ("timman", "Timman, Anton P", False),
        ("gukesh", "Gukesh,D", True),
        ("bogoljubow", "Bogoljubow, Efim", True),
    ],
)
def test_namesakes_in_the_pgn_files_are_not_the_player(player: str, pgn_name: str, is_player: bool) -> None:
    meta = CHAMPIONS_META[player]
    assert _is_target_champion_name(pgn_name, meta["id"].lower(), meta) is is_player


def test_owner_decision_who_is_not_listed() -> None:
    names = " ".join(str(meta["canonical"]).lower() for meta in CHAMPIONS_META.values())
    for surname in ("karjakin", "khalifman", "nepomniachtchi"):
        assert surname not in names
