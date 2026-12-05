#!/usr/bin/env python3
"""
DESCRIPTIVE STAGE - milestone 17
Capstone: Delay Propagation in Public Transit

Section 8 of docs/model_specification.md: what is reported before the
models. Fits no model and estimates no slope; that is analyze.py's job
(milestone 18).

Reads the dataset built by the frozen pipeline (export_dataset.py, then
add_covariates.py) and writes:

  <prefix>_summary.txt            everything printed below
  <prefix>_by_stop.csv            n, mean, median, sd, 95% CI per route and
                                  stop position
  <prefix>_by_date.csv            rows and runs per service date
  <prefix>_deviation_by_stop.png  mean deviation by stop position, 95% CI,
                                  one panel per route
  <prefix>_stop_map.png           stops coloured by mean absolute deviation

Usage:
    python describe.py --data out/deviations_full.csv \\
                       --gtfs backups/static/MBTA_GTFS_20261114.zip \\
                       --out-prefix out/desc
"""
import argparse
import contextlib
import io
import math
import sys

import numpy as np
import pandas as pd

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
from matplotlib.lines import Line2D  # noqa: E402

import route_map  # noqa: E402  (stop coordinates and shapes from static GTFS)

# Shares as in analyze.py and the proposal: early < -1 min, late > +5 min.
EARLY_S, LATE_S = -60, 300
MIN_N = 50   # stop positions with fewer observations are left off the plot
SPARSE_N = 1000   # positions below this are drawn dashed

# Ordinal blue ramp (dataviz reference palette, steps 250-650), validated
# with --ordinal on the light surface. Bins are fixed here, before the
# data are looked at, in minutes of mean absolute deviation.
BIN_EDGES = [0, 60, 120, 180, 300, math.inf]
BIN_LABELS = ["< 1 min", "1-2 min", "2-3 min", "3-5 min", ">= 5 min"]
BIN_COLOURS = ["#86b6ef", "#5598e7", "#2a78d6", "#1c5cab", "#104281"]
LINE = "#a3a29c"
INK, INK2 = "#0b0b0b", "#52514e"


def shares(s):
    n = len(s)
    return (100 * (s < EARLY_S).sum() / n,
            100 * ((s >= EARLY_S) & (s <= LATE_S)).sum() / n,
            100 * (s > LATE_S).sum() / n)


def dist_line(s):
    q = s.quantile([.01, .05, .25, .5, .75, .95, .99]).round().astype(int)
    return (f"mean {s.mean():+7.1f}  sd {s.std():6.1f}  | p1 {q[.01]:+d}  "
            f"p5 {q[.05]:+d}  p25 {q[.25]:+d}  median {q[.5]:+d}  "
            f"p75 {q[.75]:+d}  p95 {q[.95]:+d}  p99 {q[.99]:+d}")


def by_stop(df):
    g = (df.groupby(["route_id", "stop_sequence"]).deviation_s
           .agg(n="count", mean="mean", median="median", sd="std"))
    se = g["sd"] / np.sqrt(g["n"])
    g["ci_lo"], g["ci_hi"] = g["mean"] - 1.96 * se, g["mean"] + 1.96 * se
    return g.round(2).reset_index()


def report(df, routes):
    hr = "=" * 72
    df["run"] = df.service_date.astype(str) + "_" + df.trip_id.astype(str)

    print(hr, "\nDATASET\n" + hr, sep="")
    print(f"  observations    : {len(df):,}")
    print(f"  runs            : {df.run.nunique():,}")
    print(f"  distinct trip_id: {df.trip_id.nunique():,}")
    print(f"  service dates   : {df.service_date.nunique()}  "
          f"({df.service_date.min()} to {df.service_date.max()})")
    for r in routes:
        d = df[df.route_id == r]
        print(f"  route {r:<4}: {len(d):>9,} obs  {d.run.nunique():>6,} runs  "
              f"{d.trip_id.nunique():>5,} trip_ids  "
              f"stop positions {d.stop_sequence.min()}-{d.stop_sequence.max()}")
    if "day_type" in df:
        for k, d in df.groupby("day_type"):
            print(f"  {k:<8}: {len(d):>9,} obs over "
                  f"{d.service_date.nunique()} service dates")

    if "headway_s" in df:
        miss = df.headway_s.isna().sum()
        print(f"\n  Exclusion 5 (no headway): {miss:,} rows "
              f"({100 * miss / len(df):.2f}%) kept here, dropped from both "
              f"models")

    print("\n" + hr + "\nSIGNED DEVIATION (s; + late, - early)\n" + hr)
    print(f"  all       {dist_line(df.deviation_s)}")
    for r in routes:
        print(f"  route {r:<4}{dist_line(df.deviation_s[df.route_id == r])}")

    print("\n" + hr + f"\nEARLY (< {EARLY_S} s) / ON TIME / LATE (> +{LATE_S} s)"
          + "\n" + hr)
    groups = [("all", df)] + [(f"route {r}", df[df.route_id == r])
                              for r in routes]
    for col in ("day_type", "tod_block"):
        if col in df:
            order = (["night", "am_peak", "midday", "pm_peak", "evening"]
                     if col == "tod_block" else sorted(df[col].unique()))
            groups += [(f"{col}={k}", df[df[col] == k]) for k in order
                       if (df[col] == k).any()]
    print(f"  {'':<22}{'n':>10}  {'early':>7}  {'on time':>7}  {'late':>7}")
    for name, d in groups:
        e, o, l = shares(d.deviation_s)
        print(f"  {name:<22}{len(d):>10,}  {e:6.1f}%  {o:6.1f}%  {l:6.1f}%")

    print("\n" + hr + "\nBY STOP POSITION (mean signed deviation, s)\n" + hr)
    bs = by_stop(df)
    for r in routes:
        b = bs[(bs.route_id == r) & (bs.n >= MIN_N)]
        first, last = b.iloc[0], b.iloc[-1]
        print(f"  route {r}: position {int(first.stop_sequence)} "
              f"{first['mean']:+.0f} s (n {int(first.n):,}) ... position "
              f"{int(last.stop_sequence)} {last['mean']:+.0f} s "
              f"(n {int(last.n):,});  {len(b)} positions with n >= {MIN_N}")
    print("  Descriptive only: the slope and its test are the primary model "
          "(milestone 18).")
    return bs


