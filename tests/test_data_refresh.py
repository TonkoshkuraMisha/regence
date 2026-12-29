"""
The monthly refresh of the Lichess dumps (task 54.8; src/services/data_refresh.py, scripts/refresh_lichess_data.py,
src/services/eval_store.get_store; mini-spec - docs/RESEARCH.md, "Monthly refresh of the Lichess dumps"). A fake
database.lichess.org over a mock transport serves small dumps and their checksum list; the month changes by changing
what it serves (and the injected time). What is proved: a new dump is imported once and the state remembers it; the same
list again downloads nothing; a damaged download, a full disk, a failed download or import import nothing, leave no
file behind, alert, and are tried again at the next check; the API processes open a rebuilt evaluation file within
EVAL_STORE_RECHECK_S without a restart, and a broken one never replaces a working one.
"""

import asyncio
import hashlib
import json
import os
import pathlib
import sys
from compression import zstd
from datetime import UTC, datetime

import chess
import httpx
import pytest
import yaml

from scripts import refresh_lichess_data
from src.core.config import settings
from src.services import data_refresh, eval_store
from src.services.move_check import ENGINE_DEPTH

MONTH_1 = datetime(2026, 12, 2, 7, 0, tzinfo=UTC)
MONTH_2 = datetime(2027, 1, 2, 7, 0, tzinfo=UTC)
ITALIAN = "r1bqkbnr/pppp1ppp/2n5/4p3/2B1P3/5N2/PPPP1PPP/RNBQK2R w KQkq -"


def _eval_dump(cp: int) -> bytes:
    line = {"fen": chess.STARTING_FEN.rsplit(" ", 2)[0],
            "evals": [{"pvs": [{"cp": cp, "line": "e2e4 e7e5"}], "knodes": 1, "depth": ENGINE_DEPTH + 5}]}
    other = {"fen": ITALIAN, "evals": [{"pvs": [{"cp": 30, "line": "d2d3"}], "knodes": 1, "depth": ENGINE_DEPTH + 5}]}
    return zstd.compress((json.dumps(line) + "\n" + json.dumps(other) + "\n").encode())


class FakeLichess:
    """database.lichess.org: the files it serves, their listed checksums (overridable), and the requests it saw."""

    def __init__(self):
        self.files: dict[str, bytes] = {}
        self.listed: dict[str, str] = {}
        self.requests: list[tuple[str, str]] = []
        self.fail: dict[str, int] = {}
        self.no_length = False

    def publish(self, name: str, content: bytes) -> None:
        self.files[name] = content
        self.listed[name] = hashlib.sha256(content).hexdigest()

    def handler(self, request: httpx.Request) -> httpx.Response:
        name = request.url.path.lstrip("/")
        self.requests.append((request.method, name))
        if name in self.fail:
            return httpx.Response(self.fail[name])
        if name == data_refresh.SUMS_NAME:
            return httpx.Response(200, text="".join(f"{sha}  {file}\n" for file, sha in self.listed.items()))
        if name not in self.files:
            return httpx.Response(404)
        body = self.files[name]
        if request.method == "HEAD":
            return httpx.Response(200, headers={} if self.no_length else {"content-length": str(len(body))})
        return httpx.Response(200, content=body)

    def downloads(self) -> list[str]:
        return [name for method, name in self.requests if method == "GET" and name != data_refresh.SUMS_NAME]


@pytest.fixture
def lichess(monkeypatch, tmp_path):
    fake = FakeLichess()
    fake.publish("lichess_db_puzzle.csv.zst", zstd.compress(b"PuzzleId,FEN\nabc,x\n"))
    fake.publish("lichess_db_eval.jsonl.zst", _eval_dump(20))
    monkeypatch.setattr(settings, "DATA_REFRESH_DIR", str(tmp_path / "lichess"))
    monkeypatch.setattr(settings, "DATA_REFRESH_EVAL_OUTPUT", str(tmp_path / "evals" / "evals.bin"))
    monkeypatch.setattr(settings, "DATA_REFRESH_SOURCES", "puzzles,evals")
    monkeypatch.setattr(data_refresh, "_client", lambda: httpx.AsyncClient(
        base_url="https://database.lichess.org", transport=httpx.MockTransport(fake.handler)))
    alerts: list[tuple[str, str]] = []

    async def record_alert(source, code):
        alerts.append((source, code))

    monkeypatch.setattr(data_refresh, "alert", record_alert)
    fake.alerts = alerts
    return fake


