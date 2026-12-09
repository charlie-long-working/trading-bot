#!/bin/bash
# Pull everything the VPS bots record (trades, signals, scans, OKX position history, DB snapshot,
# daily journald logs of altscan + swing-crypto) into a local folder, e.g. a Google Drive for desktop
# folder that syncs to the cloud. One SSH connection per run (the VPS sshd rate-limits).
#
#   ALTSCAN_SSH_KEY=~/.ssh/<key> deploy/altscan/backup_to_drive.sh "<dest folder>" [days_of_logs=2]
#
# Host: $ALTSCAN_HOST or ~/.config/vps-bot/host. Files are only added/overwritten, never deleted,
# except daily DB snapshots older than $KEEP_DB_DAYS (default 90).
set -euo pipefail
DEST=${1:?usage: backup_to_drive.sh <dest folder> [days]}
DAYS=${2:-2}
KEEP_DB_DAYS=${KEEP_DB_DAYS:-90}
HOST=${ALTSCAN_HOST:-$(cat "$HOME/.config/vps-bot/host")}
SSH=(ssh -o ConnectTimeout=20 -o BatchMode=yes -o StrictHostKeyChecking=accept-new)
[ -n "${ALTSCAN_SSH_KEY:-}" ] && SSH+=(-i "$ALTSCAN_SSH_KEY" -o IdentitiesOnly=yes)

TMP=$(mktemp -d)
trap 'rm -rf "$TMP"' EXIT

"${SSH[@]}" "$HOST" "bash -s -- $DAYS" <<'REMOTE' | tar xzf - -C "$TMP"
set -euo pipefail
DAYS=${1:-2}
A=/opt/altscan
T=$(mktemp -d)
trap 'rm -rf "$T"' EXIT
mkdir -p "$T/altscan/db/daily" "$T/logs/altscan" "$T/logs/swing-crypto" "$T/swing"
S="$T/altscan/db/altscan.db"
sqlite3 "$A/data/altscan/altscan.db" ".backup '$S'"
cp "$S" "$T/altscan/db/daily/altscan-$(date -u +%F).db"
export_csv() {  # header even when the table is still empty
  sqlite3 "$S" "SELECT group_concat(name, ',') FROM pragma_table_info('$1')" > "$2"
  sqlite3 -csv "$S" "SELECT * FROM $1 ORDER BY rowid" >> "$2"
}
export_csv trades "$T/altscan/lenh_giao_dich.csv"
export_csv signals "$T/altscan/tin_hieu.csv"
export_csv scans "$T/altscan/lan_quet.csv"
for i in $(seq 0 "$DAYS"); do
  d=$(date -u -d "-$i day" +%F)
  for u in altscan swing-crypto; do
    f="$T/logs/$u/$d.log"
    journalctl -u "$u" --since "$d 00:00:00" --until "$d 23:59:59" -o short-iso --no-pager -q > "$f" || true
    [ -s "$f" ] || rm -f "$f"
  done
done
cp -r "$A/data/swing/." "$T/swing/" 2>/dev/null || true
cd "$A"
timeout 90 .venv/bin/python - > "$T/altscan/okx_lich_su_vi_the.csv" 2>/dev/null <<'PY' || true
import csv, sys
from datetime import datetime, timezone
import notify.telegram  # noqa: F401 — loads .env
from altscan.executor import from_env

c = from_env()
if c is None or getattr(c, "venue", "") != "okx":
    sys.exit(0)
rows, after = [], None
for _ in range(50):                     # OKX keeps ~3 months, 100 per page
    page = c._req("GET", "/api/v5/account/positions-history", {"instType": "SWAP", "after": after, "limit": 100})
    rows += page
    if len(page) < 100:
        break
    after = page[-1]["uTime"]
iso = lambda ms: datetime.fromtimestamp(int(ms) / 1000, timezone.utc).isoformat(timespec="seconds") if ms else ""
keys = ["instId", "direction", "lever", "openAvgPx", "closeAvgPx", "closeTotalPos", "realizedPnl", "pnl", "fee",
        "fundingFee", "type", "posId"]
w = csv.writer(sys.stdout)
w.writerow(["mode", "open_utc", "close_utc"] + keys)
for r in rows:
    w.writerow([("demo" if c.demo else "live"), iso(r.get("cTime")), iso(r.get("uTime"))] + [r.get(k, "") for k in keys])
PY
[ -s "$T/altscan/okx_lich_su_vi_the.csv" ] || rm -f "$T/altscan/okx_lich_su_vi_the.csv"
tar czf - -C "$T" .
REMOTE

[ -s "$TMP/altscan/db/altscan.db" ] || { echo "backup: VPS returned no database" >&2; exit 1; }
mkdir -p "$DEST"
rsync -a "$TMP/" "$DEST/"
find "$DEST/altscan/db/daily" -name 'altscan-*.db' -mtime +"$KEEP_DB_DAYS" -delete 2>/dev/null || true
echo "$(date '+%F %T %Z') · $HOST · ok" > "$DEST/last_backup.txt"
echo "backup ok → $DEST"
