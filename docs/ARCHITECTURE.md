# Karmacopia: how the code is put together

A guide for reading the codebase. It assumes you can read code but have not spent much
time in Python or Django. Read it top to bottom once, then keep it open while you look
at the files. Everything here describes the code as it is in this repository today.

## 1. The shape of the system

```
 phone or laptop
      |  https://www.karmacopia.app/board/
      v
 Cloudflare (TLS, tunnel) ---> cloudflared on the Debian box
      |                               |
      |                               v  http://localhost:8000
      |                         gunicorn (2 worker processes)
      |                               |
      |                               v
      |                         Django: config/urls.py picks a view
      |                               |
      |              +----------------+----------------+
      |              v                v                v
      |       karma/views.py    karma/services.py   karma/models.py
      |       (one function     (the rules:         (the tables:
      |        per page or      claim, accept,       Share, Claim,
      |        action)          complete...)         KarmaEvent...)
      |              |                                  |
      |              v                                  v
      |       karma/templates/   <--- data ---   Postgres (SQLite in dev)
      |       (HTML pages)
      v
 HTML back to the browser; HTMX swaps small pieces without a full reload
```

Every file in the project sits somewhere on that path. When a file is confusing, ask
"where on this diagram does it live?" and it usually becomes clear.

Django is a framework: it provides the URL routing, the database layer, the HTML
templating, sessions, login, the admin screens and the test runner. Our code is the part
that is specific to Karmacopia. Almost all of it lives in one folder, `karma/`, which
Django calls an "app". The other folder, `config/`, is the project's settings and the
top-level URL table.

## 2. Reading a Python file

A few things that trip people up, using lines from this codebase.

**Imports come first.** The top of every file lists what it borrows from elsewhere:

```python
from django.shortcuts import get_object_or_404, redirect, render
from . import services
from .models import Claim, Share
```

`from django...` borrows from the framework. `from .models` borrows from the file
`models.py` in the same folder (the dot means "this package"). Nothing is global; if a
file uses `Share`, it imported it.

**Indentation is the structure.** There are no braces. A block is everything indented
under the line that ends with a colon. A function ends when the indentation returns to
the margin.

**A function is `def`.** In `views.py`, every function that takes `request` as its first
argument is a view: Django calls it when a URL matches, hands it the HTTP request, and
sends back whatever it returns.

```python
@login_required
def board(request):
    ...
    return render(request, "karma/board.html", ctx)
```

The `@login_required` line above it is a decorator: it wraps the function so that
anonymous visitors are sent to the login page before `board` ever runs. We use a few
of these: `@login_required`, `@require_POST` (reject anything but a form submission),
and our own `@throttle` (rate limit).

**A class is `class`.** In `models.py`, each class describes one database table:

```python
class Claim(models.Model):
    share = models.ForeignKey(Share, on_delete=models.CASCADE, related_name="claims")
    claimant = models.ForeignKey(User, on_delete=models.CASCADE, related_name="claims")
    status = models.CharField(max_length=20, choices=Status.choices, default=Status.PENDING)
```

Each attribute is a column. `ForeignKey` is a link to a row in another table.
`related_name="claims"` means that from a `Share` you can write `share.claims` to get
its claims back. Methods on the class (`def something(self)`) are behaviour attached to
a row; `self` is the row. A method marked `@property` is read like a field:
`share.is_open` rather than `share.is_open()`.

**`services.py` is plain functions with rules.** No Django magic; a function takes
objects, checks the rules, changes the objects, and raises `ShareError` with a sentence
when a rule is broken. The view catches that sentence and shows it as a toast.

**Templates are HTML with holes.** `{{ share.title }}` prints a value, `{% if %}` and
`{% for %}` are control flow, `{% url 'board' %}` turns a URL name into a path.
Templates can only read; they cannot change data.

**Tests are functions named `test_...`.** `pytest` finds them, runs each against a
fresh throwaway database, and reports pass or fail.

