#!/bin/sh
# Off-server copy of the backups: the backup-offsite service of docker-compose.prod.yml (profile "offsite", DEPLOY.md
# section 5), run in the rclone image.
#
#   offsite.sh loop   - copy every BACKUP_OFFSITE_INTERVAL_MIN minutes, check the retention once a day (default)
#   offsite.sh once   - one copy
#   offsite.sh check  - one retention check
#   offsite.sh prune  - delete the copy's files older than BACKUP_OFFSITE_KEEP_DAYS (BACKUP_OFFSITE_PRUNE=1 only)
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
# A storage with no lifecycle rule (Google Drive - owner decision of 31.12.2026: the off-server copy goes to the owner's
# Drive, encrypted by an rclone crypt remote) is pruned by this script instead, once a day before the check: with
# BACKUP_OFFSITE_PRUNE=1, files older than BACKUP_OFFSITE_KEEP_DAYS are deleted (`rclone delete --min-age`, then
# `rclone rmdirs` for the base backup folders that emptied). Only the copy's own files are touched (the filters of the
# copy; rmdirs only under base/), and nothing is deleted unless the copy holds a snapshot and a base backup younger than
# FRESH_DAYS: backups that stopped would otherwise make every file look old and empty the copy. Nor when more than
# BACKUP_OFFSITE_PRUNE_MAX_PCT percent of the copy's files would go in one run (TD-53): a server clock that jumped ahead by
# more than KEEP_DAYS passes the freshness check with the first backups made on it and makes every older file look old,
# while a daily prune takes about one day's files, 1/(KEEP_DAYS + 1). Nor while a file of the copy is dated more than an
# hour ahead of the server's clock: a clock corrected back after running ahead left files that count as fresh for days,
# so stopped backups would drain the copy a day at a time. Not caught: a jump under about half of KEEP_DAYS (it trims
# that many days of history) and a clock that runs fast by a little every day. The key then holds
# the right to delete, so a compromised server could wipe its own copy - the price of a storage without lifecycle rules,
# accepted with that decision. Snapshots, base backups and WAL age out at about the same time, as a base backup follows
# every snapshot; the oldest kept base may lose its first WAL segments up to a day early (they are archived before its
# tarball is finished), which leaves the newer bases whole.
#
# A failure is an "ERROR" line in the log and, when BACKUP_ALERT_WEBHOOK_URL is set, a POST with the text (as in
# pg_backup.sh).
#
# Variables: BACKUP_OFFSITE_PATH (required), BACKUP_OFFSITE_INTERVAL_MIN (5), BACKUP_OFFSITE_KEEP_DAYS (30; 0 - no
# check and no pruning), BACKUP_OFFSITE_PRUNE (0; 1 - this script deletes old files), BACKUP_OFFSITE_PRUNE_MAX_PCT (50;
# 100 - after a deliberate long pause in pruning, for one run), BACKUP_ALERT_WEBHOOK_URL,
# BACKUP_SRC (/backups, the read-only mount of BACKUP_DIR).
set -u

SRC="${BACKUP_SRC:-/backups}"
DEST="${BACKUP_OFFSITE_PATH:?BACKUP_OFFSITE_PATH is not set (DEPLOY.md, section 5)}"
INTERVAL_MIN="${BACKUP_OFFSITE_INTERVAL_MIN:-5}"
KEEP_DAYS="${BACKUP_OFFSITE_KEEP_DAYS:-30}"
PRUNE="${BACKUP_OFFSITE_PRUNE:-0}"
MAX_PRUNE_PCT="${BACKUP_OFFSITE_PRUNE_MAX_PCT:-50}"
ALERT_URL="${BACKUP_ALERT_WEBHOOK_URL:-}"
# A lifecycle rule runs about once a day, so a file may outlive KEEP_DAYS by a day or so before it counts as kept.
SLACK_DAYS=2
# Pruning needs a snapshot and a base backup in the copy younger than this many days (see the top).
FRESH_DAYS=2
# A file of the copy dated more than this many seconds after the server's clock stops pruning (see the top).
FUTURE_SLACK_S=3600
# How often the loop checks the retention, seconds.
CHECK_EVERY_S=86400

log() { echo "$(date -u '+%Y-%m-%dT%H:%M:%SZ') backup-offsite: $*"; }

alert() {
    log "ERROR: $*"
    [ -n "$ALERT_URL" ] || return 0
    wget -q -T 10 -O /dev/null --post-data "regence backup-offsite: $*" "$ALERT_URL" \
        || log "WARNING: alert webhook is unreachable"
}

