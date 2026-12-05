#!/usr/bin/env python3
"""
Residual diagnostics for the frozen models (milestone 18).

analyze.py is frozen at the `model-frozen` tag and prints the results and
the threshold checks, but not the full coefficient tables, the secondary
model's convergence, or anything about residuals. This script refits the
same models, built from analyze.py's own constants so the formula cannot
drift, and reports what a reader needs to judge the fit:

  - full fixed-effect tables, variance components, R-squared, convergence
    for the primary and secondary models
  - residuals: spread, skew, tails, and mean residual by stop position per
    route (is a straight line in stop position adequate?)
  - run intercepts: their distribution (are they roughly normal?)
  - composition: how much of stop_sequence's spread, and so of the weight
    on the slope, comes from route 32's long-pattern positions 26-42

It fits nothing that the specification does not name. --method nm is the
specification's refit when a Powell fit reports converged = False
(model_specification.md, section 5).

Usage:
    python diagnostics.py --data out/deviations_full.csv --out-prefix out/m18
    python diagnostics.py --data ... --method nm      # the spec's refit
"""
import argparse
import sys
import time
import warnings

import numpy as np
import pandas as pd
import statsmodels.formula.api as smf
from scipy import stats

from analyze import COVARIATES, OPTIMIZER, r_squared

warnings.filterwarnings("ignore")

LONG_FROM = 26          # route 32 positions only its long pattern reaches
ROUTE_COLOR = {"111": "#2a78d6", "32": "#eb6834"}   # validated pair, light
INK, MUTED, GRID = "#1f1f1d", "#6b6a64", "#e4e3de"


def build(df):
    """The model frame and right-hand side exactly as analyze.py builds them."""
    df["run"] = df.service_date.astype(str) + "_" + df.trip_id.astype(str)
    present = [c for c in COVARIATES if c in df.columns]
    md = df.dropna(subset=present).copy()
    terms = [COVARIATES[c] for c in present if md[c].nunique() > 1]
    return md, " + ".join(["stop_sequence"] + terms)


def table(fit):
    ci = fit.conf_int()
    t = pd.DataFrame({"coef": fit.params, "se": fit.bse, "z": fit.tvalues,
                      "p": fit.pvalues, "ci_lo": ci[0], "ci_hi": ci[1]})
    return t.drop(index=[i for i in t.index if i.endswith(" Var")],
                  errors="ignore")


def fit_model(name, formula, md, method, out):
    t0 = time.time()
    m = smf.mixedlm(formula, md, groups=md["run"]).fit(method=method, reml=True)
    mr2, cr2 = r_squared(m, md, None)
    gvar = float(m.cov_re.iloc[0, 0]) if m.cov_re.size else 0.0
    out.append(f"\n{'=' * 72}\n{name.upper()}   {formula}   (1 | run)\n"
               f"method={method}  REML  converged={m.converged}  "
               f"fit {time.time() - t0:,.0f} s\n{'=' * 72}")
    with pd.option_context("display.width", 120, "display.float_format",
                           lambda v: f"{v:,.5g}"):
        out.append(table(m).to_string())
    out.append(f"\n  run-intercept variance  {gvar:,.1f}  (sd {gvar ** .5:,.1f} s)")
    out.append(f"  residual variance       {m.scale:,.1f}  (sd {m.scale ** .5:,.1f} s)")
    out.append(f"  ICC                     {gvar / (gvar + m.scale):.3f}")
    out.append(f"  marginal R2             {mr2:.4f}")
    out.append(f"  conditional R2          {cr2:.4f}")
    out.append(f"  log-likelihood (REML)   {m.llf:,.1f}")
    return m


