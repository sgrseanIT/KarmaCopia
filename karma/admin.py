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
    KarmaEvent,
    Message,
    Product,
    Profile,
    Report,
    Request,
    RequestOffer,
    Seller,
    Share,
    Thread,
    UserCoupon,
)


@admin.register(Profile)
class ProfileAdmin(admin.ModelAdmin):
    list_display = ("user", "zip_code", "share_radius_mi", "add_as_you_go", "setup_done")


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
