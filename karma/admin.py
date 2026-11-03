from django.contrib import admin

from .models import Claim, CupboardItem, FoodItem, Friendship, KarmaEvent, Profile, Share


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
