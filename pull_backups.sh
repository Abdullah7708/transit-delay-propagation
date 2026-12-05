#!/usr/bin/env bash
# =====================================================================
# PULL BACKUPS - copy the collector's backups to this machine and verify
# Capstone: Delay Propagation in Public Transit
#
#     ./pull_backups.sh
#
# A backup that lives only on the collecting instance protects against
# nothing: lose the instance and you lose both. This pulls ~/backups/
# (weekly database snapshots + every static timetable) into ./backups/
# and then proves the newest snapshot opens.
#
# Where the server is: .collector.env next to this script (gitignored),
#     COLLECTOR=ubuntu@<ip>
#     COLLECTOR_KEY=/absolute/path/to/private.key
#
# Safe to run as often as you like: rsync copies only what is new, and
# nothing here deletes a local file. Exit code is the problem count.
# =====================================================================
set -uo pipefail

HERE="$(cd "$(dirname "$0")" && pwd)"
# shellcheck disable=SC1091
[[ -f "$HERE/.collector.env" ]] && source "$HERE/.collector.env"
: "${COLLECTOR:?set COLLECTOR in .collector.env}"
: "${COLLECTOR_KEY:?set COLLECTOR_KEY in .collector.env}"
DEST="${DEST:-$HERE/backups}"
LOG="$DEST/pull.log"

mkdir -p "$DEST"
problems=0
log() { echo "$(date -u +%Y-%m-%dT%H:%M:%SZ) $*" | tee -a "$LOG"; }
fail() { log "FAIL: $*"; problems=$((problems + 1)); }

log "==> pull from $COLLECTOR"
if ! rsync -az -e "ssh -o BatchMode=yes -o ConnectTimeout=20 -i $COLLECTOR_KEY" \
     "$COLLECTOR:backups/" "$DEST/" 2>>"$LOG"; then
  fail "rsync failed (server down, or this machine offline?)"
fi

newest=$(ls -1t "$DEST"/feed_*.db.gz 2>/dev/null | head -1)
if [[ -z "$newest" ]]; then
  fail "no feed_*.db.gz in $DEST"
else
  # A backup you have not opened is a hope, not a backup.
  tmp=$(mktemp -d)
  if gunzip -c "$newest" > "$tmp/check.db" 2>>"$LOG" \
     && [[ "$(sqlite3 -readonly "$tmp/check.db" 'PRAGMA integrity_check;')" == ok ]]; then
    rows=$(sqlite3 -readonly "$tmp/check.db" "SELECT COUNT(*) FROM prediction;")
    last=$(sqlite3 -readonly "$tmp/check.db" \
      "SELECT datetime(MAX(snapshot_ts),'unixepoch') FROM snapshot_log;")
    log "    ok  $(basename "$newest"): $rows rows, last snapshot $last UTC"
    # weekly job: anything older than 8 days means a Sunday run was missed
    age_days=$(( ( $(date -u +%s) - $(stat -f %m "$newest") ) / 86400 ))
    if (( age_days > 8 )); then
      fail "newest backup is $age_days days old - check dbsync.timer"
    fi
  else
    fail "$(basename "$newest") does not open or fails integrity_check"
  fi
  rm -rf "${tmp:?}"
fi

for z in "$DEST"/static/*.zip; do
  [[ -e "$z" ]] || { fail "no static timetables in $DEST/static"; break; }
  unzip -tqq "$z" >/dev/null 2>&1 || fail "static zip corrupt: $(basename "$z")"
done
log "    static timetables: $(ls -1 "$DEST"/static/*.zip 2>/dev/null | wc -l | tr -d ' ')"

if (( problems > 0 )); then
  # unattended runs: make the failure impossible to miss
  command -v osascript >/dev/null && osascript -e \
    "display notification \"$problems problem(s) - see backups/pull.log\" with title \"Transit backup pull FAILED\"" \
    2>/dev/null
fi
log "==> done, $problems problem(s)"
exit "$problems"
