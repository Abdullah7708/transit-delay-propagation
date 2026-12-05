# Delay Propagation in Public Transit

**A Longitudinal Study of Schedule Adherence Using Real-Time Feed Data**
Albreiki Team, 2026

This repository holds the data, code and documentation behind the study:
the cleaned stop-level dataset, the collection, matching and analysis
code, and the commands that reproduce every figure and table. It is also
served through GitHub Pages: `index.html` is the project page, and
`explore.html` is an online explorer that filters and charts every row in
the browser (dates, route, direction, day type, time of day, stop), maps
the stops, and downloads the rows on screen as CSV.

The study asks whether stop-level schedule deviation can be recovered
from a public GTFS-Realtime feed alone, and whether deviation grows as a
bus moves along its route (H1) and depends on scheduled headway (H2).
The feed was polled every 30 seconds for six weeks on two bus routes,
and the model, decision thresholds and sensitivity analyses were fixed
before the full dataset was built.

\---

## The data

### In this repository (`data/`)

|File|Size|What it is|
|-|-:|-|
|`deviations_full.csv.zip`|5.8 MB|**The cleaned dataset**, zipped (the CSV inside, `deviations_full.csv`, is 38.7 MB). One row per stop-time observation: 554,048 rows, 23,778 runs, 41 service dates (7 Oct to 16 Nov 2026), routes 111 and 32|
|`desc_by_stop.csv`|3 KB|Mean, median, SD and 95% CI of signed deviation for each route and stop position|
|`desc_by_date.csv`|1 KB|Rows and runs for each service date|
|`desc_summary.txt`|2 KB|Descriptive summary: distribution, early/on-time/late shares by route, day type and time of day|
|`exclusions_by_route.txt`|1 KB|Every exclusion rule's count, by route|
|`SHA256SUMS`||Checksums for the files above (`cd data && shasum -a 256 -c SHA256SUMS`). The unzipped `deviations_full.csv` has SHA-256 `38c88939…cc82164b16`|
|`explorer/`|1.4 MB|The same rows packed for the online explorer: `rows.bin.gz` (gzipped columns) and `meta.json` (dictionaries, stop names and locations, route shapes). Built by `make_explorer_data.py`; `test_explorer_data.py` rebuilds the CSV from them byte for byte|

### In the `v1.0` release (too large for the repository)

|File|Size|SHA-256|What it is|
|-|-:|-|-|
|`feed_20261123T070335Z.db.gz`|344 MB|`9c3d0279…6c1688c`|The SQLite store: every stop-time prediction on the two routes, kept each time it changed, with the snapshot log (34.5 million rows, 7 Oct to 23 Nov 2026)|
|`raw_static.tar.xz`|326 MB|`26db2606…c0db5f1cf2`|The 16 versions of the agency's static timetable (GTFS) saved during collection; every observation is matched to the version in force on its date|

Full checksums:

```
9c3d02790f258dd907966638525859d5fc1e3f1f303e22ec8c572af256c1688c  feed_20261123T070335Z.db.gz
26db2606c4e5093340c355888a2fd642023f792dc63060c41fb377c0db5f1cf2  raw_static.tar.xz
```

### Not published

* **The raw feed archive** (one file per 30-second poll, 12 GB
compressed). It contains vehicle identifiers, and the project's ethics
plan keeps vehicle identifiers off public hosting. The store and the
dataset above were built without them.
* **Interview notes** from the design stage, which the ethics plan keeps
out of the repository.

### Columns of `deviations_full.csv`

|Column|Meaning|
|-|-|
|`service_date`|Agency service date, `YYYYMMDD`. Service after midnight belongs to the previous date|
|`route_id`|`111` or `32`|
|`trip_id`|The agency's timetable trip ID. It repeats daily, so a **run** is (`service_date`, `trip_id`)|
|`stop_sequence`|Stop position along the trip, as published (111: 1–25, 32: 1–42)|
|`stop_id`|The agency's stop ID (locations are in the timetable's `stops.txt`)|
|`scheduled_arrival_s`|Scheduled arrival, seconds since service midnight, agency local time (America/New_York). Can exceed 86,400 for after-midnight service|
|`observed_arrival_s`|Observed arrival, same units. **A proxy:** the last real-time prediction issued before that predicted time passed (see *Method*)|
|`deviation_s`|`observed_arrival_s − scheduled_arrival_s`. Positive is late, negative early|
|`uncertainty`|The feed's uncertainty code. Empty in every kept row: an absent value marks a normal real-time prediction|
|`n_stops_in_trip`|Number of stops in the trip|
|`headway_s`|Scheduled gap to the previous trip on the same route and direction, in seconds. Empty for the first trip of each service group (4,360 rows), which both models drop|
|`day_type`|`weekday` or `weekend`|
|`tod_block`|From the scheduled hour: `night` (<06), `am_peak` (06–09), `midday` (09–15), `pm_peak` (15–19), `evening` (≥19)|

The dataset has no vehicle identifiers and no personal data.

\---

## Method in brief

* **Collection.** The agency's GTFS-Realtime TripUpdates feed was
polled every 30 s from 7 Oct 2026 17:18 UTC to 23 Nov 2026. No poll
failed, and no interval between snapshots exceeded 41 s. The analysis
window is service dates 7 Oct to 16 Nov (41 dates).
* **Observed arrival is a proxy.** The feed publishes predictions, never
arrivals. Once a bus passes a stop the agency stops updating it, so the
last prediction before the predicted time elapsed is taken as the
arrival. The matching was checked by hand on a sample of rows
(`handcheck.py`) and against a simulated feed with a known effect
(`simulate.py`).
* **Exclusions.** Schedule-derived (300), stalled (301) and invalid
predictions; stop-times whose trip had left the feed more than 120 s
before arrival; no timetable match; deviations over four hours. 98.1%
of 564,813 stop-times were kept (`data/exclusions_by_route.txt`).
* **Models.** Linear mixed models with a random intercept per run,
covariates headway, time-of-day block and day type. The primary model
tests stop position (H1); the secondary adds stop position × headway
(H2). The specification was frozen on 9 Nov 2026, before the full
dataset was built: `docs/model_specification.md`.

