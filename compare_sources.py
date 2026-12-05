#!/usr/bin/env python3
"""
FEED vs ARCHIVE - is the prediction-derived proxy trustworthy?
Capstone: Delay Propagation in Public Transit

The pipeline estimates observed arrival as the LAST PREDICTION issued
before the predicted time elapsed. That is a proxy. MassDOT publishes the
actual arrival and departure events, so the proxy can be checked against
what really happened.

WHY THIS IS NOT OPTIONAL
------------------------
The primary hypothesis is that deviation grows with stop_sequence. But a
prediction for stop 40 is issued further in advance than one for stop 5,
and prediction error grows with horizon. If proxy error ALSO grows with
stop_sequence, it produces the same signal as delay propagation and the
headline result would be measurement error wearing the hypothesis's
clothes.

This script measures exactly that: it regresses proxy error on
stop_sequence and reports the slope in the SAME units as the primary
model (seconds per stop). If that slope is a meaningful fraction of the
effect being claimed, the proxy cannot carry the claim alone.

Usage:
    python compare_sources.py --feed deviations_full.csv \\
                              --archive MBTA_Bus_Arrival_Departure_2026.csv

    # if the column names are not auto-detected:
    python compare_sources.py --feed d.csv --archive a.csv \\
        --cols date=service_date,trip=trip_id,stop=stop_id,actual=actual_time
"""
import argparse
import collections
import csv
import datetime as dt
import statistics
import sys

# Candidate names, most specific first. The archive's exact header is not
# documented publicly, so match rather than assume.
CANDIDATES = {
    "date":  ["service_date", "svc_date", "date", "operating_date"],
    "trip":  ["trip_id", "half_trip_id", "trip"],
    "stop":  ["stop_id", "gtfs_stop_id", "stop"],
    "actual": ["actual", "actual_time", "event_time", "arrival_time",
               "actual_arrival", "time"],
    "point": ["point_type", "record_type", "event_type", "type"],
    "sched": ["scheduled", "scheduled_time", "scheduled_arrival"],
}


def detect(header, override):
    cols = {}
    lower = {h.lower().strip(): h for h in header}
    for key, names in CANDIDATES.items():
        if key in override:
            cols[key] = override[key]
            continue
        for n in names:
            if n in lower:
                cols[key] = lower[n]
                break
    return cols


def parse_clock(v):
    """Archive times may be HH:MM:SS, an ISO stamp, or seconds past midnight."""
    v = (v or "").strip()
    if not v:
        return None
    if v.isdigit():
        return int(v)
    if "T" in v or " " in v:
        v = v.replace("T", " ").split(" ")[-1]
    parts = v.split(":")
    try:
        if len(parts) == 3:
            h, m, s = (int(float(x)) for x in parts)
            return h * 3600 + m * 60 + s
        if len(parts) == 2:
            h, m = (int(float(x)) for x in parts)
            return h * 3600 + m * 60
    except ValueError:
        return None
    return None


