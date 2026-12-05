#!/usr/bin/env python3
"""
Exclusion counts per route (milestone 19).

export_dataset.py (frozen) counts exclusions over the whole store, so its
table is pooled across routes; --routes only limits the timetable lookup.
The proposal's ethics plan (item 20b) promises the exclusion rate per
route, so that uneven coverage is visible.

This script runs export_dataset.py's own SQL, unchanged, once per route.
A TEMP VIEW named `prediction` holding one route's rows shadows the real
table: SQLite resolves an unqualified name in the temp schema first. The
not-observed rule is applied exactly as the exporter applies it. The
per-route counts must sum to the pooled table, and the script checks that.

Timetable matching is not repeated here (it needs no route split: no row
failed it, and no deviation was implausible). Pass the per-route kept
counts from the exporter's output with --kept to check the last column.

Usage:
    python exclusions_by_route.py --db feed_window.db --routes 111 32 \
        --kept 302078 251970
"""
import argparse
import sqlite3
import sys

from build_dataset import SILENCE_LIMIT_S
from export_dataset import COUNT_EXCLUDED, COUNT_KEYS, PICK_LAST, TRIP_LAST

REASONS = ["schedule-derived (unc=300)", "stalled (unc=301)", "invalid (unc>301)"]


def count(conn, route):
    if not route.isalnum():          # a view cannot take a bound parameter
        sys.exit(f"route id must be alphanumeric: {route!r}")
    conn.execute("DROP VIEW IF EXISTS temp.prediction")
    conn.execute("CREATE TEMP VIEW prediction AS SELECT * FROM main.prediction "
                 f"WHERE route_id = '{route}'")
    usable = {"stalled": 0}
    seen = conn.execute(COUNT_KEYS).fetchone()[0]
    flagged = dict(conn.execute(COUNT_EXCLUDED, usable).fetchall())
    picked = conn.execute(PICK_LAST, usable).fetchall()
    trip_last = {(sd, tid): ts for sd, tid, ts in conn.execute(TRIP_LAST, usable)}
    unobserved = sum(1 for sd, _r, tid, _q, _s, _n, pred, _u in picked
                     if pred - trip_last[(sd, tid)] > SILENCE_LIMIT_S)
    c = {"seen": seen, **{r: flagged.get(r, 0) for r in REASONS},
         "no usable prediction before arrival":
             seen - sum(flagged.values()) - len(picked),
         "not observed (trip silent > 2 min)": unobserved,
         "kept": len(picked) - unobserved}
    return c


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--db", required=True)
    ap.add_argument("--routes", nargs="+", required=True)
    ap.add_argument("--kept", nargs="*", type=int,
                    help="kept rows per route from export_dataset.py, same order")
    args = ap.parse_args()

    conn = sqlite3.connect(f"file:{args.db}?mode=ro", uri=True)
    per = {r: count(conn, r) for r in args.routes}
    conn.execute("DROP VIEW IF EXISTS temp.prediction")
    pooled_seen = conn.execute(COUNT_KEYS).fetchone()[0]

    keys = list(next(iter(per.values())))
    w = max(len(k) for k in keys)
    print(f"{'':<{w}}" + "".join(f"{'route ' + r:>22}" for r in args.routes)
          + f"{'all':>12}")
    for k in keys:
        tot = sum(per[r][k] for r in args.routes)
        cells = "".join(f"{per[r][k]:>12,} {100 * per[r][k] / per[r]['seen']:6.2f}% "
                        for r in args.routes)
        print(f"{k:<{w}}{cells}{tot:>12,}")

    problems = 0
    if sum(per[r]["seen"] for r in args.routes) != pooled_seen:
        print(f"CHECK FAILED: routes' seen keys do not sum to the store's "
              f"{pooled_seen:,}", file=sys.stderr)
        problems += 1
    if args.kept:
        for r, k in zip(args.routes, args.kept):
            if per[r]["kept"] != k:
                print(f"CHECK FAILED: route {r} kept {per[r]['kept']:,} here, "
                      f"{k:,} in the export", file=sys.stderr)
                problems += 1
    print("checks passed" if not problems else f"{problems} check(s) failed")
    return problems


if __name__ == "__main__":
    sys.exit(main())