# An rclone command over the copy's own files only: the snapshots, base backups and archived WAL. rclone applies the
# first matching rule, so the exclusions of half-written files come first. Copy and prune share it, so prune can never
# reach a file the copy did not put there (a mis-set BACKUP_OFFSITE_PATH pointing at a Drive root, say).
rclone_backups() {
    rclone "$@" \
        --filter '- *.partial/**' --filter '- *.tmp' \
        --filter '+ regence_*.dump' --filter '+ base/base_*/**' --filter '+ wal/*' --filter '- *'
}

copy_once() {
    rclone_backups copy "$SRC" "$DEST" || { alert "rclone copy failed"; return 1; }
}

# True when the copy holds a snapshot and a base backup younger than FRESH_DAYS.
copy_is_fresh() {
    fresh="$(rclone_backups lsf -R --files-only --max-age "${FRESH_DAYS}d" "$DEST")" || return 1
    printf '%s\n' "$fresh" | grep -q '^regence_.*\.dump$' && printf '%s\n' "$fresh" | grep -q '^base/base_'
}

# The storage's lifecycle rule done here, for a storage without one (BACKUP_OFFSITE_PRUNE=1, see the top).
prune_old() {
    [ "$PRUNE" = "1" ] || { log "pruning is off (BACKUP_OFFSITE_PRUNE=$PRUNE): the storage's lifecycle rule deletes old files"; return 0; }
    case "$KEEP_DAYS" in
        ''|*[!0-9]*|0?*) alert "BACKUP_OFFSITE_KEEP_DAYS is not a number of days ($KEEP_DAYS): nothing was pruned"; return 1 ;;
    esac
    [ "$KEEP_DAYS" -gt 0 ] || return 0
    case "$MAX_PRUNE_PCT" in
        ''|*[!0-9]*|0?*) alert "BACKUP_OFFSITE_PRUNE_MAX_PCT is not a percentage ($MAX_PRUNE_PCT): nothing was pruned"; return 1 ;;
    esac
    copy_is_fresh || {
        alert "no snapshot or base backup younger than $FRESH_DAYS days in $DEST (or it cannot be listed): nothing was pruned"
        return 1
    }
    ahead="$(date -u -d "@$(( $(date +%s) + FUTURE_SLACK_S ))" '+%Y-%m-%dT%H:%M:%SZ')"
    future="$(rclone_backups lsf -R --files-only --max-age "$ahead" "$DEST")" \
        || { alert "rclone lsf failed: nothing was pruned from $DEST"; return 1; }
    if [ -n "$future" ]; then
        alert "$(printf '%s\n' "$future" | grep -c .) files in $DEST are dated after $ahead (first: $(printf '%s\n' "$future" | head -n 1)): nothing was pruned (was the server clock ahead? DEPLOY.md, section 5)"
        return 1
    fi
    all="$(rclone_backups lsf -R --files-only "$DEST")" \
        && old="$(rclone_backups lsf -R --files-only --min-age "${KEEP_DAYS}d" "$DEST")" \
        || { alert "rclone lsf failed: nothing was pruned from $DEST"; return 1; }
    total="$(printf '%s\n' "$all" | grep -c .)"
    going="$(printf '%s\n' "$old" | grep -c .)"
    if [ $((going * 100)) -gt $((MAX_PRUNE_PCT * total)) ]; then
        alert "$going of $total files in $DEST are older than $KEEP_DAYS days, more than $MAX_PRUNE_PCT%: nothing was pruned (a server clock that jumped ahead? after a deliberate pause, run prune once with BACKUP_OFFSITE_PRUNE_MAX_PCT=100)"
        return 1
    fi
    rclone_backups delete --min-age "${KEEP_DAYS}d" "$DEST" \
        || { alert "rclone delete failed: files older than $KEEP_DAYS days stay in $DEST"; return 1; }
    # The folders of deleted base backups, emptied above (delete with its rmdirs flag fails on a folder that keeps a newer file).
    rclone rmdirs --leave-root "$DEST/base" || { alert "rclone rmdirs failed: empty folders stay in $DEST/base"; return 1; }
    log "pruned: $going files older than $KEEP_DAYS days deleted from $DEST"
}

check_retention() {
    case "$KEEP_DAYS" in
        ''|*[!0-9]*|0?*) alert "BACKUP_OFFSITE_KEEP_DAYS is not a number of days ($KEEP_DAYS): the retention was not checked"; return 1 ;;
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
    prune) prune_old ;;
    loop)
        last_check=0
        while true; do
            copy_once || true
            now="$(date +%s)"
            if [ $((now - last_check)) -ge "$CHECK_EVERY_S" ]; then
                prune_old || true
                check_retention || true
                last_check="$now"
            fi
            sleep "$((INTERVAL_MIN * 60))"
        done
        ;;
    *) echo "usage: offsite.sh [loop|once|check|prune]" >&2; exit 2 ;;
esac
