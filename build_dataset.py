#!/usr/bin/env python3
"""
STEP 3 - DATASET BUILDER
Capstone: Delay Propagation in Public Transit

Turns raw TripUpdates snapshots plus the static GTFS into the analysis
dataset: one row per stop-time observation, carrying signed deviation.

THE MATCHING RULE
-----------------
GTFS-Realtime publishes *predictions*, not arrivals. The feed never says
"the bus arrived at 14:32". So the observed arrival is estimated as:

    the last prediction issued for that stop before the predicted
    arrival time elapsed

i.e. among all snapshots for a given (service_date, trip_id, stop_sequence),
keep the one with the greatest snapshot_time subject to
snapshot_time <= predicted_time. Once the bus has passed, the agency stops
updating that stop, so the final pre-arrival prediction is the closest the
feed gets to ground truth.

This is a proxy, not an observation, and the paper must say so. It is the
standard approach in feed-derived reliability work, but it is a
measurement choice that a reader is entitled to challenge.

NOT OBSERVED
------------
The rule assumes the trip was still being tracked when the bus got to
the stop. It was not if the data ends first, or if the trip drops out of
the feed partway along (cancelled, vehicle swapped). Then the "last
prediction" is a forecast made minutes or an hour ahead. So a stop-time
is kept only if the trip had a real-time update no more than
SILENCE_LIMIT_S before the stop's predicted arrival, or any time after.

"Update" means one of the trip's predictions CHANGED: that is the only
activity the SQLite store records, so both storage paths decide alike.
Do not test the stop's own prediction instead. A stop near the start of
a route can hold one prediction for an hour while the bus waits, so it
looks stale in the store although the feed repeated it every poll.

Week 1 (7-13 Oct, routes 111 and 32): 98.5% of non-final stops show the
trip updating at or after arrival, and 97.8% of final stops go quiet less
than 2 minutes before it. The 2.2% of rows dropped ran far later than the
rest (+592 s against +202 s), so leaving them in is not neutral either:
--keep-unobserved rebuilds with them for the sensitivity analysis.

WHICH TIMETABLE
---------------
The agency republishes its static GTFS during collection, and collect.py
saves each one as MBTA_GTFS_<agency date>.zip. A service date is matched
against the newest version saved on or before it. Only if the trip_id is
absent from that version are the others searched, nearest first; those
matches are counted and reported. Pass every version (or the directory
holding them) to --gtfs.

ROUTES
------
Routes are filtered on the realtime feed's own route_id, exactly as the
SQLite store does at ingest, so both storage paths select the same trips.

FILTERING
---------
Only uncertainty < 300 (genuine real-time) is kept by default.
uncertainty == 300 is schedule-derived: including it compares the schedule
against itself. The exclusion count is reported and belongs in the paper.

Usage:
    python build_dataset.py --raw raw/20261008 --gtfs raw/static/
    python build_dataset.py --raw raw --gtfs raw/static/MBTA_GTFS_*.zip \\
                            --routes 111 32 --out deviations.csv
"""
import argparse
import collections
import csv
import datetime as dt
import io
import pathlib
import re
import sys
import zipfile

from google.transit import gtfs_realtime_pb2

from agency_time import to_service_seconds, service_date_for

# NOT OBSERVED: four 30 s polls. Fixed before the full analysis; do not tune.
SILENCE_LIMIT_S = 120
UNOBSERVED = f"trip silent >{SILENCE_LIMIT_S // 60} min before arrival"


def gtfs_time_to_seconds(hhmmss):
    """GTFS times can exceed 24:00:00 for after-midnight service."""
    try:
        h, m, s = (int(p) for p in hhmmss.split(":"))
    except ValueError:
        return None
    return h * 3600 + m * 60 + s


def load_schedule(gtfs_zip, routes=None):
    """Return {(trip_id, stop_sequence): (arrival_seconds, stop_id)} and trip->route."""
    sched = {}
    trip_route = {}
    trip_service = {}
    with zipfile.ZipFile(gtfs_zip) as z:
        with z.open("trips.txt") as fh:
            for row in csv.DictReader(io.TextIOWrapper(fh, "utf-8-sig")):
                if routes and row["route_id"] not in routes:
                    continue
                trip_route[row["trip_id"]] = row["route_id"]
                trip_service[row["trip_id"]] = row.get("service_id", "")
        keep = set(trip_route)
        with z.open("stop_times.txt") as fh:
            for row in csv.DictReader(io.TextIOWrapper(fh, "utf-8-sig")):
                tid = row["trip_id"]
                if tid not in keep:
                    continue
                secs = gtfs_time_to_seconds(row["arrival_time"])
                if secs is None:
                    continue
                sched[(tid, int(row["stop_sequence"]))] = (secs, row["stop_id"])
    return sched, trip_route, trip_service


_STAMP = re.compile(r"(\d{8})\.zip$")


