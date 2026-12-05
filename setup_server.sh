#!/usr/bin/env bash
# =====================================================================
# COLLECTION SERVER SETUP
# Capstone: Delay Propagation in Public Transit
#
# Run once on a fresh Ubuntu VM, as the default 'ubuntu' user:
#
#     curl -O https://raw.githubusercontent.com/<you>/transit-capstone/main/setup_server.sh
#     chmod +x setup_server.sh
#     ./setup_server.sh --repo https://github.com/<you>/transit-capstone.git
#
# Idempotent: safe to re-run. If the VM is lost, re-running rebuilds it.
#
# WHAT IT DOES NOT DO
#   - create the Oracle account or instance (console steps, see README)
#   - open firewall ports: the collector makes outbound requests only,
#     so nothing needs to listen
# =====================================================================
set -euo pipefail

REPO=""
ROUTES="111 32"
DATA_DIR="$HOME/data"
APP_DIR="$HOME/transit_pipeline"
HARDEN_SSH=1
FULL_STACK=0

while [[ $# -gt 0 ]]; do
  case "$1" in
    --repo)      REPO="$2"; shift 2 ;;
    --routes)    ROUTES="$2"; shift 2 ;;
    --no-harden) HARDEN_SSH=0; shift ;;
    --full)      FULL_STACK=1; shift ;;
    -h|--help)   sed -n '2,20p' "$0"; exit 0 ;;
    *) echo "unknown option: $1" >&2; exit 2 ;;
  esac
done

say() { printf '\n\033[1m==> %s\033[0m\n' "$*"; }

# ---------------------------------------------------------------------
say "1/10 Clock: UTC"
# Every stored timestamp is UTC or agency-local. A server on any other
# zone makes its logs disagree with the dataset.
sudo timedatectl set-timezone UTC
timedatectl | grep -E 'Time zone|synchronized'

# ---------------------------------------------------------------------
say "2/10 Swap (small shapes need it)"
# VM.Standard.E2.1.Micro has 1 GB and no swap by default. pip resolving
# wheels can exhaust that and get OOM-killed halfway through, leaving a
# broken venv that is confusing to diagnose. 2 GB of swap costs nothing
# on a 180 GB volume.
mem_mb=$(free -m | awk '/^Mem:/{print $2}')
if [[ "$mem_mb" -lt 2048 && ! -f /swapfile ]]; then
  sudo fallocate -l 2G /swapfile
  sudo chmod 600 /swapfile
  sudo mkswap /swapfile >/dev/null
  sudo swapon /swapfile
  grep -q '^/swapfile' /etc/fstab || echo '/swapfile none swap sw 0 0' | sudo tee -a /etc/fstab >/dev/null
  echo "added 2 GB swap (${mem_mb} MB RAM detected)"
else
  echo "${mem_mb} MB RAM; no swap needed"
fi

say "3/10 Packages and unattended security updates"
sudo apt-get update -qq
sudo DEBIAN_FRONTEND=noninteractive apt-get -yq upgrade
sudo DEBIAN_FRONTEND=noninteractive apt-get -yq install \
     python3-venv python3-pip git unattended-upgrades rsync sqlite3
sudo systemctl enable --now unattended-upgrades

# ---------------------------------------------------------------------
say "4/10 SSH hardening"
if [[ "$HARDEN_SSH" -eq 1 ]]; then
  if [[ -s "$HOME/.ssh/authorized_keys" ]]; then
    sudo sed -i 's/^#*PasswordAuthentication.*/PasswordAuthentication no/' \
         /etc/ssh/sshd_config
    sudo sed -i 's/^#*PermitRootLogin.*/PermitRootLogin no/' \
         /etc/ssh/sshd_config
    sudo systemctl reload ssh
    echo "password auth disabled; key-only login"
    echo
    echo "  !! BEFORE CLOSING THIS SESSION: open a SECOND ssh connection"
    echo "     and confirm it works. Locking yourself out of an unattended"
    echo "     collector is a bad five weeks."
  else
    echo "no authorized_keys found - SKIPPING hardening rather than risk"
    echo "locking you out. Re-run with your key in place."
  fi
else
  echo "skipped (--no-harden)"
fi

# ---------------------------------------------------------------------
say "5/10 Pipeline"
if [[ -n "$REPO" && ! -d "$APP_DIR/.git" ]]; then
  git clone "$REPO" "$APP_DIR"
elif [[ -d "$APP_DIR/.git" ]]; then
  git -C "$APP_DIR" pull --ff-only || echo "(pull skipped)"
else
  echo "No --repo given and $APP_DIR is not a checkout." >&2
  echo "Clone it yourself, then re-run." >&2
  exit 1
fi

python3 -m venv "$APP_DIR/.venv"
"$APP_DIR/.venv/bin/pip" install -q --upgrade pip
# The server only COLLECTS. pandas/statsmodels/matplotlib are ~500 MB and
# are needed for analysis, which you run on the data after pulling it
# down - not here. --full installs them anyway if you want to analyse
# in place.
if [[ "$FULL_STACK" -eq 1 ]]; then
  "$APP_DIR/.venv/bin/pip" install -q \
      requests gtfs-realtime-bindings pandas statsmodels matplotlib
  echo "full analysis stack installed"
