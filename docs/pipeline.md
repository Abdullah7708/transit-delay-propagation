# Delay Propagation in Public Transit — data pipeline

Four scripts, run in order. These are the pipeline's working notes,
written while it was built and tested against simulated data with a
known effect, before collection began. The repository's `README.md`
covers the finished dataset and how to reproduce the results; commands
here that read `out/` work the same on a rebuilt dataset.

```
pip install requests gtfs-realtime-bindings pandas statsmodels matplotlib
```

## Timezone — read this before anything else

Everything in this project is expressed in **agency local time
(America/New_York)** or **UTC**. No other timezone is stored, logged, or
written into any output. The machine running the pipeline may sit anywhere;
`agency_time.py` is the single place that converts between Unix epochs and
GTFS seconds-since-midnight, and `test_timezone.py` fails the build if the
dataset is not byte-identical across five timezones.

Set collection servers to **UTC**. Do not set a machine to the agency's
timezone to "make it work" — the code does not need it, and a machine whose
timezone is load-bearing is a trap for whoever runs it next.

| Agency (EDT) | UTC | What is running |
|---|---|---|
| 05:00 | 09:00 | first buses |
| 07:00–08:30 | 11:00–12:30 | morning peak — best for manual checks |
| 12:00 | 16:00 | midday |
| 16:30–18:00 | 20:30–22:00 | afternoon peak |
| 22:00 | 02:00 | service winds down |

**US clocks go back on 1 Nov 2026**, mid-collection, and the agency moves to
EST (UTC−5). The pipeline does not care — it stores UTC and converts through
`agency_time.py`. The GitHub workflow schedules both candidate UTC hours so
that change needs no edit either. The agency republishes its static GTFS
around service changes, which `collect.py` picks up via `Last-Modified`.

`verify_feed.py` reports UTC and agency time, and returns INCONCLUSIVE
rather than FAIL when sampled outside the agency's service hours.

## Step 1 — verify the feed (DO THIS FIRST)

```bash
python verify_feed.py
python verify_feed.py --routes 1 66 39 111
```

Fetches one snapshot, saves it, and reports what share of stop-time
predictions are genuine real-time observations versus schedule-derived
fallbacks. MBTA signals this with `uncertainty`:

| value | meaning | use |
|---|---|---|
| < 300 | valid real-time prediction | **keep** |
| 300 | no real-time data; schedule-based | **exclude** |
| 301 | vehicle stalled or badly delayed | exclude by default; `--keep-stalled` keeps it (sensitivity run) |
| > 301 | likely invalid | exclude |

Including `uncertainty == 300` compares the schedule against itself and
manufactures deviations of zero. This is the single most likely way to
get a meaningless result.

**Gate:** if usable share is under 50%, try a different time of day
(midday peak is best) or different routes before committing. The saved
`.pb` is your evidence of data access for the proposal.

Run it two or three times across the day. Coverage varies.

## Step 2 — collect

```bash
nohup python collect.py > collect.log 2>&1 &
```

Polls every 30s and writes every response untouched to `raw/YYYYMMDD/`.
It deliberately does **not** parse on the way in — raw snapshots mean the
dataset can be rebuilt when the matching rule changes, which it will.

Also re-downloads the static GTFS when `Last-Modified` changes. Without
that, trips get matched against a schedule that wasn't in force when they
ran.

Failed polls are appended to `raw/gaps.log`. Gaps are data; report them.

Run it somewhere that stays up — a small cloud instance, not a laptop.
Five weeks on two routes is roughly 150k stop-time observations.

## Step 3 — build the dataset

```bash
python build_dataset.py --raw raw --gtfs raw/static/ \
                        --routes 111 32 --out deviations.csv
```

**Pass every timetable.** The agency republishes its static GTFS during
collection. `--gtfs` takes the whole `raw/static/` directory (or several
zips) and matches each service date against the version in force on it:
the newest one saved on or before that date. Rows matched to another
version because the trip was missing from the one in force are counted;
report that count. `export_dataset.py` and `add_covariates.py` apply the
same rule. Only `tu_*.pb` collector snapshots are read, so the
`tripupdates_*.pb` spot checks from `verify_feed.py` are never pooled in.

**The matching rule.** The feed publishes predictions, never arrivals. So
observed arrival is estimated as *the last prediction issued for a stop
before its predicted arrival time elapsed*. Once a bus passes, the agency
stops updating that stop, so the final pre-arrival prediction is the
closest the feed gets to ground truth.