## 3. The layers, and the rule for where things go

```
templates/   render pages            may read models, never change them
views.py     handle one request      parse input, call a service, pick a template
services.py  enforce the rules       the only place that changes Share, Claim, Karma...
models.py    define the data         tables, relationships, small read-only helpers
tests.py     prove the rules         mostly against services and views
```

The discipline that makes the code readable: a view never decides whether someone may
take an item; it asks `services.claim_share` and reports the answer. If you want to know
what the app allows, read `services.py`. If you want to know what a page shows, read its
view and template. If you want to know what is stored, read `models.py`.

## 4. File by file

Start with the one in bold in each row.

| File | Owns | Read first |
|---|---|---|
| `config/settings.py` | Everything configurable: database, hosts, static files, time zone. Reads environment variables with development defaults. | The `env(...)` helpers at the top, then `DATABASES`. |
| `config/urls.py` | Hands all paths to `karma/urls.py`, plus `/admin/` and media files. | Short; read all of it. |
| `karma/urls.py` | The URL table: path pattern, view function, name. Names are what templates use. | **Read all of it**; it is the index of the app. |
| `karma/views.py` | One function per page or action. Sections are marked with comment banners. | **`board`, `share_detail`, `share_action`.** |
| `karma/services.py` | The rules for shares, claims, requests, offers, messages, coupons, donations, friends, reports. | **`claim_share`, `accept_claim`, `complete_share`.** |
| `karma/models.py` | The tables. Grouped: people, food, requests, messages, promotions, sellers, food banks, trust, Karma. | **`Share`, `Claim`, `KarmaEvent`.** |
| `karma/forms.py` | Form field definitions and validation (sign-up, share, cupboard, profile, settings, report). | `ShareForm`. |
| `karma/context_processors.py` | Values every template gets: the nav items, the Karma score, the inbox count. | `nav`. |
| `karma/impact.py` | The estimate constants and the three functions behind the Me page's impact figures. | The constants. |
| `karma/geo.py` | Fake distance from two zip codes. A placeholder for real geolocation. | All of it, it is tiny. |
| `karma/throttle.py` | The rate-limit decorator. | `throttle`. |
| `karma/admin.py` | Which tables appear in Django's admin and which columns they show. | Skim. |
| `karma/templates/karma/` | One HTML file per page; files starting with `_` are fragments loaded into a page or a modal. | `base.html`, then `board.html`, `_tile.html`, `_share_detail.html`. |
| `karma/management/commands/` | Command-line tools: `seed_catalog` loads the food catalog and Setup staples, `seed_demo` builds the demo neighbourhood on top of it, `ensure_admin` creates the admin account. | `seed_catalog.py` for foods, `seed_demo.py` for the rest; the data lists are at the top of each. |
| `karma/migrations/` | Generated history of every table change. Django writes these; we only run them. | Nothing; never edit by hand. |
| `karma/tests.py` | 58 tests, grouped by feature with comment banners. | The Phase 1 share-loop tests. |
| `static/css/app.css` | All styling. One file, sections match the pages. | The `:root` colour variables. |
| `deploy/` | Server scripts and the systemd units. See section 8. | `README.md` in that folder. |

## 5. One feature, end to end: "Take it"

Sean taps Take it on Diana's tomatoes. Follow it through the files.

**1. The button** is in `karma/templates/karma/_share_detail.html`, inside the branch
for a viewer who is not the owner and has no claim yet:

```html
<form method="post" action="{% url 'share_action' share.pk 'take' %}">
  {% csrf_token %}<input type="hidden" name="next" value="{{ next }}">
  <button class="btn btn-primary" type="submit">Take it</button>
</form>
```

`{% url 'share_action' share.pk 'take' %}` becomes `/shares/3/take/`. The hidden
`next` says where to go afterwards. `csrf_token` is Django's protection against forged
form posts.

