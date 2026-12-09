#!/usr/bin/env bash
# Run on the Mac from the Trading-bot repo root:
#   deploy/altscan/push.sh root@<VPS_IP>            # copy code + (re)install + restart
#   deploy/altscan/push.sh root@<VPS_IP> --env      # also copy ONLY the TELEGRAM_* lines of local .env
#   ALTSCAN_SSH_KEY=~/.ssh/id_xxx deploy/altscan/push.sh root@<VPS_IP>   # use a specific SSH key
# Copies just what altscan needs (no .env, no data, no botdown/reports).
set -euo pipefail
HOST=${1:?usage: deploy/altscan/push.sh root@HOST [--env]}
cd "$(dirname "$0")/../.."
# ALTSCAN_SSH_KEY=~/.ssh/<key> picks a specific private key (otherwise ssh's default identities)
SSH="ssh -o StrictHostKeyChecking=accept-new"
if [ -n "${ALTSCAN_SSH_KEY:-}" ]; then
  SSH="$SSH -i ${ALTSCAN_SSH_KEY} -o IdentitiesOnly=yes"
fi
export RSYNC_RSH="$SSH"

# fresh Ubuntu images may lack rsync on the server side
$SSH "$HOST" 'command -v rsync >/dev/null || (apt-get update -qq && DEBIAN_FRONTEND=noninteractive apt-get install -y -qq rsync >/dev/null)'

rsync -az --delete --exclude '__pycache__' --exclude 'reports/' \
  --rsync-path="mkdir -p /opt/altscan && rsync" \
  altscan data_loaders botdown notify exchange tests deploy "$HOST:/opt/altscan/"
# OKX instrument list (altscan.seasons momentum universe); read-only for the service
rsync -az --rsync-path="mkdir -p /opt/altscan/data/altscan && rsync" \
  data/altscan/okx_instruments.json "$HOST:/opt/altscan/data/altscan/"

if [ "${2:-}" = "--env" ]; then
  grep -E '^(TELEGRAM_BOT_TOKEN|TELEGRAM_CHAT_ID|ALTSCAN_TELEGRAM_CHAT_ID)=' .env \
    | $SSH "$HOST" 'umask 077; cat > /opt/altscan/.env'
  echo "copied TELEGRAM_* from .env"
fi

$SSH "$HOST" 'bash /opt/altscan/deploy/altscan/setup_vps.sh'
