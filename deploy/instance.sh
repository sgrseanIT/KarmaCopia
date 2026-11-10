#!/usr/bin/env bash
# Sourced by the other scripts, never run. Works out where one instance lives from its
# name, taken from $INSTANCE (default: demo).
#
#   instance  home                    port  service              database
#   demo      /opt/karmacopia         8000  karmacopia           karmacopia
#   pilot     /opt/karmacopia/pilot   8001  karmacopia-pilot     karmacopia_pilot
#   <name>    /opt/karmacopia/<name>  $PORT karmacopia-<name>    karmacopia_<name>
#
# Each instance has its own checkout (app/), environment file, data folder (database
# file and media), admin password file, port, service and Postgres database and role.
# The demo keeps the paths and names it has always had.

INSTANCE=${INSTANCE:-demo}
BASE_HOME=${KARMACOPIA_BASE_HOME:-/opt/karmacopia}  # the override exists for trying scripts off the server

case "$INSTANCE" in
  '' | *[!a-z0-9]* | [0-9]*)
    echo "!! instance name must be lowercase letters and digits, starting with a letter: '$INSTANCE'" >&2
    exit 2
    ;;
  app | data | backups)
    echo "!! '$INSTANCE' is a folder the demo already uses under $BASE_HOME; pick another name" >&2
    exit 2
    ;;
esac
if [ "${#INSTANCE}" -gt 16 ]; then
  echo "!! instance name is too long (16 characters at most): '$INSTANCE'" >&2
  exit 2
fi

if [ "$INSTANCE" = demo ]; then
  INSTANCE_HOME=$BASE_HOME
  SERVICE=karmacopia
  DB_NAME=karmacopia
  DB_USER=karmacopia
  BIND_ADDR=0.0.0.0
  DEFAULT_PORT=8000
else
  INSTANCE_HOME=$BASE_HOME/$INSTANCE
  SERVICE=karmacopia-$INSTANCE
  DB_NAME=karmacopia_$INSTANCE
  DB_USER=karmacopia_$INSTANCE
  # Only the tunnel on this machine talks to a non-demo instance.
  BIND_ADDR=127.0.0.1
  case "$INSTANCE" in
    pilot) DEFAULT_PORT=8001 ;;
    *) DEFAULT_PORT= ;;
  esac
fi

APP_DIR=$INSTANCE_HOME/app
ENV_FILE=$INSTANCE_HOME/karmacopia.env
DATA_DIR=$INSTANCE_HOME/data
ADMIN_PW_FILE=$INSTANCE_HOME/admin-password.txt

# The port written into the instance's environment file wins, so every script agrees
# after the first setup; before that, $PORT or the default for the name.
PORT_RECORDED=$(grep -oP '^KARMACOPIA_PORT=\K[0-9]+' "$ENV_FILE" 2>/dev/null || true)
PORT=${PORT_RECORDED:-${PORT:-$DEFAULT_PORT}}
if [ -z "$PORT" ]; then
  echo "!! no port is known for instance '$INSTANCE'. Run again with PORT=<number>, e.g. PORT=8002." >&2
  exit 2
fi