This is a proxy. Say so in the methods section — it's a measurement
choice a reader is entitled to challenge.

**Not observed.** The proxy only holds if the trip was still being
tracked when the bus arrived. If the data ends first, or the trip drops
out of the feed partway along (cancelled, vehicle swapped), the "last
prediction" is a forecast made minutes or an hour ahead. Such rows are
dropped: a stop-time is kept only if the trip had a real-time update no
more than 2 minutes (four polls) before its predicted arrival, or later.
On week 1 that drops 2.2%, and those trips ran far later than the rest,
so report the slope both ways — `--keep-unobserved` (both build paths)
rebuilds the dataset with them in.

Output columns: `service_date, route_id, trip_id, stop_sequence, stop_id,
scheduled_arrival_s, observed_arrival_s, deviation_s, uncertainty,
n_stops_in_trip`.

The exclusion summary at the end is computed on **unique** stop-time
observations, not snapshot appearances. Report the kept percentage in the
methods — it bounds how much of the service your findings describe.

## Step 3b — add covariates

```bash
# BEFORE choosing routes: which routes have headway variation?
python add_covariates.py --gtfs static.zip --profile

# after building the dataset:
python add_covariates.py --data deviations.csv --gtfs static.zip \
                         --out deviations_full.csv
```

Adds the three covariates the realtime feed does not carry:

| column | source |
|---|---|
| `headway_s` | static GTFS — gap to the previous trip on the same route and direction, ordered by first-stop departure |
| `day_type` | `service_date` |
| `tod_block` | `scheduled_arrival_s` |

**Run `--profile` before picking routes.** It reports headway spread per
route and marks each `good` / `weak` / `FLAT`. A route scheduled at a
near-constant frequency all day gives the `stop_sequence × headway`
interaction almost nothing to work with, so your secondary hypothesis
will be untestable on it no matter how long you collect. Pick at least
one route marked `good`.

Rows with no headway are the first trip of each service group — kept with
an empty value, dropped by both models (headway is a covariate in each).
The count is reported; put it in the methods.

## Step 4 — analyse

```bash
python analyze.py --data deviations_full.csv --figures
```

Fits the primary and secondary models and checks the result against the
four thresholds from the proposal. Both models are the proposal's (Table
3): fixed covariates `headway_s`, `tod_block` and `day_type`, and a
random intercept per **run** — one trip on one service date, since MBTA
trip_ids repeat daily. Give it the `add_covariates.py` output; without
the covariates it fits the bare model and says it is not the
pre-registered one. The plan's route intercept is not fitted separately:
two routes cannot support a variance estimate, and each run's intercept
already carries its route's level. Say so in the methods.

**The specification is fixed** in `docs/model_specification.md`
(milestone 15, 9 Nov, tag `model-frozen`): formulas, exclusions,
thresholds and the two sensitivity runs. Don't change the model after it;
anything else is exploratory and labelled so.

**Optimizer warning.** statsmodels' default (`lbfgs`) collapses the
random-effects variance to zero on this design. Verified on simulated
data where the true group variance was 900: `lbfgs` returned 0, while
`powell`, `nm` and `cg` all returned ~850. The slope is unaffected but
the variance components and conditional R² are not, so reporting a zero
group variance would be a substantive error. The script uses `powell`.
Don't switch back without re-checking against `simulate.py`.

## Step 5 — the paper's figures and tables

From the closed dataset (`docs/descriptive_results.md` has the build
commands for `out/deviations_full.csv`):

```bash
python describe.py --data out/deviations_full.csv \
       --gtfs backups/static/MBTA_GTFS_20261114.zip --out-prefix out/desc
python analyze.py --data out/deviations_full.csv --figures --out-prefix out/m18
python diagnostics.py --data out/deviations_full.csv --out-prefix out/m18
python exploratory_splits.py --data out/deviations_full.csv     # exploratory
python exclusions_by_route.py --db feed_window.db --routes 111 32 \
       --kept 302078 251970                                    # Table 1
python paper_figures.py --data out/deviations_full.csv \
       --gtfs backups/static/MBTA_GTFS_20261114.zip --out-prefix out/paper
```

