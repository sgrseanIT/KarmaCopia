from django.conf import settings
from django.contrib import messages
from django.contrib.auth import login
from django.contrib.auth.decorators import login_required
from django.contrib.auth.views import LoginView, PasswordResetConfirmView, PasswordResetView
from django.urls import reverse_lazy
from django.db.models import Q
from django.http import Http404, HttpResponse
from django.utils import timezone
from django.utils.decorators import method_decorator

from . import throttle as limits
from .throttle import throttle
from django.shortcuts import get_object_or_404, redirect, render
from django.templatetags.static import static
from django.urls import reverse
from django.views.decorators.http import require_POST

from . import services
from .context_processors import inbox_count_for
from .forms import (
    CupboardAddForm,
    MemberPasswordResetForm,
    ProfileForm,
    ReportForm,
    SettingsForm,
    SetupForm,
    ShareForm,
    SignupForm,
)
from .geo import distance_label, distance_miles
from .matching import EXACT, match_food_name
from .models import (
    Claim,
    Coupon,
    CupboardItem,
    Donation,
    FoodBank,
    FriendRequest,
    Friendship,
    KarmaEvent,
    Product,
    Request,
    RequestOffer,
    Seller,
    Share,
    Thread,
    UserCoupon,
)

BOARD_FILTERS = [
    ("all", "All"),
    ("expiring", "Expiring soon"),
    ("nearby", "Nearby"),
    ("friends", "Friends"),
    ("mine", "Mine"),
]

QUICK_REPLIES = [
    "On my way!",
    "Left it on the porch.",
    "Running 10 minutes late.",
    "Got it, thank you!",
]


def _render_modal_or_page(request, partial, page, ctx):
    """HTMX requests get the modal body; direct visits get it wrapped in the base layout."""
    if getattr(request, "htmx", False):
        return render(request, partial, ctx)
    ctx["partial"] = partial
    return render(request, page, ctx)


def _next_url(request, default="board"):
    """A safe local redirect target: same host only, never protocol-relative."""
    from django.utils.http import url_has_allowed_host_and_scheme

    nxt = request.POST.get("next") or request.GET.get("next")
    if nxt and url_has_allowed_host_and_scheme(nxt, allowed_hosts={request.get_host()}, require_https=request.is_secure()):
        return nxt
    return reverse(default)


class Viewer:
    """What the current user can see, computed once per request."""

    def __init__(self, user):
        self.user = user
        self.profile = user.profile
        self.friend_ids = Friendship.friend_ids(user)
        self.household_ids = services.household_user_ids(user)

    def annotate(self, obj, owner):
        owner_profile = owner.profile
        obj.distance = distance_miles(self.profile.zip_code, owner_profile.zip_code)
        obj.distance_label = distance_label(obj.distance)
        obj.is_mine = owner.pk == self.user.pk
        obj.is_friend = owner.pk in self.friend_ids
        # From another member of my Household: shown, but never takeable.
        obj.is_ours = not obj.is_mine and owner.pk in self.household_ids
        return obj

    def can_see(self, obj):
        if obj.is_mine or obj.is_ours or obj.is_friend:
            return True
        if obj.visibility == Share.Visibility.FRIENDS:
            return False
        return obj.distance is not None and obj.distance <= self.profile.share_radius_mi


# ---------------------------------------------------------------------------
# Entry, auth, setup
# ---------------------------------------------------------------------------


DEMO_USERNAMES = ["sean", "diana", "james", "jessica"]


def _demo_users():
    if not settings.DEMO_LOGIN or settings.PILOT_MODE:
        return []
    from django.contrib.auth import get_user_model

    users = (
        get_user_model().objects.filter(username__in=DEMO_USERNAMES, is_staff=False, is_superuser=False)
        .select_related("profile")
    )
    return sorted(users, key=lambda u: DEMO_USERNAMES.index(u.username))


def home(request):
    """Public homepage: the mission first, then a way into the app."""
    if request.user.is_authenticated:
        return redirect("board")
    if settings.PILOT_MODE:
        # The investor homepage belongs to the demo; pilot households just sign in.
        return redirect("login")
    points, reason = KarmaEvent.POINTS, KarmaEvent.Reason
    ctx = {
        "demo_users": _demo_users(),
        "contact_email": settings.CONTACT_EMAIL,
        "og_image": request.build_absolute_uri(static("img/home/hero.jpg")),
        "karma_rules": [
            ("Share food with a neighbour", points[reason.SHARE_GIVEN]),
            ("Take food from a neighbour", points[reason.SHARE_TAKEN]),
            ("Fill someone's request", points[reason.REQUEST_FULFILLED]),
            ("Give to a food bank", points[reason.FOODBANK_DONATION]),
        ],
    }
    return render(request, "karma/home.html", ctx)


