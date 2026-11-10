"""State transitions for shares, claims, requests, offers, threads and coupons.
Views call these; tests cover them."""

from __future__ import annotations

from django.conf import settings
from django.db import transaction
from django.db.models import Q
from django.utils import timezone

from . import notify
from .models import (
    Claim,
    Coupon,
    CupboardItem,
    Donation,
    FoodBank,
    FoodItem,
    FriendRequest,
    Friendship,
    Household,
    Invite,
    KarmaEvent,
    Message,
    Profile,
    Report,
    Request,
    RequestOffer,
    Share,
    Thread,
    ThreadMember,
    UserCoupon,
)


class ShareError(Exception):
    """Raised for an action the current state does not allow."""


# ---------------------------------------------------------------------------
# Households
# ---------------------------------------------------------------------------


def household_user_ids(user) -> set[int]:
    """Everyone in the user's Household, the user included."""
    return set(
        Profile.objects.filter(household_id=user.profile.household_id).values_list("user_id", flat=True)
    )


def same_household(user, other_user_id: int) -> bool:
    """True when the other person is a different member of the user's Household."""
    return other_user_id != user.pk and other_user_id in household_user_ids(user)


# ---------------------------------------------------------------------------
# The pilot food rule
# ---------------------------------------------------------------------------

PILOT_FOOD_RULE = (
    "During the pilot, share only sealed packaged goods and whole, uncut produce. No home-cooked food."
)
PILOT_CONFIRM_LABEL = "This is sealed in its original packaging, or it is whole, uncut produce."


def check_pilot_food_rule(food_item: FoodItem | None, *, homemade=False, opened=False, confirmed=False) -> None:
    """In pilot mode, refuse food that breaks the rule. Outside pilot mode this does nothing."""
    if not settings.PILOT_MODE:
        return
    if homemade or opened:
        raise ShareError(
            "Homemade or opened food can't be shared during the pilot: "
            "only sealed packaged goods and whole, uncut produce."
        )
    if food_item is not None and food_item.category == FoodItem.Category.PREPARED:
        raise ShareError(
            f"{food_item.name} counts as prepared food, which can't be shared during the pilot: "
            "only sealed packaged goods and whole, uncut produce."
        )
    if not confirmed:
        raise ShareError("Please confirm the food is sealed or whole before sharing it.")


# ---------------------------------------------------------------------------
# Shares and claims
# ---------------------------------------------------------------------------


def claim_share(share: Share, user) -> Claim:
    if share.owner_id == user.pk:
        raise ShareError("You can't take your own item.")
    if same_household(user, share.owner_id):
        raise ShareError("That's from your own household. Sharing inside one home doesn't count.")
    if not share.is_open:
        raise ShareError("That item is no longer available.")
    existing = share.claim_by(user)
    if existing:
        raise ShareError("You already asked for this item.")
    claim = Claim.objects.create(share=share, claimant=user)
    notify.claim_made(claim)
    return claim


def withdraw_claim(share: Share, user) -> None:
    claim = share.claim_by(user)
    if claim is None:
        raise ShareError("You haven't asked for this item.")
    now = timezone.now()
    with transaction.atomic():
        was_accepted = claim.status == Claim.Status.ACCEPTED
        claim.status = Claim.Status.WITHDRAWN
        claim.decided_at = now
        claim.save(update_fields=["status", "decided_at"])
        if was_accepted:
            # Giving back an accepted item reopens the share.
            share.status = Share.Status.OPEN
            share.save(update_fields=["status"])


def open_thread(share: Share, *users) -> Thread:
    thread, _ = Thread.objects.get_or_create(share=share)
    for user in users:
        ThreadMember.objects.get_or_create(thread=thread, user=user)
    return thread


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
    open_thread(share, share.owner, claim.claimant)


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
    giver_reason = KarmaEvent.Reason.SHARE_GIVEN
    if share.request_id:
        giver_reason = KarmaEvent.Reason.REQUEST_FULFILLED
        Request.objects.filter(pk=share.request_id).update(status=Request.Status.FULFILLED)
    return [
        KarmaEvent.award(share.owner, giver_reason, share=share),
        KarmaEvent.award(claim.claimant, KarmaEvent.Reason.SHARE_TAKEN, share=share),
    ]


