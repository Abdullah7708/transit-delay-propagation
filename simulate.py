#!/usr/bin/env python3
"""
TEST HARNESS - synthetic feed with a KNOWN delay-propagation effect.

Builds a fake static GTFS and a series of TripUpdates snapshots in which
deviation grows by a known number of seconds per stop position. Running
build_dataset.py over the output must recover that slope. If it does not,
the matching rule is wrong and there is no point pointing it at real data.

This is the pipeline's unit test, and it doubles as a power check: it
shows whether the planned sample size can detect the 2 s/stop threshold
set in the proposal.
"""
import argparse, csv, datetime as dt, io, pathlib, random, zipfile
from google.transit import gtfs_realtime_pb2

from agency_time import AGENCY_TZ, agency_now

SLOPE = 2.0      # TRUE effect: seconds of extra deviation per stop position
NOISE_SD = 45.0  # per-observation noise, seconds
N_STOPS = 30
HEADWAY_MIN = 10
TRIPS_PER_DAY = 40
DAYS = 5
ROUTE = "66"


def build_static(path):
    trips, stop_times = [], []
    for d in range(DAYS):
        for t in range(TRIPS_PER_DAY):
            tid = f"{ROUTE}_d{d}_t{t}"
            trips.append({"route_id": ROUTE, "service_id": "WEEK",
                          "trip_id": tid, "direction_id": "0"})
            start = 6 * 3600 + t * HEADWAY_MIN * 60
            for s in range(N_STOPS):
                secs = start + s * 120
                stop_times.append({
                    "trip_id": tid, "arrival_time": f"{secs//3600:02d}:{secs//60%60:02d}:{secs%60:02d}",
                    "departure_time": f"{secs//3600:02d}:{secs//60%60:02d}:{secs%60:02d}",
                    "stop_id": f"S{s:03d}", "stop_sequence": str(s + 1)})
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as z:
        for name, rows, cols in [
            ("trips.txt", trips, ["route_id", "service_id", "trip_id", "direction_id"]),
            ("stop_times.txt", stop_times,
             ["trip_id", "arrival_time", "departure_time", "stop_id", "stop_sequence"])]:
            buf = io.StringIO()
            w = csv.DictWriter(buf, fieldnames=cols)
            w.writeheader()
            w.writerows(rows)
            z.writestr(name, buf.getvalue())
    return len(stop_times)


def build_snapshots(outdir, seed=11):
    random.seed(seed)
    outdir = pathlib.Path(outdir)
    n_written = 0
    for d in range(DAYS):
        day = dt.datetime(2026, 10, 12, tzinfo=AGENCY_TZ) + dt.timedelta(days=d)
        service_date = day.strftime("%Y%m%d")
        ddir = outdir / service_date
        ddir.mkdir(parents=True, exist_ok=True)
        midnight = day.timestamp()

        # true arrival for every stop of every trip
        truth = {}
        for t in range(TRIPS_PER_DAY):
            tid = f"{ROUTE}_d{d}_t{t}"
            start = 6 * 3600 + t * HEADWAY_MIN * 60
            trip_offset = random.gauss(0, 30)   # trip-level random intercept
            for s in range(N_STOPS):
                sched = start + s * 120
                dev = SLOPE * (s + 1) + trip_offset + random.gauss(0, NOISE_SD)
                truth[(tid, s + 1)] = (sched, sched + dev)

        # snapshots every 30s across the service window
        window_start = 6 * 3600 - 300
        window_end = 6 * 3600 + TRIPS_PER_DAY * HEADWAY_MIN * 60 + N_STOPS * 120
        for snap_secs in range(window_start, window_end, 30):
            snap_ts = int(midnight + snap_secs)
            feed = gtfs_realtime_pb2.FeedMessage()
            feed.header.gtfs_realtime_version = "2.0"
            feed.header.timestamp = snap_ts
            any_entity = False

            for t in range(TRIPS_PER_DAY):
                tid = f"{ROUTE}_d{d}_t{t}"
                upcoming = [(s, truth[(tid, s)]) for s in range(1, N_STOPS + 1)
                            if truth[(tid, s)][1] + midnight > snap_ts]
                if not upcoming or len(upcoming) == N_STOPS and \
                        truth[(tid, 1)][0] + midnight - snap_ts > 1800:
                    continue
                ent = feed.entity.add()
                ent.id = f"{tid}-{snap_ts}"
                tu = ent.trip_update
                tu.trip.trip_id = tid
                tu.trip.route_id = ROUTE
                tu.trip.start_date = service_date
                any_entity = True
                for s, (sched, actual) in upcoming[:12]:
                    stu = tu.stop_time_update.add()
                    stu.stop_id = f"S{s-1:03d}"
                    stu.stop_sequence = s
                    # prediction error shrinks as the bus nears the stop
                    lead = (actual + midnight) - snap_ts
                    err = random.gauss(0, min(60.0, lead / 25.0))
                    stu.arrival.time = int(midnight + actual + err)
                    # 75% real-time, rest schedule-derived
                    stu.arrival.uncertainty = (
                        random.randint(0, 120) if random.random() < 0.75 else 300)
            if any_entity:
                stamp = agency_now(snap_ts).strftime("%Y%m%dT%H%M%S")
                (ddir / f"tu_{stamp}.pb").write_bytes(feed.SerializeToString())
                n_written += 1
    return n_written


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--outdir", default="sim")
    a = ap.parse_args()
    out = pathlib.Path(a.outdir)
    out.mkdir(exist_ok=True)
    n = build_static(out / "static.zip")
    print(f"static GTFS: {n:,} scheduled stop-times")
    m = build_snapshots(out / "raw")
    print(f"snapshots  : {m:,} files")
    print(f"TRUE SLOPE : {SLOPE} s per stop position")
