#!/usr/bin/env python3
"""
ROUTE MAP - figure of the two study routes
Capstone: Delay Propagation in Public Transit

Draws the study routes on top of the rest of the MBTA network, from the
static GTFS alone - no basemap tiles, so it runs offline and the figure
carries no third-party map licence.

WHAT IS DRAWN
-------------
  * every other bus shape in faint grey, rapid transit in mid grey, for
    geographic context
  * each study route's most-used shape per direction (the one most trips
    run on), in its own colour
  * the stops served by those representative trips, as dots
  * terminal headsigns, a scale bar, and a legend - route identity is never
    carried by colour alone

Coordinates are plotted equirectangular with the x axis scaled by
cos(latitude), which is accurate to well under 1% across a city.

Usage:
    python route_map.py --gtfs MBTA_GTFS.zip --routes 111 32
    python route_map.py --gtfs MBTA_GTFS.zip --routes 111 32 --out fig_route_map.png
"""
import argparse
import collections
import csv
import io
import math
import sys
import zipfile

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402

# Categorical slots 1 and 2 of the validated palette (blue, orange):
# CVD delta-E 24.7, >= 3:1 on white. Assigned in --routes order, never cycled.
ROUTE_COLOURS = ["#2a78d6", "#eb6834"]
CONTEXT_BUS = "#dcdbd7"
CONTEXT_RAIL = "#a3a29c"
TEXT = "#0b0b0b"
TEXT_SECONDARY = "#52514e"

RAIL_TYPES = {"0", "1"}   # GTFS route_type: tram/light rail, subway
BUS_TYPES = {"3"}


def read_csv(zf, name):
    with zf.open(name) as fh:
        yield from csv.DictReader(io.TextIOWrapper(fh, encoding="utf-8-sig"))


def load(gtfs_zip, study_routes):
    zf = zipfile.ZipFile(gtfs_zip)

    routes = {r["route_id"]: r for r in read_csv(zf, "routes.txt")}
    missing = [r for r in study_routes if r not in routes]
    if missing:
        sys.exit(f"Routes not in {gtfs_zip}: {' '.join(missing)}")

    # shape usage per (route, direction), and one sample trip per shape
    usage = collections.Counter()
    sample_trip = {}
    headsign = {}
    shape_type = {}
    for t in read_csv(zf, "trips.txt"):
        rid, sid = t["route_id"], t["shape_id"]
        if not sid or rid not in routes:
            continue
        shape_type.setdefault(sid, routes[rid]["route_type"])
        if rid in study_routes:
            usage[(rid, t["direction_id"], sid)] += 1
            sample_trip.setdefault(sid, t["trip_id"])
            headsign.setdefault(sid, t["trip_headsign"])

    # representative shape = the one most trips run on, per direction
    best = {}
    for (rid, d, sid), n in usage.items():
        if (rid, d) not in best or n > usage[(rid, d, best[(rid, d)])]:
            best[(rid, d)] = sid
    rep_shapes = {sid: rid for (rid, _), sid in best.items()}
    if set(rep_shapes.values()) != set(study_routes):
        sys.exit("A study route has no shapes in trips.txt")

    pts = collections.defaultdict(list)
    for s in read_csv(zf, "shapes.txt"):
        pts[s["shape_id"]].append((int(s["shape_pt_sequence"]),
                                   float(s["shape_pt_lon"]),
                                   float(s["shape_pt_lat"])))
    shapes = {sid: [(x, y) for _, x, y in sorted(p)] for sid, p in pts.items()}

    rep_trips = {sample_trip[sid]: rid for sid, rid in rep_shapes.items()}
    route_stops = collections.defaultdict(set)
    for st in read_csv(zf, "stop_times.txt"):
        rid = rep_trips.get(st["trip_id"])
        if rid:
            route_stops[rid].add(st["stop_id"])

    wanted = set().union(*route_stops.values())
    stops = {s["stop_id"]: (float(s["stop_lon"]), float(s["stop_lat"]))
             for s in read_csv(zf, "stops.txt") if s["stop_id"] in wanted}

    return (routes, shapes, shape_type, rep_shapes, route_stops, stops,
            headsign)


