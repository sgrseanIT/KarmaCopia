# Deploying to the Debian server

Target: Sean's Debian machine on the LAN at 192.168.4.111, reached on port 8000.
This is the first, LAN-only setup: gunicorn under systemd, SQLite, WhiteNoise for
static files, Django serving uploaded media. A reverse proxy with HTTPS comes later
with the public demo URL.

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
uv run manage.py createsuperuser
exit
```

Back as the sudo user, install and start the service:

```bash
sudo cp /opt/karmacopia/app/deploy/karmacopia.service /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl enable --now karmacopia
sudo systemctl status karmacopia
```

Open http://192.168.4.111:8000/ from any device on the LAN.

## Updating

```bash
sudo -iu karmacopia /opt/karmacopia/app/deploy/deploy.sh
```

## Logs

```bash
sudo journalctl -u karmacopia -f
```

## Later: public URL

Install Caddy on 80/443 in front of gunicorn (or a Cloudflare Tunnel / Tailscale Funnel),
add the public hostname to `DJANGO_ALLOWED_HOSTS` and `DJANGO_CSRF_TRUSTED_ORIGINS`,
set `DJANGO_HTTPS=1`, let Caddy serve `/opt/karmacopia/data/media` and set
`DJANGO_SERVE_MEDIA=0`, then close port 8000 in ufw.
