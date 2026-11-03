#!/usr/bin/env bash
# Update the running Karmacopia install. Run as the karmacopia user on the server:
#   /opt/karmacopia/app/deploy/deploy.sh
set -euo pipefail

APP_DIR=/opt/karmacopia/app
ENV_FILE=/opt/karmacopia/karmacopia.env

cd "$APP_DIR"
export PATH="$HOME/.local/bin:$PATH"
set -a; . "$ENV_FILE"; set +a

echo "== pulling"
git pull --ff-only

echo "== syncing dependencies"
uv sync --frozen

echo "== migrating"
uv run manage.py migrate --noinput

echo "== collecting static files"
uv run manage.py collectstatic --noinput

echo "== restarting service"
sudo -n /usr/bin/systemctl restart karmacopia.service
sleep 2
systemctl --no-pager --lines=5 status karmacopia.service || true