@pytest.fixture
def importers(monkeypatch):
    """The puzzle import is proved in its own tests: here it records what it was given; evals build for real."""
    seen: list[tuple[str, bytes]] = []

    async def import_puzzles(dump: pathlib.Path):
        seen.append(("puzzles", await asyncio.to_thread(dump.read_bytes)))
        return {"added": 1}

    return {"puzzles": import_puzzles, "evals": refresh_lichess_data.build_evals}, seen


PLENTY = lambda path: 10**15  # noqa: E731 - free disk of a test: always enough


async def test_a_new_dump_is_imported_once_and_remembered(lichess, importers):
    table, seen = importers
    outcomes = await data_refresh.refresh(table, now=MONTH_1, free_bytes=PLENTY)
    assert outcomes == {"puzzles": "imported", "evals": "imported"}
    assert seen == [("puzzles", lichess.files["lichess_db_puzzle.csv.zst"])]  # the checked bytes, as published
    store = eval_store.EvalStore(pathlib.Path(settings.DATA_REFRESH_EVAL_OUTPUT))
    try:
        assert store.lookup(chess.Board()).cp_white == 20
    finally:
        store.close()
    state = data_refresh.read_state()
    assert state["puzzles"]["sha256"] == lichess.listed["lichess_db_puzzle.csv.zst"]
    assert state["evals"]["imported_at"] == MONTH_1.isoformat() and state["evals"]["last_error"] is None
    # The dumps are gone, nothing partial is left: only the state.
    assert sorted(os.listdir(settings.DATA_REFRESH_DIR)) == sorted([data_refresh.STATE_NAME] + _lock_files())

    # The same list the next day: nothing is downloaded.
    lichess.requests.clear()
    assert await data_refresh.refresh(table, now=MONTH_1, free_bytes=PLENTY) == {"puzzles": "current",
                                                                                 "evals": "current"}
    assert lichess.downloads() == []

    # Next month only the evaluations changed: only they are downloaded and rebuilt.
    lichess.publish("lichess_db_eval.jsonl.zst", _eval_dump(35))
    assert await data_refresh.refresh(table, now=MONTH_2, free_bytes=PLENTY) == {"puzzles": "current",
                                                                                 "evals": "imported"}
    assert lichess.downloads() == ["lichess_db_eval.jsonl.zst"]
    store = eval_store.EvalStore(pathlib.Path(settings.DATA_REFRESH_EVAL_OUTPUT))
    try:
        assert store.lookup(chess.Board()).cp_white == 35
    finally:
        store.close()
    assert data_refresh.read_state()["evals"]["imported_at"] == MONTH_2.isoformat()
    assert lichess.alerts == []


async def test_a_damaged_download_is_never_imported_and_is_tried_again(lichess, importers, monkeypatch):
    table, seen = importers
    monkeypatch.setattr(settings, "DATA_REFRESH_SOURCES", "puzzles")
    lichess.listed["lichess_db_puzzle.csv.zst"] = "0" * 64  # the list and the file disagree
    assert await data_refresh.refresh(table, now=MONTH_1, free_bytes=PLENTY) == {"puzzles": "checksum_mismatch"}
    assert seen == [] and lichess.alerts == [("puzzles", "checksum_mismatch")]
    # no partial file
    assert sorted(os.listdir(settings.DATA_REFRESH_DIR)) == sorted([data_refresh.STATE_NAME] + _lock_files())
    state = data_refresh.read_state()["puzzles"]
    assert state["last_error"] == "checksum_mismatch" and "sha256" not in state
    # Fixed upstream: the next check imports it.
    lichess.publish("lichess_db_puzzle.csv.zst", lichess.files["lichess_db_puzzle.csv.zst"])
    assert await data_refresh.refresh(table, now=MONTH_1, free_bytes=PLENTY) == {"puzzles": "imported"}