def splash(request):
    """Sign up, log in, or pick a demo neighbour. Reached from the homepage."""
    if request.user.is_authenticated:
        return redirect("board")
    if settings.PILOT_MODE:
        return redirect("login")
    return render(request, "karma/splash.html", {"demo_users": _demo_users()})


class ThrottledLoginView(LoginView):
    template_name = "karma/login.html"
    redirect_authenticated_user = True

    @method_decorator(throttle("login", limit=20, window_seconds=900))
    def dispatch(self, request, *args, **kwargs):
        return super().dispatch(request, *args, **kwargs)


class ThrottledPasswordResetView(PasswordResetView):
    """Ask for a reset link. The answer is the same whether or not the address has an account."""

    form_class = MemberPasswordResetForm
    template_name = "karma/password_reset.html"
    email_template_name = "karma/email/password_reset.txt"
    subject_template_name = "karma/email/password_reset_subject.txt"
    success_url = reverse_lazy("password_reset_sent")

    @method_decorator(throttle("password_reset", limit=5, window_seconds=3600))
    def dispatch(self, request, *args, **kwargs):
        return super().dispatch(request, *args, **kwargs)


class MemberPasswordResetConfirmView(PasswordResetConfirmView):
    """Choose a new password from the emailed link, then go straight in."""

    template_name = "karma/password_reset_confirm.html"
    post_reset_login = True
    success_url = reverse_lazy("board")


def password_reset_sent(request):
    return render(request, "karma/password_reset_sent.html")


@throttle("demo", limit=60, window_seconds=600, methods=("GET", "POST"))
def demo_login(request, username):
    """Sign in as one of the seeded demo users without a password (DEMO_LOGIN only)."""
    if not settings.DEMO_LOGIN or settings.PILOT_MODE or username not in DEMO_USERNAMES:
        raise Http404
    from django.contrib.auth import get_user_model

    user = get_object_or_404(get_user_model(), username=username)
    if user.is_staff or user.is_superuser:
        # Never hand out a staff session without a password, whatever the seed did.
        raise Http404
    login(request, user)
    return redirect(_next_url(request))


@throttle("signup", limit=10, window_seconds=3600)
def signup(request):
    if request.user.is_authenticated:
        return redirect("board")
    code = (request.POST.get("invite") or request.GET.get("invite") or "").strip()
    invite, invite_problem = services.lookup_invite(code)
    form = SignupForm(request.POST or None, initial={"ref": request.GET.get("ref", ""), "invite": code})
    if request.method == "POST" and form.is_valid():
        try:
            user = form.save()
        except services.InviteError as exc:
            # Someone took the last use while this visitor was filling in the form.
            invite, invite_problem = None, str(exc)
            form.add_error(None, invite_problem)
        else:
            login(request, user)
            return redirect("setup")
    inviter = None
    ref = request.GET.get("ref")
    if invite and invite.is_personal and invite.created_by_id:
        inviter = invite.created_by
    elif ref and not settings.PILOT_MODE:
        from django.contrib.auth import get_user_model

        inviter = get_user_model().objects.filter(username__iexact=ref).select_related("profile").first()
    ctx = {
        "form": form,
        "inviter": inviter,
        "invite": invite,
        "invite_problem": invite_problem,
        # In pilot mode there is no form at all without a usable Invite.
        "closed": settings.PILOT_MODE and invite is None,
        "invite_only_message": services.INVITE_ONLY,
        "contact_email": settings.CONTACT_EMAIL,
    }
    return render(request, "karma/signup.html", ctx)


LEGAL_DOCS = {
    "terms": "Terms of Service",
    "privacy": "Privacy Policy",
    "safety": "Food-Sharing Safety Notice",
}


def legal(request, doc):
    """The three public documents. Readable without signing in."""
    ctx = {
        "doc": doc,
        "doc_title": LEGAL_DOCS[doc],
        "docs": list(LEGAL_DOCS.items()),
        "terms_version": settings.TERMS_VERSION,
        "contact_email": settings.CONTACT_EMAIL,
    }
    return render(request, f"karma/legal/{doc}.html", ctx)


@login_required
def terms_accept(request):
    """Shown when the documents have changed since the member last agreed."""
    from .models import TermsAcceptance

    target = _next_url(request)
    if TermsAcceptance.has_current(request.user):
        return redirect(target)
    error = None
    if request.method == "POST":
        if request.POST.get("accept_terms"):
            TermsAcceptance.record(request.user)
            return redirect(target)
        error = "Please tick the box to carry on, or sign out below."
    ctx = {
        "bare_page": True,
        "docs": list(LEGAL_DOCS.items()),
        "terms_version": settings.TERMS_VERSION,
        "change_note": settings.TERMS_CHANGE_NOTE,
        "first_time": not TermsAcceptance.objects.filter(user=request.user).exists(),
        "error": error,
        "next": target,
    }
    return render(request, "karma/terms_accept.html", ctx)


