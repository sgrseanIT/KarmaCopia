from datetime import timedelta

import pytest
from django.contrib.auth import get_user_model
from django.urls import reverse
from django.utils import timezone

from karma import services
from karma.models import (
    Claim,
    Coupon,
    CupboardItem,
    FoodItem,
    Friendship,
    KarmaEvent,
    Request,
    RequestOffer,
    Share,
    Thread,
    UserCoupon,
)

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
def test_demo_login_only_when_enabled(client, settings):
    make_user("sean")
    settings.DEMO_LOGIN = True
    resp = client.get(reverse("demo_login", args=["sean"]) + "?next=/board/")
    assert resp.status_code == 302 and resp["Location"] == "/board/"
    assert client.get(reverse("board")).status_code == 200
    assert client.get(reverse("demo_login", args=["nobody"])).status_code == 404
    client.logout()
    settings.DEMO_LOGIN = False
    assert client.get(reverse("demo_login", args=["sean"])).status_code == 404
    assert b"try the demo" not in client.get(reverse("splash")).content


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


# ---------------------------------------------------------------------------
# Requests and offers (Phase 2)
# ---------------------------------------------------------------------------


@pytest.mark.django_db
def test_request_offer_accept_creates_confirmed_share_and_thread():
    asker, helper, other = make_user("asker", karma=50), make_user("helper", karma=50), make_user("other")
    req = services.create_request(asker, "swiss cheese", "2 slices")
    assert req.food_item.name == "Swiss Cheese"

    o1 = services.offer_on_request(req, helper)
    o2 = services.offer_on_request(req, other)
    assert CupboardItem.objects.filter(owner=helper, food_item=req.food_item).exists()  # add as you go

    share = services.accept_offer(o1, asker)
    req.refresh_from_db(); o2.refresh_from_db()
    assert req.status == Request.Status.MATCHED
    assert o2.status == RequestOffer.Status.DECLINED
    assert share.owner == helper and share.request == req and share.status == Share.Status.CLAIMED
    assert share.accepted_claim.claimant == asker
    assert set(share.thread.members.values_list("user_id", flat=True)) == {asker.pk, helper.pk}

    events = services.complete_share(share, asker)
    req.refresh_from_db()
    assert req.status == Request.Status.FULFILLED
    assert {e.user_id: e.reason for e in events}[helper.pk] == KarmaEvent.Reason.REQUEST_FULFILLED
    assert KarmaEvent.score_for(helper) == 65


@pytest.mark.django_db
def test_request_guards():
    asker, helper = make_user("asker"), make_user("helper")
    req = services.create_request(asker, "Milk")
    with pytest.raises(services.ShareError):
        services.offer_on_request(req, asker)
    services.offer_on_request(req, helper)
    with pytest.raises(services.ShareError):
        services.offer_on_request(req, helper)
    offer = req.offer_by(helper)
    with pytest.raises(services.ShareError):
        services.accept_offer(offer, helper)
    services.cancel_request(req, asker)
    offer.refresh_from_db(); req.refresh_from_db()
    assert req.status == Request.Status.CANCELLED and offer.status == RequestOffer.Status.DECLINED


@pytest.mark.django_db
def test_cancelling_matched_share_reopens_request():
    asker, helper = make_user("asker"), make_user("helper")
    req = services.create_request(asker, "Rice")
    share = services.accept_offer(services.offer_on_request(req, helper), asker)
    services.cancel_share(share, helper)
    req.refresh_from_db()
    assert req.status == Request.Status.OPEN


# ---------------------------------------------------------------------------
# Messages
# ---------------------------------------------------------------------------


@pytest.mark.django_db
def test_thread_messages_and_unread_tracking():
    giver, taker, stranger = make_user("giver"), make_user("taker"), make_user("s")
    share = make_share(giver)
    services.accept_claim(services.claim_share(share, taker), giver)
    thread = share.thread
    with pytest.raises(services.ShareError):
        services.post_message(thread, stranger, "hi")
    with pytest.raises(services.ShareError):
        services.post_message(thread, giver, "   ")
    services.post_message(thread, giver, "On the porch")
    assert thread.unread_for(taker) and not thread.unread_for(giver)
    assert services.unread_thread_count(taker) == 1
    services.mark_thread_read(thread, taker)
    assert not Thread.objects.get(pk=thread.pk).unread_for(taker)


