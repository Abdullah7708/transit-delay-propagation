# Model results (milestone 18)

*Delay Propagation in Public Transit: A Longitudinal Study of Schedule
Adherence Using Real-Time Feed Data.* Sections 5–7 of
`model_specification.md`, run on the closed dataset described in
`descriptive_results.md`.

Run on 23 November 2026 with the code at the `model-frozen` tag
(`analyze.py`, `export_dataset.py`, `add_covariates.py` unchanged since).
Numbers are copied from the script output; rerun the commands at the end
to regenerate them. Sections 1–4 are the pre-registered analysis.
Section 5 is **exploratory** and is labelled that way in the paper.

---

## 1. Primary model (H1)

`deviation_s ~ stop_sequence + headway_s + C(tod_block) + C(day_type)`,
random intercept per run. REML, Powell: **converged**, so the Nelder–Mead
refit in section 5 of the specification was not needed.

549,688 stop-times in 23,593 runs (554,048 kept, less 4,360 with no
headway).

| Term | Estimate | SE | 95% CI | *p* |
|---|---:|---:|---|---:|
| **Stop position (β₁), s/stop** | **−0.260** | 0.020 | −0.299 to −0.221 | 5.0e-39 |
| Headway, s per s | −0.043 | 0.009 | −0.062 to −0.025 | 3.7e-6 |
| Night (vs AM peak), s | −19.8 | 2.1 | −24.0 to −15.7 | 5.1e-21 |
| Midday | +0.9 | 2.0 | −3.0 to +4.9 | 0.65 |
| PM peak | +11.9 | 2.4 | +7.2 to +16.6 | 8.4e-7 |
| Evening | −9.7 | 2.6 | −14.7 to −4.7 | 1.5e-4 |
| Weekend (vs weekday), s | −12.8 | 5.2 | −22.9 to −2.7 | 0.013 |
| Intercept, s | +195.6 | 4.8 | | |

Run-intercept SD 282.5 s; residual SD 99.8 s; intra-run correlation
0.889.

### Against the pre-registered criteria

| Criterion | Threshold | Result | |
|---|---|---|---|
| Minimum effect | \|β̂₁\| ≥ 2.0 s/stop | 0.260 | **FAIL** |
| Significance | *p* < 0.05 | 5.0e-39 | PASS |
| Precision | 1.96·SE ≤ 1.0 | 0.039 | PASS (but see 4.4) |
| Marginal R² | ≥ 0.10 | 0.004 | **FAIL** |
| Conditional R² | ≥ 0.30 | 0.890 | PASS |

**H1 is not supported.** The slope is significant and **negative**:
deviation falls slightly with stop position once each run's own level is
taken out. The specification says a significant negative β̂₁ "contradicts
H1 and is reported as such" (section 6). At 0.26 s/stop it is also
operationally negligible: about 6 s over route 111's 25 positions.

The marginal R² of 0.004 means stop position, headway, time of day and
day type together explain almost none of the variation. The run explains
most of it (conditional R² 0.890). Whether a stop-time is late depends
mostly on which run it belongs to, not where on the route it is. That
fits the flat-profile reading the specification allowed for (section 2):
delay set at particular places, chiefly before or at the start of the
run, not accumulated stop by stop. By the specification, the model is
not extended in search of fit; the paper names the unobserved sources
instead (departure lateness from the terminal, the previous trip's
lateness on the same vehicle, traffic and boarding, none of which the
feed records).

## 2. Secondary model (H2)

The primary model plus stop position × headway. **Converged.**

| Term | Estimate | SE | 95% CI | *p* |
|---|---:|---:|---|---:|
| Stop position, at headway 0 | −1.164 | 0.049 | −1.260 to −1.068 | 5.4e-125 |
| **Stop position × headway (β₃)** | **+0.001777** | 0.000088 | +0.001604 to +0.001949 | 7.3e-91 |

**H2 is supported:** β₃ ≠ 0, *p* = 7.3e-91. It is positive: delay
builds along the route more (or falls less) on less frequent service.
There was no effect-size threshold for β₃.

What it means in s/stop, from −1.164 + 0.001777 × headway:

| Headway | Slope (s/stop) | Where it falls |
|---|---:|---|
| 4 min | −0.74 | route 111, 10th percentile |
| 8 min | −0.31 | route 111, median |
| 10 min | −0.10 | route 32, median |
| **10.9 min** | **0** | |
| 15 min | +0.44 | route 32, 90th percentile and maximum |
| 30 min | +2.03 | route 111, maximum (rare) |

