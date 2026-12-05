#!/usr/bin/env python3
"""
DIAGNOSTIC - what does an absent `uncertainty` mean on the MBTA bus feed?
Capstone: Delay Propagation in Public Transit

MBTA documents uncertainty values for buses:

    < 300   valid real-time prediction
    300     real-time not available; vehicle not yet assigned to the trip
    301     valid real-time, bus stalled or significantly delayed
    > 301   likely invalid

What the documentation does NOT define is what an ABSENT uncertainty
means - and on the bus feed the field is absent for the overwhelming
majority of stop-time updates. Treating absent as unusable throws the
whole feed away. Treating it as usable without checking would be worse:
it could silently mix schedule-derived rows into the dataset and
manufacture deviations of zero.

So this settles it from evidence rather than assumption, using three
independent signals:

  1. VEHICLE ASSIGNMENT. MBTA's own definition of 300 is "vehicle not yet
     assigned". If absent-uncertainty trips carry a vehicle and unc=300
     trips do not, absent means real-time.

  2. SCHEDULE RELATIONSHIP. A stop marked NO_DATA or a trip marked
     SCHEDULED-with-no-vehicle is not a live observation.

  3. DEVIATION FROM THE TIMETABLE (needs --gtfs). A schedule-derived
     prediction equals the timetable almost exactly. A real-time one does
     not. If the absent bucket shows a wide spread of deviations and the
     unc=300 bucket sits near zero, that is conclusive.

Usage:
    python diagnose_uncertainty.py --file raw/tripupdates_*.pb
    python diagnose_uncertainty.py --file raw/tu.pb --gtfs MBTA_GTFS.zip
"""
import argparse
import collections
import csv
import glob
import io
import statistics
import sys
import zipfile

from google.transit import gtfs_realtime_pb2 as rt

from agency_time import to_service_seconds

SR_TRIP = {0: "SCHEDULED", 1: "ADDED", 2: "UNSCHEDULED", 3: "CANCELED",
           5: "REPLACEMENT", 6: "DUPLICATED", 7: "DELETED"}
SR_STOP = {0: "SCHEDULED", 1: "SKIPPED", 2: "NO_DATA", 3: "UNSCHEDULED"}


def bucket(unc):
    if unc is None:
        return "absent"
    if unc < 300:
        return "<300"
    if unc == 300:
        return "300"
    if unc == 301:
        return "301"
    return ">301"


ORDER = ["absent", "<300", "300", "301", ">301"]


def load_schedule(gtfs_zip, routes):
    """(trip_id, stop_sequence) -> scheduled arrival seconds since midnight."""
    sched, keep = {}, set()
    with zipfile.ZipFile(gtfs_zip) as z:
        with z.open("trips.txt") as fh:
            for row in csv.DictReader(io.TextIOWrapper(fh, "utf-8-sig")):
                if routes and row["route_id"] not in routes:
                    continue
                keep.add(row["trip_id"])
        with z.open("stop_times.txt") as fh:
            for row in csv.DictReader(io.TextIOWrapper(fh, "utf-8-sig")):
                if row["trip_id"] not in keep:
                    continue
                try:
                    h, m, s = (int(x) for x in row["arrival_time"].split(":"))
                except (ValueError, AttributeError):
                    continue
                sched[(row["trip_id"], int(row["stop_sequence"]))] = h*3600 + m*60 + s
    return sched


