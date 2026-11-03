#!/usr/bin/env bash
# Move the server from SQLite to Postgres. Run as root (sudo) on the Debian box:
#   sudo bash /opt/karmacopia/app/deploy/setup-postgres.sh
# Idempotent. Demo data is reseeded on the new database; nothing is migrated across,
# because the PoC holds only seed data.
set -euo pipefail

APP_HOME=/opt/karmacopia
ENV_FILE=$APP_HOME/karmacopia.env
DB_NAME=karmacopia
DB_USER=karmacopia

echo "== installing postgresql"
apt-get install -y -q postgresql >/dev/null
systemctl enable --now postgresql >/dev/null

echo "== database and role"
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

echo "== migrate, seed, restart (as karmacopia)"
su - karmacopia -c "cd $APP_HOME/app && export PATH=\$HOME/.local/bin:\$PATH && set -a && . $ENV_FILE && set +a && uv sync --frozen -q && uv run manage.py migrate --noinput -v 0 && uv run manage.py seed_demo && uv run manage.py shell -c \"from django.contrib.auth import get_user_model as g; g().objects.filter(username='sean').update(is_staff=True, is_superuser=True)\""
systemctl restart karmacopia
sleep 2
code=$(curl -s -o /dev/null -w '%{http_code}' http://127.0.0.1:8000/ || true)
echo "GET / -> HTTP $code (Postgres)"