Between each route's 10th and 90th percentile of headway, the slope
stays between −0.74 and +0.44 s/stop.
Only the least frequent route 111 trips reach 2 s/stop, at the edge of
the data. The sign is the opposite of the provisional week-1 estimate
(−0.00115), which the specification recorded before this run.

## 3. Sensitivity analyses (section 7)

Each reruns the whole of section 5 on a rebuilt dataset. All fits
converged.

| | Rows kept | β₁ (95% CI) | *p* | Marg. / cond. R² | β₃ |
|---|---:|---|---:|---|---:|
| **Primary** | 554,048 | −0.260 (−0.299 to −0.221) | 5.0e-39 | 0.004 / 0.890 | +0.00178 |
| S1, not-observed rule off | 562,026 | −0.329 (−0.369 to −0.289) | 5.1e-58 | 0.003 / 0.894 | +0.00150 |
| S2, stalled vehicles kept | 554,072 | −0.229 (−0.268 to −0.190) | 1.6e-30 | 0.004 / 0.889 | +0.00173 |

Neither changes a conclusion. Every threshold gets the same PASS or FAIL
in all three. S1 adds 7,978 stop-times and moves β₁ further from zero.
S2 adds only 24, because the stalled code (301) was almost never issued
on these routes (22 stop-times in the whole window).

## 4. Diagnostics

`out/m18_diagnostics.png` and `out/m18_diagnostics.txt`, from
`diagnostics.py`. That script refits the same models using `analyze.py`'s
own constants and reproduces its numbers exactly.

### 4.1 The straight line in stop position does not fit well (panel c)

Mean residuals by position are not near zero, and both routes show
the same arch:
- **Early positions:** below the line, clearly so on route 32 (−30 to
  −68 s at positions 2–8). On route 111 they are near zero (−26 to +19 s).
- **Middle positions:** above it on both routes, mostly +15 to +57 s at
  positions 9–20.
- **Approaching position 25:** below it again. Route 111 falls to −49 to
  −125 s at positions 22–25; route 32 to −32 to −58 s at 23–24.

The profile rises for about two thirds of the route and then falls. A
single slope averages that into roughly zero. This is the main reason β₁
is small. It is consistent with schedule recovery time before the
terminal, the reading `descriptive_results.md` already gave for route
111. Check the timetable before stating it as the cause.

Position 1 is far below the line on both routes: −102 s on route 111 and
−279 s on route 32. It holds only about 145 observations per route.

### 4.2 Residuals are heavy-tailed, and their spread grows with the fitted value (panels a, b)

- **Shape:** skew −0.49 and excess kurtosis 20. 0.30% of residuals lie
  beyond 5 SD, against 0.0001% under normality.
- **Spread:** the residual SD is lowest in the middle fitted-value
  deciles (74–77 s), 111 s in the bottom decile and 148 s in the top. It
  is similar on the two routes (96 and 100 s).
- **Effect on the results:** with 550,000 rows the slope estimate is
  still unbiased, but the model-based standard errors assume normal,
  constant-variance, independent errors within a run.

### 4.3 Run intercepts are right-skewed (panels b, d)

SD 282 s, skew +2.9. A small share of runs are very late from their
first observed stop. These are what the intra-run correlation of 0.89
captures.

### 4.4 The confidence interval understates the real uncertainty

The precision criterion passes (half-width 0.039 s/stop), but only
formally. Successive stops of one run share more than their intercept:
the lag-1 autocorrelation of residuals between consecutive observed
stops of the same run is **0.805** (526,095 pairs), where the model
assumes 0. The weekly refits in section 5
spread from −2.06 to +0.94 s/stop, about 75 times the CI's half-width.
The paper should say that the interval is conditional on the model and
that the true sampling uncertainty is larger.

### 4.5 The route 32 composition, reported beside β₁

As decided in milestone 17, no re-specification.
- **The rows:** route 32 positions 26–42 come from 130 runs on the
  longer pattern: 1,193 rows, 0.22% of the model's rows.
- **Their weight:** they carry 1.8% of the spread in stop position
  (Σ(s − s̄)²), which is roughly their share of the information on β₁.
