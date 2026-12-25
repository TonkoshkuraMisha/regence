"""
Task 51.9: the weekly snapshot check and the restore drill restore into a throwaway side server, never into the live
database server (PGHOST=db). The old check ran CREATE DATABASE and a full pg_restore on the live server: with WAL
archiving on that wrote WAL as large as the database (shipped off the server), doubled its disk and loaded the I/O
of live games.

scripts/backup/pg_backup.sh runs here under a POSIX shell with the PostgreSQL tools replaced by stubs that record
every call with the host it targets: every psql and pg_restore of `verify` and of the drill's dump half must go to
the side server's socket, the side server must be gone afterwards (on failure too), a failed check must still alert,
and the drill's only query to the live server is its read-only count. CI's production stack job runs the same modes
against real PostgreSQL and proves the live server keeps a database the old check would have dropped.

Every test runs under each shell the machine has: dash (Debian's sh), bash and busybox ash (the sh of the image the
backup service runs in). busybox ash and bash (run as bash, not as sh) do not apply set -e inside $(...), where the
drill runs its restores, and dash does. A step that left its failure to set -e there passed under dash alone, so a
base backup that did not unpack still passed the drill (task 39.179). A shell that runs its own tools ahead of PATH
(a standalone busybox build, as on GitHub's runner: its chown and wget never reach the stubs) is skipped.
"""

import io
import os
import shutil
import subprocess
import sys
import tarfile
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts" / "backup" / "pg_backup.sh"
# The shells the script must be right under, each by the command that starts it. dash is Debian's sh (CI's machines),
# busybox ash the sh of postgres:16-alpine (the backup service), and bash a common one.
SHELLS = {"dash": ("dash",), "bash": ("bash",), "busybox ash": ("busybox", "sh")}
# CI must not lose the guard to a skip: there dash and bash are required. GitHub's runner has a standalone busybox build,
# whose shell runs its own chown and wget ahead of the stubs in PATH, so its runs are skipped there (the image's busybox
# looks tools up in PATH, as dash and bash do); the production stack job runs the drill under busybox ash in the image
# itself, on a good and on a damaged base backup.
REQUIRED_ON_CI = {"dash", "bash"}
# A gzip member ends with the checksum and the size of its data, 4 bytes each: overwriting them leaves every file of
# the archive unpackable while tar still exits with an error (the damage of task 39.179).
GZIP_TRAILER = 8

pytestmark = pytest.mark.skipif(sys.platform == "win32", reason="the backup script runs under a POSIX shell (Linux CI)")


def _stubs_stand_in(command: tuple[str, ...], stubs: Path) -> bool:
    """
    Whether the shell runs the tools it finds first in PATH. A standalone busybox build runs its own applets of the same
    names ahead of PATH (chown and wget among TOOLS), so the stubs would neither record nor answer for them: the real
    chown fails without root, the real wget never reaches the alert stub.
    """
    for tool in TOOLS:
        (stubs / tool).write_text(f"#!/bin/sh\necho {tool}\n", encoding="utf-8", newline="\n")
        (stubs / tool).chmod(0o755)
    env = {**os.environ, "PATH": f"{stubs}{os.pathsep}{os.environ['PATH']}"}
    result = subprocess.run([*command, "-c", "; ".join(TOOLS)], env=env, capture_output=True, text=True, timeout=10,
                            check=False)
    return result.stdout.split() == list(TOOLS)


@pytest.fixture(params=sorted(SHELLS))
def shell(request: pytest.FixtureRequest, tmp_path_factory: pytest.TempPathFactory) -> tuple[str, ...]:
    """
    The command that starts this run's shell; the run is skipped where the machine lacks the shell or the shell would
    not use the stubs. On CI a required shell fails instead.
    """
    command = SHELLS[request.param]
    if shutil.which(command[0]) is None or subprocess.run([*command, "-c", "true"], check=False).returncode:
        reason = f"{request.param} is not available here"
    elif not _stubs_stand_in(command, tmp_path_factory.mktemp("stub-probe")):
        reason = f"{request.param} here runs its own tools ahead of PATH (a standalone busybox): the stubs cannot stand in"
    else:
        return command
    if os.environ.get("CI") and request.param in REQUIRED_ON_CI:
        pytest.fail(f"{reason} - on CI the shell guard of task 39.179 would not run")
    pytest.skip(reason)

