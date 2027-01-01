# --- FILE: tests/test_backup_config.py ---
"""
Task 35.11: the backup configuration that RPO and RTO in DEPLOY.md rely on. The restore itself was proved live (a
deleted table brought back to the minute before the mistake, the drill restoring both ways), and CI's production
stack job runs a base backup and the drill on every change; these tests keep the configuration from drifting apart:
WAL archiving in the db service, the archive and the db volume reaching the backup service, the off-server copy taking
WAL and base backups but never half-written files, and the script offering every mode DEPLOY.md names.
"""

import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[1]
COMPOSE = yaml.safe_load((ROOT / "docker-compose.prod.yml").read_text(encoding="utf-8"))
SCRIPT = (ROOT / "scripts" / "backup" / "pg_backup.sh").read_text(encoding="utf-8")
DEPLOY = (ROOT / "DEPLOY.md").read_text(encoding="utf-8")


def _service(name: str) -> dict:
    return COMPOSE["services"][name]


def test_database_archives_every_wal_segment_atomically():
    command = " ".join(_service("db")["command"])
    assert "wal_level=replica" in command and "archive_mode=on" in command
    assert "archive_timeout=${WAL_ARCHIVE_TIMEOUT_S:-60}" in command
    # Compressed under a temporary name and renamed: the archive never holds half a segment. Synced before the rename
    # and the folder after it (task 39.213): PostgreSQL drops the segment on success, a crash must not leave an empty .gz.
    assert ("gzip -c %p > /wal/%f.gz.tmp && sync /wal/%f.gz.tmp && mv /wal/%f.gz.tmp /wal/%f.gz && sync /wal"
            in command)
    # A segment archived twice: an identical copy succeeds, a different one fails (review 2, C-11) - compressed or plain.
    assert "if test -f /wal/%f.gz; then gzip -dc /wal/%f.gz | cmp -s %p -;" in command
    assert "elif test -f /wal/%f; then cmp -s %p /wal/%f;" in command
    assert any(volume.endswith(":/wal") for volume in _service("db")["volumes"])


def _archive_command(archive: Path) -> str:
    command = _service("db")["command"]
    line = next(part for part in command if part.startswith("archive_command=")).split("=", 1)[1]
    if sys.platform == "win32":
        # Git Bash's sync opens a file read-only, and Windows refuses to flush such a handle; the server and CI run it.
        line = line.replace("sync ", "true ")
    return line.replace("/wal/", f"{archive.as_posix()}/").replace("sync /wal;", f"sync {archive.as_posix()};")


def _restore_command(archive: str) -> str:
    match = re.search(r'restore_command_for\(\) \{\n\s+echo "(.+)"\n\}', SCRIPT)
    assert match, "pg_backup.sh: restore_command_for not found"
    return match.group(1).replace("$1", archive)


def _run(command: str, segment: str, cwd: Path) -> int:
    """Runs an archive or restore command the way PostgreSQL does: %p relative to the data directory, %f the name."""
    line = command.replace("%p", f"pg_wal/{segment}").replace("%f", segment)
    return subprocess.run(["sh", "-c", line], cwd=cwd, check=False).returncode


@pytest.mark.skipif(not (shutil.which("sh") and shutil.which("gzip") and shutil.which("cmp")), reason="needs sh, gzip, cmp")
def test_wal_is_archived_compressed_and_restored_from_either_form(tmp_path: Path):
    """16.12.2026: the plain archive grew by about 23 GB a day of mostly empty forced segments. A segment is archived as
    <name>.gz, archiving it again is idempotent (identical) or a failure (different), and the restore command of the
    recovery reads a compressed segment and a plain one archived before the change."""
    data, archive = tmp_path / "data", tmp_path / "wal"
    (data / "pg_wal").mkdir(parents=True)
    archive.mkdir()
    segment = "000000010000000800000012"
    body = b"real WAL records" + bytes(16 * 1024 * 1024 - 16)          # a forced switch: a mostly empty 16 MB segment
    (data / "pg_wal" / segment).write_bytes(body)
    archive_command = _archive_command(archive)

    assert _run(archive_command, segment, data) == 0
    stored = archive / f"{segment}.gz"
    assert stored.exists() and not (archive / segment).exists() and not (archive / f"{segment}.gz.tmp").exists()
    assert stored.stat().st_size < 100_000
    assert _run(archive_command, segment, data) == 0           # archived again, identical: success
    (data / "pg_wal" / segment).write_bytes(b"other" + body[5:])
    assert _run(archive_command, segment, data) != 0           # a different segment: a visible failure

    restore_to = tmp_path / "restore"
    (restore_to / "pg_wal").mkdir(parents=True)
    restore = _restore_command(archive.as_posix())
    assert _run(restore, segment, restore_to) == 0
    assert (restore_to / "pg_wal" / segment).read_bytes() == body

    legacy = "000000010000000800000011"                                         # archived plain, before the change
    (archive / legacy).write_bytes(b"old" + bytes(64))
    assert _run(restore, legacy, restore_to) == 0
    assert (restore_to / "pg_wal" / legacy).read_bytes() == b"old" + bytes(64)
    assert _run(restore, "000000010000000800000013", restore_to) != 0  # past the end: recovery stops

    # A compressed segment that does not unpack aborts the recovery (exit > 125) instead of ending it quietly (exit 1).
    broken = "000000010000000800000014"
    (archive / f"{broken}.gz").write_bytes(stored.read_bytes()[:200])
    assert _run(restore, broken, restore_to) == 126


