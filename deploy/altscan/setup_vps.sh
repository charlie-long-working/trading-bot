#!/usr/bin/env bash
# Run ON the VPS as root (Ubuntu 22.04/24.04), after push.sh copied the code to /opt/altscan.
# Idempotent: safe to re-run after every push.
set -euo pipefail
APP=/opt/altscan

echo "== Binance Futures reachable from this IP?"
code=$(curl -s -o /dev/null -w '%{http_code}' -m 15 https://fapi.binance.com/fapi/v1/ping || true)
if [ "$code" != "200" ]; then
  echo "!! fapi.binance.com returned HTTP $code from this server (451 = geo-blocked)."
  echo "!! Destroy this VPS and create one in another region (Singapore/Tokyo/Frankfurt)."
  exit 1
fi
echo "   OK (200)"

if ! command -v python3 >/dev/null || ! python3 -c 'import venv, ensurepip' 2>/dev/null; then
  apt-get update -qq && DEBIAN_FRONTEND=noninteractive apt-get install -y -qq python3-venv python3-pip rsync sqlite3
fi
command -v sqlite3 >/dev/null || apt-get install -y -qq sqlite3

bash "$APP/deploy/altscan/harden_vps.sh"

if ! swapon --show | grep -q .; then
  echo "== adding 1G swap"
  fallocate -l 1G /swapfile && chmod 600 /swapfile && mkswap /swapfile >/dev/null && swapon /swapfile
  grep -q '^/swapfile' /etc/fstab || echo '/swapfile none swap sw 0 0' >> /etc/fstab
fi

id altscan >/dev/null 2>&1 || useradd --system --home "$APP" --shell /usr/sbin/nologin altscan
mkdir -p "$APP/data/altscan"

echo "== python venv"
[ -x "$APP/.venv/bin/python" ] || python3 -m venv "$APP/.venv"
"$APP/.venv/bin/pip" install -q --upgrade pip
"$APP/.venv/bin/pip" install -q -r "$APP/deploy/altscan/requirements.txt"

echo "== unit tests"
(cd "$APP" && PYTHONPATH="$APP" "$APP/.venv/bin/python" -m unittest tests.test_altscan 2>&1 | tail -2)

[ -f /etc/default/altscan ] || echo 'ALTSCAN_ARGS="--dry-run"' > /etc/default/altscan
if [ ! -f "$APP/.env" ]; then
  printf 'TELEGRAM_BOT_TOKEN=\nTELEGRAM_CHAT_ID=\n' > "$APP/.env"
  echo "!! $APP/.env created empty: fill TELEGRAM_BOT_TOKEN / TELEGRAM_CHAT_ID before going live"
fi
chmod 600 "$APP/.env"
chown -R altscan:altscan "$APP"

install -m 644 "$APP/deploy/altscan/altscan.service" /etc/systemd/system/altscan.service
install -m 644 "$APP/deploy/altscan/swing-crypto.service" /etc/systemd/system/swing-crypto.service
install -m 644 "$APP/deploy/altscan/swing-crypto.timer" /etc/systemd/system/swing-crypto.timer
mkdir -p "$APP/data/swing" && chown altscan:altscan "$APP/data/swing"
install -m 644 "$APP/deploy/altscan/fund-b.service" /etc/systemd/system/fund-b.service
install -m 644 "$APP/deploy/altscan/fund-b.timer" /etc/systemd/system/fund-b.timer
mkdir -p "$APP/data/fund_b" && chown altscan:altscan "$APP/data/fund_b"
systemctl daemon-reload
systemctl enable --now altscan >/dev/null
systemctl restart altscan
# swing 1D/1W BTC/ETH: daily timer (07:10 VN); enable only once /etc/default/swing-crypto exists
if [ -f /etc/default/swing-crypto ]; then
  systemctl enable --now swing-crypto.timer >/dev/null
  echo "== swing-crypto: $(cat /etc/default/swing-crypto) · next: $(systemctl show swing-crypto.timer -p NextElapseUSecRealtime --value)"
fi
# fund B (portfolio B paper / OKX demo): daily timer (07:15 VN); enable only once /etc/default/fund-b exists
if [ -f /etc/default/fund-b ]; then
  systemctl enable --now fund-b.timer >/dev/null
  echo "== fund-b: $(cat /etc/default/fund-b) · next: $(systemctl show fund-b.timer -p NextElapseUSecRealtime --value)"
fi
echo "== mode: $(cat /etc/default/altscan)"
echo "== status"; systemctl --no-pager --lines=5 status altscan || true
echo
echo "Logs:      journalctl -u altscan -f"
echo "Go live:   echo 'ALTSCAN_ARGS=\"\"' > /etc/default/altscan && systemctl restart altscan"
echo "Stats:     sudo -u altscan PYTHONPATH=$APP $APP/.venv/bin/python -m altscan.run --stats"