@login_required
def setup(request):
    profile = request.user.profile
    form = SetupForm(request.POST or None, initial={"add_as_you_go": profile.add_as_you_go})
    if request.method == "POST" and form.is_valid():
        for food in form.cleaned_data["items"]:
            CupboardItem.objects.get_or_create(owner=request.user, food_item=food)
        profile.add_as_you_go = form.cleaned_data["add_as_you_go"]
        profile.setup_done = True
        profile.save(update_fields=["add_as_you_go", "setup_done"])
        services.reward_inviter(profile)
        messages.success(request, "Your Cupboard is ready.")
        return redirect("board")
    return render(request, "karma/setup.html", {"form": form})


# ---------------------------------------------------------------------------
# Karma Board
# ---------------------------------------------------------------------------


def _open_requests_for(viewer: Viewer):
    """Open requests from other people the viewer could help with."""
    out = []
    qs = (
        Request.objects.filter(status=Request.Status.OPEN)
        .exclude(requester=viewer.user)
        .select_related("requester__profile", "food_item")
    )
    for req in qs:
        viewer.annotate(req, req.requester)
        if viewer.can_see(req) and not req.is_ours:
            req.my_offer = req.offer_by(viewer.user)
            out.append(req)
    return out


@login_required
def board(request):
    viewer = Viewer(request.user)
    if not viewer.profile.setup_done:
        return redirect("setup")
    active = request.GET.get("f", "all")
    if active not in dict(BOARD_FILTERS):
        active = "all"

    shares = []
    qs = Share.objects.filter(status=Share.Status.OPEN).select_related("owner__profile", "food_item")
    for share in qs:
        viewer.annotate(share, share.owner)
        if not viewer.can_see(share):
            continue
        if active == "expiring" and not share.is_expiring_soon:
            continue
        if active == "nearby" and not (share.distance is not None and share.distance <= 1.0):
            continue
        if active == "friends" and not share.is_friend:
            continue
        if active == "mine" and not share.is_mine:
            continue
        shares.append(share)
    shares.sort(key=lambda s: (s.days_left is None, s.days_left if s.days_left is not None else 0, -s.pk))

    ctx = {
        "shares": shares,
        "filters": [{"key": k, "label": v, "active": k == active} for k, v in BOARD_FILTERS],
        "active_filter": active,
        "neighbour_requests": len(_open_requests_for(viewer)),
    }
    return render(request, "karma/board.html", ctx)


@login_required
def share_detail(request, pk):
    share = get_object_or_404(
        Share.objects.select_related("owner__profile", "food_item", "cupboard_item"), pk=pk
    )
    viewer = Viewer(request.user)
    viewer.annotate(share, share.owner)
    my_claim = None if share.is_mine else share.claim_by(request.user)
    accepted = share.accepted_claim
    thread = Thread.objects.filter(share=share).first()
    nearest_bank = None
    if share.is_mine and share.is_open and share.is_expired:
        nearest_bank = _nearest_food_bank(viewer.profile.zip_code)
    ctx = {
        "share": share,
        "owner": share.owner.profile,
        "my_claim": my_claim,
        "accepted": accepted,
        "pending_claims": share.pending_claims if share.is_mine else [],
        "show_exact_pickup": share.is_mine
        or (my_claim is not None and my_claim.status == Claim.Status.ACCEPTED),
        "thread": thread if thread and thread.members.filter(user=request.user).exists() else None,
        "nearest_bank": nearest_bank,
        "next": request.GET.get("next") or reverse("board"),
    }
    return _render_modal_or_page(request, "karma/_share_detail.html", "karma/share_page.html", ctx)


@login_required
def share_create(request):
    cupboard_item = None
    if request.GET.get("cupboard"):
        cupboard_item = get_object_or_404(CupboardItem, pk=request.GET["cupboard"], owner=request.user)
    initial = {}
    if cupboard_item:
        initial = {
            "food_name": cupboard_item.food_item.name,
            "quantity": cupboard_item.quantity,
            "expires_on": cupboard_item.expires_on,
        }
    initial.setdefault("visibility", request.user.profile.default_visibility)
    form = ShareForm(request.POST or None, request.FILES or None, initial=initial)
    if request.method == "POST" and form.is_valid():
        cupboard_pk = request.POST.get("cupboard_item")
        if cupboard_pk:
            cupboard_item = CupboardItem.objects.filter(pk=cupboard_pk, owner=request.user).first()
        share = form.save(owner=request.user, cupboard_item=cupboard_item)
        messages.success(request, f"{share.title} is on the Karma Board.")
        return redirect(_next_url(request))
    ctx = {"form": form, "cupboard_item": cupboard_item, "next": _next_url(request)}
    return _render_modal_or_page(request, "karma/_share_form.html", "karma/share_form_page.html", ctx)


