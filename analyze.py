#!/usr/bin/env python3
"""
STEP 4 - ANALYSIS
Capstone: Delay Propagation in Public Transit

Runs the analysis plan from the proposal (Table 3) and checks the result
against the four pre-registered thresholds (Table 4).

  Primary   : deviation_s ~ stop_sequence + headway_s + C(tod_block)
                            + C(day_type),   random intercept per run
  Secondary : the same, plus the stop_sequence x headway_s interaction

WHAT A "TRIP" IS
----------------
The plan gives random intercepts for trip because "stop observations nest
within trips": the unit is one bus making one trip on one day, a RUN.
MBTA trip_ids name a timetable slot and repeat on every day it operates
(week 1: 2,625 trip_ids, 3,228 runs), so the intercept is keyed on
service_date + trip_id. The simulator this script was validated on gives
every run its own trip_id, so there the two are the same.

The plan also names a random intercept for route. Two routes cannot
support a variance estimate, and it is not needed: every run belongs to
one route, so each run's intercept already carries its route's level, and
that variance stays on the random side of the R-squared split, where the
plan put it. State this in the methods as a departure from the plan's
wording.

COVARIATES
----------
From add_covariates.py. Rows missing one are dropped from both models and
counted; a covariate with only one value in the data is left out and
named. Without the columns the script still fits the bare model (the
simulator check does), but says that it is not the pre-registered one.

OPTIMIZER NOTE
--------------
statsmodels' default (lbfgs) collapses the random-effects variance to zero
on this design - verified on simulated data where the true group variance
was 900 and lbfgs returned 0 while powell/nm/cg returned ~850. The slope is
unaffected but the variance components and conditional R-squared are not,
so this script uses powell and reports convergence explicitly. Do not
switch back to the default without re-checking against simulate.py.

Usage:
    python analyze.py --data deviations.csv
    python analyze.py --data deviations.csv --figures
"""
import argparse
import sys
import warnings

import numpy as np
import pandas as pd
import statsmodels.formula.api as smf

warnings.filterwarnings("ignore")

# Pre-registered thresholds (proposal, "What Accuracy Is Expected?")
MIN_EFFECT = 2.0        # s per stop position
ALPHA = 0.05
MAX_CI_HALFWIDTH = 1.0  # s per stop
MIN_MARGINAL_R2 = 0.10
MIN_CONDITIONAL_R2 = 0.30

OPTIMIZER = "powell"

# Fixed covariates named in the plan: column -> formula term
COVARIATES = {"headway_s": "headway_s", "tod_block": "C(tod_block)",
              "day_type": "C(day_type)"}