**2. The URL table** in `karma/urls.py` matches that path:

```python
path("shares/<int:pk>/<slug:action>/", views.share_action, name="share_action"),
```

`<int:pk>` captures `3` and `<slug:action>` captures `take`; both are passed to the
view as arguments.

**3. The view** `share_action` in `karma/views.py` loads the share, dispatches on the
action word, and reports the outcome:

```python
@login_required
@require_POST
def share_action(request, pk, action):
    share = get_object_or_404(Share.objects.select_related("owner", "food_item"), pk=pk)
    user = request.user
    try:
        if action == "take":
            if not share.is_open and share.owner_id != user.pk:
                return redirect("share_gone", pk=share.pk)
            services.claim_share(share, user)
            messages.success(request, f"Asked {share.owner.profile.display_name} ...")
        ...
    except services.ShareError as exc:
        messages.error(request, str(exc))
    return redirect(_next_url(request))
```

Notice what the view does not do: it never checks whether Sean is the owner or whether
someone else got there first. Those are rules, so they live in the service.

**4. The rule** is `claim_share` in `karma/services.py`:

```python
def claim_share(share: Share, user) -> Claim:
    if share.owner_id == user.pk:
        raise ShareError("You can't take your own item.")
    if not share.is_open:
        raise ShareError("That item is no longer available.")
    if share.claim_by(user):
        raise ShareError("You already asked for this item.")
    return Claim.objects.create(share=share, claimant=user)
```

Three checks, then one row written to the `Claim` table with status `pending`. Nothing
else changes yet: the share stays open until Diana accepts.

**5. The data.** `Claim` and `Share` are classes in `karma/models.py`. `share.is_open`
and `share.claim_by(user)` are small helpers on `Share` that hide the status strings.

**6. The redirect.** `_next_url` sends Sean back to the board. The toast he sees comes
from `messages.success`; `base.html` renders any queued messages as toasts.

**7. Diana's side** is the same pattern. Her Inbox view counts pending claims on her
open shares. Accept posts to `/shares/3/accept/`, the view calls
`services.accept_claim`, which marks the claim accepted, declines any rivals, flips the
share to `claimed`, and opens a message thread. Later, "Mark as picked up" posts
`complete`, and `services.complete_share` flips the share to `completed`, removes the
item from Diana's Cupboard, and writes two rows to `KarmaEvent`: +10 for Diana, -5 for
Sean. The view turns Diana's event into the "+10 Karma" toast.

**8. The proof** is `test_full_share_loop_awards_karma` in `karma/tests.py`, which
runs exactly this sequence against a temporary database and checks every state and
score along the way. When you change a rule, that test tells you what you broke.

Requests follow the same shape with different names: `request_create`,
`request_action`, `offer_on_request`, `accept_offer`. The trick in `accept_offer` is
that accepting an offer creates a `Share` already in the `claimed` state, so pickup,
completion and Karma reuse the share machinery instead of duplicating it.

## 6. The data model

```
 User (Django's) --1:1-- Profile (zip, radius, prefs, invited_by)
   |                       
   |-- Friendship (symmetric, one row per pair)   FriendRequest (pending/accepted/declined)
   |
   |-- CupboardItem --> FoodItem (catalog: name, category, image)
   |
   |-- Share --> FoodItem          Share.request --> Request (when it fulfils one)
   |     |-- Claim (one per interested taker; one becomes accepted)
   |     |-- Thread --1:1 (opened on accept) -- ThreadMember, Message
   |     |-- Report
   |
   |-- Request --> FoodItem
   |     |-- RequestOffer (one per neighbour who has it)
   |     |-- coupon --> UserCoupon (fallback perk, at most one)
   |
   |-- KarmaEvent (append-only ledger: delta, reason, share)
   |-- UserCoupon --> Coupon (grocer offers, min_karma)
   |-- Donation --> FoodBank (needs, address)
   
 Seller --> Product        (read-only seed data in the PoC)
```

