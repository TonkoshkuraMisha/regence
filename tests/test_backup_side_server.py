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
SHELL = shutil.which("sh")

pytestmark = pytest.mark.skipif(
    SHELL is None or sys.platform == "win32", reason="the backup script runs under a POSIX shell (Linux CI)"
)

# One stub for every tool: it records "<tool> host=<target> opts=<PGOPTIONS> <args>" and answers like PostgreSQL
# would for the few queries the script reads back. FAIL_PG_RESTORE=1 makes pg_restore fail.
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


def _run(tmp_path: Path, env: dict[str, str], mode: str) -> tuple[subprocess.CompletedProcess[str], list[str]]:
    (tmp_path / "side").mkdir(exist_ok=True)
    result = subprocess.run(
        [SHELL or "sh", str(SCRIPT), mode], env=env, capture_output=True, text=True, timeout=60, check=False
    )
    calls_file = Path(env["CALLS"])
    calls = calls_file.read_text(encoding="utf-8").splitlines() if calls_file.exists() else []
    return result, calls


def _database_calls(calls: list[str]) -> list[str]:
    return [line for line in calls if line.split()[:1] in (["psql"], ["pg_restore"])]


def _stopped(calls: list[str]) -> bool:
    return any(line.startswith("pg_ctl ") and line.endswith(" stop") for line in calls)


def test_verify_restores_into_the_side_server_and_never_touches_the_live_one(tmp_path: Path) -> None:
    env = _environment(tmp_path)
    result, calls = _run(tmp_path, env, "verify")
    assert result.returncode == 0, result.stdout + result.stderr
    assert "verified regence_20261201_000000.dump: revision rev1 users=5 games=7" in result.stdout
    side = f"host={env['BACKUP_SIDE_DIR']} "
    database_calls = _database_calls(calls)
    assert any(line.startswith("pg_restore ") for line in database_calls)
    assert all(side in line for line in database_calls), database_calls
    assert any("CREATE DATABASE" in line for line in database_calls)    # on the side server, checked above
    assert not any(line.startswith("pg_isready ") for line in calls)   # verify does not even wait for the live db
    assert _stopped(calls) and not (Path(env["BACKUP_SIDE_DIR"]) / "check_pgdata").exists()


def test_a_failed_restore_alerts_and_still_removes_the_side_server(tmp_path: Path) -> None:
    env = _environment(tmp_path) | {"FAIL_PG_RESTORE": "1"}
    result, calls = _run(tmp_path, env, "verify")
    assert result.returncode == 1
    assert "ERROR: snapshot regence_20261201_000000.dump failed to restore" in result.stdout
    assert any(line.startswith("wget ") and "alerts.invalid" in line for line in calls)
    assert _stopped(calls) and not (Path(env["BACKUP_SIDE_DIR"]) / "check_pgdata").exists()


def test_files_of_a_killed_side_server_are_removed_without_stopping_a_stranger(tmp_path: Path) -> None:
    """
    The container's /tmp survives a restart, the side server killed with it does not: its postmaster.pid names a
    number another process may hold now. The files go; only a process that is still postgres would be stopped.
    """
    env = _environment(tmp_path)
    stale = tmp_path / "side" / "check_pgdata"
    stale.mkdir(parents=True)
    (stale / "postmaster.pid").write_text(f"{os.getpid()}\n", encoding="utf-8")   # this test, not a postgres
    (stale / "PG_VERSION").write_text("16\n", encoding="utf-8")
    result, calls = _run(tmp_path, env, "verify")
    assert result.returncode == 0, result.stdout + result.stderr
    stops = [line for line in calls if line.startswith("pg_ctl ") and line.endswith(" stop")]
    assert len(stops) == 1, stops    # the fresh server only, not the stranger before it
    assert calls.index(stops[0]) > next(i for i, line in enumerate(calls) if line.startswith("pg_restore "))


def test_the_drill_reads_the_live_counts_read_only_and_restores_both_ways_on_the_side(tmp_path: Path) -> None:
    env = _environment(tmp_path)
    base = Path(env["BACKUP_DIR"]) / "base" / "base_20261201_000000"
    base.mkdir(parents=True)
    archive = io.BytesIO()
    with tarfile.open(fileobj=archive, mode="w:gz") as tar:
        content = b"16\n"
        info = tarfile.TarInfo("PG_VERSION")
        info.size = len(content)
        tar.addfile(info, io.BytesIO(content))
    (base / "base.tar.gz").write_bytes(archive.getvalue())
    (Path(env["BACKUP_DIR"]) / "wal").mkdir()

    result, calls = _run(tmp_path, env, "drill")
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
