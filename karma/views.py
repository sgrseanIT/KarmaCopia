from django.contrib import messages
from django.contrib.auth import login
from django.contrib.auth.decorators import login_required
from django.http import Http404
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.views.decorators.http import require_POST

from . import services
from .forms import CupboardAddForm, ProfileForm, SetupForm, ShareForm, SignupForm
from .geo import distance_label, distance_miles
from .models import Claim, CupboardItem, FoodItem, Friendship, KarmaEvent, Share

PAGE_TITLES = {
    "sellers": "Local Sellers",
    "foodbanks": "Food Banks",
    "promotions": "Promotions",
    "network": "Karma Network",
    "settings": "Settings",
}

BOARD_FILTERS = [
    ("all", "All"),
    ("expiring", "Expiring soon"),
    ("nearby", "Nearby"),
    ("friends", "Friends"),
    ("mine", "Mine"),
]


def _render_modal_or_page(request, partial, page, ctx):
    """HTMX requests get the modal body; direct visits get it wrapped in the base layout."""
    if getattr(request, "htmx", False):
        return render(request, partial, ctx)
    ctx["partial"] = partial
    return render(request, page, ctx)


def _next_url(request, default="board"):
    nxt = request.POST.get("next") or request.GET.get("next")
    return nxt if nxt and nxt.startswith("/") else reverse(default)


# ---------------------------------------------------------------------------
# Entry, auth, setup
# ---------------------------------------------------------------------------


def splash(request):
    if request.user.is_authenticated:
        return redirect("board")
    return render(request, "karma/splash.html")


def signup(request):
    if request.user.is_authenticated:
        return redirect("board")
    form = SignupForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        user = form.save()
        login(request, user)
        return redirect("setup")
    return render(request, "karma/signup.html", {"form": form})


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
        messages.success(request, "Your Cupboard is ready.")
        return redirect("board")
    return render(request, "karma/setup.html", {"form": form})


# ---------------------------------------------------------------------------
# Karma Board
# ---------------------------------------------------------------------------


def _annotate_for_viewer(share, viewer, viewer_profile, friend_ids):
    owner_profile = share.owner.profile
    share.distance = distance_miles(viewer_profile.zip_code, owner_profile.zip_code)
    share.distance_label = distance_label(share.distance)
    share.is_mine = share.owner_id == viewer.pk
    share.is_friend = share.owner_id in friend_ids
    return share


def _visible_to(share, viewer, viewer_profile, friend_ids):
    if share.is_mine or share.is_friend:
        return True
    if share.visibility == Share.Visibility.FRIENDS:
        return False
    return share.distance is not None and share.distance <= viewer_profile.share_radius_mi


@login_required
def board(request):
    viewer = request.user
    profile = viewer.profile
    if not profile.setup_done:
        return redirect("setup")
    friend_ids = Friendship.friend_ids(viewer)
    active = request.GET.get("f", "all")
    if active not in dict(BOARD_FILTERS):
        active = "all"

    shares = []
    qs = Share.objects.filter(status=Share.Status.OPEN).select_related("owner__profile", "food_item")
    for share in qs:
        _annotate_for_viewer(share, viewer, profile, friend_ids)
        if not _visible_to(share, viewer, profile, friend_ids):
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
        "has_friends": bool(friend_ids),
    }
    return render(request, "karma/board.html", ctx)


@login_required
def share_detail(request, pk):
    share = get_object_or_404(
        Share.objects.select_related("owner__profile", "food_item", "cupboard_item"), pk=pk
    )
    viewer = request.user
    profile = viewer.profile
    _annotate_for_viewer(share, viewer, profile, Friendship.friend_ids(viewer))
    my_claim = None if share.is_mine else share.claim_by(viewer)
    accepted = share.accepted_claim
    ctx = {
        "share": share,
        "owner": share.owner.profile,
        "my_claim": my_claim,
        "accepted": accepted,
        "pending_claims": share.pending_claims if share.is_mine else [],
        "show_exact_pickup": share.is_mine
        or (my_claim is not None and my_claim.status == Claim.Status.ACCEPTED),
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
                messages.success(request, f"Confirmed. {who} can pick up the {share.title}.")
            else:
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
# Inbox, Me, Karma
# ---------------------------------------------------------------------------


@login_required
def inbox(request):
    user = request.user
    incoming = (
        Claim.objects.filter(share__owner=user, status=Claim.Status.PENDING, share__status=Share.Status.OPEN)
        .select_related("share__food_item", "claimant__profile")
        .order_by("created_at")
    )
    to_hand_off = (
        Share.objects.filter(owner=user, status=Share.Status.CLAIMED)
        .select_related("food_item")
        .order_by("-created_at")
    )
    outgoing = (
        Claim.objects.filter(claimant=user, status__in=[Claim.Status.PENDING, Claim.Status.ACCEPTED])
        .select_related("share__food_item", "share__owner__profile")
        .order_by("-created_at")
    )
    ctx = {"incoming": incoming, "to_hand_off": to_hand_off, "outgoing": outgoing}
    return render(request, "karma/inbox.html", ctx)


@login_required
def me(request):
    profile = request.user.profile
    form = ProfileForm(request.POST or None, request.FILES or None, instance=profile)
    if request.method == "POST" and form.is_valid():
        form.save()
        messages.success(request, "Profile saved.")
        return redirect("me")
    stats = {
        "score": profile.karma_score,
        "given": profile.completed_share_count,
        "taken": Claim.objects.filter(
            claimant=request.user, status=Claim.Status.ACCEPTED, share__status=Share.Status.COMPLETED
        ).count(),
        "friends": len(Friendship.friend_ids(request.user)),
    }
    return render(request, "karma/me.html", {"form": form, "profile": profile, "stats": stats})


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
def placeholder(request, page):
    return render(request, "karma/placeholder.html", {"page_title": PAGE_TITLES[page]})