def r_squared(fit, df, fixed_terms):
    """Nakagawa & Schielzeth marginal and conditional R-squared."""
    pred_fixed = fit.predict(df)
    var_f = np.var(pred_fixed, ddof=0)
    var_r = float(np.sum(np.diag(fit.cov_re))) if fit.cov_re.size else 0.0
    var_e = float(fit.scale)
    total = var_f + var_r + var_e
    if total <= 0:
        return float("nan"), float("nan")
    return var_f / total, (var_f + var_r) / total


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--data", default="deviations.csv")
    ap.add_argument("--figures", action="store_true")
    ap.add_argument("--out-prefix", default="fig")
    args = ap.parse_args()

    df = pd.read_csv(args.data)
    need = {"deviation_s", "stop_sequence", "service_date", "trip_id", "route_id"}
    missing = need - set(df.columns)
    if missing:
        print(f"missing columns: {sorted(missing)}", file=sys.stderr)
        return 1
    df["run"] = df.service_date.astype(str) + "_" + df.trip_id.astype(str)

    print("=" * 64)
    print("DATASET")
    print("=" * 64)
    print(f"  observations   : {len(df):,}")
    print(f"  runs           : {df.run.nunique():,}  "
          f"({df.trip_id.nunique():,} distinct trip_ids)")
    print(f"  routes         : {df.route_id.nunique()}  ({', '.join(map(str, df.route_id.unique()[:6]))})")
    print(f"  stop positions : 1 to {df.stop_sequence.max()}")
    print(f"  deviation      : mean {df.deviation_s.mean():+.1f}s  "
          f"median {df.deviation_s.median():+.1f}s  sd {df.deviation_s.std():.1f}s")
    early = (df.deviation_s < -60).mean()
    ontime = df.deviation_s.between(-60, 300).mean()
    late = (df.deviation_s > 300).mean()
    print(f"  early <-1min   : {100*early:5.1f}%")
    print(f"  on time        : {100*ontime:5.1f}%   (-1 to +5 min)")
    print(f"  late >+5min    : {100*late:5.1f}%")

    present = [c for c in COVARIATES if c in df.columns]
    md = df.dropna(subset=present)
    terms = [COVARIATES[c] for c in present if md[c].nunique() > 1]
    rhs = " + ".join(["stop_sequence"] + terms)
    print("\n" + "=" * 64)
    print("COVARIATES")
    print("=" * 64)
    if not present:
        print("  none in the data: this is NOT the pre-registered model.")
        print("  Run add_covariates.py first.")
    for c in present:
        if COVARIATES[c] not in terms:
            print(f"  {c:<15}: one value in the data, left out")
    if len(md) < len(df):
        print(f"  {len(df) - len(md):,} rows dropped from both models for a missing "
              f"covariate (no headway: first trip of a service group)")
    print(f"  in the models  : {', '.join(terms) or 'none'}")

    print("\n" + "=" * 64)
    print(f"PRIMARY MODEL   deviation_s ~ {rhs}  (1 | run)")
    print("=" * 64)
    m = smf.mixedlm(f"deviation_s ~ {rhs}", md,
                    groups=md["run"]).fit(method=OPTIMIZER, reml=True)
    b = m.params["stop_sequence"]
    se = m.bse["stop_sequence"]
    lo, hi = b - 1.96 * se, b + 1.96 * se
    p = m.pvalues["stop_sequence"]
    gvar = float(m.cov_re.iloc[0, 0]) if m.cov_re.size else 0.0
    mr2, cr2 = r_squared(m, md, ["stop_sequence"])

    print(f"  slope          : {b:+.3f} s per stop position")
    print(f"  95% CI         : {lo:+.3f} to {hi:+.3f}   (half-width {1.96*se:.3f})")
    print(f"  p-value        : {p:.3e}")
    print(f"  group variance : {gvar:,.1f}   residual variance: {m.scale:,.1f}")
    print(f"  marginal R2    : {mr2:.3f}")
    print(f"  conditional R2 : {cr2:.3f}")
    print(f"  converged      : {m.converged}")
    print(f"\n  Across a {int(df.stop_sequence.max())}-stop route this accumulates to "
          f"{b*df.stop_sequence.max():+.0f}s end to end.")

    print("\n" + "=" * 64)
    print("PRE-REGISTERED THRESHOLDS")
    print("=" * 64)
    checks = [
        ("minimum detectable effect >= 2.0 s/stop", abs(b) >= MIN_EFFECT,
         f"{abs(b):.3f}"),
        (f"significance at alpha = {ALPHA}", p < ALPHA, f"p={p:.2e}"),
        (f"CI half-width <= {MAX_CI_HALFWIDTH} s/stop",
         1.96 * se <= MAX_CI_HALFWIDTH, f"{1.96*se:.3f}"),
        (f"marginal R2 >= {MIN_MARGINAL_R2}", mr2 >= MIN_MARGINAL_R2, f"{mr2:.3f}"),
        (f"conditional R2 >= {MIN_CONDITIONAL_R2}", cr2 >= MIN_CONDITIONAL_R2,
         f"{cr2:.3f}"),
    ]
    for label, passed, val in checks:
        print(f"  [{'PASS' if passed else 'FAIL'}]  {label:<42} {val}")

    if not checks[0][1]:
        print("\n  Effect below the operational threshold: report as")
        print("  statistically present but operationally negligible.")
    if not checks[1][1]:
        print("\n  NULL RESULT. Report as found. Do not re-specify.")

    if "headway_s" in terms:
        print("\n" + "=" * 64)
        print("SECONDARY MODEL   + stop_sequence x headway_s")
        print("=" * 64)
        m2 = smf.mixedlm(f"deviation_s ~ {rhs} + stop_sequence:headway_s", md,
                         groups=md["run"]).fit(method=OPTIMIZER, reml=True)
        term = "stop_sequence:headway_s"
        if term in m2.params:
            print(f"  interaction    : {m2.params[term]:+.5f}  "
                  f"p={m2.pvalues[term]:.3e}")
            print("  Positive means propagation is stronger on lower-frequency")
            print("  service; negative means stronger on high-frequency service.")
    elif "headway_s" in present:
        print("\n  (secondary model skipped: headway_s has one value)")
    else:
        print("\n  (secondary model skipped: no headway_s column yet)")

    if args.figures:
        import matplotlib
        matplotlib.use("Agg")
        import matplotlib.pyplot as plt

        g = df.groupby("stop_sequence").deviation_s.agg(["mean", "sem", "count"])
        fig, ax = plt.subplots(figsize=(9, 5), dpi=160)
        ax.axhline(0, color="#999", lw=0.8, zorder=1)
        ax.fill_between(g.index, g["mean"] - 1.96 * g["sem"],
                        g["mean"] + 1.96 * g["sem"],
                        color="#2E75B6", alpha=0.22, zorder=2,
                        label="95% CI of mean")
        ax.plot(g.index, g["mean"], color="#1F3864", lw=1.8, zorder=3,
                label="mean deviation")
        # anchored at the means: with covariates the Intercept sits at
        # headway 0 and the reference levels, far from the data
        xs = np.array([df.stop_sequence.min(), df.stop_sequence.max()])
        x0, y0 = md.stop_sequence.mean(), md.deviation_s.mean()
        ax.plot(xs, y0 + b * (xs - x0), "--", color="#BA7517",
                lw=1.5, zorder=4, label=f"fitted slope {b:+.2f} s/stop")
        ax.set_xlabel("Stop sequence position along route")
        ax.set_ylabel("Signed schedule deviation (seconds)")
        ax.set_title("Schedule deviation by position along route")
        ax.legend(frameon=False, fontsize=9)
        ax.spines[["top", "right"]].set_visible(False)
        fig.tight_layout()
        out = f"{args.out_prefix}_deviation_by_stop.png"
        fig.savefig(out, facecolor="white")
        print(f"\n  figure written: {out}")
        print("  (the route map figure needs stop lat/lon from the static GTFS "
              "stops.txt; add once routes are selected)")

    return 0


if __name__ == "__main__":
    sys.exit(main())
