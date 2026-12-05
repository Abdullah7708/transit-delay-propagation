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
|`deviations\_full.csv.zip`|5.8 MB|**The cleaned dataset**, zipped (the CSV inside, `deviations\_full.csv`, is 38.7 MB). One row per stop-time observation: 554,048 rows, 23,778 runs, 41 service dates (7 Oct to 16 Nov 2026), routes 111 and 32|
|`desc\_by\_stop.csv`|3 KB|Mean, median, SD and 95% CI of signed deviation for each route and stop position|
|`desc\_by\_date.csv`|1 KB|Rows and runs for each service date|
|`desc\_summary.txt`|2 KB|Descriptive summary: distribution, early/on-time/late shares by route, day type and time of day|
|`exclusions\_by\_route.txt`|1 KB|Every exclusion rule's count, by route|
|`SHA256SUMS`||Checksums for the files above (`cd data \&\& shasum -a 256 -c SHA256SUMS`). The unzipped `deviations\_full.csv` has SHA-256 `38c88939…cc82164b16`|
|`explorer/`|1.4 MB|The same rows packed for the online explorer: `rows.bin.gz` (gzipped columns) and `meta.json` (dictionaries, stop names and locations, route shapes). Built by `make\_explorer\_data.py`; `test\_explorer\_data.py` rebuilds the CSV from them byte for byte|

### In the `v1.0` release (too large for the repository)

|File|Size|SHA-256|What it is|
|-|-:|-|-|
|`feed\_20261123T070335Z.db.gz`|344 MB|`9c3d0279…6c1688c`|The SQLite store: every stop-time prediction on the two routes, kept each time it changed, with the snapshot log (34.5 million rows, 7 Oct to 23 Nov 2026)|
|`raw\_static.tar.xz`|326 MB|`26db2606…c0db5f1cf2`|The 16 versions of the agency's static timetable (GTFS) saved during collection; every observation is matched to the version in force on its date|

Full checksums:

```
9c3d02790f258dd907966638525859d5fc1e3f1f303e22ec8c572af256c1688c  feed\_20261123T070335Z.db.gz
26db2606c4e5093340c355888a2fd642023f792dc63060c41fb377c0db5f1cf2  raw\_static.tar.xz
```

### Not published

* **The raw feed archive** (one file per 30-second poll, 12 GB
compressed). It contains vehicle identifiers, and the project's ethics
plan keeps vehicle identifiers off public hosting. The store and the
dataset above were built without them.
* **Interview notes** from the design stage, which the ethics plan keeps
out of the repository.

### Columns of `deviations\_full.csv`

|Column|Meaning|
|-|-|
|`service\_date`|Agency service date, `YYYYMMDD`. Service after midnight belongs to the previous date|
|`route\_id`|`111` or `32`|
|`trip\_id`|The agency's timetable trip ID. It repeats daily, so a **run** is (`service\_date`, `trip\_id`)|
|`stop\_sequence`|Stop position along the trip, as published (111: 1–25, 32: 1–42)|
|`stop\_id`|The agency's stop ID (locations are in the timetable's `stops.txt`)|
|`scheduled\_arrival\_s`|Scheduled arrival, seconds since service midnight, agency local time (America/New\_York). Can exceed 86,400 for after-midnight service|
|`observed\_arrival\_s`|Observed arrival, same units. **A proxy:** the last real-time prediction issued before that predicted time passed (see *Method*)|
|`deviation\_s`|`observed\_arrival\_s − scheduled\_arrival\_s`. Positive is late, negative early|
|`uncertainty`|The feed's uncertainty code. Empty in every kept row: an absent value marks a normal real-time prediction|
|`n\_stops\_in\_trip`|Number of stops in the trip|
|`headway\_s`|Scheduled gap to the previous trip on the same route and direction, in seconds. Empty for the first trip of each service group (4,360 rows), which both models drop|
|`day\_type`|`weekday` or `weekend`|
|`tod\_block`|From the scheduled hour: `night` (<06), `am\_peak` (06–09), `midday` (09–15), `pm\_peak` (15–19), `evening` (≥19)|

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
of 564,813 stop-times were kept (`data/exclusions\_by\_route.txt`).
* **Models.** Linear mixed models with a random intercept per run,
covariates headway, time-of-day block and day type. The primary model
tests stop position (H1); the secondary adds stop position × headway
(H2). The specification was frozen on 9 Nov 2026, before the full
dataset was built: `docs/model\_specification.md`.

Full detail: `docs/descriptive\_results.md` (dataset, exclusions,
distributions) and `docs/model\_results.md` (models, criteria,
sensitivity runs, diagnostics).

\---

## Reproducing the results

Python 3.14 was used; the pinned versions are in `requirements.txt`.

```bash
python -m venv .venv \&\& source .venv/bin/activate
pip install -r requirements.txt
mkdir -p out
```