def residual_report(m, md, out):
    md = md.assign(fitted=m.fittedvalues, resid=m.resid)
    r = md.resid
    sd = r.std()
    out.append(f"\n{'=' * 72}\nPRIMARY MODEL: RESIDUALS (conditional: y - fixed - run intercept)\n{'=' * 72}")
    out.append(f"  n {len(r):,}   mean {r.mean():+.2f}   sd {sd:.1f}   "
               f"skew {stats.skew(r):+.2f}   excess kurtosis {stats.kurtosis(r):.1f}")
    for k in (3, 5):
        out.append(f"  |resid| > {k} sd : {(r.abs() > k * sd).mean() * 100:.2f}%  "
                   f"(normal: {2 * stats.norm.sf(k) * 100:.4f}%)")
    q = r.quantile([.01, .05, .25, .5, .75, .95, .99])
    out.append("  quantiles      : " + "  ".join(f"p{int(i * 100)} {v:+.0f}"
                                                 for i, v in q.items()))

    # does the straight line in stop position leave a pattern?
    out.append("\n  Mean residual by stop position (s); a straight line fits if "
               "these hover near 0")
    g = (md.groupby(["route_id", "stop_sequence"]).resid
         .agg(["mean", "count"]).reset_index())
    for route, gr in g.groupby("route_id"):
        gr = gr[gr["count"] >= 50]
        cells = "  ".join(f"{int(s)}:{v:+.0f}" for s, v in
                          zip(gr.stop_sequence, gr["mean"]))
        out.append(f"  route {route}: {cells}")

    # heteroscedasticity: residual spread by fitted-value decile
    dec = pd.qcut(md.fitted, 10, labels=False, duplicates="drop")
    sp = md.groupby(dec).agg(fit=("fitted", "mean"), sd=("resid", "std"))
    out.append("\n  Residual sd by fitted-value decile: " +
               "  ".join(f"{f:+.0f}->{s:.0f}" for f, s in zip(sp.fit, sp.sd)))
    sr = md.groupby("route_id").resid.std()
    out.append("  Residual sd by route: " +
               "  ".join(f"{k} {v:.0f}" for k, v in sr.items()))

    # the model treats a run's residuals as independent once its intercept
    # is removed; neighbouring stops of one run say whether that holds
    srt = md.sort_values(["run", "stop_sequence"])
    prev = srt.groupby("run").resid.shift(1)
    ok = prev.notna()
    rho = np.corrcoef(srt.resid[ok], prev[ok])[0, 1]
    out.append(f"  Lag-1 autocorrelation of residuals within runs (consecutive "
               f"observed stops, {ok.sum():,} pairs): {rho:.3f}  (model assumes 0)")

    re = pd.Series({k: float(v.iloc[0]) for k, v in m.random_effects.items()})
    out.append(f"\n  Run intercepts (BLUPs): n {len(re):,}  sd {re.std():.1f}  "
               f"skew {stats.skew(re):+.2f}  excess kurtosis {stats.kurtosis(re):.1f}")
    return md, re


def composition(md, b1, out):
    s = md.stop_sequence
    dev2 = (s - s.mean()) ** 2
    long_ = (md.route_id.astype(str) == "32") & (s >= LONG_FROM)
    out.append(f"\n{'=' * 72}\nCOMPOSITION BESIDE BETA1 (descriptive; no refit)\n{'=' * 72}")
    out.append(f"  route 32, positions {LONG_FROM}+ : {long_.sum():,} rows "
               f"({long_.mean() * 100:.2f}% of the model rows), "
               f"{md.loc[long_, 'run'].nunique():,} runs")
    out.append(f"  their share of sum (s - mean s)^2 : "
               f"{dev2[long_].sum() / dev2.sum() * 100:.1f}%")
    out.append("  For a slope the weight of a row grows with (s - mean s)^2, so")
    out.append("  this is how much of the information on beta1 those rows carry.")
    out.append(f"  beta1 = {b1:+.3f} s/stop")