def gtfs_versions(paths):
    """[(stamp, path)] for every static GTFS given, oldest first.

    Accepts zips or directories of zips. A single zip applies to every
    date whatever its name (the simulator's static.zip); with several,
    each must carry the YYYYMMDD stamp collect.py gives it, since that
    stamp is what decides which dates it covers.
    """
    files = []
    for p in map(pathlib.Path, paths):
        files.extend(sorted(p.glob("*.zip")) if p.is_dir() else [p])
    if not files:
        raise SystemExit(f"no static GTFS zip in {' '.join(paths)}")
    if len(files) == 1:
        return [("00000000", files[0])]
    versions = []
    for f in files:
        m = _STAMP.search(f.name)
        if not m:
            raise SystemExit(f"{f.name}: no YYYYMMDD stamp, so the dates it "
                             f"covers are unknown. Rename it or pass it alone.")
        versions.append((m.group(1), f))
    return sorted(versions)


def search_order(versions, service_date):
    """Versions to try for a service date: the one in force first (newest
    saved on or before the date, else the earliest), then the rest by
    distance from it."""
    i = 0
    for j, (stamp, _) in enumerate(versions):
        if stamp <= service_date:
            i = j
    return sorted(versions, key=lambda v: abs(versions.index(v) - i))


class Schedules:
    """The static timetable in force on each service date, loaded lazily."""

    def __init__(self, paths, routes=None):
        self.versions = gtfs_versions(paths)
        self.routes = routes
        self._loaded = {}
        self.used = collections.Counter()
        self.fallback = 0

    def _load(self, path):
        if path not in self._loaded:
            sched, trip_route, _ = load_schedule(path, self.routes)
            print(f"  {path.name}: {len(sched):,} scheduled stop-times "
                  f"across {len(trip_route):,} trips")
            self._loaded[path] = (sched, trip_route)
        return self._loaded[path]

    def lookup(self, service_date, trip_id, stop_sequence):
        """(arrival_seconds, stop_id, route_id), or None if unmatched."""
        for n, (_, path) in enumerate(search_order(self.versions, service_date)):
            sched, trip_route = self._load(path)
            if trip_id not in trip_route:
                continue
            entry = sched.get((trip_id, stop_sequence))
            if entry is None:
                return None
            self.used[path.name] += 1
            self.fallback += n > 0
            return entry + (trip_route[trip_id],)
        return None

    def report(self):
        print("\nTimetable versions used")
        print("-" * 56)
        for _, path in self.versions:
            print(f"  {path.name:<34}{self.used[path.name]:>9,}")
        if self.fallback:
            print(f"  {self.fallback:,} rows matched outside the version in "
                  f"force on their date (trip_id absent from it). Report this.")


