from django import forms
from django.conf import settings
from django.db import transaction
from django.contrib.auth import get_user_model
from django.contrib.auth.forms import PasswordResetForm, UserCreationForm

from django.urls import reverse
from django.utils.html import format_html

from .models import CupboardItem, FoodItem, Profile, Share, TermsAcceptance

User = get_user_model()

MAX_IMAGE_BYTES = 5 * 1024 * 1024


def check_image_size(upload):
    """Reject uploads over MAX_IMAGE_BYTES; photos of food do not need more."""
    if upload and getattr(upload, "size", 0) > MAX_IMAGE_BYTES:
        raise forms.ValidationError("That image is over 5 MB. Please pick a smaller one.")
    return upload


class SignupForm(UserCreationForm):
    first_name = forms.CharField(label="First name", max_length=40)
    email = forms.EmailField()
    zip_code = forms.CharField(label="Zip code", max_length=10, help_text="Used to find nearby shares.")
    ref = forms.CharField(required=False, widget=forms.HiddenInput)
    invite = forms.CharField(required=False, widget=forms.HiddenInput)
    accept_terms = forms.BooleanField(
        required=True,
        error_messages={
            "required": "Please tick the box to agree to the terms and confirm you are 18 or older. "
            "We can't create your account without it."
        },
    )

    class Meta(UserCreationForm.Meta):
        model = User
        fields = ("first_name", "email", "username")

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["accept_terms"].label = format_html(
            'I am 18 or older and I agree to the <a href="{}" target="_blank">Terms of Service</a>, '
            'the <a href="{}" target="_blank">Privacy Policy</a> and the '
            '<a href="{}" target="_blank">Food-Sharing Safety Notice</a>.',
            reverse("terms"), reverse("privacy"), reverse("safety"),
        )

    def clean(self):
        """In pilot mode a valid Invite is required. Checked here so a direct POST is refused too."""
        from . import services

        cleaned = super().clean()
        self.invite_obj, problem = services.lookup_invite(cleaned.get("invite"))
        if settings.PILOT_MODE and self.invite_obj is None:
            raise forms.ValidationError(problem or services.INVITE_ONLY)
        return cleaned

    @transaction.atomic
    def save(self, commit=True):
        """Create the account. Raises services.InviteError, creating nothing, if the Invite
        was used up between the page loading and the form arriving."""
        from . import services

        user = super().save(commit=commit)
        if commit:
            profile = user.profile
            profile.zip_code = self.cleaned_data["zip_code"]
            ref = (self.cleaned_data.get("ref") or "").strip()
            if ref and not settings.PILOT_MODE:
                inviter = User.objects.filter(username__iexact=ref).exclude(pk=user.pk).first()
                if inviter:
                    profile.invited_by = inviter
            profile.save(update_fields=["zip_code", "invited_by"])
            if self.invite_obj:
                services.use_invite(self.invite_obj, user)
            TermsAcceptance.record(user)
        return user


class SetupForm(forms.Form):
    items = forms.ModelMultipleChoiceField(
        queryset=FoodItem.objects.filter(is_common=True),
        widget=forms.CheckboxSelectMultiple,
        required=False,
        label="",
    )
    add_as_you_go = forms.BooleanField(
        required=False,
        initial=True,
        label="Add as you go: when a friend asks for something, offer to add it to your Cupboard",
    )


