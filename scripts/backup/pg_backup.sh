#!/bin/sh
# PostgreSQL backup for docker-compose.prod.yml (the backup service).
#
#   pg_backup.sh loop     - a snapshot right away and then every BACKUP_INTERVAL_HOURS hours (default)
#   pg_backup.sh once     - one snapshot
#   pg_backup.sh verify   - restore the latest snapshot into a throwaway side server and check it (at least one player)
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
# Side servers (task 51.9): the weekly check and both restores of the drill run in a throwaway PostgreSQL server
# started inside this container (initdb or a base backup in BACKUP_SIDE_DIR, its own port and socket, no TCP, no WAL
# archiving), stopped and removed when the check ends, also when it fails. A stop of the container (TERM) is handled at
# once while the loop waits for the next snapshot; during a restore the shell handles it only when the restore's command
# returns, so docker stop may kill the container first - then the next check removes the leftover files before it
# starts (check_server_start, drill_pitr). A restore
# into the live db server would write WAL as large as the database (archived and shipped off the server by
# offsite.sh), double its disk for the duration and take the I/O of live games. The only query the live server sees
# from a check is the drill's read-only count of users and games.
#
# Variables: POSTGRES_USER, POSTGRES_PASSWORD, POSTGRES_DB, PGHOST (db), BACKUP_DIR (/backups),
# BACKUP_INTERVAL_HOURS (24), BACKUP_KEEP_DAYS (14), BACKUP_VERIFY_EVERY_DAYS (7), BACKUP_DRILL_EVERY_DAYS (30),
# BACKUP_ALERT_WEBHOOK_URL, BACKUP_SIDE_DIR (/tmp - the side servers; set only by tests); PGDATA_RESTORE (/pgdata - the
# db volume, for pitr-restore only).
#
# set -e is a backstop here, not the check. busybox ash (the image's sh) and bash outside POSIX mode do not apply it
# inside $(...), and no shell applies it in a function called from `if`, `!` or the left side of `||` / `&&`, which is
# how the drill and the scheduled checks run. Their steps check their own results, and a new step there must too
# (task 39.179: a base backup that did not unpack passed the drill).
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
# The side servers: their own ports and data directories and a socket directory with no TCP listener, so they never
# meet the real database. CHECK_* is the empty server a snapshot is restored into (verify, the drill's dump half),
# DRILL_* the base backup + WAL of the drill's point-in-time half. BACKUP_SIDE_DIR holds their files and sockets
# and needs free space about the size of the database while a check runs.
SIDE_DIR="${BACKUP_SIDE_DIR:-/tmp}"
SIDE_SOCKET="$SIDE_DIR"
CHECK_PORT=5434
CHECK_DATA="$SIDE_DIR/check_pgdata"
DRILL_PORT=5433
DRILL_DATA="$SIDE_DIR/drill_pgdata"
# A throwaway server needs no crash safety: without fsync, full-page writes and WAL beyond the minimum a restore is
# faster and writes less to the disk the live database shares.
CHECK_SERVER_OPTIONS="-c fsync=off -c synchronous_commit=off -c full_page_writes=off -c wal_level=minimal -c max_wal_senders=0"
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

# --- Side servers -----------------------------------------------------------------------------------

# Starts a side server on data directory $1 and port $2 with extra server options $3; its log is $1.log.
side_start() {
    data="$1" port="$2" options="${3:-}"
    if ! su-exec postgres pg_ctl -D "$data" -l "$data.log" -w -t "$DRILL_TIMEOUT_S" \
            -o "-p $port -c listen_addresses='' -k $SIDE_SOCKET -c archive_mode=off $options" start >/dev/null; then
        tail -n 20 "$data.log" >&2
        return 1
    fi
}

# Stops the side server on data directory $1 and port $2 if it runs and removes its files: a throwaway server needs
# no clean shutdown. Files left by a killed server (the container's /tmp survives a restart) go too; their process
# number is stopped only if it is still a postgres process - after a restart it may belong to another one.
side_remove() {
    data="$1" port="$2"
    pid="$(head -n 1 "$data/postmaster.pid" 2>/dev/null || true)"
    if [ -n "$pid" ] && [ "$(cat "/proc/$pid/comm" 2>/dev/null || true)" = postgres ]; then
        su-exec postgres pg_ctl -D "$data" -m immediate -w stop >/dev/null 2>&1 || true
    fi
    rm -rf "$data" "$data.log" "$SIDE_SOCKET/.s.PGSQL.$port" "$SIDE_SOCKET/.s.PGSQL.$port.lock"
}

