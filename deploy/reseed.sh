#!/usr/bin/env bash
# Refresh the demo neighbourhood on the server. Deletes and recreates the demo users and
# their data; leaves other accounts alone. Demo users are never staff; the real admin
# account is kept by ensure_admin. Run as the karmacopia user:
#   sudo -iu karmacopia /opt/karmacopia/app/deploy/reseed.sh
set -euo pipefail
cd /opt/karmacopia/app
export PATH="$HOME/.local/bin:$PATH"
set -a; . /opt/karmacopia/karmacopia.env; set +a
uv run manage.py seed_demo
uv run manage.py ensure_admin --password-file /opt/karmacopia/admin-password.txt
