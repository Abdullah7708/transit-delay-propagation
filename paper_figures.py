#!/usr/bin/env python3
"""
The paper's two figures (milestone 19), drawn at print size.

  Figure 1  mean signed deviation by stop position, per route, with its
            95% CI and the primary model's fitted slope (specification,
            section 8, figure 1)
  Figure 2  the routes with each stop coloured by mean absolute deviation
            (specification, section 8, figure 2)

Same data, bins and colours as describe.py's figures; this version is
sized for a 6.5-inch text column, has no chart title (the caption carries
it), adds the fitted slope to figure 1 and names the terminals in figure 2.

The slope is the frozen primary model's beta1. By default it is refitted
here (about a minute), built from analyze.py's own constants; --beta1
skips the refit.

Usage:
    python paper_figures.py --data out/deviations_full.csv \
        --gtfs backups/static/MBTA_GTFS_20261114.zip --out-prefix out/paper
"""
import argparse
import contextlib
import csv
import io
import math
import sys
import warnings
import zipfile

import numpy as np
import pandas as pd

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
from matplotlib.lines import Line2D  # noqa: E402
from matplotlib.patches import Patch  # noqa: E402

import route_map  # noqa: E402
from describe import (BIN_COLOURS, BIN_EDGES, BIN_LABELS, LINE, MIN_N,  # noqa: E402
                      SPARSE_N, by_stop)

warnings.filterwarnings("ignore")

ROUTES = ["111", "32"]
MEAN_C, BAND_C, FIT_C = "#2a78d6", "#b7d3f6", "#eb6834"   # validated pair
INK, INK2, RULE = "#1f1f1d", "#52514e", "#c3c2bc"
WIDTH = 6.5   # inches: the text column

plt.rcParams.update({"font.size": 8, "axes.titlesize": 9,
                     "axes.labelsize": 8, "xtick.labelsize": 7.5,
                     "ytick.labelsize": 7.5, "legend.fontsize": 7.5,
                     "savefig.dpi": 300})


def minus(v, places):
    """Signed number with a true minus sign."""
    return f"{v:+.{places}f}".replace("-", "\u2212")


def scale_bar(ax, kx, km=1):
    """Scale bar of `km` kilometres in the upper-left corner, clear of the
    terminal labels (route_map.scale_bar puts it lower right)."""
    x0, x1 = ax.get_xlim()
    y0, y1 = ax.get_ylim()
    deg = km / (111.32 * kx)
    bx, by = x0 + 0.04 * (x1 - x0), y1 - 0.05 * (y1 - y0)
    ax.plot([bx, bx + deg], [by, by], color=INK, lw=1.6, solid_capstyle="butt")
    ax.text(bx + deg / 2, by + 0.012 * (y1 - y0), f"{km} km", ha="center",
            va="bottom", fontsize=7, color=INK2)


def fitted_beta1(df):
    import statsmodels.formula.api as smf
    from analyze import OPTIMIZER
    from diagnostics import build
    md, rhs = build(df.copy())
    m = smf.mixedlm(f"deviation_s ~ {rhs}", md,
                    groups=md["run"]).fit(method=OPTIMIZER, reml=True)
    if not m.converged:
        sys.exit("primary model did not converge; see diagnostics.py --method nm")
    return float(m.params["stop_sequence"])


def figure1(df, beta1, out):
    bs = by_stop(df)
    fig, axes = plt.subplots(1, 2, figsize=(WIDTH, 2.9), sharey=True)
    for ax, r in zip(axes, ROUTES):
        b = bs[(bs.route_id == r) & (bs.n >= MIN_N)]
        ax.axhline(0, color=RULE, lw=0.8, zorder=1)
        ax.fill_between(b.stop_sequence, b.ci_lo, b.ci_hi, color=BAND_C,
                        lw=0, zorder=2)
        dense = b["n"] >= SPARSE_N
        ax.plot(b.stop_sequence, b["mean"].where(dense), color=MEAN_C,
                lw=1.8, zorder=4)
        sparse = ~dense
        near = (sparse | sparse.shift(-1, fill_value=False)
                | sparse.shift(1, fill_value=False))
        ax.plot(b.stop_sequence, b["mean"].where(near), color=MEAN_C,
                lw=1.2, ls=(0, (3, 2)), zorder=4)
        # the pooled slope, drawn through this route's mean
        rows = df[df.route_id == r]
        x0, y0 = rows.stop_sequence.mean(), rows.deviation_s.mean()
        xs = np.array([b.stop_sequence.min(), b.stop_sequence.max()])
        ax.plot(xs, y0 + beta1 * (xs - x0), color=FIT_C, lw=1.4,
                ls=(0, (5, 2)), zorder=5)
        ax.set_title(f"Route {r}", loc="left", color=INK, fontweight="bold")
        ax.set_xlabel("Stop position along the trip", color=INK2)
        ax.tick_params(colors=INK2)
        ax.spines[["top", "right"]].set_visible(False)
        ax.spines[["left", "bottom"]].set_color(RULE)
        ax.grid(axis="y", color="#ecebe7", lw=0.6)
        ax.set_axisbelow(True)
    axes[0].set_ylabel("Signed deviation (s, + late)", color=INK2)
    handles = [
        Line2D([], [], color=MEAN_C, lw=1.8, label="Mean deviation"),
        Line2D([], [], color=MEAN_C, lw=1.2, ls=(0, (3, 2)),
               label=f"Mean, positions with n < {SPARSE_N:,}"),
        Patch(color=BAND_C, label="95% CI of the mean"),
        Line2D([], [], color=FIT_C, lw=1.4, ls=(0, (5, 2)),
               label=f"Primary-model slope, {minus(beta1, 2)} s/stop"),
    ]
    fig.legend(handles=handles, loc="lower center", ncol=2, frameon=False,
               bbox_to_anchor=(0.5, 0.0), handlelength=2.4,
               columnspacing=2.5)
    fig.tight_layout(rect=(0, 0.13, 1, 1))
    fig.savefig(out, facecolor="white")
    plt.close(fig)


