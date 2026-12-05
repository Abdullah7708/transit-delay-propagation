#!/usr/bin/env python3
"""
ARCHIVE PROFILE - route viability from recorded events, at any hour
Capstone: Delay Propagation in Public Transit

The real-time feed can only be sampled while buses are running, so route
selection stalls outside the agency's service window. The MassDOT bus
arrival/departure archive has no such constraint: it is recorded history,
and it answers a question the feed cannot.

    verify_feed.py   -> what share of PREDICTIONS are usable right now
    archive_profile  -> how much RECORDED EVENT data each route actually has

Both matter, and they are not substitutes. A route can have a healthy live
feed and patchy recorded coverage, or the reverse. The archive publisher
states plainly that "data is not guaranteed to be complete for any stop or
date", so coverage has to be measured rather than assumed.

What it reports per route:
  events          how many arrival events exist
  days            how many distinct service dates carry any event
  events/day      median, and the spread across days
  stops           distinct stops seen
  max_seq         longest observed stop position, which bounds the primary
                  hypothesis - a route needs enough positions for a slope
                  along stop_sequence to be measurable at all
  gap days        service dates in the range with NO events (instrumentation
                  outages, which belong in the limitations section)

Usage:
    python archive_profile.py --archive MBTA_Bus_Arrival_Departure_2026.csv
    python archive_profile.py --archive a.csv --routes 111 32 116 742
    python archive_profile.py --archive a.csv --cols route=route_id,date=service_date
"""
import argparse
import collections
import csv
import datetime as dt
import statistics
import sys

CANDIDATES = {
    "date":  ["service_date", "svc_date", "date", "operating_date"],
    "route": ["route_id", "route", "gtfs_route_id"],
    "trip":  ["trip_id", "half_trip_id", "trip"],
    "stop":  ["stop_id", "gtfs_stop_id", "stop"],
    "seq":   ["stop_sequence", "sequence", "stop_order", "point_order"],
    "actual": ["actual", "actual_time", "event_time", "arrival_time", "time"],
    "point": ["point_type", "record_type", "event_type", "type"],
}


def detect(header, override):
    cols, lower = {}, {h.lower().strip(): h for h in header}
    for key, names in CANDIDATES.items():
        if key in override:
            cols[key] = override[key]
            continue
        for n in names:
            if n in lower:
                cols[key] = lower[n]
                break
    return cols


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--archive", required=True)
    ap.add_argument("--routes", nargs="*", default=None)
    ap.add_argument("--cols", default="")
    ap.add_argument("--arrival-point", default="ARR")
    ap.add_argument("--max-rows", type=int, default=0,
                    help="stop after N rows (these files are large; 0 = all)")
    args = ap.parse_args()

    override = dict(kv.split("=", 1) for kv in args.cols.split(",") if "=" in kv)
    want = set(args.routes) if args.routes else None

    ev = collections.Counter()
    days = collections.defaultdict(set)
    stops = collections.defaultdict(set)
    maxseq = collections.defaultdict(int)
    per_day = collections.defaultdict(collections.Counter)
    all_dates = set()
    n_rows = 0

    with open(args.archive, newline="") as fh:
        rdr = csv.DictReader(fh)
        cols = detect(rdr.fieldnames or [], override)
        need = [k for k in ("date", "route") if k not in cols]
        if need:
            print("Could not identify:", ", ".join(need))
            print("\nHeader:")
            for h in (rdr.fieldnames or []):
                print("   ", h)
            print("\nRe-run with --cols route=<col>,date=<col>")
            return 2
        print("Columns in use:")
        for k, v in sorted(cols.items()):
            print(f"  {k:<7} -> {v}")
        has_seq = "seq" in cols

        for row in rdr:
            n_rows += 1
            if args.max_rows and n_rows > args.max_rows:
                break
            if "point" in cols and args.arrival_point:
                pt = (row.get(cols["point"]) or "").strip().upper()
                if pt and not pt.startswith(args.arrival_point.upper()):
                    continue
            rid = (row.get(cols["route"]) or "").strip()
            if want and rid not in want:
                continue
            d = (row.get(cols["date"]) or "").replace("-", "")[:8]
            if not d:
                continue
            all_dates.add(d)
            ev[rid] += 1
            days[rid].add(d)
            per_day[rid][d] += 1
            if "stop" in cols:
                stops[rid].add(row.get(cols["stop"]))
            if has_seq:
                try:
                    maxseq[rid] = max(maxseq[rid], int(float(row[cols["seq"]])))
                except (ValueError, TypeError):
                    pass

    if not ev:
        print("\nNo rows matched. Check --routes against the archive's own "
              "route_id spelling.")
        return 1

    span = sorted(all_dates)
    print(f"\n{n_rows:,} rows read; service dates {span[0]} to {span[-1]} "
          f"({len(span)} distinct)\n")

    hdr = f"  {'route':<8}{'events':>11}{'days':>7}{'ev/day':>9}{'min-max/day':>16}"
    if "stop" in cols:
        hdr += f"{'stops':>8}"
    if has_seq:
        hdr += f"{'max_seq':>9}"
    hdr += f"{'gap days':>10}"
    print(hdr)
    print("  " + "-" * (len(hdr) - 2))

    ranked = sorted(ev.items(), key=lambda kv: -kv[1])
    for rid, n in ranked[:30]:
        counts = sorted(per_day[rid].values())
        med = statistics.median(counts)
        lo, hi = counts[0], counts[-1]
        gaps = len(span) - len(days[rid])
        line = (f"  {rid:<8}{n:>11,}{len(days[rid]):>7}{med:>9,.0f}"
                f"{f'{lo:,}-{hi:,}':>16}")
        if "stop" in cols:
            line += f"{len(stops[rid]):>8}"
        if has_seq:
            line += f"{maxseq[rid]:>9}"
        line += f"{gaps:>10}"
        print(line)

    print("\n" + "=" * 68)
    print("READING THIS")
    print("=" * 68)
    print("  events/day spread shows instrumentation stability. A route whose")
    print("  daily count swings by an order of magnitude has coverage gaps")
    print("  that belong in the limitations section, not a surprise in Nov.")
    if has_seq:
        print("\n  max_seq bounds the primary hypothesis. Fewer than ~15 stop")
        print("  positions leaves little room for a slope along stop_sequence")
        print("  to separate from noise.")
    else:
        print("\n  No stop_sequence column found. The primary hypothesis needs")
        print("  stop ORDER, so you would join to the static GTFS on")
        print("  (trip_id, stop_id) and take stop_sequence from there.")
    print("\n  gap days are service dates with no events at all for that route.")
    print("  Report the count; it bounds what the findings describe.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