side_remove_all() {
    side_remove "$CHECK_DATA" "$CHECK_PORT"
    side_remove "$DRILL_DATA" "$DRILL_PORT"
}

# A failed command under set -e, TERM or INT ends the script through the EXIT trap, which removes the side servers. The
# shell runs a TERM/INT trap only after its foreground command returns: the loop's long wait is a background sleep
# with `wait`, so a docker stop between checks is handled at once; one that lands during a restore may end in SIGKILL
# first, and the next check_server_start / drill_pitr clears what was left.
trap side_remove_all EXIT
trap 'exit 143' TERM
trap 'exit 130' INT

# psql against the check server; never PGHOST, which is the live server.
check_psql() { psql -h "$SIDE_SOCKET" -p "$CHECK_PORT" "$@"; }

# A fresh, empty check server with the database CHECK_DB. Its superuser has the live owner's name, so pg_restore
# --no-owner creates everything as that user; a local socket only, so trust needs no password.
check_server_start() {
    side_remove "$CHECK_DATA" "$CHECK_PORT"
    mkdir -p "$CHECK_DATA" && chown postgres:postgres "$CHECK_DATA" && chmod 700 "$CHECK_DATA" \
        && su-exec postgres initdb -D "$CHECK_DATA" -U "$POSTGRES_USER" --auth=trust -E UTF8 --locale=C >/dev/null \
        && side_start "$CHECK_DATA" "$CHECK_PORT" "$CHECK_SERVER_OPTIONS" \
        && check_psql -q -d postgres -c "CREATE DATABASE \"$CHECK_DB\""
}

# Restores snapshot $1 into the check server. The grants of the live roles (the application role of task 35.13) are
# left out: those roles do not exist on the side server, and the check is about the data, not the rights.
restore_into_check() {
    pg_restore --no-owner --no-privileges -h "$SIDE_SOCKET" -p "$CHECK_PORT" -d "$CHECK_DB" "$1"
}