def by_date(df):
    d = (df.groupby("service_date")
           .agg(rows=("deviation_s", "size"), runs=("run", "nunique")))
    if "day_type" in df:
        d["day_type"] = df.groupby("service_date").day_type.first()
        med = d.groupby("day_type").rows.transform("median")
    else:
        med = d.rows.median()
    d["share_of_median"] = (d.rows / med).round(2)
    return d.reset_index()


def fig_by_stop(bs, routes, out):
    fig, axes = plt.subplots(1, len(routes), figsize=(5 * len(routes), 4.2),
                             dpi=200, sharey=True)
    for ax, r in zip(np.atleast_1d(axes), routes):
        b = bs[(bs.route_id == r) & (bs.n >= MIN_N)]
        ax.axhline(0, color="#c3c2bc", lw=0.8, zorder=1)
        ax.fill_between(b.stop_sequence, b.ci_lo, b.ci_hi, color="#9ec5f4",
                        lw=0, zorder=2, label="95% CI of the mean")
        # sparse positions (few, longer-pattern runs) dashed, not hidden
        dense = b["n"] >= SPARSE_N
        ax.plot(b.stop_sequence, b["mean"].where(dense), color="#1c5cab",
                lw=2, zorder=3, label="mean signed deviation")
        sparse = ~dense
        # sparse points plus their neighbours, so the dashes join the line
        near = (sparse | sparse.shift(-1, fill_value=False)
                | sparse.shift(1, fill_value=False))
        ax.plot(b.stop_sequence, b["mean"].where(near),
                color="#1c5cab", lw=1.4, ls=(0, (3, 2)), zorder=3,
                label=f"same, positions with n < {SPARSE_N:,}")
        ax.set_title(f"Route {r}", loc="left", fontsize=11, color=INK)
        ax.set_xlabel("Stop position along the trip (stop_sequence)",
                      color=INK2, fontsize=9)
        ax.tick_params(colors=INK2, labelsize=8)
        ax.spines[["top", "right"]].set_visible(False)
        ax.spines[["left", "bottom"]].set_color("#c3c2bc")
    first = np.atleast_1d(axes)[0]
    first.set_ylabel("Signed deviation, seconds (+ late)", color=INK2,
                     fontsize=9)
    first.legend(frameon=False, fontsize=8, loc="upper left")
    fig.suptitle("Mean schedule deviation by stop position, "
                 f"service dates in the analysis window (positions with "
                 f"n >= {MIN_N})", x=0.01, ha="left", fontsize=10, color=INK)
    fig.tight_layout()
    fig.savefig(out, facecolor="white")
    plt.close(fig)


