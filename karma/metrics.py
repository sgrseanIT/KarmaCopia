"""The pilot's numbers, computed from the data. Plain functions; the staff page shows them.

Everything counts Households, not logins. Staff accounts and the demo neighbours are left
out. The data is small (tens of homes), so this reads rows and counts in Python: clarity
over speed.
"""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from statistics import median

from django.contrib.auth import get_user_model
from django.db.models import Q
from django.utils import timezone

from .models import Claim, Household, Message, Profile, Request, RequestOffer, Share, UserCoupon

DEMO_USERNAMES = ["sean", "diana", "james", "jessica", "tom"]
DEMO_EMAIL_DOMAIN = "@example.com"

DEFINITIONS = {
    "match_rate": "Of everything posted (Shares put on the board and Requests asked), the share that ended "
    "in a completed hand-off. A Share made by accepting an offer is counted once, as its Request.",
    "time_to_match": "The median time from a Share or Request being posted to the owner accepting "
    "someone for it.",
    "retention": "A Household is retained if any member did something (posted, asked, claimed, offered or "
    "sent a message) between day 30 and day 60 after the Household joined. Cohorts are grouped by "
    "the week they joined.",
    "giver_share": "Of the Households active in the last 30 days, the share with at least one completed "
    "Share as the giver in that time.",
    "first_redemption": "The first time a partner's offer was marked used at the shop.",
    "redemptions": "Offers marked used in the month, divided by the number of Households that had joined "
    "by the end of it.",
}


def excluded_user_ids() -> set[int]:
    """Staff, and the demo neighbours where they exist."""
    User = get_user_model()
    return set(
        User.objects.filter(
            Q(is_staff=True)
            | Q(is_superuser=True)
            | Q(username__in=DEMO_USERNAMES, email__iendswith=DEMO_EMAIL_DOMAIN)
        ).values_list("pk", flat=True)
    )


def household_of_member(excluded: set[int] | None = None) -> dict[int, int]:
    """user id -> Household id, for everyone who counts."""
    excluded = excluded_user_ids() if excluded is None else excluded
    return {
        user_id: household_id
        for user_id, household_id in Profile.objects.values_list("user_id", "household_id")
        if user_id not in excluded
    }


def week_start(when: datetime | date) -> date:
    """The Monday of the week, in local time."""
    day = timezone.localtime(when).date() if isinstance(when, datetime) else when
    return day - timedelta(days=day.weekday())


def month_start(when: datetime) -> date:
    return timezone.localtime(when).date().replace(day=1)


# ---------------------------------------------------------------------------
# Match rate and time to match
# ---------------------------------------------------------------------------


@dataclass
class Posted:
    posted_at: datetime
    matched_at: datetime | None
    completed: bool


@dataclass
class Rate:
    count: int
    total: int

    @property
    def rate(self) -> float | None:
        return self.count / self.total if self.total else None

    @property
    def percent(self) -> str:
        return "-" if self.rate is None else f"{self.rate:.0%}"


def posted_items() -> list[Posted]:
    """Every Share put on the board and every Request asked, with when it was matched."""
    members = household_of_member()
    accepted_claims = dict(
        Claim.objects.filter(status=Claim.Status.ACCEPTED).values_list("share_id", "decided_at")
    )
    accepted_offers = dict(
        RequestOffer.objects.filter(status=RequestOffer.Status.ACCEPTED).values_list("request_id", "decided_at")
    )
    items = []
    shares = Share.objects.filter(request__isnull=True).values_list("pk", "owner_id", "created_at", "status")
    for pk, owner_id, created_at, status in shares:
        if owner_id in members:
            items.append(Posted(created_at, accepted_claims.get(pk), status == Share.Status.COMPLETED))
    requests = Request.objects.values_list("pk", "requester_id", "created_at", "status")
    for pk, requester_id, created_at, status in requests:
        if requester_id in members:
            items.append(Posted(created_at, accepted_offers.get(pk), status == Request.Status.FULFILLED))
    return items


def match_rate(items: list[Posted] | None = None) -> Rate:
    items = posted_items() if items is None else items
    return Rate(sum(1 for item in items if item.completed), len(items))


def match_rate_by_week(items: list[Posted] | None = None) -> list[tuple[date, Rate]]:
    """By the week the item was posted, oldest first."""
    items = posted_items() if items is None else items
    weeks: dict[date, list[Posted]] = defaultdict(list)
    for item in items:
        weeks[week_start(item.posted_at)].append(item)
    return [(week, match_rate(weeks[week])) for week in sorted(weeks)]


