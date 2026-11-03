#!/usr/bin/env bash
# Refresh the demo neighbourhood on the server. Deletes and recreates the four demo
# users and their data; leaves other accounts alone. Run as the karmacopia user:
#   sudo -iu karmacopia /opt/karmacopia/app/deploy/reseed.sh
set -euo pipefail
cd /opt/karmacopia/app
export PATH="$HOME/.local/bin:$PATH"
set -a; . /opt/karmacopia/karmacopia.env; set +a
uv run manage.py seed_demo
uv run manage.py shell -c "from django.contrib.auth import get_user_model as g; g().objects.filter(username='sean').update(is_staff=True, is_superuser=True)"
