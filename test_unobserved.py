#!/usr/bin/env python3
"""
NOT-OBSERVED REGRESSION TEST
Capstone: Delay Propagation in Public Transit

The last prediction before arrival is only an observation if the trip was
still being tracked when the bus got there (build_dataset.py, NOT
OBSERVED). This builds the simulator fixture and breaks it twice:

  cancelled trip   66_d1_t5 vanishes from every snapshot after 07:10,
                   halfway along its route
  data ends        the last service day stops at 07:00

and checks, through BOTH storage paths, that:

  the paths agree byte for byte by default, with --keep-unobserved and
      with --keep-stalled
  the rows dropped are exactly those predicted to arrive more than
      SILENCE_LIMIT_S after the trip's last real-time prediction, and
      both breaks produce some
  every other row is unchanged, and the drop count is reported
  --keep-stalled never keeps a schedule-derived (uncertainty 300) row

    python test_unobserved.py
"""
import csv
import datetime as dt
import os
import pathlib
import shutil
import subprocess
import sys
import tempfile
from zoneinfo import ZoneInfo

from google.transit import gtfs_realtime_pb2

from build_dataset import SILENCE_LIMIT_S, UNOBSERVED

HERE = pathlib.Path(__file__).resolve().parent
PY = sys.executable
AGENCY = ZoneInfo("America/New_York")

CANCELLED = ("20261013", "66_d1_t5")
LAST_DAY = "20261016"


def run(*args):
    r = subprocess.run([PY, *map(str, args)], cwd=HERE, capture_output=True,
                       text=True, env=dict(os.environ, TZ="UTC"))
    if r.returncode != 0:
        print(r.stdout, r.stderr)
        raise SystemExit(f"failed: {' '.join(map(str, args))}")
    return r.stdout


def midnight(service_date):
    """GTFS service midnight: noon agency time minus 12 h."""
    d = dt.datetime.strptime(service_date, "%Y%m%d")
    return int(d.replace(hour=12, tzinfo=AGENCY).timestamp()) - 12 * 3600


def at(service_date, hhmm):
    h, m = map(int, hhmm.split(":"))
    return midnight(service_date) + h * 3600 + m * 60


def break_fixture(src, dst):
    """Write the broken copy; return each trip's last real-time prediction."""
    cancel_after = at(CANCELLED[0], "07:10")
    end = at(LAST_DAY, "07:00")
    last_rt = {}
    for path in sorted(src.rglob("tu_*.pb")):
        feed = gtfs_realtime_pb2.FeedMessage()
        feed.ParseFromString(path.read_bytes())
        ts = feed.header.timestamp
        if path.parent.name == LAST_DAY and ts > end:
            continue
        out = gtfs_realtime_pb2.FeedMessage()
        out.header.CopyFrom(feed.header)
        for ent in feed.entity:
            trip = (ent.trip_update.trip.start_date, ent.trip_update.trip.trip_id)
            if trip == CANCELLED and ts > cancel_after:
                continue
            out.entity.add().CopyFrom(ent)
            if any(s.arrival.time and (not s.arrival.HasField("uncertainty")
                                       or s.arrival.uncertainty < 300)
                   for s in ent.trip_update.stop_time_update):
                last_rt[trip] = max(last_rt.get(trip, 0), ts)
        target = dst / path.relative_to(src)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(out.SerializeToString())
    return last_rt


def load(path):
    with open(path, newline="") as fh:
        return {(r["service_date"], r["trip_id"], r["stop_sequence"]): r
                for r in csv.DictReader(fh)}


def main():
    tmp = pathlib.Path(tempfile.mkdtemp(prefix="unobserved_"))
    failures = []
    try:
        run("simulate.py", "--outdir", tmp / "sim")
        static = tmp / "sim" / "static.zip"
        raw = tmp / "cut" / "raw"
        last_rt = break_fixture(tmp / "sim" / "raw", raw)
        run("store.py", "--db", tmp / "f.db", "--from-raw", raw, "--routes", "66")

        outputs = {}
        for mode in ("", "--keep-unobserved", "--keep-stalled"):
            flags = [mode] if mode else []
            name = mode.lstrip("-") or "default"
            b = run("build_dataset.py", "--raw", raw, "--gtfs", static,
                    "--routes", "66", "--out", tmp / f"build_{name}.csv", *flags)
            e = run("export_dataset.py", "--db", tmp / "f.db", "--gtfs", static,
                    "--routes", "66", "--out", tmp / f"export_{name}.csv", *flags)
            if (tmp / f"build_{name}.csv").read_bytes() != \
                    (tmp / f"export_{name}.csv").read_bytes():
                failures.append(f"build_dataset and export_dataset differ ({name})")
            outputs[name] = (load(tmp / f"build_{name}.csv"), b, e)

        kept, out_b, out_e = outputs["default"]
        everything = outputs["keep-unobserved"][0]
        expected = {k for k, r in everything.items()
                    if midnight(k[0]) + int(r["observed_arrival_s"])
                    - last_rt[k[:2]] > SILENCE_LIMIT_S}
        dropped = everything.keys() - kept.keys()
        if dropped != expected:
            failures.append(f"dropped {len(dropped)} rows, expected {len(expected)} "
                            f"({len(dropped ^ expected)} differ)")
        if not any(k[:2] == CANCELLED for k in expected):
            failures.append("the cancelled trip produced no unobserved rows")
        if not any(k[0] == LAST_DAY for k in expected):
            failures.append("the end of the data produced no unobserved rows")
        if kept.keys() - everything.keys() or \
                any(kept[k] != everything[k] for k in kept):
            failures.append("rows that stay were changed")
        line = f"{UNOBSERVED:<34}{len(expected):>9,}"
        if line not in out_b or line not in out_e:
            failures.append(f"drop count not reported as {len(expected):,}")

        stalled = outputs["keep-stalled"][0]
        if any(r["uncertainty"] == "300" for r in stalled.values()):
            failures.append("--keep-stalled kept schedule-derived rows")
    finally:
        shutil.rmtree(tmp, ignore_errors=True)

    for f in failures:
        print(f"FAIL: {f}")
    if not failures:
        print(f"PASS: {len(expected):,} unobserved rows dropped through both "
              f"paths, the rest unchanged.")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
