#!/bin/bash
# Pull what the VPS bots record into a local folder, e.g. a Google Drive for desktop folder that syncs
# to the cloud. One SSH connection per run (the VPS sshd rate-limits).
#
#   ALTSCAN_SSH_KEY=~/.ssh/<key> deploy/altscan/backup_to_drive.sh "<dest folder>" [days_of_logs=2]
#
# Every run (hourly from launchd): trades, signals (CSV), OKX position history, journald logs, swing state.
# Once per UTC day (first run of the day, or FULL=1): gzipped DB snapshots (altscan.db, fund_b.db) and the
# scans CSV. Kept: daily snapshots for $KEEP_DB_DAYS days (default 30) + the first snapshot of every month
# (db/monthly/, never deleted). The transfer stays a few MB/hour while the DB grows ~1.7 MB/day.
# Host: $ALTSCAN_HOST or ~/.config/vps-bot/host.
set -euo pipefail
DEST=${1:?usage: backup_to_drive.sh <dest folder> [days]}
DAYS=${2:-2}
KEEP_DB_DAYS=${KEEP_DB_DAYS:-30}
HOST=${ALTSCAN_HOST:-$(cat "$HOME/.config/vps-bot/host")}
SSH=(ssh -o ConnectTimeout=20 -o BatchMode=yes -o StrictHostKeyChecking=accept-new)
[ -n "${ALTSCAN_SSH_KEY:-}" ] && SSH+=(-i "$ALTSCAN_SSH_KEY" -o IdentitiesOnly=yes)

TODAY=$(date -u +%F)
FULL=${FULL:-0}
[ -s "$DEST/altscan/db/daily/altscan-$TODAY.db.gz" ] || FULL=1

TMP=$(mktemp -d)
trap 'rm -rf "$TMP"' EXIT

"${SSH[@]}" "$HOST" "bash -s -- $DAYS $FULL" <<'REMOTE' | tar xzf - -C "$TMP"
set -euo pipefail
DAYS=${1:-2}
FULL=${2:-0}
A=/opt/altscan
T=$(mktemp -d)
trap 'rm -rf "$T"' EXIT
mkdir -p "$T/altscan" "$T/logs/altscan" "$T/logs/swing-crypto" "$T/swing"
DB="$A/data/altscan/altscan.db"
export_csv() {  # header even when the table is still empty
  sqlite3 -readonly "$DB" "SELECT group_concat(name, ',') FROM pragma_table_info('$1')" > "$2"
  sqlite3 -readonly -csv "$DB" "SELECT * FROM $1 ORDER BY rowid" >> "$2"
}
export_csv trades "$T/altscan/lenh_giao_dich.csv"
export_csv signals "$T/altscan/tin_hieu.csv"
if [ "$FULL" = 1 ]; then
  D=$(date -u +%F)
  mkdir -p "$T/altscan/db/daily"
  sqlite3 "$DB" ".backup '$T/altscan.db'"
  [ "$(sqlite3 "$T/altscan.db" 'PRAGMA quick_check')" = ok ]
  gzip -c "$T/altscan.db" > "$T/altscan/db/daily/altscan-$D.db.gz"
  F="$A/data/fund_b/fund_b.db"
  if [ -s "$F" ]; then
    sqlite3 "$F" ".backup '$T/fund_b.db'"
    gzip -c "$T/fund_b.db" > "$T/altscan/db/daily/fund_b-$D.db.gz"
  fi
  { sqlite3 "$T/altscan.db" "SELECT group_concat(name, ',') FROM pragma_table_info('scans')"
    sqlite3 -csv "$T/altscan.db" "SELECT * FROM scans ORDER BY rowid"; } | gzip > "$T/altscan/lan_quet.csv.gz"
  rm -f "$T/altscan.db" "$T/fund_b.db"
fi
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

iso = lambda ms: datetime.fromtimestamp(int(ms) / 1000, timezone.utc).isoformat(timespec="seconds") if ms else ""
keys = ["instId", "direction", "lever", "openAvgPx", "closeAvgPx", "closeTotalPos", "realizedPnl", "pnl", "fee",
        "fundingFee", "type", "posId"]
w = csv.writer(sys.stdout)
w.writerow(["mode", "open_utc", "close_utc"] + keys)
for var in ("ALTSCAN_TRADE", "ALTSCAN_SHADOW_TRADE"):      # live account and/or the OKX demo comparison account
    c = from_env(var)
    if c is None or getattr(c, "venue", "") != "okx":
        continue
    rows, after = [], None
    for _ in range(50):                 # OKX keeps ~3 months, 100 per page
        page = c._req("GET", "/api/v5/account/positions-history", {"instType": "SWAP", "after": after, "limit": 100})
        rows += page
        if len(page) < 100:
            break
        after = page[-1]["uTime"]
    for r in rows:
        w.writerow([("demo" if c.demo else "live"), iso(r.get("cTime")), iso(r.get("uTime"))] + [r.get(k, "") for k in keys])
PY
[ "$(wc -l < "$T/altscan/okx_lich_su_vi_the.csv")" -gt 1 ] || rm -f "$T/altscan/okx_lich_su_vi_the.csv"
tar czf - -C "$T" .
REMOTE

[ -s "$TMP/altscan/tin_hieu.csv" ] || { echo "backup: VPS returned no data" >&2; exit 1; }
if [ "$FULL" = 1 ]; then
  S="$TMP/altscan/db/daily/altscan-$TODAY.db.gz"
  [ -s "$S" ] && gzip -t "$S" || { echo "backup: bad DB snapshot" >&2; exit 1; }
fi
mkdir -p "$DEST/altscan/db/daily" "$DEST/altscan/db/monthly"
rsync -a "$TMP/" "$DEST/"
if [ "$FULL" = 1 ]; then
  M="$DEST/altscan/db/monthly"
  for f in "$DEST/altscan/db/daily/"*-"$TODAY".db.gz; do      # first snapshot of each month is kept for good
    b=$(basename "$f" "-$TODAY.db.gz")
    ls "$M/$b-${TODAY:0:7}"-*.db.gz >/dev/null 2>&1 || cp -p "$f" "$M/"
  done
  cp -p "$DEST/altscan/db/daily/altscan-$TODAY.db.gz" "$DEST/altscan/db/altscan-latest.db.gz"
fi
find "$DEST/altscan/db/daily" -name '*.db.gz' -mtime +"$KEEP_DB_DAYS" -delete 2>/dev/null || true
echo "$(date '+%F %T %Z') · ok · DB $( [ "$FULL" = 1 ] && echo "mới $TODAY" || echo "đã có $TODAY")" > "$DEST/last_backup.txt"
echo "backup ok → $DEST (full=$FULL)"
