from django.contrib import admin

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
    Product,
    Profile,
    Report,
    Request,
    RequestOffer,
    Seller,
    Share,
    TermsAcceptance,
    Thread,
    UserCoupon,
)


admin.site.site_header = "Karmacopia admin"
admin.site.index_title = "Pilot metrics are at /pilot-metrics/"


@admin.register(Profile)
class ProfileAdmin(admin.ModelAdmin):
    # Change "household" here to move a member into another Household.
    list_display = ("user", "household", "zip_code", "share_radius_mi", "add_as_you_go", "setup_done")
    list_select_related = ("user", "household")
    search_fields = ("user__username", "user__first_name", "user__email")


@admin.register(Household)
class HouseholdAdmin(admin.ModelAdmin):
    list_display = ("__str__", "member_count", "invite", "created_at")
    list_filter = ("invite",)
    list_select_related = ("invite",)
    search_fields = ("name", "members__user__username", "members__user__first_name")
    readonly_fields = ("member_names", "created_at")

    @admin.display(description="Members")
    def member_count(self, obj):
        return obj.members.count()

    @admin.display(description="Members")
    def member_names(self, obj):
        return ", ".join(f"{p.display_name} ({p.user.username})" for p in obj.members_in_order) or "-"


@admin.register(Invite)
class InviteAdmin(admin.ModelAdmin):
    """Create one per group you hand a link to. Untick "is active" to switch a link off."""

    list_display = ("__str__", "kind", "created_by", "uses", "expires_on", "is_active", "is_personal")
    list_filter = ("is_active", "kind", "is_personal")
    search_fields = ("label", "code", "created_by__username")
    readonly_fields = ("use_count", "signup_link", "created_at")
    fields = (
        "label", "kind", "household", "max_uses", "use_count", "expires_on", "is_active",
        "signup_link", "code", "created_by", "is_personal", "created_at",
    )

    @admin.display(description="Used")
    def uses(self, obj):
        return f"{obj.use_count} of {obj.max_uses}"

    @admin.display(description="Link to send")
    def signup_link(self, obj):
        return obj.signup_path if obj.pk else "Shown once saved"

    def save_model(self, request, obj, form, change):
        if not obj.created_by_id:
            obj.created_by = request.user
        super().save_model(request, obj, form, change)


@admin.register(TermsAcceptance)
class TermsAcceptanceAdmin(admin.ModelAdmin):
    """A record, not something to edit: who agreed to which version, and when."""

    list_display = ("user", "version", "accepted_at")
    list_filter = ("version",)
    search_fields = ("user__username", "user__first_name", "user__email")
    readonly_fields = ("user", "version", "accepted_at")

    def has_add_permission(self, request):
        return False


@admin.register(Friendship)
class FriendshipAdmin(admin.ModelAdmin):
    list_display = ("user", "friend", "created_at")


@admin.register(FoodItem)
class FoodItemAdmin(admin.ModelAdmin):
    list_display = ("name", "category", "is_common", "image")
    list_filter = ("category", "is_common")
    search_fields = ("name",)


@admin.register(CupboardItem)
class CupboardItemAdmin(admin.ModelAdmin):
    list_display = ("food_item", "owner", "quantity", "expires_on")
    list_filter = ("owner",)


class ClaimInline(admin.TabularInline):
    model = Claim
    extra = 0


@admin.register(Share)
class ShareAdmin(admin.ModelAdmin):
    list_display = ("food_item", "owner", "quantity", "expires_on", "visibility", "status")
    list_filter = ("status", "visibility")
    inlines = [ClaimInline]


@admin.register(Claim)
class ClaimAdmin(admin.ModelAdmin):
    list_display = ("share", "claimant", "status", "created_at")
    list_filter = ("status",)


@admin.register(KarmaEvent)
class KarmaEventAdmin(admin.ModelAdmin):
    list_display = ("user", "delta", "reason", "share", "created_at")
    list_filter = ("reason",)


class OfferInline(admin.TabularInline):
    model = RequestOffer
    extra = 0


@admin.register(Request)
class RequestAdmin(admin.ModelAdmin):
    list_display = ("food_item", "requester", "quantity", "status", "coupon_checked", "created_at")
    list_filter = ("status",)
    inlines = [OfferInline]


class MessageInline(admin.TabularInline):
    model = Message
    extra = 0


@admin.register(Thread)
class ThreadAdmin(admin.ModelAdmin):
    list_display = ("share", "last_message_at", "created_at")
    inlines = [MessageInline]


@admin.register(Coupon)
class CouponAdmin(admin.ModelAdmin):
    """Next month's offer is a new Coupon. Give each partner its own till code."""

    list_display = (
        "grocer", "title", "min_karma", "expires_on", "is_active", "has_till_code", "one_per_household", "redeemed",
    )
    list_filter = ("is_active", "grocer")

    @admin.display(description="Till code", boolean=True)
    def has_till_code(self, obj):
        return obj.needs_till_code

    @admin.display(description="Redeemed")
    def redeemed(self, obj):
        return obj.holders.filter(redeemed_at__isnull=False).count()


class RedeemedFilter(admin.SimpleListFilter):
    title = "redeemed"
    parameter_name = "redeemed"

    def lookups(self, request, model_admin):
        return [("yes", "Redeemed"), ("no", "Not redeemed")]

    def queryset(self, request, queryset):
        if self.value() in ("yes", "no"):
            return queryset.filter(redeemed_at__isnull=self.value() == "no")
        return queryset


@admin.register(UserCoupon)
class UserCouponAdmin(admin.ModelAdmin):
    """Held Coupons. Redemption happens at the shop, so the time is not editable here."""

    list_display = ("user", "coupon", "reason", "earned_at", "redeemed_at")
    list_filter = (RedeemedFilter, "coupon__grocer")
    list_select_related = ("user", "coupon")
    readonly_fields = ("redeemed_at",)
    date_hierarchy = "redeemed_at"


class ProductInline(admin.TabularInline):
    model = Product
    extra = 0


@admin.register(Seller)
class SellerAdmin(admin.ModelAdmin):
    list_display = ("name", "category", "zip_code", "rating", "rating_count", "pickup", "delivery", "is_active")
    prepopulated_fields = {"slug": ("name",)}
    inlines = [ProductInline]


@admin.register(FoodBank)
class FoodBankAdmin(admin.ModelAdmin):
    list_display = ("name", "zip_code", "needs", "is_active")
    prepopulated_fields = {"slug": ("name",)}


@admin.register(Donation)
class DonationAdmin(admin.ModelAdmin):
    list_display = ("user", "food_bank", "note", "created_at")


@admin.register(FriendRequest)
class FriendRequestAdmin(admin.ModelAdmin):
    list_display = ("from_user", "to_user", "status", "created_at")
    list_filter = ("status",)


@admin.register(Report)
class ReportAdmin(admin.ModelAdmin):
    list_display = ("reporter", "reported_user", "share", "reason", "created_at", "resolved_at")
    list_filter = ("reason",)