def cancel_share(share: Share, by_user) -> None:
    if share.owner_id != by_user.pk:
        raise ShareError("Only the owner can cancel.")
    if not share.is_active:
        raise ShareError("This share is already closed.")
    now = timezone.now()
    with transaction.atomic():
        share.claims.filter(status__in=[Claim.Status.PENDING, Claim.Status.ACCEPTED]).update(
            status=Claim.Status.DECLINED, decided_at=now
        )
        share.status = Share.Status.CANCELLED
        share.save(update_fields=["status"])
        if share.request_id:
            # The requester is back to waiting for someone else.
            Request.objects.filter(pk=share.request_id, status=Request.Status.MATCHED).update(
                status=Request.Status.OPEN
            )


# ---------------------------------------------------------------------------
# Requests and offers
# ---------------------------------------------------------------------------


def create_request(user, food_name: str, quantity: str = "", note: str = "", visibility=None) -> Request:
    food = FoodItem.get_or_create_by_name(food_name)
    return Request.objects.create(
        requester=user,
        food_item=food,
        quantity=quantity.strip(),
        note=note.strip(),
        visibility=visibility or Share.Visibility.NEIGHBOURHOOD,
    )


def offer_on_request(request: Request, user, confirmed_sealed: bool = False) -> RequestOffer:
    """Offer to fill a Request. An accepted offer becomes a Share, so in pilot mode the
    offerer confirms the food rule here, as they would in the share form."""
    if request.requester_id == user.pk:
        raise ShareError("That's your own request.")
    if same_household(user, request.requester_id):
        raise ShareError("That request is from your own household. Sharing inside one home doesn't count.")
    if not request.is_open:
        raise ShareError("This request is no longer open.")
    if request.offer_by(user):
        raise ShareError("You already offered.")
    check_pilot_food_rule(request.food_item, confirmed=confirmed_sealed)
    offer = RequestOffer.objects.create(request=request, offerer=user)
    # "Add as you go": offering implies you have it, so it joins your Cupboard.
    if user.profile.add_as_you_go:
        CupboardItem.objects.get_or_create(owner=user, food_item=request.food_item)
    notify.offer_made(offer)
    return offer


def withdraw_offer(request: Request, user) -> None:
    offer = request.offer_by(user)
    if offer is None or offer.status != RequestOffer.Status.PENDING:
        raise ShareError("There's no pending offer to withdraw.")
    offer.status = RequestOffer.Status.WITHDRAWN
    offer.decided_at = timezone.now()
    offer.save(update_fields=["status", "decided_at"])


@transaction.atomic
def accept_offer(offer: RequestOffer, by_user) -> Share:
    """Turn an accepted offer into a confirmed share so the usual hand-off applies."""
    request = offer.request
    if request.requester_id != by_user.pk:
        raise ShareError("Only the requester can accept an offer.")
    if not request.is_open or offer.status != RequestOffer.Status.PENDING:
        raise ShareError("That offer can't be accepted any more.")
    now = timezone.now()
    offer.status = RequestOffer.Status.ACCEPTED
    offer.decided_at = now
    offer.save(update_fields=["status", "decided_at"])
    request.offers.filter(status=RequestOffer.Status.PENDING).exclude(pk=offer.pk).update(
        status=RequestOffer.Status.DECLINED, decided_at=now
    )
    cupboard_item = CupboardItem.objects.filter(owner=offer.offerer, food_item=request.food_item).first()
    share = Share.objects.create(
        owner=offer.offerer,
        cupboard_item=cupboard_item,
        request=request,
        food_item=request.food_item,
        quantity=request.quantity,
        expires_on=cupboard_item.expires_on if cupboard_item else None,
        visibility=request.visibility,
        status=Share.Status.CLAIMED,
    )
    Claim.objects.create(share=share, claimant=request.requester, status=Claim.Status.ACCEPTED, decided_at=now)
    request.status = Request.Status.MATCHED
    request.save(update_fields=["status"])
    open_thread(share, offer.offerer, request.requester)
    return share


