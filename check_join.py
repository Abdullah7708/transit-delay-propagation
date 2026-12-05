#!/usr/bin/env python3
"""
JOIN DIAGNOSTIC - does the realtime feed line up with the static GTFS?
Capstone: Delay Propagation in Public Transit

build_dataset.py joins realtime predictions to the timetable on

    (trip_id, stop_sequence)

If that key does not match, the dataset comes out empty - and it comes out
empty silently, at the end of five weeks of collection. This checks the
join BEFORE that happens, and says which of the three possible failures it
is:

  A. trip_id mismatch      - the feed names trips the static feed does not
                             contain (wrong GTFS version, or ADDED trips)
  B. stop_sequence mismatch - trip_ids line up but the sequence numbering
                             differs between the two feeds
  C. both fine              - the join works; something else was wrong

If it is B, the fix is to join on (trip_id, stop_id) instead, which this
also measures so you know whether that alternative actually works.

Usage:
    python check_join.py --file raw/tripupdates_*.pb --gtfs MBTA_GTFS.zip
    python check_join.py --file raw/tu.pb --gtfs MBTA_GTFS.zip --routes 1 66
"""
import argparse
import collections
import csv
import glob
import io
import random
import sys
import zipfile

from google.transit import gtfs_realtime_pb2 as rt


def load_static(gtfs_zip, routes):
    trips = {}                       # trip_id -> route_id
    by_trip_seq = {}                 # (trip_id, stop_sequence) -> stop_id
    by_trip_stop = set()             # (trip_id, stop_id)
    seqs = collections.defaultdict(list)
    with zipfile.ZipFile(gtfs_zip) as z:
        with z.open("trips.txt") as fh:
            for row in csv.DictReader(io.TextIOWrapper(fh, "utf-8-sig")):
                if routes and row["route_id"] not in routes:
                    continue
                trips[row["trip_id"]] = row["route_id"]
        with z.open("stop_times.txt") as fh:
            for row in csv.DictReader(io.TextIOWrapper(fh, "utf-8-sig")):
                tid = row["trip_id"]
                if tid not in trips:
                    continue
                seq = int(row["stop_sequence"])
                by_trip_seq[(tid, seq)] = row["stop_id"]
                by_trip_stop.add((tid, row["stop_id"]))
                seqs[tid].append(seq)
    return trips, by_trip_seq, by_trip_stop, seqs


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--file", required=True, nargs="+",
                    help="one or more .pb snapshots; shell globs work")
    ap.add_argument("--gtfs", required=True)
    ap.add_argument("--routes", nargs="*", default=None)
    args = ap.parse_args()

    routes = set(args.routes) if args.routes else None
    print("Loading static GTFS ...")
    trips, by_trip_seq, by_trip_stop, static_seqs = load_static(args.gtfs, routes)
    print(f"  {len(trips):,} trips, {len(by_trip_seq):,} scheduled stop-times")

    paths = sorted({q for pat in args.file
                    for q in (glob.glob(pat) or [pat])})
    rt_trips = set()
    rt_added = set()
    n_upd = 0
    hit_seq = miss_seq = 0
    hit_stop = miss_stop = 0
    rt_seqs = collections.defaultdict(list)
    examples = []

    for path in paths:
        feed = rt.FeedMessage()
        with open(path, "rb") as fh:
            feed.ParseFromString(fh.read())
        for ent in feed.entity:
            if not ent.HasField("trip_update"):
                continue
            tu = ent.trip_update
            if routes and (tu.trip.route_id or "") not in routes:
                continue
            tid = tu.trip.trip_id
            rt_trips.add(tid)
            if tu.trip.schedule_relationship == 1:
                rt_added.add(tid)
            for stu in tu.stop_time_update:
                if not stu.HasField("stop_sequence"):
                    continue
                n_upd += 1
                seq = stu.stop_sequence
                rt_seqs[tid].append(seq)
                if (tid, seq) in by_trip_seq:
                    hit_seq += 1
                else:
                    miss_seq += 1
                sid = stu.stop_id
                if sid:
                    if (tid, sid) in by_trip_stop:
                        hit_stop += 1
                    else:
                        miss_stop += 1
                if len(examples) < 5 and tid in trips and (tid, seq) not in by_trip_seq:
                    examples.append((tid, seq, sid,
                                     sorted(static_seqs[tid])[:8]))

    known = rt_trips & set(trips)
    unknown = rt_trips - set(trips)

    print(f"\n{len(paths)} snapshot(s), {n_upd:,} stop-time updates\n")
    print("=" * 70)
    print("TRIP IDS")
    print("=" * 70)
    print(f"  distinct trip_ids in the feed      {len(rt_trips):>9,}")
    print(f"  present in the static GTFS         {len(known):>9,}"
          f"  ({100*len(known)/max(len(rt_trips),1):.1f}%)")
    print(f"  NOT in the static GTFS             {len(unknown):>9,}")
    print(f"    of which marked ADDED            {len(rt_added & unknown):>9,}")
    if unknown:
        print(f"    examples: {sorted(unknown)[:3]}")

    print("\n" + "=" * 70)
    print("JOIN KEYS")
    print("=" * 70)
    tot_seq = hit_seq + miss_seq
    tot_stop = hit_stop + miss_stop
    print(f"  (trip_id, stop_sequence)  matched  {hit_seq:>9,} of {tot_seq:,}"
          f"  ({100*hit_seq/max(tot_seq,1):.1f}%)   <- what build_dataset.py uses")
    print(f"  (trip_id, stop_id)        matched  {hit_stop:>9,} of {tot_stop:,}"
          f"  ({100*hit_stop/max(tot_stop,1):.1f}%)   <- the alternative")

    if examples:
        print("\n" + "=" * 70)
        print("SEQUENCE NUMBERING, for trips that DO exist in both")
        print("=" * 70)
        for tid, seq, sid, static_head in examples:
            print(f"  trip {tid}")
            print(f"    feed says stop_sequence={seq} (stop_id={sid})")
            print(f"    static has sequences {static_head}...")

    print("\n" + "=" * 70)
    print("DIAGNOSIS")
    print("=" * 70)
    seq_rate = hit_seq / max(tot_seq, 1)
    stop_rate = hit_stop / max(tot_stop, 1)
    trip_rate = len(known) / max(len(rt_trips), 1)

    if trip_rate < 0.5:
        print("  A - TRIP ID MISMATCH. Most trips in the feed are not in this")
        print("      static GTFS at all. Either the zip is from a different")
        print("      service period, or you filtered --routes differently on")
        print("      the two sides. Re-download the static feed and retry.")
    elif seq_rate < 0.5 <= stop_rate:
        print("  B - STOP_SEQUENCE MISMATCH. The trips line up but the two")
        print("      feeds number stops differently, while (trip_id, stop_id)")
        print(f"      matches {100*stop_rate:.1f}% of the time.")
        print("      Fix: join on (trip_id, stop_id) and take stop_sequence")
        print("      from the STATIC feed, which is the ordering your")
        print("      hypothesis is about anyway.")
    elif seq_rate >= 0.5:
        print(f"  C - THE JOIN WORKS ({100*seq_rate:.1f}%). Whatever emptied the")
        print("      earlier run was something else - check the --routes filter")
        print("      and that the same static zip is passed to both scripts.")
    else:
        print("  Neither key matches well. Inspect the examples above before")
        print("      collecting anything.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