# One stub for every tool: it records "<tool> host=<target> opts=<PGOPTIONS> <args>" and answers like PostgreSQL
# would for the few queries the script reads back. FAIL_PG_RESTORE=1 makes pg_restore fail, FAIL_LIVE_PSQL=1 every
# query to the live server (PGHOST=db).
STUB = r"""#!/bin/sh
tool="$(basename "$0")"
host="${PGHOST:-}"
prev=""
for arg in "$@"; do
    [ "$prev" = "-h" ] && host="$arg"
    prev="$arg"
done
echo "$tool host=$host opts=${PGOPTIONS:-} $*" >> "$CALLS"
case "$tool" in
    su-exec) shift; exec "$@" ;;
    pg_ctl)
        data=""
        prev=""
        for arg in "$@"; do
            [ "$prev" = "-D" ] && data="$arg"
            prev="$arg"
        done
        # The "server" is the postgres stub, so the script's check of /proc/<pid>/comm sees it run.
        case "$*" in
            *" start"*) "$(dirname "$0")/postgres" 60 >/dev/null 2>&1 &
                        echo "$!" > "$data/postmaster.pid" ;;
            *" stop"*) kill "$(head -n 1 "$data/postmaster.pid")"; rm -f "$data/postmaster.pid" ;;
        esac ;;
    pg_restore) [ "${FAIL_PG_RESTORE:-0}" = 1 ] && exit 1 ;;
    pg_controldata) echo "max_connections setting:              100" ;;
    psql)
        [ "${FAIL_LIVE_PSQL:-0}" = 1 ] && [ "$host" = db ] && exit 1
        case "$*" in
            *version_num*) echo "rev1 users=5 games=7" ;;
            *pg_is_in_recovery*) echo f ;;
            *"max(id)"*) echo "5 7 42" ;;
            *"SELECT count(*), (SELECT count(*) FROM games) FROM users"*) echo "5 7" ;;
            *"SELECT count(*) FROM users"*) echo 5 ;;
        esac ;;
esac
exit 0
"""
TOOLS = ("psql", "pg_restore", "pg_isready", "initdb", "pg_ctl", "pg_controldata", "su-exec", "chown", "wget")


def _environment(tmp_path: Path) -> dict[str, str]:
    stubs = tmp_path / "bin"
    stubs.mkdir()
    for tool in TOOLS:
        (stubs / tool).write_text(STUB, encoding="utf-8", newline="\n")
        (stubs / tool).chmod(0o755)
    # A script's process is named after its file: /proc/<pid>/comm says postgres while it sleeps.
    (stubs / "postgres").write_text('#!/bin/sh\nsleep "$1"\n', encoding="utf-8", newline="\n")
    (stubs / "postgres").chmod(0o755)
    backups = tmp_path / "backups"
    backups.mkdir()
    (backups / "regence_20261201_000000.dump").write_bytes(b"dump")
    return {
        "PATH": f"{stubs}{os.pathsep}{os.environ['PATH']}",
        "CALLS": str(tmp_path / "calls.log"),
        "POSTGRES_USER": "owner",
        "POSTGRES_PASSWORD": "secret",
        "POSTGRES_DB": "regence",
        "PGHOST": "db",
        "BACKUP_DIR": str(backups),
        "BACKUP_SIDE_DIR": str(tmp_path / "side"),
        "BACKUP_ALERT_WEBHOOK_URL": "http://alerts.invalid/hook",
    }


