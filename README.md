# Karmacopia web app

Proof-of-concept web app for Karmacopia, a community food-sharing platform.
The full plan is in `../DEVELOPMENT_PLAN.md`.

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

## Layout

```
config/    Django settings and root URLs
karma/     the app: models, views, templates
static/    css, fonts, images
media/     uploaded images (git-ignored)
```
