# Deploying to the Debian server

Target: Sean's Debian machine at 192.168.4.111. Gunicorn under systemd on
localhost:8000, Postgres, WhiteNoise for static files, Django serving uploaded media.
Public traffic arrives through a Cloudflare Tunnel at https://www.karmacopia.app/;
port 8000 is not open on the LAN any more, only SSH on 22. The first-install steps
below still describe the LAN-only starting point, which is how a fresh box begins.

## One-time server setup (as a sudo user)

```bash
# System packages
sudo apt update && sudo apt install -y git curl

# Dedicated service user and directories
sudo useradd --system --create-home --home-dir /opt/karmacopia --shell /bin/bash karmacopia
sudo mkdir -p /opt/karmacopia/data/media
sudo chown -R karmacopia:karmacopia /opt/karmacopia

# Let the service user restart its own service from deploy.sh
printf 'Defaults:karmacopia !requiretty\nkarmacopia ALL=(root) NOPASSWD: /usr/bin/systemctl restart karmacopia.service\n' \
  | sudo tee /etc/sudoers.d/karmacopia && sudo chmod 440 /etc/sudoers.d/karmacopia

# Firewall
sudo ufw allow from 192.168.4.0/24 to any port 8000 proto tcp
```

Then as the service user:

```bash
sudo -iu karmacopia
curl -LsSf https://astral.sh/uv/install.sh | sh      # installs uv to ~/.local/bin
export PATH="$HOME/.local/bin:$PATH"
git clone https://github.com/sgrseanIT/KarmaCopia.git /opt/karmacopia/app
cd /opt/karmacopia/app
uv sync --frozen                                     # uv installs Python 3.12 itself
cp deploy/karmacopia.env.example /opt/karmacopia/karmacopia.env
uv run python -c "from django.core.management.utils import get_random_secret_key as k; print(k())"
# paste the printed key into DJANGO_SECRET_KEY in /opt/karmacopia/karmacopia.env
set -a; . /opt/karmacopia/karmacopia.env; set +a
uv run manage.py migrate
uv run manage.py collectstatic --noinput
uv run manage.py seed_demo
uv run manage.py ensure_admin --password-file /opt/karmacopia/admin-password.txt
exit
```

The admin account is `admin`; its password is in `/opt/karmacopia/admin-password.txt`
(readable by root and the service user). Rotate it with
`uv run manage.py ensure_admin --rotate --password-file ...`. Demo users are never staff,
and the one-tap demo login refuses any staff account.

Back as the sudo user, install and start the service:

```bash
sudo cp /opt/karmacopia/app/deploy/karmacopia.service /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl enable --now karmacopia
sudo systemctl status karmacopia
```

Open http://192.168.4.111:8000/ from any device on the LAN.

## Nightly reseed

`karmacopia-reseed.timer` runs `reseed.sh` at about 03:30 every night so whatever the
public left on the demo board is wiped back to the seeded state. `setup-server.sh`
installs it; check it with `systemctl list-timers karmacopia-reseed.timer` and run it by
hand with `sudo systemctl start karmacopia-reseed.service`.

## Abuse limits

The app rate-limits sign-up (10 per hour per client), login (20 per 15 minutes) and the
demo login (60 per 10 minutes) using Django's cache; counts are per gunicorn worker, so
treat them as approximate. For a firmer line, add a Cloudflare rate-limiting rule on
`/signup/` and `/login/` and turn on Bot Fight Mode. To restrict the whole site to
invited people (an investor demo), put a Cloudflare Access policy with email one-time
codes in front of the hostname; no app change needed.

## Updating

```bash
sudo -iu karmacopia /opt/karmacopia/app/deploy/deploy.sh
```

## Logs

```bash
sudo journalctl -u karmacopia -f
```

## Scripts

| Script | Run as | Does |
|---|---|---|
| `setup-server.sh` | root | First install: service user, sudoers, ufw, clone, env, migrate, seed, systemd. Idempotent. |
| `deploy.sh` | karmacopia | Update: pull, sync, migrate, collectstatic, restart. |
| `reseed.sh` | karmacopia | Wipe and recreate the demo users and their data. |
| `setup-postgres.sh` | root | Install Postgres, create the database and role, point the app at it, reseed. |
| `setup-tunnel.sh` | root | Install cloudflared, connect the tunnel, add the public hostname to the app settings. |

## Postgres

```bash
sudo bash /opt/karmacopia/app/deploy/setup-postgres.sh
```

Writes `DJANGO_DATABASE_URL` into the env file and reseeds. SQLite stays on disk but is
no longer used. Media files are unaffected.

## Public URL with a Cloudflare Tunnel

1. In the Cloudflare dashboard: Zero Trust, Networks, Tunnels, Create a tunnel
   (Cloudflared). Copy the token. Under Public Hostname add the hostname you want
   (on a domain in that account) with service type HTTP and URL `localhost:8000`.
2. On the server:

```bash
sudo bash /opt/karmacopia/app/deploy/setup-tunnel.sh demo.example.com <token>
```

That installs `cloudflared` as a service, adds the hostname to
`DJANGO_ALLOWED_HOSTS` and `DJANGO_CSRF_TRUSTED_ORIGINS`, turns on secure cookies, and
restarts the app. Cloudflare terminates HTTPS and talks to gunicorn on localhost, so
nothing needs opening in ufw; the LAN rule for 8000 can be removed afterwards.
Static files stay on WhiteNoise and media stays served by Django, which is fine at
demo scale. The demo login flag should be on only on this box.
