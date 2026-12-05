#!/usr/bin/env python3
"""
Build the files the online explorer (explore.html) loads.

    python make_explorer_data.py --data data/deviations_full.csv.zip \
           --gtfs static/ --out data/explorer

The cleaned CSV is 39 MB (5.8 MB zipped); the explorer loads the same
rows as gzipped little-endian columns (rows.bin.gz, about a tenth of the
CSV) plus meta.json: the column layout, the date / route / trip / stop
dictionaries, stop names and locations, and one route shape per
direction, all taken from the static timetables.

Nothing is dropped or rounded. Fields the explorer derives instead of
storing (observed arrival = scheduled + deviation, day type, time-of-day
block) are checked against the CSV here, and the build stops if any row
differs. test_explorer_data.py rebuilds the CSV from the output and
compares it byte for byte.
"""
import argparse
import collections
import csv
import datetime as dt
import gzip
import io
import json
import pathlib
import sys
import zipfile

import numpy as np

HEADER = ("service_date,route_id,trip_id,stop_sequence,stop_id,"
          "scheduled_arrival_s,observed_arrival_s,deviation_s,uncertainty,"
          "n_stops_in_trip,headway_s,day_type,tod_block")
TOD = ["night", "am_peak", "midday", "pm_peak", "evening"]
HEADWAY_NULL = 65535


