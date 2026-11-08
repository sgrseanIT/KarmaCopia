# Karmacopia Web App: Proof-of-Concept Development Plan

Drafted 2026-11-03 from the concept material in `C:\Users\seanc\OneDrive\KarmaCopia`: the
August 2017 pitch deck, the KarmaCopia notes document, the mission statement, and the
28-screen UI v0.2 mockups. The code and this plan live in this repository,
https://github.com/sgrseanIT/KarmaCopia, checked out at `C:\Users\seanc\dev\karmacopia`.

## 1. What Karmacopia is (as captured in the existing material)

> Bring community back to food. Bring food back to the community.

A community food-sharing platform built around a **Karma score**. Users (Karmacopians)
keep a virtual **Cupboard** of what they have, post surplus to a shared **Karma Board**,
request items they are short on, and earn or spend Karma as they give and take.
Around that core sit three supporting features:

| Feature | What the mockups show |
|---|---|
| Karma Board | Grid of shared items (name, owner, photo). Tap to see owner card with Karma score, quantity, expiry. "Leave it / Take it". Owner gets a swipe-to-accept request card. |
| Cupboard | Grid of the user's own items with filter/sort. Floating action menu: Share Item, Request Item, Add Item (UPC scan). Onboarding "Setup" picks common staples. |
| Requests / Messages | Request cards ("Diana needs a couple pieces of Swiss Cheese"), accept/decline, then a chat thread to coordinate pickup. |
| Local Sellers | List of home-based sellers with rating, blurb, distance. Storefront page with product grid and prices. |
| Food Banks | List of nearby food banks with address and "Immediate needs". Donating earns extra Karma. |
| Promotions / Coupons | When no one has the item (or someone else took it), show a grocer coupon. Saved in a Coupons section. "Higher Karma, better deals." |
| Karma Network | Friends list (originally Facebook-sourced) chosen for sharing. |

Original 2017 stack plan was ExpressJS, MongoDB and Ionic. This plan replaces that with Python.

## 2. Proof-of-concept goal

Produce a working, demo-able web app in which one person can play two or three users
in different browser sessions and walk the full share loop end to end:

1. Sign up, pick staples for the Cupboard.
2. Share an item to the Karma Board.
3. A second user takes it; the first user accepts; both see Karma change.
4. The two coordinate pickup in a message thread.
5. A request for an item nobody has falls through to a coupon.
6. Browse Local Sellers, a storefront, and Food Banks (seeded data, read-only).

Everything else from the notes (RFID, smart measuring devices, payments, native apps,
restaurant Karma, grocer receipt QR codes) is explicitly out of scope for the PoC.

## 3. Recommended stack

| Layer | Choice | Why |
|---|---|---|
| Language | Python 3.12+ | Requested. Not yet installed on this machine (see section 7). |
| Web framework | **Django 5.x** | Auth, sessions, ORM, migrations, forms and an admin UI for free. The admin alone covers the "admin functions" roadmap item and lets you manage sellers, food banks and coupons without building screens. |
| Front end | Django templates + **HTMX** + a small CSS layer (Pico.css or Tailwind via CDN) | Mobile-first, server-rendered, no JavaScript build step. HTMX gives the modal cards, swipe/accept actions and live request badge without a SPA. |
| Database | SQLite in dev | Zero setup. Django makes a later move to Postgres a config change. |
| Package manager | **uv** | Fast, handles Python install, venv and lockfile in one tool. |
| Images | Local media folder, reusing `media/` and `images/` assets from this folder for seed data | Keeps the demo looking like the mockups. |
| Tests | pytest + pytest-django | Thin coverage of the Karma rules and the share/claim state machine. |

Deliberately deferred: Facebook login (use email/password for PoC), push notifications
(use HTMX polling for the request badge), real geolocation (store a zip code and fake
distance), UPC scanning (text entry only), payments.

## 4. Data model (first cut)

