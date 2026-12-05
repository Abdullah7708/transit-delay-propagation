# Descriptive results (milestone 17)

*Delay Propagation in Public Transit: A Longitudinal Study of Schedule
Adherence Using Real-Time Feed Data.* Section 8 of
`model_specification.md`, reported before the models.

Built 23 November 2026 from the final store backup
(`feed_20261123T070335Z.db.gz`) with the frozen pipeline. No model was
fitted for this stage. Numbers below are copied from the script output;
rerun the commands at the end to regenerate them.

---

## 1. Collection

- Snapshots every 30 s from **7 Oct 2026 17:18:38 UTC to 23 Nov 2026
  07:02:38 UTC**: 134,126 snapshots, 116,960 of them before 17 Nov
  08:00 UTC (the end of service date 16 Nov; ≈116,963 expected).
- **No interval between consecutive snapshots exceeded 41 s; no poll
  failed** (0 rows in `gap`); no reboot.
- Four collector restarts: 21 Oct 06:08 and 23 Oct 06:39 UTC (security
  updates), 23 Oct 07:46 (code deploy), 14 Nov 06:46 (security update).
- The collector was stopped on 23 Nov, a week after the window. The
  window fixed in the specification is unchanged: service dates **7 Oct
  to 16 Nov** (41 dates). The dataset was built from a copy of the store
  with later service dates deleted, so every count below covers the
  window only.

Methods sentence:

> Snapshots were collected every 30 s from 7 October 2026 17:18 UTC until
> 23 November 2026; the analysis uses service dates 7 October to
> 16 November, as fixed in the model specification. The collector
> restarted four times (three times for operating-system security
> updates, once for a code update); no interval between consecutive
> snapshots exceeded 41 s, and no poll failed.

## 2. Exclusions (section 4 of the specification)

On unique stop-time observations (service date, trip, stop), routes 111
and 32:

| Reason | Count | Share |
|---|---:|---:|
| Seen | 564,813 | 100% |
| 1. Not genuine real-time: schedule-derived (300) | 2,744 | 0.5% |
| 1. Not genuine real-time: stalled (301) | 22 | 0.0% |
| 2. Not observed (trip silent > 120 s before arrival) | 7,981 | 1.4% |
| 3. No timetable match | 0 | 0 |
| 4. Implausible (> 4 h) | 0 | 0 |
| (no usable prediction issued before arrival; see note) | 18 | 0.0% |
| **Kept** | **554,048** | **98.1%** |
| 5. No headway (kept here, dropped from both models) | 4,360 | 0.8% of kept |

By route (added 23 Nov for the paper; the proposal's ethics plan, item
20b, reports exclusions per route, and the exporter pools them).
`exclusions_by_route.py` runs the exporter's own SQL once per route; the
routes sum to the pooled table and the kept counts match the export:

| Reason | Route 111 | Route 32 |
|---|---:|---:|
| Seen | 304,364 | 260,449 |
| Schedule-derived (300) | 444 (0.15%) | 2,300 (0.88%) |
| Stalled (301) | 20 (0.01%) | 2 (0.00%) |
| No usable prediction before arrival | 6 | 12 |
| Not observed | 1,816 (0.60%) | 6,165 (2.37%) |
| **Kept** | **302,078 (99.2%)** | **251,970 (96.7%)** |
| No headway (dropped from models) | 1,840 | 2,520 |

Route 32 loses more (3.3% against 0.8%), mostly to the not-observed
rule. Both are far below the 40% at which the ethics plan requires a
route to be reported separately.

- Every row matched the timetable in force on its date; no fallback to
  another version was needed. The timetable saved on 19 Nov matched
  nothing, as expected.
- **Note.** The export's own table does not list the 18: 564,813 minus
  the listed exclusions is 562,047, but 562,029 stop-times have a
  prediction issued before its predicted time. The 18 are stop-times
  whose every usable prediction came after the predicted arrival. Report
  them in the methods with the rest.

## 3. Dataset

| | All | Route 111 | Route 32 |
|---|---:|---:|---:|
| Observations | 554,048 | 302,078 | 251,970 |
| Runs | 23,778 | 13,214 | 10,564 |
| Distinct `trip_id` | 3,298 | 1,793 | 1,505 |
| Stop positions | | 1–25 | 1–42 |