async def test_a_full_disk_downloads_nothing(lichess, importers):
    table, seen = importers
    size = len(lichess.files["lichess_db_eval.jsonl.zst"])
    assert data_refresh.room_needed(data_refresh.SOURCES[1], size) > data_refresh.DISK_MARGIN
    tight = lambda path: data_refresh.DISK_MARGIN  # noqa: E731 - the margin alone: no dump fits beside it
    outcomes = await data_refresh.refresh(table, now=MONTH_1, free_bytes=tight)
    assert outcomes == {"puzzles": "no_room", "evals": "no_room"}
    assert lichess.downloads() == [] and seen == []
    assert ("evals", "no_room") in lichess.alerts


async def test_a_failed_download_or_import_leaves_nothing_and_alerts(lichess, importers, monkeypatch):
    table, _ = importers
    lichess.fail["lichess_db_eval.jsonl.zst"] = 503

    async def broken_import(dump):
        raise RuntimeError("disk error")

    table = {**table, "puzzles": broken_import}
    outcomes = await data_refresh.refresh(table, now=MONTH_1, free_bytes=PLENTY)
    assert outcomes == {"puzzles": "import_failed", "evals": "download_failed"}
    assert sorted(lichess.alerts) == [("evals", "download_failed"), ("puzzles", "import_failed")]
    assert sorted(os.listdir(settings.DATA_REFRESH_DIR)) == sorted([data_refresh.STATE_NAME] + _lock_files())
    assert not pathlib.Path(settings.DATA_REFRESH_EVAL_OUTPUT).exists()  # noqa: ASYNC240
    assert "sha256" not in data_refresh.read_state()["puzzles"]  # a failed import is never remembered as done
    # Both recover: the next check imports them.
    del lichess.fail["lichess_db_eval.jsonl.zst"]
    outcomes = await data_refresh.refresh(importers[0], now=MONTH_1, free_bytes=PLENTY)
    assert outcomes == {"puzzles": "imported", "evals": "imported"}


async def test_no_checksum_list_no_refresh(lichess, importers):
    table, seen = importers
    lichess.fail[data_refresh.SUMS_NAME] = 500
    outcomes = await data_refresh.refresh(table, now=MONTH_1, free_bytes=PLENTY)
    assert outcomes == {"puzzles": "sums_unavailable", "evals": "sums_unavailable"}
    assert lichess.downloads() == [] and seen == [] and lichess.alerts == [("all", "sums_unavailable")]


def test_the_checksum_list_as_lichess_writes_it():
    text = ("4bb4d8d0582bd8892a1476fe95bb1ffc3af77ecee97540aeb6f0c6e52e228b7e  lichess_db_eval.json.zst\n"
            "5CA83388981FF2F480EBC2E18F532BEF820EC89312EC0583CD5C19A9D52EF12A *lichess_db_puzzle.csv.zst\n"
            "not a line\nshort  file\n")
    assert data_refresh.parse_sums(text) == {
        "lichess_db_eval.json.zst": "4bb4d8d0582bd8892a1476fe95bb1ffc3af77ecee97540aeb6f0c6e52e228b7e",
        "lichess_db_puzzle.csv.zst": "5ca83388981ff2f480ebc2e18f532bef820ec89312ec0583cd5c19a9d52ef12a"}
    sources = list(data_refresh.SOURCES)
    sums = {"lichess_db_puzzle.csv.zst": "a" * 64}
    assert data_refresh.due(sources, sums, {}) == [sources[0]]  # evals not listed: not due
    assert data_refresh.due(sources, sums, {"puzzles": {"sha256": "a" * 64}}) == []