class ShareForm(forms.ModelForm):
    food_name = forms.CharField(label="What is it?", max_length=80)

    class Meta:
        model = Share
        fields = (
            "quantity",
            "expires_on",
            "photo",
            "pickup_window",
            "pickup_spot",
            "note",
            "visibility",
            "is_homemade",
            "is_opened",
        )
        labels = {
            "quantity": "How much?",
            "expires_on": "Best by",
            "pickup_window": "Pickup window",
            "pickup_spot": "Pickup spot",
            "note": "Note",
            "visibility": "Who can see it",
            "is_homemade": "Homemade (not store packaged)",
            "is_opened": "Opened or partly used",
        }
        widgets = {
            "expires_on": forms.DateInput(attrs={"type": "date"}),
            "quantity": forms.TextInput(attrs={"placeholder": "3, or half a bag"}),
            "pickup_window": forms.TextInput(attrs={"placeholder": "Weekday evenings"}),
            "pickup_spot": forms.TextInput(attrs={"placeholder": "Porch cooler, front desk"}),
            "note": forms.TextInput(attrs={"placeholder": "Allergens, how it was stored"}),
        }

    def __init__(self, *args, **kwargs):
        from . import services

        super().__init__(*args, **kwargs)
        self.pilot_rule = services.PILOT_FOOD_RULE if settings.PILOT_MODE else ""
        if settings.PILOT_MODE:
            # Homemade and opened food cannot be shared, so the options are not offered.
            del self.fields["is_homemade"], self.fields["is_opened"]
            self.fields["confirm_sealed"] = forms.BooleanField(
                required=False, label=services.PILOT_CONFIRM_LABEL
            )

    def clean_photo(self):
        return check_image_size(self.cleaned_data.get("photo"))

    def clean(self):
        from . import services

        cleaned = super().clean()
        if settings.PILOT_MODE:
            name = " ".join((cleaned.get("food_name") or "").split())
            try:
                services.check_pilot_food_rule(
                    FoodItem.objects.filter(name__iexact=name).first() if name else None,
                    # Read from the raw POST: the fields are gone, but a hand-made request may send them.
                    homemade=self.data.get("is_homemade") not in (None, "", "false", "False", "0", "off"),
                    opened=self.data.get("is_opened") not in (None, "", "false", "False", "0", "off"),
                    confirmed=bool(cleaned.get("confirm_sealed")),
                )
            except services.ShareError as exc:
                raise forms.ValidationError(str(exc))
        return cleaned

    def save(self, owner, cupboard_item=None, commit=True):
        share = super().save(commit=False)
        share.owner = owner
        share.cupboard_item = cupboard_item
        share.food_item = FoodItem.get_or_create_by_name(self.cleaned_data["food_name"])
        if commit:
            share.save()
        return share


class CupboardAddForm(forms.ModelForm):
    food_name = forms.CharField(label="What is it?", max_length=80)

    class Meta:
        model = CupboardItem
        fields = ("quantity", "expires_on")
        labels = {"quantity": "How much?", "expires_on": "Best by"}
        widgets = {"expires_on": forms.DateInput(attrs={"type": "date"})}

    def save(self, owner, commit=True):
        item = super().save(commit=False)
        item.owner = owner
        item.food_item = FoodItem.get_or_create_by_name(self.cleaned_data["food_name"])
        if commit:
            item.save()
        return item


class SettingsForm(forms.ModelForm):
    class Meta:
        model = Profile
        fields = (
            "share_radius_mi",
            "default_visibility",
            "add_as_you_go",
            "notify_requests",
            "notify_messages",
            "notify_digest",
        )
        labels = {
            "share_radius_mi": "Show shares within (miles)",
            "default_visibility": "New shares are visible to",
            "add_as_you_go": "Add as you go: offering on a request adds the food to your Cupboard",
            "notify_requests": "Someone asks for my food",
            "notify_messages": "I get a message",
            "notify_digest": "Weekly digest of the board",
        }


class ReportForm(forms.Form):
    reason = forms.ChoiceField(choices=[], label="What's wrong?")
    details = forms.CharField(max_length=300, required=False, widget=forms.Textarea(attrs={"rows": 3}), label="Details (optional)")

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        from .models import Report

        self.fields["reason"].choices = Report.Reason.choices


class ProfileForm(forms.ModelForm):
    first_name = forms.CharField(label="Display name", max_length=40)

    class Meta:
        model = Profile
        fields = ("avatar", "zip_code", "share_radius_mi", "add_as_you_go")
        labels = {
            "zip_code": "Zip code",
            "share_radius_mi": "Show shares within (miles)",
            "add_as_you_go": "Add as you go",
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        if self.instance and self.instance.pk:
            self.fields["first_name"].initial = self.instance.user.first_name

    def clean_avatar(self):
        return check_image_size(self.cleaned_data.get("avatar"))

    def save(self, commit=True):
        profile = super().save(commit=commit)
        user = profile.user
        user.first_name = self.cleaned_data["first_name"]
        if commit:
            user.save(update_fields=["first_name"])
        return profile


# Accounts anyone can sign in to with one tap on a demo instance.
DEMO_USERNAMES = ["sean", "diana", "james", "jessica", "tom"]


class MemberPasswordResetForm(PasswordResetForm):
    """Password reset by email. On a demo instance the shared demo neighbours are left out,
    so a visitor cannot take one over or lock the others out."""

    def get_users(self, email):
        users = super().get_users(email)
        if settings.DEMO_LOGIN:
            return (u for u in users if u.username not in DEMO_USERNAMES)
        return users
