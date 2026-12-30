"""
The house style of library PGN (src/services/pgn_normalize.py) and the folder run of scripts/normalize_library.py: names,
dates, results, header order, duplicates and the rule that no header leaves in a non-Latin script.
"""

import io
import json
import subprocess
import sys
from pathlib import Path

import chess.pgn
import pytest

from src.services import pgn_normalize as pn

ROOT = Path(__file__).resolve().parents[1]
# Cyrillic test strings are built from code points: code files carry no Cyrillic (tests/test_language_policy.py).
FLOHR_CYR = "".join(map(chr, (0x421, 0x430, 0x43B, 0x43E, 0x20, 0x424, 0x43B, 0x43E, 0x440)))
FINE_CYR = "".join(map(chr, (0x420, 0x435, 0x443, 0x431, 0x435, 0x43D, 0x20, 0x424, 0x430, 0x439, 0x43D)))
SCHOLAR = "1. e4 e5 2. Bc4 Nc6 3. Qh5 Nf6 4. Qxf7#"


def game(text: str, **headers: str) -> chess.pgn.Game:
    """A game from movetext with the given headers."""
    tags = "".join(f'[{key} "{value}"]\n' for key, value in headers.items())
    parsed = chess.pgn.read_game(io.StringIO(f"{tags}\n{text}\n"))
    assert parsed is not None
    return parsed


def registry(*players: tuple[str, list[str]], texts: dict[str, str] | None = None) -> pn.Registry:
    """A registry with the given canonical names and aliases."""
    reg = pn.Registry()
    for name, aliases in players:
        reg.add(name, aliases)
    reg.texts.update(texts or {})
    return reg


@pytest.mark.parametrize(
    ("raw", "expected", "elo"),
    [
        ("Capablanca, Jose Raul", "Capablanca, Jose Raul", None),
        ("Kasparov,G (2810)", "Kasparov, G", 2810),
        ("Karpov,A (2705", "Karpov, A", 2705),
        ("Akesson ,R", "Akesson, R", None),
        ("Capablanca Jose Raul (CUB)", "Capablanca, Jose Raul", None),
        ("Fischer Robert J ", "Fischer, Robert J", None),
        ("Mikhail Tal", "Tal, Mikhail", None),
        ("Comp Deep Blue", "Deep Blue", None),
        ("Molina1", "Molina", None),
        ("Todorovic, GM.", "Todorovic", None),
        ("Van den Bosch Johannes (NED)", "Van den Bosch, Johannes", None),
        ("Alex Astaneh Lopez", "Astaneh Lopez, Alex", None),
    ],
)
def test_names_take_one_form(raw: str, expected: str, elo: int | None) -> None:
    reg = registry(("Lopez, Alex", []), ("Astaneh Lopez, Alex", ["Lopez, Alex Astaneh"]))
    name, found_elo = pn.parse_name(raw, reg)
    assert name is not None
    assert (name.text(), found_elo) == (expected, elo)


def test_a_known_surname_decides_the_order() -> None:
    reg = registry(("Euwe, Max", []))
    assert pn.parse_name("Euwe Max", reg)[0] == pn.Name("Euwe", "Max")
    assert pn.parse_name("Max Euwe", reg)[0] == pn.Name("Euwe", "Max")


def test_the_other_name_of_the_game_tells_the_order() -> None:
    parsed = pn.normalize(game(SCHOLAR, White="Bannik Anatoly ", Black="Tal Mikhail"), pn.Registry())
    assert parsed is not None
    assert (parsed.headers["White"], parsed.headers["Black"]) == ("Bannik, Anatoly", "Tal, Mikhail")


def test_aliases_and_initials_reach_the_canonical_name() -> None:
    reg = registry(("Nimzowitsch, Aron", ["Nimzowitsch, Aaron"]), ("Adams, Michael", []))
    assert pn.parse_name("Aaron Nimzowitsch", reg)[0] == pn.Name("Nimzowitsch", "Aron")
    assert pn.parse_name("Adams,M (2715)", reg)[0] == pn.Name("Adams", "Michael")