Weekdays: 438,118 observations on 29 dates. Weekends: 115,930 on 12.

Rows per date are within 0.94–1.06 of their day type's median, except:

- **7 Oct (0.57):** collection began at 17:18 UTC.
- **12 Oct (0.64):** a holiday counted as a weekday (specification,
  section 3), but MBTA ran a reduced schedule: 428 runs, against about
  670 on a weekday and about 430 on a Saturday. 11 Nov ran a full
  weekday schedule. Mention this in the discussion; the specification
  stands.

## 4. Signed deviation (seconds; positive is late)

| | Mean | SD | p5 | Median | p95 |
|---|---:|---:|---:|---:|---:|
| All | +165.7 | 297.1 | −161 | +99 | +711 |
| Route 111 | +92.6 | 227.3 | −196 | +58 | +471 |
| Route 32 | +253.4 | 343.5 | −107 | +167 | +894 |

Early (< −60 s), on time (−60 to +300 s) and late (> +300 s):

| | Early | On time | Late |
|---|---:|---:|---:|
| All | 13.6% | 65.1% | 21.4% |
| Route 111 | 17.5% | 70.2% | 12.3% |
| Route 32 | 8.8% | 59.0% | 32.2% |
| Weekday | 13.2% | 64.6% | 22.1% |
| Weekend | 14.7% | 66.9% | 18.3% |
| Night (< 06:00) | 18.5% | 72.4% | 9.1% |
| AM peak (06–08) | 11.4% | 70.3% | 18.3% |
| Midday (09–14) | 14.6% | 67.8% | 17.5% |
| PM peak (15–18) | 10.0% | 54.6% | **35.5%** |
| Evening (19–23) | 15.8% | 65.4% | 18.8% |

The PM peak is the worst block, as Strathman and Hopper (1993) found in
Portland (see `literature_review.md`).

## 5. By stop position (figure 1)

`out/desc_deviation_by_stop.png`; table `out/desc_by_stop.csv`.

- **Route 111:** rises from about +20 s at position 1 to about +140 s
  at positions 12–16, falls to −35 s at position 23 and ends at +36 s at
  25. Not a steady climb: the fall over positions 17–23 is consistent
  with schedule recovery time before the Haymarket terminal. This is an
  interpretation; check the timetable before writing it.
- **Route 32:** about +80 s at position 1, +230 s by position 2, +190 to
  +300 s over positions 4–24, then a jump to +540 s at position 26.
- **The jump is a change of trips, not of delay.** Positions 26–42 come
  from only 80–130 runs (about 1% of route 32's 10,564), on a longer
  pattern of 37–42 stops. Those runs were already later at positions
  1–25 (mean +337 s, against +252 s for the other runs). The figure
  dashes every position with fewer than 1,000 observations.
  - Why it matters: the primary model pools every row, so these
    positions carry extra weight on β₁ through their leverage. Under the
    specification nothing changes; there is no new exclusion. Report the
    composition beside the slope in milestone 18.
- **Position 1** has only about 145 observations per route, against
  6,000–10,000 at later positions. The feed rarely carries a usable
  arrival prediction at the origin stop.

## 6. Stop map (figure 2)

`out/desc_stop_map.png`: 96 stops with at least 50 observations, both
directions pooled per stop, binned by mean absolute deviation with the
bins fixed before plotting.

| < 1 min | 1–2 min | 2–3 min | 3–5 min | ≥ 5 min |
|---:|---:|---:|---:|---:|
| 1 | 10 | 17 | 50 | 18 |

All 18 stops at 5 minutes or more are on route 32, on its southern half
toward Wolcott Square.

---

## Reproducing it

```bash
gunzip -c backups/feed_20261123T070335Z.db.gz > feed_window.db
sqlite3 feed_window.db "DELETE FROM prediction WHERE service_date > '20261116'; VACUUM;"
python export_dataset.py --db feed_window.db --gtfs backups/static/ \
                         --routes 111 32 --out out/deviations.csv
python add_covariates.py --data out/deviations.csv --gtfs backups/static/ \
                         --routes 111 32 --out out/deviations_full.csv
python describe.py --data out/deviations_full.csv \
                   --gtfs backups/static/MBTA_GTFS_20261114.zip \
                   --out-prefix out/desc
```

`out/` is ignored by git. The export takes about 35 minutes on the Mac.