Download `raw\_static.tar.xz` from the `v1.0` release and unpack it here
(it creates `static/`). The figures need the timetable for stop
locations.

```bash
tar -xJf raw\_static.tar.xz
```

### From the published dataset (minutes)

```bash
python describe.py --data data/deviations\_full.csv.zip \\
       --gtfs static/MBTA\_GTFS\_20261114.zip --out-prefix out/desc
python analyze.py --data data/deviations\_full.csv.zip --figures --out-prefix out/m18
python diagnostics.py --data data/deviations\_full.csv.zip --out-prefix out/m18
python exploratory\_splits.py --data data/deviations\_full.csv.zip  # exploratory
python paper\_figures.py --data data/deviations\_full.csv.zip \\
       --gtfs static/MBTA\_GTFS\_20261114.zip --out-prefix out/paper
```

`out/desc\_by\_stop.csv` and `out/desc\_by\_date.csv` match the copies in
`data/`, and `analyze.py` prints the numbers in `docs/model\_results.md`.

### From the stored predictions (rebuilds the dataset, about 40 minutes)

Download `feed\_20261123T070335Z.db.gz` from the `v1.0` release, then:

```bash
gunzip -c feed\_20261123T070335Z.db.gz > feed\_window.db
sqlite3 feed\_window.db "DELETE FROM prediction WHERE service\_date > '20261116'; VACUUM;"
python export\_dataset.py --db feed\_window.db --gtfs static/ \\
       --routes 111 32 --out out/deviations.csv
python add\_covariates.py --data out/deviations.csv --gtfs static/ \\
       --routes 111 32 --out out/deviations\_full.csv
unzip -p data/deviations\_full.csv.zip | cmp - out/deviations\_full.csv \&\& echo identical
python exclusions\_by\_route.py --db feed\_window.db --routes 111 32 \\
       --kept 302078 251970
```

The sensitivity analyses rebuild the dataset with `--keep-unobserved`
(S1) or `--keep-stalled` (S2) added to `export\_dataset.py`, then run the
same steps (`docs/model\_results.md`, section 3).

### Tests

Each test is a script that prints PASS or FAIL:

```bash
for t in test\_timezone.py test\_gtfs\_versions.py test\_unobserved.py test\_pick\_routes.py test\_explorer\_data.py; do
  python "$t" || break
done
```

`test\_timezone.py` rebuilds a simulated dataset under five machine time
zones and fails if any byte differs. `test\_gtfs\_versions.py` and
`test\_unobserved.py` cover timetable-version selection and the
not-observed rule; `test\_pick\_routes.py` covers the route-selection
gates; `test\_explorer\_data.py` checks the explorer's data against the CSV.

### The online explorer

`explore.html` loads `data/explorer/`, and `assets/explore-core.js` does
the filtering and aggregation (no server; it uses the same definitions as
`describe.py`). Its numbers match `data/desc\_by\_stop.csv` and
`desc\_summary.txt`, and its unfiltered download is byte-identical to
the CSV in `data/deviations\_full.csv.zip`. After a change to the
dataset, rebuild its data with:

```bash
python make\_explorer\_data.py --data data/deviations\_full.csv.zip \\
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
|Feed checks and route choice|`verify\_feed.py`, `diagnose\_uncertainty.py`, `compare\_sources.py`, `pick\_routes.py`, `archive\_profile.py`, `check\_join.py`|
|Collection|`collect.py` (polls the feed), `store.py` (SQLite store), `agency\_time.py` (all time conversion)|
|Server operations|`setup\_server.sh`, `server\_check.sh`, `archive\_raw.sh`, `sync\_offsite.sh`, `pull\_backups.sh`|
|Matching and cleaning|`export\_dataset.py` (from the store), `build\_dataset.py` (from raw snapshots), `add\_covariates.py`|
|Validation|`handcheck.py`, `simulate.py`, `test\_\*.py`|
|Analysis and figures|`describe.py`, `analyze.py`, `diagnostics.py`, `exploratory\_splits.py`, `exclusions\_by\_route.py`, `paper\_figures.py`, `route\_map.py`|
|Web pages|`index.html` (project page), `explore.html` and `assets/explore-core.js` (explorer), `make\_explorer\_data.py`, `test\_explorer\_data.py`|
|Publishing|`publish/`: how this repository, its site and the data release are published to GitHub in a web browser (`publish/BROWSER.md`)|

`docs/pipeline.md` holds the pipeline's working notes: the matching rule,
the uncertainty codes, timezone handling and storage design.

## Data source

Derived from the Massachusetts Bay Transportation Authority's public
GTFS and GTFS-Realtime feeds. This project is not affiliated with or
endorsed by the agency, and the deviation measured here reflects what
the feed reports, which is not the agency's own on-time performance
measure.

