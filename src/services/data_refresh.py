# --- FILE: src/services/data_refresh.py ---
"""
The monthly refresh of the imported Lichess dumps (task 54.8; plan - docs/RESEARCH.md, "Monthly refresh of the Lichess
dumps: mini-spec (task 54.8)").

Lichess republishes its puzzle and evaluation dumps every month at https://database.lichess.org (CC0 - ATTRIBUTION.md,
"Data") and lists their SHA-256 in sha256sums.txt there. A check (once every DATA_REFRESH_CHECK_HOURS, run by
scripts/refresh_lichess_data.py in the data-refresh service) reads that small list; a source whose checksum differs from
the one last imported (the state file, STATE_NAME in DATA_REFRESH_DIR), or whose output this version cannot read (the
evaluation base of an older format, task 54.10), is refreshed:

1. free disk is checked first - the dump plus what its import writes (Source.room_factor) must fit with DISK_MARGIN to
   spare, otherwise nothing is downloaded;
2. the dump is streamed to "<name>.partial" with its SHA-256 computed on the way; a checksum that does not match the
   list deletes it - nothing is imported from a damaged or swapped file;
3. the checked file is applied by the source's importer - SOURCES is the registry: puzzles - the resumable import of
   scripts/import_lichess_puzzles.py (new puzzles are added, present ones skipped); evals - scripts/build_eval_store.py
   into DATA_REFRESH_EVAL_OUTPUT, replaced atomically, which the API processes reopen within EVAL_STORE_RECHECK_S
   (src/services/eval_store.get_store);
4. the dump is deleted and the state records the checksum and the time; a failure records its reason instead, and the
   next check tries again.

Every outcome is a log line (refresh_lichess source=... outcome=...), Grafana reads the console; a failure is also
posted to DATA_REFRESH_ALERT_WEBHOOK_URL when it is set. The work runs on at most one core with a low CPU weight
against the other containers (the service's cpu_shares; os.nice only orders its own threads), so the live games come
first. No player data is involved.
"""

import asyncio
import hashlib
import json
import logging
import os
import pathlib
import shutil
import sys
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import UTC, datetime

import httpx

from src.core.config import settings
from src.core.types import JsonObject
from src.services.eval_store import MAGIC as EVAL_MAGIC

logger = logging.getLogger(__name__)

SUMS_NAME = "sha256sums.txt"  # the checksum list at the root of database.lichess.org
STATE_NAME = "refresh-state.json"  # what was last imported, per source, in DATA_REFRESH_DIR
PARTIAL_SUFFIX = ".partial"  # a download in progress; never applied
CHUNK = 1 << 20  # bytes read and hashed per step of a download
HTTP_TIMEOUT_S = 60.0  # per network step (connect, each read) - a stalled download fails instead of hanging
DISK_MARGIN = 5 * 1024**3  # free space left over after a refresh, so the database, its WAL and the logs keep room
USER_AGENT = "regence-data-refresh"  # who downloads, as Lichess asks of automated clients
LOCK_NAME = "refresh.lock"  # the flock that keeps one refresh at a time
# Present while a source is being refreshed: scripts/deploy/update.sh leaves a busy service on its old image instead of
# killing a build of hours (review of 54.8); a leftover after a crash is removed by the next refresh.
BUSY_NAME = "refresh.busy"
BUILD_TMP_PREFIX = "tmp"  # tempfile's prefix of the evaluation build's bucket folders (scripts/build_eval_store.py)


@dataclass(frozen=True)
class Source:
    """
    One imported dump: its name in the state and the settings, its file at database.lichess.org, and the disk its
    refresh needs as a multiple of the download (the dump itself plus what the import writes beside it).
    """

    name: str
    file_name: str
    room_factor: float
    # True when what the last import produced cannot be used any more (a file of an older format): the source is then
    # refreshed even though its published checksum was already imported.
    outdated: Callable[[], bool] = lambda: False


def evals_base_outdated() -> bool:
    """The evaluation base on disk is missing or of another format than this version reads - a base of polyglot keys
    built before task 54.10 (MAGIC RGEVAL01), or one a refresh on the previous image finished during an update. The
    API refuses such a file and the engine answers; without this the base would wait for Lichess's next dump."""
    try:
        with pathlib.Path(settings.DATA_REFRESH_EVAL_OUTPUT).open("rb") as base:
            return base.read(len(EVAL_MAGIC)) != EVAL_MAGIC
    except OSError:
        return True


