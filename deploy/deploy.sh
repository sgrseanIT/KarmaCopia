#!/usr/bin/env bash
# Update one running instance. Run as the karmacopia user on the server:
#   /opt/karmacopia/app/deploy/deploy.sh            the demo
#   /opt/karmacopia/app/deploy/deploy.sh pilot      the pilot
# Each instance has its own checkout, so updating one leaves the other as it was.
set -euo pipefail

INSTANCE=${1:-${INSTANCE:-demo}}
# shellcheck source=deploy/instance.sh
. "$(dirname "$(readlink -f "$0")")/instance.sh"

# Wrapped in a function so the whole script is read before `git pull` can change it.
main() {
  cd "$APP_DIR"
  export PATH="$HOME/.local/bin:$PATH"
  set -a; . "$ENV_FILE"; set +a

  echo "== $INSTANCE: pulling"
  git pull --ff-only

  echo "== $INSTANCE: syncing dependencies"
  uv sync --frozen

  echo "== $INSTANCE: migrating"
  uv run manage.py migrate --noinput

  echo "== $INSTANCE: collecting static files"
  uv run manage.py collectstatic --noinput

  echo "== $INSTANCE: food catalog"
  uv run manage.py seed_catalog

  echo "== $INSTANCE: restarting $SERVICE"
  sudo -n /usr/bin/systemctl restart "$SERVICE.service"
  sleep 2
  systemctl --no-pager --lines=5 status "$SERVICE.service" || true
}

main
