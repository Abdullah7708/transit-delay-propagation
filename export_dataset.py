#!/usr/bin/env python3
"""
DATASET EXPORT FROM THE SQLITE STORE
Capstone: Delay Propagation in Public Transit

Produces exactly the same CSV as build_dataset.py, but reading the
prediction store instead of raw .pb files. Same columns, same matching
rule, same exclusion accounting - so the analysis downstream cannot tell
which storage route was used.

    the observed arrival is the LAST prediction issued for a stop
    before its predicted arrival time elapsed

In SQL that is a window function: partition by (service_date, trip_id,
stop_sequence), order by snapshot_ts descending, keep row 1, having first
restricted to snapshot_ts <= predicted_ts.

Each service date is matched against the static timetable in force on
it, by the same rule as build_dataset.py (see WHICH TIMETABLE there).
Stop-times the trip went silent before are dropped by the same rule too
(see NOT OBSERVED there); --keep-unobserved keeps them.

Because the store keeps the whole prediction trajectory, the rule can be
changed here without recollecting anything.

Usage:
    python export_dataset.py --db feed.db --gtfs static.zip --out deviations.csv
    python export_dataset.py --db feed.db --gtfs backups/static/ --routes 111 32 \\
                             --keep-stalled
"""
import argparse
import collections
import csv
import datetime as dt
import sqlite3
import sys

from agency_time import to_service_seconds
from build_dataset import SILENCE_LIMIT_S, UNOBSERVED, Schedules

# Genuine real-time, as build_dataset.py filters it: uncertainty absent or
# below 300, plus 301 (stalled) under --keep-stalled. Never 300.
USABLE = "(uncertainty IS NULL OR uncertainty < 300 OR (uncertainty = 301 AND :stalled))"

PICK_LAST = f"""
SELECT service_date, route_id, trip_id, stop_sequence, stop_id,
       snapshot_ts, predicted_ts, uncertainty
FROM (
    SELECT *, ROW_NUMBER() OVER (
        PARTITION BY service_date, trip_id, stop_sequence
        ORDER BY snapshot_ts DESC
    ) AS rn
    FROM prediction
    WHERE snapshot_ts <= predicted_ts
      AND {USABLE}
)
WHERE rn = 1
ORDER BY service_date, trip_id, stop_sequence
"""

# The trip's last real-time update: every row here is a change, so this is
# the activity NOT OBSERVED in build_dataset.py is defined on.
TRIP_LAST = f"""
SELECT service_date, trip_id, MAX(snapshot_ts)
FROM prediction
WHERE {USABLE}
GROUP BY service_date, trip_id
"""

# Exclusion accounting is on UNIQUE (service_date, trip_id, stop_sequence)
# keys, never on row appearances - a stop appears in hundreds of snapshots
# and counting appearances overstates exclusions by orders of magnitude.
# A key counts as excluded only if it was never kept, mirroring
# build_dataset.py exactly.
COUNT_KEYS = """
SELECT COUNT(*) FROM
  (SELECT DISTINCT service_date, trip_id, stop_sequence FROM prediction)
"""