# The registry (rule 4: a new dump is an entry here plus its importer in IMPORTERS of the script). Room: puzzles - the
# 311 MB dump plus ≈2 GB in PostgreSQL and its WAL (≈7x); evals - the 22.6 GB dump, the ≈5.9 GB output and as much
# temporary space beside it (≈1.6x).
SOURCES: tuple[Source, ...] = (
    Source("puzzles", "lichess_db_puzzle.csv.zst", 7.0),
    Source("evals", "lichess_db_eval.jsonl.zst", 1.6, evals_base_outdated),
)
Importer = Callable[[pathlib.Path], Awaitable[JsonObject]]


def parse_sums(text: str) -> dict[str, str]:
    """The checksum list ("<sha256>  <file>" per line) as file name -> lowercase hex; malformed lines are skipped."""
    sums: dict[str, str] = {}
    for line in text.splitlines():
        parts = line.split()
        if len(parts) == 2 and len(parts[0]) == 64 and all(c in "0123456789abcdefABCDEF" for c in parts[0]):
            sums[parts[1].lstrip("*")] = parts[0].lower()
    return sums


def enabled_sources() -> list[Source]:
    """The sources DATA_REFRESH_SOURCES names (comma-separated), in registry order."""
    wanted = {name.strip() for name in settings.DATA_REFRESH_SOURCES.split(",") if name.strip()}
    return [source for source in SOURCES if source.name in wanted]


def due(sources: list[Source], sums: dict[str, str], state: JsonObject) -> list[Source]:
    """The sources whose published checksum differs from the one last imported, or whose output is outdated
    (Source.outdated); one missing from the list is not due."""
    def imported(source: Source) -> object:
        entry = state.get(source.name)
        return entry.get("sha256") if isinstance(entry, dict) else None  # a hand-edited entry: refresh again

    return [source for source in sources
            if source.file_name in sums and (imported(source) != sums[source.file_name] or source.outdated())]


def room_needed(source: Source, size: int) -> int:
    """Bytes of free disk a refresh of this source needs for a dump of size bytes, with DISK_MARGIN to spare."""
    return int(size * source.room_factor) + DISK_MARGIN


def state_path() -> pathlib.Path:
    """The state file in DATA_REFRESH_DIR."""
    return pathlib.Path(settings.DATA_REFRESH_DIR) / STATE_NAME


def read_state() -> JsonObject:
    """The state file's contents; an absent or unreadable file is an empty state (everything due once)."""
    try:
        data = json.loads(state_path().read_text(encoding="utf-8"))
    except FileNotFoundError:
        return {}
    except (OSError, ValueError) as exc:
        logger.warning("refresh_lichess state %s unreadable, starting over: %s", state_path(), exc)
        return {}
    return data if isinstance(data, dict) else {}


def write_state(state: JsonObject) -> None:
    """Writes the state atomically (a temporary file renamed over it), so a crash never leaves half a file."""
    path = state_path()
    partial = path.with_name(path.name + PARTIAL_SUFFIX)
    partial.write_text(json.dumps(state, indent=2, sort_keys=True), encoding="utf-8")
    os.replace(partial, path)


def _client() -> httpx.AsyncClient:
    """The HTTP client of every request here (tests replace it with a mock transport)."""
    return httpx.AsyncClient(base_url=settings.LICHESS_DATA_URL, timeout=HTTP_TIMEOUT_S, follow_redirects=True,
                             headers={"User-Agent": USER_AGENT})


async def fetch_sums(client: httpx.AsyncClient) -> dict[str, str]:
    """The published checksum list."""
    response = await client.get(f"/{SUMS_NAME}")
    response.raise_for_status()
    return parse_sums(response.text)


async def remote_size(client: httpx.AsyncClient, source: Source) -> int:
    """The dump's size from a HEAD request (Content-Length); 0 when the server does not say."""
    response = await client.head(f"/{source.file_name}")
    response.raise_for_status()
    return int(response.headers.get("content-length") or 0)


class RefreshError(Exception):
    """A refresh that stopped for a known reason (code): the state and the alert carry the code."""

    def __init__(self, code: str):
        super().__init__(code)
        self.code = code


