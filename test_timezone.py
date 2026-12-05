#!/usr/bin/env python3
"""
TIMEZONE REGRESSION TEST
Capstone: Delay Propagation in Public Transit

The dataset must come out identical no matter where the machine running it
sits. Before agency_time.py existed it did not: the same simulator input
produced 6,000 rows under the zone that generated the fixture and 0 under
UTC or America/New_York, with no error - the plausibility guard silently
rejected every row because observed times were computed against the wrong
midnight.

This regenerates the fixture and rebuilds the dataset under four zones
spanning the globe, and fails if any byte differs.

    python test_timezone.py
"""
import filecmp
import hashlib
import os
import pathlib
import shutil
import subprocess
import sys
import tempfile

# A wide spread of offsets, east and west of the agency, so a machine-local
# conversion cannot survive unnoticed. The operator's own zone is not among
# them and is never stored anywhere in this project.
ZONES = ["UTC", "America/New_York", "America/Los_Angeles",
         "Europe/London", "Pacific/Auckland"]
HERE = pathlib.Path(__file__).resolve().parent


def run(zone, workdir):
    env = dict(os.environ, TZ=zone)
    sim = workdir / "sim"
    out = workdir / f"dev_{zone.replace('/', '_')}.csv"
    subprocess.run([sys.executable, str(HERE / "simulate.py"),
                    "--outdir", str(sim)],
                   env=env, cwd=HERE, check=True,
                   stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
    r = subprocess.run([sys.executable, str(HERE / "build_dataset.py"),
                        "--raw", str(sim / "raw"),
                        "--gtfs", str(sim / "static.zip"),
                        "--routes", "66", "--out", str(out)],
                       env=env, cwd=HERE, capture_output=True, text=True)
    if r.returncode != 0:
        print(r.stderr)
        raise SystemExit(f"build_dataset failed under TZ={zone}")
    n = sum(1 for _ in open(out)) - 1
    digest = hashlib.sha256(open(out, "rb").read()).hexdigest()[:16]
    shutil.rmtree(sim, ignore_errors=True)
    return n, digest, out


def main():
    tmp = pathlib.Path(tempfile.mkdtemp(prefix="tztest_"))
    print(f"{'timezone':<22}{'rows':>8}  sha256[:16]")
    print("-" * 52)
    results = {}
    try:
        for z in ZONES:
            n, digest, path = run(z, tmp)
            results[z] = (n, digest, path)
            print(f"{z:<22}{n:>8,}  {digest}")

        print("-" * 52)
        counts = {n for n, _, _ in results.values()}
        digests = {d for _, d, _ in results.values()}
        ok = True

        if len(counts) != 1:
            print(f"FAIL: row counts differ across timezones: {sorted(counts)}")
            ok = False
        elif counts == {0}:
            print("FAIL: every timezone produced an empty dataset")
            ok = False

        if len(digests) != 1:
            print(f"FAIL: file contents differ across timezones")
            base = ZONES[0]
            for z in ZONES[1:]:
                same = filecmp.cmp(results[base][2], results[z][2], shallow=False)
                print(f"  {base} vs {z}: {'same' if same else 'DIFFERENT'}")
            ok = False

        if ok:
            n = counts.pop()
            print(f"PASS: {n:,} identical rows under all "
                  f"{len(ZONES)} timezones.")
        return 0 if ok else 1
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    sys.exit(main())
