#!/usr/bin/env python3
"""
STORAGE - SQLite prediction store
Capstone: Delay Propagation in Public Transit

An alternative to keeping every raw .pb snapshot on disk.

WHY NOT JUST STORE THE FINAL ANSWER
-----------------------------------
The tempting move is to compute the deviation as data arrives and keep
one row per stop. That is the smallest possible store - and it destroys
your ability to change the matching rule later. Milestone 12 asks you to
hand-validate the matcher against the underlying data; if all you kept
was its output, there is nothing to validate against.

WHAT THIS KEEPS INSTEAD
-----------------------
Every stop-time prediction, but only when it CHANGES. The feed republishes
the same prediction every 30 seconds; storing the repeats is what makes
the raw archive large. Keeping the change points preserves the full
prediction trajectory for each stop, so you can:

  * re-derive the dataset under any matching rule, not just the current one
  * hand-validate the matcher (milestone 12)
  * additionally analyse how prediction error shrinks as a bus approaches,
    which the raw archive supports but which nothing else in the pipeline
    currently looks at

and it drops the redundancy that makes the .pb archive big.

SCHEMA
------
prediction    one row per (trip, stop, snapshot) where the prediction changed
snapshot_log  one row per successful poll - needed to distinguish "no
              prediction" from "collector was down"
gap           one row per failed poll, written by collect.py alongside
              raw/gaps.log from the same timestamp. --gaps imports a
              gaps.log (idempotent) for polls that failed before the
              collector wrote here.

The snapshot_log matters. Without it an absence in `prediction` is
ambiguous, and gaps are data you have to report.

Usage:
    python store.py --db feed.db --from-raw raw/        # backfill from .pb
    python store.py --db feed.db --gaps raw/gaps.log  # import past gaps
    python store.py --db feed.db --stats
"""
import argparse
import collections
import datetime as dt
import pathlib
import sqlite3
import sys

from google.transit import gtfs_realtime_pb2

from agency_time import service_date_for
from build_dataset import snapshot_paths

SCHEMA = """
PRAGMA journal_mode=WAL;

CREATE TABLE IF NOT EXISTS prediction (
    service_date  TEXT    NOT NULL,
    route_id      TEXT    NOT NULL,
    trip_id       TEXT    NOT NULL,
    stop_sequence INTEGER NOT NULL,
    stop_id       TEXT,
    snapshot_ts   INTEGER NOT NULL,
    predicted_ts  INTEGER NOT NULL,
    uncertainty   INTEGER,
    PRIMARY KEY (service_date, trip_id, stop_sequence, snapshot_ts)
) WITHOUT ROWID;

CREATE INDEX IF NOT EXISTS idx_pred_route
    ON prediction (route_id, service_date);

CREATE TABLE IF NOT EXISTS snapshot_log (
    snapshot_ts INTEGER PRIMARY KEY,
    ingested_at INTEGER NOT NULL,
    n_entities  INTEGER,
    n_changed   INTEGER
);

CREATE TABLE IF NOT EXISTS gap (
    at_ts  INTEGER NOT NULL,
    reason TEXT
);
"""


def connect(path):
    conn = sqlite3.connect(path, timeout=30)
    conn.executescript(SCHEMA)
    return conn


def log_gap(conn, at_ts, reason):
    """Record one failed poll, unless that exact gap is already there."""
    cur = conn.execute(
        "INSERT INTO gap SELECT ?, ? WHERE NOT EXISTS "
        "(SELECT 1 FROM gap WHERE at_ts = ? AND reason IS ?)",
        (at_ts, reason, at_ts, reason))
    return cur.rowcount


def import_gaps(conn, gaps_log):
    """Load a collector gaps.log (<ISO time with offset>TAB<reason>)."""
    added = bad = 0
    with open(gaps_log) as fh:
        for line in fh:
            stamp, _, reason = line.rstrip("\n").partition("\t")
            try:
                at_ts = int(dt.datetime.fromisoformat(stamp).timestamp())
            except ValueError:
                bad += 1
                continue
            added += log_gap(conn, at_ts, reason)
    conn.commit()
    print(f"{added:,} gaps imported from {gaps_log}"
          + (f" ({bad} unparseable lines skipped)" if bad else ""))


