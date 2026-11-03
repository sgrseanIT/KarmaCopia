from datetime import timedelta

import pytest
from django.contrib.auth import get_user_model
from django.urls import reverse
from django.utils import timezone

from karma import services
from karma.models import Claim, CupboardItem, FoodItem, Friendship, KarmaEvent, Share

User = get_user_model()


# ---------------------------------------------------------------------------
# helpers
# ---------------------------------------------------------------------------


def make_user(name, zip_code="94501", karma=0, setup_done=True):
    user = User.objects.create_user(username=name, password="pw", first_name=name.title())
    p = user.profile
    p.zip_code = zip_code
    p.setup_done = setup_done
    p.save()
    if karma:
        KarmaEvent.award(user, KarmaEvent.Reason.SEED, delta=karma)
    return user


def make_share(owner, name="Tomatoes", days=3, **kwargs):
    food = FoodItem.get_or_create_by_name(name)
    return Share.objects.create(
        owner=owner, food_item=food, quantity="3",
        expires_on=timezone.localdate() + timedelta(days=days), **kwargs,
    )


# ---------------------------------------------------------------------------
# Karma rules
# ---------------------------------------------------------------------------


@pytest.mark.django_db
def test_score_is_sum_of_ledger():
    u = make_user("a", karma=20)
    KarmaEvent.award(u, KarmaEvent.Reason.SHARE_GIVEN)
    assert KarmaEvent.score_for(u) == 30


@pytest.mark.django_db
def test_negative_award_never_goes_below_zero():
    u = make_user("a", karma=3)
    event = KarmaEvent.award(u, KarmaEvent.Reason.SHARE_TAKEN)
    assert event.delta == -3
    assert KarmaEvent.score_for(u) == 0
    event = KarmaEvent.award(u, KarmaEvent.Reason.SHARE_TAKEN)
    assert event.delta == 0


def test_how_to_earn_lists_only_positive_rules():
    labels = dict(KarmaEvent.how_to_earn())
    assert all(points > 0 for points in labels.values())
    assert "Shared food with someone" in labels


# ---------------------------------------------------------------------------
# Share and claim state machine
# ---------------------------------------------------------------------------


@pytest.mark.django_db
def test_full_share_loop_awards_karma():
    giver = make_user("giver", karma=100)
    taker = make_user("taker", karma=50)
    other = make_user("other")
    food = FoodItem.get_or_create_by_name("Spinach")
    cupboard = CupboardItem.objects.create(owner=giver, food_item=food)
    share = make_share(giver, "Spinach", cupboard_item=cupboard)

    c1 = services.claim_share(share, taker)
    c2 = services.claim_share(share, other)
    assert share.interested_count == 2

    services.accept_claim(c1, giver)
    share.refresh_from_db(); c2.refresh_from_db()
    assert share.status == Share.Status.CLAIMED
    assert c2.status == Claim.Status.DECLINED

    events = services.complete_share(share, taker)
    share.refresh_from_db()
    assert share.status == Share.Status.COMPLETED
    assert {e.user_id: e.delta for e in events} == {giver.pk: 10, taker.pk: -5}
    assert KarmaEvent.score_for(giver) == 110
    assert KarmaEvent.score_for(taker) == 45
    assert not CupboardItem.objects.filter(pk=cupboard.pk).exists()
    assert giver.profile.completed_share_count == 1


@pytest.mark.django_db
def test_owner_cannot_claim_own_share():
    giver = make_user("giver")
    share = make_share(giver)
    with pytest.raises(services.ShareError):
        services.claim_share(share, giver)


@pytest.mark.django_db
def test_duplicate_claim_rejected_and_withdraw_allows_reclaim():
    giver, taker = make_user("giver"), make_user("taker")
    share = make_share(giver)
    services.claim_share(share, taker)
    with pytest.raises(services.ShareError):
        services.claim_share(share, taker)
    services.withdraw_claim(share, taker)
    services.claim_share(share, taker)
    assert share.claims.filter(status=Claim.Status.PENDING).count() == 1


@pytest.mark.django_db
def test_withdraw_after_accept_reopens_share():
    giver, taker = make_user("giver"), make_user("taker")
    share = make_share(giver)
    claim = services.claim_share(share, taker)
    services.accept_claim(claim, giver)
    services.withdraw_claim(share, taker)
    share.refresh_from_db()
    assert share.status == Share.Status.OPEN
    assert share.accepted_claim is None


@pytest.mark.django_db
def test_only_owner_can_accept_and_cancel():
    giver, taker, stranger = make_user("giver"), make_user("taker"), make_user("s")
    share = make_share(giver)
    claim = services.claim_share(share, taker)
    with pytest.raises(services.ShareError):
        services.accept_claim(claim, stranger)
    with pytest.raises(services.ShareError):
        services.cancel_share(share, stranger)
    services.cancel_share(share, giver)
    share.refresh_from_db(); claim.refresh_from_db()
    assert share.status == Share.Status.CANCELLED
    assert claim.status == Claim.Status.DECLINED


@pytest.mark.django_db
def test_complete_requires_accepted_claim():
    giver, taker = make_user("giver"), make_user("taker")
    share = make_share(giver)
    services.claim_share(share, taker)
    with pytest.raises(services.ShareError):
        services.complete_share(share, giver)


# ---------------------------------------------------------------------------
# Board visibility
# ---------------------------------------------------------------------------


