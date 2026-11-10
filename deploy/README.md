# Deploying to the Debian server

Target: Sean's Debian machine at 192.168.4.111. Gunicorn under systemd on
localhost:8000, Postgres, WhiteNoise for static files, Django serving uploaded media.
Public traffic arrives through a Cloudflare Tunnel at https://www.karmacopia.app/;
port 8000 is not open on the LAN any more, only SSH on 22. The first-install steps
below still describe the LAN-only starting point, which is how a fresh box begins.

## Instances

The same scripts run more than one copy of the app on this box. Each instance has its own
checkout, environment file, database, media folder, port and systemd service, so one can
be updated or broken without touching the other.

| Instance | For | Home | Port | Service | Database and role | Address |
|---|---|---|---|---|---|---|
| `demo` (the default) | Investors | `/opt/karmacopia` | 8000 | `karmacopia` | `karmacopia` | www.karmacopia.app |
| `pilot` | Pilot households | `/opt/karmacopia/pilot` | 8001 | `karmacopia-pilot` | `karmacopia_pilot` | app.karmacopia.app |

Run with no instance name, every script acts on the demo exactly as it always has. Any
instance other than the demo is set up in pilot mode: sign-up needs an Invite, the demo
login is off, there is no demo data and no nightly reseed. `instance.sh` holds the naming
rules; another name works too if you give it a port (`PORT=8002 sudo -E bash
setup-server.sh staging`).

### Bringing up the pilot instance

1. In the Cloudflare dashboard, add a public hostname to the existing tunnel:
   `app.karmacopia.app`, service type HTTP, URL `localhost:8001`.
2. On the server, as a sudo user:

```bash
sudo bash /opt/karmacopia/app/deploy/setup-server.sh pilot       # checkout, env file, catalog, admin, service
sudo bash /opt/karmacopia/app/deploy/setup-postgres.sh pilot     # its own database and role
sudo -iu karmacopia /opt/karmacopia/app/deploy/set-public-host.sh -i pilot app.karmacopia.app
```

3. Add the email settings to `/opt/karmacopia/pilot/karmacopia.env` (see
   `karmacopia.env.example`), restart with `sudo systemctl restart karmacopia-pilot`, and
   check them: `cd /opt/karmacopia/pilot/app && set -a && . ../karmacopia.env && set +a &&
   uv run manage.py send_test_email you@example.com`.
4. Sign in to `https://app.karmacopia.app/admin/` as `admin` (password in
   `/opt/karmacopia/pilot/admin-password.txt`) and create the first Invite.

Check afterwards: `https://www.karmacopia.app/` still shows the investor homepage,
`https://app.karmacopia.app/` opens on the sign-in page, and
`systemctl list-timers 'karmacopia*'` shows a reseed timer for the demo only.

## One-time server setup (as a sudo user)

`sudo bash setup-server.sh` does all of this for the demo. The manual steps, for reference:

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

## Backups

`backup.sh [instance]` dumps the instance's database (`pg_dump`, or a SQLite snapshot),
archives its media folder, and writes both with a checksum list to
`/opt/karmacopia/backups/<instance>/<date_time>/`. It then copies that folder off the
server and deletes backups older than the keep period, here and there. If the copy fails
the error is logged, the run is marked failed, and the local backup stays.

Two settings, in the instance's env file (never in the repository):

```bash
# Where the off-server copy goes. One of:
#   user@host:/path       rsync over SSH (the karmacopia user needs a key the host accepts)
#   rclone:remote:path    an rclone remote, for cloud storage (configure with `rclone config` as karmacopia)
#   /mnt/somewhere        a mounted drive
KARMACOPIA_BACKUP_REMOTE='backup@nas.example:/volume1/karmacopia'
KARMACOPIA_BACKUP_KEEP_DAYS=14
```

Turn on the nightly run (about 02:30) for an instance, and try one straight away:

