# --- FILE: src/db/seed.py ---
"""
The champions' game archive: loading PGN into the users and games tables.

Who is in the archive: 38 masters from CHAMPIONS_META (task 48.38) - 19 world champions from Steinitz to Sindarov, three
FIDE world champions of the split title, twelve title challengers and four great players who never played for the title
(Rubinstein, Keres, Geller, Korchnoi). In the code and below they are all called "champion"; the page that lists them
is frontend/src/config/champions.ts.

Where the data comes from: a champion's game file is looked up in src/db/data/pgns and data/pgns; if it is absent - it is
downloaded from
pgnmentor.com (PGN_MENTOR_BASE_URL) and saved to src/db/data/pgns. The list of champions, their canonical names and
historical ratings - CHAMPIONS_META. Rights to the source - ATTRIBUTION.md, the "Open questions" section.

How it is stored: the champion and their opponents are users records with the is_bot flag and a marker instead of a password
(one cannot log in as them,
they do not get into the leaderboard); games - games with the COMPLETED status, date, place and opening code
from the PGN headers. A rerun creates no duplicates: a game whose players and moves are already in the database (whatever
its headers say, for example the same game from another champion's file) is skipped.

ensure_champion_seeded is also called lazily - when a champion's page is opened (src/api/profile._find_user): until the
champion's own file has been read (a row in archive_loads, src/models/archive_load.py), the file is read and the missing
games are added; after that the call returns the record at once. Having games is not enough: games against other
champions arrive from their files, and that check left nine world champions without their own games. A failed download
is not retried for DOWNLOAD_RETRY_S seconds, so a visited page does not hit pgnmentor.com on every request. The full
import is `python -m src.db.seed`.
"""

import asyncio
import io
import logging
import os
import re
import sys
import time
import zipfile
from pathlib import Path

import requests
from sqlalchemy import func, or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from src.core.types import JsonObject
from src.db.session import AsyncSessionLocal
from src.models.archive_load import ArchiveLoad
from src.models.game import Game, GameStatus
from src.models.user import User
from src.services.game_engine import normalize_pgn_text, normalize_result
from src.services.player_kinds import archive_player

logger = logging.getLogger(__name__)

PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent
PRIMARY_PGNS_DIR = PROJECT_ROOT / "src" / "db" / "data" / "pgns"
PGNS_DIRS = [
    PRIMARY_PGNS_DIR,
    PROJECT_ROOT / "data" / "pgns",
]

PGN_MENTOR_BASE_URL = "https://www.pgnmentor.com/players"