def test_wal_cleanup_and_base_backups_know_the_compressed_names():
    assert 'pg_archivecleanup -x .gz "$WAL_DIR"' in SCRIPT
    assert '"$WAL_DIR"/*.backup "$WAL_DIR"/*.backup.gz' in SCRIPT and "sed 's/\\.gz$//'" in SCRIPT
    assert "restore_command = '$(restore_command_for \"$wal_seen_as\")'" in SCRIPT


def test_only_the_restore_service_can_write_the_database_files():
    volumes = _service("backup")["volumes"]
    assert "${BACKUP_DIR:-./backups}:/backups" in volumes      # the archive is BACKUP_DIR/wal
    assert not any("postgres_data" in volume for volume in volumes)  # review 2, C-11: routine backups cannot touch it
    assert _service("backup")["environment"]["BACKUP_DRILL_EVERY_DAYS"] == "${BACKUP_DRILL_EVERY_DAYS:-30}"
    assert _service("backup")["mem_limit"] and _service("backup")["cpus"]  # the drill cannot starve the API
    restore = _service("backup-restore")
    assert restore["profiles"] == ["restore"]                    # on demand only
    assert "postgres_data:/pgdata" in restore["volumes"]         # pitr-restore writes the database files


def test_replication_login_is_allowed_with_a_password_only():
    hba = (ROOT / "scripts" / "backup" / "pg_hba.conf").read_text(encoding="utf-8")
    rules = [line.split() for line in hba.splitlines() if line.strip() and not line.startswith("#")]
    network_replication = [rule for rule in rules if rule[0] == "host" and rule[1] == "replication"]
    assert network_replication and all(rule[-1] == "scram-sha-256" for rule in network_replication)


OFFSITE = (ROOT / "scripts" / "backup" / "offsite.sh").read_text(encoding="utf-8")


def test_offsite_copy_takes_wal_and_base_backups_but_not_partial_files():
    service = _service("backup-offsite")
    assert service["entrypoint"] == ["sh", "/usr/local/bin/offsite.sh"]
    assert "./scripts/backup/offsite.sh:/usr/local/bin/offsite.sh:ro" in service["volumes"]
    filters = re.findall(r"--filter '([^']+)'", OFFSITE)
    assert OFFSITE.count("--filter '- *'") == 1  # one filter list, shared by copy and prune (rclone_backups)
    # rclone applies the first matching rule: the exclusions of half-written files must come first.
    assert filters[:2] == ["- *.partial/**", "- *.tmp"]
    assert {"+ regence_*.dump", "+ base/base_*/**", "+ wal/*"} <= set(filters)
    assert filters[-1] == "- *"
    assert "BACKUP_OFFSITE_INTERVAL_MIN:-5" in OFFSITE
    # A failed copy reaches the alert webhook too, not only the log (task 42.21).
    assert "BACKUP_ALERT_WEBHOOK_URL" in OFFSITE and "--post-data" in OFFSITE


