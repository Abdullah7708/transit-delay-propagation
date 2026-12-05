#!/usr/bin/env python3
"""
MILESTONE 6 - ROUTE SELECTION
Capstone: Delay Propagation in Public Transit

Joins the two milestone-5 outputs and recommends the study pair.

Milestone 6 needs two routes that between them satisfy:

  1. enough genuine real-time data to measure anything at all
     -> usable share >= 50%, from a saved TripUpdates snapshot
  2. enough scheduled headway VARIATION to test the secondary
     hypothesis (does propagation differ by service frequency?)
     -> IQR/median >= 0.5 ("good"), from the static GTFS
  3. contrast in service level between the two, so the
     stop_sequence x headway interaction has range to work with
     -> one high-frequency route, one lower-frequency route

Criterion 2 is the one that is easy to miss. A route scheduled at a
near-constant frequency all day is untestable for the secondary
hypothesis no matter how many weeks you collect, because there is no
headway variation to interact with.

Usage:
    python pick_routes.py --pb raw/tripupdates_20260925T171200.pb \\
                          --gtfs MBTA_GTFS.zip

    # two or more snapshots average out a single bad minute:
    python pick_routes.py --pb raw/*.pb --gtfs MBTA_GTFS.zip
"""
import argparse
import collections
import pathlib
import statistics
import sys

from google.transit import gtfs_realtime_pb2

from agency_time import agency_now
from add_covariates import compute_headways
from verify_feed import classify

MIN_USABLE_SHARE = 0.50

# Rapid-transit routes. MBTA documents different uncertainty values for rail
# (60/120/360) than for bus, and the "absent uncertainty means real-time"
# finding was measured on the bus feed only. Mixing modes would silently
# break the validity filter.
RAIL_ROUTES = {"Red", "Orange", "Blue", "Mattapan",
               "Green-B", "Green-C", "Green-D", "Green-E"}
# Silver Line: bus rapid transit, partly tunnelled. Eligible, but flagged.
BRT_PREFIXES = ("74", "75")
MIN_OBSERVATIONS = 200      # per route, across all snapshots given
MIN_TRIPS_FOR_HEADWAY = 8   # below this the IQR is not meaningful
GOOD_SPREAD = 0.50
WEAK_SPREAD = 0.25
# Above this, the IQR is not "variation" any more - it is two different
# service regimes sharing a route_id (peak-only or limited service, where
# headway jumps from minutes to hours). Modelling headway as continuous
# there is not defensible, and an unbounded "maximise spread" rule picks
# exactly these routes. Observed: route 217 at 25m median / 140m IQR.
IRREGULAR_SPREAD = 1.50
MIN_PARTNER_OBS = 400


# Mirrors verify_feed.py. A snapshot taken outside the agency's service
# window is not a weak sample, it is a meaningless one: no vehicle is
# assigned to any trip, so uncertainty==300 dominates by construction.
# Blending one into the pool drags every route's share toward zero.
SERVICE_START_H = 6
SERVICE_END_H = 22


def in_service(epoch):
    return SERVICE_START_H <= agency_now(epoch).hour < SERVICE_END_H


def feed_quality(pb_paths):
    """Per-route usable share across one or more saved snapshots.

    Snapshots taken outside the agency's service hours are SKIPPED, not
    down-weighted. Including them is how a healthy route reads as 0%.
    """
    per_route = collections.defaultdict(collections.Counter)
    n_parsed = 0
    skipped = []
    for path in pb_paths:
        feed = gtfs_realtime_pb2.FeedMessage()
        try:
            with open(path, "rb") as fh:
                feed.ParseFromString(fh.read())
        except Exception as exc:
            print(f"  ! could not parse {path}: {exc}", file=sys.stderr)
            continue
        ts = feed.header.timestamp
        if ts and not in_service(ts):
            skipped.append((path, agency_now(ts)))
            continue
        n_parsed += 1
        for ent in feed.entity:
            if not ent.HasField("trip_update"):
                continue
            tu = ent.trip_update
            route = tu.trip.route_id or "(none)"
            for stu in tu.stop_time_update:
                ev = stu.arrival if stu.HasField("arrival") else (
                    stu.departure if stu.HasField("departure") else None)
                if ev is None:
                    continue
                unc = ev.uncertainty if ev.HasField("uncertainty") else None
                per_route[route][classify(unc)] += 1
    return per_route, n_parsed, skipped