@pytest.fixture
def served(tmp_path, monkeypatch):
    """EVAL_STORE_PATH set to a built file, the process clock under the test's hand."""
    clock = {"now": 1000.0}
    monkeypatch.setattr(eval_store, "_clock", lambda: clock["now"])
    path = tmp_path / "evals.bin"
    monkeypatch.setattr(settings, "EVAL_STORE_PATH", str(path))
    eval_store.reset_store()
    yield path, clock
    eval_store.reset_store()


def _build(tmp_path: pathlib.Path, target: pathlib.Path, cp: int) -> None:
    from scripts.build_eval_store import build

    dump = tmp_path / f"dump{cp}.jsonl.zst"
    dump.write_bytes(_eval_dump(cp))
    build(dump, target, tmp=tmp_path)


# Windows refuses to rename over a mapped file; production and CI are Linux, where the rename is atomic.
LINUX_RENAME = pytest.mark.skipif(sys.platform == "win32", reason="Windows cannot replace a mapped file")


@LINUX_RENAME
def test_a_rebuilt_file_answers_within_the_recheck_without_a_restart(served, tmp_path):
    path, clock = served
    _build(tmp_path, path, 20)
    first = eval_store.get_store()
    assert first.lookup(chess.Board()).cp_white == 20
    _build(tmp_path, path, 35)  # renamed over the mapped file, as the refresh does
    clock["now"] += eval_store.EVAL_STORE_RECHECK_S - 1
    assert eval_store.get_store() is first  # not looked at yet: no stat on every lookup
    assert first.lookup(chess.Board()).cp_white == 20  # the old mapping still reads
    clock["now"] += 1
    second = eval_store.get_store()
    assert second is not first and second.lookup(chess.Board()).cp_white == 35
    clock["now"] += eval_store.EVAL_STORE_RECHECK_S
    assert eval_store.get_store() is second  # unchanged file: the same store


@LINUX_RENAME
def test_a_broken_new_file_never_replaces_a_working_one(served, tmp_path):
    path, clock = served
    _build(tmp_path, path, 20)
    first = eval_store.get_store()
    broken = tmp_path / "broken.bin"
    broken.write_bytes(b"not an evaluation store")
    os.replace(broken, path)
    clock["now"] += eval_store.EVAL_STORE_RECHECK_S
    assert eval_store.get_store() is first


def test_a_file_built_after_start_is_opened_without_a_restart(served, tmp_path):
    path, clock = served
    assert eval_store.get_store() is None  # no file yet: the engine answers
    _build(tmp_path, path, 20)
    clock["now"] += eval_store.EVAL_STORE_RECHECK_S
    assert eval_store.get_store().lookup(chess.Board()).cp_white == 20


def test_the_service_runs_at_low_priority_with_its_own_limits_and_only_when_enabled():
    compose = yaml.safe_load((pathlib.Path(__file__).resolve().parent.parent / "docker-compose.prod.yml")
                             .read_text(encoding="utf-8"))
    service = compose["services"]["data-refresh"]
    assert service["command"] == ["python", "-m", "scripts.refresh_lichess_data", "loop"]
    assert service["profiles"] == ["data-refresh"]  # started only when the owner turns it on
    assert float(str(service["cpus"]).split(":-")[-1].rstrip("}")) <= 1.0
    assert service["mem_limit"] and service["pids_limit"]
    # nice orders work only inside a container; between containers the CPU weight does (task 39.198).
    for name in ("data-refresh", "puzzles"):
        shares = int(str(compose["services"][name]["cpu_shares"]).split(":-")[-1].rstrip("}"))
        assert shares < 1024, name  # below Docker's default weight of the API and the workers
    env = service["environment"]
    assert env["DB_POOL_SIZE"] == "1" and env["DB_MAX_OVERFLOW"] == "0" and env["DB_STATEMENT_TIMEOUT_MS"] == "0"
    mounts = " ".join(service["volumes"])
    assert "./data/lichess:/srv/lichess" in mounts and "./data/evals:/srv/evals" in mounts