COUNT_EXCLUDED = f"""
WITH kept AS (
    SELECT DISTINCT service_date, trip_id, stop_sequence
    FROM prediction
    WHERE snapshot_ts <= predicted_ts
      AND {USABLE}
),
flagged AS (
    SELECT DISTINCT service_date, trip_id, stop_sequence,
        CASE
            WHEN uncertainty = 300   THEN 'schedule-derived (unc=300)'
            WHEN uncertainty = 301   THEN 'stalled (unc=301)'
            WHEN uncertainty > 301   THEN 'invalid (unc>301)'
        END AS reason
    FROM prediction
    WHERE NOT {USABLE}
)
SELECT f.reason, COUNT(*)
FROM flagged f
LEFT JOIN kept k
       ON k.service_date  = f.service_date
      AND k.trip_id       = f.trip_id
      AND k.stop_sequence = f.stop_sequence
WHERE k.trip_id IS NULL
GROUP BY f.reason
"""


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--db", required=True)
    ap.add_argument("--gtfs", required=True, nargs="+",
                    help="static GTFS zips, or the directory holding them")
    ap.add_argument("--routes", nargs="*", default=None)
    ap.add_argument("--out", default="deviations.csv")
    ap.add_argument("--keep-stalled", action="store_true",
                    help="also keep uncertainty==301 rows, flagged")
    ap.add_argument("--keep-unobserved", action="store_true",
                    help="also keep stop-times the trip went silent before "
                         "(sensitivity run; see NOT OBSERVED in build_dataset.py)")
    args = ap.parse_args()

    routes = set(args.routes) if args.routes else None

    schedules = Schedules(args.gtfs, routes)
    print(f"{len(schedules.versions)} static timetable version(s)")

    conn = sqlite3.connect(args.db)
    usable = {"stalled": int(args.keep_stalled)}

    print("Selecting the last prediction before elapse ...")
    picked = conn.execute(PICK_LAST, usable).fetchall()
    print(f"  {len(picked):,} matched stop-time observations")
    trip_last = {(sd, tid): ts
                 for sd, tid, ts in conn.execute(TRIP_LAST, usable)}

    trip_len = collections.Counter()
    for sd, _, tid, seq, *_ in picked:
        trip_len[(sd, tid)] = max(trip_len[(sd, tid)], seq)

    rows = unmatched = unobserved = 0
    with open(args.out, "w", newline="") as fh:
        w = csv.writer(fh)
        w.writerow(["service_date", "route_id", "trip_id", "stop_sequence",
                    "stop_id", "scheduled_arrival_s", "observed_arrival_s",
                    "deviation_s", "uncertainty", "n_stops_in_trip"])
        for (sd, route, tid, seq, stop_id, _snap, pred_ts, unc) in picked:
            if (not args.keep_unobserved
                    and pred_ts - trip_last[(sd, tid)] > SILENCE_LIMIT_S):
                unobserved += 1
                continue
            entry = schedules.lookup(sd, tid, seq)
            if entry is None:
                unmatched += 1
                continue
            sched_secs, sched_stop, sched_route = entry
            obs_secs = to_service_seconds(pred_ts, sd)
            deviation = obs_secs - sched_secs
            if abs(deviation) > 4 * 3600:
                unmatched += 1
                continue
            w.writerow([sd, route or sched_route, tid, seq,
                        stop_id or sched_stop, int(sched_secs), int(obs_secs),
                        int(deviation), unc, trip_len[(sd, tid)]])
            rows += 1

    print(f"\nWrote {rows:,} rows -> {args.out}")
    if unmatched:
        print(f"  {unmatched:,} observations dropped (no schedule match or "
              f"implausible deviation)")
    schedules.report()

    denom = conn.execute(COUNT_KEYS).fetchone()[0] or 1
    counts = dict(conn.execute(COUNT_EXCLUDED, usable).fetchall())
    if unobserved:
        counts[UNOBSERVED] = unobserved
    print(f"\nExclusions on unique stop-time observations ({denom:,} seen)")
    print("-" * 56)
    for reason, n in sorted(counts.items(), key=lambda kv: -kv[1]):
        print(f"  {reason:<34}{n:>9,}  {100*n/denom:5.1f}%")
    print(f"  {'kept and matched':<34}{rows:>9,}  {100*rows/denom:5.1f}%")

    n_snap = conn.execute("SELECT COUNT(*) FROM snapshot_log").fetchone()[0]
    n_gap = conn.execute("SELECT COUNT(*) FROM gap").fetchone()[0]
    print(f"\n  {n_snap:,} snapshots ingested, {n_gap:,} gaps logged.")
    print("  Report the kept percentage and the gap count in the methods.")
    conn.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
