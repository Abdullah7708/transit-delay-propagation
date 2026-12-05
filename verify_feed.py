#!/usr/bin/env python3
"""
STEP 1 - FEED VERIFICATION GATE
Capstone: Delay Propagation in Public Transit

Answers one question: does this feed carry enough genuine real-time data
to support the study?

It fetches one TripUpdates snapshot, parses it, and reports how many
stop-time predictions are real observations versus schedule-derived
fallbacks. MBTA marks this with the `uncertainty` field:

    (absent)            normal real-time prediction       <- USABLE
    uncertainty < 300   valid real-time prediction        <- USABLE
    uncertainty == 300  no real-time data; schedule-based <- MUST EXCLUDE
    uncertainty == 301  vehicle stalled / badly delayed   <- usable, flag it
    uncertainty > 301   likely invalid                    <- exclude

MBTA documents the numeric values but never says what an ABSENT field
means, and on the bus feed it is absent for most updates. Measured against
a live snapshot (20,523 updates): every absent-uncertainty update carried
an assigned vehicle, and every uncertainty==300 update carried none. Since
MBTA defines 300 as "vehicle not yet assigned", absent is a normal
real-time prediction. Treating it as unusable discards ~86% of the feed.

Including uncertainty==300 rows would compare the schedule against itself
and manufacture deviations of zero, which is the single most likely way
to get a meaningless result.

Usage:
    python verify_feed.py                    # fetch live, all routes
    python verify_feed.py --routes 1 66 39   # only these routes
    python verify_feed.py --file sample.pb   # re-parse a saved snapshot

Requires: pip install requests gtfs-realtime-bindings
"""
import argparse
import collections
import datetime as dt
import pathlib
import sys

from google.transit import gtfs_realtime_pb2

from agency_time import AGENCY_TZ, agency_now

# The agency's clock, not the machine's. Running this at a
# comfortable local hour can land you in the middle of the Boston night,
# when no vehicle is assigned to any trip and every prediction is
# schedule-derived by definition.
SERVICE_START_H = 6      # buses meaningfully running from about here
SERVICE_END_H = 22

FEED_URL = "https://cdn.mbta.com/realtime/TripUpdates.pb"
RAW_DIR = pathlib.Path("raw")

# Minimum share of real-time rows before the feed is worth building on.
VIABILITY_THRESHOLD = 0.50


def service_hour_check(when_agency):
    """Warn when the sample is taken outside the agency's service window."""
    h = when_agency.hour
    if SERVICE_START_H <= h < SERVICE_END_H:
        return True, ""
    return False, (
        f"Agency local time is {when_agency:%H:%M} ({when_agency:%Z}). "
        f"Outside roughly {SERVICE_START_H:02d}:00-{SERVICE_END_H:02d}:00 most "
        "trips have no vehicle assigned yet, so uncertainty==300 dominates by "
        "construction. This sample cannot tell you whether the feed is usable.")


def classify(unc):
    """Map MBTA's uncertainty value onto a usability bucket."""
    if unc is None:
        return "absent"
    if unc < 300:
        return "realtime"
    if unc == 300:
        return "schedule"
    if unc == 301:
        return "stalled"
    return "invalid"


