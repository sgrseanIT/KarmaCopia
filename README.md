# Karmacopia web app

Proof-of-concept web app for Karmacopia, a community food-sharing platform.
The full plan is in `DEVELOPMENT_PLAN.md`; `docs/ARCHITECTURE.md` explains how the
code is put together. The original concept material (pitch deck, UI mockups, notes)
lives outside this repo in OneDrive.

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

Creates users `sean`, `diana`, `james`, `jessica` and a neighbour `tom` (password
`karma1234`) with cupboards, open shares, a pending request, message threads, four
Local Sellers, four Food Banks and grocer coupons. With `DJANGO_DEMO_LOGIN` on (the
default in development) the homepage and the `/start/` screen offer one-tap sign-in as any demo user. Demo
users are never staff. For the Django admin run `uv run manage.py ensure_admin`, which
creates the `admin` account and prints or files its password.

## Demo script (about four minutes)

Open the app on a phone or at phone width. Use two browsers, or one and log out between
users; the demo buttons at the foot of the homepage (and on `/start/`) sign you in with one tap.

The public homepage at `/` (`karma/templates/karma/home.html`, `static/css/home.css`)
carries the mission for investors and first-time visitors. Its three photos live in
`static/img/home/` as `hero.jpg` (4:5, 1000×1250), `food-back.jpg` and `community-back.jpg`
(both 4:3, 1200×900); replace the files to change them. Set `KARMACOPIA_CONTACT_EMAIL` to show a founder contact link.

1. **As Sean.** The Karma Board: items from neighbours sorted by what expires first,
   the ask bar at the top, his score in the corner. Tap Diana's tomatoes, read the
   trust facts, tap Take it. Note the toast and that the pickup spot is still hidden.
2. **As Diana.** Inbox shows Sean's request with his Karma. Review, Accept. The thread
   opens; send a quick reply. Mark as picked up: the +10 Karma toast fires and her
   score rises. Tap the score to see the ledger and the rules.
3. **As Jessica.** Type "swiss cheese" in the ask bar. Switch to Diana: the Inbox shows
   the request under Neighbours need; tap I have some. Back as Jessica: Accept; the
   thread opens.
4. **As Sean.** Ask for "saffron". Nobody has it, so the request shows the Whole Foods
   coupon his Karma unlocked. Open Promotions to see it saved.
5. **Drawer.** Local Sellers and a storefront; Food Banks with needs and I donated
   (+20 Karma); Karma Network with Tom's pending request; Me for the impact figures.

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