# The key is the surname in lower case (the champion is found by it from the profile address). id is the PGN file name
# (Steinitz.pgn),
# canonical is the record name in users and on the page, rating is a nominal historical rating (set in all four
# categories), exclude is parts of names of namesakes whose games occur in the same file and are not attributed to the
# champion.
CHAMPIONS_META: dict[str, JsonObject] = {
    "steinitz": {"id": "Steinitz", "canonical": "Steinitz, Wilhelm", "rating": 2650, "exclude": ()},
    "lasker": {"id": "Lasker", "canonical": "Lasker, Emanuel", "rating": 2720,
               "exclude": ("edward", "berthold", "alfred")},
    "rubinstein": {"id": "Rubinstein", "canonical": "Rubinstein, Akiba", "rating": 2690, "exclude": ("simon",)},
    "capablanca": {"id": "Capablanca", "canonical": "Capablanca, Jose Raul", "rating": 2725, "exclude": ()},
    "alekhine": {"id": "Alekhine", "canonical": "Alekhine, Alexander", "rating": 2690, "exclude": ("alexei",)},
    "euwe": {"id": "Euwe", "canonical": "Euwe, Max", "rating": 2650, "exclude": ()},
    "keres": {"id": "Keres", "canonical": "Keres, Paul", "rating": 2670, "exclude": ()},
    "botvinnik": {"id": "Botvinnik", "canonical": "Botvinnik, Mikhail", "rating": 2720, "exclude": ()},
    "geller": {"id": "Geller", "canonical": "Geller, Efim", "rating": 2665, "exclude": ("jakov",)},
    "korchnoi": {"id": "Korchnoi", "canonical": "Korchnoi, Viktor", "rating": 2695, "exclude": ()},
    "smyslov": {"id": "Smyslov", "canonical": "Smyslov, Vasily", "rating": 2690, "exclude": ()},
    "tal": {"id": "Tal", "canonical": "Tal, Mikhail", "rating": 2705, "exclude": ()},
    "petrosian": {"id": "Petrosian", "canonical": "Petrosian, Tigran", "rating": 2690,
                  "exclude": ("tigran l", "arshak", "manuel")},
    "spassky": {"id": "Spassky", "canonical": "Spassky, Boris", "rating": 2690, "exclude": ()},
    "fischer": {"id": "Fischer", "canonical": "Fischer, Robert James", "rating": 2785, "exclude": ("julie",)},
    "karpov": {"id": "Karpov", "canonical": "Karpov, Anatoly", "rating": 2780, "exclude": ()},
    "kasparov": {"id": "Kasparov", "canonical": "Kasparov, Garry", "rating": 2851, "exclude": ("sergey",)},
    "kramnik": {"id": "Kramnik", "canonical": "Kramnik, Vladimir", "rating": 2817, "exclude": ()},
    "anand": {"id": "Anand", "canonical": "Anand, Viswanathan", "rating": 2817, "exclude": ()},
    "carlsen": {"id": "Carlsen", "canonical": "Carlsen, Magnus", "rating": 2882, "exclude": ("henrik",)},
    "ding": {"id": "Ding", "canonical": "Ding, Liren", "rating": 2816, "exclude": ("yilun",)},
    # Task 48.38 (owner decision 26.12.2026): the world champions after Ding, the FIDE world champions of the split
    # title and the title challengers. Ratings are the peak FIDE ratings; before the Elo list (Marshall, Tarrasch,
    # Schlechter, Bogoljubow, Bronstein) a nominal one, as for the champions of that time above.
    "gukesh": {"id": "Gukesh", "canonical": "Gukesh, Dommaraju", "rating": 2794, "exclude": ()},
    "sindarov": {"id": "Sindarov", "canonical": "Sindarov, Javokhir", "rating": 2782, "exclude": ("islombek",)},
    "ivanchuk": {"id": "Ivanchuk", "canonical": "Ivanchuk, Vasyl", "rating": 2787, "exclude": ()},
    "ponomariov": {"id": "Ponomariov", "canonical": "Ponomariov, Ruslan", "rating": 2764, "exclude": ("boris",)},
    "kasimdzhanov": {"id": "Kasimdzhanov", "canonical": "Kasimdzhanov, Rustam", "rating": 2715, "exclude": ()},
    "topalov": {"id": "Topalov", "canonical": "Topalov, Veselin", "rating": 2816, "exclude": ()},
    "marshall": {"id": "Marshall", "canonical": "Marshall, Frank James", "rating": 2620, "exclude": ()},
    "tarrasch": {"id": "Tarrasch", "canonical": "Tarrasch, Siegbert", "rating": 2650, "exclude": ()},
    "schlechter": {"id": "Schlechter", "canonical": "Schlechter, Carl", "rating": 2640, "exclude": ()},
    "bogoljubow": {"id": "Bogoljubow", "canonical": "Bogoljubow, Efim", "rating": 2640, "exclude": ()},
    "bronstein": {"id": "Bronstein", "canonical": "Bronstein, David", "rating": 2650, "exclude": ()},
    "short": {"id": "Short", "canonical": "Short, Nigel", "rating": 2712, "exclude": ("short,p",)},
    "timman": {"id": "Timman", "canonical": "Timman, Jan", "rating": 2680, "exclude": ("anton",)},
    "kamsky": {"id": "Kamsky", "canonical": "Kamsky, Gata", "rating": 2763, "exclude": ()},
    "leko": {"id": "Leko", "canonical": "Leko, Peter", "rating": 2763, "exclude": ()},
    "gelfand": {"id": "Gelfand", "canonical": "Gelfand, Boris", "rating": 2777, "exclude": ()},
    "caruana": {"id": "Caruana", "canonical": "Caruana, Fabiano", "rating": 2844, "exclude": ()},
}