def test_initials_expand_to_the_fullest_spelling_in_the_set() -> None:
    short, full, other = pn.Name("Kasparov", "G"), pn.Name("Kasparov", "Garry"), pn.Name("Kasparov", "Sergey")
    best = pn.fullest([short, full])
    assert best[short] == full
    # "G" cannot be both: with two different full names an initial stays as it is.
    assert pn.fullest([pn.Name("Ivanov", "A"), pn.Name("Ivanov", "Alexander"), pn.Name("Ivanov", "Andrei")])[
        pn.Name("Ivanov", "A")
    ] == pn.Name("Ivanov", "A")
    assert pn.fullest([full, other])[other] == other


def test_names_in_another_script_need_an_alias_and_never_collide() -> None:
    # Regression: folding once dropped every non-ASCII letter, so every Cyrillic name matched the same alias.
    reg = registry(("Flohr, Salo", [FLOHR_CYR]))
    assert pn.parse_name(FLOHR_CYR, reg)[0] == pn.Name("Flohr", "Salo")
    assert pn.parse_name(FINE_CYR, reg)[0] is None


def test_headers_in_another_script_are_translated_or_dropped() -> None:
    avro = "".join(map(chr, (0x410, 0x412, 0x420, 0x41E)))
    place = "".join(map(chr, (0x413, 0x430, 0x430, 0x433, 0x430)))
    reg = registry(texts={avro: "AVRO"})
    assert pn.text_header(avro, reg) == "AVRO"
    assert pn.text_header(place, reg) == pn.UNKNOWN
    assert pn.text_header("  Hastings   1895 ", reg) == "Hastings 1895"
    assert pn.text_header("-", reg) == pn.UNKNOWN


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("1913", "1913.??.??"),
        ("1913.12.12", "1913.12.12"),
        ("1913.??.??", "1913.??.??"),
        ("1913.12.??", "1913.12.??"),
        ("06.1913", "1913.06.??"),
        ("12.06.1913", "1913.06.12"),
        ("June, 1913", "1913.06.??"),
        ("1913-6-2", "1913.06.02"),
        ("????.??.??", pn.UNKNOWN_DATE),
        ("", pn.UNKNOWN_DATE),
        ("0999", pn.UNKNOWN_DATE),
    ],
)
def test_dates_take_one_form(raw: str, expected: str) -> None:
    assert pn.normalize_date(raw) == expected


def test_a_mate_fills_a_missing_result() -> None:
    parsed = pn.normalize(game(SCHOLAR, Result="*"), pn.Registry())
    assert parsed is not None and parsed.headers["Result"] == "1-0"
    drawn = pn.normalize(game("1. e4 e5", Result="1/2-1/2"), pn.Registry())
    assert drawn is not None and drawn.headers["Result"] == "1/2-1/2"


def test_a_game_cut_at_an_illegal_move_does_not_keep_the_declared_result() -> None:
    """Cold audit 16.12, #9: the moves stop at the first illegal one, so the declared result is of a game that is not the
    one kept - it becomes "*" unless the kept moves end in mate or stalemate themselves."""
    cut = pn.normalize(game("1. e4 e5 2. Ke3 Nf6", Result="1-0"), pn.Registry())         # 2. Ke3 is illegal
    assert cut is not None and len(cut.moves) == 2 and cut.headers["Result"] == "*"
    mated = pn.normalize(game(SCHOLAR + " Ke7", Result="0-1"), pn.Registry())              # moves after mate are cut
    assert mated is not None and mated.headers["Result"] == "1-0"


def test_output_is_the_house_style() -> None:
    raw = game(
        "1. e4 {a comment} e5 (1... c5) 2. Nf3 $1 Nc6 *",
        Event="Rated",
        Site="?",
        Date="1999",
        Round="1",
        White="Kasparov,G (2810)",
        Black="Adams, Michael",
        Result="1-0",
        Annotator="X",
        PlyCount="4",
        BlackElo="2715",
    )
    parsed = pn.normalize(raw, pn.Registry())
    assert parsed is not None
    text = pn.to_pgn(parsed)
    assert text.splitlines()[:10] == [
        '[Event "Rated"]',
        '[Site "?"]',
        '[Date "1999.??.??"]',
        '[Round "1"]',
        '[White "Kasparov, G"]',
        '[Black "Adams, Michael"]',
        '[Result "1-0"]',
        '[WhiteElo "2810"]',
        '[BlackElo "2715"]',
        '[ECO "C44"]',
    ]
    assert text.rstrip().endswith("1. e4 e5 2. Nf3 Nc6 1-0")


