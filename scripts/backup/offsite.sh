#!/bin/sh
# Off-server copy of the backups: the backup-offsite service of docker-compose.prod.yml (profile "offsite", DEPLOY.md
# section 5), run in the rclone image.
#
#   offsite.sh loop   - copy every BACKUP_OFFSITE_INTERVAL_MIN minutes, check the retention once a day (default)
#   offsite.sh once   - one copy
#   offsite.sh check  - one retention check
#
# The copy: the snapshots, the base backups and the archived WAL of BACKUP_DIR go to BACKUP_OFFSITE_PATH (an rclone
# remote described by RCLONE_CONFIG_OFFSITE_* in .env.offsite); rclone sends only new files, never a half-written one
# (`.partial`, `.tmp`).
#
# The retention (task 45.20, cold review 08.12, F-8): old files are deleted by the storage's own lifecycle rule, set to
# BACKUP_OFFSITE_KEEP_DAYS days - not by this script. So the server's key needs no right to delete, and a compromised
# server cannot wipe its own off-server copy. The check only lists: a file older than BACKUP_OFFSITE_KEEP_DAYS plus
# SLACK_DAYS means the rule is missing or broken, and the copy would grow forever - an alert says so.
#
# A failure is an "ERROR" line in the log and, when BACKUP_ALERT_WEBHOOK_URL is set, a POST with the text (as in
# pg_backup.sh).
#
# Variables: BACKUP_OFFSITE_PATH (required), BACKUP_OFFSITE_INTERVAL_MIN (5), BACKUP_OFFSITE_KEEP_DAYS (30; 0 - no
# check), BACKUP_ALERT_WEBHOOK_URL, BACKUP_SRC (/backups, the read-only mount of BACKUP_DIR).
set -u

SRC="${BACKUP_SRC:-/backups}"
DEST="${BACKUP_OFFSITE_PATH:?BACKUP_OFFSITE_PATH is not set (DEPLOY.md, section 5)}"
INTERVAL_MIN="${BACKUP_OFFSITE_INTERVAL_MIN:-5}"
KEEP_DAYS="${BACKUP_OFFSITE_KEEP_DAYS:-30}"
ALERT_URL="${BACKUP_ALERT_WEBHOOK_URL:-}"
# A lifecycle rule runs about once a day, so a file may outlive KEEP_DAYS by a day or so before it counts as kept.
SLACK_DAYS=2
# How often the loop checks the retention, seconds.
CHECK_EVERY_S=86400

log() { echo "$(date -u '+%Y-%m-%dT%H:%M:%SZ') backup-offsite: $*"; }

alert() {
    log "ERROR: $*"
    [ -n "$ALERT_URL" ] || return 0
    wget -q -T 10 -O /dev/null --post-data "regence backup-offsite: $*" "$ALERT_URL" \
        || log "WARNING: alert webhook is unreachable"
}

# rclone applies the first matching rule: the exclusions of half-written files come first.
copy_once() {
    rclone copy "$SRC" "$DEST" \
        --filter '- *.partial/**' --filter '- *.tmp' \
        --filter '+ regence_*.dump' --filter '+ base/base_*/**' --filter '+ wal/*' --filter '- *' \
        || { alert "rclone copy failed"; return 1; }
}

check_retention() {
    case "$KEEP_DAYS" in
        ''|*[!0-9]*) alert "BACKUP_OFFSITE_KEEP_DAYS is not a number of days ($KEEP_DAYS): the retention was not checked"; return 1 ;;
    esac
    [ "$KEEP_DAYS" -gt 0 ] || return 0
    limit=$((KEEP_DAYS + SLACK_DAYS))
    if ! old="$(rclone lsf -R --files-only --min-age "${limit}d" "$DEST")"; then
        alert "rclone lsf failed: the retention of $DEST was not checked"
        return 1
    fi
    if [ -n "$old" ]; then
        alert "$(printf '%s\n' "$old" | wc -l | tr -d ' ') files in $DEST are older than $limit days (first: $(printf '%s\n' "$old" | head -n 1)); set the storage's lifecycle rule to delete files after $KEEP_DAYS days"
        return 1
    fi
    log "retention ok: nothing older than $limit days"
}

case "${1:-loop}" in
    once) copy_once ;;
    check) check_retention ;;
    loop)
        last_check=0
        while true; do
            copy_once || true
            now="$(date +%s)"
            if [ $((now - last_check)) -ge "$CHECK_EVERY_S" ]; then
                check_retention || true
                last_check="$now"
            fi
            sleep "$((INTERVAL_MIN * 60))"
        done
        ;;
    *) echo "usage: offsite.sh [loop|once|check]" >&2; exit 2 ;;
esac