```
User            Django auth user + Profile(avatar, zip_code, share_radius_mi, add_as_you_go)
                karma_score and completed_share_count are derived, not stored
Friendship      user, friend, status            (the Karma Network)
FoodItem        name, category, image           (catalog of common foods, seeded)
CupboardItem    owner, food_item, quantity, expires_on
Share           owner, cupboard_item, quantity, photo, expires_on, pickup_window, pickup_spot,
                note, visibility(friends|neighbourhood), is_homemade, is_opened,
                status(open|claimed|completed|cancelled)
Claim           share, claimant, status(pending|accepted|declined), created_at
Request         requester, food_item, quantity, note, status(open|fulfilled|expired)
RequestOffer    request, offerer, status
Thread          share or request, participants
Message         thread, sender, body, sent_at
KarmaEvent      user, delta, reason, related object   (ledger; score is a sum)
Seller          owner, name, blurb, rating, zip_code, image
Product         seller, name, price, unit, image
FoodBank        name, address, image, immediate_needs (text)
Coupon          grocer, title, image, expires_on, min_karma
UserCoupon      user, coupon, earned_at, reason
```

Karma rules for the PoC (simple, tunable later):

- Share completed: giver +10, taker -5.
- Fulfil someone's request: +15.
- Donation to food bank logged: +20.
- Invite accepted: +5.
- Score never goes below 0. Score is derived from the KarmaEvent ledger so it is auditable.

## 5. Screens to build (mapped to the mockups)

| # | Screen | Mockup slides | PoC scope |
|---|---|---|---|
| 1 | Splash / sign up / login | 1, 2 | Email + password. No Facebook. |
| 2 | Setup: pick common foods | 22, 23 | Short checklist of seeded FoodItems, "add as you go" on by default. |
| 3 | Cupboard grid + filter | 18-21 | "Things I'm willing to share" grid, Share and Remove per item, Share FAB. No UPC. |
| 4 | Karma Board | 3 | Neighbourhood shares sorted expiring-first, filter chips, tiles with quantity, expiry, distance, owner avatar. |
| 5 | Item card (Leave it / Take it) | 4 | HTMX modal, large photo, item facts, full-width buttons, status line. |
| 6 | Incoming request card (accept/decline) | 5, 15 | HTMX modal, badge count in nav. |
| 7 | Coupon fallback | 6, 16 | Shown when a Request has no offers after N minutes (or immediately for demo) or a Share was already taken. |
| 8 | Share an Item form | 8, 25 | Name, quantity, expiry. |
| 9 | Messages / thread | 17, 28 | List of threads, thread view with "Coordinate pickup" input. |
| 10 | Navigation | 9 | Bottom tabs: Board, Cupboard, Inbox, Me. Drawer / sidebar: Local Sellers, Food Banks, Promotions, Karma Network, Settings. |
| 10a | Karma page | (new) | Ledger of KarmaEvents and "How to earn Karma". Opened from the score in the app bar. |
| 11 | Local Sellers list | 10 | Seeded, read-only. |
| 12 | Storefront | 11 | Seeded, read-only. |
| 13 | Food Banks | 12 | Seeded, read-only. Button "I donated" logs a KarmaEvent. |
| 14 | Karma Network | (nav only) | Friends list, add by email/username, accept. |
| 15 | Settings / profile | 13 | Avatar, zip, add-as-you-go toggle. |

