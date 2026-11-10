#!/usr/bin/env bash
# Back up one instance: its database and its uploaded media, into a dated folder, then
# copy that folder off the server and prune old ones. Run as the karmacopia user:
#   /opt/karmacopia/app/deploy/backup.sh            the demo
#   /opt/karmacopia/app/deploy/backup.sh pilot      the pilot
# A systemd timer runs it nightly (setup-backup.sh). Settings, in the instance's env file:
#   KARMACOPIA_BACKUP_REMOTE      where the off-server copy goes; one of
#                                   user@host:/path       rsync over SSH
#                                   rclone:remote:path    an rclone remote (cloud storage)
#                                   /mnt/somewhere        a mounted drive
#   KARMACOPIA_BACKUP_KEEP_DAYS   how long backups are kept, here and there (default 14)
# Exit status is 0 only if the backup was made and, when a remote is set, copied.
set -euo pipefail

INSTANCE=${1:-${INSTANCE:-demo}}
# shellcheck source=deploy/instance.sh
. "$(dirname "$(readlink -f "$0")")/instance.sh"
set -a; . "$ENV_FILE"; set +a

KEEP_DAYS=${KARMACOPIA_BACKUP_KEEP_DAYS:-14}
REMOTE=${KARMACOPIA_BACKUP_REMOTE:-}
BACKUP_ROOT=$BASE_HOME/backups/$INSTANCE
STAMP=$(date +%Y-%m-%d_%H%M%S)
DEST=$BACKUP_ROOT/$STAMP
MEDIA=${DJANGO_MEDIA_ROOT:-$DATA_DIR/media}

log() { echo "$(date '+%F %T') [$INSTANCE] $*"; }

case "$KEEP_DAYS" in
  '' | *[!0-9]*) log "ERROR: KARMACOPIA_BACKUP_KEEP_DAYS must be a whole number, got '$KEEP_DAYS'"; exit 2 ;;
esac

umask 077
mkdir -p "$DEST"

log "database"
if [ -n "${DJANGO_DATABASE_URL:-}" ]; then
  pg_dump --format=custom --no-owner --file="$DEST/db.dump" "$DJANGO_DATABASE_URL"
  DB_FILE=db.dump
else
  # SQLite's own backup call copies a consistent snapshot even while the app is writing.
  python3 - "$DJANGO_SQLITE_PATH" "$DEST/db.sqlite3" <<'PY'
import pathlib, sqlite3, sys
source = sqlite3.connect(pathlib.Path(sys.argv[1]).resolve().as_uri() + "?mode=ro", uri=True)
target = sqlite3.connect(sys.argv[2])
with target:
    source.backup(target)
target.close()
source.close()
PY
  DB_FILE=db.sqlite3
fi
if [ ! -s "$DEST/$DB_FILE" ]; then
  log "ERROR: the database backup is empty"
  exit 1
fi

log "media"
mkdir -p "$MEDIA"
tar -czf "$DEST/media.tar.gz" -C "$MEDIA" .

{
  echo "instance=$INSTANCE"
  echo "taken=$STAMP"
  echo "commit=$(git -C "$APP_DIR" rev-parse --short HEAD 2>/dev/null || echo unknown)"
  echo "database=$DB_FILE"
  (cd "$DEST" && sha256sum "$DB_FILE" media.tar.gz)
} > "$DEST/MANIFEST"
log "made $DEST ($(du -sh "$DEST" | cut -f1))"

# Old backups go only after a new one exists, and never the one just made.
prune_local() {
  find "$1" -mindepth 1 -maxdepth 1 -type d -mtime +"$KEEP_DAYS" ! -name "$STAMP" -exec rm -rf {} +
}
prune_local "$BACKUP_ROOT"

copy_off_server() {
  case "$REMOTE" in
    rclone:*)
      local target=${REMOTE#rclone:}
      rclone copy "$DEST" "$target/$INSTANCE/$STAMP" &&
        rclone delete --min-age "${KEEP_DAYS}d" "$target/$INSTANCE" &&
        rclone rmdirs --leave-root "$target/$INSTANCE"
      ;;
    /*)
      mkdir -p "$REMOTE/$INSTANCE" &&
        cp -a "$DEST" "$REMOTE/$INSTANCE/" &&
        prune_local "$REMOTE/$INSTANCE"
      ;;
    *:*)
      local host=${REMOTE%%:*} path=${REMOTE#*:}
      ssh -o BatchMode=yes "$host" "mkdir -p '$path/$INSTANCE'" &&
        rsync -a -e "ssh -o BatchMode=yes" "$DEST" "$REMOTE/$INSTANCE/" &&
        ssh -o BatchMode=yes "$host" \
          "find '$path/$INSTANCE' -mindepth 1 -maxdepth 1 -type d -mtime +$KEEP_DAYS ! -name '$STAMP' -exec rm -rf {} +"
      ;;
    *)
      log "KARMACOPIA_BACKUP_REMOTE is not in a form this script knows: $REMOTE"
      return 1
      ;;
  esac
}

if [ -z "$REMOTE" ]; then
  log "WARNING: KARMACOPIA_BACKUP_REMOTE is not set, so this backup exists only on this server"
  exit 0
fi
if copy_off_server; then
  log "copied off the server to $REMOTE/$INSTANCE/$STAMP"
else
  log "ERROR: the off-server copy to $REMOTE failed; the local backup is kept at $DEST"
  exit 1
fi