# --- Snapshots --------------------------------------------------------------------------------------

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
# The restore runs in the check server (task 51.9), never in the live one.
verify_latest() {
    file="$(latest_backup)"
    [ -n "$file" ] || { alert "no snapshots in $BACKUP_DIR"; return 1; }
    status=0
    reason="failed to restore"
    if ! check_server_start; then
        status=1
        reason="could not be checked: the side server did not start"
    elif restore_into_check "$file"; then
        summary="$(check_psql -At -d "$CHECK_DB" -c \
            "SELECT (SELECT version_num FROM alembic_version) || ' users=' || (SELECT count(*) FROM users)
                    || ' games=' || (SELECT count(*) FROM games)")" || status=1
        # A snapshot of an empty database restores fine and is useless (task 45.20, F-8): a schema without a single
        # player means pg_dump read the wrong database or the data was gone before the snapshot.
        users="$(check_psql -At -d "$CHECK_DB" -c "SELECT count(*) FROM users")" || { status=1; reason="could not be read"; }
        if [ "$status" -eq 0 ] && [ "${users:-0}" -lt 1 ]; then
            status=1
            reason="holds no players (revision $summary)"
        fi
        [ "$status" -eq 0 ] && log "verified $(basename "$file"): revision $summary"
    else
        status=1
    fi
    side_remove "$CHECK_DATA" "$CHECK_PORT"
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
        ls -1 "$WAL_DIR"/*.backup "$WAL_DIR"/*.backup.gz 2>/dev/null | sort | tail -n 1 | xargs -r basename \
            | sed 's/\.gz$//' > "$tmp/wal_start"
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
        # -x .gz: the archive holds compressed segments (and plain ones archived before them); both are judged by name.
        pg_archivecleanup -x .gz "$WAL_DIR" "$(cat "$oldest/wal_start")"
    fi
}

# The restore_command for WAL archive $1 (the path as the restoring server sees it): a compressed segment, as the db
# service archives them since 16.12.2026, or a plain one archived before. A missing segment fails, which ends recovery
# at the end of the archive as before. A compressed segment that does not unpack exits 126: PostgreSQL aborts on an
# exit code above 125, where exit 1 would read as "the archive ends here" and promote a database missing its last
# minutes without a word (independent review of #1191).
restore_command_for() {
    echo "if test -f $1/%f.gz; then gzip -dc $1/%f.gz > %p || exit 126; else cp $1/%f %p; fi"
}

# Unpacks base backup $1 into data directory $2 and sets up recovery: WAL from $3 (the archive path as that server
# sees it), up to time $4 (empty - the end of the archive); then the server is promoted to a normal one. Every step
# returns its own failure, as set -e does not reach it from the drill (see `set -eu` above). An archive that does not
# unpack went on before: a damaged gzip trailer leaves every file unpacked and tar exits 1, so the side server
# started, counted the rows and the drill wrote "ok": true, while pitr-restore stopped on the same archive (task 39.179).
prepare_recovery() {
    base="$1" data="$2" wal_seen_as="$3" target_time="$4"
    tar -xzf "$base/base.tar.gz" -C "$data" || return 1
    mkdir -p "$data/pg_wal" && touch "$data/recovery.signal" || return 1
    # A base backup taken after an earlier restore carries that restore's settings in postgresql.auto.conf; appending
    # alone left an old recovery_target_time there, and a restore "to the end of the archive" stopped at the old target
    # (task 42.21). The earlier recovery lines are dropped first; grep exits 1 when every line was one of them, which
    # is no failure.
    if [ -f "$data/postgresql.auto.conf" ]; then
        grep -v -E '^[[:space:]]*(restore_command|recovery_target[a-z_]*)[[:space:]]*=' "$data/postgresql.auto.conf" \
            > "$data/postgresql.auto.conf.new" || [ $? -eq 1 ] || return 1
        mv "$data/postgresql.auto.conf.new" "$data/postgresql.auto.conf" || return 1
    fi
    {
        echo "restore_command = '$(restore_command_for "$wal_seen_as")'"
        echo "recovery_target_action = 'promote'"
        [ -z "$target_time" ] || echo "recovery_target_time = '$target_time'"
    } >> "$data/postgresql.auto.conf" || return 1
    chown -R postgres:postgres "$data" && chmod 700 "$data"
}

# The disaster path: the db service is stopped and its volume is mounted at PGDATA_RESTORE. The current files are
# saved into BACKUP_DIR first, then replaced; the next start of db replays the WAL and opens the database.
pitr_restore() {
    base="$1" target_time="${2:-}" saved=""
    [ -d "$base" ] || base="$BASE_DIR/$1"
    [ -f "$base/base.tar.gz" ] || { log "ERROR: base backup $1 not found"; return 1; }
    [ -d "$PGDATA_RESTORE" ] || { log "ERROR: $PGDATA_RESTORE is not mounted"; return 1; }
    [ ! -f "$PGDATA_RESTORE/postmaster.pid" ] || { log "ERROR: the database is running - stop the db service"; return 1; }
    # The archive is read through once before the volume is touched: one that does not unpack - a damaged gzip trailer,
    # a cut file - leaves the files where they are (independent review of 39.179). One that lists but still fails to
    # unpack is caught below, after the files were saved.
    tar -tzf "$base/base.tar.gz" >/dev/null \
        || { log "ERROR: $(basename "$base") does not unpack - the database files were not touched"; return 1; }
    if [ -n "$(ls -A "$PGDATA_RESTORE")" ]; then
        saved="$BACKUP_DIR/pre_restore_$(date -u '+%Y%m%d_%H%M%S').tar.gz"
        tar -czf "$saved" -C "$PGDATA_RESTORE" .
        log "current database files saved to $(basename "$saved")"
        find "$PGDATA_RESTORE" -mindepth 1 -delete
    fi
    if ! prepare_recovery "$base" "$PGDATA_RESTORE" /wal "$target_time"; then
        log "ERROR: $(basename "$base") could not be prepared in $PGDATA_RESTORE (the error is above): do not start the" \
            "db service${saved:+; the files that were there are saved in $(basename "$saved")}"
        return 1
    fi
    log "prepared $(basename "$base") up to ${target_time:-the end of the WAL archive}; start the db service now"
}

# --- The restore drill ------------------------------------------------------------------------------

now_s() { date -u '+%s'; }

# Restores the latest base backup + WAL on a side server and prints "seconds users games last_game_id base"; the side
# server is removed afterwards. It runs inside $(...), which keeps its output: why it failed goes to stderr, the log.
drill_pitr() {
    base="$(latest_base)"
    [ -n "$base" ] || { log "drill: no base backups in $BASE_DIR" >&2; return 1; }
    side_remove "$DRILL_DATA" "$DRILL_PORT"
    mkdir -p "$DRILL_DATA"
    started="$(now_s)"
    if ! prepare_recovery "$base" "$DRILL_DATA" "$WAL_DIR" ""; then
        log "drill: $(basename "$base") could not be prepared for recovery (the error is above)" >&2
        side_remove "$DRILL_DATA" "$DRILL_PORT"
        return 1
    fi
    # Recovery refuses to start with fewer connections than the primary had (task 43.6 sets them on the command line, so
    # they are not in the copied files): the primary's number is read from the backup's control file.
    connections="$(su-exec postgres pg_controldata "$DRILL_DATA" | awk -F: '/max_connections setting/ {gsub(/ /, "", $2); print $2}')"
    if ! side_start "$DRILL_DATA" "$DRILL_PORT" "-c max_connections=${connections:-100}"; then
        side_remove "$DRILL_DATA" "$DRILL_PORT"
        return 1
    fi
    status=0
    until [ "$(psql -h "$SIDE_SOCKET" -p "$DRILL_PORT" -At -d "$POSTGRES_DB" -c 'SELECT pg_is_in_recovery()' 2>/dev/null)" = "f" ]; do
        [ $(( $(now_s) - started )) -lt "$DRILL_TIMEOUT_S" ] || { status=1; break; }
        sleep 2
    done
    seconds=$(( $(now_s) - started ))
    counts="$(psql -h "$SIDE_SOCKET" -p "$DRILL_PORT" -At -F ' ' -d "$POSTGRES_DB" -c \
        "SELECT count(*), (SELECT count(*) FROM games), coalesce((SELECT max(id) FROM games), 0) FROM users")" || status=1
    side_remove "$DRILL_DATA" "$DRILL_PORT"
    [ "$status" -eq 0 ] || return 1
    echo "$seconds $counts $(basename "$base")"
}

# Restores the latest snapshot into the check server; prints "seconds users games file". The seconds count the
# restore and the count, not the start of the empty server (a real restore goes into a server that already runs).
drill_dump() {
    file="$(latest_backup)"
    [ -n "$file" ] || { log "drill: no snapshots in $BACKUP_DIR" >&2; return 1; }
    check_server_start || { side_remove "$CHECK_DATA" "$CHECK_PORT"; return 1; }
    started="$(now_s)"
    status=0
    restore_into_check "$file" || status=1
    counts="$(check_psql -At -F ' ' -d "$CHECK_DB" -c "SELECT count(*), (SELECT count(*) FROM games) FROM users")" \
        || status=1
    side_remove "$CHECK_DATA" "$CHECK_PORT"
    [ "$status" -eq 0 ] || return 1
    echo "$(( $(now_s) - started )) $counts $(basename "$file")"
}

# The drill: both ways back, timed, with the live counts next to them; one JSON line in drills.log per run. The live
# counts are the drill's only query to the live server, in a read-only transaction. Without them the restored counts
# cannot be compared, so a failed count fails the drill too (the scheduled drill runs where set -e does not reach:
# it left an empty count and "ok": true - independent review of 39.179).
drill() {
    ok=true
    live="$(PGOPTIONS='-c default_transaction_read_only=on' psql -At -F ' ' -d "$POSTGRES_DB" -c \
        "SELECT count(*), (SELECT count(*) FROM games) FROM users")" || { ok=false; live="failed"; }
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
        # The check needs nothing from the live server: the snapshot file and the side server are enough.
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
            # In the background with wait, so a TERM (docker stop) is handled now, not when the sleep would end.
            sleep "$((INTERVAL_HOURS * 3600))" &
            wait $!
        done
        ;;
    *)
        echo "usage: $0 [loop|once|verify|restore FILE|base|drill|pitr-restore BASE [TIME]]" >&2
        exit 2
        ;;
esac