@pytest.mark.django_db
def test_board_shows_neighbourhood_hides_friends_only_and_far_away(client):
    me = make_user("me", zip_code="94501")
    neighbour = make_user("nb", zip_code="94501")
    friend = make_user("fr", zip_code="99999")
    far = make_user("far", zip_code="10001")
    Friendship.connect(me, friend)

    visible = make_share(neighbour, "Garlic")
    friends_only_from_stranger = make_share(neighbour, "Eggs", visibility=Share.Visibility.FRIENDS)
    friends_only_from_friend = make_share(friend, "Milk", visibility=Share.Visibility.FRIENDS)
    too_far = make_share(far, "Bread")

    client.force_login(me)
    resp = client.get(reverse("board"))
    ids = {s.pk for s in resp.context["shares"]}
    assert ids == {visible.pk, friends_only_from_friend.pk}
    assert friends_only_from_stranger.pk not in ids and too_far.pk not in ids


@pytest.mark.django_db
def test_board_sorted_expiring_first_and_filters(client):
    me = make_user("me")
    nb = make_user("nb")
    later = make_share(nb, "Flour", days=30)
    soon = make_share(nb, "Spinach", days=1)
    mine = make_share(me, "Eggs", days=10)
    client.force_login(me)

    resp = client.get(reverse("board"))
    assert [s.pk for s in resp.context["shares"]] == [soon.pk, mine.pk, later.pk]

    resp = client.get(reverse("board") + "?f=expiring")
    assert [s.pk for s in resp.context["shares"]] == [soon.pk]

    resp = client.get(reverse("board") + "?f=mine")
    assert [s.pk for s in resp.context["shares"]] == [mine.pk]


# ---------------------------------------------------------------------------
# Views
# ---------------------------------------------------------------------------


@pytest.mark.django_db
def test_anonymous_sees_splash_and_is_redirected_from_app(client):
    assert client.get(reverse("splash")).status_code == 200
    resp = client.get(reverse("board"))
    assert resp.status_code == 302 and reverse("login") in resp["Location"]


@pytest.mark.django_db
def test_signup_creates_profile_and_goes_to_setup(client):
    resp = client.post(reverse("signup"), {
        "first_name": "Tom", "email": "tom@example.com", "username": "tom", "zip_code": "94501",
        "password1": "a-strong-passw0rd", "password2": "a-strong-passw0rd",
    })
    assert resp.status_code == 302 and resp["Location"] == reverse("setup")
    user = User.objects.get(username="tom")
    assert user.profile.zip_code == "94501"


@pytest.mark.django_db
def test_setup_adds_cupboard_items(client):
    me = make_user("me", setup_done=False)
    flour = FoodItem.objects.create(name="Flour", is_common=True)
    client.force_login(me)
    assert client.get(reverse("board"))["Location"] == reverse("setup")
    resp = client.post(reverse("setup"), {"items": [flour.pk], "add_as_you_go": "on"})
    assert resp.status_code == 302
    assert CupboardItem.objects.filter(owner=me, food_item=flour).exists()
    me.profile.refresh_from_db()
    assert me.profile.setup_done


@pytest.mark.django_db
def test_take_it_then_accept_via_views(client):
    giver, taker = make_user("giver", karma=10), make_user("taker")
    share = make_share(giver)
    client.force_login(taker)
    resp = client.post(reverse("share_action", args=[share.pk, "take"]), {"next": "/board/"})
    assert resp.status_code == 302
    claim = share.claims.get()
    client.force_login(giver)
    client.post(reverse("share_action", args=[share.pk, "accept"]), {"claim": claim.pk})
    share.refresh_from_db()
    assert share.status == Share.Status.CLAIMED
    resp = client.post(reverse("share_action", args=[share.pk, "complete"]), follow=True)
    texts = [m.message for m in resp.context["messages"]]
    assert "+10 Karma" in texts


@pytest.mark.django_db
def test_share_detail_partial_for_htmx_and_page_otherwise(client):
    giver, me = make_user("giver"), make_user("me")
    share = make_share(giver)
    client.force_login(me)
    page = client.get(reverse("share_detail", args=[share.pk]))
    assert b"<html" in page.content and b"Take it" in page.content
    partial = client.get(reverse("share_detail", args=[share.pk]), HTTP_HX_REQUEST="true")
    assert b"<html" not in partial.content and b"Take it" in partial.content


@pytest.mark.django_db
def test_share_create_from_cupboard_links_item(client):
    me = make_user("me")
    food = FoodItem.get_or_create_by_name("Flour")
    item = CupboardItem.objects.create(owner=me, food_item=food, quantity="1 bag")
    client.force_login(me)
    resp = client.post(reverse("share_create"), {
        "food_name": "Flour", "quantity": "1 bag", "visibility": "neighbourhood", "cupboard_item": item.pk,
    })
    assert resp.status_code == 302
    share = Share.objects.get()
    assert share.cupboard_item_id == item.pk and share.food_item_id == food.pk


@pytest.mark.django_db
@pytest.mark.parametrize(
    "name", ["board", "cupboard", "inbox", "me", "karma", "sellers", "foodbanks", "promotions", "network", "settings"]
)
def test_app_pages_render_for_logged_in_user(client, name):
    client.force_login(make_user("me"))
    resp = client.get(reverse(name))
    assert resp.status_code == 200
    assert b"Karmacopia" in resp.content