def test_a_set_position_keeps_its_fen() -> None:
    fen = "6k1/5ppp/8/8/8/8/5PPP/R5K1 w - - 0 1"
    parsed = pn.normalize(game("1. Ra8#", SetUp="1", FEN=fen, Result="*"), pn.Registry())
    assert parsed is not None
    text = pn.to_pgn(parsed)
    assert f'[FEN "{fen}"]' in text and "[ECO" not in text and '[Result "1-0"]' in text


def test_finish_unifies_names_and_drops_duplicates() -> None:
    reg = pn.Registry()
    first = pn.normalize(game(SCHOLAR, White="Kasparov,G", Black="Short,N", Date="1993"), reg)
    second = pn.normalize(game(SCHOLAR, White="Kasparov, Garry", Black="Short, Nigel", Date="1993.10.01", Event="London"), reg)
    other = pn.normalize(game("1. d4 d5", White="Kasparov,G", Black="Short,N", Date="1993"), reg)
    assert first and second and other
    kept = pn.finish([first, second, other])
    assert [g.headers["Event"] for g in kept] == ["London", "?"]
    assert {g.headers["White"] for g in kept} == {"Kasparov, Garry"}


def test_the_registry_file_is_latin_and_canonical() -> None:
    document = json.loads(pn.PLAYERS_FILE.read_text(encoding="utf-8"))
    names = [entry["name"] for entry in document["players"]]
    assert len(names) == len(set(names))
    for entry in document["players"]:
        for spelling in [entry["name"], *entry.get("aliases", [])]:
            assert pn.latin(spelling), spelling
    reg = pn.Registry.load(pn.PLAYERS_FILE)
    assert all(reg.aliases[pn.fold(name)].text() == name for name in names)


def test_the_script_writes_one_file_per_collection(tmp_path: Path) -> None:
    source = tmp_path / "src"
    (source / "deep").mkdir(parents=True)
    (source / "a.pgn").write_text(
        f'[White "Mikhail Tal"]\n[Black "Ivkov Borislav "]\n[Result "1-0"]\n\n{SCHOLAR}\n', encoding="utf-8"
    )
    (source / "deep" / "Byrne Donald _vs_Fischer Robert J _1956.__.__.pgn").write_text(
        '[White "?"]\n[Black "?"]\n[Result "*"]\n\n1. e4 e5 2. Nf3 *\n', encoding="utf-8"
    )
    (source / "deep" / "dup.pgn").write_text(f'[White "Tal, M"]\n[Black "Ivkov, B"]\n\n{SCHOLAR}\n', encoding="utf-8")
    out = tmp_path / "out"
    subprocess.run(
        [sys.executable, str(ROOT / "scripts" / "normalize_library.py"), "--source", f"{source}=Masters", "--out", str(out)],
        check=True,
        capture_output=True,
        cwd=ROOT,
    )
    text = (out / "Masters.pgn").read_text(encoding="utf-8")
    assert text.count("[Event ") == 2
    assert '[White "Tal, Mikhail"]' in text and '[Black "Ivkov, Borislav"]' in text
    assert '[White "Byrne, Donald"]' in text and '[Date "1956.??.??"]' in text
    assert "duplicates dropped 1" in (out / "report.txt").read_text(encoding="utf-8")


def test_an_elo_that_is_a_unicode_digit_is_left_out():
    """Task 39.235: "\u00b2" passed str.isdigit(), and int() of it raised - normalising the collection stopped."""
    parsed = pn.normalize(game(SCHOLAR, WhiteElo="\u00b2", BlackElo="2600"), pn.Registry())
    assert parsed is not None
    assert "WhiteElo" not in parsed.headers and parsed.headers["BlackElo"] == "2600"
