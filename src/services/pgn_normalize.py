"""
One house style for the PGN of the game library (owner request 15.12.2026): the owner's folders were written by different
programs over years - "Capablanca Jose Raul (CUB)", "Jose Raul Capablanca", "Capablanca, Jose Raul" name one player;
dates come as "1913", "06.1913", "12.06.1913"; ratings hide in the name ("Kasparov,G (2810)"). Normalized once, the
files need no further reformatting and identical games merge (library.ParsedGame.moves_hash includes the names).

The house style:
* headers in this order: Event, Site, Date, Round, White, Black, Result, then WhiteElo, BlackElo and ECO when known
  (ECO from the moves, src/services/openings.py), SetUp/FEN for a game that does not start from the initial position;
  every other header (Source, Annotator, PlyCount ...) is dropped;
* a player is "Surname, Given names" (the FIDE form), the same spelling everywhere: the variants of one person are joined
  by the registry data/library/players.json (Latin only) and by an optional alias file kept with the owner's data;
  initials are expanded to the fullest given name seen for that surname;
* a date is "YYYY.MM.DD" with "??" for an unknown part; an unknown text header is "?";
* the main line only, no comments, variations or NAGs (the library keeps the main line, library.parse_game), moves in
  SAN, 80 columns, UTF-8; a main line is cut at its first illegal or unreadable move, and a cut game's Result is then
  only what its kept moves show (a mate, a stalemate, else "*"), never the declared result of the longer game.

Pure rules without a database or files: scripts/normalize_library.py reads the folders and writes the result.
"""

from __future__ import annotations

import json
import re
import unicodedata
from dataclasses import dataclass, field
from pathlib import Path

import chess
import chess.pgn

from src.services import library, openings

# The registry of canonical player names and their spellings (Latin only, language policy).
PLAYERS_FILE = Path(__file__).resolve().parents[2] / "data" / "library" / "players.json"

# Headers of the house style, in output order; the first seven are the PGN Seven Tag Roster.
ROSTER = ("Event", "Site", "Date", "Round", "White", "Black", "Result")
RESULTS = ("1-0", "0-1", "1/2-1/2", "*")
UNKNOWN = "?"
UNKNOWN_DATE = "????.??.??"
# A rating written into the name: "Kasparov,G (2810)" and, in one export, the unclosed "Karpov,A (2705".
ELO_IN_NAME = re.compile(r"\s*\((\d{3,4})\)?\s*$")
# A three-letter federation after the name: "Capablanca Jose Raul (CUB)".
COUNTRY_IN_NAME = re.compile(r"\s*\([A-Z]{3}\)\s*")
# Engines are named by the engine: "Comp Deep Blue" -> "Deep Blue".
COMPUTER_PREFIX = re.compile(r"^comp\s+", re.IGNORECASE)
# Export debris inside a name: digits and underscores glued to a word ("Molina1", "Sergey_", "S2.").
DEBRIS = re.compile(r"(?<=[A-Za-z.])[\d_]+")
# Titles written into a name; they are not part of it.
TITLES = {"gm", "im", "fm", "cm", "wgm", "wim", "wfm", "dr", "prof"}
# Generation suffixes, kept after the given names ("Vidmar, Milan Sr").
SUFFIXES = {"sr", "jr"}
# Particles that belong to the surname that follows them ("Van den Bosch", "de Firmian") or joins two ("Corzo y Prinzipe").
PARTICLES = {"van", "den", "der", "de", "da", "von", "y", "la", "le", "di"}
MONTHS = {
    name: number
    for number, name in enumerate(
        (
            "january",
            "february",
            "march",
            "april",
            "may",
            "june",
            "july",
            "august",
            "september",
            "october",
            "november",
            "december",
        ),
        start=1,
    )
}
YEAR_LIMITS = (1400, 2200)


@dataclass(frozen=True)
class Name:
    """A player name split into surname and given names; given may be empty (a single word, an engine)."""

    surname: str
    given: str = ""

    def text(self) -> str:
        return f"{self.surname}, {self.given}" if self.given else self.surname


def fold(text: str) -> str:
    """The comparison form of a name part: no accents, no case, no dots, single spaces ("Réti" == "reti")."""
    plain = "".join(ch for ch in unicodedata.normalize("NFKD", text) if not unicodedata.combining(ch))
    return " ".join(plain.replace(".", " ").lower().split())


