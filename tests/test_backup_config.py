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


def test_offsite_copy_takes_wal_and_base_backups_but_not_partial_files():
    command = "".join(_service("backup-offsite")["command"])
    filters = re.findall(r"--filter '([^']+)'", command)
    # rclone applies the first matching rule: the exclusions of half-written files must come first.
    assert filters[:2] == ["- *.partial/**", "- *.tmp"]
    assert {"+ regence_*.dump", "+ base/base_*/**", "+ wal/*"} <= set(filters)
    assert filters[-1] == "- *"
    assert "BACKUP_OFFSITE_INTERVAL_MIN:-5" in command
    # A failed copy reaches the alert webhook too, not only the log (task 42.21).
    assert "BACKUP_ALERT_WEBHOOK_URL" in command and "--post-data" in command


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
