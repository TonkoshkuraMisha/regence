#!/bin/sh
# PostgreSQL backup for docker-compose.prod.yml (the backup service).
#
#   pg_backup.sh loop     - a snapshot right away and then every BACKUP_INTERVAL_HOURS hours (default)
#   pg_backup.sh once     - one snapshot
#   pg_backup.sh verify   - restore the latest snapshot into a temporary database and check it (at least one player)
#   pg_backup.sh restore FILE - restore a snapshot into the working database (stop api and worker first!)
#   pg_backup.sh base     - one base backup for point-in-time recovery
#   pg_backup.sh drill    - the restore drill: the latest snapshot and the latest base backup + WAL are restored on
#                           the side, timed and counted; the result is a line in drills.log
#   pg_backup.sh pitr-restore BASE [TIME] - replace the database files with base backup BASE replayed up to TIME
#                           (default: the end of the WAL archive); the db service must be stopped
#
# Snapshots are pg_dump in custom format (compressed, restored selectively and in parallel by pg_restore),
# named regence_YYYYmmdd_HHMMSS.dump. The file is written to a temporary name and renamed only after
# a successful pg_dump: an interrupted snapshot never looks complete. Snapshots older than
# BACKUP_KEEP_DAYS days are deleted.
#
# In loop mode, once every BACKUP_VERIFY_EVERY_DAYS days (7; 0 - off) a restore check is started after the snapshot.
# A failure of the snapshot or the check is written to the log as an "ERROR" line and, if BACKUP_ALERT_WEBHOOK_URL is set,
# sent as a POST request with text (Slack/Telegram bridge/any receiver). The time of the last check is the file
# .last_verify in BACKUP_DIR. The off-server copy of snapshots is a separate backup-offsite service (offsite.sh, DEPLOY
# section 5).
#
# Point-in-time recovery (task 35.11): the db service archives every finished WAL segment into BACKUP_DIR/wal (at least
# once a minute, archive_timeout); together with a base backup (BACKUP_DIR/base/base_<time>, taken after every snapshot)
# it restores the database to any moment since that base backup. WAL older than the oldest kept base backup is removed.
# The restore drill runs once every BACKUP_DRILL_EVERY_DAYS days (30; 0 - off): both restores run on the side, the
# database itself is not touched; each run appends a JSON line to BACKUP_DIR/drills.log (the record DEPLOY.md asks for).
#
# Variables: POSTGRES_USER, POSTGRES_PASSWORD, POSTGRES_DB, PGHOST (db), BACKUP_DIR (/backups),
# BACKUP_INTERVAL_HOURS (24), BACKUP_KEEP_DAYS (14), BACKUP_VERIFY_EVERY_DAYS (7), BACKUP_DRILL_EVERY_DAYS (30),
# BACKUP_ALERT_WEBHOOK_URL; PGDATA_RESTORE (/pgdata - the db volume, for pitr-restore only).
set -eu

: "${POSTGRES_USER:?}" "${POSTGRES_PASSWORD:?}" "${POSTGRES_DB:?}"
export PGHOST="${PGHOST:-db}" PGUSER="$POSTGRES_USER" PGPASSWORD="$POSTGRES_PASSWORD"
BACKUP_DIR="${BACKUP_DIR:-/backups}"
INTERVAL_HOURS="${BACKUP_INTERVAL_HOURS:-24}"
KEEP_DAYS="${BACKUP_KEEP_DAYS:-14}"
VERIFY_EVERY_DAYS="${BACKUP_VERIFY_EVERY_DAYS:-7}"
ALERT_URL="${BACKUP_ALERT_WEBHOOK_URL:-}"
DRILL_EVERY_DAYS="${BACKUP_DRILL_EVERY_DAYS:-30}"
VERIFY_STAMP="$BACKUP_DIR/.last_verify"
DRILL_STAMP="$BACKUP_DIR/.last_drill"
DRILL_LOG="$BACKUP_DIR/drills.log"
CHECK_DB="${POSTGRES_DB}_restore_check"
WAL_DIR="$BACKUP_DIR/wal"
BASE_DIR="$BACKUP_DIR/base"
PGDATA_RESTORE="${PGDATA_RESTORE:-/pgdata}"
# The side instance of the drill: its own port and socket directory, so it never meets the real database.
DRILL_PORT=5433
DRILL_DATA=/tmp/drill_pgdata
# The longest wait for a side restore before the drill counts as failed.
DRILL_TIMEOUT_S=3600

log() { echo "$(date -u '+%Y-%m-%dT%H:%M:%SZ') backup: $*"; }