def fetch(url):
    import requests
    r = requests.get(url, timeout=30)
    r.raise_for_status()
    return r.content


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--file", help="parse a saved .pb instead of fetching")
    ap.add_argument("--routes", nargs="*", default=None,
                    help="restrict the report to these route_ids")
    ap.add_argument("--url", default=FEED_URL)
    args = ap.parse_args()

    if args.file:
        blob = pathlib.Path(args.file).read_bytes()
        source = args.file
    else:
        print(f"Fetching {args.url} ...")
        blob = fetch(args.url)
        RAW_DIR.mkdir(exist_ok=True)
        stamp = agency_now().strftime("%Y%m%dT%H%M%S")
        saved = RAW_DIR / f"tripupdates_{stamp}.pb"
        saved.write_bytes(blob)
        source = str(saved)
        print(f"Saved {len(blob):,} bytes -> {saved}")

    feed = gtfs_realtime_pb2.FeedMessage()
    feed.ParseFromString(blob)

    ts = feed.header.timestamp
    utc_time = dt.datetime.fromtimestamp(ts, dt.timezone.utc)
    agency_time = agency_now(ts)
    in_service, warning = service_hour_check(agency_time)

    print(f"\nSource         : {source}")
    print(f"UTC            : {utc_time:%Y-%m-%d %H:%M:%S}Z")
    print(f"AGENCY time    : {agency_time:%Y-%m-%d %H:%M:%S %Z}   <- the one that matters")
    print(f"Feed entities  : {len(feed.entity):,}")
    if not in_service:
        print(f"\n  ** {warning}")

    want = set(args.routes) if args.routes else None

    buckets = collections.Counter()
    per_route = collections.defaultdict(collections.Counter)
    trips_seen = set()
    stops_seen = set()
    sample_rows = []
    absent_detail = []

    for ent in feed.entity:
        if not ent.HasField("trip_update"):
            continue
        tu = ent.trip_update
        route = tu.trip.route_id or "(none)"
        if want and route not in want:
            continue
        trips_seen.add(tu.trip.trip_id)

        for stu in tu.stop_time_update:
            ev = stu.arrival if stu.HasField("arrival") else (
                stu.departure if stu.HasField("departure") else None)
            if ev is None:
                continue
            unc = ev.uncertainty if ev.HasField("uncertainty") else None
            bucket = classify(unc)
            buckets[bucket] += 1
            per_route[route][bucket] += 1
            stops_seen.add(stu.stop_id)

            if bucket == "absent" and len(absent_detail) < 6:
                absent_detail.append((
                    route,
                    "arrival" if stu.HasField("arrival") else "departure",
                    stu.stop_sequence if stu.HasField("stop_sequence") else None,
                    bool(ev.time)))
            if bucket == "realtime" and len(sample_rows) < 5:
                sample_rows.append((
                    route, tu.trip.trip_id, stu.stop_id,
                    stu.stop_sequence if stu.HasField("stop_sequence") else None,
                    dt.datetime.fromtimestamp(ev.time) if ev.time else None,
                    unc))

    total = sum(buckets.values())
    if total == 0:
        print("\nNo stop-time updates found. If you filtered by route, check "
              "the route_id spelling against the static GTFS routes.txt.")
        sys.exit(1)

    print(f"Distinct trips : {len(trips_seen):,}")
    print(f"Distinct stops : {len(stops_seen):,}")
    print(f"\nStop-time updates by usability ({total:,} total)")
    print("-" * 58)
    order = ["realtime", "stalled", "schedule", "invalid", "absent"]
    labels = {
        "realtime": "real-time (uncertainty < 300)   USABLE",
        "stalled":  "stalled   (uncertainty = 301)   usable, flag",
        "schedule": "schedule  (uncertainty = 300)   EXCLUDE",
        "invalid":  "invalid   (uncertainty > 301)   exclude",
        "absent":   "no uncertainty field            USABLE",
    }
    for key in order:
        n = buckets[key]
        pct = 100 * n / total
        bar = "#" * int(pct / 2.5)
        print(f"  {labels[key]:<38} {n:>7,}  {pct:5.1f}%  {bar}")

    usable = buckets["realtime"] + buckets["stalled"] + buckets["absent"]
    share = usable / total

    if per_route:
        print(f"\nTop routes by usable stop-time updates")
        print("-" * 58)
        def _usable(c):
            return c["realtime"] + c["stalled"] + c["absent"]
        ranked = sorted(per_route.items(), key=lambda kv: -_usable(kv[1]))
        print(f"  {'route':<10}{'usable':>9}{'total':>9}{'share':>9}")
        for route, c in ranked[:15]:
            t = sum(c.values())
            u = _usable(c)
            print(f"  {route:<10}{u:>9,}{t:>9,}{100*u/t:>8.1f}%")

    if sample_rows:
        print(f"\nSample usable rows")
        print("-" * 58)
        for r in sample_rows:
            seq = r[3] if r[3] is not None else "-"
            when = f"{r[4]:%H:%M:%S}" if r[4] else "-"
            print(f"  route={r[0]:<6} stop={r[2]:<8} seq={seq:<4} "
                  f"pred={when}  unc={r[5]}")

    if False and absent_detail:
        print(f"\nRecords with no uncertainty field ({buckets['absent']:,})")
        print("-" * 58)
        for route, kind, seq, has_time in absent_detail:
            print(f"  route={route:<6} event={kind:<10} seq={seq}  has_time={has_time}")
        print("  If these are mostly first-stop departures, they are trips that")
        print("  have not begun. If they persist during peak hours, ask on the")
        print("  MBTA developer group what the absent field means for buses.")

    print("\n" + "=" * 58)
    if not in_service:
        print("INCONCLUSIVE - sampled outside agency service hours.")
        print(f"  {usable:,} of {total:,} usable ({100*share:.1f}%), but this")
        print("  number is meaningless at this hour. Re-run during the agency's")
        print("  morning or afternoon peak before drawing any conclusion.")
        print("=" * 58)
        return 3
    print(f"VERDICT: {usable:,} of {total:,} updates usable ({100*share:.1f}%)")
    if share >= VIABILITY_THRESHOLD:
        print("PASS - feed carries enough real-time data. Proceed to route")
        print("       selection, then start the collector.")
    else:
        print("FAIL - too few genuine real-time records. Before committing:")
        print("       * try a different time of day (midday peak is best)")
        print("       * try specific high-frequency bus routes")
        print("       * if it stays low, switch agency or use the fallback")
        print("         described in the proposal's data-availability section")
    print("=" * 58)
    return 0 if share >= VIABILITY_THRESHOLD else 2


if __name__ == "__main__":
    sys.exit(main())
