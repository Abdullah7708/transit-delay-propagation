#!/usr/bin/env python3
"""
STEP 3b - COVARIATES
Capstone: Delay Propagation in Public Transit

Adds the three model covariates that are not in the realtime feed:

  headway_s   scheduled gap to the previous trip on the same route and
              direction, from the static GTFS. Needed for the secondary
              hypothesis (does propagation differ by service frequency?).
  day_type    weekday / weekend, from service_date.
  tod_block   night / am_peak / midday / pm_peak / evening, from the
              scheduled arrival time.

HOW HEADWAY IS COMPUTED
-----------------------
For each (route_id, direction_id, service_id), trips are ordered by their
departure time at the first stop. A trip's headway is the gap to the
previous trip in that ordering. The first trip of each group has no
predecessor and gets no headway - those rows are marked, not silently
dropped.

Headway is taken from the timetable version in force on each row's
service date, chosen exactly as build_dataset.py chooses it.

This is scheduled headway, not observed headway. It is a property of the
timetable, which is what the hypothesis is about: whether propagation
differs on routes that are *planned* to run frequently.

PROFILE MODE
------------
    python add_covariates.py --gtfs static.zip --profile

Reports headway spread per route WITHOUT needing a dataset. Run this
before choosing routes: a route scheduled at a near-constant headway all
day gives the interaction term almost nothing to work with, and the
secondary hypothesis will be untestable on it no matter how much data
you collect.

Usage:
    python add_covariates.py --gtfs static.zip --profile
    python add_covariates.py --data deviations.csv --gtfs raw/static/ \\
                             --out deviations_full.csv
"""
import argparse
import collections
import csv
import datetime as dt
import io
import statistics
import sys
import zipfile

from build_dataset import gtfs_versions, search_order


def gtfs_time_to_seconds(hhmmss):
    try:
        h, m, s = (int(p) for p in hhmmss.split(":"))
    except (ValueError, AttributeError):
        return None
    return h * 3600 + m * 60 + s


def compute_headways(gtfs_zip, routes=None):
    """Return {trip_id: headway_seconds} plus per-route diagnostics."""
    trips = {}
    with zipfile.ZipFile(gtfs_zip) as z:
        with z.open("trips.txt") as fh:
            for row in csv.DictReader(io.TextIOWrapper(fh, "utf-8-sig")):
                if routes and row["route_id"] not in routes:
                    continue
                trips[row["trip_id"]] = (
                    row["route_id"],
                    row.get("direction_id", "0"),
                    row.get("service_id", ""))

        # departure time at each trip's first stop
        first_dep = {}
        with z.open("stop_times.txt") as fh:
            for row in csv.DictReader(io.TextIOWrapper(fh, "utf-8-sig")):
                tid = row["trip_id"]
                if tid not in trips:
                    continue
                seq = int(row["stop_sequence"])
                secs = gtfs_time_to_seconds(
                    row.get("departure_time") or row.get("arrival_time"))
                if secs is None:
                    continue
                cur = first_dep.get(tid)
                if cur is None or seq < cur[0]:
                    first_dep[tid] = (seq, secs)

    groups = collections.defaultdict(list)
    for tid, (route, direction, service) in trips.items():
        if tid in first_dep:
            groups[(route, direction, service)].append(
                (first_dep[tid][1], tid))

    headway = {}
    per_route = collections.defaultdict(list)
    for (route, direction, service), items in groups.items():
        items.sort()
        for i in range(1, len(items)):
            gap = items[i][0] - items[i - 1][0]
            if 0 < gap <= 4 * 3600:      # ignore overnight gaps
                headway[items[i][1]] = gap
                per_route[route].append(gap)
    return headway, per_route, trips