WHITE_TAG_RE = re.compile(r'\[White\s+"([^"]+)"\]')
BLACK_TAG_RE = re.compile(r'\[Black\s+"([^"]+)"\]')
RESULT_TAG_RE = re.compile(r'\[Result\s+"([^"]+)"\]')
DATE_TAG_RE = re.compile(r'\[(?:Event)?Date\s+"([^"]+)"\]')
SITE_TAG_RE = re.compile(r'\[Site\s+"([^"]+)"\]')
ECO_TAG_RE = re.compile(r'\[ECO\s+"([^"]+)"\]')

# A lock per champion - in the memory of one process: two simultaneous opens of the page do not import the file twice.
# There is no lock between uvicorn processes; there the archive_loads primary key lets only one of them commit the read.
_SEED_LOCKS: dict[str, asyncio.Lock] = {}

# Seconds before a failed download of a champion's file is tried again (per process): the page of a champion whose file
# cannot be fetched is still served at once from the games already in the database.
DOWNLOAD_RETRY_S = 600
# The champion id -> the monotonic time of the last failed download.
_DOWNLOAD_FAILED_AT: dict[str, float] = {}
# The clock of the download retry pause; tests substitute it.
_now = time.monotonic

# A PGN header line: dropped when two records of one game are compared by their moves.
_HEADER_LINE_RE = re.compile(r"(?m)^\s*\[[^\]]*\]\s*$")


def extract_pgn_metadata(raw_pgn: str, fallback_result: str = "*") -> dict[str, str | None]:
    """
    The result, date, place and opening code from the PGN headers; what is absent from the headers is an empty value (for the
    result -
    fallback_result, and if that is "*" too - the result at the end of the move record; the result is normalised by
    game_engine.normalize_result).
    The date is the first of the Date and EventDate headers that does not start with "?". Values are truncated to the column
    lengths
    games.
    """
    result_str = fallback_result or "*"
    pgn_date: str | None = None
    site: str | None = None
    eco: str | None = None

    if not raw_pgn:
        return {"result": result_str, "pgn_date": None, "site": None, "eco": None}

    res_match = RESULT_TAG_RE.search(raw_pgn)
    if res_match:
        result_str = res_match.group(1).strip()[:10]
    elif result_str == "*":
        tail_match = re.search(r"(1-0|0-1|1/2-1/2)\s*$", raw_pgn.strip())
        if tail_match:
            result_str = tail_match.group(1)

    for d_match in DATE_TAG_RE.finditer(raw_pgn):
        val = d_match.group(1).strip()
        if val and not val.startswith("?"):
            pgn_date = val[:20]
            break

    s_match = SITE_TAG_RE.search(raw_pgn)
    if s_match and s_match.group(1).strip() != "?":
        site = s_match.group(1).strip()[:100]

    e_match = ECO_TAG_RE.search(raw_pgn)
    if e_match and e_match.group(1).strip() != "?":
        eco = e_match.group(1).strip()[:10]

    return {
        # A non-standard result record (½-½, 1:0, "?") - to one of the values accepted by the CHECK games.result.
        "result": normalize_result(result_str),
        "pgn_date": pgn_date,
        "site": site,
        "eco": eco,
    }