@pytest.mark.django_db
def test_thread_view_requires_membership_and_posting_works(client):
    giver, taker, stranger = make_user("giver"), make_user("taker"), make_user("s")
    share = make_share(giver)
    services.accept_claim(services.claim_share(share, taker), giver)
    thread = share.thread
    client.force_login(stranger)
    assert client.get(reverse("thread", args=[thread.pk])).status_code == 404
    client.force_login(taker)
    assert client.get(reverse("thread", args=[thread.pk])).status_code == 200
    resp = client.post(reverse("thread_post", args=[thread.pk]), {"body": "See you at 6"}, HTTP_HX_REQUEST="true")
    assert resp.status_code == 200 and b"See you at 6" in resp.content
    assert thread.messages.count() == 1


# ---------------------------------------------------------------------------
# Coupon fallback and Promotions
# ---------------------------------------------------------------------------


@pytest.mark.django_db
def test_request_with_no_offers_unlocks_best_coupon_once(client):
    asker = make_user("asker", karma=200)
    Coupon.objects.create(grocer="A", title="$10 off", min_karma=250)
    best = Coupon.objects.create(grocer="B", title="15% off", min_karma=150)
    Coupon.objects.create(grocer="C", title="$5 off", min_karma=0)
    req = services.create_request(asker, "Saffron")
    client.force_login(asker)
    resp = client.get(reverse("request_detail", args=[req.pk]))
    assert resp.context["coupon"].coupon == best
    assert UserCoupon.objects.filter(user=asker).count() == 1
    client.get(reverse("request_detail", args=[req.pk]))
    assert UserCoupon.objects.filter(user=asker).count() == 1  # not granted twice


@pytest.mark.django_db
def test_request_detail_prefers_alternatives_over_coupon(client):
    asker, nb = make_user("asker", karma=100), make_user("nb")
    Coupon.objects.create(grocer="C", title="$5 off", min_karma=0)
    make_share(nb, "Flour")
    req = services.create_request(asker, "Flour")
    client.force_login(asker)
    resp = client.get(reverse("request_detail", args=[req.pk]))
    assert len(resp.context["alternatives"]) == 1
    assert resp.context["coupon"] is None
    assert not UserCoupon.objects.filter(user=asker).exists()


@pytest.mark.django_db
def test_taking_a_gone_share_redirects_to_fallback(client):
    giver, first, second = make_user("giver"), make_user("first"), make_user("second", karma=10)
    Coupon.objects.create(grocer="C", title="$5 off", min_karma=0)
    share = make_share(giver)
    services.accept_claim(services.claim_share(share, first), giver)
    client.force_login(second)
    resp = client.post(reverse("share_action", args=[share.pk, "take"]))
    assert resp["Location"] == reverse("share_gone", args=[share.pk])
    resp = client.get(resp["Location"])
    assert resp.status_code == 200 and resp.context["coupon"] is not None
    client.get(reverse("share_gone", args=[share.pk]))
    assert UserCoupon.objects.filter(user=second).count() == 1


@pytest.mark.django_db
def test_promotions_claim_respects_karma(client):
    me = make_user("me", karma=100)
    cheap = Coupon.objects.create(grocer="C", title="$5 off", min_karma=0)
    pricey = Coupon.objects.create(grocer="W", title="$10 off", min_karma=250)
    client.force_login(me)
    client.post(reverse("promotion_claim", args=[cheap.pk]))
    client.post(reverse("promotion_claim", args=[pricey.pk]))
    held = set(UserCoupon.objects.filter(user=me).values_list("coupon_id", flat=True))
    assert held == {cheap.pk}
    resp = client.get(reverse("promotions"))
    assert [c.pk for c in resp.context["locked"]] == [pricey.pk]


@pytest.mark.django_db
def test_ask_bar_creates_request_and_inbox_badge_counts_offers(client):
    asker, helper = make_user("asker"), make_user("helper")
    client.force_login(asker)
    resp = client.post(reverse("request_create"), {"food_name": "Lemons", "quantity": "2"})
    req = Request.objects.get()
    assert resp["Location"] == reverse("request_detail", args=[req.pk])
    services.offer_on_request(req, helper)
    badge = client.get(reverse("inbox_badge"))
    assert b">1<" in badge.content