def profile(per_route):
    print(f"\n{'route':<10}{'trips':>8}{'min':>8}{'median':>9}{'max':>8}"
          f"{'IQR':>8}{'spread':>10}")
    print("-" * 61)
    ranked = sorted(per_route.items(), key=lambda kv: -len(kv[1]))
    for route, gaps in ranked[:25]:
        if len(gaps) < 4:
            continue
        gaps = sorted(gaps)
        q1 = gaps[len(gaps) // 4]
        q3 = gaps[3 * len(gaps) // 4]
        med = statistics.median(gaps)
        iqr = q3 - q1
        # spread relative to the median: how much variation is there to model?
        rel = iqr / med if med else 0
        verdict = "good" if rel >= 0.5 else ("weak" if rel >= 0.25 else "FLAT")
        print(f"{route:<10}{len(gaps):>8}{gaps[0]//60:>6}m{med//60:>8.0f}m"
              f"{gaps[-1]//60:>6}m{iqr//60:>6.0f}m{verdict:>10}")
    print("\n  spread = interquartile range / median headway")
    print("  'FLAT' routes are scheduled at near-constant frequency. The")
    print("  stop_sequence x headway interaction has little to work with")
    print("  there, so the secondary hypothesis will be weak regardless of")
    print("  sample size. Pick at least one route marked 'good'.")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--gtfs", required=True, nargs="+",
                    help="static GTFS zips, or the directory holding them; "
                         "--profile uses the newest")
    ap.add_argument("--data", help="deviations.csv from build_dataset.py")
    ap.add_argument("--out", default="deviations_full.csv")
    ap.add_argument("--routes", nargs="*", default=None)
    ap.add_argument("--profile", action="store_true",
                    help="report headway spread per route and exit")
    args = ap.parse_args()

    routes = set(args.routes) if args.routes else None
    versions = gtfs_versions(args.gtfs)
    cache = {}

    def headways(path):
        if path not in cache:
            print(f"Computing scheduled headways from {path.name} ...")
            cache[path] = compute_headways(path, routes)
            headway, per_route, _ = cache[path]
            print(f"  {len(headway):,} trips with a measurable headway "
                  f"across {len(per_route)} routes")
        return cache[path]

    if args.profile or not args.data:
        profile(headways(versions[-1][1])[1])
        return 0

    def headway_for(service_date, trip_id):
        for _, path in search_order(versions, service_date):
            headway, _, trips = headways(path)
            if trip_id in trips:
                return headway.get(trip_id)
        return None

    n_in = n_out = n_no_headway = 0
    with open(args.data, newline="") as fin, \
            open(args.out, "w", newline="") as fout:
        r = csv.DictReader(fin)
        cols = list(r.fieldnames) + ["headway_s", "day_type", "tod_block"]
        w = csv.DictWriter(fout, fieldnames=cols)
        w.writeheader()
        for row in r:
            n_in += 1
            hw = headway_for(row["service_date"], row["trip_id"])
            if hw is None:
                n_no_headway += 1
            row["headway_s"] = hw if hw is not None else ""

            try:
                d = dt.datetime.strptime(row["service_date"], "%Y%m%d")
                row["day_type"] = "weekend" if d.weekday() >= 5 else "weekday"
            except ValueError:
                row["day_type"] = ""

            try:
                hour = (int(row["scheduled_arrival_s"]) // 3600) % 24
                row["tod_block"] = (
                    "night" if hour < 6 else
                    "am_peak" if hour < 9 else
                    "midday" if hour < 15 else
                    "pm_peak" if hour < 19 else "evening")
            except (ValueError, KeyError):
                row["tod_block"] = ""

            w.writerow(row)
            n_out += 1

    print(f"\nWrote {n_out:,} rows -> {args.out}")
    if n_no_headway:
        pct = 100 * n_no_headway / max(n_in, 1)
        print(f"  {n_no_headway:,} rows ({pct:.1f}%) have no headway: these are")
        print("  first trips of the day with no predecessor. They are kept with")
        print("  an empty headway_s and will be dropped by both models, since")
        print("  headway is a covariate in each. Report this count in the methods.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
