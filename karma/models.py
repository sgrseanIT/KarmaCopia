from __future__ import annotations

import secrets
from datetime import date

from django.conf import settings
from django.db import models
from django.db.models import Sum
from django.db.models.signals import post_delete, post_save
from django.dispatch import receiver
from django.templatetags.static import static
from django.utils import timezone

User = settings.AUTH_USER_MODEL


# ---------------------------------------------------------------------------
# People
# ---------------------------------------------------------------------------


class Household(models.Model):
    """One home. Pilot figures count Households, not logins; Karma stays per person."""

    name = models.CharField(max_length=80, blank=True)
    invite = models.ForeignKey(
        "Invite", null=True, blank=True, on_delete=models.SET_NULL, related_name="households",
        help_text="The Invite this Household came through.",
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["pk"]

    def __str__(self):
        if self.name:
            return self.name
        names = [p.display_name for p in self.members_in_order]
        return f"Household of {', '.join(names)}" if names else f"Household {self.pk}"

    @property
    def member_names(self) -> str:
        """'Sean', 'Sean and Diana', 'Sean, Diana and Tom'."""
        from django.utils.text import get_text_list

        return get_text_list([p.display_name for p in self.members_in_order], "and")

    @property
    def members_in_order(self):
        return self.members.select_related("user").order_by("user_id")

    @classmethod
    def remove_if_empty(cls, pk):
        if pk:
            cls.objects.filter(pk=pk, members__isnull=True).delete()


class Profile(models.Model):
    user = models.OneToOneField(User, on_delete=models.CASCADE, related_name="profile")
    household = models.ForeignKey(Household, on_delete=models.PROTECT, related_name="members")
    avatar = models.ImageField(upload_to="avatars/", blank=True)
    zip_code = models.CharField(max_length=10, blank=True)
    share_radius_mi = models.PositiveSmallIntegerField(default=5)
    add_as_you_go = models.BooleanField(default=True)
    setup_done = models.BooleanField(default=False)
    default_visibility = models.CharField(
        max_length=20,
        choices=[("neighbourhood", "Neighbourhood"), ("friends", "Friends only")],
        default="neighbourhood",
    )
    notify_requests = models.BooleanField(default=True, help_text="Email when someone asks for your food")
    notify_messages = models.BooleanField(default=True, help_text="Email when you get a message")
    notify_digest = models.BooleanField(default=False, help_text="Weekly digest of what is on the board")
    invited_by = models.ForeignKey(
        User, null=True, blank=True, on_delete=models.SET_NULL, related_name="invitees"
    )
    invite_rewarded = models.BooleanField(default=False)

    def __str__(self):
        return f"Profile<{self.user}>"

    @classmethod
    def from_db(cls, db, field_names, values, **kwargs):
        profile = super().from_db(db, field_names, values, **kwargs)
        profile._loaded_household_id = profile.__dict__.get("household_id")
        return profile

    def save(self, *args, **kwargs):
        """Moving to another Household removes the old one if nobody is left in it."""
        previous = getattr(self, "_loaded_household_id", None)
        super().save(*args, **kwargs)
        if previous != self.household_id:
            Household.remove_if_empty(previous)
        self._loaded_household_id = self.household_id

    @property
    def invite_code(self) -> str:
        return self.user.username

    @property
    def display_name(self) -> str:
        return self.user.first_name or self.user.username

    @property
    def karma_score(self) -> int:
        return KarmaEvent.score_for(self.user)

    @property
    def completed_share_count(self) -> int:
        return Share.objects.filter(owner=self.user, status=Share.Status.COMPLETED).count()

    @property
    def avatar_url(self) -> str:
        return self.avatar.url if self.avatar else static("img/avatar-default.png")


@receiver(post_save, sender=settings.AUTH_USER_MODEL)
def ensure_profile(sender, instance, created, **kwargs):
    if created and not Profile.objects.filter(user=instance).exists():
        # Every sign-up starts a Household; a household link moves the member later.
        Profile.objects.create(user=instance, household=Household.objects.create())


@receiver(post_delete, sender=Profile)
def remove_emptied_household(sender, instance, **kwargs):
    Household.remove_if_empty(instance.household_id)


def new_invite_code() -> str:
    return secrets.token_urlsafe(9)


class Invite(models.Model):
    """A way in. In pilot mode nobody signs up without a valid one."""

    class Kind(models.TextChoices):
        NEW_HOUSEHOLD = "new_household", "Starts a new household"
        JOIN_HOUSEHOLD = "join_household", "Joins an existing household"

    code = models.CharField(max_length=32, unique=True, default=new_invite_code)
    label = models.CharField(
        max_length=80, blank=True, help_text="Shown on the sign-up page, e.g. Red Hawk pickup line"
    )
    kind = models.CharField(max_length=20, choices=Kind.choices, default=Kind.NEW_HOUSEHOLD)
    created_by = models.ForeignKey(
        User, null=True, blank=True, on_delete=models.SET_NULL, related_name="invites_created"
    )
    household = models.ForeignKey(
        Household, null=True, blank=True, on_delete=models.CASCADE, related_name="join_invites",
        help_text="For a join-household Invite: the Household the new member joins.",
    )
    is_personal = models.BooleanField(
        default=False, help_text="A member's own invite link; whoever uses it is invited by them."
    )
    max_uses = models.PositiveIntegerField(default=1)
    use_count = models.PositiveIntegerField(default=0)
    expires_on = models.DateField(null=True, blank=True, help_text="Last day it works. Blank: no expiry.")
    is_active = models.BooleanField(default=True, help_text="Untick to switch a leaked link off.")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at"]
        constraints = [
            models.CheckConstraint(
                condition=models.Q(use_count__lte=models.F("max_uses")), name="invite_uses_within_max"
            ),
        ]

    def __str__(self):
        return self.label or (f"{self.created_by}'s invite" if self.created_by_id else f"Invite {self.code}")

    @property
    def signup_path(self) -> str:
        from django.urls import reverse

        return f"{reverse('signup')}?invite={self.code}"

    @property
    def is_join(self) -> bool:
        return self.kind == self.Kind.JOIN_HOUSEHOLD

    @property
    def uses_left(self) -> int:
        return max(self.max_uses - self.use_count, 0)


class TermsAcceptance(models.Model):
    """Who agreed to which version of the terms, privacy policy and safety notice, and when.

    Deliberately no IP address: user, version and time are the whole record.
    """

    user = models.ForeignKey(User, on_delete=models.CASCADE, related_name="terms_acceptances")
    version = models.CharField(max_length=40)
    accepted_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-accepted_at"]
        constraints = [models.UniqueConstraint(fields=["user", "version"], name="one_acceptance_per_version")]

    def __str__(self):
        return f"{self.user} accepted {self.version}"

    @classmethod
    def record(cls, user) -> "TermsAcceptance":
        """Store the user's acceptance of the current version (once)."""
        acceptance, _ = cls.objects.get_or_create(user=user, version=settings.TERMS_VERSION)
        return acceptance

    @classmethod
    def has_current(cls, user) -> bool:
        return cls.objects.filter(user=user, version=settings.TERMS_VERSION).exists()


class Friendship(models.Model):
    """Symmetric friendship. One row covers both directions."""

    user = models.ForeignKey(User, on_delete=models.CASCADE, related_name="friendships")
    friend = models.ForeignKey(User, on_delete=models.CASCADE, related_name="friend_of")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        unique_together = [("user", "friend")]

    @staticmethod
    def friend_ids(user) -> set[int]:
        a = Friendship.objects.filter(user=user).values_list("friend_id", flat=True)
        b = Friendship.objects.filter(friend=user).values_list("user_id", flat=True)
        return set(a) | set(b)

    @staticmethod
    def connect(user_a, user_b):
        if user_a.pk == user_b.pk:
            return
        lo, hi = sorted([user_a, user_b], key=lambda u: u.pk)
        Friendship.objects.get_or_create(user=lo, friend=hi)

    @staticmethod
    def disconnect(user_a, user_b):
        Friendship.objects.filter(
            models.Q(user=user_a, friend=user_b) | models.Q(user=user_b, friend=user_a)
        ).delete()


class FriendRequest(models.Model):
    class Status(models.TextChoices):
        PENDING = "pending", "Pending"
        ACCEPTED = "accepted", "Accepted"
        DECLINED = "declined", "Declined"

    from_user = models.ForeignKey(User, on_delete=models.CASCADE, related_name="friend_requests_sent")
    to_user = models.ForeignKey(User, on_delete=models.CASCADE, related_name="friend_requests_received")
    status = models.CharField(max_length=20, choices=Status.choices, default=Status.PENDING)
    created_at = models.DateTimeField(auto_now_add=True)
    decided_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        unique_together = [("from_user", "to_user")]
        ordering = ["-created_at"]

    def __str__(self):
        return f"{self.from_user} -> {self.to_user} [{self.status}]"


# ---------------------------------------------------------------------------
# Food
# ---------------------------------------------------------------------------


class FoodItem(models.Model):
    class Category(models.TextChoices):
        PRODUCE = "produce", "Produce"
        DAIRY = "dairy", "Dairy & eggs"
        BAKERY = "bakery", "Bakery"
        PANTRY = "pantry", "Pantry"
        PREPARED = "prepared", "Prepared food"
        OTHER = "other", "Other"

    name = models.CharField(max_length=80, unique=True)
    category = models.CharField(max_length=20, choices=Category.choices, default=Category.OTHER)
    image = models.CharField(
        max_length=200, blank=True, help_text="Path under static/, e.g. img/food/tomatoes.jpg"
    )
    is_common = models.BooleanField(default=False, help_text="Offered in the Setup checklist")

    class Meta:
        ordering = ["name"]

    def __str__(self):
        return self.name

    @property
    def image_url(self) -> str:
        return static(self.image or f"img/food/_{self.category}.jpg")

    @classmethod
    def get_or_create_by_name(cls, name: str, category: str | None = None) -> "FoodItem":
        clean = " ".join(name.strip().split())
        item = cls.objects.filter(name__iexact=clean).first()
        if item:
            return item
        return cls.objects.create(name=clean.title(), category=category or cls.Category.OTHER)


class CupboardItem(models.Model):
    """Something the user has and is willing to share."""

    owner = models.ForeignKey(User, on_delete=models.CASCADE, related_name="cupboard")
    food_item = models.ForeignKey(FoodItem, on_delete=models.PROTECT)
    quantity = models.CharField(max_length=40, blank=True)
    expires_on = models.DateField(null=True, blank=True)
    added_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["food_item__name"]

    def __str__(self):
        return f"{self.food_item} ({self.owner})"


def relative_expiry(expires_on: date | None) -> str:
    if expires_on is None:
        return "no expiry"
    days = (expires_on - timezone.localdate()).days
    if days < 0:
        return "expired"
    if days == 0:
        return "expires today"
    if days == 1:
        return "expires tomorrow"
    return f"expires in {days} days"


class Share(models.Model):
    class Status(models.TextChoices):
        OPEN = "open", "Open"
        CLAIMED = "claimed", "Claimed"
        COMPLETED = "completed", "Completed"
        CANCELLED = "cancelled", "Cancelled"

    class Visibility(models.TextChoices):
        NEIGHBOURHOOD = "neighbourhood", "Neighbourhood"
        FRIENDS = "friends", "Friends only"

    owner = models.ForeignKey(User, on_delete=models.CASCADE, related_name="shares")
    cupboard_item = models.ForeignKey(
        CupboardItem, null=True, blank=True, on_delete=models.SET_NULL, related_name="shares"
    )
    request = models.ForeignKey(
        "Request", null=True, blank=True, on_delete=models.SET_NULL, related_name="shares",
        help_text="Set when this share was created to fulfil a request.",
    )
    food_item = models.ForeignKey(FoodItem, on_delete=models.PROTECT)
    quantity = models.CharField(max_length=40, blank=True)
    photo = models.ImageField(upload_to="shares/", blank=True)
    expires_on = models.DateField(null=True, blank=True)
    pickup_window = models.CharField(max_length=80, blank=True)
    pickup_spot = models.CharField(max_length=80, blank=True)
    note = models.CharField(max_length=200, blank=True)
    visibility = models.CharField(
        max_length=20, choices=Visibility.choices, default=Visibility.NEIGHBOURHOOD
    )
    is_homemade = models.BooleanField(default=False)
    is_opened = models.BooleanField(default=False)
    status = models.CharField(max_length=20, choices=Status.choices, default=Status.OPEN)
    created_at = models.DateTimeField(auto_now_add=True)
    completed_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-created_at"]

    def __str__(self):
        return f"{self.food_item} from {self.owner} [{self.status}]"

    # Presentation helpers -------------------------------------------------

    @property
    def title(self) -> str:
        return self.food_item.name

    @property
    def image_url(self) -> str:
        return self.photo.url if self.photo else self.food_item.image_url

    @property
    def expiry_label(self) -> str:
        return relative_expiry(self.expires_on)

    @property
    def days_left(self) -> int | None:
        if self.expires_on is None:
            return None
        return (self.expires_on - timezone.localdate()).days

    @property
    def is_expiring_soon(self) -> bool:
        return self.days_left is not None and self.days_left <= 2

    @property
    def is_open(self) -> bool:
        return self.status == self.Status.OPEN

    @property
    def is_active(self) -> bool:
        return self.status in (self.Status.OPEN, self.Status.CLAIMED)

    @property
    def is_expired(self) -> bool:
        return self.days_left is not None and self.days_left < 0

    @property
    def accepted_claim(self) -> "Claim | None":
        return self.claims.filter(status=Claim.Status.ACCEPTED).select_related("claimant").first()

    @property
    def pending_claims(self):
        return self.claims.filter(status=Claim.Status.PENDING).select_related("claimant__profile")

    @property
    def interested_count(self) -> int:
        return self.claims.filter(status=Claim.Status.PENDING).count()

    def claim_by(self, user) -> "Claim | None":
        return self.claims.filter(claimant=user).exclude(status=Claim.Status.WITHDRAWN).first()


class Claim(models.Model):
    class Status(models.TextChoices):
        PENDING = "pending", "Pending"
        ACCEPTED = "accepted", "Accepted"
        DECLINED = "declined", "Declined"
        WITHDRAWN = "withdrawn", "Withdrawn"

    share = models.ForeignKey(Share, on_delete=models.CASCADE, related_name="claims")
    claimant = models.ForeignKey(User, on_delete=models.CASCADE, related_name="claims")
    status = models.CharField(max_length=20, choices=Status.choices, default=Status.PENDING)
    created_at = models.DateTimeField(auto_now_add=True)
    decided_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["created_at"]

    def __str__(self):
        return f"{self.claimant} wants {self.share.food_item} [{self.status}]"


# ---------------------------------------------------------------------------
# Requests ("What do you need?")
# ---------------------------------------------------------------------------


class Request(models.Model):
    class Status(models.TextChoices):
        OPEN = "open", "Open"
        MATCHED = "matched", "Matched"  # an offer was accepted; hand-off in progress
        FULFILLED = "fulfilled", "Fulfilled"
        CANCELLED = "cancelled", "Cancelled"

    requester = models.ForeignKey(User, on_delete=models.CASCADE, related_name="requests")
    food_item = models.ForeignKey(FoodItem, on_delete=models.PROTECT)
    quantity = models.CharField(max_length=40, blank=True)
    note = models.CharField(max_length=200, blank=True)
    visibility = models.CharField(
        max_length=20, choices=Share.Visibility.choices, default=Share.Visibility.NEIGHBOURHOOD
    )
    status = models.CharField(max_length=20, choices=Status.choices, default=Status.OPEN)
    coupon_checked = models.BooleanField(default=False, help_text="A fallback coupon was looked for once")
    coupon = models.ForeignKey(
        "UserCoupon", null=True, blank=True, on_delete=models.SET_NULL, related_name="+"
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at"]

    def __str__(self):
        return f"{self.requester} needs {self.food_item} [{self.status}]"

    @property
    def title(self) -> str:
        return self.food_item.name

    @property
    def is_open(self) -> bool:
        return self.status == self.Status.OPEN

    @property
    def pending_offers(self):
        return self.offers.filter(status=RequestOffer.Status.PENDING).select_related("offerer__profile")

    @property
    def offer_count(self) -> int:
        return self.offers.filter(status=RequestOffer.Status.PENDING).count()

    @property
    def matched_share(self) -> "Share | None":
        return self.shares.exclude(status=Share.Status.CANCELLED).first()

    def offer_by(self, user) -> "RequestOffer | None":
        return self.offers.filter(offerer=user).exclude(status=RequestOffer.Status.WITHDRAWN).first()


class RequestOffer(models.Model):
    class Status(models.TextChoices):
        PENDING = "pending", "Pending"
        ACCEPTED = "accepted", "Accepted"
        DECLINED = "declined", "Declined"
        WITHDRAWN = "withdrawn", "Withdrawn"

    request = models.ForeignKey(Request, on_delete=models.CASCADE, related_name="offers")
    offerer = models.ForeignKey(User, on_delete=models.CASCADE, related_name="offers")
    status = models.CharField(max_length=20, choices=Status.choices, default=Status.PENDING)
    created_at = models.DateTimeField(auto_now_add=True)
    decided_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["created_at"]

    def __str__(self):
        return f"{self.offerer} offers {self.request.food_item} [{self.status}]"


# ---------------------------------------------------------------------------
# Messages (one thread per confirmed share, between giver and taker)
# ---------------------------------------------------------------------------


class Thread(models.Model):
    share = models.OneToOneField(Share, on_delete=models.CASCADE, related_name="thread")
    created_at = models.DateTimeField(auto_now_add=True)
    last_message_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-last_message_at", "-created_at"]

    def __str__(self):
        return f"Thread<{self.share}>"

    def other_member(self, user):
        member = self.members.exclude(user=user).select_related("user__profile").first()
        return member.user if member else None

    def membership(self, user):
        return self.members.filter(user=user).first()

    def unread_for(self, user) -> bool:
        if self.last_message_at is None:
            return False
        member = self.membership(user)
        if member is None:
            return False
        if member.last_read_at is None or member.last_read_at < self.last_message_at:
            last = self.messages.order_by("-sent_at").first()
            return last is not None and last.sender_id != user.pk
        return False

    @property
    def last_message(self):
        return self.messages.order_by("-sent_at").first()


class ThreadMember(models.Model):
    thread = models.ForeignKey(Thread, on_delete=models.CASCADE, related_name="members")
    user = models.ForeignKey(User, on_delete=models.CASCADE, related_name="thread_memberships")
    last_read_at = models.DateTimeField(null=True, blank=True)
    notified_at = models.DateTimeField(
        null=True, blank=True,
        help_text="When this member was last emailed about unread messages here. Cleared when they read the thread.",
    )

    class Meta:
        unique_together = [("thread", "user")]


class Message(models.Model):
    thread = models.ForeignKey(Thread, on_delete=models.CASCADE, related_name="messages")
    sender = models.ForeignKey(User, on_delete=models.CASCADE, related_name="sent_messages")
    body = models.CharField(max_length=500)
    sent_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["sent_at"]

    def __str__(self):
        return f"{self.sender}: {self.body[:30]}"


# ---------------------------------------------------------------------------
# Promotions (grocer coupons unlocked by Karma)
# ---------------------------------------------------------------------------


class Coupon(models.Model):
    grocer = models.CharField(max_length=80)
    title = models.CharField(max_length=80, help_text="e.g. $10 off $50")
    details = models.CharField(max_length=200, blank=True)
    code = models.CharField(max_length=40, blank=True, help_text="Shown to the member and the cashier.")
    till_code = models.CharField(
        max_length=40, blank=True,
        help_text="Known only to the shop's staff, who enter it on the member's phone to mark the "
        "offer used. Never shown to members. Blank: the member confirms it themselves.",
    )
    one_per_household = models.BooleanField(
        default=True, help_text="Only one member of a Household can redeem this offer."
    )
    min_karma = models.PositiveIntegerField(default=0)
    expires_on = models.DateField(null=True, blank=True)
    is_active = models.BooleanField(default=True)

    class Meta:
        ordering = ["-min_karma", "grocer"]

    def __str__(self):
        return f"{self.grocer}: {self.title}"

    @property
    def expiry_label(self) -> str:
        return relative_expiry(self.expires_on)

    @property
    def is_expired(self) -> bool:
        return self.expires_on is not None and self.expires_on < timezone.localdate()

    @property
    def needs_till_code(self) -> bool:
        return bool(self.till_code.strip())


class UserCoupon(models.Model):
    user = models.ForeignKey(User, on_delete=models.CASCADE, related_name="coupons")
    coupon = models.ForeignKey(Coupon, on_delete=models.CASCADE, related_name="holders")
    reason = models.CharField(max_length=120, blank=True)
    earned_at = models.DateTimeField(auto_now_add=True)
    redeemed_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        unique_together = [("user", "coupon")]
        ordering = ["-earned_at"]

    def __str__(self):
        return f"{self.user} holds {self.coupon}"


# ---------------------------------------------------------------------------
# Local Sellers (read-only seed data in the PoC)
# ---------------------------------------------------------------------------


class Seller(models.Model):
    owner = models.ForeignKey(User, null=True, blank=True, on_delete=models.SET_NULL, related_name="storefronts")
    name = models.CharField(max_length=80)
    slug = models.SlugField(max_length=80, unique=True)
    blurb = models.CharField(max_length=200)
    category = models.CharField(max_length=40, blank=True, help_text="e.g. Bakery, Produce, Preserves")
    image = models.CharField(max_length=200, blank=True, help_text="Path under static/")
    zip_code = models.CharField(max_length=10, blank=True)
    rating = models.DecimalField(max_digits=2, decimal_places=1, default=0)
    rating_count = models.PositiveIntegerField(default=0)
    pickup = models.BooleanField(default=True)
    delivery = models.BooleanField(default=False)
    is_active = models.BooleanField(default=True)

    class Meta:
        ordering = ["name"]

    def __str__(self):
        return self.name

    @property
    def image_url(self) -> str:
        return static(self.image or "img/food/_bakery.jpg")

    @property
    def stars(self) -> list[bool]:
        full = int(round(float(self.rating)))
        return [i < full for i in range(5)]

    @property
    def fulfilment(self) -> str:
        if self.pickup and self.delivery:
            return "Pickup or delivery"
        return "Delivery available" if self.delivery else "Pickup only"


class Product(models.Model):
    seller = models.ForeignKey(Seller, on_delete=models.CASCADE, related_name="products")
    name = models.CharField(max_length=80)
    description = models.CharField(max_length=200, blank=True)
    price = models.DecimalField(max_digits=7, decimal_places=2)
    unit = models.CharField(max_length=30, default="each", help_text="each, dozen, loaf, jar")
    image = models.CharField(max_length=200, blank=True)
    is_available = models.BooleanField(default=True)

    class Meta:
        ordering = ["name"]

    def __str__(self):
        return f"{self.name} ({self.seller})"

    @property
    def image_url(self) -> str:
        return static(self.image or "img/food/_bakery.jpg")

    @property
    def price_label(self) -> str:
        price = f"${self.price:,.2f}".replace(".00", "")
        return f"{price} / {self.unit}" if self.unit != "each" else price


# ---------------------------------------------------------------------------
# Food Banks
# ---------------------------------------------------------------------------


class FoodBank(models.Model):
    name = models.CharField(max_length=120)
    slug = models.SlugField(max_length=120, unique=True)
    address = models.CharField(max_length=200)
    zip_code = models.CharField(max_length=10, blank=True)
    website = models.URLField(blank=True)
    hours = models.CharField(max_length=120, blank=True)
    needs = models.CharField(max_length=400, blank=True, help_text="Comma-separated immediate needs")
    image = models.CharField(max_length=200, blank=True, help_text="Path under static/")
    is_active = models.BooleanField(default=True)

    class Meta:
        ordering = ["name"]

    def __str__(self):
        return self.name

    @property
    def needs_list(self) -> list[str]:
        return [n.strip() for n in self.needs.split(",") if n.strip()]

    @property
    def image_url(self) -> str:
        return static(self.image or "img/foodbank-default.jpg")

    @property
    def map_url(self) -> str:
        from urllib.parse import quote_plus

        return "https://www.google.com/maps/search/?api=1&query=" + quote_plus(f"{self.name}, {self.address}")


class Donation(models.Model):
    user = models.ForeignKey(User, on_delete=models.CASCADE, related_name="donations")
    food_bank = models.ForeignKey(FoodBank, on_delete=models.CASCADE, related_name="donations")
    note = models.CharField(max_length=120, blank=True)
    share = models.ForeignKey(Share, null=True, blank=True, on_delete=models.SET_NULL)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at"]

    def __str__(self):
        return f"{self.user} donated to {self.food_bank}"


# ---------------------------------------------------------------------------
# Trust and safety
# ---------------------------------------------------------------------------


class Report(models.Model):
    class Reason(models.TextChoices):
        UNSAFE = "unsafe", "Food looks unsafe or mislabelled"
        NO_SHOW = "no_show", "No-show or did not hand over"
        SPAM = "spam", "Spam or not food"
        ABUSE = "abuse", "Abusive or inappropriate"
        OTHER = "other", "Something else"

    reporter = models.ForeignKey(User, on_delete=models.CASCADE, related_name="reports_made")
    reported_user = models.ForeignKey(User, on_delete=models.CASCADE, related_name="reports_received")
    share = models.ForeignKey(Share, null=True, blank=True, on_delete=models.SET_NULL, related_name="reports")
    reason = models.CharField(max_length=20, choices=Reason.choices)
    details = models.CharField(max_length=300, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    resolved_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-created_at"]

    def __str__(self):
        return f"{self.reporter} reported {self.reported_user} ({self.reason})"


# ---------------------------------------------------------------------------
# Karma
# ---------------------------------------------------------------------------


class KarmaEvent(models.Model):
    """Append-only ledger. A user's score is the clamped sum of their deltas."""

    class Reason(models.TextChoices):
        SHARE_GIVEN = "share_given", "Shared food with someone"
        SHARE_TAKEN = "share_taken", "Took food from someone"
        REQUEST_FULFILLED = "request_fulfilled", "Fulfilled a request"
        FOODBANK_DONATION = "foodbank_donation", "Donated to a food bank"
        INVITE_ACCEPTED = "invite_accepted", "A friend you invited joined"
        SEED = "seed", "Starting balance"

    # Points per reason. SEED carries its own delta.
    POINTS = {
        Reason.SHARE_GIVEN: 10,
        Reason.SHARE_TAKEN: -5,
        Reason.REQUEST_FULFILLED: 15,
        Reason.FOODBANK_DONATION: 20,
        Reason.INVITE_ACCEPTED: 5,
    }

    user = models.ForeignKey(User, on_delete=models.CASCADE, related_name="karma_events")
    delta = models.IntegerField()
    reason = models.CharField(max_length=30, choices=Reason.choices)
    share = models.ForeignKey(Share, null=True, blank=True, on_delete=models.SET_NULL)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at"]

    def __str__(self):
        return f"{self.user} {self.delta:+d} ({self.reason})"

    @classmethod
    def score_for(cls, user) -> int:
        total = cls.objects.filter(user=user).aggregate(s=Sum("delta"))["s"] or 0
        return max(total, 0)

    @classmethod
    def award(cls, user, reason: str, share: Share | None = None, delta: int | None = None):
        """Record an event. Negative deltas never push the score below zero."""
        if delta is None:
            delta = cls.POINTS[reason]
        if delta < 0:
            delta = -min(-delta, cls.score_for(user))
        return cls.objects.create(user=user, delta=delta, reason=reason, share=share)

    @classmethod
    def how_to_earn(cls):
        return [
            (label, cls.POINTS[value])
            for value, label in cls.Reason.choices
            if value in cls.POINTS and cls.POINTS[value] > 0
        ]