def decline_offer(offer: RequestOffer, by_user) -> None:
    if offer.request.requester_id != by_user.pk:
        raise ShareError("Only the requester can decline.")
    if offer.status != RequestOffer.Status.PENDING:
        raise ShareError("That offer has already been decided.")
    offer.status = RequestOffer.Status.DECLINED
    offer.decided_at = timezone.now()
    offer.save(update_fields=["status", "decided_at"])


def cancel_request(request: Request, by_user) -> None:
    if request.requester_id != by_user.pk:
        raise ShareError("Only the requester can cancel.")
    if request.status not in (Request.Status.OPEN, Request.Status.MATCHED):
        raise ShareError("This request is already closed.")
    now = timezone.now()
    with transaction.atomic():
        request.offers.filter(status=RequestOffer.Status.PENDING).update(
            status=RequestOffer.Status.DECLINED, decided_at=now
        )
        for share in request.shares.filter(status=Share.Status.CLAIMED):
            share.claims.filter(status=Claim.Status.ACCEPTED).update(status=Claim.Status.WITHDRAWN, decided_at=now)
            share.status = Share.Status.CANCELLED
            share.save(update_fields=["status"])
        request.status = Request.Status.CANCELLED
        request.save(update_fields=["status"])


# ---------------------------------------------------------------------------
# Messages
# ---------------------------------------------------------------------------


def post_message(thread: Thread, sender, body: str) -> Message:
    body = " ".join(body.split())
    if not body:
        raise ShareError("Say something first.")
    if not thread.members.filter(user=sender).exists():
        raise ShareError("You're not part of this conversation.")
    message = Message.objects.create(thread=thread, sender=sender, body=body[:500])
    thread.last_message_at = message.sent_at
    thread.save(update_fields=["last_message_at"])
    mark_thread_read(thread, sender)
    notify.message_posted(message)
    return message


def mark_thread_read(thread: Thread, user) -> None:
    # Reading the thread also re-arms the "you have a message" email for the next burst.
    ThreadMember.objects.filter(thread=thread, user=user).update(last_read_at=timezone.now(), notified_at=None)


def unread_thread_count(user) -> int:
    return sum(1 for t in Thread.objects.filter(members__user=user) if t.unread_for(user))


# ---------------------------------------------------------------------------
# Fallbacks: alternatives first, then a coupon as a Karma perk
# ---------------------------------------------------------------------------


def alternatives_for(food_item: FoodItem, viewer, exclude_share: Share | None = None):
    """Other open shares of the same food the viewer could take."""
    qs = (
        Share.objects.filter(status=Share.Status.OPEN, food_item=food_item)
        .exclude(owner_id__in=household_user_ids(viewer))
        .select_related("owner__profile", "food_item")
    )
    if exclude_share:
        qs = qs.exclude(pk=exclude_share.pk)
    friend_ids = Friendship.friend_ids(viewer)
    return [s for s in qs if s.visibility == Share.Visibility.NEIGHBOURHOOD or s.owner_id in friend_ids]


def unlock_coupon(user, reason: str) -> UserCoupon | None:
    """Give the user the best coupon their Karma unlocks that they do not already hold."""
    score = KarmaEvent.score_for(user)
    today = timezone.localdate()
    held = set(UserCoupon.objects.filter(user=user).values_list("coupon_id", flat=True))
    candidates = Coupon.objects.filter(is_active=True, min_karma__lte=score).filter(
        Q(expires_on__isnull=True) | Q(expires_on__gte=today)
    )
    for coupon in candidates:
        if coupon.pk not in held:
            return UserCoupon.objects.create(user=user, coupon=coupon, reason=reason)
    return None


