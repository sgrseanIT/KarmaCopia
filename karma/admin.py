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


@admin.register(Profile)
class ProfileAdmin(admin.ModelAdmin):
    # Change "household" here to move a member into another Household.
    list_display = ("user", "household", "zip_code", "share_radius_mi", "add_as_you_go", "setup_done")
    list_select_related = ("user", "household")
    search_fields = ("user__username", "user__first_name", "user__email")


@admin.register(Household)
class HouseholdAdmin(admin.ModelAdmin):
    list_display = ("__str__", "member_count", "created_at")
    search_fields = ("name", "members__user__username", "members__user__first_name")
    readonly_fields = ("member_names", "created_at")

    @admin.display(description="Members")
    def member_count(self, obj):
        return obj.members.count()

    @admin.display(description="Members")
    def member_names(self, obj):
        return ", ".join(f"{p.display_name} ({p.user.username})" for p in obj.members_in_order) or "-"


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
    list_display = ("grocer", "title", "min_karma", "expires_on", "is_active")
    list_filter = ("is_active", "grocer")


@admin.register(UserCoupon)
class UserCouponAdmin(admin.ModelAdmin):
    list_display = ("user", "coupon", "reason", "earned_at", "redeemed_at")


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