async def test_leftovers_of_a_killed_refresh_are_removed_first(lichess, importers):
    """A killed container runs no cleanup: the dump, partial files, the busy mark and the build's buckets stay."""
    folder = pathlib.Path(settings.DATA_REFRESH_DIR)
    output = pathlib.Path(settings.DATA_REFRESH_EVAL_OUTPUT)
    await asyncio.to_thread(_leave_leftovers, folder, output)
    outcomes = await data_refresh.refresh(importers[0], now=MONTH_1, free_bytes=PLENTY)
    assert outcomes == {"puzzles": "imported", "evals": "imported"}
    assert sorted(os.listdir(folder)) == sorted([data_refresh.STATE_NAME] + _lock_files())
    assert sorted(os.listdir(output.parent)) == ["evals.bin"]


def _leave_leftovers(folder: pathlib.Path, output: pathlib.Path) -> None:
    folder.mkdir(parents=True)
    output.parent.mkdir(parents=True)
    (folder / "lichess_db_eval.jsonl.zst").write_bytes(b"x" * 10)
    (folder / "lichess_db_puzzle.csv.zst.partial").write_bytes(b"x")
    (folder / data_refresh.BUSY_NAME).write_text("evals")
    (output.parent / "evals.bin.partial").write_bytes(b"x")
    (output.parent / "tmpab12cd").mkdir()
    (output.parent / "tmpab12cd" / "000.bin").write_bytes(b"x")


def _lock_files() -> list[str]:
    return [] if sys.platform == "win32" else [data_refresh.LOCK_NAME]


async def test_a_full_disk_while_downloading_is_an_outcome_not_a_crash(lichess, importers, monkeypatch):
    real_open = pathlib.Path.open

    def full_disk(self, mode="r", *args, **kwargs):
        if self.name.endswith(".zst" + data_refresh.PARTIAL_SUFFIX) and "w" in mode:
            raise OSError(28, "No space left on device")
        return real_open(self, mode, *args, **kwargs)

    monkeypatch.setattr(pathlib.Path, "open", full_disk)
    outcomes = await data_refresh.refresh(importers[0], now=MONTH_1, free_bytes=PLENTY)
    assert outcomes == {"puzzles": "disk_error", "evals": "disk_error"}
    assert ("puzzles", "disk_error") in lichess.alerts and importers[1] == []
    assert "sha256" not in data_refresh.read_state()["puzzles"]


async def test_no_size_means_no_download(lichess, importers):
    lichess.no_length = True  # the disk check would have nothing to check
    outcomes = await data_refresh.refresh(importers[0], now=MONTH_1, free_bytes=PLENTY)
    assert outcomes == {"puzzles": "size_unknown", "evals": "size_unknown"}
    assert lichess.downloads() == []


async def test_an_empty_rebuild_never_replaces_a_working_base(lichess, importers, monkeypatch):
    """A dump whose format changed keeps no record: the base stays and the checksum is not remembered."""
    table, _ = importers
    monkeypatch.setattr(settings, "DATA_REFRESH_SOURCES", "evals")
    assert await data_refresh.refresh(table, now=MONTH_1, free_bytes=PLENTY) == {"evals": "imported"}
    lichess.publish("lichess_db_eval.jsonl.zst", zstd.compress(b'{"position": "a new format"}\n'))
    assert await data_refresh.refresh(table, now=MONTH_2, free_bytes=PLENTY) == {"evals": "import_failed"}
    store = eval_store.EvalStore(pathlib.Path(settings.DATA_REFRESH_EVAL_OUTPUT))
    try:
        assert store.lookup(chess.Board()).cp_white == 20  # the previous month's base
    finally:
        store.close()
    assert data_refresh.read_state()["evals"]["imported_at"] == MONTH_1.isoformat()


