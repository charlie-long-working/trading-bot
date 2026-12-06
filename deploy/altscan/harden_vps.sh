#!/usr/bin/env bash
# Security hardening for the altscan VPS (Ubuntu 22.04/24.04). Called by setup_vps.sh; idempotent.
# The bot only makes outbound HTTPS calls, so nothing but SSH needs to be reachable.
set -euo pipefail
export DEBIAN_FRONTEND=noninteractive

echo "== hardening"
apt-get install -y -qq ufw fail2ban unattended-upgrades >/dev/null

# 1) SSH key-only. Guard against lock-out: only when root already has a key installed.
if [ -s /root/.ssh/authorized_keys ]; then
  cat > /etc/ssh/sshd_config.d/00-altscan-hardening.conf <<'CONF'
# altscan: key-only SSH (00- so it wins over cloud-init's 50-cloud-init.conf)
PasswordAuthentication no
KbdInteractiveAuthentication no
PermitRootLogin prohibit-password
MaxAuthTries 3
X11Forwarding no
CONF
  mkdir -p /run/sshd
  if sshd -t; then
    systemctl reload ssh 2>/dev/null || systemctl reload sshd 2>/dev/null || systemctl restart ssh
    echo "   SSH: key-only, password login off"
  else
    rm -f /etc/ssh/sshd_config.d/00-altscan-hardening.conf
    echo "!! sshd config test failed, hardening file removed (SSH unchanged)"
  fi
else
  echo "!! /root/.ssh/authorized_keys is empty: password login left ON. Add your SSH key and re-run push.sh"
fi

# 2) Firewall: deny all inbound except SSH (rate-limited), allow outbound.
ufw default deny incoming >/dev/null
ufw default allow outgoing >/dev/null
ufw limit 22/tcp >/dev/null
ufw --force enable >/dev/null
echo "   firewall: only 22/tcp inbound ($(ufw status | head -1))"

# 3) fail2ban: bans IPs that brute-force SSH (Ubuntu enables the sshd jail by default).
systemctl enable --now fail2ban >/dev/null 2>&1 || true
echo "   fail2ban: $(systemctl is-active fail2ban)"

# 4) Automatic security updates, reboot at 19:30 UTC (02:30 VN) when a kernel update needs it.
#    altscan.service is enabled, so the bot comes back by itself after the reboot.
cat > /etc/apt/apt.conf.d/20auto-upgrades <<'CONF'
APT::Periodic::Update-Package-Lists "1";
APT::Periodic::Unattended-Upgrade "1";
CONF
cat > /etc/apt/apt.conf.d/52altscan-reboot <<'CONF'
Unattended-Upgrade::Automatic-Reboot "true";
Unattended-Upgrade::Automatic-Reboot-Time "19:30";
CONF
echo "   unattended-upgrades: on (auto-reboot 02:30 VN if needed)"

# 5) Cap journal size so logs can never fill the disk.
mkdir -p /etc/systemd/journald.conf.d
printf '[Journal]\nSystemMaxUse=200M\n' > /etc/systemd/journald.conf.d/altscan.conf
systemctl restart systemd-journald
echo "   journald: max 200M"