Full detail: `docs/descriptive_results.md` (dataset, exclusions,
distributions) and `docs/model_results.md` (models, criteria,
sensitivity runs, diagnostics).

\---

## Reproducing the results

Python 3.14 was used; the pinned versions are in `requirements.txt`.

```bash
python -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
mkdir -p out
```

Download `raw_static.tar.xz` from the `v1.0` release and unpack it here
(it creates `static/`). The figures need the timetable for stop
locations.

```bash
tar -xJf raw_static.tar.xz
```

### From the published dataset (minutes)

```bash
python describe.py --data data/deviations_full.csv.zip \\
       --gtfs static/MBTA_GTFS_20261114.zip --out-prefix out/desc
python analyze.py --data data/deviations_full.csv.zip --figures --out-prefix out/m18
python diagnostics.py --data data/deviations_full.csv.zip --out-prefix out/m18
python exploratory_splits.py --data data/deviations_full.csv.zip  # exploratory
python paper_figures.py --data data/deviations_full.csv.zip \\
       --gtfs static/MBTA_GTFS_20261114.zip --out-prefix out/paper
```

`out/desc_by_stop.csv` and `out/desc_by_date.csv` match the copies in
`data/`, and `analyze.py` prints the numbers in `docs/model_results.md`.

### From the stored predictions (rebuilds the dataset, about 40 minutes)

Download `feed_20261123T070335Z.db.gz` from the `v1.0` release, then:

```bash
gunzip -c feed_20261123T070335Z.db.gz > feed_window.db
sqlite3 feed_window.db "DELETE FROM prediction WHERE service_date > '20261116'; VACUUM;"
python export_dataset.py --db feed_window.db --gtfs static/ \\
       --routes 111 32 --out out/deviations.csv
python add_covariates.py --data out/deviations.csv --gtfs static/ \\
       --routes 111 32 --out out/deviations_full.csv
unzip -p data/deviations_full.csv.zip | cmp - out/deviations_full.csv && echo identical
python exclusions_by_route.py --db feed_window.db --routes 111 32 \\
       --kept 302078 251970
```

The sensitivity analyses rebuild the dataset with `--keep-unobserved`
(S1) or `--keep-stalled` (S2) added to `export_dataset.py`, then run the
same steps (`docs/model_results.md`, section 3).

### Tests

Each test is a script that prints PASS or FAIL:

```bash
for t in test_timezone.py test_gtfs_versions.py test_unobserved.py test_pick_routes.py test_explorer_data.py; do
  python "$t" || break
done
```

`test_timezone.py` rebuilds a simulated dataset under five machine time
zones and fails if any byte differs. `test_gtfs_versions.py` and
`test_unobserved.py` cover timetable-version selection and the
not-observed rule; `test_pick_routes.py` covers the route-selection
gates; `test_explorer_data.py` checks the explorer's data against the CSV.

### The online explorer

`explore.html` loads `data/explorer/`, and `assets/explore-core.js` does
the filtering and aggregation (no server; it uses the same definitions as
`describe.py`). Its numbers match `data/desc_by_stop.csv` and
`desc_summary.txt`, and its unfiltered download is byte-identical to
the CSV in `data/deviations_full.csv.zip`. After a change to the
dataset, rebuild its data with:

```bash
python make_explorer_data.py --data data/deviations_full.csv.zip \\
       --gtfs static/ --out data/explorer
```

Browsers will not load the data into a page opened straight from disk; to
try it locally, run `python -m http.server` here and open
`http://localhost:8000/explore.html`. The map draws OpenStreetMap tiles
with Leaflet 1.9.4, which is bundled in `assets/vendor/leaflet/` (BSD
2-Clause licence alongside it), so the site loads no code from other
servers.

\---

## The code

|Stage|Scripts|
|-|-|
|Feed checks and route choice|`verify_feed.py`, `diagnose_uncertainty.py`, `compare_sources.py`, `pick_routes.py`, `archive_profile.py`, `check_join.py`|
|Collection|`collect.py` (polls the feed), `store.py` (SQLite store), `agency_time.py` (all time conversion)|
|Server operations|`setup_server.sh`, `server_check.sh`, `archive_raw.sh`, `sync_offsite.sh`, `pull_backups.sh`|
|Matching and cleaning|`export_dataset.py` (from the store), `build_dataset.py` (from raw snapshots), `add_covariates.py`|
|Validation|`handcheck.py`, `simulate.py`, `test_*.py`|
|Analysis and figures|`describe.py`, `analyze.py`, `diagnostics.py`, `exploratory_splits.py`, `exclusions_by_route.py`, `paper_figures.py`, `route_map.py`|
|Web pages|`index.html` (project page), `explore.html` and `assets/explore-core.js` (explorer), `make_explorer_data.py`, `test_explorer_data.py`|

`docs/pipeline.md` holds the pipeline's working notes: the matching rule,
the uncertainty codes, timezone handling and storage design.

## Data source

Derived from the Massachusetts Bay Transportation Authority's public
GTFS and GTFS-Realtime feeds. This project is not affiliated with or
endorsed by the agency, and the deviation measured here reflects what
the feed reports, which is not the agency's own on-time performance
measure.