def _run(shell: tuple[str, ...], tmp_path: Path, env: dict[str, str],
         *args: str) -> tuple[subprocess.CompletedProcess[str], list[str]]:
    """Runs the script under `shell` with `args` (the mode and its arguments); its result and the recorded calls."""
    (tmp_path / "side").mkdir(exist_ok=True)
    result = subprocess.run(
        [*shell, str(SCRIPT), *args], env=env, capture_output=True, text=True, timeout=60, check=False
    )
    calls_file = Path(env["CALLS"])
    calls = calls_file.read_text(encoding="utf-8").splitlines() if calls_file.exists() else []
    return result, calls


def _database_calls(calls: list[str]) -> list[str]:
    return [line for line in calls if line.split()[:1] in (["psql"], ["pg_restore"])]


def _stopped(calls: list[str]) -> bool:
    return any(line.startswith("pg_ctl ") and line.endswith(" stop") for line in calls)


def _base_backup(env: dict[str, str], damage: str = "") -> Path:
    """
    A base backup of one file in BACKUP_DIR/base, and the WAL archive. `damage`: "trailer" overwrites the gzip trailer
    (every file still unpacks, tar exits with an error), "cut" keeps the first half of the archive, "link" adds a hard
    link to a missing file (the archive lists cleanly, unpacking it fails).
    """
    base = Path(env["BACKUP_DIR"]) / "base" / "base_20261201_000000"
    base.mkdir(parents=True)
    archive = io.BytesIO()
    with tarfile.open(fileobj=archive, mode="w:gz") as tar:
        content = b"16\n"
        info = tarfile.TarInfo("PG_VERSION")
        info.size = len(content)
        tar.addfile(info, io.BytesIO(content))
        if damage == "link":
            link = tarfile.TarInfo("global")
            link.type, link.linkname = tarfile.LNKTYPE, "missing"
            tar.addfile(link)
    data = archive.getvalue()
    if damage == "trailer":
        data = data[:-GZIP_TRAILER] + b"\xff" * GZIP_TRAILER
    elif damage == "cut":
        data = data[: len(data) // 2]
    (base / "base.tar.gz").write_bytes(data)
    (Path(env["BACKUP_DIR"]) / "wal").mkdir(exist_ok=True)
    return base


def test_verify_restores_into_the_side_server_and_never_touches_the_live_one(tmp_path: Path,
                                                                            shell: tuple[str, ...]) -> None:
    env = _environment(tmp_path)
    result, calls = _run(shell, tmp_path, env, "verify")
    assert result.returncode == 0, result.stdout + result.stderr
    assert "verified regence_20261201_000000.dump: revision rev1 users=5 games=7" in result.stdout
    side = f"host={env['BACKUP_SIDE_DIR']} "
    database_calls = _database_calls(calls)
    assert any(line.startswith("pg_restore ") for line in database_calls)
    assert all(side in line for line in database_calls), database_calls
    assert any("CREATE DATABASE" in line for line in database_calls)    # on the side server, checked above
    assert not any(line.startswith("pg_isready ") for line in calls)   # verify does not even wait for the live db
    assert _stopped(calls) and not (Path(env["BACKUP_SIDE_DIR"]) / "check_pgdata").exists()


def test_a_failed_restore_alerts_and_still_removes_the_side_server(tmp_path: Path, shell: tuple[str, ...]) -> None:
    env = _environment(tmp_path) | {"FAIL_PG_RESTORE": "1"}
    result, calls = _run(shell, tmp_path, env, "verify")
    assert result.returncode == 1
    assert "ERROR: snapshot regence_20261201_000000.dump failed to restore" in result.stdout
    assert any(line.startswith("wget ") and "alerts.invalid" in line for line in calls)
    assert _stopped(calls) and not (Path(env["BACKUP_SIDE_DIR"]) / "check_pgdata").exists()


def test_files_of_a_killed_side_server_are_removed_without_stopping_a_stranger(tmp_path: Path,
                                                                              shell: tuple[str, ...]) -> None:
    """
    The container's /tmp survives a restart, the side server killed with it does not: its postmaster.pid names a
    number another process may hold now. The files go; only a process that is still postgres would be stopped.
    """
    env = _environment(tmp_path)
    stale = tmp_path / "side" / "check_pgdata"
    stale.mkdir(parents=True)
    (stale / "postmaster.pid").write_text(f"{os.getpid()}\n", encoding="utf-8")   # this test, not a postgres
    (stale / "PG_VERSION").write_text("16\n", encoding="utf-8")
    result, calls = _run(shell, tmp_path, env, "verify")
    assert result.returncode == 0, result.stdout + result.stderr
    stops = [line for line in calls if line.startswith("pg_ctl ") and line.endswith(" stop")]
    assert len(stops) == 1, stops    # the fresh server only, not the stranger before it
    assert calls.index(stops[0]) > next(i for i, line in enumerate(calls) if line.startswith("pg_restore "))


def test_the_drill_reads_the_live_counts_read_only_and_restores_both_ways_on_the_side(tmp_path: Path,
                                                                                     shell: tuple[str, ...]) -> None:
    env = _environment(tmp_path)
    _base_backup(env)

    result, calls = _run(shell, tmp_path, env, "drill")
    assert result.returncode == 0, result.stdout + result.stderr
    drill_log = (Path(env["BACKUP_DIR"]) / "drills.log").read_text(encoding="utf-8")
    assert '"ok": true' in drill_log and '"live_users_games": "5 7"' in drill_log
    live = [line for line in _database_calls(calls) if f"host={env['BACKUP_SIDE_DIR']} " not in line]
    assert len(live) == 1, live
    assert live[0].startswith("psql host=db opts=-c default_transaction_read_only=on ")
    assert "CREATE" not in live[0] and "DROP" not in live[0]
    assert sum(line.startswith("pg_ctl ") and line.endswith(" stop") for line in calls) == 2   # both side servers
    assert not (Path(env["BACKUP_SIDE_DIR"]) / "check_pgdata").exists()
    assert not (Path(env["BACKUP_SIDE_DIR"]) / "drill_pgdata").exists()


@pytest.mark.parametrize("damage", ["trailer", "cut"])
def test_a_base_backup_that_does_not_unpack_fails_the_drill(tmp_path: Path, shell: tuple[str, ...],
                                                            damage: str) -> None:
    """
    Task 39.179 (cold audit 25.12): the drill unpacks the base backup inside $(...), where busybox ash and bash do not
    apply set -e, and nothing checked tar's exit. A damaged gzip trailer leaves every file unpacked: the side server
    started, counted the rows and the drill wrote "ok": true for a backup pitr-restore refuses.
    """
    env = _environment(tmp_path)
    base = _base_backup(env, damage)
    result, calls = _run(shell, tmp_path, env, "drill")
    assert result.returncode == 1, result.stdout + result.stderr
    drill_log = (Path(env["BACKUP_DIR"]) / "drills.log").read_text(encoding="utf-8")
    assert '"ok": false' in drill_log and '"pitr_seconds_users_games_lastgame_base": "failed"' in drill_log
    assert '"dump_seconds_users_games_file": "failed"' not in drill_log       # the snapshot half still passed
    assert f"drill: {base.name} could not be prepared for recovery" in result.stderr
    assert any(line.startswith("wget ") and "alerts.invalid" in line for line in calls)
    drill_data = Path(env["BACKUP_SIDE_DIR"]) / "drill_pgdata"
    assert not any(line.startswith("pg_ctl ") and line.endswith(" start") and str(drill_data) in line
                   for line in calls)                                        # no server ran on the bad files
    assert not drill_data.exists()


def _pitr_restore(shell: tuple[str, ...], tmp_path: Path, damage: str) -> tuple[subprocess.CompletedProcess[str], Path,
                                                                                Path, list[Path]]:
    """pitr-restore of a base backup with `damage` over a volume holding PG_VERSION; the result, the base, the
    volume and the copies of its files saved in BACKUP_DIR."""
    env = _environment(tmp_path)
    base = _base_backup(env, damage)
    pgdata = tmp_path / "pgdata"
    pgdata.mkdir()
    (pgdata / "PG_VERSION").write_text("16\n", encoding="utf-8")        # the database files before the restore
    result, _ = _run(shell, tmp_path, env | {"PGDATA_RESTORE": str(pgdata)}, "pitr-restore", base.name)
    return result, base, pgdata, sorted(Path(env["BACKUP_DIR"]).glob("pre_restore_*.tar.gz"))


@pytest.mark.parametrize("damage", ["trailer", "cut"])
def test_a_pitr_restore_of_a_base_that_does_not_unpack_leaves_the_database_files(tmp_path: Path,
                                                                                 shell: tuple[str, ...],
                                                                                 damage: str) -> None:
    """
    The disaster path read the archive only after it had emptied the volume (independent review of 39.179): it is read
    through first now, and an archive that does not unpack leaves the database files where they were.
    """
    result, base, pgdata, saved = _pitr_restore(shell, tmp_path, damage)
    assert result.returncode != 0
    assert f"ERROR: {base.name} does not unpack - the database files were not touched" in result.stdout, (
        result.stdout + result.stderr)
    assert (pgdata / "PG_VERSION").read_text(encoding="utf-8") == "16\n" and not saved
    assert "start the db service now" not in result.stdout


def test_a_pitr_restore_that_fails_to_unpack_after_the_check_says_where_the_old_files_are(
        tmp_path: Path, shell: tuple[str, ...]) -> None:
    """
    An archive that lists cleanly can still fail to unpack (a hard link to a missing file): the files were saved and
    the volume emptied by then, so the message names the copy instead of leaving only tar's error (task 39.179).
    """
    result, base, pgdata, saved = _pitr_restore(shell, tmp_path, "link")
    assert result.returncode != 0
    assert len(saved) == 1
    assert f"ERROR: {base.name} could not be prepared in {pgdata}" in result.stdout, result.stdout + result.stderr
    assert f"saved in {saved[0].name}" in result.stdout
    assert "start the db service now" not in result.stdout


def test_a_drill_that_cannot_read_the_live_counts_fails(tmp_path: Path, shell: tuple[str, ...]) -> None:
    """
    The scheduled drill reads the live counts where set -e does not reach: a failed query left them empty and the
    drill "ok" (independent review of 39.179). It is a failed drill now, written and alerted like the others.
    """
    env = _environment(tmp_path) | {"FAIL_LIVE_PSQL": "1"}
    _base_backup(env)
    result, calls = _run(shell, tmp_path, env, "drill")
    assert result.returncode == 1, result.stdout + result.stderr
    drill_log = (Path(env["BACKUP_DIR"]) / "drills.log").read_text(encoding="utf-8")
    assert '"ok": false' in drill_log and '"live_users_games": "failed"' in drill_log
    assert any(line.startswith("wget ") and "alerts.invalid" in line for line in calls)


def test_a_drill_without_a_snapshot_says_so(tmp_path: Path, shell: tuple[str, ...]) -> None:
    env = _environment(tmp_path)
    _base_backup(env)
    (Path(env["BACKUP_DIR"]) / "regence_20261201_000000.dump").unlink()
    result, _ = _run(shell, tmp_path, env, "drill")
    assert result.returncode == 1
    assert f"drill: no snapshots in {env['BACKUP_DIR']}" in result.stderr
    drill_log = (Path(env["BACKUP_DIR"]) / "drills.log").read_text(encoding="utf-8")
    assert '"dump_seconds_users_games_file": "failed"' in drill_log and '"ok": false' in drill_log
