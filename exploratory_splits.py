#!/usr/bin/env python3
"""
EXPLORATORY (milestone 18): the frozen primary model refitted on subsets.

Not part of the specification and not used for any decision. It answers
two questions the pooled slope raises: is it stable from week to week,
and do the two routes agree? Each fit is the frozen primary model, built
by diagnostics.build from analyze.py's own constants, on one subset.

Usage:
    python exploratory_splits.py --data out/deviations_full.csv
"""
import argparse
import sys
import warnings

import pandas as pd
import statsmodels.formula.api as smf

from analyze import OPTIMIZER
from diagnostics import build

warnings.filterwarnings("ignore")

START = pd.Timestamp("2026-10-07")      # first service date of the window
LONG_FROM = 26                          # route 32's long-pattern positions


def fit(sub, rhs, label):
    m = smf.mixedlm(f"deviation_s ~ {rhs}", sub,
                    groups=sub["run"]).fit(method=OPTIMIZER, reml=True)
    b, se = m.params["stop_sequence"], m.bse["stop_sequence"]
    print(f"  {label:<28} runs {sub.run.nunique():>6,}  beta1 {b:+.3f}  "
          f"95% CI {b - 1.96 * se:+.3f} to {b + 1.96 * se:+.3f}  "
          f"converged {m.converged}", flush=True)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--data", required=True)
    args = ap.parse_args()

    md, rhs = build(pd.read_csv(args.data, dtype={"route_id": str}))
    day = pd.to_datetime(md.service_date.astype(str))
    md["week"] = (day - START).dt.days // 7 + 1

    print("EXPLORATORY: frozen primary model on subsets")
    for w, sub in md.groupby("week"):
        d = day[sub.index]
        fit(sub, rhs, f"week {w} ({d.min():%d %b}-{d.max():%d %b})")
    for r, sub in md.groupby("route_id"):
        fit(sub, rhs, f"route {r}")
    long_ = (md.route_id == "32") & (md.stop_sequence >= LONG_FROM)
    fit(md[~long_], rhs, f"without route 32 pos {LONG_FROM}+")
    return 0


if __name__ == "__main__":
    sys.exit(main())
