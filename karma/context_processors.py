from django.conf import settings
from django.urls import reverse

from .models import Claim, FoodBank, FriendRequest, KarmaEvent, Request, RequestOffer, Seller, Share
from .services import unread_thread_count

PRIMARY_NAV = [
    ("board", "Karma Board", "home"),
    ("cupboard", "Cupboard", "box"),
    ("inbox", "Inbox", "inbox"),
    ("me", "Me", "person"),
]

SECONDARY_NAV = [
    ("sellers", "Local Sellers", "store"),
    ("foodbanks", "Food Banks", "bank"),
    ("promotions", "Promotions", "tag"),
    ("network", "Karma Network", "people"),
    ("settings", "Settings", "gear"),
]

# Pages that belong to a primary tab but have their own URL name.
TAB_ALIASES = {
    "thread": "inbox",
    "request_detail": "inbox",
    "share_gone": "board",
    "karma": "me",
    "coupon_use": "promotions",
    "seller_detail": "sellers",
    "share_report": "board",
}


def _items(entries, active):
    return [
        {"name": name, "url": reverse(name), "label": label, "icon": icon, "active": name == active}
        for name, label, icon in entries
    ]


def _secondary_entries():
    """In pilot mode the drawer leaves out sections that have nothing real in them yet."""
    if not settings.PILOT_MODE:
        return SECONDARY_NAV
    empty = set()
    if not Seller.objects.filter(is_active=True).exists():
        empty.add("sellers")
    if not FoodBank.objects.filter(is_active=True).exists():
        empty.add("foodbanks")
    return [entry for entry in SECONDARY_NAV if entry[0] not in empty]


def inbox_count_for(user) -> int:
    """Things waiting on the user: claims on their shares, offers on their requests, unread threads."""
    claims = Claim.objects.filter(
        share__owner=user, share__status=Share.Status.OPEN, status=Claim.Status.PENDING
    ).count()
    offers = RequestOffer.objects.filter(
        request__requester=user, request__status=Request.Status.OPEN, status=RequestOffer.Status.PENDING
    ).count()
    friends = FriendRequest.objects.filter(to_user=user, status=FriendRequest.Status.PENDING).count()
    return claims + offers + friends + unread_thread_count(user)


def nav(request):
    if not request.user.is_authenticated:
        return {}
    match = request.resolver_match
    active = match.url_name if match else ""
    active = TAB_ALIASES.get(active, active)
    user = request.user
    return {
        "primary_nav": _items(PRIMARY_NAV, active),
        "secondary_nav": _items(_secondary_entries(), active),
        "karma_score": KarmaEvent.score_for(user),
        "inbox_count": inbox_count_for(user),
    }