def coupon_for_request(request: Request) -> UserCoupon | None:
    """Once per request: if nobody has offered, unlock a coupon for the requester."""
    if request.coupon_checked:
        return request.coupon
    if request.offer_count or not request.is_open:
        return None
    request.coupon = unlock_coupon(request.requester, f"No one nearby had {request.title}")
    request.coupon_checked = True
    request.save(update_fields=["coupon", "coupon_checked"])
    return request.coupon


# ---------------------------------------------------------------------------
# Redemption: the one place a held Coupon is marked used
# ---------------------------------------------------------------------------


class CouponError(ShareError):
    """Raised when a held Coupon cannot be redeemed."""


class WrongTillCode(CouponError):
    """The till code did not match. The only refusal worth retrying."""


def _day(when) -> str:
    return f"{when.day} {when:%B %Y}"


def household_redemption(user_coupon: UserCoupon) -> UserCoupon | None:
    """Another member of the holder's Household who has already redeemed the same Coupon."""
    if not user_coupon.coupon.one_per_household:
        return None
    others = household_user_ids(user_coupon.user) - {user_coupon.user_id}
    return (
        UserCoupon.objects.filter(coupon_id=user_coupon.coupon_id, user_id__in=others, redeemed_at__isnull=False)
        .select_related("user__profile")
        .order_by("redeemed_at")
        .first()
    )


def coupon_state(user_coupon: UserCoupon) -> str:
    """used, withdrawn, expired, household_used or usable: what Promotions and the shop
    screen show."""
    coupon = user_coupon.coupon
    if user_coupon.redeemed_at:
        return "used"
    if not coupon.is_active:
        return "withdrawn"
    if coupon.is_expired:
        return "expired"
    if household_redemption(user_coupon):
        return "household_used"
    return "usable"


def coupon_problem(user_coupon: UserCoupon) -> str | None:
    """Why this held Coupon cannot be used at all, in a sentence, or None when it can."""
    state = coupon_state(user_coupon)
    if state == "used":
        return f"This offer was already used on {_day(timezone.localtime(user_coupon.redeemed_at))}."
    if state == "withdrawn":
        return "This offer has been withdrawn and can no longer be used."
    if state == "expired":
        return f"This offer expired on {_day(user_coupon.coupon.expires_on)}."
    if state == "household_used":
        first = household_redemption(user_coupon)
        return (
            f"{first.user.profile.display_name} in your household already used this offer on "
            f"{_day(timezone.localtime(first.redeemed_at))}. It can be used once per household."
        )
    return None


@transaction.atomic
def redeem_coupon(user_coupon: UserCoupon, till_code: str = "") -> UserCoupon:
    """Mark a held Coupon as used at the shop. Awards no Karma.

    The shop's staff enter the shop's till code on the member's phone; a Coupon with no
    till code is redeemed on the member's own confirmation.
    """
    # Lock the Coupon first, so two members of one Household cannot both redeem at once.
    Coupon.objects.select_for_update().filter(pk=user_coupon.coupon_id).first()
    user_coupon = UserCoupon.objects.select_for_update().get(pk=user_coupon.pk)
    problem = coupon_problem(user_coupon)
    if problem:
        raise CouponError(problem)
    expected = user_coupon.coupon.till_code.strip()
    if expected and (till_code or "").strip().casefold() != expected.casefold():
        raise WrongTillCode("That till code isn't right. Check it with the shop and try again.")
    user_coupon.redeemed_at = timezone.now()
    user_coupon.save(update_fields=["redeemed_at"])
    return user_coupon


# ---------------------------------------------------------------------------
# Food banks
# ---------------------------------------------------------------------------