@login_required
@require_POST
def share_action(request, pk, action):
    share = get_object_or_404(Share.objects.select_related("owner", "food_item"), pk=pk)
    user = request.user
    try:
        if action == "take":
            if not share.is_open and share.owner_id != user.pk:
                # Someone beat them to it: offer alternatives, then a coupon.
                return redirect("share_gone", pk=share.pk)
            services.claim_share(share, user)
            messages.success(request, f"Asked {share.owner.profile.display_name} for the {share.title}. Waiting for them to confirm.")
        elif action == "leave":
            services.withdraw_claim(share, user)
            messages.info(request, f"You left the {share.title}.")
        elif action in ("accept", "decline"):
            claim = get_object_or_404(Claim, pk=request.POST.get("claim"), share=share)
            who = claim.claimant.profile.display_name
            if action == "accept":
                services.accept_claim(claim, user)
                messages.success(request, f"Confirmed. {who} can pick up the {share.title}. Say hello in Messages.")
                return redirect("thread", pk=share.thread.pk)
            services.decline_claim(claim, user)
            messages.info(request, f"Declined {who}'s request.")
        elif action == "complete":
            events = services.complete_share(share, user)
            mine = next((e for e in events if e.user_id == user.pk), None)
            if mine and mine.delta:
                messages.success(request, f"{mine.delta:+d} Karma", extra_tags="karma")
            messages.success(request, f"{share.title} handed off. Nice work.")
        elif action == "cancel":
            services.cancel_share(share, user)
            messages.info(request, f"Took the {share.title} off the board.")
        else:
            raise Http404
    except services.ShareError as exc:
        messages.error(request, str(exc))
    return redirect(_next_url(request))


@login_required
def share_gone(request, pk):
    """Shown when the viewer tried to take a share that was already gone."""
    share = get_object_or_404(Share.objects.select_related("owner__profile", "food_item"), pk=pk)
    viewer = Viewer(request.user)
    alternatives = [
        viewer.annotate(s, s.owner)
        for s in services.alternatives_for(share.food_item, request.user, exclude_share=share)
    ]
    coupon = None
    if not alternatives:
        key = f"gone_coupon_{share.pk}"
        if key in request.session:
            coupon = UserCoupon.objects.filter(pk=request.session[key], user=request.user).first()
        else:
            coupon = services.unlock_coupon(request.user, f"Someone beat you to the {share.title}")
            request.session[key] = coupon.pk if coupon else 0
    ctx = {"share": share, "alternatives": alternatives, "coupon": coupon}
    return render(request, "karma/share_gone.html", ctx)


# ---------------------------------------------------------------------------
# Requests
# ---------------------------------------------------------------------------


def _takeable_shares_matching(viewer: Viewer, food_name: str):
    """Open Shares the viewer could take whose food answers what they typed. Best match
    first, then the board's order. Reads names only: no FoodItem is created."""
    ranked = []
    qs = Share.objects.filter(status=Share.Status.OPEN).select_related("owner__profile", "food_item")
    for share in qs:
        rank = match_food_name(food_name, share.food_item.name)
        if rank is None:
            continue
        viewer.annotate(share, share.owner)
        if share.is_mine or share.is_ours or not viewer.can_see(share):
            continue
        ranked.append((rank, share.days_left is None, share.days_left or 0, -share.pk, share))
    return [entry[-1] for entry in sorted(ranked, key=lambda entry: entry[:-1])]


@login_required
@require_POST
def request_create(request):
    name = " ".join(request.POST.get("food_name", "").split())
    quantity, note = request.POST.get("quantity", "").strip(), request.POST.get("note", "").strip()
    if not name:
        messages.error(request, "Tell us what you need first.")
        return redirect(_next_url(request))
    if not request.POST.get("anyway"):
        # Already on the board? Show it first: they can take it, or ask anyway.
        matches = _takeable_shares_matching(Viewer(request.user), name)
        if matches:
            ctx = {
                "food_name": name, "quantity": quantity, "note": note, "matches": matches,
                # Nothing on the board is the food they named, only wider or narrower ones.
                "close_only": match_food_name(name, matches[0].food_item.name) != EXACT,
            }
            return render(request, "karma/ask_matches.html", ctx)
    req = services.create_request(request.user, name, quantity, note)
    messages.success(request, f"Asked your neighbours for {req.title}.")
    return redirect("request_detail", pk=req.pk)