def headway_stats(gaps):
    gaps = sorted(gaps)
    q1 = gaps[len(gaps) // 4]
    q3 = gaps[3 * len(gaps) // 4]
    med = statistics.median(gaps)
    iqr = q3 - q1
    rel = iqr / med if med else 0.0
    verdict = ("IRREGULAR" if rel > IRREGULAR_SPREAD
               else "good" if rel >= GOOD_SPREAD
               else "weak" if rel >= WEAK_SPREAD else "FLAT")
    return med, iqr, rel, verdict


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--pb", nargs="+", required=True,
                    help="saved TripUpdates snapshot(s) from verify_feed.py")
    ap.add_argument("--gtfs", required=True, help="static GTFS .zip")
    ap.add_argument("--min-share", type=float, default=MIN_USABLE_SHARE)
    args = ap.parse_args()

    print("Reading feed snapshots ...")
    quality, n_parsed, skipped = feed_quality(args.pb)
    for path, when in skipped:
        print(f"  SKIPPED {pathlib.Path(path).name} - agency time "
              f"{when:%Y-%m-%d %H:%M %Z}, outside service hours")
    if not n_parsed:
        print("\nEvery snapshot was taken outside the agency's service hours"
              f" ({SERVICE_START_H:02d}:00-{SERVICE_END_H:02d}:00 agency local).",
              file=sys.stderr)
        print("Nothing can be concluded from these. Re-run verify_feed.py "
              "during the agency's morning or afternoon peak.", file=sys.stderr)
        return 3
    print(f"  {n_parsed} usable snapshot(s), {len(quality)} routes seen")
    if n_parsed < 2:
        print("  NOTE: one snapshot only. Shares vary minute to minute; "
              "collect two or three before committing.")

    print("Computing scheduled headways ...")
    _, per_route_gaps, _ = compute_headways(args.gtfs)
    print(f"  {len(per_route_gaps)} routes in the static schedule")

    rows = []
    for route, counts in quality.items():
        total = sum(counts.values())
        # absent uncertainty is a normal real-time prediction on this feed
        usable = counts["realtime"] + counts["stalled"] + counts["absent"]
        if total < MIN_OBSERVATIONS:
            continue
        share = usable / total
        gaps = per_route_gaps.get(route, [])
        if len(gaps) < MIN_TRIPS_FOR_HEADWAY:
            continue
        med, iqr, rel, verdict = headway_stats(gaps)
        rows.append({
            "route": route, "share": share, "obs": total,
            "median_hw": med, "iqr": iqr, "rel": rel, "verdict": verdict,
        })

    if not rows:
        print("\nNo route cleared the minimum volume and schedule checks.")
        print("Either the snapshot was taken outside service hours, or the")
        print("route_ids in the feed do not match routes.txt. Re-run")
        print("verify_feed.py during the agency peak and try again.")
        return 2

    rail = [r for r in rows if r["route"] in RAIL_ROUTES]
    rows = [r for r in rows if r["route"] not in RAIL_ROUTES]
    if rail:
        print(f"\n  excluded {len(rail)} rapid-transit routes "
              f"({', '.join(sorted(r['route'] for r in rail)[:6])}"
              f"{'...' if len(rail) > 6 else ''}) - different uncertainty")
        print("  semantics from bus; see RAIL_ROUTES in this file.")
    rows.sort(key=lambda r: (-r["share"], r["median_hw"]))

    print(f"\nCandidate routes ({len(rows)} cleared minimum volume)")
    print("-" * 74)
    print(f"  {'route':<9}{'usable':>9}{'obs':>9}{'med hw':>10}"
          f"{'IQR':>8}{'spread':>9}{'gate':>13}")
    for r in rows[:20]:
        gate = "OK" if r["share"] >= args.min_share else "below share"
        print(f"  {r['route']:<9}{100*r['share']:>8.1f}%{r['obs']:>9,}"
              f"{r['median_hw']/60:>9.0f}m{r['iqr']/60:>7.0f}m"
              f"{r['verdict']:>11}{gate:>13}")

    eligible = [r for r in rows if r["share"] >= args.min_share]
    if not eligible:
        print(f"\nNo route reached {100*args.min_share:.0f}% usable. Re-run")
        print("verify_feed.py at the agency peak before concluding anything;")
        print("if it stays low, use the proposal's fallback.")
        return 2

    irregular = [r for r in eligible if r["verdict"] == "IRREGULAR"]
    if irregular:
        print(f"\n  {len(irregular)} route(s) flagged IRREGULAR "
              f"({', '.join(r['route'] for r in irregular[:5])}): IQR exceeds "
              f"{IRREGULAR_SPREAD:.1f}x the median")
        print("  headway, which means split service regimes rather than "
              "variation. Not auto-recommended.")
    testable = [r for r in eligible if r["verdict"] in ("good", "weak")]
    if not testable:
        print("\nEvery eligible route is FLAT. The secondary hypothesis is")
        print("untestable on this set - either widen the candidate list or")
        print("state in the document that only the primary hypothesis is tested.")
        return 3

    # high-frequency partner: shortest median headway among testable routes.
    # low-frequency partner: the longest median headway that is at least
    # twice the first, so the interaction term has real range.
    # Prefer two routes that each carry real within-route headway variation;
    # that is what the stop_sequence x headway interaction actually feeds on.
    # Between-route contrast helps but is secondary, so it is reported rather
    # than required - demanding 2x rules out strong pairs for little gain.
    good = [r for r in testable if r["verdict"] == "good"] or testable
    hi = min(good, key=lambda r: r["median_hw"])

    # A partner needs enough observations to carry its half of the model.
    # Ranking on spread alone picks whichever route has the most erratic
    # timetable, which is the opposite of what the interaction needs.
    partners = [r for r in good
                if r["route"] != hi["route"] and r["obs"] >= MIN_PARTNER_OBS]
    if not partners:
        partners = [r for r in good if r["route"] != hi["route"]]
    if not partners:
        partners = [r for r in eligible if r["route"] != hi["route"]
                    and r["verdict"] not in ("FLAT", "IRREGULAR")]

    def partner_score(r):
        contrast = r["median_hw"] / hi["median_hw"] if hi["median_hw"] else 1.0
        # a real but not extreme frequency difference, then volume
        return (min(contrast, 3.0), r["obs"])

    lo = max(partners, key=partner_score) if partners else None

    print("\n" + "=" * 74)
    print("RECOMMENDED PAIR")
    print("=" * 74)
    print(f"  High frequency : {hi['route']}  "
          f"({100*hi['share']:.1f}% usable, median headway "
          f"{hi['median_hw']/60:.0f}m, spread {hi['verdict']})")
    if lo:
        print(f"  Second route   : {lo['route']}  "
              f"({100*lo['share']:.1f}% usable, median headway "
              f"{lo['median_hw']/60:.0f}m, spread {lo['verdict']})")
        contrast = lo["median_hw"] / hi["median_hw"] if hi["median_hw"] else 0
        print(f"  Between-route headway contrast: {contrast:.1f}x")
        if contrast < 1.5:
            print("    (modest - the interaction will rest mainly on")
            print("     within-route variation, which both routes have)")
    else:
        print("  Lower frequency: none found at >= 2x the headway of the")
        print("    high-frequency route. Pick the longest-headway eligible")
        print("    route by hand and say in the document that the frequency")
        print("    contrast is narrower than planned.")

    print("\nJustification text for the Deliverables section:\n")
    print(f"  Route {hi['route']} was selected as the high-frequency case: it")
    print(f"  carries genuine real-time predictions for {100*hi['share']:.0f}% of "
          f"stop-time")
    print(f"  updates and its scheduled headway varies enough across the day")
    print(f"  (median {hi['median_hw']/60:.0f} min, IQR {hi['iqr']/60:.0f} min) to "
          f"support the")
    print(f"  stop_sequence x headway interaction.")
    if lo:
        print()
        print(f"  Route {lo['route']} was selected as the lower-frequency "
              f"contrast")
        print(f"  (median headway {lo['median_hw']/60:.0f} min, "
              f"{100*lo['share']:.0f}% usable), giving the")
        print(f"  secondary hypothesis a frequency range of roughly "
              f"{lo['median_hw']/hi['median_hw']:.1f}x.")
    print("\n  Replace the percentages with the figures from your own run.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