def record_donation(user, food_bank: FoodBank, note: str = "", share: Share | None = None) -> tuple[Donation, KarmaEvent | None]:
    """Log a donation. Karma is awarded once per food bank per day to keep it honest."""
    today = timezone.localdate()
    donation = Donation.objects.create(user=user, food_bank=food_bank, note=note[:120], share=share)
    already = Donation.objects.filter(
        user=user, food_bank=food_bank, created_at__date=today
    ).exclude(pk=donation.pk).exists()
    event = None
    if not already:
        event = KarmaEvent.award(user, KarmaEvent.Reason.FOODBANK_DONATION, share=share)
    if share and share.owner_id == user.pk and share.is_active:
        share.status = Share.Status.CANCELLED
        share.save(update_fields=["status"])
    return donation, event


# ---------------------------------------------------------------------------
# Friends and invites
# ---------------------------------------------------------------------------


def send_friend_request(from_user, to_user) -> FriendRequest:
    if from_user.pk == to_user.pk:
        raise ShareError("That's you.")
    if to_user.pk in Friendship.friend_ids(from_user):
        raise ShareError("You're already friends.")
    reverse = FriendRequest.objects.filter(
        from_user=to_user, to_user=from_user, status=FriendRequest.Status.PENDING
    ).first()
    if reverse:
        # They already asked us: accept instead of creating a crossing request.
        accept_friend_request(reverse, from_user)
        return reverse
    existing = FriendRequest.objects.filter(from_user=from_user, to_user=to_user).first()
    if existing and existing.status == FriendRequest.Status.PENDING:
        raise ShareError("Request already sent.")
    if existing:
        existing.status = FriendRequest.Status.PENDING
        existing.decided_at = None
        existing.save(update_fields=["status", "decided_at"])
        return existing
    return FriendRequest.objects.create(from_user=from_user, to_user=to_user)


def accept_friend_request(req: FriendRequest, by_user) -> None:
    if req.to_user_id != by_user.pk or req.status != FriendRequest.Status.PENDING:
        raise ShareError("That request can't be accepted.")
    req.status = FriendRequest.Status.ACCEPTED
    req.decided_at = timezone.now()
    req.save(update_fields=["status", "decided_at"])
    Friendship.connect(req.from_user, req.to_user)


def decline_friend_request(req: FriendRequest, by_user) -> None:
    if req.to_user_id != by_user.pk or req.status != FriendRequest.Status.PENDING:
        raise ShareError("That request can't be declined.")
    req.status = FriendRequest.Status.DECLINED
    req.decided_at = timezone.now()
    req.save(update_fields=["status", "decided_at"])


def unfriend(user, other) -> None:
    Friendship.disconnect(user, other)
    FriendRequest.objects.filter(
        Q(from_user=user, to_user=other) | Q(from_user=other, to_user=user)
    ).delete()


def reward_inviter(profile) -> KarmaEvent | None:
    """When an invited user finishes Setup, the inviter earns Karma and they become friends."""
    if profile.invite_rewarded or not profile.invited_by_id:
        return None
    inviter = profile.invited_by
    Friendship.connect(inviter, profile.user)
    profile.invite_rewarded = True
    profile.save(update_fields=["invite_rewarded"])
    return KarmaEvent.award(inviter, KarmaEvent.Reason.INVITE_ACCEPTED)


# ---------------------------------------------------------------------------
# Reports
# ---------------------------------------------------------------------------


def file_report(reporter, share: Share, reason: str, details: str = "") -> Report:
    if share.owner_id == reporter.pk:
        raise ShareError("You can't report your own share.")
    if reason not in Report.Reason.values:
        raise ShareError("Pick a reason.")
    return Report.objects.create(
        reporter=reporter, reported_user=share.owner, share=share, reason=reason, details=details[:300]
    )


# ---------------------------------------------------------------------------
# Invites
# ---------------------------------------------------------------------------