def fig_map(df, gtfs, routes, out):
    with contextlib.redirect_stdout(io.StringIO()):
        (rinfo, shapes, _stype, rep_shapes, _rstops, _stops,
         _hs) = route_map.load(gtfs, routes)
    # every stop that appears in the data, wherever it lies on any shape
    import csv
    import zipfile
    zf = zipfile.ZipFile(gtfs)
    with zf.open("stops.txt") as fh:
        coords = {s["stop_id"]: (float(s["stop_lon"]), float(s["stop_lat"]))
                  for s in csv.DictReader(io.TextIOWrapper(fh, "utf-8-sig"))
                  if s["stop_lat"] and s["stop_lon"]}  # nodes have none

    m = (df.assign(absdev=df.deviation_s.abs())
           .groupby(["route_id", "stop_id"]).absdev.agg(["mean", "count"])
           .reset_index())
    m = m[m["count"] >= MIN_N]
    m["stop_id"] = m.stop_id.astype(str)
    m = m[m.stop_id.isin(coords)]
    m["bin"] = pd.cut(m["mean"], BIN_EDGES, right=False,
                      labels=False).astype(int)

    # one panel per route: the two routes are ~15 km apart, so a shared
    # frame would be mostly empty. Same projection and scale in each.
    ys = [y for sid in rep_shapes for _, y in shapes[sid]]
    kx = math.cos(math.radians((min(ys) + max(ys)) / 2))
    pad = 0.6 / 111.32                      # 0.6 km margin, in degrees
    fig, axes = plt.subplots(1, len(routes), figsize=(5.5 * len(routes), 7),
                             dpi=200)
    for ax, r in zip(np.atleast_1d(axes), routes):
        mine = [sid for sid, rid in rep_shapes.items() if rid == r]
        for sid in mine:
            ax.plot([x * kx for x, _ in shapes[sid]],
                    [y for _, y in shapes[sid]], color=LINE, lw=2.2,
                    zorder=1, solid_capstyle="round")
        mr = m[m.route_id == r]
        for b in range(len(BIN_COLOURS)):
            xy = [coords[i] for i in mr[mr.bin == b].stop_id]
            ax.scatter([x * kx for x, _ in xy], [y for _, y in xy], s=34,
                       color=BIN_COLOURS[b], edgecolor="white",
                       linewidth=1.2, zorder=3 + b)
        px = [x for sid in mine for x, _ in shapes[sid]]
        py = [y for sid in mine for _, y in shapes[sid]]
        ax.set_xlim((min(px) - pad / kx) * kx, (max(px) + pad / kx) * kx)
        ax.set_ylim(min(py) - pad, max(py) + pad)
        ax.set_aspect("equal")
        ax.axis("off")
        name = rinfo[r]["route_long_name"].replace(" - ", " – ")
        ax.set_title(f"Route {rinfo[r]['route_short_name']}: {name} "
                     f"({len(mr)} stops)", loc="left", fontsize=9, color=INK)
        route_map.scale_bar(ax, kx, km=1)
    counts = m.bin.value_counts()
    handles = [Line2D([], [], ls="", marker="o", ms=7, color=c,
                      markeredgecolor="white",
                      label=f"{lab}  ({counts.get(i, 0)} "
                            f"stop{'' if counts.get(i, 0) == 1 else 's'})")
               for i, (c, lab) in enumerate(zip(BIN_COLOURS, BIN_LABELS))]
    fig.legend(handles=handles, title="Mean absolute deviation, both "
               "directions (stops with n >= 50)", frameon=False, fontsize=8,
               title_fontsize=8, loc="lower center", ncol=5)
    fig.suptitle("Mean absolute schedule deviation by stop", x=0.01,
                 ha="left", fontsize=11, color=INK)
    fig.tight_layout(rect=(0, 0.06, 1, 1))
    fig.savefig(out, facecolor="white")
    plt.close(fig)
    return m


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--data", required=True)
    ap.add_argument("--gtfs", required=True,
                    help="one static GTFS zip, for stop coordinates")
    ap.add_argument("--out-prefix", default="out/desc")
    args = ap.parse_args()

    df = pd.read_csv(args.data, dtype={"route_id": str, "trip_id": str,
                                       "stop_id": str, "service_date": str})
    routes = sorted(df.route_id.unique(), key=lambda r: (len(r), r),
                    reverse=True)

    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        bs = report(df, routes)
    text = buf.getvalue()
    print(text, end="")
    with open(f"{args.out_prefix}_summary.txt", "w") as fh:
        fh.write(text)

    bs.to_csv(f"{args.out_prefix}_by_stop.csv", index=False)
    bd = by_date(df)
    bd.to_csv(f"{args.out_prefix}_by_date.csv", index=False)
    low = bd[bd.share_of_median < 0.8]
    print(f"\n  service dates under 80% of their day type's median rows: "
          f"{', '.join(low.service_date) or 'none'}")

    fig_by_stop(bs, routes, f"{args.out_prefix}_deviation_by_stop.png")
    m = fig_map(df, args.gtfs, routes, f"{args.out_prefix}_stop_map.png")
    print(f"  map: {len(m)} stops with n >= {MIN_N}")
    print(f"  written: {args.out_prefix}_summary.txt, _by_stop.csv, "
          f"_by_date.csv, _deviation_by_stop.png, _stop_map.png")
    return 0


if __name__ == "__main__":
    sys.exit(main())
