#!/usr/bin/env bash
# Put the app on a public HTTPS hostname through a Cloudflare Tunnel. Run as root:
#   sudo bash /opt/karmacopia/app/deploy/setup-tunnel.sh <public-hostname> <tunnel-token>
#
# Before running: in the Cloudflare dashboard, Zero Trust > Networks > Tunnels >
# Create a tunnel (Cloudflared), copy the token, and add a Public Hostname for the
# tunnel pointing at Service type HTTP, URL localhost:8000. The hostname must be on a
# domain in that Cloudflare account.
set -euo pipefail

HOSTNAME_PUBLIC=${1:?public hostname, e.g. demo.karmacopiaapp.com}
TOKEN=${2:?tunnel token from the Cloudflare dashboard}
ENV_FILE=/opt/karmacopia/karmacopia.env

echo "== cloudflared"
if ! command -v cloudflared >/dev/null; then
  mkdir -p --mode=0755 /usr/share/keyrings
  curl -fsSL https://pkg.cloudflare.com/cloudflare-main.gpg -o /usr/share/keyrings/cloudflare-main.gpg
  echo "deb [signed-by=/usr/share/keyrings/cloudflare-main.gpg] https://pkg.cloudflare.com/cloudflared any main" \
    > /etc/apt/sources.list.d/cloudflared.list
  apt-get update -q >/dev/null
  apt-get install -y -q cloudflared >/dev/null
fi
cloudflared service uninstall >/dev/null 2>&1 || true
cloudflared service install "$TOKEN"
systemctl enable --now cloudflared >/dev/null || true

echo "== app settings for $HOSTNAME_PUBLIC"
python3 - "$ENV_FILE" "$HOSTNAME_PUBLIC" <<'PY'
import re, sys
path, host = sys.argv[1], sys.argv[2]
text = open(path).read()
def upsert(key, value):
    global text
    line = f"{key}={value}"
    if re.search(rf"^{key}=", text, re.M):
        text = re.sub(rf"^{key}=.*$", line, text, flags=re.M)
    else:
        text += ("" if text.endswith("\n") else "\n") + line + "\n"
def current(key):
    m = re.search(rf"^{key}='?([^'\n]*)'?$", text, re.M)
    return m.group(1) if m else ""
hosts = [h for h in current("DJANGO_ALLOWED_HOSTS").split(",") if h]
if host not in hosts:
    hosts.append(host)
upsert("DJANGO_ALLOWED_HOSTS", "'" + ",".join(hosts) + "'")
origins = [o for o in current("DJANGO_CSRF_TRUSTED_ORIGINS").split(",") if o]
if f"https://{host}" not in origins:
    origins.append(f"https://{host}")
upsert("DJANGO_CSRF_TRUSTED_ORIGINS", "'" + ",".join(origins) + "'")
upsert("DJANGO_HTTPS", "1")
open(path, "w").write(text)
PY
systemctl restart karmacopia
sleep 2
systemctl --no-pager --lines=3 status cloudflared || true
echo "== done. https://$HOSTNAME_PUBLIC/ should answer within a minute."
echo "   Port 8000 is still open on the LAN; close it with: ufw delete allow from 192.168.4.0/24 to any port 8000 proto tcp"