def table(title, rows, cols):
    print(f"\n{title}")
    width = max([len(c) for c in cols] + [10])
    print("  " + " " * 10 + "".join(f"{c:>{width+2}}" for c in cols) + f"{'total':>9}")
    print("  " + "-" * (10 + (width + 2) * len(cols) + 9))
    for key in ORDER:
        if key not in rows:
            continue
        counts = rows[key]
        tot = sum(counts.values())
        if not tot:
            continue
        cells = "".join(f"{counts.get(c,0):>{width+2},}" for c in cols)
        print(f"  {key:<10}{cells}{tot:>9,}")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--file", required=True, nargs="+",
                    help="one or more .pb snapshots; shell globs work")
    ap.add_argument("--gtfs", help="static GTFS zip, enables the deviation test")
    ap.add_argument("--routes", nargs="*", default=None)
    args = ap.parse_args()

    paths = sorted({q for pat in args.file
                    for q in (glob.glob(pat) or [pat])})
    routes = set(args.routes) if args.routes else None

    sched = {}
    if args.gtfs:
        print("Loading static schedule ...")
        sched = load_schedule(args.gtfs, routes)
        print(f"  {len(sched):,} scheduled stop-times")

    by_vehicle = collections.defaultdict(collections.Counter)
    by_trip_sr = collections.defaultdict(collections.Counter)
    by_stop_sr = collections.defaultdict(collections.Counter)
    devs = collections.defaultdict(list)
    seqs = collections.defaultdict(list)
    n_updates = 0

    for path in paths:
        feed = rt.FeedMessage()
        with open(path, "rb") as fh:
            feed.ParseFromString(fh.read())
        snap_ts = feed.header.timestamp

        for ent in feed.entity:
            if not ent.HasField("trip_update"):
                continue
            tu = ent.trip_update
            route = tu.trip.route_id or ""
            if routes and route not in routes:
                continue

            has_vehicle = tu.HasField("vehicle") and bool(tu.vehicle.id)
            trip_sr = SR_TRIP.get(tu.trip.schedule_relationship, "?")

            for stu in tu.stop_time_update:
                ev = stu.arrival if stu.HasField("arrival") else (
                    stu.departure if stu.HasField("departure") else None)
                if ev is None:
                    continue
                n_updates += 1
                unc = ev.uncertainty if ev.HasField("uncertainty") else None
                b = bucket(unc)

                by_vehicle[b]["vehicle" if has_vehicle else "no vehicle"] += 1
                by_trip_sr[b][trip_sr] += 1
                by_stop_sr[b][SR_STOP.get(stu.schedule_relationship, "?")] += 1
                if stu.HasField("stop_sequence"):
                    seqs[b].append(stu.stop_sequence)

                if sched and stu.HasField("stop_sequence") and ev.time:
                    key = (tu.trip.trip_id, stu.stop_sequence)
                    if key in sched:
                        sd = tu.trip.start_date or ""
                        if sd:
                            d = to_service_seconds(ev.time, sd) - sched[key]
                        else:
                            continue
                        if abs(d) < 4 * 3600:
                            devs[b].append(d)

    print(f"\n{len(paths)} snapshot(s), {n_updates:,} stop-time updates\n")
    print("=" * 72)
    print("SIGNAL 1 - is a vehicle assigned to the trip?")
    print("=" * 72)
    print("  MBTA defines uncertainty==300 as 'vehicle not yet assigned'.")
    table("counts by uncertainty bucket", by_vehicle, ["vehicle", "no vehicle"])

    print("\n" + "=" * 72)
    print("SIGNAL 2 - schedule relationship")
    print("=" * 72)
    table("trip-level", by_trip_sr, sorted({k for c in by_trip_sr.values() for k in c}))
    table("stop-level", by_stop_sr, sorted({k for c in by_stop_sr.values() for k in c}))

    print("\n" + "=" * 72)
    print("SIGNAL 3 - stop_sequence coverage")
    print("=" * 72)
    print("  If a bucket only ever holds seq=1, those are trips that have not")
    print("  begun. Spread across the whole trip means live predictions.")
    print(f"\n  {'bucket':<10}{'n':>9}{'min':>7}{'median':>9}{'max':>7}")
    print("  " + "-" * 42)
    for b in ORDER:
        if b in seqs and seqs[b]:
            s = seqs[b]
            print(f"  {b:<10}{len(s):>9,}{min(s):>7}{statistics.median(s):>9.0f}{max(s):>7}")

    verdict_ready = False
    if devs:
        print("\n" + "=" * 72)
        print("SIGNAL 4 - deviation from the timetable (seconds)")
        print("=" * 72)
        print("  Schedule-derived predictions sit at ~0 with almost no spread.")
        print("  Real-time predictions do not.")
        print(f"\n  {'bucket':<10}{'n':>8}{'median':>9}{'stdev':>9}{'|dev|>60s':>11}")
        print("  " + "-" * 47)
        for b in ORDER:
            if b in devs and len(devs[b]) > 1:
                v = devs[b]
                big = 100 * sum(1 for x in v if abs(x) > 60) / len(v)
                print(f"  {b:<10}{len(v):>8,}{statistics.median(v):>9.0f}"
                      f"{statistics.pstdev(v):>9.0f}{big:>10.1f}%")
        verdict_ready = "absent" in devs and len(devs["absent"]) > 1

    print("\n" + "=" * 72)
    print("READING THIS")
    print("=" * 72)
    absent_veh = by_vehicle.get("absent", {})
    s300_veh = by_vehicle.get("300", {})
    a_has = absent_veh.get("vehicle", 0)
    a_not = absent_veh.get("no vehicle", 0)
    t_has = s300_veh.get("vehicle", 0)
    t_not = s300_veh.get("no vehicle", 0)

    if a_has and a_has > a_not and t_not >= t_has:
        print("  Absent-uncertainty updates DO carry an assigned vehicle, while")
        print("  uncertainty==300 updates do not. That matches MBTA's own")
        print("  definition of 300, so on this feed an absent field means a")
        print("  normal real-time prediction and should be KEPT.")
        print("\n  Change the rule to: keep (uncertainty absent) OR (uncertainty")
        print("  < 300); exclude 300; keep 301 flagged; exclude > 301.")
    elif a_not and a_not >= a_has:
        print("  Absent-uncertainty updates largely have NO vehicle assigned.")
        print("  They are not live observations - keep excluding them, and use")
        print("  the proposal's fallback.")
    else:
        print("  The vehicle signal is not clean in this snapshot. Re-run at a")
        print("  weekday peak, and rely on signal 4 (deviation spread).")
    if not verdict_ready:
        print("\n  Re-run with --gtfs to add the deviation test, which is the")
        print("  strongest of the four.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