Visual language from the mockups: Roboto (fonts are in `Fonts/`), blue app bar
(#2A6DB0-ish), white cards, photo-backed tiles with name overlay, bold italic Karma
number next to the avatar. The mockups' paisley/tie-dye header art was dropped on 2026-11-08
(the file was a watermarked stock preview); the drawer header now carries Sean's produce photo
(`static/img/drawer-header.jpg`) under a dark fade. The PoC should look like the
slides at phone width and simply widen on desktop.

## 5a. UI/UX review of the 2017 mockups

Reviewed 2026-11-03 against the 28 slides in `images/UI v0.2`. The visual identity
(blue app bar, photo tiles, bold italic Karma number, paisley and tie-dye accents) holds
up and should be kept. The findings below are about flow, information and trust, not
style. Each one says which phase picks it up.

### Keep as-is
- Photo-tile grid for the Karma Board and Cupboard. Food sells itself visually.
- Avatar plus Karma score in the app bar on every screen. It makes Karma feel like currency.
- Owner card on an item with their Karma score. Reputation at the moment of decision is right.
- Checklist-style Setup of common foods. Fast, and avoids a blank Cupboard.
- The name scheme: Karma Board, Cupboard, Karma Network. Distinctive and on-brand.

### Improve

1. **Sign-up is Facebook-only (slide 2).** Facebook login is a weak default in 2026 for the
   target demographic, and it blocks the demo if the app is not Facebook-approved.
   Use email and password now, add passkeys or a magic link later, and make friend import
   from contacts an optional step rather than the gate. *Phase 1.*

2. **Board tiles say only "Spinach - Sean" (slide 3).** The three facts that drive a
   take decision are missing: how much, how fresh, how far. Add a quantity line, an
   "expires in 2 days" chip, and a distance chip; show the owner as a small avatar rather
   than a name in the title. Sort expiring-soonest first by default, because rescuing food
   before it goes bad is the whole mission. Add filter chips (Expiring soon, Nearby,
   Friends, category) instead of the free-text filter box. *Phase 1.*

3. **"Leave it. / Take it." are small text links (slide 4).** Tap targets are too small and
   the owner's tie-dye card dominates the item. Make them full-width buttons, shrink the
   owner header, and show the item photo large. After "Take it", show the state plainly:
   "Waiting for Sean to confirm", then "Confirmed, pick up by Thursday". *Phase 1.*

4. **Swipe left/right to accept a request (slides 5, 15).** Swipe is a native-app gesture
   that is unreliable in a browser and invisible to new users. Use explicit Accept and
   Decline buttons, and collect incoming requests in a Requests inbox list rather than
   one modal at a time. Keep swipe as a touch-only enhancement later if wanted. *Phase 2.*

5. **The coupon appears as a consolation at the moment of disappointment (slides 6, 16).**
   "Sorry, someone took it. Here's an ad" reads as bait and switch. First offer the useful
   alternatives (other nearby shares of the same food, or "post a request"), then present
   the coupon as a Karma perk ("Your Karma unlocked $10 off at Whole Foods") rather than
   a consolation. Promotions stays as its own section. *Phase 2.*

6. **Cupboard as a full pantry inventory (slides 18 to 27).** Inventory apps have poor
   retention because keeping the list accurate is a chore; the 2017 notes list Fridge Pal
   and similar as failed comparisons. Reframe the Cupboard as "things I'm willing to
   share", not everything in the kitchen. Keep Setup to one short checklist, default
   "add as you go" to on, and cut the two-paragraph explanation dialog (slide 22) to one
   sentence with a toggle. Defer UPC scanning. *Phase 1.*

7. **Three actions hidden behind one floating button (slides 7, 24).** Share, Request and
   Add are the app's primary verbs and should not need a menu. Make the floating button
   always mean Share. Put "What do you need?" as a prominent ask bar at the top of the
   Board, which the 2017 notes already proposed as a button. *Phase 1 for Share, Phase 2
   for the ask bar.*

8. **Share form asks for name, quantity, expiry only (slides 8, 25).** Add a photo (camera
   on phones), a pickup window, a pickup spot ("porch cooler", "front desk"), a short note
   for allergens or "opened", and a visibility choice (friends, neighbourhood). Show the
   first three fields and tuck the rest under "More". *Phase 1.*

9. **Nothing explains what Karma is or how to earn it.** The score is everywhere but the
   rules are nowhere. Make the score tappable to open a Karma page with the ledger and
   a "How to earn Karma" list, and show a "+10 Karma" toast when a share completes.
   *Phase 1.*

10. **Hamburger drawer for seven destinations (slide 9).** Drawers hide the main loop.
    Use a bottom tab bar for the four primary destinations (Board, Cupboard, Inbox, Me)
    and keep the drawer, or a "More" tab, for Local Sellers, Food Banks, Promotions and
    Settings. On desktop width the drawer becomes a permanent sidebar. *Phase 1.*

11. **White text over busy photos (slides 10, 11).** Seller names and blurbs over cupcake
    photos are hard to read. Use a bottom gradient scrim and a consistent crop, and show
    the rating count next to the stars. *Phase 3.*

12. **Food bank "Immediate needs:" is empty and buried (slide 12).** Needs should be the
    headline as chips ("Canned beans", "Rice", "Diapers"), with an "I donated" action that
    logs Karma. When a share expires unclaimed, prompt "Donate it instead?" with the
    nearest food bank. *Phase 3.*

13. **Trust and safety are absent from every screen.** Shared food needs: packaged versus
    homemade, opened or sealed, best-by date, and the owner's completed-share count.
    Pickup location should be approximate until the owner accepts, and every card needs
    a report option. *Phase 1 for the item facts, Phase 3 for report and verification.*

14. **Empty board for a new user with no friends (cold start).** A friends-only board is
    empty on day one. Show neighbourhood shares within a radius by default, with a Friends
    filter, and put an "Invite" prompt in the empty state. *Phase 1.*

15. **Absolute dates and small details.** "Exp Date: 6/1/17" should read "expires in 3
    days". Tap targets below 44px, thin light-weight text on colour, and no focus states
    need fixing for accessibility. Settings (slide 13) and Messages (slide 28) are empty
    and need contents defined: notification preferences, share radius, visibility.
    *Phase 1 for dates and targets, Phase 3 for Settings.*

16. **No impact feedback.** The pitch leads with waste statistics but the app never shows
    the user their own. A "Me" page with shares completed, meals rescued and an estimate
    of pounds of food saved gives users a reason to come back and gives investors a
    screenshot. *Phase 4.*

## 6. Phases and milestones

### Phase 0: Environment (half a day) — DONE 2026-11-03
- Install Python and uv, create the project, git init, first commit.
- Django project skeleton runs, admin reachable, base template with nav shell.
- Done when: `uv run manage.py runserver` shows the empty Karma Board shell on a phone-width window.
- Outcome: Python 3.12.10, uv 0.13.7, git 2.56 installed via winget. Django 6.1 project scaffolded, nav drawer and Karma Board placeholder verified at phone width, 8 smoke tests passing, first commit on `main`.
- Later the same day the repo moved out of OneDrive to `C:\Users\seanc\dev\karmacopia` with GitHub as the backup, so the venv at `.venv` is no longer synced. The OneDrive folder keeps the concept material only.

### Phase 1: Core loop (the real PoC) — DONE 2026-11-03
Amended 2026-11-03 with the UI/UX review items marked Phase 1 in section 5a.

Outcome: everything below is built and verified in the browser at phone and desktop width.
27 tests cover the Karma rules, the share/claim state machine, board visibility and
sorting, and the views. `uv run manage.py seed_demo` creates users sean, diana, james and
jessica (password `karma1234`) with cupboards, eight open shares and a pending request,
so the two-browser demo works on first run. The Inbox tab already lists incoming requests,
hand-offs and outgoing claims; Phase 2 adds Requests and messaging to it.

Backend:
- Models + migrations for User/Profile, FoodItem, CupboardItem, Share, Claim, KarmaEvent.
- Share gains: photo, pickup window, pickup spot, note, visibility (friends or neighbourhood), packaged-or-homemade, opened-or-sealed.
- Profile gains: zip code, share radius, completed-share count.
- Karma ledger with the rules in section 4, exposed on a Karma page.
- Seed command that creates 4 demo users (Sean, Diana, James, Jessica) with cupboards and open shares matching the mockups, placed in the same neighbourhood so the board is full on first run.

Screens and flows:
- Auth: email and password sign-up and login. No Facebook.
- Setup: one short checklist of common foods, "add as you go" on by default with a one-line explanation.
- Navigation: bottom tab bar with Board, Cupboard, Inbox, Me; drawer keeps Local Sellers, Food Banks, Promotions, Settings; permanent sidebar at desktop width.
- Karma Board: neighbourhood shares by default sorted expiring-soonest, filter chips (Expiring soon, Nearby, Friends, category), tiles showing photo, name, quantity, "expires in N days", distance chip and owner avatar. Empty state with an Invite prompt.
- Item card: large item photo, compact owner header with Karma score and completed-share count, item facts (quantity, expiry, packaged/homemade, opened/sealed, approximate location, pickup window), full-width Take it and Leave it buttons, then a plain status line ("Waiting for Sean to confirm", "Confirmed, pick up by Thursday").
- Share form: floating button always means Share. Name, quantity, expiry visible; photo, pickup window, pickup spot, note, visibility under "More".
- Cupboard: reframed as "things I'm willing to share", grid with Share and Remove actions. No UPC scanning.
- Karma: score in the app bar is tappable and opens the ledger plus "How to earn Karma"; a "+10 Karma" toast on completed shares.
- Owner side: accept or decline a claim with explicit buttons (the inbox list itself is Phase 2; in Phase 1 the owner sees pending claims on their own item card).
- Baseline accessibility: 44px tap targets, relative dates everywhere, visible focus states, body text no lighter than Regular weight on colour.

Done when: the two-browser demo in section 2 steps 1 to 3 works, and every Phase 1 item in section 5a is visible in the app.

### Phase 2: Requests and messages — DONE 2026-11-03
- Request model and "Request Item" flow, offers from friends, accept.
- Threads and messages tied to a Share or Request.
- Request badge in nav via HTMX polling.
- Coupon fallback when no one has it / someone already took it, plus Promotions page.
- Done when: steps 4 and 5 of the demo work.

Outcome: the "What do you need?" ask bar sits at the top of the Board and creates a
Request. Neighbours see open requests in the Inbox and tap "I have some"; offering adds
the food to their Cupboard when "add as you go" is on. Accepting an offer creates a
confirmed Share so the existing hand-off, completion and Karma machinery applies, and
the giver earns the +15 "fulfilled a request" rate. Every confirmed share opens a
two-person message thread with quick replies; messages post over HTMX and refresh every
8 seconds; the Inbox badge polls every 20 seconds and counts claims, offers and unread
threads. Fallback order when something is missing: alternatives already on the board,
then a coupon framed as unlocked by the user's Karma, at most once per request and once
per missed share. Promotions lists held coupons, ones the user can claim, and ones that
need more Karma. 37 tests pass. `deploy/reseed.sh` refreshes the server's demo data.

### Phase 3: Community surfaces — DONE 2026-11-03
- Local Sellers list, storefront, Food Banks (seeded, admin-editable).
- Karma Network: friend requests, and Board/Requests filtered to friends.
- Settings page.
- Done when: step 6 works and a stranger can click through every nav item without hitting a dead end.

Outcome: every drawer item now leads somewhere. Local Sellers has a filterable list of
photo cards with a readable gradient scrim and rating counts (UI review item 11), and a
storefront with a product grid; four sellers and ten products are seeded, read-only, with
a note that ordering arrives with the pilot. Food Banks leads with "Needs now" chips, a
map link, and an "I donated" action that logs a Donation and awards +20 Karma once per
bank per day (item 12); an expired, unclaimed share shows "Donate it instead?" on its
card and donating closes the share. Karma Network has friend requests with accept and
decline, search by name or email, remove, and an invite link; when an invited user
finishes Setup the inviter earns +5 and they become friends. Settings holds share
radius, default visibility for new shares, add-as-you-go and notification preferences
(stored now, emails come with the public launch). Every item card from someone else has
a Report link that files a Report for the admin (item 13). A fifth demo user, Tom, is a
neighbour with a pending friend request to Sean. 46 tests pass. Food bank needs are
illustrative until real partner data replaces them.

### Phase 4: Polish for demo — DONE 2026-11-03, public URL live at https://www.karmacopia.app/
- Styling pass against the slides, empty states, error messages.
- Tests for Karma rules and Share/Claim state transitions.
- README with setup and a demo script.

Outcome: the Me page carries an impact section (food kept out of the bin in pounds,
meals, CO2e avoided, from constants in `karma/impact.py` that the pilot replaces) and a
neighbourhood summary for the last 30 days with top givers (UI review item 16). Branded
404 and 500 pages, a favicon, app icons and a web manifest so the app installs to a phone
home screen. The server runs on Postgres 17 (`deploy/setup-postgres.sh`); SQLite remains
the development default. Sean set up the Cloudflare Tunnel from the dashboard to localhost:8000;
`deploy/set-public-host.sh` then registered www.karmacopia.app and karmacopia.app with the
app (allowed hosts, CSRF origins, secure cookies). The www hostname is live over HTTPS;
the bare domain got its own tunnel route the same evening. Port 8000 was closed on the
LAN once the tunnel carried all traffic, so the only way in is through Cloudflare (SSH on
22 stays LAN-only). Security pass after going public: demo users are never staff, the
one-tap demo login refuses staff accounts, and the Django admin is a separate `admin`
account whose generated password sits in `/opt/karmacopia/admin-password.txt` on the box
(`manage.py ensure_admin`). Second pass the same evening: `next` redirects are validated as
same-host, image uploads are capped at 5 MB, sign-up, login and the demo login are
rate-limited per client (cache-based, approximate), and a systemd timer reseeds the demo
data nightly at 03:30. Still worth doing in the Cloudflare dashboard, no code needed: an
Access policy to restrict the site to invited emails during investor demos, Bot Fight
Mode, and a rate-limiting rule on `/signup/` and `/login/`. 58 tests pass.
- Deploy to Sean's Debian machine (decided 2026-11-03): Postgres, gunicorn and Caddy, exposed over HTTPS with Tailscale Funnel or a Cloudflare Tunnel so the demo can be shown from a phone. The same box hosts the closed pilot afterwards. Development stays on the Windows machine.
- Pulled forward and DONE (2026-11-03): the first LAN-only deployment is live at http://192.168.4.111:8000/ on the Debian 13 box "nomad". Gunicorn runs under systemd as the `karmacopia` service user from `/opt/karmacopia/app`, with SQLite and media under `/opt/karmacopia/data`, WhiteNoise for static files, and ufw allowing 8000 from 192.168.4.0/24 only. The server clones the private repo with its own read-only deploy key. Demo data is seeded and the demo user `sean` is a Django admin there. Everything is scripted under `deploy/`: `setup-server.sh` (root, idempotent) for first install, `deploy.sh` (as the service user) for updates. The sudo user for the box is `karmadev`, reached from the Windows machine as `ssh karmacopia`.

Each phase ends with a commit and a short demo. Phases 1 and 2 are the point of the PoC;
3 and 4 can be trimmed if time is short.

## 7. Environment facts and setup steps

Checked on this machine on 2026-11-03, before Phase 0:

- No real Python on PATH (only the Microsoft Store placeholder alias).
- No `py` launcher, no uv, no git or node found on PATH.
- winget is available (v1.29), so installs are one command each.
- The concept material lives in OneDrive; the code does not, so the venv and git objects are not synced.

Phase 0 installed all three tools with these commands (kept for setting up another machine):

```powershell
winget install --id Python.Python.3.12 -e
winget install --id astral-sh.uv -e
winget install --id Git.Git -e
```

Open a **new** terminal after installing so PATH picks them up. Day-to-day commands:

```powershell
cd "C:\Users\seanc\dev\karmacopia"
uv sync
uv run manage.py migrate
uv run manage.py runserver
uv run pytest
```

Layout:

```
C:\Users\seanc\OneDrive\KarmaCopia\   concept docs, mockups, fonts, photos (not code)
C:\Users\seanc\dev\karmacopia\        this git repo
  DEVELOPMENT_PLAN.md
  pyproject.toml
  manage.py
  config/                 settings, urls
  karma/                  models, views, templates, seed command
  static/                 css, fonts (copied from the OneDrive Fonts folder)
  media/                  uploaded and seed images (git-ignored)
```

## 8. Assumptions and open questions

Assumptions made so proceed without waiting:

- Email/password auth is acceptable for the PoC instead of Facebook sign-on.
- The Karma Board shows items from friends only (matches the "Karma Community" notes), with a dev toggle to show everyone for easier demos.
- Distances are faked from zip codes; no maps.
- Seed data uses the names and foods from the mockups.

Decisions confirmed 2026-11-03:

1. Demo audience is **investors**. Phase 4 polish and a deployed URL that works on a phone are therefore in scope, not optional.
2. Local Sellers and Food Banks are **read-only seed data** in the PoC. No storefront creation.
3. **Django** is the framework.

## 9. Path from PoC to live product

Recommendation: do not launch publicly from the start, but build the PoC as the first
version of the real product rather than a throwaway. Concretely:

- Keep the Django codebase production-shaped from day one: environment-based settings, Postgres-compatible models, a real user model, migrations committed, tests on the Karma rules. Nothing in the PoC should need a rewrite to go live.
- Investor demo (Phases 1 to 4) runs on a deployed URL with seeded data, hosted on the Debian machine. An empty board in a neighbourhood with no users is a worse pitch than a full, seeded one.
- Next step after the demo is a **closed pilot** with one real group of 15 to 30 people who already see each other daily (an office, an apartment building, a friends circle). The 2017 notes already call this out as the natural first market. A pilot produces real usage numbers, which investors weight far more than mockups, and surfaces the operational questions below with a forgiving audience.
- Public launch only after the pilot, because going live brings obligations the PoC deliberately skips:
  - Food safety and liability wording for shared food, and cottage-food law compliance for Local Sellers (varies by state).
  - Home addresses and pickup logistics, which are personal-safety and privacy issues, not just features.
  - Moderation, abuse and spam handling for a user-generated board.
  - Account recovery, email delivery, terms of service and a privacy policy.
  - Payments and tax handling if sellers transact in-app.
- Pitch deck refreshed 2026-11-03: a 14-slide first-touch deck at https://claude.ai/artifact/CHFvCrkQo5dgDLvpfcsx9M with current competitor and food-waste figures, a post-money SAFE ask, and product screenshots. The pressure-test notes and pre-meeting checklist are in `docs/pitch-review-2026.md`.
- Refresh the competition slide before the pitch (done in the 2026 deck). The 2017 comparison (Copia, Josephine, Olio) is nine years old; at minimum re-check Olio's US presence and Too Good To Go, and confirm which of the three still exist in the form described.