def get_champion_meta(username_or_id: str) -> JsonObject | None:
    """
    A CHAMPIONS_META record by the surname key ("tal") or by the canonical name ("Tal, Mikhail"), case-insensitively;
    None - this is not a champion. The same function is used by registration to check that a champion's name cannot be taken
    (src/api/auth.py).
    """
    key = (username_or_id or "").strip().lower()
    if key in CHAMPIONS_META:
        return CHAMPIONS_META[key]
    for meta in CHAMPIONS_META.values():
        if meta["canonical"].lower() == key:
            return meta
    return None


def find_champion_pgn_file(champ_id: str) -> Path | None:
    """The champion's local PGN file in the archive folders (PGNS_DIRS) or None if there is none."""
    target_lower = f"{champ_id.lower()}.pgn"
    alt_lower = f"{champ_id.lower()}_all_games.pgn"

    for folder in PGNS_DIRS:
        if not folder.exists():
            continue
        for pgn_path in folder.glob("*.pgn"):
            name_low = pgn_path.name.lower()
            if name_low in (target_lower, alt_lower) and pgn_path.stat().st_size > 100:
                return pgn_path
    return None


def _download_champion_pgn_sync(champ_id: str) -> Path | None:
    """
    Downloads a champion's game file from pgnmentor.com and puts it into src/db/data/pgns: first the archive <id>.zip, on
    failure - <id>.pgn. An already downloaded file is not requested again. In tests the network is not touched (returns None).
    The call is synchronous (requests, up to 30 s per request) - from async code only via asyncio.to_thread.
    """
    if "pytest" in sys.modules or os.environ.get("PYTEST_CURRENT_TEST"):
        return None

    PRIMARY_PGNS_DIR.mkdir(parents=True, exist_ok=True)
    target_path = PRIMARY_PGNS_DIR / f"{champ_id}.pgn"
    if target_path.exists() and target_path.stat().st_size > 100:
        return target_path

    headers = {
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) Chrome/131.0.0.0 Safari/537.36",
        "Referer": "https://www.pgnmentor.com/files.html",
    }

    zip_url = f"{PGN_MENTOR_BASE_URL}/{champ_id}.zip"
    pgn_url = f"{PGN_MENTOR_BASE_URL}/{champ_id}.pgn"

    try:
        resp = requests.get(zip_url, headers=headers, timeout=30)
        if resp.status_code == 200 and len(resp.content) > 200:
            with zipfile.ZipFile(io.BytesIO(resp.content)) as zf:
                pgn_members = [m for m in zf.namelist() if m.lower().endswith(".pgn")]
                if pgn_members:
                    raw_bytes = zf.read(pgn_members[0])
                    text = raw_bytes.decode("utf-8", errors="ignore")
                    if "[Event " in text:
                        target_path.write_text(text, encoding="utf-8", newline="")
                        return target_path
    except Exception as exc:
        logger.warning("Failed to download the ZIP for %s (%s), trying the direct .pgn...", champ_id, exc)

    try:
        resp = requests.get(pgn_url, headers=headers, timeout=30)
        if resp.status_code == 200 and "[Event " in resp.text:
            target_path.write_text(resp.text, encoding="utf-8", newline="")
            return target_path
    except Exception as exc:
        logger.error("PGN download error for %s: %s", champ_id, exc)

    return None


def _is_target_champion_name(raw_name: str, champ_key: str, meta: JsonObject) -> bool:
    """Is the name from the PGN header the champion themselves (and not a namesake from the exclude list)?"""
    low = raw_name.lower()
    if any(ex in low for ex in meta.get("exclude", ())):
        return False
    # Reliable matching by surname (even when initials are abbreviated in PGN Mentor)
    surname = meta["canonical"].split(",")[0].strip().lower()
    return surname in low or champ_key in low


def _split_pgn_games(content: str) -> list[str]:
    """Splits a PGN file into separate games (by the Event header) and brings their text to a uniform form."""
    # Files written on Windows in text mode on top of the archive's Windows line endings
    # contain "\r\r\n" - such ones already lie on developers' machines. "\r+\n" is one line break.
    cleaned = re.sub(r"\r+\n|\r", "\n", content.lstrip("\ufeff")).strip()
    if not cleaned:
        return []
    chunks = re.split(r'(?m)^(?=\[Event\s+")', cleaned)
    return [normalize_pgn_text(c) for c in chunks if c.strip() and "[White " in c]


