#!/usr/bin/env python3
"""
Test harness for pick_routes.py.

Builds a synthetic static GTFS and TripUpdates snapshot containing routes
with KNOWN properties, then checks that the selector makes the right call.

  A  6 min median headway, wide spread, 92% usable  -> expect: high-freq pick
  B  10 min constant headway (FLAT),    96% usable  -> expect: rejected,
                                                       no headway variation
  C  30 min median headway, wide spread, 81% usable -> expect: low-freq pick
  D  8 min headway, wide spread, 88% usable, but
     only ~80 observations                          -> expect: dropped on volume
  E  7 min headway, wide spread, 18% usable         -> expect: dropped on share

The point of the volume and share cases is that a route can look attractive
on one axis and still be unusable. If the selector ever recommends B, D or E
the gate logic has broken.
"""
import io
import random
import subprocess
import sys
import zipfile

from google.transit import gtfs_realtime_pb2

random.seed(11)

# route -> (headway pattern in minutes, usable fraction, n trips in feed)
SPEC = {
    "A": ([3, 4, 5, 6, 7, 9, 12, 15], 0.92, 40),
    "B": ([10], 0.96, 40),
    "C": ([15, 20, 25, 30, 35, 45, 55], 0.81, 40),
    "D": ([4, 6, 8, 10, 13, 16], 0.88, 3),
    "E": ([4, 5, 7, 9, 11, 14], 0.18, 40),
}
STOPS_PER_TRIP = 25


def build_static(path):
    trips, stop_times = [], []
    for route, (pattern, _, _) in SPEC.items():
        t = 6 * 3600
        for i in range(60):
            tid = f"{route}_t{i}"
            trips.append((route, "0", "WEEKDAY", tid))
            for s in range(1, STOPS_PER_TRIP + 1):
                secs = t + s * 120
                stop_times.append(
                    (tid, s, f"{route}_s{s}",
                     f"{secs//3600:02d}:{(secs//60)%60:02d}:{secs%60:02d}"))
            t += pattern[i % len(pattern)] * 60

    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as z:
        buf = io.StringIO()
        buf.write("route_id,direction_id,service_id,trip_id\n")
        for r in trips:
            buf.write(",".join(map(str, r)) + "\n")
        z.writestr("trips.txt", buf.getvalue())

        buf = io.StringIO()
        buf.write("trip_id,stop_sequence,stop_id,arrival_time,departure_time\n")
        for tid, seq, sid, hhmmss in stop_times:
            buf.write(f"{tid},{seq},{sid},{hhmmss},{hhmmss}\n")
        z.writestr("stop_times.txt", buf.getvalue())
    return len(trips)


def build_snapshot(path):
    feed = gtfs_realtime_pb2.FeedMessage()
    feed.header.gtfs_realtime_version = "2.0"
    feed.header.timestamp = 1790000000
    n = 0
    for route, (_, usable_frac, n_trips) in SPEC.items():
        for i in range(n_trips):
            ent = feed.entity.add()
            ent.id = f"{route}_{i}"
            tu = ent.trip_update
            tu.trip.trip_id = f"{route}_t{i}"
            tu.trip.route_id = route
            for s in range(1, STOPS_PER_TRIP + 1):
                stu = tu.stop_time_update.add()
                stu.stop_sequence = s
                stu.stop_id = f"{route}_s{s}"
                stu.arrival.time = 1790000000 + s * 120
                # uncertainty < 300 is a genuine realtime prediction;
                # 300 is the schedule-derived fallback that must be excluded
                stu.arrival.uncertainty = (
                    60 if random.random() < usable_frac else 300)
                n += 1
    with open(path, "wb") as fh:
        fh.write(feed.SerializeToString())
    return n


def main():
    static = "/tmp/pr_static.zip"
    snap = "/tmp/pr_snapshot.pb"
    n_trips = build_static(static)
    n_updates = build_snapshot(snap)
    print(f"fixture: {n_trips} scheduled trips, {n_updates:,} stop-time updates\n")

    res = subprocess.run(
        [sys.executable, "pick_routes.py", "--pb", snap, "--gtfs", static],
        capture_output=True, text=True)
    print(res.stdout)
    if res.stderr.strip():
        print("STDERR:", res.stderr.strip())

    out = res.stdout
    rec = out.split("RECOMMENDED PAIR", 1)[-1] if "RECOMMENDED PAIR" in out else ""
    hi_line = next((l for l in rec.splitlines() if "High frequency" in l), "")
    lo_line = next((l for l in rec.splitlines()
                    if "Lower frequency" in l or "Second route" in l), "")

    checks = [
        ("exit code 0", res.returncode == 0),
        ("A chosen as high-frequency", " A " in hi_line or hi_line.strip().endswith("A")
         or ": A " in hi_line),
        ("C chosen as second route", ": C " in lo_line),
        ("contrast reported", "contrast" in rec.lower()),
        ("B (FLAT) not recommended", ": B " not in hi_line and ": B " not in lo_line),
        ("D (low volume) not in table", "\n  D " not in out),
        ("E (low share) not recommended", ": E " not in hi_line and ": E " not in lo_line),
    ]
    print("-" * 60)
    ok = True
    for label, passed in checks:
        print(f"  [{'PASS' if passed else 'FAIL'}] {label}")
        ok &= passed
    print("-" * 60)
    print("ALL CHECKS PASSED" if ok else "SOME CHECKS FAILED")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
