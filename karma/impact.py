"""Impact estimates shown on the Me page.

Every figure here is an estimate from a small set of constants, kept in one place so the
pilot can replace them with measured data. Nothing on the page claims precision.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import timedelta

from django.db.models import Count
from django.utils import timezone

from .models import Claim, Donation, Share

# Average weight of one shared item. Pilot data replaces this.
LB_PER_SHARE = 1.5
# Feeding America counts 1.2 lb of food as one meal.
MEALS_PER_LB = 1 / 1.2
# Greenhouse gas avoided per pound of food kept out of landfill, in pounds of CO2e.
# Rounded from ReFED's Insights Engine; treat as an order of magnitude.
CO2E_LB_PER_LB = 3.3
# A food-bank drop-off is usually more than one item.
LB_PER_DONATION = 5.0


@dataclass
class Impact:
    given: int
    taken: int
    requests_filled: int
    donations: int

    @property
    def rescues(self) -> int:
        return self.given + self.taken

    @property
    def pounds(self) -> float:
        return self.rescues * LB_PER_SHARE + self.donations * LB_PER_DONATION

    @property
    def meals(self) -> int:
        return round(self.pounds * MEALS_PER_LB)

    @property
    def co2e_lb(self) -> int:
        return round(self.pounds * CO2E_LB_PER_LB)

    @property
    def pounds_label(self) -> str:
        return f"{self.pounds:.0f}" if self.pounds >= 10 else f"{self.pounds:.1f}"


def for_user(user) -> Impact:
    completed = Share.objects.filter(status=Share.Status.COMPLETED)
    given = completed.filter(owner=user).count()
    requests_filled = completed.filter(owner=user, request__isnull=False).count()
    taken = Claim.objects.filter(
        claimant=user, status=Claim.Status.ACCEPTED, share__status=Share.Status.COMPLETED
    ).count()
    donations = Donation.objects.filter(user=user).count()
    return Impact(given=given, taken=taken, requests_filled=requests_filled, donations=donations)


def for_neighbourhood(days: int = 30) -> Impact:
    """Everyone, last N days. One rescue per completed share (not counted twice)."""
    since = timezone.now() - timedelta(days=days)
    completed = Share.objects.filter(status=Share.Status.COMPLETED, completed_at__gte=since)
    given = completed.count()
    requests_filled = completed.filter(request__isnull=False).count()
    donations = Donation.objects.filter(created_at__gte=since).count()
    return Impact(given=given, taken=0, requests_filled=requests_filled, donations=donations)


def top_givers(days: int = 30, limit: int = 3):
    since = timezone.now() - timedelta(days=days)
    return (
        Share.objects.filter(status=Share.Status.COMPLETED, completed_at__gte=since)
        .values("owner__username", "owner__first_name")
        .annotate(n=Count("id"))
        .order_by("-n")[:limit]
    )
