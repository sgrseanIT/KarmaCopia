#!/usr/bin/env bash
# One-time server setup. Run as root (sudo) on the Debian box:
#   sudo bash setup-server.sh
# Idempotent: safe to re-run.
set -euo pipefail

APP_HOME=/opt/karmacopia
REPO_URL=${REPO_URL:-git@github.com:sgrseanIT/KarmaCopia.git}
LAN_CIDR=${LAN_CIDR:-192.168.4.0/24}
HERE=$(cd "$(dirname "$0")" && pwd)

echo "== packages"
apt-get install -y -q git curl >/dev/null

echo "== service user and directories"
if ! id -u karmacopia >/dev/null 2>&1; then
  useradd --system --create-home --home-dir "$APP_HOME" --shell /bin/bash karmacopia
fi
mkdir -p "$APP_HOME/data/media"
chown -R karmacopia:karmacopia "$APP_HOME"

echo "== sudoers for service restarts"
SYSTEMCTL=$(command -v systemctl)
cat > /etc/sudoers.d/karmacopia <<EOF
Defaults:karmacopia !requiretty
karmacopia ALL=(root) NOPASSWD: $SYSTEMCTL restart karmacopia.service, /bin/systemctl restart karmacopia.service, /usr/bin/systemctl restart karmacopia.service
EOF
visudo -cf /etc/sudoers.d/karmacopia >/dev/null
chmod 440 /etc/sudoers.d/karmacopia

echo "== firewall"
if systemctl is-active --quiet cloudflared 2>/dev/null; then
  echo "cloudflared is running; leaving ufw alone (traffic arrives through the tunnel)"
elif command -v ufw >/dev/null; then
  ufw allow from "$LAN_CIDR" to any port 8000 proto tcp >/dev/null
  ufw status | grep -E "8000|Status" || true
fi

echo "== application (as karmacopia)"
cp "$HERE/setup-app.sh" "$APP_HOME/setup-app.sh"
chown karmacopia:karmacopia "$APP_HOME/setup-app.sh"
su - karmacopia -c "REPO_URL='$REPO_URL' bash $APP_HOME/setup-app.sh"

echo "== systemd service and nightly reseed timer"
cp "$APP_HOME/app/deploy/karmacopia.service" /etc/systemd/system/karmacopia.service
cp "$APP_HOME/app/deploy/karmacopia-reseed.service" /etc/systemd/system/karmacopia-reseed.service
cp "$APP_HOME/app/deploy/karmacopia-reseed.timer" /etc/systemd/system/karmacopia-reseed.timer
systemctl daemon-reload
systemctl enable --now karmacopia >/dev/null
systemctl enable --now karmacopia-reseed.timer >/dev/null
systemctl restart karmacopia
sleep 2
systemctl --no-pager --lines=3 status karmacopia || true

echo "== smoke test"
code=$(curl -s -o /dev/null -w '%{http_code}' http://127.0.0.1:8000/ || true)
echo "GET / -> HTTP $code"
echo "== done. Open http://$(hostname -I | awk '{print $1}'):8000/"