# Failure alert: a line in the log always, a POST to the webhook if it is set. A failure of the alert itself
# must not bring down the schedule, so its error is only written to the log.
alert() {
    log "ERROR: $*"
    [ -n "$ALERT_URL" ] || return 0
    wget -q -T 10 -O /dev/null --post-data "regence backup: $*" "$ALERT_URL"         || log "WARNING: alert webhook is unreachable"
}

wait_for_db() {
    until pg_isready -q -d "$POSTGRES_DB"; do sleep 2; done
}

latest_backup() {
    ls -1 "$BACKUP_DIR"/regence_*.dump 2>/dev/null | sort | tail -n 1
}

backup_once() {
    mkdir -p "$BACKUP_DIR"
    target="$BACKUP_DIR/regence_$(date -u '+%Y%m%d_%H%M%S').dump"
    tmp="$target.partial"
    if pg_dump -Fc -d "$POSTGRES_DB" -f "$tmp"; then
        mv "$tmp" "$target"
        log "snapshot $(basename "$target") ($(du -h "$target" | cut -f1))"
    else
        rm -f "$tmp"
        alert "pg_dump failed"
        return 1
    fi
    find "$BACKUP_DIR" -name 'regence_*.dump' -type f -mtime +"$KEEP_DAYS" -print -delete \
        | sed 's/^/removed old snapshot /'
    find "$BACKUP_DIR" -name '*.partial' -type f -mmin +60 -delete
}

# A snapshot that cannot be restored is worse than no snapshot: the problem is discovered on the day of an outage.
verify_latest() {
    file="$(latest_backup)"
    [ -n "$file" ] || { alert "no snapshots in $BACKUP_DIR"; return 1; }
    psql -q -d postgres -c "DROP DATABASE IF EXISTS \"$CHECK_DB\"" -c "CREATE DATABASE \"$CHECK_DB\""
    status=0
    reason="failed to restore"
    if pg_restore --no-owner -d "$CHECK_DB" "$file"; then
        summary="$(psql -At -d "$CHECK_DB" -c \
            "SELECT (SELECT version_num FROM alembic_version) || ' users=' || (SELECT count(*) FROM users)
                    || ' games=' || (SELECT count(*) FROM games)")" || status=1
        # A snapshot of an empty database restores fine and is useless (task 45.20, F-8): a schema without a single
        # player means pg_dump read the wrong database or the data was gone before the snapshot.
        users="$(psql -At -d "$CHECK_DB" -c "SELECT count(*) FROM users")" || { status=1; reason="could not be read"; }
        if [ "$status" -eq 0 ] && [ "${users:-0}" -lt 1 ]; then
            status=1
            reason="holds no players (revision $summary)"
        fi
        [ "$status" -eq 0 ] && log "verified $(basename "$file"): revision $summary"
    else
        status=1
    fi
    psql -q -d postgres -c "DROP DATABASE IF EXISTS \"$CHECK_DB\""
    [ "$status" -eq 0 ] || alert "snapshot $(basename "$file") $reason"
    return "$status"
}

# Scheduled check: not more often than once every VERIFY_EVERY_DAYS days. The timestamp is set on failure too,
# so that a broken snapshot does not raise an alarm after every snapshot but once per period.
verify_if_due() {
    [ "$VERIFY_EVERY_DAYS" -gt 0 ] || return 0
    if [ -f "$VERIFY_STAMP" ] && [ -z "$(find "$VERIFY_STAMP" -mtime +"$((VERIFY_EVERY_DAYS - 1))" 2>/dev/null)" ]; then
        return 0
    fi
    verify_latest || true
    touch "$VERIFY_STAMP"
}

# --- Point-in-time recovery -------------------------------------------------------------------------

latest_base() {
    ls -1d "$BASE_DIR"/base_* 2>/dev/null | grep -v '\.partial$' | sort | tail -n 1
}

