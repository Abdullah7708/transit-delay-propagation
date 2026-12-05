#!/usr/bin/env python3
"""
MATCHER HAND-CHECK (milestone 12)
Capstone: Delay Propagation in Public Transit

Samples rows from an exported dataset and re-derives each one from the
SQLite store and the static zips WITHOUT the pipeline's code: no
export_dataset.py, build_dataset.py or agency_time.py. For each row it
walks the stored prediction trajectory in plain Python, converts the
epoch with zoneinfo directly, and reads stop_times.txt from the timetable
in force on the date. It prints the last few predictions so the choice
can be checked by eye. Half the sample comes from each route.

    python handcheck.py --db feed.db --data week1.csv --gtfs backups/static/

Exit code is the number of rows that disagree.
"""
import argparse
import csv
import datetime as dt
import io
import pathlib
import random
import sqlite3
import sys
import zipfile
from zoneinfo import ZoneInfo

AGENCY = ZoneInfo("America/New_York")


def service_seconds(epoch, service_date):
    d = dt.datetime.strptime(service_date, "%Y%m%d")
    # GTFS service midnight = noon agency time minus 12 h (right across DST)
    base = d.replace(hour=12, tzinfo=AGENCY).timestamp() - 12 * 3600
    return int(epoch - base)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--db", required=True)
    ap.add_argument("--data", required=True, help="exported dataset CSV")
    ap.add_argument("--gtfs", required=True, help="directory of MBTA_GTFS_<date>.zip")
    ap.add_argument("--n", type=int, default=20)
    ap.add_argument("--seed", type=int, default=20261024)
    args = ap.parse_args()

    rows = list(csv.DictReader(open(args.data, newline="")))
    rng = random.Random(args.seed)
    routes = sorted({r["route_id"] for r in rows})
    sample = []
    for i, route in enumerate(routes):
        pool = [r for r in rows if r["route_id"] == route]
        share = args.n // len(routes) + (i < args.n % len(routes))
        sample += rng.sample(pool, share)

    versions = sorted(pathlib.Path(args.gtfs).glob("MBTA_GTFS_*.zip"))

    def version_for(date):
        ok = [v for v in versions if v.stem.split("_")[-1] <= date]
        return ok[-1] if ok else versions[0]

    need = {}
    for r in sample:
        need.setdefault(version_for(r["service_date"]), set()).add(r["trip_id"])
    sched = {}
    for v, trips in need.items():
        with zipfile.ZipFile(v) as z, z.open("stop_times.txt") as fh:
            for st in csv.DictReader(io.TextIOWrapper(fh, "utf-8-sig")):
                if st["trip_id"] in trips:
                    h, m, s = map(int, st["arrival_time"].split(":"))
                    sched[(v.name, st["trip_id"], int(st["stop_sequence"]))] = \
                        (st["stop_id"], h * 3600 + m * 60 + s)

    conn = sqlite3.connect(f"file:{args.db}?mode=ro", uri=True)
    clock = lambda e: dt.datetime.fromtimestamp(e, AGENCY).strftime("%H:%M:%S")
    fails = 0
    for i, r in enumerate(sample, 1):
        seq = int(r["stop_sequence"])
        traj = conn.execute(
            "SELECT snapshot_ts, predicted_ts, uncertainty, stop_id FROM prediction "
            "WHERE service_date = ? AND trip_id = ? AND stop_sequence = ? "
            "ORDER BY snapshot_ts", (r["service_date"], r["trip_id"], seq)).fetchall()
        chosen = None
        for row in traj:
            snap, pred, unc, _ = row
            if snap <= pred and (unc is None or unc < 300):
                chosen = row
        v = version_for(r["service_date"])
        s_stop, s_arr = sched[(v.name, r["trip_id"], seq)]
        obs = service_seconds(chosen[1], r["service_date"])
        checks = {
            "observed": obs == int(r["observed_arrival_s"]),
            "scheduled": s_arr == int(r["scheduled_arrival_s"]),
            "deviation": obs - s_arr == int(r["deviation_s"]),
            "stop_id": s_stop == r["stop_id"] == (chosen[3] or s_stop),
        }
        bad = [k for k, ok in checks.items() if not ok]
        fails += bool(bad)
        print(f"\n#{i:02d} {'FAIL ' + str(bad) if bad else 'PASS'}  {r['service_date']} "
              f"route {r['route_id']} trip {r['trip_id']} seq {seq} stop {r['stop_id']}  [{v.name}]")
        print(f"     {len(traj)} stored predictions; scheduled {s_arr}s, observed {obs}s, "
              f"deviation {obs - s_arr:+d}s (csv {r['deviation_s']})")
        for t in traj[-4:]:
            mark = ("<- chosen" if t == chosen else
                    "   issued after it elapsed, ignored" if t[0] > chosen[0] else "")
            print(f"       snap {clock(t[0])}  predicts {clock(t[1])}  unc {t[2]}  {mark}")
    print(f"\n{len(sample) - fails}/{len(sample)} rows agree")
    return fails


if __name__ == "__main__":
    sys.exit(main())