@login_required
def request_detail(request, pk):
    req = get_object_or_404(Request.objects.select_related("requester__profile", "food_item"), pk=pk)
    viewer = Viewer(request.user)
    viewer.annotate(req, req.requester)
    my_offer = None if req.is_mine else req.offer_by(request.user)
    alternatives, coupon = [], None
    if req.is_mine and req.is_open:
        alternatives = [
            viewer.annotate(s, s.owner) for s in services.alternatives_for(req.food_item, request.user)
        ]
        if not req.offer_count and not alternatives:
            coupon = services.coupon_for_request(req)
    matched = req.matched_share
    ctx = {
        "req": req,
        "requester": req.requester.profile,
        "my_offer": my_offer,
        "pending_offers": req.pending_offers if req.is_mine else [],
        "matched": matched,
        "thread": Thread.objects.filter(share=matched).first() if matched else None,
        "alternatives": alternatives,
        "coupon": coupon,
        "pilot_rule": services.PILOT_FOOD_RULE if settings.PILOT_MODE else "",
        "pilot_confirm_label": services.PILOT_CONFIRM_LABEL,
        "next": request.GET.get("next") or reverse("inbox"),
    }
    return _render_modal_or_page(request, "karma/_request_detail.html", "karma/request_page.html", ctx)


@login_required
@require_POST
def request_action(request, pk, action):
    req = get_object_or_404(Request.objects.select_related("requester__profile", "food_item"), pk=pk)
    user = request.user
    try:
        if action == "offer":
            services.offer_on_request(req, user, confirmed_sealed=bool(request.POST.get("confirm_sealed")))
            messages.success(request, f"Told {req.requester.profile.display_name} you have {req.title}.")
        elif action == "withdraw":
            services.withdraw_offer(req, user)
            messages.info(request, "Offer withdrawn.")
        elif action in ("accept", "decline"):
            offer = get_object_or_404(RequestOffer, pk=request.POST.get("offer"), request=req)
            who = offer.offerer.profile.display_name
            if action == "accept":
                share = services.accept_offer(offer, user)
                messages.success(request, f"Confirmed. {who} has your {req.title}. Arrange pickup in Messages.")
                return redirect("thread", pk=share.thread.pk)
            services.decline_offer(offer, user)
            messages.info(request, f"Declined {who}'s offer.")
        elif action == "cancel":
            services.cancel_request(req, user)
            messages.info(request, f"Cancelled your request for {req.title}.")
        else:
            raise Http404
    except services.ShareError as exc:
        messages.error(request, str(exc))
    return redirect(_next_url(request, default="inbox"))


# ---------------------------------------------------------------------------
# Cupboard
# ---------------------------------------------------------------------------


@login_required
def cupboard(request):
    items = list(CupboardItem.objects.filter(owner=request.user).select_related("food_item"))
    active_share_ids = set(
        Share.objects.filter(
            owner=request.user, status__in=[Share.Status.OPEN, Share.Status.CLAIMED]
        ).values_list("cupboard_item_id", flat=True)
    )
    for item in items:
        item.on_board = item.pk in active_share_ids
    return render(request, "karma/cupboard.html", {"items": items})


@login_required
def cupboard_add(request):
    form = CupboardAddForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        item = form.save(owner=request.user)
        messages.success(request, f"{item.food_item.name} added to your Cupboard.")
        return redirect("cupboard")
    ctx = {"form": form, "next": reverse("cupboard")}
    return _render_modal_or_page(request, "karma/_cupboard_form.html", "karma/cupboard_form_page.html", ctx)


@login_required
@require_POST
def cupboard_remove(request, pk):
    item = get_object_or_404(CupboardItem, pk=pk, owner=request.user)
    name = item.food_item.name
    item.delete()
    messages.info(request, f"Removed {name} from your Cupboard.")
    return redirect("cupboard")


# ---------------------------------------------------------------------------
# Inbox, threads
# ---------------------------------------------------------------------------