```bash
sudo bash /opt/karmacopia/app/deploy/setup-backup.sh pilot
sudo systemctl start karmacopia-backup@pilot.service
sudo journalctl -u karmacopia-backup@pilot.service -n 20
systemctl list-timers 'karmacopia-backup@*'
```

With no `KARMACOPIA_BACKUP_REMOTE` the backup is still made, with a warning that it exists
only on this server. The pilot is the instance that matters; the demo holds only seed data.

### Restoring

```bash
ls /opt/karmacopia/backups/pilot/
sudo bash /opt/karmacopia/app/deploy/restore.sh pilot /opt/karmacopia/backups/pilot/2026-11-09_023000 --yes
```

`restore.sh` checks the checksums, stops the service, replaces the database with the
backup, moves the media folder in use aside (it is kept as `media.before-restore-...`) and
unpacks the backed-up one, runs migrations and starts the service. Without `--yes` it
only says what it would do. To restore from the off-server copy, fetch the dated folder
back to the server first (`rsync -a user@host:/path/pilot/<date_time> /tmp/`) and point
`restore.sh` at it.

Do one restore for real before the pilot opens, onto the pilot instance while it is still
empty: make a backup, add a test Invite in the admin, restore, and check the Invite is gone.

## Abuse limits

The app rate-limits sign-up (10 per hour per client), login (20 per 15 minutes) and the
demo login (60 per 10 minutes) using Django's cache; counts are per gunicorn worker, so
treat them as approximate. For a firmer line, add a Cloudflare rate-limiting rule on
`/signup/` and `/login/` and turn on Bot Fight Mode. To restrict the whole site to
invited people (an investor demo), put a Cloudflare Access policy with email one-time
codes in front of the hostname; no app change needed.

## Updating

```bash
sudo -iu karmacopia /opt/karmacopia/app/deploy/deploy.sh          # the demo
sudo -iu karmacopia /opt/karmacopia/app/deploy/deploy.sh pilot    # the pilot
```

Each instance pulls into its own checkout, so the usual order is the demo first, look at
it, then the pilot. After a demo deploy that changes the terms version or adds a required
field to demo data, run `reseed.sh` once so the demo neighbours are rebuilt straight away
and not at the next nightly reseed.

## Logs

```bash
sudo journalctl -u karmacopia -f          # the demo
sudo journalctl -u karmacopia-pilot -f    # the pilot
```

## Scripts

| Script | Run as | Does |
|---|---|---|
| `setup-server.sh [instance]` | root | First install of an instance: service user, sudoers, clone, env file, migrate, seed, systemd. Idempotent. The demo also gets ufw and the reseed timer; other instances get the food catalog and no demo data. |
| `deploy.sh [instance]` | karmacopia | Update: pull, sync, migrate, collectstatic, food catalog, restart. |
| `setup-postgres.sh [instance]` | root | Install Postgres, create the instance's database and role, point the app at it, seed. |
| `set-public-host.sh [-i instance] host...` | karmacopia | Add public hostnames to the instance's settings and restart it. |
| `reseed.sh` | karmacopia | Demo only: wipe and recreate the demo users and their data. |
| `setup-tunnel.sh` | root | Demo only, first install: install cloudflared, connect the tunnel, add the hostname. |
| `backup.sh [instance]` | karmacopia | Back up the database and media, copy off the server, prune old backups. |
| `setup-backup.sh [instance]` | root | Install and start the nightly backup timer for an instance. |
| `restore.sh <instance> <folder> --yes` | root | Replace an instance's database and media with a backup. |
| `instance.sh` | (sourced) | Where an instance lives, from its name. |

## Postgres

```bash
sudo bash /opt/karmacopia/app/deploy/setup-postgres.sh            # the demo
sudo bash /opt/karmacopia/app/deploy/setup-postgres.sh pilot      # the pilot
```

Writes `DJANGO_DATABASE_URL` into the instance's env file and seeds it (the demo
neighbourhood for the demo, the food catalog for any other instance). Each instance has
its own database and its own role, so one cannot read the other's data. SQLite stays on
disk but is no longer used; nothing is copied across from it. Media files are unaffected.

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
