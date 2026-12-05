#!/usr/bin/env python3
"""
STEP 2 - COLLECTOR
Capstone: Delay Propagation in Public Transit

Polls the TripUpdates feed at a fixed interval and writes every response
to disk untouched. It does NOT parse or summarise: raw snapshots mean the
whole dataset can be rebuilt later if the matching rule changes, which it
will. Parsing on the way in is the classic way to lose a month of data.

Also snapshots the static GTFS whenever the agency publishes a new one,
using the Last-Modified header. Without this, trips get matched against a
schedule that was not in force when they ran.

Failed polls - network errors and non-200 / empty responses alike - go
to raw/gaps.log and, with --db, to the store's gap table, from the same
timestamp so the two always agree.

Run under a supervisor so it restarts on failure:
    nohup python collect.py > collect.log 2>&1 &
or as a systemd unit / a container with restart:always.

Usage:
    python collect.py                     # 30s interval, ./raw
    python collect.py --interval 60
    python collect.py --outdir /data/raw
"""
import argparse
import datetime as dt
import pathlib
import signal
import sys
import time

import requests

from agency_time import agency_now

TRIPUPDATES = "https://cdn.mbta.com/realtime/TripUpdates.pb"
STATIC_GTFS = "https://cdn.mbta.com/MBTA_GTFS.zip"

_stop = False


def _handle(signum, frame):
    global _stop
    _stop = True
    print("\nShutdown signal received; finishing current cycle.", flush=True)


def log(msg):
    """Agency time and UTC only. The operator's own clock is not part of
    this study and does not belong in a log that ships with the dataset."""
    print(f"{agency_now():%Y-%m-%d %H:%M:%S %Z} / "
          f"{dt.datetime.now(dt.timezone.utc):%H:%M:%S}Z  {msg}", flush=True)


def record_gap(outdir, conn, reason):
    """A gap is data. Record it rather than letting it vanish."""
    now = agency_now()
    reason = " ".join(str(reason).split())    # one line, no tabs
    with open(outdir / "gaps.log", "a") as fh:
        fh.write(f"{now.isoformat()}\t{reason}\n")
    if conn is not None:
        import store
        try:
            store.log_gap(conn, int(now.timestamp()), reason)
            conn.commit()
        except Exception as exc:
            log(f"gap not stored in db ({exc}); gaps.log has it")


def poll_static(outdir, state):
    """Download the static GTFS only when it has changed."""
    try:
        head = requests.head(STATIC_GTFS, timeout=30)
        lm = head.headers.get("Last-Modified")
        if lm and lm == state.get("static_lm"):
            return
        r = requests.get(STATIC_GTFS, timeout=180)
        r.raise_for_status()
        stamp = agency_now().strftime("%Y%m%d")
        path = outdir / "static" / f"MBTA_GTFS_{stamp}.zip"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(r.content)
        state["static_lm"] = lm
        log(f"static GTFS updated ({len(r.content):,} bytes) -> {path.name}")
    except Exception as exc:
        log(f"static GTFS check failed: {exc}")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--interval", type=int, default=30,
                    help="seconds between polls (default 30)")
    ap.add_argument("--outdir", default="raw")
    ap.add_argument("--static-every", type=int, default=2880,
                    help="check static GTFS every N cycles (default ~24h at 30s)")
    ap.add_argument("--db", default=None,
                    help="also ingest each snapshot into this SQLite store")
    ap.add_argument("--routes", nargs="*", default=None,
                    help="with --db, store only these routes")
    ap.add_argument("--min-delta", type=int, default=0,
                    help="with --db, ignore prediction moves of <= N seconds")
    ap.add_argument("--no-raw", action="store_true",
                    help="with --db, do not also keep the .pb files. Only use "
                         "this once the pilot has shown the store is sound - "
                         "the raw files are what lets you rebuild everything")
    args = ap.parse_args()

    if args.no_raw and not args.db:
        print("--no-raw requires --db, otherwise nothing is kept at all.",
              file=sys.stderr)
        return 2

    signal.signal(signal.SIGINT, _handle)
    signal.signal(signal.SIGTERM, _handle)

    outdir = pathlib.Path(args.outdir)
    outdir.mkdir(parents=True, exist_ok=True)
    state = {}

    conn = ingestor = None
    if args.db:
        import store
        conn = store.connect(args.db)
        ingestor = store.Ingestor(min_delta=args.min_delta, routes=args.routes)
        log(f"SQLite store: {args.db}"
            + (f" (routes {' '.join(args.routes)})" if args.routes else "")
            + ("  [raw .pb retained]" if not args.no_raw else "  [raw .pb OFF]"))

    log(f"collector starting: every {args.interval}s -> {outdir.resolve()}")
    poll_static(outdir, state)

    cycle = 0
    ok = fail = 0
    while not _stop:
        started = time.time()
        cycle += 1
        try:
            r = requests.get(TRIPUPDATES, timeout=25)
            if r.status_code == 200 and r.content:
                if not args.no_raw:
                    # Folders are AGENCY service days. Naming them by the
                    # machine's date puts the agency's afternoon peak into
                    # the following day's folder whenever the machine is
                    # east of the agency, making per-day counts meaningless.
                    now_agency = agency_now()
                    stamp = now_agency.strftime("%Y%m%dT%H%M%S")
                    day = outdir / now_agency.strftime("%Y%m%d")
                    day.mkdir(exist_ok=True)
                    (day / f"tu_{stamp}.pb").write_bytes(r.content)
                if conn is not None:
                    try:
                        ingestor.ingest(conn, r.content)
                        conn.commit()
                    except Exception as exc:
                        # never let a store problem stop collection - the
                        # .pb on disk is still the source of truth
                        log(f"store ingest failed: {exc}")
                ok += 1
            else:
                fail += 1
                reason = (f"HTTP {r.status_code}" if r.status_code != 200
                          else "HTTP 200 with empty body")
                record_gap(outdir, conn, reason)
                log(f"unexpected response: {reason}; logged as a gap")
        except Exception as exc:
            fail += 1
            record_gap(outdir, conn, exc)
            log(f"poll failed ({exc}); logged as a gap")

        if cycle % 60 == 0:
            log(f"cycle {cycle}: {ok} ok, {fail} failed")
        if cycle % args.static_every == 0:
            poll_static(outdir, state)

        elapsed = time.time() - started
        time.sleep(max(0.0, args.interval - elapsed))

    log(f"collector stopped after {cycle} cycles ({ok} ok, {fail} failed)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
