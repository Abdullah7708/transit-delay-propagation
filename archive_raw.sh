#!/bin/bash
# archive_raw.sh — compress finished raw day folders, one verified .tar.xz
# per day (milestone 16). Run on the collector.
#
#   ./archive_raw.sh              every day folder except the newest (open)
#   ./archive_raw.sh 20261116     named days only (after the collector stops)
#
# Each archive is checked byte for byte against its folder (tar --diff)
# and its file count compared, before it is kept and its SHA-256 added to
# SHA256SUMS. A day whose archive exists is skipped, so a rerun resumes.
# Folders are never deleted: remove them by hand only once the archives
# are copied off the server and checked there (sha256sum -c SHA256SUMS).
#
# xz, not gzip: consecutive snapshots are near-identical and xz's window
# spans several files. On 200 snapshots gzip kept 35% and xz -3 kept 4.9%.
# Runs at the lowest CPU and I/O priority so the collector's polls are
# unaffected; one xz thread, ~35 MB of memory.
set -euo pipefail

RAW=${RAW:-$HOME/data/raw}
OUT=${OUT:-$HOME/data/archive}
mkdir -p "$OUT"
cd "$RAW"

if [ $# -eq 0 ]; then
  mapfile -t days < <(ls -d 2???????/ | tr -d / | sort | head -n -1)
else
  days=("$@")
fi

low() { nice -n 19 ionice -c3 "$@"; }

for d in "${days[@]}"; do
  [ -d "$d" ] || { echo "$d: no such folder" >&2; exit 1; }
  a="$OUT/raw_$d.tar.xz"
  if [ -f "$a" ]; then echo "$d: archived already, skipped"; continue; fi

  t0=$(date +%s)
  n=$(find "$d" -type f | wc -l)
  low tar cf - "$d" | low xz -3 -T1 > "$a.part"

  # Every file in the archive matches the folder (content, size, mtime) ...
  if ! low xz -dc "$a.part" | tar df - >/dev/null; then
    echo "$d: ARCHIVE DIFFERS FROM FOLDER" >&2; rm -f "$a.part"; exit 1
  fi
  # ... and every file in the folder is in the archive.
  m=$(low xz -dc "$a.part" | tar tf - | grep -vc '/$')
  if [ "$m" -ne "$n" ]; then
    echo "$d: $m files archived, $n in folder" >&2; rm -f "$a.part"; exit 1
  fi

  mv "$a.part" "$a"
  (cd "$OUT" && sha256sum "raw_$d.tar.xz" >> SHA256SUMS)
  echo "$d: $n files, $(du -sh "$d" | cut -f1) -> $(du -h "$a" | cut -f1)," \
       "$(( $(date +%s) - t0 )) s, verified"
done
