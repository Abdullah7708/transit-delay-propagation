#!/usr/bin/env bash
# =====================================================================
# OFF-SITE SYNC
# Capstone: Delay Propagation in Public Transit
#
#     ./sync_offsite.sh                 # local snapshot only
#     ./sync_offsite.sh --bucket capstone-backup   # + OCI Object Storage
#
# Object Storage auth: set OCI_CLI_AUTH=instance_principal (in the systemd
# unit) so no API key lives on the instance. OCI=/path/to/oci if the CLI
# is not on PATH.
#
# WHY THE DATABASE AND NOT THE RAW FILES
#   raw/      ~95 GB over five weeks, every route in the system
#   feed.db   ~2-3 GB, filtered to the study routes at ingest
#
# Both can rebuild the analysis dataset for routes 111 and 32. Only the
# raw archive can rebuild it for a DIFFERENT route, and only raw survives
# a change to the matching rule. But 95 GB is not something you will
# actually copy off every week, and a backup you do not take is not a
# backup. So: raw stays on the instance, the database goes off-site.
#
# THE STATIC TIMETABLES GO WITH IT
#   The database holds predictions, not schedules. Matching needs the
#   static GTFS that was in force on each day, and those zips live under
#   raw/static/. They are small (~25 MB each) and never change once
#   written, so every one is copied into $OUT_DIR/static/ and kept -
#   the prune below never touches them.
#
# THE TRAP THIS SCRIPT EXISTS TO AVOID
#   You cannot `cp` a live SQLite database. store.py runs in WAL mode,
#   so a plain copy taken mid-write yields a file that is stale, torn,
#   or unopenable - and you will not find out until the instance is gone
#   and the copy is all you have. `VACUUM INTO` writes a consistent
#   snapshot from a single read transaction, and in WAL mode that read
#   does not block the collector's writes. Use it.
#
#   NOT `sqlite3 .backup`: it copies 100 pages at a time and starts over
#   whenever another process writes, which the collector does every
#   30 s. As the database grew, the copy step took 14 s (18 Oct),
#   1 h 50 min (25 Oct) and 19 h 48 min (1 Nov, 1.7 GB).
# =====================================================================
set -euo pipefail

DATA_DIR="${DATA_DIR:-$HOME/data}"
DB="$DATA_DIR/feed.db"
OUT_DIR="${OUT_DIR:-$HOME/backups}"
STATIC_DIR="${STATIC_DIR:-$DATA_DIR/raw/static}"
BUCKET=""
KEEP=4
OCI="${OCI:-oci}"

while [[ $# -gt 0 ]]; do
  case "$1" in
    --bucket) BUCKET="$2"; shift 2 ;;
    --keep)   KEEP="$2"; shift 2 ;;
    -h|--help) sed -n '2,30p' "$0"; exit 0 ;;
    *) echo "unknown option: $1" >&2; exit 2 ;;
  esac
done

command -v sqlite3 >/dev/null || { echo "need sqlite3: sudo apt install -y sqlite3" >&2; exit 1; }
[[ -f "$DB" ]] || { echo "no database at $DB" >&2; exit 1; }
mkdir -p "$OUT_DIR"

stamp=$(date -u +%Y%m%dT%H%M%SZ)
snap="$OUT_DIR/feed_$stamp.db"

echo "==> consistent snapshot (safe while the collector writes)"
# .timeout: wait out a collector commit rather than fail on SQLITE_BUSY
sqlite3 -cmd ".timeout 60000" "$DB" "VACUUM INTO '$snap'"

echo "==> integrity check"
# A backup you have not verified is a hope, not a backup.
result=$(sqlite3 "$snap" "PRAGMA integrity_check;")
if [[ "$result" != "ok" ]]; then
  echo "INTEGRITY CHECK FAILED: $result" >&2
  rm -f "$snap"
  exit 1
fi
rows=$(sqlite3 "$snap" "SELECT COUNT(*) FROM prediction;")
snaps=$(sqlite3 "$snap" "SELECT COUNT(*) FROM snapshot_log;")
days=$(sqlite3 "$snap" "SELECT COUNT(DISTINCT service_date) FROM prediction;")
echo "    ok - $rows prediction rows, $snaps snapshots, $days service days"

echo "==> compress"
gzip -6 -f "$snap"
snap="$snap.gz"
ls -lh "$snap" | awk '{print "    "$5"  "$9}'

echo "==> static timetables"
mkdir -p "$OUT_DIR/static"
new_static=0
for z in "$STATIC_DIR"/*.zip; do
  [[ -e "$z" ]] || continue
  if [[ ! -e "$OUT_DIR/static/$(basename "$z")" ]]; then
    cp "$z" "$OUT_DIR/static/"
    new_static=$((new_static + 1))
  fi
done
echo "    $new_static new, $(ls -1 "$OUT_DIR"/static/*.zip 2>/dev/null | wc -l) kept"

if [[ -n "$BUCKET" ]]; then
  echo "==> upload to Object Storage (bucket: $BUCKET)"
  if command -v "$OCI" >/dev/null; then
    ns=$("$OCI" os ns get --query 'data' --raw-output)
    "$OCI" os object put --namespace "$ns" --bucket-name "$BUCKET" \
        --file "$snap" --name "$(basename "$snap")" --force >/dev/null
    echo "    uploaded $(basename "$snap")"
    # timetables never change: upload each once, skip ones already there
    for z in "$OUT_DIR"/static/*.zip; do
      [[ -e "$z" ]] || continue
      if "$OCI" os object head --namespace "$ns" --bucket-name "$BUCKET" \
           --name "static/$(basename "$z")" >/dev/null 2>&1; then
        continue
      fi
      "$OCI" os object put --namespace "$ns" --bucket-name "$BUCKET" \
          --file "$z" --name "static/$(basename "$z")" >/dev/null
      echo "    uploaded static/$(basename "$z")"
    done
  else
    echo "    oci CLI not installed - skipping."
    echo "    bash -c \"\$(curl -L https://raw.githubusercontent.com/oracle/oci-cli/master/scripts/install/install.sh)\""
    echo "    then: oci setup config"
  fi
else
  echo "==> no --bucket given; snapshot kept locally only"
  echo "    PULL IT DOWN from your own machine:"
  echo "    ./pull_backups.sh   (or: rsync -az ubuntu@<ip>:$OUT_DIR/ ./backups/)"
fi

echo "==> prune (keeping $KEEP)"
ls -1t "$OUT_DIR"/feed_*.db.gz 2>/dev/null | tail -n +$((KEEP+1)) | while read -r old; do
  echo "    removing $(basename "$old")"
  rm -f "$old"
done

cat <<'NOTE'

Done. Two reminders:

  * Always Free Object Storage is 20 GB in the home region. A compressed
    route-filtered database fits; 95 GB of raw snapshots does not.
  * A copy that lives only in the same Oracle tenancy as the instance is
    not off-site. Pull one down to your own machine as well, at least
    at the pilot end and once a fortnight after that.
NOTE