@pytest.mark.skipif(sys.platform == "win32", reason="flock is Linux's; production runs there")
async def test_a_second_run_waits_for_the_first(lichess, importers):
    folder = pathlib.Path(settings.DATA_REFRESH_DIR)
    await asyncio.to_thread(folder.mkdir, parents=True)
    held = data_refresh._lock(folder)
    try:
        assert await data_refresh.refresh(importers[0], now=MONTH_1, free_bytes=PLENTY) == {"puzzles": "busy",
                                                                                            "evals": "busy"}
        assert lichess.requests == []
    finally:
        held.close()


async def test_an_alert_that_cannot_be_sent_never_ends_the_refresh(monkeypatch):
    monkeypatch.setattr(settings, "DATA_REFRESH_ALERT_WEBHOOK_URL", "not a url at all")
    await data_refresh.alert("evals", "no_room")  # logged, not raised


async def test_the_loop_survives_an_unexpected_failure(monkeypatch):
    calls = {"refresh": 0}

    async def broken_refresh(importers):
        calls["refresh"] += 1
        raise RuntimeError("unexpected")

    class Stop(Exception):
        pass

    async def stop_sleep(seconds):
        raise Stop

    async def no_alert(source, code):
        pass

    monkeypatch.setattr(data_refresh, "refresh", broken_refresh)
    monkeypatch.setattr(data_refresh, "alert", no_alert)
    monkeypatch.setattr(refresh_lichess_data.asyncio, "sleep", stop_sleep)
    with pytest.raises(Stop):
        await refresh_lichess_data.loop()
    assert calls["refresh"] == 1  # the failure was caught; the loop went on to wait for the next check


def test_the_work_runs_at_the_lowest_priority_before_anything_starts(monkeypatch):
    order: list[str] = []
    monkeypatch.setattr(sys, "argv", ["refresh_lichess_data", "once"])
    monkeypatch.setattr(refresh_lichess_data, "setup_logging", lambda component: order.append("logging"))
    monkeypatch.setattr(refresh_lichess_data.os, "nice", lambda n: order.append(f"nice {n}"), raising=False)

    def fake_run(coroutine):
        coroutine.close()
        order.append("run")
        return {"puzzles": "current"}

    monkeypatch.setattr(refresh_lichess_data.asyncio, "run", fake_run)
    with pytest.raises(SystemExit) as stopped:
        refresh_lichess_data.main()
    assert stopped.value.code == 0
    assert order == ["logging", "nice 19", "run"]


def test_an_update_never_kills_a_running_refresh():
    script = (pathlib.Path(__file__).resolve().parent.parent / "scripts" / "deploy" / "update.sh").read_text(
        encoding="utf-8")
    assert "grep -vxE 'api|web|migrate|data-refresh'" in script
    assert f"data/lichess/{data_refresh.BUSY_NAME}" in script


def test_an_evaluation_base_of_an_older_format_is_rebuilt_though_its_dump_was_imported(tmp_path, monkeypatch):
    """Task 54.10: a base of polyglot keys (RGEVAL01) - built before the key changed, or finished by a refresh on the
    previous image during an update - is refused by the API; the refresh must rebuild it at once, not wait a month for
    Lichess's next dump whose checksum it has not imported."""
    output = tmp_path / "evals.bin"
    monkeypatch.setattr(settings, "DATA_REFRESH_EVAL_OUTPUT", str(output))
    sources = list(data_refresh.SOURCES)
    sums = {source.file_name: "a" * 64 for source in sources}
    state = {source.name: {"sha256": "a" * 64} for source in sources}
    output.write_bytes(eval_store.HEADER.pack(b"RGEVAL01", 0))
    assert data_refresh.due(sources, sums, state) == [sources[1]]
    output.write_bytes(eval_store.HEADER.pack(eval_store.MAGIC, 0))
    assert data_refresh.due(sources, sums, state) == []
    output.unlink()
    assert data_refresh.due(sources, sums, state) == [sources[1]]  # no base at all: build it
