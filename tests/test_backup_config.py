# --- FILE: tests/test_backup_config.py ---
"""
Task 35.11: the backup configuration that RPO and RTO in DEPLOY.md rely on. The restore itself was proved live (a
deleted table brought back to the minute before the mistake, the drill restoring both ways), and CI's production
stack job runs a base backup and the drill on every change; these tests keep the configuration from drifting apart:
WAL archiving in the db service, the archive and the db volume reaching the backup service, the off-server copy taking
WAL and base backups but never half-written files, and the script offering every mode DEPLOY.md names.
"""

import re
from pathlib import Path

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
    # Copied under a temporary name and renamed: the archive never holds half a segment.
    assert "cp %p /wal/%f.tmp && mv /wal/%f.tmp /wal/%f" in command
    # A segment archived twice: an identical copy succeeds, a different one fails (review 2, C-11).
    assert "if test -f /wal/%f; then cmp -s %p /wal/%f; else" in command
    assert any(volume.endswith(":/wal") for volume in _service("db")["volumes"])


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
    # rclone applies the first matching rule: the exclusions of half-written files must come first.
    assert filters[:2] == ["- *.partial/**", "- *.tmp"]
    assert {"+ regence_*.dump", "+ base/base_*/**", "+ wal/*"} <= set(filters)
    assert filters[-1] == "- *"
    assert "BACKUP_OFFSITE_INTERVAL_MIN:-5" in OFFSITE
    # A failed copy reaches the alert webhook too, not only the log (task 42.21).
    assert "BACKUP_ALERT_WEBHOOK_URL" in OFFSITE and "--post-data" in OFFSITE


def test_the_offsite_copy_is_never_deleted_from_the_server_but_its_retention_is_checked():
    """
    Task 45.20 (F-8): the copy was never pruned. The storage's lifecycle rule deletes old files, so the server's key
    needs no delete right; the script only lists and alerts when files outlive BACKUP_OFFSITE_KEEP_DAYS.
    """
    commands = [line.strip() for line in OFFSITE.splitlines() if line.strip().startswith("rclone ")]
    assert commands and all(line.split()[1] in {"copy", "lsf"} for line in commands), commands
    assert "--min-age" in OFFSITE and "BACKUP_OFFSITE_KEEP_DAYS:-30" in OFFSITE
    assert "BACKUP_OFFSITE_KEEP_DAYS" in DEPLOY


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