def compatible(short: str, full: str) -> bool:
    """`short` can stand for `full`: each word of `short` is the start of the matching word of `full`, in order."""
    a, b = fold(short).split(), fold(full).split()
    return len(a) <= len(b) and all(y.startswith(x) for x, y in zip(a, b, strict=False))


@dataclass
class Registry:
    """
    Canonical names: `aliases` maps a folded spelling to its canonical Name (from players.json and the owner's alias
    file), `known` holds the folded surnames of every canonical name (to tell "Surname Given" from "Given Surname"),
    `canonical` the canonical names by folded surname (to expand "Adams, M" to "Adams, Michael"), `texts` the English
    for header values written in another script.
    """

    aliases: dict[str, Name] = field(default_factory=dict)
    known: set[str] = field(default_factory=set)
    canonical: dict[str, list[Name]] = field(default_factory=dict)
    texts: dict[str, str] = field(default_factory=dict)

    def add(self, canonical: str, spellings: list[str]) -> None:
        name = split_comma(canonical)
        self.known.add(fold(name.surname))
        self.canonical.setdefault(fold(name.surname), []).append(name)
        for spelling in [canonical, *spellings]:
            self.aliases[fold(spelling)] = name

    def resolve(self, name: Name) -> Name:
        """The canonical spelling of `name`: an alias, or the one registered person whose given names it abbreviates."""
        if (alias := self.aliases.get(fold(name.text()))) is not None:
            return alias
        fits = [other for other in self.canonical.get(fold(name.surname), []) if compatible(name.given, other.given)]
        return fits[0] if len(fits) == 1 else name

    @classmethod
    def load(cls, *files: Path) -> Registry:
        """
        The registry from players.json and any further alias files of the same shape; a file may also carry "texts",
        translations of whole Event/Site/Round values into English ({"<as written>": "<English>"}).
        """
        registry = cls()
        for path in files:
            document = json.loads(path.read_text(encoding="utf-8"))
            for entry in document.get("players", []):
                registry.add(entry["name"], entry.get("aliases", []))
            registry.texts.update({" ".join(key.split()): value for key, value in document.get("texts", {}).items()})
        return registry


def split_comma(text: str) -> Name:
    """ "Surname, Given" (spaces around the comma tolerated) -> Name."""
    surname, _, given = text.partition(",")
    return Name(" ".join(surname.split()), " ".join(given.replace(".", ". ").split()).replace(" .", "."))


def clean(raw: str) -> tuple[str, int | None]:
    """A raw header name without the rating, federation and engine prefix; the rating found in it, if any."""
    text = " ".join(raw.split())
    elo = None
    if match := ELO_IN_NAME.search(text):
        elo = int(match.group(1))
        text = text[: match.start()]
    text = COUNTRY_IN_NAME.sub(" ", text)
    text = COMPUTER_PREFIX.sub("", text)
    text = DEBRIS.sub("", text)
    words = [word for word in text.replace(",", " , ").split() if fold(word) not in TITLES]
    return " ".join(words).replace(" , ", ", ").replace(" ,", ",").strip(" ,"), elo


def surname_first(raw: str, registry: Registry) -> bool | None:
    """
    Whether a name without a comma is written surname first; None when the name itself does not tell. A known surname
    decides; otherwise the house styles of the exporting programs: one that writes the federation or a trailing space,
    or ends the given names with a lone initial ("Fischer Robert J"), puts the surname first.
    """
    text, _ = clean(raw)
    words = text.split()
    if "," in text or len(words) < 2:
        return None
    first, last = fold(words[0]), fold(words[-1])
    if (first in registry.known) != (last in registry.known):
        return first in registry.known
    if COUNTRY_IN_NAME.search(raw) or raw.endswith(" ") or len(words[-1].rstrip(".")) == 1:
        return True
    return None


def _split_words(words: list[str], first: bool) -> Name:
    """Words without a comma -> Name: particles stay with the surname, a Sr/Jr suffix goes after the given names."""
    suffix = [word for word in words if fold(word) in SUFFIXES]
    words = [word for word in words if fold(word) not in SUFFIXES]
    if first:
        cut = 1
        while cut < len(words) - 1 and (fold(words[cut - 1]) in PARTICLES or fold(words[cut]) in PARTICLES):
            cut += 1
        surname, given = words[:cut], words[cut:]
    else:
        cut = len(words) - 1
        while cut > 1 and fold(words[cut - 1]) in PARTICLES:
            cut -= 1
        surname, given = words[cut:], words[:cut]
    return Name(" ".join(surname), " ".join(given + suffix))


