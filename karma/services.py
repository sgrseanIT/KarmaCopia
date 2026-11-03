"""State transitions for shares and claims. Views call these; tests cover them."""

from __future__ import annotations

from django.db import transaction
from django.utils import timezone

from .models import Claim, KarmaEvent, Share


class ShareError(Exception):
    """Raised for an action the current state does not allow."""


def claim_share(share: Share, user) -> Claim:
    if share.owner_id == user.pk:
        raise ShareError("You can't take your own item.")
    if not share.is_open:
        raise ShareError("That item is no longer available.")
    existing = share.claim_by(user)
    if existing:
        raise ShareError("You already asked for this item.")
    return Claim.objects.create(share=share, claimant=user)


def withdraw_claim(share: Share, user) -> None:
    claim = share.claim_by(user)
    if claim is None:
        raise ShareError("You haven't asked for this item.")
    if claim.status == Claim.Status.ACCEPTED:
        # Giving back an accepted item reopens the share.
        with transaction.atomic():
            claim.status = Claim.Status.WITHDRAWN
            claim.decided_at = timezone.now()
            claim.save(update_fields=["status", "decided_at"])
            share.status = Share.Status.OPEN
            share.save(update_fields=["status"])
        return
    claim.status = Claim.Status.WITHDRAWN
    claim.decided_at = timezone.now()
    claim.save(update_fields=["status", "decided_at"])


@transaction.atomic
def accept_claim(claim: Claim, by_user) -> None:
    share = claim.share
    if share.owner_id != by_user.pk:
        raise ShareError("Only the owner can accept.")
    if not share.is_open or claim.status != Claim.Status.PENDING:
        raise ShareError("That request can't be accepted any more.")
    now = timezone.now()
    claim.status = Claim.Status.ACCEPTED
    claim.decided_at = now
    claim.save(update_fields=["status", "decided_at"])
    share.claims.filter(status=Claim.Status.PENDING).exclude(pk=claim.pk).update(
        status=Claim.Status.DECLINED, decided_at=now
    )
    share.status = Share.Status.CLAIMED
    share.save(update_fields=["status"])


def decline_claim(claim: Claim, by_user) -> None:
    if claim.share.owner_id != by_user.pk:
        raise ShareError("Only the owner can decline.")
    if claim.status != Claim.Status.PENDING:
        raise ShareError("That request has already been decided.")
    claim.status = Claim.Status.DECLINED
    claim.decided_at = timezone.now()
    claim.save(update_fields=["status", "decided_at"])


@transaction.atomic
def complete_share(share: Share, by_user) -> list[KarmaEvent]:
    """Either party confirms the hand-off. Awards Karma and clears the cupboard item."""
    claim = share.accepted_claim
    if share.status != Share.Status.CLAIMED or claim is None:
        raise ShareError("This item hasn't been claimed yet.")
    if by_user.pk not in (share.owner_id, claim.claimant_id):
        raise ShareError("Only the giver or taker can complete this.")
    share.status = Share.Status.COMPLETED
    share.completed_at = timezone.now()
    share.save(update_fields=["status", "completed_at"])
    if share.cupboard_item_id:
        share.cupboard_item.delete()
    events = [
        KarmaEvent.award(share.owner, KarmaEvent.Reason.SHARE_GIVEN, share=share),
        KarmaEvent.award(claim.claimant, KarmaEvent.Reason.SHARE_TAKEN, share=share),
    ]
    return events


def cancel_share(share: Share, by_user) -> None:
    if share.owner_id != by_user.pk:
        raise ShareError("Only the owner can cancel.")
    if not share.is_active:
        raise ShareError("This share is already closed.")
    now = timezone.now()
    share.claims.filter(status__in=[Claim.Status.PENDING, Claim.Status.ACCEPTED]).update(
        status=Claim.Status.DECLINED, decided_at=now
    )
    share.status = Share.Status.CANCELLED
    share.save(update_fields=["status"])