# A base backup: the whole cluster as a compressed tar, without WAL (the archive has it). The name of the archive's
# .backup file written for it is kept in wal_start: WAL older than that is not needed by this backup.
base_once() {
    mkdir -p "$BASE_DIR" "$WAL_DIR"
    target="$BASE_DIR/base_$(date -u '+%Y%m%d_%H%M%S')"
    tmp="$target.partial"
    rm -rf "$tmp"
    if pg_basebackup -D "$tmp" -Ft -z -X none -c fast; then
        ls -1 "$WAL_DIR"/*.backup 2>/dev/null | sort | tail -n 1 | xargs -r basename > "$tmp/wal_start"
        mv "$tmp" "$target"
        log "base backup $(basename "$target") ($(du -sh "$target" | cut -f1))"
    else
        rm -rf "$tmp"
        alert "pg_basebackup failed"
        return 1
    fi
    # Old base backups go with the old snapshots, and the WAL older than the oldest kept one goes with them.
    find "$BASE_DIR" -mindepth 1 -maxdepth 1 -name 'base_*' -type d -mtime +"$KEEP_DAYS" -print -exec rm -rf {} + \
        | sed 's/^/removed old base backup /'
    oldest="$(ls -1d "$BASE_DIR"/base_* 2>/dev/null | grep -v '\.partial$' | sort | head -n 1)"
    if [ -n "$oldest" ] && [ -s "$oldest/wal_start" ]; then
        pg_archivecleanup "$WAL_DIR" "$(cat "$oldest/wal_start")"
    fi
}

# Unpacks base backup $1 into data directory $2 and sets up recovery: WAL from $3 (the archive path as that server
# sees it), up to time $4 (empty - the end of the archive); then the server is promoted to a normal one.
prepare_recovery() {
    base="$1" data="$2" wal_seen_as="$3" target_time="$4"
    tar -xzf "$base/base.tar.gz" -C "$data"
    mkdir -p "$data/pg_wal"
    touch "$data/recovery.signal"
    # A base backup taken after an earlier restore carries that restore's settings in postgresql.auto.conf; appending
    # alone left an old recovery_target_time there, and a restore "to the end of the archive" stopped at the old target
    # (task 42.21). The earlier recovery lines are dropped first.
    if [ -f "$data/postgresql.auto.conf" ]; then
        grep -v -E '^[[:space:]]*(restore_command|recovery_target[a-z_]*)[[:space:]]*=' "$data/postgresql.auto.conf" \
            > "$data/postgresql.auto.conf.new" || true
        mv "$data/postgresql.auto.conf.new" "$data/postgresql.auto.conf"
    fi
    {
        echo "restore_command = 'cp $wal_seen_as/%f %p'"
        echo "recovery_target_action = 'promote'"
        [ -z "$target_time" ] || echo "recovery_target_time = '$target_time'"
    } >> "$data/postgresql.auto.conf"
    chown -R postgres:postgres "$data"
    chmod 700 "$data"
}

# The disaster path: the db service is stopped and its volume is mounted at PGDATA_RESTORE. The current files are
# saved into BACKUP_DIR first, then replaced; the next start of db replays the WAL and opens the database.
pitr_restore() {
    base="$1" target_time="${2:-}"
    [ -d "$base" ] || base="$BASE_DIR/$1"
    [ -f "$base/base.tar.gz" ] || { log "ERROR: base backup $1 not found"; return 1; }
    [ -d "$PGDATA_RESTORE" ] || { log "ERROR: $PGDATA_RESTORE is not mounted"; return 1; }
    [ ! -f "$PGDATA_RESTORE/postmaster.pid" ] || { log "ERROR: the database is running - stop the db service"; return 1; }
    if [ -n "$(ls -A "$PGDATA_RESTORE")" ]; then
        saved="$BACKUP_DIR/pre_restore_$(date -u '+%Y%m%d_%H%M%S').tar.gz"
        tar -czf "$saved" -C "$PGDATA_RESTORE" .
        log "current database files saved to $(basename "$saved")"
        find "$PGDATA_RESTORE" -mindepth 1 -delete
    fi
    prepare_recovery "$base" "$PGDATA_RESTORE" /wal "$target_time"
    log "prepared $(basename "$base") up to ${target_time:-the end of the WAL archive}; start the db service now"
}

# --- The restore drill ------------------------------------------------------------------------------

now_s() { date -u '+%s'; }

# Restores the latest base backup + WAL on a side instance (its own port and socket, no archiving) and prints
# "seconds users games last_game_id base"; the side instance is removed afterwards.
drill_pitr() {
    base="$(latest_base)"
    [ -n "$base" ] || { log "drill: no base backups in $BASE_DIR"; return 1; }
    rm -rf "$DRILL_DATA"
    mkdir -p "$DRILL_DATA"
    started="$(now_s)"
    prepare_recovery "$base" "$DRILL_DATA" "$WAL_DIR" ""
    # Recovery refuses to start with fewer connections than the primary had (task 43.6 sets them on the command line, so
    # they are not in the copied files): the primary's number is read from the backup's control file.
    connections="$(su-exec postgres pg_controldata "$DRILL_DATA" | awk -F: '/max_connections setting/ {gsub(/ /, "", $2); print $2}')"
    if ! su-exec postgres pg_ctl -D "$DRILL_DATA" -l /tmp/drill_pg.log -w -t "$DRILL_TIMEOUT_S" \
            -o "-p $DRILL_PORT -c listen_addresses='' -k /tmp -c archive_mode=off -c max_connections=${connections:-100}" \
            start >/dev/null; then
        tail -n 20 /tmp/drill_pg.log
        rm -rf "$DRILL_DATA"
        return 1
    fi
    status=0
    until [ "$(psql -h /tmp -p "$DRILL_PORT" -At -d "$POSTGRES_DB" -c 'SELECT pg_is_in_recovery()' 2>/dev/null)" = "f" ]; do
        [ $(( $(now_s) - started )) -lt "$DRILL_TIMEOUT_S" ] || { status=1; break; }
        sleep 2
    done
    seconds=$(( $(now_s) - started ))
    counts="$(psql -h /tmp -p "$DRILL_PORT" -At -F ' ' -d "$POSTGRES_DB" -c \
        "SELECT count(*), (SELECT count(*) FROM games), coalesce((SELECT max(id) FROM games), 0) FROM users")" || status=1
    su-exec postgres pg_ctl -D "$DRILL_DATA" -m fast -w stop >/dev/null || true
    rm -rf "$DRILL_DATA"
    [ "$status" -eq 0 ] || return 1
    echo "$seconds $counts $(basename "$base")"
}

# Restores the latest snapshot into a temporary database; prints "seconds users games file".
drill_dump() {
    file="$(latest_backup)"
    [ -n "$file" ] || return 1
    started="$(now_s)"
    psql -q -d postgres -c "DROP DATABASE IF EXISTS \"$CHECK_DB\"" -c "CREATE DATABASE \"$CHECK_DB\""
    status=0
    pg_restore --no-owner -d "$CHECK_DB" "$file" || status=1
    counts="$(psql -At -F ' ' -d "$CHECK_DB" -c "SELECT count(*), (SELECT count(*) FROM games) FROM users")" || status=1
    psql -q -d postgres -c "DROP DATABASE IF EXISTS \"$CHECK_DB\""
    [ "$status" -eq 0 ] || return 1
    echo "$(( $(now_s) - started )) $counts $(basename "$file")"
}

# The drill: both ways back, timed, with the live counts next to them; one JSON line in drills.log per run.
drill() {
    live="$(psql -At -F ' ' -d "$POSTGRES_DB" -c "SELECT count(*), (SELECT count(*) FROM games) FROM users")"
    ok=true
    dump="$(drill_dump)" || { ok=false; dump="failed"; }
    pitr="$(drill_pitr)" || { ok=false; pitr="failed"; }
    line="{\"at\": \"$(date -u '+%Y-%m-%dT%H:%M:%SZ')\", \"ok\": $ok, \"live_users_games\": \"$live\", \"dump_seconds_users_games_file\": \"$dump\", \"pitr_seconds_users_games_lastgame_base\": \"$pitr\"}"
    echo "$line" >> "$DRILL_LOG"
    log "drill: $line"
    [ "$ok" = true ] || { alert "restore drill failed: $line"; return 1; }
}

# Scheduled drill: not more often than once every DRILL_EVERY_DAYS days (the stamp is set on failure too).
drill_if_due() {
    [ "$DRILL_EVERY_DAYS" -gt 0 ] || return 0
    if [ -f "$DRILL_STAMP" ] && [ -z "$(find "$DRILL_STAMP" -mtime +"$((DRILL_EVERY_DAYS - 1))" 2>/dev/null)" ]; then
        return 0
    fi
    drill || true
    touch "$DRILL_STAMP"
}

restore() {
    file="$1"
    [ -f "$file" ] || file="$BACKUP_DIR/$1"
    [ -f "$file" ] || { log "ERROR: snapshot $1 not found"; return 1; }
    log "restoring $(basename "$file") into $POSTGRES_DB"
    pg_restore --clean --if-exists --no-owner --single-transaction -d "$POSTGRES_DB" "$file"
    log "restore finished"
}

case "${1:-loop}" in
    once)
        wait_for_db
        backup_once
        ;;
    verify)
        wait_for_db
        verify_latest
        ;;
    restore)
        [ $# -ge 2 ] || { echo "usage: $0 restore FILE" >&2; exit 2; }
        wait_for_db
        restore "$2"
        ;;
    base)
        wait_for_db
        base_once
        ;;
    drill)
        wait_for_db
        drill
        ;;
    pitr-restore)
        [ $# -ge 2 ] || { echo "usage: $0 pitr-restore BASE [TIME]" >&2; exit 2; }
        pitr_restore "$2" "${3:-}"
        ;;
    loop)
        wait_for_db
        log "every ${INTERVAL_HOURS}h into $BACKUP_DIR, keeping ${KEEP_DAYS} days"
        while true; do
            # A failure of one snapshot does not stop the schedule: the next attempt is after the interval.
            backup_once || true
            base_once || true
            verify_if_due
            drill_if_due
            sleep "$((INTERVAL_HOURS * 3600))"
        done
        ;;
    *)
        echo "usage: $0 [loop|once|verify|restore FILE|base|drill|pitr-restore BASE [TIME]]" >&2
        exit 2
        ;;
esac