def parse_name(raw: str, registry: Registry, first: bool | None = None) -> tuple[Name | None, int | None]:
    """
    A raw header name -> (Name, rating in the name); None for an unknown player ("?", empty). `first` is the order
    the other name of the same game shows when this one does not tell (one program wrote both); by default the given
    names come first ("Mikhail Tal").
    """
    text, elo = clean(library.repair_text(raw))
    if (alias := registry.aliases.get(fold(text))) is not None:
        return alias, elo
    if not text or text == UNKNOWN or not latin(text):
        return None, elo
    words = text.split()
    if COMPUTER_PREFIX.match(raw.strip()):
        name = Name(text)
    elif "," in text:
        name = split_comma(text)
    elif len(words) == 1:
        name = Name(words[0])
    else:
        own = surname_first(raw, registry)
        name = _split_words(words, own if own is not None else bool(first))
    return registry.resolve(name), elo


def fullest(names: list[Name]) -> dict[Name, Name]:
    """
    Each name -> the fullest spelling of the same person among `names`: same folded surname and compatible given names
    ("Kasparov, G" -> "Kasparov, Garry"). A short name that fits two different full ones stays as it is.
    """
    by_surname: dict[str, list[Name]] = {}
    for name in names:
        by_surname.setdefault(fold(name.surname), []).append(name)
    result: dict[Name, Name] = {}
    for group in by_surname.values():
        for name in group:
            fits = {other for other in group if compatible(name.given, other.given)}
            longest = max(fits, key=lambda other: (len(fold(other.given)), other.given))
            rivals = {other for other in fits if not compatible(other.given, longest.given)}
            result[name] = name if rivals else longest
    return result


def normalize_date(raw: str) -> str:
    """Every date shape of the owner's files -> "YYYY.MM.DD" with "??" for the unknown parts."""
    text = raw.strip().replace("/", ".").replace("-", ".")
    year = month = day = None
    if match := re.fullmatch(r"(\d{4})(?:\.(\d{1,2}|\?\?))?(?:\.(\d{1,2}|\?\?))?", text):
        year, month, day = match.groups()
    elif match := re.fullmatch(r"(\d{1,2})\.(\d{1,2})\.(\d{4})", text):
        day, month, year = match.groups()
    elif match := re.fullmatch(r"(\d{1,2})\.(\d{4})", text):
        month, year = match.groups()
    elif match := re.fullmatch(r"([A-Za-z]+),?\s+(\d{4})", text):
        month = str(MONTHS.get(match.group(1).lower(), "")) or None
        year = match.group(2)
    if year is None or not YEAR_LIMITS[0] < int(year) < YEAR_LIMITS[1]:
        return UNKNOWN_DATE

    def part(value: str | None, limit: int) -> str:
        return f"{int(value):02d}" if value and value.isascii() and value.isdigit() and 0 < int(value) <= limit else "??"

    return f"{year}.{part(month, 12)}.{part(day, 31)}"


def latin(text: str) -> bool:
    """Every letter of `text` is Latin (with or without accents): the library keeps headers in English."""
    return all("LATIN" in unicodedata.name(ch, "") for ch in text if ch.isalpha())


def text_header(raw: str | None, registry: Registry) -> str:
    """
    A free-text header: single spaces, mojibake repaired, translated by registry.texts; "?" when empty, unknown or
    still not in Latin letters (a value without a translation is dropped rather than kept in another language).
    """
    text = " ".join(library.repair_text(raw or "").split())
    text = registry.texts.get(text, text)
    return text if text and text not in ("?", "-") and latin(text) else UNKNOWN


def final_result(board: chess.Board, declared: str, complete: bool = True) -> str:
    """
    The Result header: the declared one when it is a PGN result and the moves were kept whole, else the outcome of a mate
    or stalemate in the final position of the kept moves, else "*". A game cut at an illegal or unreadable move
    (complete=False) does not keep its declared result: that is the result of a game other than the one kept (cold
    audit 16.12).
    """
    if complete and declared in RESULTS and declared != "*":
        return declared
    outcome = board.outcome()
    return outcome.result() if outcome is not None else "*"


