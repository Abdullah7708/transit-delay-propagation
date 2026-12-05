#!/usr/bin/env python3
"""
EXPLORER DATA TEST

The online explorer (explore.html) loads data/explorer/ instead of the
39 MB CSV. This rebuilds the CSV from those files the same way the
explorer's "Download these rows" does for an unfiltered view, and fails
unless it matches the CSV inside data/deviations_full.csv.zip byte for
byte.

    python test_explorer_data.py
"""
import gzip
import json
import pathlib
import sys
import zipfile

import numpy as np

HERE = pathlib.Path(__file__).resolve().parent


def main():
    meta = json.loads((HERE / "data/explorer/meta.json").read_text())
    blob = gzip.decompress((HERE / "data/explorer/rows.bin.gz").read_bytes())
    n = meta["rows"]
    c = {k["name"]: np.frombuffer(blob, "<" + k["type"], n, k["offset"])
         for k in meta["columns"]}

    dates = [d["date"] for d in meta["dates"]]
    dtype = [d["day_type"] for d in meta["dates"]]
    routes, trips = meta["routes"], [t["id"] for t in meta["trips"]]
    stops = [s["id"] for s in meta["stops"]]
    tod = meta["tod_blocks"]
    null = meta["headway_null"]

    def block(s):
        h = (s // 3600) % 24
        return tod[0 if h < 6 else 1 if h < 9 else 2 if h < 15 else
                   3 if h < 19 else 4]

    lines = [meta["header"]]
    for i in range(n):
        s, d, hw = int(c["sched"][i]), int(c["dev"][i]), int(c["headway"][i])
        lines.append(
            f"{dates[c['date'][i]]},{routes[c['route'][i]]},"
            f"{trips[c['trip'][i]]},{c['seq'][i]},{stops[c['stop'][i]]},"
            f"{s},{s + d},{d},,{c['nstops'][i]},{'' if hw == null else hw},"
            f"{dtype[c['date'][i]]},{block(s)}")
    rebuilt = ("\r\n".join(lines) + "\r\n").encode()
    with zipfile.ZipFile(HERE / "data/deviations_full.csv.zip") as z:
        original = z.read("deviations_full.csv")

    if rebuilt != original:
        a = rebuilt.splitlines()
        b = original.splitlines()
        for k, (x, y) in enumerate(zip(a, b)):
            if x != y:
                print(f"FAIL: line {k + 1} differs\n  explorer: {x!r}\n"
                      f"  csv:      {y!r}")
                break
        else:
            print(f"FAIL: {len(a):,} lines rebuilt, {len(b):,} in the CSV")
        sys.exit(1)
    print(f"PASS: {n:,} rows rebuilt from data/explorer/ match "
          f"data/deviations_full.csv.zip byte for byte.")


if __name__ == "__main__":
    main()
