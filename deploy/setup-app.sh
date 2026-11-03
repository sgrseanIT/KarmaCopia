#!/usr/bin/env bash
# Application setup, run as the karmacopia user (setup-server.sh calls this).
set -euo pipefail

APP_HOME=/opt/karmacopia
APP_DIR=$APP_HOME/app
ENV_FILE=$APP_HOME/karmacopia.env
REPO_URL=${REPO_URL:-git@github.com:sgrseanIT/KarmaCopia.git}

export PATH="$HOME/.local/bin:$PATH"

if ! command -v uv >/dev/null; then
  echo "-- installing uv"
  curl -LsSf https://astral.sh/uv/install.sh | sh >/dev/null
fi

# Read-only deploy key for the private GitHub repo.
mkdir -p "$HOME/.ssh" && chmod 700 "$HOME/.ssh"
if [ ! -f "$HOME/.ssh/id_ed25519" ]; then
  ssh-keygen -q -t ed25519 -N "" -C "karmacopia deploy key on $(hostname)" -f "$HOME/.ssh/id_ed25519"
fi
if ! grep -q github.com "$HOME/.ssh/known_hosts" 2>/dev/null; then
  ssh-keyscan -t ed25519 github.com >> "$HOME/.ssh/known_hosts" 2>/dev/null
fi

if [ ! -d "$APP_DIR/.git" ]; then
  echo "-- cloning"
  if ! git clone -q "$REPO_URL" "$APP_DIR" 2>/tmp/clone.err; then
    echo
    echo "!! Could not clone $REPO_URL"
    sed 's/^/   /' /tmp/clone.err
    echo
    echo "   Add this deploy key (read-only) at https://github.com/sgrseanIT/KarmaCopia/settings/keys"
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

if [ ! -f "$ENV_FILE" ]; then
  echo "-- writing $ENV_FILE"
  secret=$(uv run python -c "from django.core.management.utils import get_random_secret_key as k; print(k())")
  host_ip=$(hostname -I | awk '{print $1}')
  sed -e "s|^DJANGO_SECRET_KEY=.*|DJANGO_SECRET_KEY=$secret|" \
      -e "s|^DJANGO_ALLOWED_HOSTS=.*|DJANGO_ALLOWED_HOSTS=$host_ip,localhost,127.0.0.1|" \
      -e "s|^DJANGO_CSRF_TRUSTED_ORIGINS=.*|DJANGO_CSRF_TRUSTED_ORIGINS=http://$host_ip:8000|" \
      deploy/karmacopia.env.example > "$ENV_FILE"
  chmod 600 "$ENV_FILE"
fi
set -a; . "$ENV_FILE"; set +a

echo "-- migrating"
uv run manage.py migrate --noinput -v 0

echo "-- collecting static files"
uv run manage.py collectstatic --noinput -v 0

if ! uv run manage.py shell -c "import sys; from django.contrib.auth import get_user_model as g; sys.exit(0 if g().objects.exists() else 1)" 2>/dev/null; then
  echo "-- seeding demo data"
  uv run manage.py seed_demo
  # Make the demo user 'sean' an admin so /admin/ is reachable without a separate account.
  uv run manage.py shell -c "from django.contrib.auth import get_user_model as g; g().objects.filter(username='sean').update(is_staff=True, is_superuser=True)"
fi
echo "-- app setup complete"