@login_required
def inbox(request):
    user = request.user
    viewer = Viewer(user)
    incoming_claims = (
        Claim.objects.filter(share__owner=user, status=Claim.Status.PENDING, share__status=Share.Status.OPEN)
        .select_related("share__food_item", "claimant__profile")
        .order_by("created_at")
    )
    incoming_offers = (
        RequestOffer.objects.filter(
            request__requester=user, status=RequestOffer.Status.PENDING, request__status=Request.Status.OPEN
        )
        .select_related("request__food_item", "offerer__profile")
        .order_by("created_at")
    )
    threads = []
    for t in Thread.objects.filter(members__user=user).select_related("share__food_item").distinct():
        t.other = t.other_member(user)
        t.unread = t.unread_for(user)
        t.preview = t.last_message
        threads.append(t)
    threads.sort(key=lambda t: (not t.unread, -(t.last_message_at or t.created_at).timestamp()))

    my_requests = (
        Request.objects.filter(requester=user, status__in=[Request.Status.OPEN, Request.Status.MATCHED])
        .select_related("food_item")
    )
    to_hand_off = Share.objects.filter(owner=user, status=Share.Status.CLAIMED).select_related("food_item")
    outgoing = (
        Claim.objects.filter(claimant=user, status__in=[Claim.Status.PENDING, Claim.Status.ACCEPTED])
        .exclude(share__status__in=[Share.Status.COMPLETED, Share.Status.CANCELLED])
        .select_related("share__food_item", "share__owner__profile")
        .order_by("-created_at")
    )
    ctx = {
        "incoming_claims": incoming_claims,
        "incoming_offers": incoming_offers,
        "threads": threads,
        "neighbour_requests": _open_requests_for(viewer),
        "my_requests": my_requests,
        "to_hand_off": to_hand_off,
        "outgoing": outgoing,
    }
    return render(request, "karma/inbox.html", ctx)


@login_required
def inbox_badge(request):
    return render(request, "karma/_badge.html", {"inbox_count": inbox_count_for(request.user)})


def _thread_for(request, pk):
    thread = get_object_or_404(Thread.objects.select_related("share__food_item", "share__owner__profile"), pk=pk)
    if not thread.members.filter(user=request.user).exists():
        raise Http404
    return thread


@login_required
def thread(request, pk):
    thread = _thread_for(request, pk)
    services.mark_thread_read(thread, request.user)
    ctx = {
        "thread": thread,
        "share": thread.share,
        "other": thread.other_member(request.user),
        "msgs": thread.messages.select_related("sender__profile"),
        "quick_replies": QUICK_REPLIES,
    }
    return render(request, "karma/thread.html", ctx)


@login_required
def thread_messages(request, pk):
    thread = _thread_for(request, pk)
    services.mark_thread_read(thread, request.user)
    ctx = {"thread": thread, "msgs": thread.messages.select_related("sender__profile")}
    return render(request, "karma/_messages.html", ctx)


@login_required
@require_POST
def thread_post(request, pk):
    thread = _thread_for(request, pk)
    try:
        services.post_message(thread, request.user, request.POST.get("body", ""))
    except services.ShareError as exc:
        if getattr(request, "htmx", False):
            return HttpResponse(status=204)
        messages.error(request, str(exc))
    if getattr(request, "htmx", False):
        return thread_messages(request, pk)
    return redirect("thread", pk=pk)


# ---------------------------------------------------------------------------
# Me, Karma, Promotions
# ---------------------------------------------------------------------------


@login_required
def me(request):
    from . import impact

    profile = request.user.profile
    form = ProfileForm(request.POST or None, request.FILES or None, instance=profile)
    if request.method == "POST" and form.is_valid():
        form.save()
        messages.success(request, "Profile saved.")
        return redirect("me")
    mine = impact.for_user(request.user)
    stats = {
        "score": profile.karma_score,
        "given": mine.given,
        "taken": mine.taken,
        "friends": len(Friendship.friend_ids(request.user)),
    }
    ctx = {
        "form": form,
        "profile": profile,
        "stats": stats,
        "impact": mine,
        "hood": impact.for_neighbourhood(30),
        "top_givers": list(impact.top_givers(30)),
    }
    return render(request, "karma/me.html", ctx)


@login_required
def karma(request):
    events = KarmaEvent.objects.filter(user=request.user).select_related("share__food_item")[:100]
    ctx = {
        "score": KarmaEvent.score_for(request.user),
        "events": events,
        "how_to_earn": KarmaEvent.how_to_earn(),
        "taken_cost": -KarmaEvent.POINTS[KarmaEvent.Reason.SHARE_TAKEN],
    }
    return render(request, "karma/karma.html", ctx)


@login_required
def promotions(request):
    score = KarmaEvent.score_for(request.user)
    mine = list(UserCoupon.objects.filter(user=request.user).select_related("coupon"))
    for uc in mine:
        uc.state = services.coupon_state(uc)
        uc.problem = services.coupon_problem(uc)
    held_ids = {uc.coupon_id for uc in mine}
    available, locked = [], []
    for c in Coupon.objects.filter(is_active=True):
        if c.pk in held_ids:
            continue
        (available if c.min_karma <= score else locked).append(c)
    ctx = {"score": score, "mine": mine, "available": available, "locked": locked}
    return render(request, "karma/promotions.html", ctx)


