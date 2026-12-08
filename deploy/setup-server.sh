#!/usr/bin/env bash
# One-time setup of one instance. Run as root (sudo) on the Debian box:
#   sudo bash setup-server.sh            the demo (as always)
#   sudo bash setup-server.sh pilot      a second instance beside it
# Idempotent: safe to re-run.
set -euo pipefail

INSTANCE=${1:-${INSTANCE:-demo}}
HERE=$(cd "$(dirname "$0")" && pwd)
# shellcheck source=deploy/instance.sh
. "$HERE/instance.sh"
REPO_URL=${REPO_URL:-https://github.com/sgrseanIT/KarmaCopia.git}
LAN_CIDR=${LAN_CIDR:-192.168.4.0/24}

echo "== packages"
apt-get install -y -q git curl >/dev/null

echo "== service user and directories ($INSTANCE: $INSTANCE_HOME)"
if ! id -u karmacopia >/dev/null 2>&1; then
  useradd --system --create-home --home-dir "$BASE_HOME" --shell /bin/bash karmacopia
fi
mkdir -p "$DATA_DIR/media"
if [ "$INSTANCE" = demo ]; then
  chown -R karmacopia:karmacopia "$BASE_HOME"
else
  chown -R karmacopia:karmacopia "$INSTANCE_HOME"
  chmod 750 "$INSTANCE_HOME"
fi

echo "== sudoers for restarting $SERVICE"
SYSTEMCTL=$(command -v systemctl)
SUDOERS=/etc/sudoers.d/$SERVICE
cat > "$SUDOERS" <<EOF
Defaults:karmacopia !requiretty
karmacopia ALL=(root) NOPASSWD: $SYSTEMCTL restart $SERVICE.service, /bin/systemctl restart $SERVICE.service, /usr/bin/systemctl restart $SERVICE.service
EOF
visudo -cf "$SUDOERS" >/dev/null
chmod 440 "$SUDOERS"

echo "== firewall"
if [ "$INSTANCE" != demo ]; then
  echo "$INSTANCE listens on $BIND_ADDR:$PORT only; nothing to open"
elif systemctl is-active --quiet cloudflared 2>/dev/null; then
  echo "cloudflared is running; leaving ufw alone (traffic arrives through the tunnel)"
elif command -v ufw >/dev/null; then
  ufw allow from "$LAN_CIDR" to any port 8000 proto tcp >/dev/null
  ufw status | grep -E "8000|Status" || true
fi

echo "== application (as karmacopia)"
cp "$HERE/setup-app.sh" "$HERE/instance.sh" "$INSTANCE_HOME/"
chown karmacopia:karmacopia "$INSTANCE_HOME/setup-app.sh" "$INSTANCE_HOME/instance.sh"
su - karmacopia -c "INSTANCE='$INSTANCE' PORT='$PORT' REPO_URL='$REPO_URL' bash $INSTANCE_HOME/setup-app.sh"

if [ "$INSTANCE" = demo ]; then
  echo "== systemd service and nightly reseed timer"
  cp "$APP_DIR/deploy/karmacopia.service" /etc/systemd/system/karmacopia.service
  cp "$APP_DIR/deploy/karmacopia-reseed.service" /etc/systemd/system/karmacopia-reseed.service
  cp "$APP_DIR/deploy/karmacopia-reseed.timer" /etc/systemd/system/karmacopia-reseed.timer
else
  # The reseed timer wipes and recreates the demo neighbours; it belongs to the demo only.
  echo "== systemd service (no reseed timer for $INSTANCE)"
  cat > "/etc/systemd/system/$SERVICE.service" <<EOF
[Unit]
Description=Karmacopia web app, $INSTANCE instance (gunicorn)
After=network.target postgresql.service

[Service]
Type=simple
User=karmacopia
Group=karmacopia
WorkingDirectory=$APP_DIR
EnvironmentFile=$ENV_FILE
ExecStart=$APP_DIR/.venv/bin/gunicorn config.wsgi:application \\
    --bind $BIND_ADDR:$PORT \\
    --control-socket $INSTANCE_HOME/gunicorn.ctl \\
    --workers 2 \\
    --access-logfile - \\
    --error-logfile -
Restart=on-failure
RestartSec=3

[Install]
WantedBy=multi-user.target
EOF
fi
systemctl daemon-reload
systemctl enable --now "$SERVICE" >/dev/null
if [ "$INSTANCE" = demo ]; then
  systemctl enable --now karmacopia-reseed.timer >/dev/null
fi
systemctl restart "$SERVICE"
sleep 2
systemctl --no-pager --lines=3 status "$SERVICE" || true

echo "== smoke test"
code=$(curl -s -o /dev/null -w '%{http_code}' "http://127.0.0.1:$PORT/" || true)
echo "GET / -> HTTP $code"
if [ "$INSTANCE" = demo ]; then
  echo "== done. Open http://$(hostname -I | awk '{print $1}'):8000/"
else
  echo "== done. $INSTANCE answers on 127.0.0.1:$PORT (a 302 to the sign-in page is right in pilot mode)."
  echo "   Next: sudo bash $APP_DIR/deploy/setup-postgres.sh $INSTANCE"
  echo "         sudo -iu karmacopia $APP_DIR/deploy/set-public-host.sh -i $INSTANCE <hostname>"
fi
