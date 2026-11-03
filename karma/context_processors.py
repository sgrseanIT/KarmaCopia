from django.urls import reverse

from .models import Claim, KarmaEvent, Share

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


def _items(entries, active):
    return [
        {"name": name, "url": reverse(name), "label": label, "icon": icon, "active": name == active}
        for name, label, icon in entries
    ]


def nav(request):
    if not request.user.is_authenticated:
        return {}
    match = request.resolver_match
    active = match.url_name if match else ""
    user = request.user
    inbox_count = Claim.objects.filter(
        share__owner=user, share__status=Share.Status.OPEN, status=Claim.Status.PENDING
    ).count()
    return {
        "primary_nav": _items(PRIMARY_NAV, active),
        "secondary_nav": _items(SECONDARY_NAV, active),
        "karma_score": KarmaEvent.score_for(user),
        "inbox_count": inbox_count,
    }