@dataclass
class Normalized:
    """A game in the house style before the names are unified across the whole set."""

    headers: dict[str, str]
    white: Name | None
    black: Name | None
    start: chess.Board
    moves: list[chess.Move]

    def known(self) -> int:
        """How many header values are fully known (no "?" in them): the better of two copies of a game has more."""
        return sum("?" not in value for value in self.headers.values())

    @property
    def key(self) -> tuple[str, str, str, str]:
        """The duplicate key: the players, the year and the moves (the same rule as library.ParsedGame.moves_hash)."""
        return (
            fold(self.headers["White"]),
            fold(self.headers["Black"]),
            self.headers["Date"][:4],
            " ".join(move.uci() for move in self.moves),
        )


def normalize(game: chess.pgn.Game, registry: Registry, overrides: dict[str, str] | None = None) -> Normalized | None:
    """
    One game -> the house style (names not yet unified: see finish). `overrides` replace raw headers before anything else
    (for files whose names are only in the file name). None for a game without legal moves or of another variant.
    """
    raw = dict(game.headers) | (overrides or {})
    variant = raw.get("Variant", "").lower()
    if variant and variant not in ("standard", "chess"):
        return None
    try:
        start = game.board()
    except ValueError:
        return None
    board = start.copy()
    moves: list[chess.Move] = []
    # python-chess stops the main line at an unreadable or illegal move and records it in game.errors.
    complete = not game.errors
    for move in game.mainline_moves():
        if move not in board.legal_moves:
            complete = False
            break
        moves.append(move)
        board.push(move)
    if not moves:
        return None
    hints = [surname_first(raw.get(side, ""), registry) for side in ("White", "Black")]
    shared = next((hint for hint in hints if hint is not None), None)
    white, white_elo = parse_name(raw.get("White", ""), registry, shared)
    black, black_elo = parse_name(raw.get("Black", ""), registry, shared)
    headers = {
        "Event": text_header(raw.get("Event"), registry),
        "Site": text_header(raw.get("Site"), registry),
        "Date": normalize_date(raw.get("Date", "")),
        "Round": text_header(raw.get("Round"), registry),
        "White": white.text() if white else UNKNOWN,
        "Black": black.text() if black else UNKNOWN,
        "Result": final_result(board, raw.get("Result", "*").strip(), complete),
    }
    for key, from_name in (("WhiteElo", white_elo), ("BlackElo", black_elo)):
        value = raw.get(key, "").strip()
        elo = int(value) if value.isascii() and value.isdigit() and 0 < int(value) < 4000 else from_name
        if elo:
            headers[key] = str(elo)
    if start.fen() == chess.STARTING_FEN:
        opening = openings.classify([move.uci() for move in moves])
        if opening is not None:
            headers["ECO"] = opening.eco
    return Normalized(headers, white, black, start, moves)


def finish(games: list[Normalized]) -> list[Normalized]:
    """
    Unify the names across the whole set (initials -> the fullest spelling of that person) and drop duplicates: of
    identical games the one with more known header values stays. The order of first appearance is kept.
    """
    found = [name for game in games for name in (game.white, game.black) if name is not None]
    best = fullest(found)
    kept: dict[tuple[str, str, str, str], Normalized] = {}
    for game in games:
        for side, name in (("White", game.white), ("Black", game.black)):
            if name is not None:
                game.headers[side] = best[name].text()
        old = kept.get(game.key)
        if old is None or game.known() > old.known():
            kept[game.key] = game
    return list(kept.values())


def to_pgn(game: Normalized) -> str:
    """The game as PGN text in the house style: the ordered headers and the bare main line."""
    out = chess.pgn.Game()
    out.headers.clear()
    for key in ROSTER:
        out.headers[key] = game.headers[key]
    for key in ("WhiteElo", "BlackElo", "ECO"):
        if key in game.headers:
            out.headers[key] = game.headers[key]
    if game.start.fen() != chess.STARTING_FEN:
        out.setup(game.start)
    node: chess.pgn.GameNode = out
    for move in game.moves:
        node = node.add_variation(move)
    exporter = chess.pgn.StringExporter(headers=True, variations=False, comments=False, columns=80)
    return out.accept(exporter)
