#!/usr/bin/env python3
"""
TIMETABLE-VERSION AND GAP REGRESSION TEST
Capstone: Delay Propagation in Public Transit

The agency republishes its static GTFS mid-collection. Matching every day
against one zip silently scores some days against a timetable that was not
in force. This builds the simulator fixture with two timetable versions:

  STATIC_20261001.zip   the simulator's timetable
  STATIC_20261014.zip   every trip t moved 600 + 60*t seconds later
                        (so headway 10 -> 11 min), and the last day's
                        trips removed

and checks, through BOTH storage paths, that:

  12-13 Oct   match the first version            deviation unchanged
  14-15 Oct   match the second version           deviation - (600 + 60t)
  16 Oct      trip absent from the version in    deviation unchanged,
              force, so falls back to the first  counted as fallback

and that add_covariates takes headway from the same version. It also
checks that importing a gaps.log into the store twice adds each gap once.

    python test_gtfs_versions.py
"""
import csv
import io
import os
import pathlib
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import zipfile

HERE = pathlib.Path(__file__).resolve().parent
PY = sys.executable


def run(*args):
    r = subprocess.run([PY, *map(str, args)], cwd=HERE, capture_output=True,
                       text=True, env=dict(os.environ, TZ="UTC"))
    if r.returncode != 0:
        print(r.stdout, r.stderr)
        raise SystemExit(f"failed: {' '.join(map(str, args))}")
    return r.stdout


def shifted(src, dst):
    """Second timetable version: later trips, last day's trips removed."""
    with zipfile.ZipFile(src) as zin, \
            zipfile.ZipFile(dst, "w", zipfile.ZIP_DEFLATED) as zout:
        for name in zin.namelist():
            rows = list(csv.DictReader(io.TextIOWrapper(zin.open(name))))
            cols = list(rows[0])
            rows = [r for r in rows if "_d4_" not in r["trip_id"]]
            if name == "stop_times.txt":
                for r in rows:
                    t = int(r["trip_id"].rsplit("_t", 1)[1])
                    for c in ("arrival_time", "departure_time"):
                        h, m, s = map(int, r[c].split(":"))
                        x = h * 3600 + m * 60 + s + 600 + 60 * t
                        r[c] = f"{x//3600:02d}:{x//60%60:02d}:{x%60:02d}"
            buf = io.StringIO()
            w = csv.DictWriter(buf, fieldnames=cols)
            w.writeheader()
            w.writerows(rows)
            zout.writestr(name, buf.getvalue())


def load(path):
    with open(path, newline="") as fh:
        return {(r["service_date"], r["trip_id"], r["stop_sequence"]): r
                for r in csv.DictReader(fh)}


def main():
    tmp = pathlib.Path(tempfile.mkdtemp(prefix="gtfsver_"))
    failures = []
    try:
        run("simulate.py", "--outdir", tmp / "sim")
        sim = tmp / "sim"
        static = tmp / "static"
        static.mkdir()
        shutil.copy(sim / "static.zip", static / "STATIC_20261001.zip")
        shifted(sim / "static.zip", static / "STATIC_20261014.zip")

        run("build_dataset.py", "--raw", sim / "raw", "--gtfs", sim / "static.zip",
            "--routes", "66", "--out", tmp / "base.csv")
        out = run("build_dataset.py", "--raw", sim / "raw", "--gtfs", static,
                  "--routes", "66", "--out", tmp / "build.csv")
        if "1,200 rows matched outside the version" not in out:
            failures.append("fallback count not reported as 1,200")

        run("store.py", "--db", tmp / "f.db", "--from-raw", sim / "raw",
            "--routes", "66")
        run("export_dataset.py", "--db", tmp / "f.db", "--gtfs", static,
            "--routes", "66", "--out", tmp / "export.csv")
        if (tmp / "build.csv").read_bytes() != (tmp / "export.csv").read_bytes():
            failures.append("build_dataset and export_dataset differ")

        base, build = load(tmp / "base.csv"), load(tmp / "build.csv")
        if base.keys() != build.keys():
            failures.append(f"row sets differ: {len(base)} vs {len(build)}")
        wrong = 0
        for key, row in build.items():
            sd, tid, _ = key
            t = int(tid.rsplit("_t", 1)[1])
            shift = 600 + 60 * t if sd in ("20261014", "20261015") else 0
            if int(row["deviation_s"]) != int(base[key]["deviation_s"]) - shift:
                wrong += 1
        if wrong:
            failures.append(f"{wrong:,} rows matched against the wrong version")

        run("add_covariates.py", "--data", tmp / "build.csv", "--gtfs", static,
            "--out", tmp / "full.csv")
        with open(tmp / "full.csv", newline="") as fh:
            for row in csv.DictReader(fh):
                if not row["headway_s"]:
                    continue
                want = 660 if row["service_date"] in ("20261014", "20261015") else 600
                if int(row["headway_s"]) != want:
                    failures.append(f"headway {row['headway_s']} on "
                                    f"{row['service_date']}, expected {want}")
                    break

        gaps = tmp / "gaps.log"
        gaps.write_text("2026-10-20T03:15:02.123456-04:00\tread timed out\n"
                        "2026-11-01T01:30:00-05:00\tHTTP 503\n"
                        "garbage line\n")
        for _ in range(2):
            run("store.py", "--db", tmp / "f.db", "--gaps", gaps)
        with sqlite3.connect(tmp / "f.db") as conn:
            got = conn.execute("SELECT at_ts, reason FROM gap ORDER BY at_ts").fetchall()
        if got != [(1792480502, "read timed out"), (1793514600, "HTTP 503")]:
            failures.append(f"gap import wrong: {got}")
    finally:
        shutil.rmtree(tmp, ignore_errors=True)

    for f in failures:
        print(f"FAIL: {f}")
    if not failures:
        print("PASS: per-date timetables, fallback, headways and gap import.")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