Three decisions worth knowing the reason for.

- **Karma is a ledger, not a number.** `KarmaEvent` rows are never edited; the score is
  their sum, floored at zero. That makes every score explainable on the Karma page and
  impossible to corrupt by a bug that forgets to update a counter.
- **A request becomes a share.** Rather than a second hand-off flow for requests,
  accepting an offer creates a `Share` from the offerer to the requester, already
  claimed. One set of rules, one set of tests, one message thread model.
- **Shares link to the Cupboard but do not depend on it.** A share may point at a
  `CupboardItem` so completion can remove it, but you can share anything whether or not
  it was in your Cupboard. The Cupboard is "things I am willing to share", not inventory.

Status strings are the state machines. `Share`: open, claimed, completed, cancelled.
`Claim`: pending, accepted, declined, withdrawn. `Request`: open, matched, fulfilled,
cancelled. Every transition is a function in `services.py`.

## 7. The front end

There is no JavaScript build and no framework. Pages are server-rendered templates.
Two small libraries do the interactive parts:

- **HTMX** (one script tag in `base.html`). An element with `hx-get="/shares/3/"` and
  `hx-target="#modal"` fetches that URL and drops the HTML into the modal container. The
  same view serves both cases: `_render_modal_or_page` in `views.py` returns just the
  fragment when the request came from HTMX, and the fragment wrapped in the full page
  when someone opens the URL directly. Message threads and the inbox badge poll the
  same way with `hx-trigger="every 8s"`.
- **A few lines of inline script** in `base.html` close the modal on Escape and hide
  toasts after four seconds.

`base.html` is the frame every page extends: head, the drawer, the app bar with the
Karma score, the bottom tab bar, the modal container and the toast area. The nav items
and the inbox count come from `context_processors.py`, which runs for every request.

`app.css` is plain CSS with variables at the top for the colours. At 900px and wider the
drawer becomes a permanent sidebar and the tab bar hides; that is a media query near
the "Layout" comment.

## 8. Operations

**Locally.** `uv` manages Python and dependencies (`pyproject.toml` lists them,
`uv.lock` pins exact versions). `uv run manage.py runserver` starts the dev server with
SQLite, `uv run pytest` runs the tests, `uv run manage.py seed_demo` builds the demo
neighbourhood. Settings default to development values when no environment variables
are set.

**On the server.** The Debian box runs the same code from `/opt/karmacopia/app`, as a
dedicated `karmacopia` user, under gunicorn managed by systemd. Settings come from
`/opt/karmacopia/karmacopia.env`: debug off, the hostnames, the Postgres URL, the demo
login flag. Static files are served by WhiteNoise inside the Django process; uploaded
media by Django from `/opt/karmacopia/data/media`. Traffic arrives only through the
Cloudflare Tunnel; no port is open to the internet.

**Getting code there.** Push to GitHub, then on the box
`sudo -iu karmacopia /opt/karmacopia/app/deploy/deploy.sh` pulls, installs, migrates,
collects static files and restarts. The scripts in `deploy/` each do one job and are
listed in `deploy/README.md`. A systemd timer reseeds the demo data nightly.

**Secrets.** The secret key, the database password and the admin password were all
generated on the box and live only in files there. Nothing secret is in the repository.

## 9. Where to go next

1. Open `karma/urls.py` and `karma/views.py` side by side and match each path to its
   view. That is the whole surface of the app.
2. Trace "Take it" (section 5) with the files open.
3. Trace a second feature on your own: "What do you need?" from the ask bar in
   `board.html` to `request_create`, `request_detail`, `offer_on_request` and
   `accept_offer`. Check your understanding against
   `test_request_offer_accept_creates_confirmed_share_and_thread`.
4. Change something small and run the tests: raise the giver's Karma to +12 in
   `KarmaEvent.POINTS` and see which tests object.
