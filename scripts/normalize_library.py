"""
Puts the owner's PGN folders into the library's house style once (owner request 15.12.2026, rules in
src/services/pgn_normalize.py), so the files need no further reformatting before `scripts/import_library.py`.

    python scripts/normalize_library.py --source "<folder>=Capablanca" [--source ...] --out <folder>
                                        [--aliases <file.json>] [--overrides <file.json>]

Each --source folder (read recursively) becomes one file "<Collection>.pgn" in --out. Names are unified and duplicates
dropped across all sources together, so the same game in two folders stays in the first one only. --aliases adds
player spellings in the shape of data/library/players.json (the owner's file may hold names written in other scripts,
which the repository may not); a file without player names named "<White>_vs_<Black>_<date>" takes them from its name;
--overrides gives headers for the other files whose players are only in the file name:
{"<folder>/<file>.pgn": {"White": "...", "Black": "...", "Date": "...", "Result": "..."}}. The originals are not
touched. report.txt in --out lists the players with their game counts and every game that kept an unknown player, for
a look before the import.
"""

import argparse
import json
import re
import sys
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from src.services import library, pgn_normalize  # noqa: E402

# The file names of one exporting site: "<White>_vs_<Black>_<YYYY.MM.DD>" (unknown parts as "__"); they name the
# players when the headers are empty.
VS_FILE_NAME = re.compile(r"^(?P<white>.+?)\s*_vs_(?P<black>.+?)\s*_(?P<date>\d{4}\.[\d_]{2}\.[\d_]{2})")


def headers_from_file_name(path: Path) -> dict[str, str]:
    """White, Black and Date from a "<White>_vs_<Black>_<date>" file name; empty for any other name."""
    match = VS_FILE_NAME.match(path.stem)
    if match is None:
        return {}
    return {"White": match["white"], "Black": match["black"], "Date": match["date"].replace("_", "?")}


def source_arg(value: str) -> tuple[Path, str]:
    """ "<folder>=<Collection>" -> (folder, collection name)."""
    folder, sep, collection = value.rpartition("=")
    if not sep or not folder or not collection.strip():
        raise argparse.ArgumentTypeError("expected <folder>=<Collection>")
    return Path(folder), collection.strip()


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--source", action="append", type=source_arg, required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--aliases", type=Path)
    parser.add_argument("--overrides", type=Path)
    args = parser.parse_args()

    files = [pgn_normalize.PLAYERS_FILE] + ([args.aliases] if args.aliases else [])
    registry = pgn_normalize.Registry.load(*files)
    overrides = json.loads(args.overrides.read_text(encoding="utf-8")) if args.overrides else {}

    games: list[pgn_normalize.Normalized] = []
    collection_of: dict[int, str] = {}
    skipped: list[str] = []
    for folder, collection in args.source:
        for path in sorted(folder.rglob("*")):
            if path.suffix.lower() != ".pgn":
                continue
            relative = f"{folder.name}/{path.relative_to(folder).as_posix()}"
            with library.open_pgn(str(path)) as handle:
                for game in library.read_games(handle):
                    nameless = all(game.headers.get(side, "?") in ("", "?") for side in ("White", "Black"))
                    fixes = (headers_from_file_name(path) if nameless else {}) | overrides.get(relative, {})
                    normalized = pgn_normalize.normalize(game, registry, fixes)
                    if normalized is None:
                        skipped.append(relative)
                        continue
                    collection_of[id(normalized)] = collection
                    games.append(normalized)

    kept = pgn_normalize.finish(games)
    args.out.mkdir(parents=True, exist_ok=True)
    by_collection: dict[str, list[str]] = {}
    for done in kept:
        by_collection.setdefault(collection_of[id(done)], []).append(pgn_normalize.to_pgn(done))
    for collection, texts in by_collection.items():
        (args.out / f"{collection}.pgn").write_text("\n\n".join(texts) + "\n", encoding="utf-8", newline="\n")

    players = Counter(name for game in kept for name in (game.headers["White"], game.headers["Black"]))
    unknown = [
        f"{collection_of[id(g)]}: {g.headers['White']} - {g.headers['Black']} {g.headers['Date']}"
        for g in kept
        if pgn_normalize.UNKNOWN in (g.headers["White"], g.headers["Black"])
    ]
    lines = [
        f"games read {len(games)}, kept {len(kept)}, duplicates dropped {len(games) - len(kept)}, "
        f"files without a legal game {len(skipped)}",
        "",
    ]
    lines += [f"{collection}: {len(texts)}" for collection, texts in by_collection.items()]
    lines += ["", "games with an unknown player:", *unknown, "", "players:"]
    lines += [f"{count:4d}  {name}" for name, count in sorted(players.items(), key=lambda item: item[0].lower())]
    lines += ["", "files without a legal game:", *skipped]
    (args.out / "report.txt").write_text("\n".join(lines) + "\n", encoding="utf-8", newline="\n")
    print("\n".join(lines[: len(by_collection) + 2]))


if __name__ == "__main__":
    main()