def test_the_offsite_copy_is_deleted_from_the_server_only_when_pruning_is_on():
    """
    Task 45.20 (F-8): the copy was never pruned. The storage's lifecycle rule deletes old files, so the server's key
    needs no delete right; the script lists and alerts when files outlive BACKUP_OFFSITE_KEEP_DAYS. A storage without a
    lifecycle rule (Google Drive, owner decision of 31.12.2026) is pruned by the script - only with BACKUP_OFFSITE_PRUNE=1,
    off by default, and only files older than BACKUP_OFFSITE_KEEP_DAYS. CI runs both modes (the production stack job).
    """
    lines = [line.strip() for line in OFFSITE.splitlines()]
    commands = [line for line in lines if line.startswith(("rclone ", "rclone_backups ")) and "()" not in line]
    commands += [line[line.index("rclone"):] for line in lines if "$(rclone" in line]
    assert commands and all(line.split()[1] in {"copy", "lsf", "delete", "rmdirs", '"$@"'} for line in commands), commands
    prune = OFFSITE[OFFSITE.index("prune_old() {"):OFFSITE.index("check_retention() {")]
    deletes = [line for line in commands if line.split()[1] == "delete"]
    # The delete goes through the copy's filters, and only after the copy proved fresh (a clock jump empties nothing).
    assert len(deletes) == 1 and deletes[0].startswith("rclone_backups delete") and deletes[0] in prune
    assert '--min-age "${KEEP_DAYS}d"' in deletes[0]
    assert prune.index("copy_is_fresh ||") < prune.index("rclone_backups delete")
    # rmdirs removes only empty folders; `delete --rmdirs` failed on a folder that kept a newer file (checked in the image).
    assert "delete --rmdirs" not in OFFSITE and 'rclone rmdirs --leave-root "$DEST/base"' in prune
    # TD-53: a clock that jumped ahead passes the freshness check; the share of the copy one run may delete is capped.
    assert prune.index('-gt $((MAX_PRUNE_PCT * total))') < prune.index("rclone_backups delete")
    assert 'MAX_PRUNE_PCT="${BACKUP_OFFSITE_PRUNE_MAX_PCT:-50}"' in OFFSITE
    # A file dated ahead of the clock (one set back after running ahead) stops pruning before anything is deleted.
    assert prune.index('--max-age "$ahead"') < prune.index("rclone_backups delete")
    # A leading zero is octal to $(( )) (08 aborts the whole loop): every number the script computes with refuses it.
    assert OFFSITE.count("''|*[!0-9]*|0?*)") == 3 and "''|*[!0-9]*)" not in OFFSITE
    assert _service("backup-offsite")["environment"]["BACKUP_OFFSITE_PRUNE_MAX_PCT"] == "${BACKUP_OFFSITE_PRUNE_MAX_PCT:-50}"
    assert prune.index('[ "$PRUNE" = "1" ] ||') < prune.index("rclone delete")
    assert 'PRUNE="${BACKUP_OFFSITE_PRUNE:-0}"' in OFFSITE
    assert _service("backup-offsite")["environment"]["BACKUP_OFFSITE_PRUNE"] == "${BACKUP_OFFSITE_PRUNE:-0}"
    assert "--min-age" in OFFSITE and "BACKUP_OFFSITE_KEEP_DAYS:-30" in OFFSITE
    assert "BACKUP_OFFSITE_KEEP_DAYS" in DEPLOY and "BACKUP_OFFSITE_PRUNE=1" in DEPLOY


def test_a_snapshot_without_players_fails_the_check():
    """Task 45.20 (F-8): verify used to log the counts of an empty database as a success."""
    verify = SCRIPT[SCRIPT.index("verify_latest() {"):SCRIPT.index("verify_if_due() {")]
    assert 'SELECT count(*) FROM users' in verify
    assert '-lt 1' in verify and "holds no players" in verify


def test_the_check_and_the_drill_restore_only_into_side_servers():
    """
    Task 51.9: verify and the drill's dump half ran CREATE DATABASE and pg_restore on the live server (PGHOST=db). Every
    psql and pg_restore there now names the side server's socket; tests/test_backup_side_server.py runs the modes.
    """
    for start, end in (("verify_latest() {", "verify_if_due() {"), ("drill_dump() {", "drill() {"),
                       ("drill_pitr() {", "drill_dump() {")):
        body = SCRIPT[SCRIPT.index(start):SCRIPT.index(end)]
        calls = re.findall(r"(?:^|[\s(\"$])(psql|pg_restore)\s+([^\n]*)", body)
        assert all(args.startswith('-h "$SIDE_SOCKET"') for _, args in calls), (start, calls)
        assert "DROP DATABASE" not in body
    side = SCRIPT[SCRIPT.index("check_psql() {"):SCRIPT.index("# --- Snapshots")]
    assert 'psql -h "$SIDE_SOCKET" -p "$CHECK_PORT"' in side
    assert 'pg_restore --no-owner --no-privileges -h "$SIDE_SOCKET" -p "$CHECK_PORT"' in side
    assert "listen_addresses=''" in SCRIPT and "archive_mode=off" in SCRIPT
    assert "trap side_remove_all EXIT" in SCRIPT
    # The shell runs the TERM trap only when its foreground command returns: the loop's day-long wait is a background
    # sleep with `wait`, so docker stop between checks reaches the trap at once (review of #857).
    assert re.search(r'sleep "\$\(\(INTERVAL_HOURS \* 3600\)\)" &\s+wait \$!', SCRIPT)


def test_a_restore_drops_the_recovery_settings_of_an_earlier_one():
    """Task 42.21: appending alone kept an old recovery_target_time from a base taken after an earlier restore."""
    body = SCRIPT[SCRIPT.index("prepare_recovery() {"):SCRIPT.index("pitr_restore() {")]
    assert body.index("grep -v -E") < body.index('>> "$data/postgresql.auto.conf"')
    assert "recovery_target[a-z_]*" in body and "restore_command" in body


def test_script_offers_every_mode_deploy_md_names():
    for mode in ("once", "verify", "restore", "base", "drill", "pitr-restore"):
        assert re.search(rf"^    {re.escape(mode)}\)", SCRIPT, re.M), mode
        service = "backup-restore" if mode == "pitr-restore" else "backup"
        assert f"{service} {mode}" in DEPLOY, mode


def test_deploy_md_states_rpo_and_rto():
    assert "RPO" in DEPLOY and "RTO" in DEPLOY
    assert "drills.log" in DEPLOY