def snapshot_paths(raw_root):
    """Collector snapshots under raw_root (<day>/tu_*.pb), or one file.

    verify_feed.py saves its spot checks as tripupdates_*.pb at the raw
    root. Those predate the study and are not pooled with it.
    """
    root = pathlib.Path(raw_root)
    if root.is_file():
        return [root]
    other = sum(1 for p in root.rglob("*.pb") if not p.name.startswith("tu_"))
    if other:
        print(f"  skipping {other} .pb not written by collect.py",
              file=sys.stderr)
    return sorted(root.rglob("tu_*.pb"))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--raw", required=True, help="dir of .pb snapshots (recursive)")
    ap.add_argument("--gtfs", required=True, nargs="+",
                    help="static GTFS zips, or the directory holding them")
    ap.add_argument("--routes", nargs="*", default=None)
    ap.add_argument("--out", default="deviations.csv")
    ap.add_argument("--keep-stalled", action="store_true",
                    help="also keep uncertainty==301 rows, flagged")
    ap.add_argument("--keep-unobserved", action="store_true",
                    help="also keep stop-times the trip went silent before "
                         "(sensitivity run; see NOT OBSERVED)")
    args = ap.parse_args()

    routes = set(args.routes) if args.routes else None

    schedules = Schedules(args.gtfs, routes)
    print(f"{len(schedules.versions)} static timetable version(s)")

    files = snapshot_paths(args.raw)
    if not files:
        print(f"No .pb files under {args.raw}", file=sys.stderr)
        return 1
    print(f"Reading {len(files):,} snapshots ...")

    # best[(service_date, trip_id, stop_sequence)] = (snapshot_ts, pred_ts, unc, route)
    best = {}
    excluded = collections.Counter()
    # count UNIQUE (date, trip, seq) keys, not snapshot appearances:
    # every stop appears in many snapshots, so counting appearances
    # inflates the exclusion rate by an order of magnitude.
    excluded_keys = collections.defaultdict(set)
    seen_keys = set()
    parse_errors = 0

    # Trip activity for NOT OBSERVED, as store.Ingestor records it: the
    # latest snapshot at which a usable prediction for the trip changed.
    # The Ingestor forgets a stop an hour after its predicted time and then
    # stores it afresh if it reappears; prev_snap reproduces that.
    last_value = {}
    trip_last = {}
    prev_snap = 0

    for i, path in enumerate(files, 1):
        if i % 500 == 0:
            print(f"  {i:,}/{len(files):,}")
        feed = gtfs_realtime_pb2.FeedMessage()
        try:
            feed.ParseFromString(path.read_bytes())
        except Exception:
            parse_errors += 1
            continue
        snap_ts = feed.header.timestamp or int(path.stat().st_mtime)

        for ent in feed.entity:
            if not ent.HasField("trip_update"):
                continue
            tu = ent.trip_update
            tid = tu.trip.trip_id
            route = tu.trip.route_id or ""
            if routes and route not in routes:
                continue
            service_date = tu.trip.start_date or service_date_for(snap_ts)

            for stu in tu.stop_time_update:
                if not stu.HasField("stop_sequence"):
                    continue
                ev = stu.arrival if stu.HasField("arrival") else None
                if ev is None or not ev.time:
                    continue
                unc = ev.uncertainty if ev.HasField("uncertainty") else None
                key = (service_date, tid, stu.stop_sequence)
                seen_keys.add(key)

                prev = last_value.get(key)
                if prev is not None and prev[0] < prev_snap - 3600:
                    prev = None
                if prev != (ev.time, unc):
                    last_value[key] = (ev.time, unc)
                    if (unc is None or unc < 300
                            or (unc == 301 and args.keep_stalled)):
                        trip = (service_date, tid)
                        trip_last[trip] = max(trip_last.get(trip, 0), snap_ts)

                # absent uncertainty == normal real-time prediction on the
                # MBTA bus feed (verified: absent always has a vehicle
                # assigned, unc==300 never does). Excluding it drops ~86%.
                if unc is not None:
                    if unc == 300:
                        excluded["schedule-derived (unc=300)"] += 1
                        excluded_keys["schedule-derived (unc=300)"].add(key)
                        continue
                    if unc == 301 and not args.keep_stalled:
                        excluded["stalled (unc=301)"] += 1
                        excluded_keys["stalled (unc=301)"].add(key)
                        continue
                    if unc > 301:
                        excluded["invalid (unc>301)"] += 1
                        excluded_keys["invalid (unc>301)"].add(key)
                        continue

                # the matching rule: last prediction before it elapsed
                if snap_ts > ev.time:
                    continue
                prev = best.get(key)
                if prev is None or snap_ts > prev[0]:
                    best[key] = (snap_ts, ev.time, unc, route)
        prev_snap = snap_ts

    print(f"  {len(best):,} matched stop-time observations")
    if parse_errors:
        print(f"  {parse_errors} snapshots failed to parse")

    rows = 0
    unmatched = 0
    unobserved = 0
    with open(args.out, "w", newline="") as fh:
        w = csv.writer(fh)
        w.writerow(["service_date", "route_id", "trip_id", "stop_sequence",
                    "stop_id", "scheduled_arrival_s", "observed_arrival_s",
                    "deviation_s", "uncertainty", "n_stops_in_trip"])
        trip_len = collections.Counter()
        for (sd, tid, seq) in best:
            trip_len[(sd, tid)] = max(trip_len[(sd, tid)], seq)

        for (sd, tid, seq), (snap_ts, pred_ts, unc, route) in sorted(best.items()):
            if (not args.keep_unobserved
                    and pred_ts - trip_last[(sd, tid)] > SILENCE_LIMIT_S):
                unobserved += 1
                continue
            entry = schedules.lookup(sd, tid, seq)
            if entry is None:
                unmatched += 1
                continue
            sched_secs, stop_id, sched_route = entry
            # observed seconds-since-midnight on the service date
            obs_secs = to_service_seconds(pred_ts, sd)
            deviation = obs_secs - sched_secs
            # guard against clock/rollover nonsense
            if abs(deviation) > 4 * 3600:
                unmatched += 1
                continue
            w.writerow([sd, route or sched_route, tid, seq, stop_id,
                        int(sched_secs), int(obs_secs), int(deviation), unc,
                        trip_len[(sd, tid)]])
            rows += 1

    print(f"\nWrote {rows:,} rows -> {args.out}")
    if unmatched:
        print(f"  {unmatched:,} observations dropped (no schedule match or "
              f"implausible deviation)")
    schedules.report()

    # Exclusion rate on UNIQUE stop-time observations. A stop appears in
    # many snapshots; counting appearances would overstate exclusions badly.
    kept_keys = set(best)
    lost = {r: len(k - kept_keys) for r, k in excluded_keys.items()}
    if unobserved:
        lost[UNOBSERVED] = unobserved
    denom = max(len(seen_keys), 1)
    print(f"\nExclusions on unique stop-time observations "
          f"({len(seen_keys):,} seen)")
    print("-" * 56)
    for reason in sorted(lost, key=lambda r: -lost[r]):
        n = lost[reason]
        print(f"  {reason:<34}{n:>9,}  {100*n/denom:5.1f}%")
    print(f"  {'kept and matched':<34}{rows:>9,}  {100*rows/denom:5.1f}%")
    print("\n  Report the kept percentage in the methods section: it bounds")
    print("  how much of the service the findings describe.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
