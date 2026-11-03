# Karmacopia web app

Proof-of-concept web app for Karmacopia, a community food-sharing platform.
The full plan is in `DEVELOPMENT_PLAN.md`. The original concept material (pitch deck,
UI mockups, notes) lives outside this repo in OneDrive.

## Stack

Python 3.12, Django, HTMX, SQLite in development. Dependencies are managed with uv.

## Run it

```powershell
uv sync
uv run manage.py migrate
uv run manage.py runserver
```

Then open http://127.0.0.1:8000/ at phone width.

## Tests

```powershell
uv run pytest
```

## Demo data

```powershell
uv run manage.py seed_demo
```

Creates users `sean`, `diana`, `james` and `jessica` (password `karma1234`) with
cupboards, open shares and a pending request.

## Configuration

Settings read from the environment with development defaults. See
`deploy/karmacopia.env.example` for the variables. Nothing needs setting for local work.

## Deploying

See `deploy/README.md`. Gunicorn under systemd on the Debian server, SQLite, WhiteNoise.

## Layout

```
config/    Django settings and root URLs
karma/     the app: models, views, templates
static/    css, fonts, images
media/     uploaded images (git-ignored)
deploy/    systemd unit, env example, deploy script, server instructions
```
