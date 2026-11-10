#!/usr/bin/env bash
# Move one instance from SQLite to Postgres. Run as root (sudo) on the Debian box:
#   sudo bash /opt/karmacopia/app/deploy/setup-postgres.sh            the demo
#   sudo bash /opt/karmacopia/app/deploy/setup-postgres.sh pilot      the pilot
# Idempotent. Each instance gets its own database and its own role. Nothing is copied
# across from SQLite: run this before an instance holds anything worth keeping.
set -euo pipefail

INSTANCE=${1:-${INSTANCE:-demo}}
# shellcheck source=deploy/instance.sh
. "$(cd "$(dirname "$0")" && pwd)/instance.sh"

echo "== installing postgresql"
apt-get install -y -q postgresql >/dev/null
systemctl enable --now postgresql >/dev/null

echo "== database $DB_NAME and role $DB_USER"
newpass() { python3 -c "import secrets; print(secrets.token_hex(16))"; }
role_exists=$(sudo -u postgres psql -tAc "SELECT 1 FROM pg_roles WHERE rolname='$DB_USER'")
if [ "$role_exists" != "1" ]; then
  DB_PASS=$(newpass)
  sudo -u postgres psql -qc "CREATE ROLE $DB_USER LOGIN PASSWORD '$DB_PASS';"
else
  DB_PASS=$(grep -oP '^DJANGO_DATABASE_URL=postgres://[^:]+:\K[^@]+' "$ENV_FILE" || true)
  if [ -z "$DB_PASS" ]; then
    DB_PASS=$(newpass)
    sudo -u postgres psql -qc "ALTER ROLE $DB_USER PASSWORD '$DB_PASS';"
  fi
fi
db_exists=$(sudo -u postgres psql -tAc "SELECT 1 FROM pg_database WHERE datname='$DB_NAME'")
if [ "$db_exists" != "1" ]; then
  sudo -u postgres createdb -O "$DB_USER" "$DB_NAME"
fi
echo "== env file"
sed -i '/^DJANGO_DATABASE_URL=/d' "$ENV_FILE"
echo "DJANGO_DATABASE_URL=postgres://$DB_USER:$DB_PASS@127.0.0.1:5432/$DB_NAME" >> "$ENV_FILE"

# The demo gets its neighbourhood back; any other instance gets the food catalog only.
if [ "$INSTANCE" = demo ]; then
  SEED=seed_demo
else
  SEED=seed_catalog
fi
echo "== migrate, $SEED, restart (as karmacopia)"
su - karmacopia -c "cd $APP_DIR && export PATH=\$HOME/.local/bin:\$PATH && set -a && . $ENV_FILE && set +a && uv sync --frozen -q && uv run manage.py migrate --noinput -v 0 && uv run manage.py $SEED && uv run manage.py ensure_admin --password-file $ADMIN_PW_FILE"
systemctl restart "$SERVICE"
sleep 2
code=$(curl -s -o /dev/null -w '%{http_code}' "http://127.0.0.1:$PORT/" || true)
echo "GET / -> HTTP $code (Postgres, $INSTANCE)"