@login_required
@require_POST
def promotion_claim(request, pk):
    coupon = get_object_or_404(Coupon, pk=pk, is_active=True)
    if coupon.min_karma > KarmaEvent.score_for(request.user):
        messages.error(request, f"You need {coupon.min_karma} Karma for that one.")
    else:
        _, created = UserCoupon.objects.get_or_create(
            user=request.user, coupon=coupon, defaults={"reason": "Unlocked with Karma"}
        )
        messages.success(request, f"{coupon.grocer} coupon saved." if created else "You already have that coupon.")
    return redirect("promotions")


TILL_ATTEMPTS = 5
TILL_WINDOW_SECONDS = 900


@login_required
def coupon_use(request, pk):
    """Use at the shop: shown at the till, where staff enter the till code. Once used it
    becomes the redeemed confirmation."""
    uc = get_object_or_404(UserCoupon.objects.select_related("coupon"), pk=pk, user=request.user)
    error, status = None, 200
    if request.method == "POST":
        if limits.over_limit("till", request.user.pk, TILL_ATTEMPTS):
            error = "Too many wrong codes. Please wait 15 minutes before trying again."
            status = 429
        else:
            try:
                services.redeem_coupon(uc, request.POST.get("till_code", ""))
                return redirect("coupon_use", pk=uc.pk)
            except services.WrongTillCode as exc:
                limits.count_attempt("till", request.user.pk, TILL_WINDOW_SECONDS)
                error = str(exc)
            except services.CouponError:
                pass  # the page itself says why, from the state below
        uc.refresh_from_db()
    ctx = {
        "uc": uc,
        "coupon": uc.coupon,
        "state": services.coupon_state(uc),
        "problem": services.coupon_problem(uc),
        "error": error,
    }
    return render(request, "karma/coupon_use.html", ctx, status=status)


def pilot_metrics(request):
    """The pilot read-out. Staff only; everyone else gets the ordinary 404."""
    from . import metrics

    if not (request.user.is_authenticated and request.user.is_staff):
        raise Http404
    items = metrics.posted_items()
    first = metrics.first_redemption()
    ctx = {
        "definitions": metrics.DEFINITIONS,
        "households": len(metrics.counted_households()),
        "match_rate": metrics.match_rate(items),
        "match_weeks": metrics.match_rate_by_week(items),
        "time_to_match": metrics.duration_label(metrics.median_time_to_match(items)),
        "cohorts": metrics.retention_by_cohort(),
        "giver_share": metrics.giver_share(),
        "first_redemption": first,
        "months": metrics.redemptions_by_month(),
        "generated_at": timezone.now(),
    }
    return render(request, "karma/pilot_metrics.html", ctx)


@login_required
def share_report(request, pk):
    share = get_object_or_404(Share.objects.select_related("owner__profile", "food_item"), pk=pk)
    form = ReportForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        try:
            services.file_report(request.user, share, form.cleaned_data["reason"], form.cleaned_data["details"])
            messages.success(request, "Thanks. We'll look into it and keep your name private.")
        except services.ShareError as exc:
            messages.error(request, str(exc))
        return redirect(_next_url(request))
    ctx = {"form": form, "share": share, "next": _next_url(request)}
    return _render_modal_or_page(request, "karma/_report_form.html", "karma/report_page.html", ctx)


# ---------------------------------------------------------------------------
# Local Sellers and Food Banks (seeded, read-only in the PoC)
# ---------------------------------------------------------------------------


def _with_distance(items, zip_code):
    out = []
    for item in items:
        item.distance = distance_miles(zip_code, item.zip_code)
        item.distance_label = distance_label(item.distance)
        out.append(item)
    out.sort(key=lambda i: (i.distance is None, i.distance or 0, i.name))
    return out


def _nearest_food_bank(zip_code):
    banks = _with_distance(list(FoodBank.objects.filter(is_active=True)), zip_code)
    return banks[0] if banks else None


@login_required
def sellers(request):
    zip_code = request.user.profile.zip_code
    q = request.GET.get("q", "").strip()
    qs = Seller.objects.filter(is_active=True)
    if q:
        qs = qs.filter(Q(name__icontains=q) | Q(blurb__icontains=q) | Q(category__icontains=q))
    items = _with_distance(list(qs), zip_code)
    return render(request, "karma/sellers.html", {"sellers": items, "q": q})


@login_required
def seller_detail(request, slug):
    seller = get_object_or_404(Seller, slug=slug, is_active=True)
    seller.distance_label = distance_label(distance_miles(request.user.profile.zip_code, seller.zip_code))
    products = seller.products.filter(is_available=True)
    return render(request, "karma/seller_detail.html", {"seller": seller, "products": products})


