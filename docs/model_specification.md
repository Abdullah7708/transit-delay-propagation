# Model specification — fixed before the full analysis

*Delay Propagation in Public Transit: A Longitudinal Study of Schedule
Adherence Using Real-Time Feed Data.* Milestone 15.

**Fixed on 9 November 2026**, before the full dataset is built.
Collection runs until 16 November 2026. This file and the code it names
are frozen at the commit tagged `model-frozen`.

After this date the specification does not change. Any later change is
reported in the paper as a deviation from this document, with its date
and reason. Any analysis not described here is exploratory and is
labelled that way in the paper (proposal, "What if the Analysis doesn't
work?").

---

## 1. What had been seen before fixing it

Stating this is part of the integrity claim.

- **Week 1 only.** Data from 7–13 October was built and fitted to test
  the code (milestones 12 and 14). No model has been fitted to data after
  13 October.
- **The not-observed limit (120 s, section 4)** was set on 26 October
  from week-1 *timing* distributions, before any slope was fitted with
  it.
- **The model was aligned with the signed plan on 26 October.** Until
  then the code fitted `deviation_s ~ stop_sequence` with an intercept
  per `trip_id` and no covariates, and week-1 slopes from that bare
  model had been computed. The change, to the plan's covariates and an
  intercept per run (section 5), was made to match Table 3 of the
  proposal, not in response to a result.
- **Week-1 result under this specification** (provisional, 3,228 runs):
  slope +1.343 s/stop (95% CI 1.236 to 1.449), marginal R² 0.023,
  conditional R² 0.904; stop × headway interaction −0.00115 (p 2.4e-6).
  This fails the effect-size and marginal-R² thresholds. Nothing in this
  document was changed because of it.

---

## 2. Hypotheses

- **H1 (primary).** Signed deviation increases with stop position along
  a route: β₁ > 0 in the primary model.
- **H2 (secondary).** The rate of increase differs with scheduled
  headway: β₃ ≠ 0 in the secondary model. Positive means propagation is
  stronger on less frequent service; negative means stronger on more
  frequent service.

A flat profile (β₁ indistinguishable from 0) is a reportable result:
delay generated at particular places rather than accumulated along the
route.

---

## 3. Data

| | |
|---|---|
| Source | MBTA GTFS-Realtime TripUpdates, polled every 30 s |
| Routes | 111 and 32 |
| Window | 7 Oct 2026 17:18 UTC until the collector stops on 16 Nov 2026; every service date in between |
| Unit of analysis | one stop-time: one run at one stop |
| Run | one trip on one service date, keyed `service_date + "_" + trip_id` (MBTA `trip_id`s repeat daily) |
| Dataset built by | `export_dataset.py` from the SQLite store (`feed.db`), every saved static timetable passed with `--gtfs` |

**Outcome.** `deviation_s = observed_arrival_s − scheduled_arrival_s`,
in seconds. Positive is late, negative is early.

**Observed arrival (a proxy).** The feed publishes predictions, not
arrivals. The observed arrival is the **last prediction issued for that
stop before its predicted time elapsed**: of all stored predictions for
a (service date, trip, stop), the one with the latest `snapshot_ts`
satisfying `snapshot_ts ≤ predicted_ts`. The paper states that this is a
proxy.

**Scheduled arrival.** `arrival_time` from `stop_times.txt` in the
timetable in force on the service date: the newest version saved on or
before it. A trip missing from that version is matched to the nearest
other version, and those rows are counted and reported.

**Stop position.** `stop_sequence` as published. On both routes it runs
consecutively along each trip and starts at 1 (two trips in the
4 November timetable start at 18), so one unit is one stop.

**Covariates** (`add_covariates.py`):

| Column | Definition | Level |
|---|---|---|
| `headway_s` | scheduled gap, in seconds, between this trip's first-stop departure and the previous trip's, within the same route, direction and `service_id`, from the timetable in force. The first trip of each group has no predecessor and gets none; a gap over 4 h is also left empty | run |
| `tod_block` | from the stop's scheduled arrival hour, *h* = ⌊`scheduled_arrival_s` / 3600⌋ mod 24: `night` (*h* < 6), `am_peak` (6–8), `midday` (9–14), `pm_peak` (15–18), `evening` (19–23) | stop-time |
| `day_type` | `weekend` if the service date is a Saturday or Sunday, else `weekday`. Public holidays in the window (12 Oct, 11 Nov) count as weekdays | service date |

---

## 4. Exclusions

Each count is reported, computed on unique stop-time observations
(service date, trip, stop), not on snapshot appearances.

1. **Not genuine real-time.** Only predictions with `uncertainty` absent
   or below 300 are used. 300 (schedule-derived: it would compare the
   schedule with itself), 301 (stalled) and above 301 (invalid) are
   excluded. A stop-time with no usable prediction is dropped.
2. **Not observed.** A stop-time is kept only if its trip had a usable
   real-time update (a stored change) no more than **120 s** before the
   stop's predicted arrival, or later. Otherwise the "last prediction" is
   a forecast: the data ended first, or the trip left the feed mid-route.
3. **No timetable match** on `trip_id` + `stop_sequence` in any saved
   version.
4. **Implausible.** |`deviation_s`| > 4 hours is a matching error
   (proposal, "Data Storage Schema").
5. **No headway** (first trip of a route/direction/service group): kept
   in the dataset and the descriptive stage, dropped from both models.

The kept percentage is reported in the methods.

---

## 5. Models

Linear mixed-effects regression, one random intercept per run *j*, with
stop-times *i* nested in runs.

**Primary model**

$$
y_{ij} = \beta_0 + \beta_1 s_{ij} + \beta_2 h_j
       + \sum_{k} \gamma_k T_{k,ij} + \delta W_j + u_j + \varepsilon_{ij},
\qquad u_j \sim N(0, \sigma_u^2),\ \varepsilon_{ij} \sim N(0, \sigma^2)
$$

- *y* is `deviation_s`, *s* is `stop_sequence` and *h* is `headway_s`.
- *T*ₖ are indicators for `tod_block` *k* ∈ {night, midday, pm_peak,
  evening}, with `am_peak` as the reference.
- *W* is 1 for `weekend`, with `weekday` as the reference.
- *u*ⱼ and ε are independent.

**Secondary model:** the same, plus β₃ *s*ᵢⱼ *h*ⱼ.

**As code** (`analyze.py`):

```python
df["run"] = df.service_date.astype(str) + "_" + df.trip_id.astype(str)
md = df.dropna(subset=["headway_s", "tod_block", "day_type"])

primary = smf.mixedlm(
    "deviation_s ~ stop_sequence + headway_s + C(tod_block) + C(day_type)",
    md, groups=md["run"]).fit(method="powell", reml=True)

secondary = smf.mixedlm(
    "deviation_s ~ stop_sequence + headway_s + C(tod_block) + C(day_type)"
    " + stop_sequence:headway_s",
    md, groups=md["run"]).fit(method="powell", reml=True)
```

**Estimation.** REML, Powell optimiser. The default (L-BFGS) collapsed
the random-intercept variance to zero on simulated data with a known
variance of 900; Powell recovered about 850. If a fit reports
`converged = False`, it is reported with that flag and repeated with
Nelder–Mead (`method="nm"`), which also recovered the variance on the
simulator. Both fits are reported.

A covariate that takes only one value in the data is left out and named.

**Inference.** Wald *z* tests, two-sided. 95% confidence interval
β̂ ± 1.96·SE.

**R²** (Nakagawa and Schielzeth):

$$
R^2_{\text{marginal}} = \frac{\sigma_f^2}{\sigma_f^2 + \sigma_u^2 + \sigma^2},
\qquad
R^2_{\text{conditional}} = \frac{\sigma_f^2 + \sigma_u^2}{\sigma_f^2 + \sigma_u^2 + \sigma^2}
$$

σ_f² is the variance of the fixed-effects predictions over the fitted
rows, σ_u² the run-intercept variance, and σ² the residual variance.

---

## 6. Decision criteria (proposal, Table 4)

Applied to β₁ in the primary model.

| Criterion | Threshold | Computed as | If not met |
|---|---|---|---|
| Minimum detectable effect | ≥ 2 s per stop position | \|β̂₁\| ≥ 2.0 | reported as operationally negligible, even if significant |
| Statistical significance | α = 0.05, two-sided | *p* < 0.05 | reported as a null result |
| Precision | 95% CI no wider than ±1 s/stop | 1.96·SE ≤ 1.0 | wide interval reported; sample stated as insufficient |
| Model fit | marginal R² ≥ 0.10, conditional R² ≥ 0.30 | both, as in section 5 | reported as found; unobserved sources named; model not extended in search of fit |

**H1 is supported** when β̂₁ > 0 and *p* < 0.05. It is also
operationally meaningful when β̂₁ ≥ 2.0. A significant negative β̂₁
contradicts H1 and is reported as such.

**H2** is tested on β₃ at α = 0.05, two-sided. No effect-size threshold
was set for it.

The result is reported as found. Alternative specifications are not
tried in search of significance.

---

## 7. Pre-declared sensitivity analyses

These are reported beside the primary result and do not replace it. Each
reruns the whole of section 5 on a rebuilt dataset.

- **S1, without the not-observed rule:** `export_dataset.py
  --keep-unobserved`. On week 1 the rule dropped 2.2% of rows, and those
  ran later (mean +592 s against +202 s), so leaving them out is not
  neutral.
- **S2, with stalled vehicles:** `export_dataset.py --keep-stalled`, which
  adds `uncertainty = 301` rows. Excluding stalled vehicles may remove
  some of the largest real delays.

---

## 8. Descriptive stage

Reported before the models:

- observations, runs and distinct `trip_id`s
- exclusion counts by reason (section 4), and collection continuity
  (snapshots, gaps, collector restarts)
- distribution of deviation overall and by stop position
- the share early (< −60 s), on time (−60 to +300 s) and late (> +300 s)

Figures:
1. mean deviation by stop position with its 95% CI, and the fitted slope
2. the route map coloured by mean absolute deviation per stop

---

## 9. Departures from the signed proposal

1. **Random intercepts.** The plan names "random intercepts for trip and
   route". The model has one intercept per **run**:
   - The plan's reason is that "stop observations nest within trips", and
     a trip in that sense is one run. MBTA reuses a `trip_id` every day it
     operates (week 1: 2,625 `trip_id`s, 3,228 runs).
   - Route gets no separate intercept. Two routes cannot support a
     variance estimate, and every run belongs to one route, so each run's
     intercept already carries its route's level. That variance stays on
     the random side of the R² split, where the plan placed it.
2. **Not-observed rule.** This exclusion (section 4, item 2) is not in
   the proposal. It was added on 26 October after the milestone-12 hand
   check found "observed" arrivals that were forecasts.
3. **Store rather than archive.** The proposal calls the raw archive the
   record of truth. In the repeated hour when US clocks went back
   (1 Nov, 01:00–01:59 agency time), raw files named by local time were
   overwritten, while the store ingested every poll. The dataset is
   therefore built from the store. The two build paths are designed to
   give byte-identical datasets, and do so on the simulator.

---

## 10. Reproducing it

```bash
python export_dataset.py --db feed.db --gtfs backups/static/ \
                         --routes 111 32 --out deviations.csv
python add_covariates.py --data deviations.csv --gtfs backups/static/ \
                         --out deviations_full.csv
python analyze.py --data deviations_full.csv --figures
```

Sensitivity runs add `--keep-unobserved` (S1) or `--keep-stalled` (S2) to
the first command.

Software: Python 3.14.6, statsmodels 0.15.0, pandas 3.0.6, numpy 2.5.3
(full list in `requirements.txt`). The simulator check (`simulate.py`, a
known 2.0 s/stop slope) recovers +2.083 s/stop (95% CI 1.951 to 2.214)
with this code. The simulator carries no covariates, so that check
exercises the model without them.