- **Their influence:** without them, β₁ is −0.311 (section 5,
  exploratory), against −0.260 with them. They do not drive the result.

## 5. Exploratory: is the slope stable? (not pre-registered)

The frozen primary model refitted on subsets, using
`exploratory_splits.py`. None of this enters the decision in section 1.

| Subset | Runs | β₁ (95% CI) |
|---|---:|---|
| Week 1, 7–13 Oct | 3,637 | +0.940 (+0.842 to +1.039) |
| Week 2, 14–20 Oct | 4,168 | +0.128 (+0.037 to +0.220) |
| Week 3, 21–27 Oct | 4,150 | −0.623 (−0.713 to −0.533) |
| Week 4, 28 Oct–3 Nov | 4,097 | +0.058 (−0.040 to +0.156) |
| Week 5, 4–10 Nov | 4,065 | −0.139 (−0.232 to −0.047) |
| Week 6, 11–16 Nov | 3,476 | −2.055 (−2.156 to −1.954) |
| **Route 111 only** | 13,134 | **−2.238** (−2.290 to −2.185) |
| **Route 32 only** | 10,459 | **+1.919** (+1.862 to +1.976) |
| Without route 32 positions 26+ | 23,593 | −0.311 (−0.350 to −0.272) |

- **The two routes disagree.** On route 111, deviation falls by about
  2.2 s per stop. On route 32 it rises by about 1.9 s per stop. Neither
  reaches the 2 s threshold with any margin: route 111's slope goes the
  wrong way, and route 32's CI sits below 2.0. The pooled β₁ is a
  weighted average of two opposite patterns. The specification has no
  route × position term, and it is not added here. Report this as the
  main exploratory finding.
- **The weeks disagree too.** The slope wanders from +0.94 to −2.06 with
  no trend until week 6. Week 6 (11–16 Nov) includes the 11 Nov holiday
  and the timetable saved on 14 Nov. Its cause is not established, and
  the paper should not guess.
- **Week 1 here, +0.940, differs from the provisional +1.343** recorded
  in the specification. That figure came from the store backup of
  13 October, taken part-way through that service date, with a smaller
  set of runs (3,228). The two are not expected to match. Both are
  positive.

## 6. Figures

- `out/m18_deviation_by_stop.png`: from `analyze.py --figures` (frozen).
  It pools both routes, so route 32's long-pattern positions 26–42
  dominate the right half. For the paper and poster, use the per-route
  `out/desc_deviation_by_stop.png` from milestone 17, with the fitted
  β₁ stated in the caption.
- `out/m18_diagnostics.png`: four panels (residuals against fitted,
  Q-Q, mean residual by position per route, run intercepts). Panel c is
  the one worth putting in the paper.

## 7. Summary for the paper

> Contrary to H1, signed deviation did not increase with stop position.
> The primary model estimated β₁ = −0.26 s per stop position (95% CI
> −0.30 to −0.22, *p* < 0.001), statistically significant but below the
> pre-registered 2 s threshold and of the opposite sign. Fixed effects
> explained 0.4% of the variance (marginal R² = 0.004) and the run
> intercepts a further 88.6% (conditional R² = 0.890): delay depended
> mostly on the run, not on where along the route it was observed. The
> stop-position × headway interaction was positive (β₃ = 0.0018,
> *p* < 0.001), so the slope was steeper on less frequent service,
> crossing zero at a headway of about 11 minutes. Both pre-declared
> sensitivity analyses gave the same conclusions.

---

## Reproducing it

From the dataset built in `descriptive_results.md`:

```bash
python analyze.py --data out/deviations_full.csv --figures --out-prefix out/m18
python diagnostics.py --data out/deviations_full.csv --out-prefix out/m18
python exploratory_splits.py --data out/deviations_full.csv

# S1 and S2: rebuild, then the same two commands with --out-prefix out/s1/m18 etc.
python export_dataset.py --db feed_window.db --gtfs backups/static/ \
       --routes 111 32 --keep-unobserved --out out/s1/deviations.csv
python export_dataset.py --db feed_window.db --gtfs backups/static/ \
       --routes 111 32 --keep-stalled --out out/s2/deviations.csv
python add_covariates.py --data out/s1/deviations.csv --gtfs backups/static/ \
       --routes 111 32 --out out/s1/deviations_full.csv    # and s2
```

Each model fit takes under a minute on the Mac. Each rebuild takes about
35 minutes.