async def ensure_champion_seeded(db: AsyncSession, username_or_id: str) -> User | None:
    """
    Guarantees that the champion and their games are in the database; returns the champion record (None - the name is not from
    CHAMPIONS_META).

    Once the champion's own file has been read (a row in archive_loads), nothing more is done - the file is not re-read,
    and games added to the file later will not get into the database by themselves. Otherwise the champion's and their
    opponents' records are created, the PGN is read (local or downloaded) and the games that are not there yet are added
    (compared by players and moves, _same_game_key), then the read is recorded. Without a file (the download failed) the
    read is not recorded, and the download is tried again after DOWNLOAD_RETRY_S. The file also contains games of
    namesakes - only those where one of the sides is the champion themselves are taken. Simultaneous calls for one
    champion in one process run one after another (_SEED_LOCKS).
    """
    meta = get_champion_meta(username_or_id)
    if not meta:
        return None

    champ_key = meta["id"].lower()
    lock = _SEED_LOCKS.setdefault(champ_key, asyncio.Lock())

    async with lock:
        canonical_name = meta["canonical"]
        res = await db.execute(
            select(User).where(
                or_(User.username == canonical_name, User.username == meta["id"])
            )
        )
        champ_user = res.scalars().first()

        if champ_user is not None and await db.get(ArchiveLoad, meta["id"]) is not None:
            return champ_user

        pgn_file = find_champion_pgn_file(meta["id"])
        if pgn_file is None:
            pgn_file = await _download_with_pause(meta["id"])

        all_users_res = await db.execute(select(User))
        users_by_name: dict[str, User] = {u.username: u for u in all_users_res.scalars().all()}

        if champ_user is None:
            champ_user = archive_player(canonical_name, meta["rating"])
            db.add(champ_user)
            await db.flush()
            users_by_name[canonical_name] = champ_user

        if pgn_file is None or not pgn_file.exists():
            await db.commit()
            return champ_user

        content = pgn_file.read_text(encoding="utf-8", errors="ignore")
        raw_games = _split_pgn_games(content)
        if not raw_games:
            # A broken file is not recorded as read: once it is replaced, the next visit reads it.
            logger.warning("No games in %s for champion %s", pgn_file.name, canonical_name)
            await db.commit()
            return champ_user

        new_opponents: dict[str, User] = {}
        parsed_entries: list[tuple[str, str, JsonObject, str]] = []

        for raw_pgn in raw_games:
            w_match = WHITE_TAG_RE.search(raw_pgn)
            b_match = BLACK_TAG_RE.search(raw_pgn)
            if not w_match or not b_match:
                continue

            w_raw = w_match.group(1).strip()[:50]
            b_raw = b_match.group(1).strip()[:50]
            meta_fields = extract_pgn_metadata(raw_pgn)

            w_name = canonical_name if _is_target_champion_name(w_raw, champ_key, meta) else w_raw
            b_name = canonical_name if _is_target_champion_name(b_raw, champ_key, meta) else b_raw

            if w_name != canonical_name and b_name != canonical_name:
                continue

            for opp_name in (w_name, b_name):
                if opp_name not in users_by_name and opp_name not in new_opponents:
                    # An opponent who is not in CHAMPIONS_META gets the nominal archive rating.
                    opp_meta = get_champion_meta(opp_name)
                    new_opponents[opp_name] = (archive_player(opp_name, opp_meta["rating"]) if opp_meta
                                               else archive_player(opp_name))

            parsed_entries.append((w_name, b_name, meta_fields, raw_pgn))

        if new_opponents:
            db.add_all(new_opponents.values())
            await db.flush()
            users_by_name.update(new_opponents)

        existing_res = await db.execute(
            select(Game.white_player_id, Game.black_player_id, Game.pgn).where(
                or_(Game.white_player_id == champ_user.id, Game.black_player_id == champ_user.id)
            )
        )
        existing_games = {_same_game_key(w, b, pgn) for w, b, pgn in existing_res.all() if pgn}

        games_to_insert: list[Game] = []
        for w_name, b_name, meta_fields, raw_pgn in parsed_entries:
            w_user = users_by_name[w_name]
            b_user = users_by_name[b_name]
            key = _same_game_key(w_user.id, b_user.id, raw_pgn)
            if key in existing_games:
                continue
            existing_games.add(key)

            games_to_insert.append(
                Game(
                    white_player_id=w_user.id,
                    black_player_id=b_user.id,
                    pgn=raw_pgn,
                    status=GameStatus.COMPLETED,
                    result=meta_fields["result"],
                    pgn_date=meta_fields["pgn_date"],
                    site=meta_fields["site"],
                    eco=meta_fields["eco"],
                    # The flag stays True, but the rating is not computed from archive games: they have no
                    # *_initial_rating and *_rating_delta, so they do not get into the rating history.
                    is_rated=True,
                )
            )

        if games_to_insert:
            db.add_all(games_to_insert)
        db.add(ArchiveLoad(champion=meta["id"], source_file=pgn_file.name[:120], games_added=len(games_to_insert)))

        try:
            await db.commit()
        except IntegrityError:
            # Another process recorded the same read first and has added these games: keep its result.
            await db.rollback()
            logger.info("Champion %s was loaded by another process", canonical_name)
            res = await db.execute(select(User).where(User.username == canonical_name))
            return res.scalars().first()
        logger.info(
            "Imported %d games for champion %s from %s",
            len(games_to_insert),
            canonical_name,
            pgn_file.name,
        )
        return champ_user