@login_required
def foodbanks(request):
    zip_code = request.user.profile.zip_code
    banks = _with_distance(list(FoodBank.objects.filter(is_active=True)), zip_code)
    today = timezone.localdate()
    donated_today = set(
        Donation.objects.filter(user=request.user, created_at__date=today).values_list("food_bank_id", flat=True)
    )
    for bank in banks:
        bank.donated_today = bank.pk in donated_today
    recent = Donation.objects.filter(user=request.user).select_related("food_bank")[:5]
    ctx = {"banks": banks, "recent": recent, "share_id": request.GET.get("share")}
    return render(request, "karma/foodbanks.html", ctx)


@login_required
@require_POST
def donate(request, slug):
    bank = get_object_or_404(FoodBank, slug=slug, is_active=True)
    share = None
    if request.POST.get("share"):
        share = Share.objects.filter(pk=request.POST["share"], owner=request.user).first()
    _, event = services.record_donation(request.user, bank, request.POST.get("note", ""), share=share)
    if event:
        messages.success(request, f"{event.delta:+d} Karma", extra_tags="karma")
        messages.success(request, f"Thank you for helping {bank.name}.")
    else:
        messages.info(request, f"Logged. Karma for {bank.name} was already earned today.")
    return redirect(_next_url(request, default="foodbanks"))


# ---------------------------------------------------------------------------
# Karma Network and Settings
# ---------------------------------------------------------------------------


@login_required
def network(request):
    from django.contrib.auth import get_user_model

    User = get_user_model()
    user = request.user
    friend_ids = Friendship.friend_ids(user)
    friends = list(User.objects.filter(pk__in=friend_ids).select_related("profile").order_by("first_name", "username"))
    incoming = FriendRequest.objects.filter(to_user=user, status=FriendRequest.Status.PENDING).select_related("from_user__profile")
    outgoing = FriendRequest.objects.filter(from_user=user, status=FriendRequest.Status.PENDING).select_related("to_user__profile")
    q = request.GET.get("q", "").strip()
    results = []
    if q:
        pending_ids = set(outgoing.values_list("to_user_id", flat=True))
        results = list(
            User.objects.filter(Q(username__icontains=q) | Q(first_name__icontains=q) | Q(email__iexact=q))
            .exclude(pk=user.pk)
            .exclude(pk__in=friend_ids)
            .exclude(pk__in=pending_ids)
            .select_related("profile")[:10]
        )
    invite = services.personal_invite_for(user)
    invite_url = request.build_absolute_uri(invite.signup_path)
    ctx = {
        "friends": friends,
        "incoming": incoming,
        "outgoing": outgoing,
        "q": q,
        "results": results,
        "invite_url": invite_url,
        "invite": invite,
        "invite_problem": services.invite_problem(invite),
        "invite_points": KarmaEvent.POINTS[KarmaEvent.Reason.INVITE_ACCEPTED],
    }
    return render(request, "karma/network.html", ctx)


@login_required
@require_POST
def network_action(request, action):
    from django.contrib.auth import get_user_model

    User = get_user_model()
    user = request.user
    try:
        if action == "add":
            other = get_object_or_404(User, pk=request.POST.get("user"))
            services.send_friend_request(user, other)
            if other.pk in Friendship.friend_ids(user):
                messages.success(request, f"You and {other.profile.display_name} are now friends.")
            else:
                messages.success(request, f"Friend request sent to {other.profile.display_name}.")
        elif action in ("accept", "decline"):
            req = get_object_or_404(FriendRequest, pk=request.POST.get("request"), to_user=user)
            who = req.from_user.profile.display_name
            if action == "accept":
                services.accept_friend_request(req, user)
                messages.success(request, f"You and {who} are now friends.")
            else:
                services.decline_friend_request(req, user)
                messages.info(request, f"Declined {who}'s request.")
        elif action == "remove":
            other = get_object_or_404(User, pk=request.POST.get("user"))
            services.unfriend(user, other)
            messages.info(request, f"Removed {other.profile.display_name} from your network.")
        else:
            raise Http404
    except services.ShareError as exc:
        messages.error(request, str(exc))
    return redirect("network")


@login_required
def settings_page(request):
    profile = request.user.profile
    form = SettingsForm(request.POST or None, instance=profile)
    if request.method == "POST" and form.is_valid():
        form.save()
        messages.success(request, "Settings saved.")
        return redirect("settings")
    ctx = {
        "form": form,
        "profile": profile,
        "household_members": list(profile.household.members_in_order),
        "household_link": request.build_absolute_uri(services.household_invite_for(request.user).signup_path),
        "household_places_left": services.household_places_left(profile.household),
        "household_cap": settings.HOUSEHOLD_MEMBER_CAP,
        "legal_docs": list(LEGAL_DOCS.items()),
        "terms_version": settings.TERMS_VERSION,
    }
    return render(request, "karma/settings.html", ctx)