else
  "$APP_DIR/.venv/bin/pip" install -q requests gtfs-realtime-bindings
  echo "collection-only stack (use --full to add pandas/statsmodels/matplotlib)"
fi
mkdir -p "$DATA_DIR/raw"

# ---------------------------------------------------------------------
say "6/10 Feed reachable from THIS machine"
# The server sits on a different network from your laptop. Verifying from
# the laptop proves nothing about the server.
set +e
"$APP_DIR/.venv/bin/python" "$APP_DIR/verify_feed.py" --routes $ROUTES | tail -20
rc=${PIPESTATUS[0]}
set -e
case "$rc" in
  0) echo "PASS" ;;
  3) echo "INCONCLUSIVE - outside agency service hours (11:00-02:00 UTC)." ;;
  *) echo "verify_feed exited $rc - investigate before starting collection." ;;
esac

# ---------------------------------------------------------------------
say "7/10 systemd unit"
# nohup does not survive a reboot, and Oracle migrates free-tier hosts
# without warning. systemd restarts the collector after a crash, an
# unattended-upgrade reboot, or a host migration.
sudo tee /etc/systemd/system/gtfs-collector.service >/dev/null <<EOF
[Unit]
Description=GTFS-Realtime collector (capstone)
After=network-online.target
Wants=network-online.target

[Service]
Type=simple
User=$USER
WorkingDirectory=$APP_DIR
Environment=TZ=UTC
ExecStart=$APP_DIR/.venv/bin/python $APP_DIR/collect.py \\
  --outdir $DATA_DIR/raw \\
  --db $DATA_DIR/feed.db \\
  --routes $ROUTES
Restart=always
RestartSec=10
StandardOutput=append:$DATA_DIR/collect.log
StandardError=append:$DATA_DIR/collect.log

[Install]
WantedBy=multi-user.target
EOF
sudo systemctl daemon-reload
sudo systemctl enable gtfs-collector
echo "unit installed and enabled (NOT started - start it when you mean to)"

# ---------------------------------------------------------------------
say "8/10 Log rotation and disk"
sudo tee /etc/logrotate.d/gtfs >/dev/null <<EOF
$DATA_DIR/collect.log {
  weekly
  rotate 6
  compress
  missingok
  notifempty
  copytruncate
}
EOF
df -h / | awk 'NR==1 || /\//'
echo "five weeks of snapshots is roughly 2.9 GB; the 47 GB boot volume is ample"

# ---------------------------------------------------------------------
say "9/10 Idle-reclamation guard"
# Oracle reclaims Always Free instances that are idle on ALL of CPU,
# network and (A1 only) memory at the 95th percentile over 7 days.
# A 30-second poll is near-zero CPU, which is exactly that profile.
# This keeps one core meaningfully busy for a few minutes each hour -
# cheap, and enough to stay clear of the 20% threshold.
sudo tee /etc/systemd/system/keepbusy.service >/dev/null <<'EOF'
[Unit]
Description=Periodic CPU load so the free-tier instance is not reclaimed

[Service]
Type=oneshot
ExecStart=/usr/bin/timeout 300 /usr/bin/nice -n 19 /bin/sh -c 'while :; do :; done'
EOF
sudo tee /etc/systemd/system/keepbusy.timer >/dev/null <<'EOF'
[Unit]
Description=Run keepbusy every hour

[Timer]
OnCalendar=hourly
RandomizedDelaySec=600
Persistent=true

[Install]
WantedBy=timers.target
EOF
sudo systemctl daemon-reload
sudo systemctl enable --now keepbusy.timer
echo "keepbusy.timer enabled (5 min of nice-19 load per hour)"

say "10/10 Weekly off-site snapshot of the database"
sudo tee /etc/systemd/system/dbsync.service >/dev/null <<EOF
[Unit]
Description=Consistent snapshot of the prediction store

[Service]
Type=oneshot
User=$USER
Environment=DATA_DIR=$DATA_DIR
ExecStart=$APP_DIR/sync_offsite.sh
EOF
sudo tee /etc/systemd/system/dbsync.timer >/dev/null <<'EOF'
[Unit]
Description=Weekly database snapshot

[Timer]
OnCalendar=Sun 03:00 UTC
Persistent=true

[Install]
WantedBy=timers.target
EOF
sudo systemctl daemon-reload
sudo systemctl enable --now dbsync.timer
echo "dbsync.timer enabled (Sundays 03:00 UTC, keeps the last 4)"

cat <<'DONE'

=====================================================================
SETUP COMPLETE

Start collection when you are ready:

    sudo systemctl start gtfs-collector
    systemctl status gtfs-collector --no-pager
    ls ~/data/raw/$(date -u +%Y%m%d) | wc -l

Then run ./server_check.sh weekly. Pull the data down regularly - do
not let five weeks of collection exist only on a free-tier VM.
=====================================================================
DONE