def figure2(df, gtfs, out):
    with contextlib.redirect_stdout(io.StringIO()):
        rinfo, shapes, _st, rep, _rs, _s, headsign = route_map.load(gtfs, ROUTES)
    with zipfile.ZipFile(gtfs).open("stops.txt") as fh:
        coords = {s["stop_id"]: (float(s["stop_lon"]), float(s["stop_lat"]))
                  for s in csv.DictReader(io.TextIOWrapper(fh, "utf-8-sig"))
                  if s["stop_lat"] and s["stop_lon"]}

    m = (df.assign(absdev=df.deviation_s.abs())
           .groupby(["route_id", "stop_id"]).absdev.agg(["mean", "count"])
           .reset_index())
    m = m[m["count"] >= MIN_N]
    m["stop_id"] = m.stop_id.astype(str)
    m = m[m.stop_id.isin(coords)]
    m["bin"] = pd.cut(m["mean"], BIN_EDGES, right=False, labels=False).astype(int)

    ys = [y for sid in rep for _, y in shapes[sid]]
    kx = math.cos(math.radians((min(ys) + max(ys)) / 2))
    pad = 0.7 / 111.32
    fig, axes = plt.subplots(1, 2, figsize=(WIDTH, 4.6))
    for ax, r in zip(axes, ROUTES):
        mine = [sid for sid, rid in rep.items() if rid == r]
        for sid in mine:
            ax.plot([x * kx for x, _ in shapes[sid]],
                    [y for _, y in shapes[sid]], color=LINE, lw=1.8,
                    zorder=1, solid_capstyle="round")
        mr = m[m.route_id == r]
        for b in range(len(BIN_COLOURS)):
            xy = [coords[i] for i in mr[mr.bin == b].stop_id]
            ax.scatter([x * kx for x, _ in xy], [y for _, y in xy], s=26,
                       color=BIN_COLOURS[b], edgecolor="white",
                       linewidth=0.8, zorder=3 + b)
        # terminals: each direction's shape ends at the stop its headsign names
        for sid in mine:
            x, y = shapes[sid][-1]
            north = y >= np.mean([p[1] for p in shapes[sid]])
            ax.annotate(headsign[sid], (x * kx, y),
                        xytext=(6, 6 if north else -10),
                        textcoords="offset points", fontsize=7.5, color=INK,
                        ha="left", va="center")
        px = [x for sid in mine for x, _ in shapes[sid]]
        py = [y for sid in mine for _, y in shapes[sid]]
        ax.set_xlim((min(px) - pad / kx) * kx, (max(px) + 2.2 * pad / kx) * kx)
        ax.set_ylim(min(py) - pad, max(py) + pad)
        ax.set_aspect("equal")
        ax.axis("off")
        ax.set_title(f"Route {r} ({len(mr)} stops)", loc="left", color=INK,
                     fontweight="bold")
        scale_bar(ax, kx, km=1)
    counts = m.bin.value_counts()
    handles = [Line2D([], [], ls="", marker="o", ms=6, color=c,
                      markeredgecolor="white",
                      label=f"{lab.replace('>=', '≥').replace('-', '–')} "
                            f"({counts.get(i, 0)})")
               for i, (c, lab) in enumerate(zip(BIN_COLOURS, BIN_LABELS))]
    fig.legend(handles=handles, loc="lower center", ncol=5, frameon=False,
               title="Mean absolute deviation (number of stops)",
               title_fontsize=7.5, bbox_to_anchor=(0.5, 0.0))
    fig.tight_layout(rect=(0, 0.08, 1, 1))
    fig.savefig(out, facecolor="white")
    plt.close(fig)
    return m


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--data", required=True)
    ap.add_argument("--gtfs", required=True, help="one static zip, for stop "
                    "coordinates and shapes")
    ap.add_argument("--out-prefix", default="out/paper")
    ap.add_argument("--beta1", type=float,
                    help="skip the refit and use this slope")
    args = ap.parse_args()

    df = pd.read_csv(args.data, dtype={"route_id": str, "stop_id": str})
    beta1 = args.beta1 if args.beta1 is not None else fitted_beta1(df)
    print(f"beta1 {beta1:+.3f} s/stop")
    figure1(df, beta1, f"{args.out_prefix}_fig1_deviation_by_stop.png")
    m = figure2(df, args.gtfs, f"{args.out_prefix}_fig2_stop_map.png")
    print(f"written: {args.out_prefix}_fig1_deviation_by_stop.png")
    print(f"written: {args.out_prefix}_fig2_stop_map.png  "
          f"({len(m)} stops, {m.groupby('route_id').size().to_dict()})")
    return 0


if __name__ == "__main__":
    sys.exit(main())
