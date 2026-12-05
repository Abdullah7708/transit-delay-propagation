#!/usr/bin/env bash
# =====================================================================
# WEEKLY COLLECTION CHECK
# Capstone: Delay Propagation in Public Transit
#
#     ./server_check.sh
#
# Five minutes a week. The cheapest insurance in the project: a
# collector that died on day three and was noticed on day thirty is the
# single most expensive failure available to you.
#
# Exit code is the number of problems found, so it can gate a cron mail.
# =====================================================================
set -uo pipefail

DATA_DIR="${DATA_DIR:-$HOME/data}"
EXPECTED_PER_DAY=2880          # one poll every 30s
# Raw .pb accrues ~2.45 GB/day (measured). This check runs WEEKLY, so the
# threshold has to cover a week plus margin - 5 GB would warn you two days
# before the disk fills, by which time the next check is already too late.
MIN_FREE_GB=20
problems=0

ok()   { printf '  \033[32mOK\033[0m   %s\n' "$*"; }
bad()  { printf '  \033[31mFAIL\033[0m %s\n' "$*"; problems=$((problems+1)); }
warn() { printf '  \033[33mWARN\033[0m %s\n' "$*"; }

echo "Collection check - $(date -u '+%Y-%m-%d %H:%M UTC')"
echo "Agency time       $(TZ=America/New_York date '+%Y-%m-%d %H:%M %Z')"
echo "----------------------------------------------------------------"

# 1. is it running -----------------------------------------------------
if systemctl is-active --quiet gtfs-collector 2>/dev/null; then
  since=$(systemctl show gtfs-collector -p ActiveEnterTimestamp --value 2>/dev/null)
  ok "collector active since $since"
else
  bad "collector NOT running - 'sudo systemctl start gtfs-collector'"
fi

restarts=$(systemctl show gtfs-collector -p NRestarts --value 2>/dev/null || echo 0)
if [[ "${restarts:-0}" -gt 5 ]]; then
  warn "$restarts restarts - check $DATA_DIR/collect.log for a loop"
else
  ok "$restarts restarts"
fi

# 2. is it producing ---------------------------------------------------
# Two things this got wrong before, both of which raised false alarms:
#
#   a) It derived the folder names from UTC. collect.py names them by
#      AGENCY service day. Between 00:00 and 04:00 UTC the UTC date is
#      already tomorrow in Boston, so the check looked for a folder that
#      does not exist yet and reported "no snapshots at all" - a FAIL, on
#      exactly the late-night check you are most likely to run.
#
#   b) It compared a PARTIAL day against a full day's 2,880. The first
#      service day is partial by definition, and so is any day the
#      collector was restarted in. That is not a shortfall.
#
# Expectation is now the window the collector was actually up inside
# that service day. Adding a day in agency time also means the 1 Nov
# DST fallback gets its true 25 hours (3,000 polls) without an edit.
AGENCY_TZ=America/New_York
today=$(TZ=$AGENCY_TZ date +%Y%m%d)
yesterday=$(TZ=$AGENCY_TZ date -d yesterday +%Y%m%d)

start_str=$(systemctl show gtfs-collector -p ActiveEnterTimestamp --value 2>/dev/null)
start_epoch=$(date -d "${start_str:-@0}" +%s 2>/dev/null || echo 0)
now_epoch=$(date +%s)

expected_for() {
  local d="$1" iso noon nextiso ds de ws we
  iso="${d:0:4}-${d:4:2}-${d:6:2}"
  ds=$(TZ=$AGENCY_TZ date -d "$iso 00:00:00" +%s)
  # NOT `date -d "$iso 00:00:00 + 1 day"`. GNU date absorbs the "+ 1" as a
  # UTC OFFSET (00:00:00+01:00) and only then applies the relative day, so
  # that form returns 19:00 the SAME evening and silently truncates the
  # window by five hours. Anchor at noon, add 24h to land on the next
  # calendar day whichever way the clocks move, then take that day's local
  # midnight. No arithmetic is ever done on a string date.
  noon=$(TZ=$AGENCY_TZ date -d "$iso 12:00:00" +%s)
  nextiso=$(TZ=$AGENCY_TZ date -d "@$((noon + 86400))" +%Y-%m-%d)
  de=$(TZ=$AGENCY_TZ date -d "$nextiso 00:00:00" +%s)
  ws=$(( start_epoch > ds ? start_epoch : ds ))
  we=$(( now_epoch   < de ? now_epoch   : de ))
  if (( we > ws )); then echo $(( (we - ws) / 30 )); else echo 0; fi
}

for d in "$yesterday" "$today"; do
  n=$(ls "$DATA_DIR/raw/$d" 2>/dev/null | wc -l)
  exp=$(expected_for "$d")
  if   [[ "$exp" -le 0 ]]; then ok   "$d: collector was not up this service day"
  elif [[ "$n" -eq 0 ]];   then bad  "$d: no snapshots, expected ~$exp"
  elif [[ "$n" -lt $((exp * 80 / 100)) ]]; then
    bad  "$d: $n of ~$exp expected ($((n * 100 / exp))%)"
  elif [[ "$n" -lt $((exp * 95 / 100)) ]]; then
    warn "$d: $n of ~$exp expected ($((n * 100 / exp))%)"
  else
    ok   "$d: $n snapshots, $((n * 100 / exp))% of ~$exp expected"
  fi
done

# 3. gaps --------------------------------------------------------------
if [[ -f "$DATA_DIR/raw/gaps.log" ]]; then
  g=$(wc -l < "$DATA_DIR/raw/gaps.log")
  if [[ "$g" -gt 50 ]]; then warn "$g failed polls logged - report this figure in the methods"
  else ok "$g failed polls logged"; fi
else
  ok "no gaps.log (no failed polls yet)"
fi

# 4. static GTFS -------------------------------------------------------
nstatic=$(ls "$DATA_DIR/raw/static"/*.zip 2>/dev/null | wc -l)
if [[ "$nstatic" -eq 0 ]]; then
  bad "no static GTFS saved - nothing can be matched to a schedule later"
else
  ok "$nstatic static GTFS snapshot(s)"
fi

# 5. disk --------------------------------------------------------------
free_gb=$(df -BG --output=avail / | tail -1 | tr -dc '0-9')
if [[ "$free_gb" -lt "$MIN_FREE_GB" ]]; then
  bad "${free_gb}G free - a full disk stops collection silently"
else
  ok "${free_gb}G free"
fi
echo "       data so far: $(du -sh "$DATA_DIR" 2>/dev/null | cut -f1)"

# 6. idle-reclamation guard -------------------------------------------
# Oracle reclaims Always Free instances idle on CPU, network and memory
# at the 95th percentile across 7 days. If this timer stops, the VM
# becomes a candidate.
if systemctl is-active --quiet keepbusy.timer 2>/dev/null; then
  ok "keepbusy.timer active (idle-reclamation guard)"
else
  warn "keepbusy.timer NOT active - instance may be reclaimed as idle"
fi

echo "----------------------------------------------------------------"
if [[ "$problems" -eq 0 ]]; then
  echo "All clear."
else
  echo "$problems problem(s) need attention."
fi

cat <<'NEXT'

Before you close this: pull the data down. Five weeks of collection
should not exist only on a free-tier VM.

    rsync -az --info=progress2 ubuntu@<ip>:~/data/raw/ ./raw_backup/

Then send the weekly status note - what completed, what is in progress,
what changed in the risks, what is next.
NEXT

exit "$problems"