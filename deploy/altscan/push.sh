#!/usr/bin/env bash
# Run on the Mac from the Trading-bot repo root:
#   deploy/altscan/push.sh root@<VPS_IP>            # copy code + (re)install + restart
#   deploy/altscan/push.sh root@<VPS_IP> --env      # also copy ONLY the TELEGRAM_* lines of local .env
# Copies just what altscan needs (no .env, no data, no botdown/reports).
set -euo pipefail
HOST=${1:?usage: deploy/altscan/push.sh root@HOST [--env]}
cd "$(dirname "$0")/../.."

rsync -az --delete --exclude '__pycache__' --exclude 'reports/' \
  --rsync-path="mkdir -p /opt/altscan && rsync" \
  altscan data_loaders botdown notify tests deploy "$HOST:/opt/altscan/"

if [ "${2:-}" = "--env" ]; then
  grep -E '^(TELEGRAM_BOT_TOKEN|TELEGRAM_CHAT_ID|ALTSCAN_TELEGRAM_CHAT_ID)=' .env \
    | ssh "$HOST" 'umask 077; cat > /opt/altscan/.env'
  echo "copied TELEGRAM_* from .env"
fi

ssh "$HOST" 'bash /opt/altscan/deploy/altscan/setup_vps.sh'