class InviteError(ShareError):
    """Raised when an Invite cannot be used."""


INVITE_ONLY = "Karmacopia is invite-only during the pilot. You need an invite link from a neighbour to sign up."
INVITE_UNKNOWN = "We don't recognise that invite link. Check that it was copied in full, or ask for a new one."


def invite_problem(invite: Invite) -> str | None:
    """Why this Invite cannot be used right now, in a sentence, or None when it can."""
    if not invite.is_active:
        return "This invite has been switched off. Please ask whoever sent it for a new one."
    if invite.expires_on and invite.expires_on < timezone.localdate():
        when = f"{invite.expires_on.day} {invite.expires_on:%B %Y}"
        return f"This invite expired on {when}. Please ask whoever sent it for a new one."
    if invite.is_join:
        cap = settings.HOUSEHOLD_MEMBER_CAP
        if invite.household_id is None:
            return INVITE_UNKNOWN
        if invite.household.members.count() >= cap:
            people = f"{cap} member{'' if cap == 1 else 's'}"
            return f"That household already has {people}, which is the most one household can have."
    elif invite.use_count >= invite.max_uses:
        return "This invite has already been used as many times as it allows. Please ask whoever sent it for a new one."
    return None


def lookup_invite(code: str | None) -> tuple[Invite | None, str | None]:
    """(usable Invite, None), or (None, why not). No code at all gives (None, None)."""
    code = (code or "").strip()
    if not code:
        return None, None
    invite = Invite.objects.filter(code=code).select_related("created_by__profile", "household").first()
    if invite is None:
        return None, INVITE_UNKNOWN
    problem = invite_problem(invite)
    return (None, problem) if problem else (invite, None)


def personal_invite_for(user) -> Invite:
    """The member's own invite link, made the first time they look at it."""
    invite = Invite.objects.filter(created_by=user, is_personal=True).order_by("pk").first()
    if invite is None:
        invite = Invite.objects.create(
            created_by=user,
            is_personal=True,
            kind=Invite.Kind.NEW_HOUSEHOLD,
            max_uses=settings.PERSONAL_INVITE_USES,
        )
    return invite


def household_invite_for(user) -> Invite:
    """The link that brings a partner or housemate into the member's Household.

    One per Household. It is limited by the member cap, not by a number of uses.
    """
    household = user.profile.household
    invite = Invite.objects.filter(kind=Invite.Kind.JOIN_HOUSEHOLD, household=household).order_by("pk").first()
    if invite is None:
        invite = Invite.objects.create(
            kind=Invite.Kind.JOIN_HOUSEHOLD,
            household=household,
            created_by=user,
            max_uses=settings.HOUSEHOLD_MEMBER_CAP,
        )
    return invite


def household_places_left(household: Household) -> int:
    return max(settings.HOUSEHOLD_MEMBER_CAP - household.members.count(), 0)


@transaction.atomic
def use_invite(invite: Invite, user) -> Invite:
    """Count one use and apply what the Invite does. Call inside the sign-up transaction.

    The row is locked and checked again here, so the count can never pass the maximum
    however many people follow the link at once.
    """
    invite = Invite.objects.select_for_update().get(pk=invite.pk)
    problem = invite_problem(invite)
    if problem:
        raise InviteError(problem)
    profile = user.profile
    if invite.is_join:
        # The Household made for them at sign-up empties and is removed by Profile.save.
        profile.household = invite.household
        profile.save()
    else:
        Household.objects.filter(pk=profile.household_id).update(invite=invite)
        if invite.is_personal and invite.created_by_id and invite.created_by_id != user.pk:
            profile.invited_by = invite.created_by
            profile.save(update_fields=["invited_by"])
    invite.use_count += 1
    # A household link is limited by the member cap alone; people may come and go.
    invite.max_uses = max(invite.max_uses, invite.use_count)
    invite.save(update_fields=["use_count", "max_uses"])
    return invite