def figure(md, re, prefix):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    plt.rcParams.update({"font.size": 9, "axes.edgecolor": MUTED,
                         "axes.labelcolor": INK, "xtick.color": MUTED,
                         "ytick.color": MUTED, "axes.titlesize": 10,
                         "axes.titleweight": "bold"})
    fig, ax = plt.subplots(2, 2, figsize=(11, 8.5), dpi=160)
    for a in ax.flat:
        a.spines[["top", "right"]].set_visible(False)
        a.grid(color=GRID, lw=0.6)
        a.set_axisbelow(True)

    # (a) residuals against fitted
    a = ax[0, 0]
    hb = a.hexbin(md.fitted, md.resid, gridsize=80, bins="log", cmap="Blues",
                  mincnt=1, linewidths=0)
    a.axhline(0, color=INK, lw=0.8)
    a.set(xlabel="Fitted value (s)", ylabel="Residual (s)",
          title="a. Residuals against fitted values")
    fig.colorbar(hb, ax=a, label="Rows (log scale)", shrink=0.85)

    # (b) normal Q-Q of residuals, standardised
    a = ax[0, 1]
    p = np.linspace(0.0005, 0.9995, 1000)
    z = (md.resid - md.resid.mean()) / md.resid.std()
    a.plot(stats.norm.ppf(p), np.quantile(z, p), ".", ms=3, color="#2a78d6",
           label="Residuals")
    zr = (re - re.mean()) / re.std()
    a.plot(stats.norm.ppf(p), np.quantile(zr, p), ".", ms=3, color="#eb6834",
           label="Run intercepts")
    lim = [-4, 4]
    a.plot(lim, lim, color=INK, lw=0.8, label="Normal")
    a.set(xlabel="Normal quantile", ylabel="Sample quantile (sd units)",
          title="b. Normal Q-Q plot")
    a.legend(frameon=False, loc="upper left")

    # (c) mean residual by stop position, per route
    a = ax[1, 0]
    a.axhline(0, color=INK, lw=0.8)
    g = (md.groupby(["route_id", "stop_sequence"]).resid
         .agg(["mean", "sem", "count"]).reset_index())
    for route, gr in g.groupby("route_id"):
        gr = gr[gr["count"] >= 50]
        c = ROUTE_COLOR.get(str(route), MUTED)
        a.fill_between(gr.stop_sequence, gr["mean"] - 1.96 * gr["sem"],
                       gr["mean"] + 1.96 * gr["sem"], color=c, alpha=0.18, lw=0)
        a.plot(gr.stop_sequence, gr["mean"], color=c, lw=2, marker="o", ms=3,
               label=f"Route {route}")
        last = gr.iloc[-1]
        a.annotate(f"Route {route}", (last.stop_sequence, last["mean"]),
                   xytext=(4, 0), textcoords="offset points", color=INK,
                   va="center", fontsize=8)
    a.axvspan(LONG_FROM - 0.5, g.stop_sequence.max() + 0.5, color=GRID,
              alpha=0.5, lw=0)
    a.text(LONG_FROM, a.get_ylim()[1], " route 32 long pattern\n ~1% of runs",
           va="top", fontsize=8, color=MUTED)
    a.set(xlabel="Stop position", ylabel="Mean residual (s), 95% CI",
          title="c. Mean residual by stop position")
    a.legend(frameon=False, loc="lower left")

    # (d) run intercepts
    a = ax[1, 1]
    a.hist(re, bins=120, color="#2a78d6", edgecolor="white", linewidth=0.3)
    a.set(xlabel="Run intercept (s)", ylabel="Runs",
          title="d. Distribution of run intercepts")

    fig.suptitle("Primary model diagnostics", fontsize=12, fontweight="bold",
                 color=INK, x=0.01, ha="left")
    fig.tight_layout()
    out = f"{prefix}_diagnostics.png"
    fig.savefig(out, facecolor="white")
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--data", required=True)
    ap.add_argument("--out-prefix", default="out/m18")
    ap.add_argument("--method", default=OPTIMIZER,
                    help=f"default {OPTIMIZER}; nm is the specification's refit")
    ap.add_argument("--no-figure", action="store_true")
    args = ap.parse_args()

    df = pd.read_csv(args.data, dtype={"route_id": str})
    md, rhs = build(df)
    out = [f"data {args.data}: {len(df):,} rows, {len(md):,} in the models, "
           f"{md.run.nunique():,} runs"]

    prim = fit_model("primary", f"deviation_s ~ {rhs}", md, args.method, out)
    print("\n".join(out), flush=True)
    shown = len(out)
    md2, re = residual_report(prim, md, out)
    composition(md, prim.params["stop_sequence"], out)
    if "headway_s" in rhs:
        fit_model("secondary", f"deviation_s ~ {rhs} + stop_sequence:headway_s",
                  md, args.method, out)

    suffix = "" if args.method == OPTIMIZER else f"_{args.method}"
    txt = f"{args.out_prefix}_diagnostics{suffix}.txt"
    with open(txt, "w") as f:
        f.write("\n".join(out) + "\n")
    print("\n".join(out[shown:]))
    print(f"\nwritten: {txt}")
    if not args.no_figure:
        print(f"written: {figure(md2, re, args.out_prefix + suffix)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
