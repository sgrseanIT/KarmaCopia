#!/usr/bin/env bash
# Turn on the nightly backup for one instance. Run as root (sudo) on the server:
#   sudo bash /opt/karmacopia/app/deploy/setup-backup.sh            the demo
#   sudo bash /opt/karmacopia/app/deploy/setup-backup.sh pilot      the pilot
# Idempotent. Set KARMACOPIA_BACKUP_REMOTE in the instance's env file first, or the
# backups stay on this server only (the script says so).
set -euo pipefail

INSTANCE=${1:-${INSTANCE:-demo}}
HERE=$(cd "$(dirname "$0")" && pwd)
# shellcheck source=deploy/instance.sh
. "$HERE/instance.sh"

echo "== backup folder"
mkdir -p "$BASE_HOME/backups/$INSTANCE"
chown -R karmacopia:karmacopia "$BASE_HOME/backups"
chmod 700 "$BASE_HOME/backups"

echo "== tools"
apt-get install -y -q rsync >/dev/null
remote=$(grep -oP "^KARMACOPIA_BACKUP_REMOTE='?\K[^']+" "$ENV_FILE" 2>/dev/null || true)
case "$remote" in
  rclone:*) command -v rclone >/dev/null || apt-get install -y -q rclone >/dev/null ;;
esac

echo "== systemd timer"
cp "$HERE/karmacopia-backup@.service" "$HERE/karmacopia-backup@.timer" /etc/systemd/system/
systemctl daemon-reload
systemctl enable --now "karmacopia-backup@$INSTANCE.timer" >/dev/null
systemctl list-timers --no-pager "karmacopia-backup@$INSTANCE.timer" || true

if [ -z "$remote" ]; then
  echo "!! KARMACOPIA_BACKUP_REMOTE is not set in $ENV_FILE."
  echo "   Backups will be made every night but stay on this server until it is."
fi
echo "== done. Run one now with: sudo systemctl start karmacopia-backup@$INSTANCE.service"
echo "   and read the result with: sudo journalctl -u karmacopia-backup@$INSTANCE.service -n 20"