async def download(client: httpx.AsyncClient, source: Source, expected_sha: str, folder: pathlib.Path) -> pathlib.Path:
    """
    Streams the dump to "<file>.partial" in folder, hashing as it goes; on a match renames it to the file and returns
    its path, otherwise deletes it and raises RefreshError("checksum_mismatch").
    """
    target = folder / source.file_name
    partial = folder / (source.file_name + PARTIAL_SUFFIX)
    digest = hashlib.sha256()
    try:
        async with client.stream("GET", f"/{source.file_name}") as response:
            response.raise_for_status()
            out = await asyncio.to_thread(partial.open, "wb")
            try:
                async for chunk in response.aiter_bytes(CHUNK):
                    digest.update(chunk)
                    await asyncio.to_thread(out.write, chunk)
            finally:
                await asyncio.to_thread(out.close)
    except BaseException:
        await asyncio.to_thread(partial.unlink, missing_ok=True)
        raise
    if digest.hexdigest() != expected_sha:
        await asyncio.to_thread(partial.unlink, missing_ok=True)
        raise RefreshError("checksum_mismatch")
    await asyncio.to_thread(os.replace, partial, target)
    return target


async def alert(source: str, code: str) -> None:
    """
    Posts a failure to DATA_REFRESH_ALERT_WEBHOOK_URL when set, as a plain-text body like the backup's alerts
    (scripts/backup/pg_backup.sh), so one webhook serves both. Never raises: an alert that cannot be sent - a bad
    address, a refusal, the network - is logged, and the refresh's own outcome stays what it was.
    """
    url = settings.DATA_REFRESH_ALERT_WEBHOOK_URL
    if not url:
        return
    try:
        async with httpx.AsyncClient(timeout=10.0) as client:
            response = await client.post(url, content=f"regence data refresh failed: {source} - {code}".encode())
            response.raise_for_status()
    except Exception as exc:  # the alert is best effort by design: its failure must not end the refresh
        logger.warning("refresh_lichess alert for %s not sent: %s", source, type(exc).__name__)


def _lock(folder: pathlib.Path) -> object | None:
    """
    The refresh's lock (LOCK_NAME in folder, an exclusive flock released when the process ends, also when killed): two
    runs at once - the loop and a manual `once` - would write the same partial files. None - another run holds it. On a
    system without flock (Windows, development only) the lock is not taken.
    """
    if sys.platform == "win32":
        return True
    import fcntl

    handle = (folder / LOCK_NAME).open("w")
    try:
        fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        handle.close()
        return None
    return handle


def clean_leftovers(folder: pathlib.Path) -> list[str]:
    """
    Removes what an interrupted refresh left (a killed container runs no cleanup): the dumps and partial downloads in
    folder, the busy marker, and in the evaluation output's folder the partial output and the build's temporary bucket
    folders. Called under the lock, before the disk check, so leftovers never fill the disk or block the next refresh.
    Returns the names removed (logged).
    """
    removed: list[str] = []
    names = {source.file_name for source in SOURCES}
    for path in folder.iterdir():
        if path.name in names or path.name.endswith(PARTIAL_SUFFIX) or path.name == BUSY_NAME:
            path.unlink(missing_ok=True)
            removed.append(path.name)
    output = pathlib.Path(settings.DATA_REFRESH_EVAL_OUTPUT)
    if output.parent.is_dir():
        for path in output.parent.iterdir():
            if path.name == output.name + PARTIAL_SUFFIX:
                path.unlink(missing_ok=True)
                removed.append(path.name)
            elif path.is_dir() and path.name.startswith(BUILD_TMP_PREFIX):
                shutil.rmtree(path, ignore_errors=True)
                removed.append(path.name)
    return removed


async def refresh(importers: dict[str, Importer], *, now: datetime | None = None,
                  free_bytes: Callable[[pathlib.Path], int] | None = None) -> JsonObject:
    """
    One check (steps 1-4 of the module docstring) over the enabled sources; returns {source: outcome}. Outcomes:
    "imported", "current" (nothing new), "busy" (another run holds the lock), or a failure code - sums_unavailable,
    no_room, size_unknown, download_failed, disk_error, checksum_mismatch, import_failed. now and free_bytes are
    injected by tests.
    """
    now = now or datetime.now(UTC)
    folder = pathlib.Path(settings.DATA_REFRESH_DIR)
    await asyncio.to_thread(folder.mkdir, parents=True, exist_ok=True)
    sources = enabled_sources()
    lock = await asyncio.to_thread(_lock, folder)
    if lock is None:
        logger.info("refresh_lichess outcome=busy")
        return {source.name: "busy" for source in sources}
    try:
        removed = await asyncio.to_thread(clean_leftovers, folder)
        if removed:
            logger.warning("refresh_lichess removed leftovers of an interrupted refresh: %s", removed)
        return await _refresh_locked(importers, sources, folder, now,
                                     free_bytes or (lambda path: shutil.disk_usage(path).free))
    finally:
        if hasattr(lock, "close"):
            await asyncio.to_thread(lock.close)