- `describe.py`: descriptive tables and the milestone-17 figures.
- `analyze.py`: the frozen models and the threshold checks.
- `diagnostics.py`: full coefficient tables, residual checks and the
  within-run residual autocorrelation.
- `exclusions_by_route.py`: the exporter's exclusion counts split by
  route. The proposal's ethics plan reports them per route; the exporter
  pools them.
- `paper_figures.py`: Figures 1 and 2 at print size. Figure 1 carries
  the fitted slope, refitted from the frozen model.

Results are written up in `docs/model_results.md`.

## Testing the pipeline

```bash
python simulate.py --outdir sim
python build_dataset.py --raw sim/raw --gtfs sim/static.zip --routes 66 \
                        --out sim_deviations.csv
python analyze.py --data sim_deviations.csv --figures
```

`simulate.py` generates a feed with a **known** 2.0 s/stop slope. The
pipeline recovers **2.083 s/stop** (95% CI 1.951 to 2.214) from 5,999
observations across 200 trips — error 0.083s. (One final stop is dropped
as not observed: its trip's last few predictions were all
schedule-derived.)

`test_timezone.py`, `test_gtfs_versions.py` and `test_unobserved.py`
check the timezone handling, timetable-version selection, gap import and
the not-observed rule.

Use this whenever you change the matching rule. If the recovered slope
drifts from 2.0, the change broke something.

## What the simulation says about your thresholds

At 200 trips × 30 stops, with 45s of per-observation noise:

| Threshold | Simulated | Verdict |
|---|---|---|
| Effect ≥ 2.0 s/stop | 2.084 | pass |
| p < 0.05 | 4e-211 | pass |
| CI half-width ≤ 1.0 s/stop | 0.132 | pass, ample headroom |
| Marginal R² ≥ 0.10 | 0.102 | **only just** |
| Conditional R² ≥ 0.30 | 0.367 | pass |

**Marginal R² is the tight one.** It barely clears with a clean signal,
and real data will be noisier — traffic, weather and boarding load are
all unobserved here. Two options: lower that threshold to 0.05 before
you see any data, or keep 0.10 and accept that reporting it as missed is
a legitimate outcome under your own "report as found" commitment. Decide
now, not after seeing the result — that's the point of pre-registering.

## Storage: raw snapshots or a database?

Both are implemented and produce **byte-identical** datasets, verified
against the simulator. Pick one before 8 Oct; milestone 11 freezes the
schema and changing it mid-collection splits the dataset in two.

```bash
# raw .pb files  ->  CSV          (the original path)
python build_dataset.py --raw raw --gtfs static.zip --routes 66 --out d.csv

# SQLite store   ->  CSV          (the alternative)
python store.py --db feed.db --from-raw raw --routes 66
python export_dataset.py --db feed.db --gtfs static.zip --routes 66 --out d.csv
```

`store.py` keeps every stop-time prediction, but only when it **changes**,
and logs every snapshot and gap in the same file. That preserves the whole
prediction trajectory per stop, so the matching rule can be changed later
without recollecting - which is the one property worth protecting, and the
reason not to store only the computed deviation.

**What the numbers actually say.** On the simulator, the SQLite store came
out *larger* than the raw archive (31 MB vs 18 MB) and `--min-delta` barely
helped: 369k rows at 0s, still 351k at 60s. That result is an artifact of
the fixture, not a finding about the MBTA. `simulate.py` draws fresh
independent noise for every snapshot, so almost every prediction "changes";
real predictions are autocorrelated and update far less often, and the raw
archive additionally carries ~200 routes you do not need while the store
can filter to two at ingest.

So the honest position is that **this cannot be settled without real data.**
Measure it during the pilot:

```bash
python collect.py --db feed.db --routes <your two routes>   # keeps both
# after a day:
du -sh raw/ feed.db
python store.py --db feed.db --stats
```

Then keep whichever is smaller and drop the other. Until that measurement
exists, collect **both** - `--db` does not disable the .pb files, and
`--no-raw` is deliberately refused unless `--db` is set.

`--min-delta` is a genuine accuracy trade, not free compression: at 15s the
simulator's exported deviations moved by up to 11s on 32 rows. Leave it at
0 unless the pilot shows a size problem.

## Still to build

- Nothing for the core scope. The route-map figure is
  `paper_figures.py` (Figure 2) and `describe.py` (`out/desc_stop_map.png`).
