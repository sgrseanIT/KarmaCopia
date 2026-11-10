#!/usr/bin/env bash
# Register one or more public hostnames with an instance (allowed hosts, CSRF origins,
# secure cookies, the address used in emails) and restart it. Use after pointing a
# Cloudflare Tunnel hostname at the instance's port. Run as the karmacopia user:
#   sudo -iu karmacopia /opt/karmacopia/app/deploy/set-public-host.sh www.karmacopia.app karmacopia.app
#   sudo -iu karmacopia /opt/karmacopia/app/deploy/set-public-host.sh -i pilot app.karmacopia.app
set -euo pipefail

if [ "${1:-}" = "-i" ] || [ "${1:-}" = "--instance" ]; then
  INSTANCE=${2:?instance name after $1}
  shift 2
fi
# shellcheck source=deploy/instance.sh
. "$(dirname "$(readlink -f "$0")")/instance.sh"
[ $# -ge 1 ] || { echo "usage: $0 [-i instance] <hostname> [hostname...]"; exit 2; }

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
# Links in emails use the first hostname registered, unless one was chosen already.
if not current("KARMACOPIA_SITE_URL"):
    upsert("KARMACOPIA_SITE_URL", f"https://{hosts[0]}")
open(path, "w").write(text)
print("allowed hosts:", ",".join(allowed))
print("site url:", current("KARMACOPIA_SITE_URL"))
PY
sudo -n /usr/bin/systemctl restart "$SERVICE.service"
sleep 2
for h in "$@"; do
  code=$(curl -s -o /dev/null -w '%{http_code}' -H "Host: $h" -H "X-Forwarded-Proto: https" "http://127.0.0.1:$PORT/" || true)
  echo "Host: $h -> HTTP $code ($INSTANCE)"
done