def ols(xs, ys):
    """Slope and intercept, plain least squares - no dependency needed."""
    n = len(xs)
    mx, my = sum(xs) / n, sum(ys) / n
    sxx = sum((x - mx) ** 2 for x in xs)
    if sxx == 0:
        return 0.0, my
    sxy = sum((x - mx) * (y - my) for x, y in zip(xs, ys))
    b = sxy / sxx
    return b, my - b * mx


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--feed", required=True, help="deviations csv from the pipeline")
    ap.add_argument("--archive", required=True, help="MassDOT bus events csv")
    ap.add_argument("--cols", default="", help="key=column overrides, comma separated")
    ap.add_argument("--arrival-point", default="ARR",
                    help="value of the point_type column meaning 'arrival'")
    args = ap.parse_args()

    override = dict(kv.split("=", 1) for kv in args.cols.split(",") if "=" in kv)

    with open(args.archive, newline="") as fh:
        rdr = csv.DictReader(fh)
        header = rdr.fieldnames or []
        cols = detect(header, override)
        missing = [k for k in ("date", "trip", "stop", "actual") if k not in cols]
        if missing:
            print("Could not identify these columns:", ", ".join(missing))
            print("\nThe archive's header is:")
            for h in header:
                print("   ", h)
            print("\nRe-run with --cols, e.g.")
            print("   --cols date=service_date,trip=trip_id,stop=stop_id,actual=actual")
            return 2
        print("Archive columns in use:")
        for k, v in cols.items():
            print(f"  {k:<7} -> {v}")

        actual = {}
        n_rows = n_skip = 0
        for row in rdr:
            n_rows += 1
            if "point" in cols and args.arrival_point:
                pt = (row.get(cols["point"]) or "").strip().upper()
                if pt and not pt.startswith(args.arrival_point.upper()):
                    continue
            secs = parse_clock(row.get(cols["actual"]))
            if secs is None:
                n_skip += 1
                continue
            date = (row.get(cols["date"]) or "").replace("-", "")[:8]
            actual[(date, row.get(cols["trip"]), row.get(cols["stop"]))] = secs

    print(f"\narchive: {n_rows:,} rows -> {len(actual):,} arrival events"
          f"  ({n_skip:,} unparseable times)")

    matched, only_feed = [], 0
    with open(args.feed, newline="") as fh:
        for row in csv.DictReader(fh):
            key = (row["service_date"], row["trip_id"], row["stop_id"])
            a = actual.get(key)
            if a is None:
                only_feed += 1
                continue
            try:
                proxy = int(row["observed_arrival_s"])
                seq = int(row["stop_sequence"])
            except (ValueError, KeyError):
                continue
            err = proxy - a          # + means the proxy ran late
            if abs(err) < 3600:
                matched.append((seq, err))

    only_archive = len(actual) - len(matched)
    print(f"feed rows matched to an event : {len(matched):,}")
    print(f"feed rows with no event       : {only_feed:,}")
    print(f"events the feed never covered : {max(only_archive,0):,}")

    if len(matched) < 30:
        print("\nToo few matched rows to say anything. Check that the dates and")
        print("routes overlap, and that trip_id means the same thing in both.")
        return 1

    errs = [e for _, e in matched]
    errs_sorted = sorted(errs)
    n = len(errs)
    p = lambda q: errs_sorted[int(q * (n - 1))]

    print("\n" + "=" * 66)
    print("PROXY ERROR  (proxy arrival minus actual, seconds)")
    print("=" * 66)
    print(f"  median          {statistics.median(errs):>9.1f}")
    print(f"  mean            {statistics.fmean(errs):>9.1f}")
    print(f"  stdev           {statistics.pstdev(errs):>9.1f}")
    print(f"  5th / 95th pct  {p(0.05):>9.1f} / {p(0.95):.1f}")
    within = lambda t: 100 * sum(1 for e in errs if abs(e) <= t) / n
    for t in (15, 30, 60, 120):
        print(f"  within {t:>3}s      {within(t):>8.1f}%")

    # quantization: if predictions are published rounded, the proxy inherits it
    rem = collections.Counter(abs(e) % 60 for e in errs)
    top = rem.most_common(3)
    print(f"\n  most common (|error| mod 60): {top}")
    if top and top[0][1] > 0.25 * n:
        print("  -> predictions look rounded; the proxy carries that "
              "quantization")

    print("\n" + "=" * 66)
    print("DOES PROXY ERROR GROW ALONG THE ROUTE?")
    print("=" * 66)
    seqs = [s for s, _ in matched]
    slope, intercept = ols(seqs, errs)
    print(f"  proxy error = {intercept:.1f} + {slope:.3f} x stop_sequence")
    print(f"\n  {'stop_sequence':<16}{'n':>8}{'median error':>15}")
    print("  " + "-" * 39)
    buckets = collections.defaultdict(list)
    for s, e in matched:
        buckets[min(s // 10 * 10, 60)].append(e)
    for b in sorted(buckets):
        v = buckets[b]
        if len(v) >= 10:
            print(f"  {b:>3}-{b+9:<12}{len(v):>8,}{statistics.median(v):>15.1f}")

    print("\n" + "=" * 66)
    print("READING THIS")
    print("=" * 66)
    MDE = 2.0     # the pre-registered minimum detectable effect, s/stop
    ratio = abs(slope) / MDE
    if ratio < 0.10:
        print(f"  The proxy's error slope is {slope:+.3f} s/stop, under 10% of the")
        print(f"  {MDE} s/stop effect you committed to detecting. The proxy is not")
        print("  manufacturing the result; report the slope as a validation check.")
    elif ratio < 0.50:
        print(f"  The proxy drifts {slope:+.3f} s/stop along the route - "
              f"{100*ratio:.0f}% of your")
        print(f"  {MDE} s/stop threshold. Not fatal, but it MUST be reported, and the")
        print("  headline estimate should be corrected for it or bounded by it.")
    else:
        print(f"  WARNING: the proxy drifts {slope:+.3f} s/stop, "
              f"{100*ratio:.0f}% of the effect")
        print("  you are trying to measure. A positive finding from feed data alone")
        print("  could not be distinguished from measurement error. Use the archive")
        print("  as the primary source and the feed as the comparison.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