class Ingestor:
    """Holds the last-seen prediction per key so repeats can be skipped.

    The cache is pruned of keys whose predicted time has passed, otherwise
    it grows without bound over a five-week run.
    """

    def __init__(self, min_delta=0, routes=None):
        self.last = {}
        self.min_delta = min_delta
        self.routes = set(routes) if routes else None
        self.seen_snapshots = set()

    def prune(self, now_ts):
        stale = [k for k, (p, _) in self.last.items() if p < now_ts - 3600]
        for k in stale:
            del self.last[k]
        return len(stale)

    def ingest(self, conn, blob):
        feed = gtfs_realtime_pb2.FeedMessage()
        feed.ParseFromString(blob)
        snap_ts = feed.header.timestamp
        if not snap_ts or snap_ts in self.seen_snapshots:
            return 0, 0
        self.seen_snapshots.add(snap_ts)

        rows = []
        for ent in feed.entity:
            if not ent.HasField("trip_update"):
                continue
            tu = ent.trip_update
            route = tu.trip.route_id or ""
            if self.routes and route not in self.routes:
                continue
            tid = tu.trip.trip_id
            service_date = tu.trip.start_date or service_date_for(snap_ts)

            for stu in tu.stop_time_update:
                if not stu.HasField("stop_sequence"):
                    continue
                ev = stu.arrival if stu.HasField("arrival") else None
                if ev is None or not ev.time:
                    continue
                unc = ev.uncertainty if ev.HasField("uncertainty") else None
                key = (service_date, tid, stu.stop_sequence)

                prev = self.last.get(key)
                if prev is not None:
                    prev_pred, prev_unc = prev
                    # unchanged prediction AND unchanged uncertainty -> skip.
                    # uncertainty is part of the test because a switch from
                    # 300 to a real value is a meaningful event even when the
                    # predicted time happens not to move.
                    if (abs(ev.time - prev_pred) <= self.min_delta
                            and unc == prev_unc):
                        continue
                self.last[key] = (ev.time, unc)
                rows.append((service_date, route, tid, stu.stop_sequence,
                             stu.stop_id or None, snap_ts, ev.time, unc))

        if rows:
            conn.executemany(
                "INSERT OR IGNORE INTO prediction VALUES (?,?,?,?,?,?,?,?)",
                rows)
        conn.execute(
            "INSERT OR IGNORE INTO snapshot_log VALUES (?,?,?,?)",
            (snap_ts, int(dt.datetime.now().timestamp()),
             len(feed.entity), len(rows)))
        self.prune(snap_ts)
        return len(rows), 1


def backfill(conn, raw_root, min_delta, routes):
    files = snapshot_paths(raw_root)
    if not files:
        print(f"No .pb files under {raw_root}", file=sys.stderr)
        return 1
    print(f"Ingesting {len(files):,} snapshots ...")
    ing = Ingestor(min_delta=min_delta, routes=routes)
    total_rows = total_snaps = 0
    for i, path in enumerate(files, 1):
        try:
            n, s = ing.ingest(conn, path.read_bytes())
        except Exception as exc:
            print(f"  ! {path.name}: {exc}", file=sys.stderr)
            continue
        total_rows += n
        total_snaps += s
        if i % 500 == 0:
            conn.commit()
            print(f"  {i:,}/{len(files):,}  {total_rows:,} rows")
    conn.commit()
    print(f"\n{total_snaps:,} snapshots -> {total_rows:,} change rows")
    if total_snaps:
        print(f"  {total_rows/total_snaps:.1f} rows per snapshot")
    return 0


def stats(conn):
    q = conn.execute
    n_pred = q("SELECT COUNT(*) FROM prediction").fetchone()[0]
    n_snap = q("SELECT COUNT(*) FROM snapshot_log").fetchone()[0]
    n_gap = q("SELECT COUNT(*) FROM gap").fetchone()[0]
    print(f"prediction rows : {n_pred:,}")
    print(f"snapshots logged: {n_snap:,}")
    print(f"gaps logged     : {n_gap:,}")
    if not n_pred:
        return 0

    n_keys = q("SELECT COUNT(*) FROM (SELECT DISTINCT service_date, trip_id, "
               "stop_sequence FROM prediction)").fetchone()[0]
    print(f"distinct stop-times: {n_keys:,}"
          f"  ({n_pred/max(n_keys,1):.1f} predictions each)")

    print("\nby uncertainty")
    for unc, n in q("SELECT uncertainty, COUNT(*) FROM prediction "
                    "GROUP BY uncertainty ORDER BY COUNT(*) DESC LIMIT 8"):
        label = ("realtime" if unc is not None and unc < 300 else
                 "schedule-derived" if unc == 300 else
                 "stalled" if unc == 301 else
                 "absent" if unc is None else "invalid")
        print(f"  {str(unc):>6}  {n:>10,}  {label}")

    print("\nby route")
    for route, n, d in q("SELECT route_id, COUNT(*), "
                         "COUNT(DISTINCT service_date) FROM prediction "
                         "GROUP BY route_id ORDER BY COUNT(*) DESC LIMIT 10"):
        print(f"  {route:<8}{n:>12,} rows  {d} service days")
    return 0


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--db", required=True)
    ap.add_argument("--from-raw", help="directory of .pb snapshots to ingest")
    ap.add_argument("--gaps", help="collector gaps.log to import")
    ap.add_argument("--stats", action="store_true")
    ap.add_argument("--routes", nargs="*", default=None)
    ap.add_argument("--min-delta", type=int, default=0,
                    help="ignore prediction moves of <= N seconds (default 0, "
                         "meaning store every change)")
    args = ap.parse_args()

    conn = connect(args.db)
    try:
        if args.from_raw:
            rc = backfill(conn, args.from_raw, args.min_delta, args.routes)
            if rc:
                return rc
            gaps_log = pathlib.Path(args.from_raw) / "gaps.log"
            if not args.gaps and gaps_log.is_file():
                args.gaps = gaps_log
        if args.gaps:
            import_gaps(conn, args.gaps)
        if args.stats or not (args.from_raw or args.gaps):
            stats(conn)
    finally:
        conn.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