def _same_game_key(white_id: int, black_id: int, pgn: str) -> tuple[int, int, str]:
    """
    What makes two records one game: the same players and the same move text. Headers are dropped, because the same game
    comes from several champions' files with different Event, Site or Round spellings.
    """
    moves = " ".join(_HEADER_LINE_RE.sub("", pgn).split())
    return white_id, black_id, moves


async def _download_with_pause(champ_id: str) -> Path | None:
    """
    Downloads the champion's file unless the last attempt failed less than DOWNLOAD_RETRY_S ago; None - no file now.
    The pause keeps a champion page whose file cannot be fetched from waiting on pgnmentor.com at every visit.
    """
    failed_at = _DOWNLOAD_FAILED_AT.get(champ_id)
    if failed_at is not None and _now() - failed_at < DOWNLOAD_RETRY_S:
        return None
    path = await asyncio.to_thread(_download_champion_pgn_sync, champ_id)
    if path is None or not path.exists():
        _DOWNLOAD_FAILED_AT[champ_id] = _now()
        return None
    _DOWNLOAD_FAILED_AT.pop(champ_id, None)
    return path


async def seed_all_champions() -> None:
    """Full archive import: all champions from CHAMPIONS_META, printing the number of games of each."""
    print(f"=== Full import of the archives of 21 world champions (Root: {PROJECT_ROOT}) ===")
    async with AsyncSessionLocal() as db:
        for _, meta in CHAMPIONS_META.items():
            user = await ensure_champion_seeded(db, meta["id"])
            if user:
                count_q = select(func.count(Game.id)).where(
                    or_(Game.white_player_id == user.id, Game.black_player_id == user.id),
                    Game.status == GameStatus.COMPLETED,
                )
                total = (await db.execute(count_q)).scalar() or 0
                print(f"[+] {meta['id']:12s} ({meta['canonical']:24s}): {total:4d} games in the database")
    print("=== Import of all champions completed successfully! ===")


if __name__ == "__main__":
    asyncio.run(seed_all_champions())