def median_time_to_match(items: list[Posted] | None = None) -> timedelta | None:
    items = posted_items() if items is None else items
    waits = [(item.matched_at - item.posted_at).total_seconds() for item in items if item.matched_at]
    return timedelta(seconds=median(waits)) if waits else None


def duration_label(delta: timedelta | None) -> str:
    if delta is None:
        return "-"
    hours = delta.total_seconds() / 3600
    if hours < 1:
        return f"{max(round(hours * 60), 1)} min"
    if hours < 48:
        return f"{hours:.1f} hours"
    return f"{hours / 24:.1f} days"


# ---------------------------------------------------------------------------
# Activity, retention and giver share
# ---------------------------------------------------------------------------


def activity_by_household() -> dict[int, list[datetime]]:
    """When each Household's members did something in the app."""
    members = household_of_member()
    sources = [
        Share.objects.values_list("owner_id", "created_at"),
        Request.objects.values_list("requester_id", "created_at"),
        Claim.objects.values_list("claimant_id", "created_at"),
        RequestOffer.objects.values_list("offerer_id", "created_at"),
        Message.objects.values_list("sender_id", "sent_at"),
    ]
    activity: dict[int, list[datetime]] = defaultdict(list)
    for source in sources:
        for user_id, when in source:
            if user_id in members:
                activity[members[user_id]].append(when)
    return activity


def counted_households() -> list[Household]:
    """Households with at least one member who counts."""
    return list(Household.objects.filter(pk__in=set(household_of_member().values())))


@dataclass
class Cohort:
    week: date
    households: int
    eligible: int  # old enough to have reached day 30
    retained: int

    @property
    def percent(self) -> str:
        return "too early" if not self.eligible else f"{self.retained / self.eligible:.0%}"


def retention_by_cohort(now: datetime | None = None) -> list[Cohort]:
    now = now or timezone.now()
    activity = activity_by_household()
    cohorts: dict[date, Cohort] = {}
    for household in counted_households():
        week = week_start(household.created_at)
        cohort = cohorts.setdefault(week, Cohort(week, 0, 0, 0))
        cohort.households += 1
        day30 = household.created_at + timedelta(days=30)
        if now < day30:
            continue
        cohort.eligible += 1
        day60 = household.created_at + timedelta(days=60)
        if any(day30 <= when < day60 for when in activity.get(household.pk, [])):
            cohort.retained += 1
    return [cohorts[week] for week in sorted(cohorts)]


def giver_share(days: int = 30, now: datetime | None = None) -> Rate:
    now = now or timezone.now()
    since = now - timedelta(days=days)
    members = household_of_member()
    givers = {
        members[owner_id]
        for owner_id in Share.objects.filter(
            status=Share.Status.COMPLETED, completed_at__gte=since, completed_at__lte=now
        ).values_list("owner_id", flat=True)
        if owner_id in members
    }
    active = {
        household_id
        for household_id, times in activity_by_household().items()
        if any(since <= when <= now for when in times)
    }
    active |= givers  # completing a hand-off is activity too
    return Rate(len(givers), len(active))


# ---------------------------------------------------------------------------
# Redemptions
# ---------------------------------------------------------------------------


def redemptions():
    members = household_of_member()
    return [
        uc
        for uc in UserCoupon.objects.filter(redeemed_at__isnull=False).select_related("coupon").order_by("redeemed_at")
        if uc.user_id in members
    ]


def first_redemption() -> UserCoupon | None:
    return next(iter(redemptions()), None)


@dataclass
class Month:
    month: date
    redemptions: int
    redeeming_households: int
    households: int

    @property
    def per_household(self) -> str:
        return "-" if not self.households else f"{self.redemptions / self.households:.2f}"


def redemptions_by_month() -> list[Month]:
    members = household_of_member()
    by_month: dict[date, list[int]] = defaultdict(list)
    for uc in redemptions():
        by_month[month_start(uc.redeemed_at)].append(members[uc.user_id])
    joined = [timezone.localtime(h.created_at).date() for h in counted_households()]
    months = []
    for month in sorted(by_month):
        next_month = (month.replace(day=28) + timedelta(days=4)).replace(day=1)
        households = sum(1 for day in joined if day < next_month)
        months.append(Month(month, len(by_month[month]), len(set(by_month[month])), households))
    return months