async def _refresh_locked(importers: dict[str, Importer], sources: list[Source], folder: pathlib.Path,
                          now: datetime, free: Callable[[pathlib.Path], int]) -> JsonObject:
    """refresh under its lock."""
    state = await asyncio.to_thread(read_state)
    outcomes: JsonObject = {}
    async with _client() as client:
        try:
            sums = await fetch_sums(client)
        except httpx.HTTPError as exc:
            logger.error("refresh_lichess outcome=sums_unavailable error=%s", type(exc).__name__)
            await alert("all", "sums_unavailable")
            return {source.name: "sums_unavailable" for source in sources}
        pending = due(sources, sums, state)
        for source in sources:
            if source not in pending:
                outcomes[source.name] = "current"
        for source in pending:
            outcomes[source.name] = await _refresh_one(client, source, sums[source.file_name], importers, state,
                                                       folder, now, free)
    return outcomes


async def _refresh_one(client: httpx.AsyncClient, source: Source, sha: str, importers: dict[str, Importer],
                       state: JsonObject, folder: pathlib.Path, now: datetime,
                       free: Callable[[pathlib.Path], int]) -> str:
    """One due source, steps 1-4; the outcome. The state is written whatever happens, the checksum only on success."""
    previous = state.get(source.name)
    entry = dict(previous) if isinstance(previous, dict) else {}
    entry["checked_at"] = now.isoformat()
    busy = folder / BUSY_NAME
    dump: pathlib.Path | None = None
    outcome = "import_failed"
    try:
        await asyncio.to_thread(busy.write_text, source.name, encoding="utf-8")
        try:
            size = await remote_size(client, source)
        except ValueError:
            raise RefreshError("size_unknown") from None
        if size <= 0:
            raise RefreshError("size_unknown")  # no size, no disk check: never download blind
        if free(folder) < room_needed(source, size):
            raise RefreshError("no_room")
        try:
            dump = await download(client, source, sha, folder)
        except httpx.HTTPError as exc:
            logger.warning("refresh_lichess source=%s download error %s", source.name, type(exc).__name__)
            raise RefreshError("download_failed") from None
        except OSError as exc:  # a full disk, a folder the service may not write
            logger.warning("refresh_lichess source=%s disk error %s", source.name, exc)
            raise RefreshError("disk_error") from None
        try:
            counts = await importers[source.name](dump)
        except Exception as exc:  # the importer's own failure: logged with its type, retried next check
            logger.exception("refresh_lichess source=%s import error %s", source.name, type(exc).__name__)
            raise RefreshError("import_failed") from None
    except RefreshError as exc:
        outcome = exc.code
        entry["last_error"] = exc.code
        logger.error("refresh_lichess source=%s outcome=%s", source.name, exc.code)
        await alert(source.name, exc.code)
    except httpx.HTTPError as exc:
        outcome = "download_failed"
        entry["last_error"] = outcome
        logger.error("refresh_lichess source=%s outcome=download_failed error=%s", source.name, type(exc).__name__)
        await alert(source.name, outcome)
    except OSError as exc:  # the busy marker or the size request's own files: the disk again
        outcome = "disk_error"
        entry["last_error"] = outcome
        logger.error("refresh_lichess source=%s outcome=disk_error error=%s", source.name, exc)
        await alert(source.name, outcome)
    else:
        outcome = "imported"
        entry.update({"sha256": sha, "imported_at": now.isoformat(), "last_error": None, "counts": counts})
        logger.info("refresh_lichess source=%s outcome=imported counts=%s", source.name, counts)
    finally:
        if dump is not None:
            # The next refresh downloads the next month's file anyway.
            await asyncio.to_thread(dump.unlink, missing_ok=True)
        await asyncio.to_thread(busy.unlink, missing_ok=True)
        state[source.name] = entry
        try:
            await asyncio.to_thread(write_state, state)
        except OSError as exc:
            logger.error("refresh_lichess state not written: %s", exc)
    return outcome
