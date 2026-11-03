#!/usr/bin/env bash
# Register one or more public hostnames with the app (allowed hosts, CSRF origins,
# secure cookies) and restart. Use after pointing a Cloudflare Tunnel at localhost:8000.
# Run as the karmacopia user:
#   sudo -iu karmacopia /opt/karmacopia/app/deploy/set-public-host.sh www.karmacopia.app karmacopia.app
set -euo pipefail
ENV_FILE=/opt/karmacopia/karmacopia.env
[ $# -ge 1 ] || { echo "usage: $0 <hostname> [hostname...]"; exit 2; }

python3 - "$ENV_FILE" "$@" <<'PY'
import re, sys
path, hosts = sys.argv[1], sys.argv[2:]
text = open(path).read()
def current(key):
    m = re.search(rf"^{key}='?([^'\n]*)'?$", text, re.M)
    return m.group(1) if m else ""
def upsert(key, value):
    global text
    line = f"{key}='{value}'"
    if re.search(rf"^{key}=", text, re.M):
        text = re.sub(rf"^{key}=.*$", line, text, flags=re.M)
    else:
        text += ("" if text.endswith("\n") else "\n") + line + "\n"
allowed = [h for h in current("DJANGO_ALLOWED_HOSTS").split(",") if h]
origins = [o for o in current("DJANGO_CSRF_TRUSTED_ORIGINS").split(",") if o]
for h in hosts:
    if h not in allowed:
        allowed.append(h)
    if f"https://{h}" not in origins:
        origins.append(f"https://{h}")
upsert("DJANGO_ALLOWED_HOSTS", ",".join(allowed))
upsert("DJANGO_CSRF_TRUSTED_ORIGINS", ",".join(origins))
upsert("DJANGO_HTTPS", "1")
open(path, "w").write(text)
print("allowed hosts:", ",".join(allowed))
PY
sudo -n /usr/bin/systemctl restart karmacopia.service
sleep 2
for h in "$@"; do
  code=$(curl -s -o /dev/null -w '%{http_code}' -H "Host: $h" -H "X-Forwarded-Proto: https" http://127.0.0.1:8000/ || true)
  echo "Host: $h -> HTTP $code"
done
