#!/usr/bin/env bash
# Rebuild one instance's database and media from a backup made by backup.sh.
# Run as root (sudo) on the server:
#   sudo bash /opt/karmacopia/app/deploy/restore.sh pilot /opt/karmacopia/backups/pilot/2026-11-09_023000 --yes
# Everything in the instance's database is replaced by the backup. The media folder in
# use now is moved aside, not deleted, so a wrong restore can be undone by hand.
set -euo pipefail

INSTANCE=${1:?usage: restore.sh <instance> <backup-folder> --yes}
BACKUP=${2:?usage: restore.sh <instance> <backup-folder> --yes}
CONFIRM=${3:-}
# shellcheck source=deploy/instance.sh
. "$(cd "$(dirname "$0")" && pwd)/instance.sh"

BACKUP=$(readlink -f "$BACKUP")
[ -f "$BACKUP/MANIFEST" ] || { echo "!! $BACKUP is not a backup folder (no MANIFEST)"; exit 2; }
taken_from=$(grep -oP '^instance=\K.*' "$BACKUP/MANIFEST")
DB_FILE=$(grep -oP '^database=\K.*' "$BACKUP/MANIFEST")

echo "== checking the backup"
(cd "$BACKUP" && grep -E '^[0-9a-f]{64} ' MANIFEST | sha256sum -c -)

set -a; . "$ENV_FILE"; set +a
MEDIA=${DJANGO_MEDIA_ROOT:-$DATA_DIR/media}
if [ -n "${DJANGO_DATABASE_URL:-}" ]; then NOW_DB=db.dump; else NOW_DB=db.sqlite3; fi
if [ "$DB_FILE" != "$NOW_DB" ]; then
  echo "!! the backup holds $DB_FILE but $INSTANCE now uses ${NOW_DB#db.}; restore onto the same kind of database"
  exit 2
fi

echo "   backup of '$taken_from' taken $(grep -oP '^taken=\K.*' "$BACKUP/MANIFEST") will REPLACE the '$INSTANCE' database and media"
if [ "$CONFIRM" != "--yes" ]; then
  echo "!! nothing done. Run again with --yes as the last argument to go ahead."
  exit 2
fi

echo "== stopping $SERVICE"
systemctl stop "$SERVICE"

echo "== database"
if [ "$DB_FILE" = db.dump ]; then
  pg_restore --clean --if-exists --no-owner --no-privileges --dbname="$DJANGO_DATABASE_URL" "$BACKUP/db.dump"
else
  cp "$DJANGO_SQLITE_PATH" "$DJANGO_SQLITE_PATH.before-restore" 2>/dev/null || true
  cp "$BACKUP/db.sqlite3" "$DJANGO_SQLITE_PATH"
  chown karmacopia:karmacopia "$DJANGO_SQLITE_PATH"
fi

echo "== media"
aside="$MEDIA.before-restore-$(date +%Y%m%d_%H%M%S)"
if [ -d "$MEDIA" ]; then mv "$MEDIA" "$aside"; echo "   the media in use until now is at $aside"; fi
mkdir -p "$MEDIA"
tar -xzf "$BACKUP/media.tar.gz" -C "$MEDIA"
chown -R karmacopia:karmacopia "$MEDIA"

echo "== migrating (in case the code is newer than the backup) and starting $SERVICE"
su - karmacopia -c "cd $APP_DIR && export PATH=\$HOME/.local/bin:\$PATH && set -a && . $ENV_FILE && set +a && uv run manage.py migrate --noinput -v 0"
systemctl start "$SERVICE"
sleep 2
code=$(curl -s -o /dev/null -w '%{http_code}' "http://127.0.0.1:$PORT/" || true)
echo "GET / -> HTTP $code ($INSTANCE restored from $BACKUP)"
echo "   Once you have checked the site, remove $aside"