def scale_bar(ax, kx, km=2):
    """Scale bar of `km` kilometres in the lower-right corner."""
    x0, x1 = ax.get_xlim()
    y0, y1 = ax.get_ylim()
    deg = km / (111.32 * kx)          # km -> projected degrees of longitude
    bx, by = x1 - 0.04 * (x1 - x0) - deg, y0 + 0.04 * (y1 - y0)
    ax.plot([bx, bx + deg], [by, by], color=TEXT, lw=2, solid_capstyle="butt")
    ax.text(bx + deg / 2, by + 0.012 * (y1 - y0), f"{km} km",
            ha="center", va="bottom", fontsize=8, color=TEXT_SECONDARY)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--gtfs", required=True)
    ap.add_argument("--routes", nargs="+", default=["111", "32"])
    ap.add_argument("--out", default="fig_route_map.png")
    ap.add_argument("--pad-km", type=float, default=1.5,
                    help="margin around the study routes")
    args = ap.parse_args()
    if len(args.routes) > len(ROUTE_COLOURS):
        sys.exit(f"At most {len(ROUTE_COLOURS)} routes per map")

    (routes, shapes, shape_type, rep_shapes, route_stops, stops,
     headsign) = load(args.gtfs, args.routes)

    # frame on the study routes; cos(lat) keeps distances true at this scale
    xs = [x for sid in rep_shapes for x, _ in shapes[sid]]
    ys = [y for sid in rep_shapes for _, y in shapes[sid]]
    kx = math.cos(math.radians((min(ys) + max(ys)) / 2))
    pad_y = args.pad_km / 111.32
    pad_x = pad_y / kx

    fig, ax = plt.subplots(figsize=(6, 9), dpi=200)
    fig.patch.set_facecolor("white")

    def draw(sid, **kw):
        line = shapes.get(sid)
        if line:
            ax.plot([x * kx for x, _ in line], [y for _, y in line], **kw)

    for sid, rtype in shape_type.items():
        if sid in rep_shapes:
            continue
        if rtype in BUS_TYPES:
            draw(sid, color=CONTEXT_BUS, lw=0.6, zorder=1)
        elif rtype in RAIL_TYPES:
            draw(sid, color=CONTEXT_RAIL, lw=1.4, zorder=2)

    handles = []
    for rid, colour in zip(args.routes, ROUTE_COLOURS):
        for sid, r in rep_shapes.items():
            if r == rid:
                draw(sid, color=colour, lw=2.4, zorder=4,
                     solid_capstyle="round")
        pts = [stops[s] for s in route_stops[rid] if s in stops]
        # white ring keeps stop dots legible where they sit on the line
        ax.scatter([x * kx for x, _ in pts], [y for _, y in pts], s=14,
                   color=colour, edgecolor="white", linewidth=0.8, zorder=5)
        name = routes[rid]["route_long_name"]
        h, = ax.plot([], [], color=colour, lw=2.4, marker="o", ms=4,
                     markeredgecolor="white",
                     label=f"Route {routes[rid]['route_short_name']}: "
                           f"{name.replace(' - ', ' – ')} ({len(pts)} stops)")
        handles.append(h)

        # label each direction's last point with that direction's headsign,
        # so the name is the terminal the trip actually ends at
        for sid in (s for s, r in rep_shapes.items() if r == rid):
            (x, y), label = shapes[sid][-1], headsign[sid]
            ax.annotate(label, (x * kx, y), xytext=(6, 4),
                        textcoords="offset points", fontsize=7.5,
                        color=TEXT, zorder=6,
                        bbox=dict(boxstyle="round,pad=0.2", fc="white",
                                  ec="none", alpha=0.85))

    ax.plot([], [], color=CONTEXT_RAIL, lw=1.4, label="Rapid transit")
    ax.plot([], [], color=CONTEXT_BUS, lw=0.6, label="Other bus routes")

    ax.set_xlim((min(xs) - pad_x) * kx, (max(xs) + pad_x) * kx)
    ax.set_ylim(min(ys) - pad_y, max(ys) + pad_y)
    ax.set_aspect("equal")
    ax.set_xticks([])
    ax.set_yticks([])
    for side in ax.spines.values():
        side.set_color("#cfcec9")
    scale_bar(ax, kx)
    # legend sits below the map so it can never cover a route end
    ax.legend(loc="upper left", bbox_to_anchor=(0, -0.01), fontsize=7.5,
              frameon=False, labelcolor=TEXT)
    ax.set_title("Study routes on the MBTA network", fontsize=11,
                 color=TEXT, loc="left")
    fig.text(0.01, 0.005, "Source: MBTA static GTFS. Representative shape per "
             "direction; stops served by those trips.", fontsize=6.5,
             color=TEXT_SECONDARY)

    fig.tight_layout()
    fig.savefig(args.out, facecolor="white")
    print(f"Wrote {args.out}")
    for rid in args.routes:
        n = sum(1 for r in rep_shapes.values() if r == rid)
        print(f"  route {rid}: {n} shape(s), {len(route_stops[rid])} stops")


if __name__ == "__main__":
    main()
