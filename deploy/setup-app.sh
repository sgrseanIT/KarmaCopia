#!/usr/bin/env bash
# Application setup for one instance, run as the karmacopia user (setup-server.sh calls
# this with INSTANCE set and instance.sh copied alongside).
set -euo pipefail

# shellcheck source=deploy/instance.sh
. "$(dirname "$(readlink -f "$0")")/instance.sh"
REPO_URL=${REPO_URL:-https://github.com/sgrseanIT/KarmaCopia.git}

export PATH="$HOME/.local/bin:$PATH"

if ! command -v uv >/dev/null; then
  echo "-- installing uv"
  curl -LsSf https://astral.sh/uv/install.sh | sh >/dev/null
fi

# SSH key for the karmacopia user, shared by every instance. The public repository clones
# over HTTPS without it; it is for rsync backups, or a deploy key if REPO_URL is an SSH address.
mkdir -p "$HOME/.ssh" && chmod 700 "$HOME/.ssh"
if [ ! -f "$HOME/.ssh/id_ed25519" ]; then
  ssh-keygen -q -t ed25519 -N "" -C "karmacopia deploy key on $(hostname)" -f "$HOME/.ssh/id_ed25519"
fi
if ! grep -q github.com "$HOME/.ssh/known_hosts" 2>/dev/null; then
  ssh-keyscan -t ed25519 github.com >> "$HOME/.ssh/known_hosts" 2>/dev/null
fi

mkdir -p "$DATA_DIR/media"

if [ ! -d "$APP_DIR/.git" ]; then
  echo "-- cloning into $APP_DIR"
  if ! git clone -q "$REPO_URL" "$APP_DIR" 2>/tmp/clone.err; then
    echo
    echo "!! Could not clone $REPO_URL"
    sed 's/^/   /' /tmp/clone.err
    echo
    echo "   If REPO_URL is an SSH address, add this key as a read-only deploy key on the repository,"
    echo "   then run setup-server.sh again:"
    echo
    cat "$HOME/.ssh/id_ed25519.pub"
    echo
    exit 2
  fi
else
  echo "-- updating checkout"
  git -C "$APP_DIR" pull -q --ff-only
fi
cd "$APP_DIR"

echo "-- syncing dependencies"
uv sync --frozen -q

# (Re)write the env file if it is missing or cannot be sourced. Values are single-quoted
# because the generated secret key contains shell-special characters.
if ! ( set -a; . "$ENV_FILE" ) >/dev/null 2>&1; then
  echo "-- writing $ENV_FILE"
  secret=$(uv run python -c "from django.core.management.utils import get_random_secret_key as k; print(k())")
  host_ip=$(hostname -I | awk '{print $1}')
  if [ "$INSTANCE" = demo ]; then
    cat > "$ENV_FILE" <<EOF
DJANGO_SECRET_KEY='$secret'
DJANGO_DEBUG=0
DJANGO_ALLOWED_HOSTS='$host_ip,localhost,127.0.0.1'
DJANGO_CSRF_TRUSTED_ORIGINS='http://$host_ip:8000'
DJANGO_HTTPS=0
DJANGO_SERVE_MEDIA=1
DJANGO_SQLITE_PATH=$DATA_DIR/db.sqlite3
DJANGO_MEDIA_ROOT=$DATA_DIR/media
DJANGO_LOG_LEVEL=INFO
EOF
  else
    # Any instance other than the demo holds real households: pilot mode on, demo login
    # off. It is reached only through the tunnel, so no LAN address is allowed.
    cat > "$ENV_FILE" <<EOF
DJANGO_SECRET_KEY='$secret'
DJANGO_DEBUG=0
DJANGO_ALLOWED_HOSTS='localhost,127.0.0.1'
DJANGO_CSRF_TRUSTED_ORIGINS=''
DJANGO_HTTPS=0
DJANGO_SERVE_MEDIA=1
DJANGO_SQLITE_PATH=$DATA_DIR/db.sqlite3
DJANGO_MEDIA_ROOT=$DATA_DIR/media
DJANGO_LOG_LEVEL=INFO
KARMACOPIA_PORT=$PORT
KARMACOPIA_PILOT_MODE=1
DJANGO_DEMO_LOGIN=0
EOF
  fi
  chmod 600 "$ENV_FILE"
fi
set -a; . "$ENV_FILE"; set +a

echo "-- migrating"
uv run manage.py migrate --noinput -v 0

echo "-- collecting static files"
uv run manage.py collectstatic --noinput -v 0

if [ "$INSTANCE" = demo ]; then
  if ! uv run manage.py shell -c "import sys; from django.contrib.auth import get_user_model as g; sys.exit(0 if g().objects.exists() else 1)" 2>/dev/null; then
    echo "-- seeding demo data"
    uv run manage.py seed_demo
  fi
else
  # No demo neighbours here: only the food catalog, so Setup has its checklist.
  echo "-- loading the food catalog"
  uv run manage.py seed_catalog
fi
echo "-- admin account (password in $ADMIN_PW_FILE, readable by karmacopia and root)"
uv run manage.py ensure_admin --password-file "$ADMIN_PW_FILE"
echo "-- app setup complete ($INSTANCE)"