def tod_block(sched_s):
    h = (sched_s // 3600) % 24
    return ("night" if h < 6 else "am_peak" if h < 9 else
            "midday" if h < 15 else "pm_peak" if h < 19 else "evening")


def day_type(date):
    d = dt.date(int(date[:4]), int(date[4:6]), int(date[6:]))
    return "weekend" if d.weekday() >= 5 else "weekday"


def read_table(zf, name):
    with zf.open(name) as f:
        yield from csv.DictReader(io.TextIOWrapper(f, encoding="utf-8-sig"))


def simplify(points, tol):
    """Ramer-Douglas-Peucker on (lat, lon) pairs; tol in degrees."""
    if len(points) < 3:
        return points
    keep = [False] * len(points)
    keep[0] = keep[-1] = True
    stack = [(0, len(points) - 1)]
    while stack:
        a, b = stack.pop()
        (y1, x1), (y2, x2) = points[a], points[b]
        dx, dy = x2 - x1, y2 - y1
        norm = (dx * dx + dy * dy) ** 0.5 or 1e-12
        far, idx = -1.0, None
        for i in range(a + 1, b):
            y0, x0 = points[i]
            d = abs(dy * x0 - dx * y0 + x2 * y1 - y2 * x1) / norm
            if d > far:
                far, idx = d, i
        if idx is not None and far > tol:
            keep[idx] = True
            stack += [(a, idx), (idx, b)]
    return [p for p, k in zip(points, keep) if k]


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--data", default="data/deviations_full.csv.zip")
    ap.add_argument("--gtfs", required=True,
                    help="directory of the static timetable zips")
    ap.add_argument("--out", default="data/explorer")
    args = ap.parse_args()

    # ---- rows -----------------------------------------------------------
    # The repository ships the CSV zipped (data/deviations_full.csv.zip);
    # either form is accepted.
    if args.data.endswith(".zip"):
        with zipfile.ZipFile(args.data) as z:
            source, = [m for m in z.namelist() if m.endswith(".csv")]
            text = z.read(source).decode()
    else:
        source = pathlib.Path(args.data).name
        text = pathlib.Path(args.data).read_bytes().decode()
    with io.StringIO(text, newline="") as f:
        head = f.readline().rstrip("\r\n")
        if head != HEADER:
            sys.exit(f"unexpected header: {head}")
        rows = list(csv.reader(f))
    n = len(rows)

    dates, routes, trips, stops = {}, {}, {}, {}

    def code(d, k):
        return d.setdefault(k, len(d))

    col = {
        "date": np.empty(n, "<u1"), "route": np.empty(n, "<u1"),
        "trip": np.empty(n, "<u2"), "seq": np.empty(n, "<u1"),
        "stop": np.empty(n, "<u2"), "sched": np.empty(n, "<i4"),
        "dev": np.empty(n, "<i2"), "headway": np.empty(n, "<u2"),
        "nstops": np.empty(n, "<u1"),
    }
    runs = set()
    for i, r in enumerate(rows):
        (date, route, trip, seq, stop, sched, obs, dev, unc, nst, hw,
         dtype, tod) = r
        sched, obs, dev = int(sched), int(obs), int(dev)
        problems = []
        if obs != sched + dev:
            problems.append("observed != scheduled + deviation")
        if unc != "":
            problems.append("uncertainty not empty")
        if dtype != day_type(date):
            problems.append("day_type")
        if tod != tod_block(sched):
            problems.append("tod_block")
        if not -32768 <= dev <= 32767 or sched < 0:
            problems.append("value out of range")
        if hw != "" and not (hw.isdigit() and int(hw) < HEADWAY_NULL):
            problems.append("headway_s not a small integer")
        if problems:
            sys.exit(f"row {i + 2}: {', '.join(problems)}: {r}")
        col["date"][i] = code(dates, date)
        col["route"][i] = code(routes, route)
        col["trip"][i] = code(trips, trip)
        col["seq"][i] = int(seq)
        col["stop"][i] = code(stops, stop)
        col["sched"][i] = sched
        col["dev"][i] = dev
        col["headway"][i] = HEADWAY_NULL if hw == "" else int(hw)
        col["nstops"][i] = int(nst)
        runs.add((date, trip))
    if max(len(dates), len(routes)) > 255 or max(len(trips), len(stops)) > 65535:
        sys.exit("too many distinct values for the column types")
    for name in ("seq", "nstops"):
        if max(int(r[3 if name == "seq" else 9]) for r in rows) > 255:
            sys.exit(f"{name} exceeds 255")

    # ---- timetables: trips, stops, shapes -----------------------------------
    zips = sorted(pathlib.Path(args.gtfs).glob("*.zip"))
    if not zips:
        sys.exit(f"no timetable zips in {args.gtfs}")
    trip_info, stop_info, shape_src = {}, {}, {}
    for z in zips:                       # oldest first; later versions win
        with zipfile.ZipFile(z) as zf:
            for t in read_table(zf, "trips.txt"):
                if t["trip_id"] in trips:
                    trip_info[t["trip_id"]] = (
                        t["route_id"], int(t["direction_id"]),
                        t["trip_headsign"], t["shape_id"])
            for s in read_table(zf, "stops.txt"):
                if s["stop_id"] in stops:
                    stop_info[s["stop_id"]] = (
                        s["stop_name"], round(float(s["stop_lat"]), 6),
                        round(float(s["stop_lon"]), 6))
            shape_src[z] = None
    missing_t = [t for t in trips if t not in trip_info]
    missing_s = [s for s in stops if s not in stop_info]
    if missing_t or missing_s:
        sys.exit(f"not in any timetable: {len(missing_t)} trips, "
                 f"{len(missing_s)} stops")

    # most common headsign and shape for each route and direction, by run
    heads = collections.defaultdict(collections.Counter)
    shapes = collections.defaultdict(collections.Counter)
    for date, trip in runs:
        route, d, headsign, shape = trip_info[trip]
        heads[(route, d)][headsign] += 1
        shapes[(route, d)][shape] += 1
    want = {s.most_common(1)[0][0]: k for k, s in shapes.items()}
    shape_pts = {}
    for z in reversed(zips):             # newest first
        if len(shape_pts) == len(want):
            break
        with zipfile.ZipFile(z) as zf:
            pts = collections.defaultdict(list)
            for p in read_table(zf, "shapes.txt"):
                if p["shape_id"] in want and p["shape_id"] not in shape_pts:
                    pts[p["shape_id"]].append(
                        (int(p["shape_pt_sequence"]),
                         float(p["shape_pt_lat"]), float(p["shape_pt_lon"])))
            for sid, p in pts.items():
                p.sort()
                shape_pts[sid] = simplify([(a, b) for _, a, b in p], 0.00004)

    directions = []
    for (route, d), c in sorted(heads.items()):
        sid = shapes[(route, d)].most_common(1)[0][0]
        directions.append({
            "route": route, "direction_id": d,
            "headsign": c.most_common(1)[0][0],
            "runs": sum(c.values()),
            "shape": [[round(a, 5), round(b, 5)]
                      for a, b in shape_pts.get(sid, [])],
        })

    # ---- write ------------------------------------------------------------
    out = pathlib.Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    layout, blob, offset = [], bytearray(), 0
    for name, arr in col.items():
        raw = arr.tobytes()
        layout.append({"name": name, "type": arr.dtype.str[1:],
                       "offset": offset})
        blob += raw
        offset += len(raw)
        pad = (-offset) % 4
        blob += b"\0" * pad
        offset += pad
    with gzip.GzipFile(out / "rows.bin.gz", "wb", compresslevel=9,
                       mtime=0) as g:
        g.write(bytes(blob))

    meta = {
        "rows": n,
        "source": source,
        "header": HEADER,
        "headway_null": HEADWAY_NULL,
        "tod_blocks": TOD,
        "early_s": -60, "late_s": 300,
        "columns": layout,
        "dates": [{"date": d, "day_type": day_type(d)} for d in dates],
        "routes": list(routes),
        "trips": [{"id": t, "direction_id": trip_info[t][1]} for t in trips],
        "stops": [{"id": s, "name": stop_info[s][0], "lat": stop_info[s][1],
                   "lon": stop_info[s][2]} for s in stops],
        "directions": directions,
    }
    (out / "meta.json").write_text(
        json.dumps(meta, separators=(",", ":"), ensure_ascii=False) + "\n")

    size = (out / "rows.bin.gz").stat().st_size
    print(f"{n:,} rows, {len(runs):,} runs, {len(trips):,} trips, "
          f"{len(stops)} stops, {len(dates)} dates")
    for d in directions:
        print(f"  route {d['route']} direction {d['direction_id']} "
              f"toward {d['headsign']}: {d['runs']:,} runs, "
              f"shape {len(d['shape'])} points")
    print(f"rows.bin.gz {size / 1e6:.2f} MB, meta.json "
          f"{(out / 'meta.json').stat().st_size / 1e3:.0f} KB")


if __name__ == "__main__":
    main()
