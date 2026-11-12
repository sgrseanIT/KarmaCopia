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
    Donation,
    FoodBank,
    FoodItem,
    FriendRequest,
    Friendship,
    KarmaEvent,
    Report,
    Request,
    RequestOffer,
    Seller,
    Share,
    Thread,
    UserCoupon,
)

User = get_user_model()


# ---------------------------------------------------------------------------
# helpers
# ---------------------------------------------------------------------------


@pytest.fixture(autouse=True)
def _fresh_cache():
    """Rate limits live in the cache; one test's sign-ups must not throttle the next."""
    from django.core.cache import cache

    cache.clear()
    yield
    cache.clear()


SIGNUP = {
    "first_name": "Tom", "email": "tom@example.com", "username": "tom", "zip_code": "80516",
    "password1": "a-strong-passw0rd", "password2": "a-strong-passw0rd", "accept_terms": "on",
}


def make_user(name, zip_code="94501", karma=0, setup_done=True, accepted_terms=True):
    from karma.models import TermsAcceptance

    user = User.objects.create_user(
        username=name, password="pw", first_name=name.title(), email=f"{name}@example.com"
    )
    if accepted_terms:
        TermsAcceptance.record(user)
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
def test_home_is_public_and_leads_to_the_sign_in_screen(client, settings):
    settings.DEMO_LOGIN = False
    settings.CONTACT_EMAIL = ""
    resp = client.get("/")
    assert resp.status_code == 200
    html = resp.content.decode()
    assert "Bring food back to the community" in html
    assert "community back to food" in html
    assert f'href="{reverse("splash")}"' in html and f'href="{reverse("login")}"' in html
    # Karma rules on the page come from the ledger's own point values.
    assert "+10" in html and "-5" in html and "+20" in html
    assert "/demo/" not in html and "mailto:" not in html


@pytest.mark.django_db
def test_home_offers_demo_neighbours_and_founder_contact_when_configured(client, settings):
    settings.DEMO_LOGIN = True
    settings.CONTACT_EMAIL = "founder@example.com"
    make_user("diana")
    html = client.get(reverse("home")).content.decode()
    assert "/demo/diana/" in html
    assert "mailto:founder@example.com" in html


@pytest.mark.django_db
def test_home_sends_signed_in_users_to_the_board(client):
    client.force_login(make_user("sean"))
    resp = client.get(reverse("home"))
    assert resp.status_code == 302 and resp["Location"] == reverse("board")


@pytest.mark.django_db
def test_anonymous_sees_splash_and_is_redirected_from_app(client):
    assert client.get(reverse("splash")).status_code == 200
    resp = client.get(reverse("board"))
    assert resp.status_code == 302 and reverse("login") in resp["Location"]


@pytest.mark.django_db
def test_signup_creates_profile_and_goes_to_setup(client):
    resp = client.post(reverse("signup"), {
        "first_name": "Tom", "email": "tom@example.com", "username": "tom", "zip_code": "94501",
        "password1": "a-strong-passw0rd", "password2": "a-strong-passw0rd", "accept_terms": "on",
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


# ---------------------------------------------------------------------------
# Phase 3: sellers, food banks, friends, invites, settings, reports
# ---------------------------------------------------------------------------


@pytest.mark.django_db
def test_sellers_list_filters_and_storefront_renders(client):
    me = make_user("me")
    s = Seller.objects.create(name="Alia's Cupcakes", slug="alias", blurb="Cupcakes", category="Bakery", zip_code="94501", rating=4, rating_count=3)
    s.products.create(name="Raspberry", price=15, unit="dozen")
    Seller.objects.create(name="Pickle Pete", slug="pete", blurb="Pickles", category="Preserves", zip_code="94501")
    client.force_login(me)
    resp = client.get(reverse("sellers") + "?q=cupcake")
    assert [x.slug for x in resp.context["sellers"]] == ["alias"]
    resp = client.get(reverse("seller_detail", args=["alias"]))
    assert resp.status_code == 200 and b"$15 / dozen" in resp.content


@pytest.mark.django_db
def test_donation_awards_karma_once_per_bank_per_day(client):
    me = make_user("me", karma=10)
    bank = FoodBank.objects.create(name="Bank", slug="bank", address="1 St", zip_code="94501", needs="Rice, Beans")
    client.force_login(me)
    client.post(reverse("donate", args=["bank"]), {"note": "rice"})
    client.post(reverse("donate", args=["bank"]), {"note": "beans"})
    assert Donation.objects.filter(user=me).count() == 2
    assert KarmaEvent.score_for(me) == 30
    resp = client.get(reverse("foodbanks"))
    assert b"Rice" in resp.content and b"Log another" in resp.content


@pytest.mark.django_db
def test_expired_share_offers_donation_and_donating_closes_it(client):
    me = make_user("me")
    bank = FoodBank.objects.create(name="Bank", slug="bank", address="1 St", zip_code="94501")
    share = make_share(me, "Bread", days=-1)
    client.force_login(me)
    resp = client.get(reverse("share_detail", args=[share.pk]))
    assert resp.context["nearest_bank"] == bank and b"Donate it instead" in resp.content
    client.post(reverse("donate", args=["bank"]), {"share": share.pk})
    share.refresh_from_db()
    assert share.status == Share.Status.CANCELLED


@pytest.mark.django_db
def test_friend_request_flow_and_crossing_requests():
    a, b, c = make_user("a"), make_user("b"), make_user("c")
    req = services.send_friend_request(a, b)
    with pytest.raises(services.ShareError):
        services.send_friend_request(a, b)
    with pytest.raises(services.ShareError):
        services.accept_friend_request(req, a)
    services.accept_friend_request(req, b)
    assert b.pk in Friendship.friend_ids(a)
    with pytest.raises(services.ShareError):
        services.send_friend_request(a, b)  # already friends
    # c asks a, then a asks c: resolves to friendship without a duplicate.
    services.send_friend_request(c, a)
    services.send_friend_request(a, c)
    assert c.pk in Friendship.friend_ids(a)
    assert FriendRequest.objects.filter(from_user=a, to_user=c).count() == 0
    services.unfriend(a, c)
    assert c.pk not in Friendship.friend_ids(a)


@pytest.mark.django_db
def test_network_page_search_and_actions(client):
    me, other = make_user("me"), make_user("pat")
    client.force_login(me)
    resp = client.get(reverse("network") + "?q=pat")
    assert [u.pk for u in resp.context["results"]] == [other.pk]
    client.post(reverse("network_action", args=["add"]), {"user": other.pk})
    req = FriendRequest.objects.get(from_user=me, to_user=other)
    client.force_login(other)
    client.post(reverse("network_action", args=["accept"]), {"request": req.pk})
    assert me.pk in Friendship.friend_ids(other)
    resp = client.get(reverse("network"))
    assert b"Your friends (1)" in resp.content


@pytest.mark.django_db
def test_invite_link_rewards_inviter_after_setup(client):
    inviter = make_user("inviter", karma=10)
    resp = client.get(reverse("signup") + "?ref=inviter")
    assert b"invited you" in resp.content
    client.post(reverse("signup"), {
        "first_name": "New", "email": "new@example.com", "username": "newbie", "zip_code": "94501",
        "password1": "a-strong-passw0rd", "password2": "a-strong-passw0rd", "ref": "inviter",
        "accept_terms": "on",
    })
    assert KarmaEvent.score_for(inviter) == 10  # not yet
    client.post(reverse("setup"), {"add_as_you_go": "on"})
    assert KarmaEvent.score_for(inviter) == 15
    newbie = User.objects.get(username="newbie")
    assert inviter.pk in Friendship.friend_ids(newbie)
    client.post(reverse("setup"), {"add_as_you_go": "on"})
    assert KarmaEvent.score_for(inviter) == 15  # rewarded once


@pytest.mark.django_db
def test_settings_save_and_default_visibility_applies(client):
    me = make_user("me")
    client.force_login(me)
    resp = client.post(reverse("settings"), {
        "share_radius_mi": 2, "default_visibility": "friends", "add_as_you_go": "on",
        "notify_requests": "on",
    })
    assert resp.status_code == 302
    me.profile.refresh_from_db()
    assert me.profile.share_radius_mi == 2 and me.profile.default_visibility == "friends"
    assert me.profile.notify_messages is False
    resp = client.get(reverse("share_create"))
    assert resp.context["form"].initial["visibility"] == "friends"


@pytest.mark.django_db
def test_report_share(client):
    giver, me = make_user("giver"), make_user("me")
    share = make_share(giver)
    client.force_login(me)
    resp = client.get(reverse("share_detail", args=[share.pk]))
    assert b"Report this item" in resp.content
    client.post(reverse("share_report", args=[share.pk]), {"reason": "unsafe", "details": "mould"})
    report = Report.objects.get()
    assert report.reported_user == giver and report.reason == "unsafe"
    client.force_login(giver)
    resp = client.get(reverse("share_detail", args=[share.pk]))
    assert b"Report this item" not in resp.content


# ---------------------------------------------------------------------------
# Phase 4: impact figures and error pages
# ---------------------------------------------------------------------------


@pytest.mark.django_db
def test_impact_counts_and_estimates(client):
    from karma import impact

    giver, taker = make_user("giver"), make_user("taker")
    share = make_share(giver)
    services.accept_claim(services.claim_share(share, taker), giver)
    services.complete_share(share, giver)
    bank = FoodBank.objects.create(name="Bank", slug="bank", address="1 St")
    services.record_donation(giver, bank)

    mine = impact.for_user(giver)
    assert (mine.given, mine.taken, mine.donations) == (1, 0, 1)
    assert mine.pounds == impact.LB_PER_SHARE + impact.LB_PER_DONATION
    assert mine.meals == round(mine.pounds * impact.MEALS_PER_LB)
    theirs = impact.for_user(taker)
    assert (theirs.given, theirs.taken) == (0, 1)
    hood = impact.for_neighbourhood(30)
    assert hood.given == 1 and hood.donations == 1
    assert [g["owner__username"] for g in impact.top_givers()] == ["giver"]

    client.force_login(giver)
    resp = client.get(reverse("me"))
    assert b"Your impact" in resp.content and b"Top givers" in resp.content


@pytest.mark.django_db
def test_branded_404_page(client):
    client.force_login(make_user("me"))
    resp = client.get("/no-such-page/")
    assert resp.status_code == 404
    assert b"Back to the Karma Board" in resp.content


# ---------------------------------------------------------------------------
# Admin hardening
# ---------------------------------------------------------------------------


@pytest.mark.django_db
def test_demo_login_refuses_staff_and_hides_them_from_splash(client, settings):
    settings.DEMO_LOGIN = True
    sean = make_user("sean")
    sean.is_staff = sean.is_superuser = True
    sean.save()
    make_user("diana")
    assert client.get(reverse("demo_login", args=["sean"])).status_code == 404
    resp = client.get(reverse("splash"))
    assert b"/demo/diana/" in resp.content and b"/demo/sean/" not in resp.content


@pytest.mark.django_db
def test_ensure_admin_creates_admin_and_demotes_demo_users(tmp_path):
    from io import StringIO

    from django.core.management import call_command

    sean = make_user("sean")
    sean.is_staff = sean.is_superuser = True
    sean.save()
    pw_file = tmp_path / "admin.txt"
    out = StringIO()
    call_command("ensure_admin", password_file=str(pw_file), stdout=out)
    sean.refresh_from_db()
    assert not sean.is_staff and not sean.is_superuser
    admin = User.objects.get(username="admin")
    assert admin.is_staff and admin.is_superuser
    password = pw_file.read_text().strip()
    assert len(password) >= 20 and admin.check_password(password)
    assert password not in out.getvalue()
    # Second run keeps the password unless rotated.
    call_command("ensure_admin", password_file=str(pw_file), stdout=StringIO())
    assert admin.check_password(pw_file.read_text().strip())
    call_command("ensure_admin", password_file=str(pw_file), rotate=True, stdout=StringIO())
    admin.refresh_from_db()
    assert not admin.check_password(password)


# ---------------------------------------------------------------------------
# Hardening: redirects, upload size, rate limits
# ---------------------------------------------------------------------------


@pytest.mark.django_db
@pytest.mark.parametrize("nxt,expected", [
    ("/cupboard/", "/cupboard/"),
    ("//evil.example/x", "/board/"),
    ("https://evil.example/", "/board/"),
    ("javascript:alert(1)", "/board/"),
    ("", "/board/"),
])
def test_next_parameter_cannot_leave_the_site(client, nxt, expected):
    me = make_user("me")
    share = make_share(make_user("giver"))
    client.force_login(me)
    resp = client.post(reverse("share_action", args=[share.pk, "take"]), {"next": nxt})
    assert resp["Location"] == expected


@pytest.mark.django_db
def test_oversized_photo_is_rejected(client):
    from django.core.files.uploadedfile import SimpleUploadedFile

    me = make_user("me")
    client.force_login(me)
    import os
    from io import BytesIO

    from PIL import Image

    # Random pixels do not compress, so a 1500 x 1500 PNG lands well over 5 MB.
    buf = BytesIO()
    Image.frombytes("RGB", (1500, 1500), os.urandom(1500 * 1500 * 3)).save(buf, "PNG")
    assert buf.tell() > 5 * 1024 * 1024
    big = SimpleUploadedFile("big.png", buf.getvalue(), content_type="image/png")
    resp = client.post(reverse("share_create"), {"food_name": "Flour", "visibility": "neighbourhood", "photo": big})
    assert resp.status_code == 200
    assert "over 5 MB" in str(resp.context["form"].errors)
    assert Share.objects.count() == 0


@pytest.mark.django_db
def test_signup_is_rate_limited(client, settings):
    from django.core.cache import cache

    cache.clear()
    data = {"first_name": "A", "email": "a@example.com", "username": "u", "zip_code": "94501",
            "password1": "x", "password2": "y"}  # invalid on purpose: no accounts created
    for i in range(10):
        assert client.post(reverse("signup"), data).status_code == 200
    resp = client.post(reverse("signup"), data)
    assert resp.status_code == 429 and resp["Retry-After"]
    assert client.get(reverse("signup")).status_code == 200  # GET is not throttled
    cache.clear()


@pytest.mark.django_db
def test_login_is_rate_limited_and_cloudflare_ip_is_used(client):
    from django.core.cache import cache

    cache.clear()
    bad = {"username": "nobody", "password": "wrong"}
    for _ in range(20):
        assert client.post(reverse("login"), bad, HTTP_CF_CONNECTING_IP="203.0.113.5").status_code == 200
    assert client.post(reverse("login"), bad, HTTP_CF_CONNECTING_IP="203.0.113.5").status_code == 429
    # A different client is unaffected.
    assert client.post(reverse("login"), bad, HTTP_CF_CONNECTING_IP="203.0.113.6").status_code == 200
    cache.clear()


# ---------------------------------------------------------------------------
# Households
# ---------------------------------------------------------------------------


@pytest.mark.django_db
def test_signup_starts_a_household(client):
    client.post(reverse("signup"), {
        "first_name": "Tom", "email": "tom@example.com", "username": "tom", "zip_code": "80516",
        "password1": "a-strong-passw0rd", "password2": "a-strong-passw0rd", "accept_terms": "on",
    })
    tom = User.objects.get(username="tom")
    assert [p.user for p in tom.profile.household.members.all()] == [tom]


@pytest.mark.django_db
def test_each_new_karmacopian_gets_a_household_of_their_own():
    a, b = make_user("a"), make_user("b")
    assert a.profile.household_id and b.profile.household_id
    assert a.profile.household_id != b.profile.household_id


@pytest.mark.django_db
def test_settings_lists_the_members_of_my_household(client):
    from karma.models import Household

    me, partner, stranger = make_user("me"), make_user("partner"), make_user("stranger")
    old = partner.profile.household
    partner.profile.household = me.profile.household
    partner.profile.save()
    # A household nobody belongs to any more does not linger.
    assert not Household.objects.filter(pk=old.pk).exists()

    client.force_login(me)
    resp = client.get(reverse("settings"))
    assert [p.user for p in resp.context["household_members"]] == [me, partner]
    body = resp.content.decode()
    assert "Partner" in body and "Stranger" not in body


@pytest.mark.django_db
def test_household_is_removed_with_its_last_member():
    from karma.models import Household

    solo = make_user("solo")
    household_pk = solo.profile.household_id
    solo.delete()
    assert not Household.objects.filter(pk=household_pk).exists()


@pytest.mark.django_db
def test_karma_stays_personal_within_a_household():
    me, partner = make_user("me", karma=40), make_user("partner", karma=5)
    partner.profile.household = me.profile.household
    partner.profile.save()
    assert KarmaEvent.score_for(me) == 40 and KarmaEvent.score_for(partner) == 5


@pytest.mark.django_db
def test_founder_can_move_a_member_between_households_in_the_admin(client):
    admin = User.objects.create_superuser("boss", password="pw")
    me, partner = make_user("me"), make_user("partner")
    client.force_login(admin)
    assert client.get("/admin/karma/household/").status_code == 200
    url = f"/admin/karma/profile/{partner.profile.pk}/change/"
    form = client.get(url).context["adminform"].form
    data = {k: v for k, v in form.initial.items() if v not in (None, False)}
    data.update({"user": partner.pk, "household": me.profile.household_id, "avatar": ""})
    resp = client.post(url, data)
    assert resp.status_code == 302, resp.context["adminform"].form.errors
    partner.profile.refresh_from_db()
    assert partner.profile.household_id == me.profile.household_id


@pytest.mark.django_db(transaction=True)
def test_migration_gives_every_existing_user_one_household_and_keeps_karma():
    from django.db import connection
    from django.db.migrations.executor import MigrationExecutor

    before = [("karma", "0003_sellers_foodbanks_friends")]
    executor = MigrationExecutor(connection)
    latest = executor.loader.graph.leaf_nodes("karma")
    try:
        executor.migrate(before)
        old = executor.loader.project_state(before).apps
        OldUser, OldProfile = old.get_model("auth", "User"), old.get_model("karma", "Profile")
        OldKarma = old.get_model("karma", "KarmaEvent")
        for name in ("ann", "bob"):
            user = OldUser.objects.create(username=name)
            OldProfile.objects.create(user=user)
            OldKarma.objects.create(user=user, delta=30, reason="seed")

        executor = MigrationExecutor(connection)
        executor.migrate(latest)
        ann, bob = User.objects.get(username="ann"), User.objects.get(username="bob")
        assert ann.profile.household_id and bob.profile.household_id
        assert ann.profile.household_id != bob.profile.household_id
        assert KarmaEvent.score_for(ann) == 30 and KarmaEvent.score_for(bob) == 30
    finally:
        User.objects.filter(username__in=["ann", "bob"]).delete()
        MigrationExecutor(connection).migrate(latest)


def join_household(member, of):
    member.profile.household = of.profile.household
    member.profile.save()


@pytest.mark.django_db
def test_same_household_cannot_claim_or_offer():
    me, partner, neighbour = make_user("me"), make_user("partner"), make_user("nb")
    join_household(partner, of=me)
    share = make_share(me, "Garlic")
    with pytest.raises(services.ShareError, match="own household"):
        services.claim_share(share, partner)
    req = services.create_request(me, "Milk")
    with pytest.raises(services.ShareError, match="own household"):
        services.offer_on_request(req, partner)
    assert not share.claims.exists() and not req.offers.exists()
    # Between different Households nothing changes.
    assert services.claim_share(share, neighbour).status == Claim.Status.PENDING
    assert services.offer_on_request(req, neighbour).status == RequestOffer.Status.PENDING


@pytest.mark.django_db
def test_household_share_is_marked_ours_without_take_it(client):
    me, partner, neighbour = make_user("me"), make_user("partner"), make_user("nb")
    join_household(partner, of=me)
    # Friends-only and far away, but still ours.
    partner.profile.zip_code = "10001"
    partner.profile.save()
    ours = make_share(partner, "Garlic", visibility=Share.Visibility.FRIENDS)
    theirs = make_share(neighbour, "Eggs")
    client.force_login(me)

    resp = client.get(reverse("board"))
    by_pk = {s.pk: s for s in resp.context["shares"]}
    assert by_pk[ours.pk].is_ours and not by_pk[theirs.pk].is_ours
    assert "Ours" in resp.content.decode()

    body = client.get(reverse("share_detail", args=[ours.pk])).content.decode()
    assert "Take it" not in body and "your household" in body
    assert "Take it" in client.get(reverse("share_detail", args=[theirs.pk])).content.decode()

    # The view cannot be used to get round it either.
    client.post(reverse("share_action", args=[ours.pk, "take"]))
    assert not ours.claims.exists()


@pytest.mark.django_db
def test_household_requests_are_not_offered_for_help(client):
    me, partner, neighbour = make_user("me"), make_user("partner"), make_user("nb")
    join_household(partner, of=me)
    ours = services.create_request(partner, "Milk")
    theirs = services.create_request(neighbour, "Bread")
    client.force_login(me)
    resp = client.get(reverse("inbox"))
    assert [r.pk for r in resp.context["neighbour_requests"]] == [theirs.pk]
    assert client.get(reverse("board")).context["neighbour_requests"] == 1
    body = client.get(reverse("request_detail", args=[ours.pk])).content.decode()
    assert "I have some" not in body and "your household" in body


@pytest.mark.django_db
def test_household_shares_are_not_suggested_as_alternatives():
    me, partner, neighbour = make_user("me"), make_user("partner"), make_user("nb")
    join_household(partner, of=me)
    make_share(partner, "Milk")
    theirs = make_share(neighbour, "Milk")
    food = FoodItem.objects.get(name="Milk")
    assert [s.pk for s in services.alternatives_for(food, me)] == [theirs.pk]


# ---------------------------------------------------------------------------
# Food catalog seed
# ---------------------------------------------------------------------------


@pytest.mark.django_db
def test_seed_catalog_loads_only_the_food_catalog_and_is_repeatable(client):
    from django.core.management import call_command

    from karma.models import Product

    call_command("seed_catalog", verbosity=0)
    first = list(FoodItem.objects.values_list("pk", "name", "category", "image", "is_common"))
    assert first and FoodItem.objects.filter(is_common=True).exists()
    for model in (User, Share, Seller, Product, FoodBank, Coupon):
        assert not model.objects.exists()

    call_command("seed_catalog", verbosity=0)
    assert list(FoodItem.objects.values_list("pk", "name", "category", "image", "is_common")) == first

    # A new sign-up on a catalog-only database gets the Setup checklist.
    client.force_login(make_user("newbie", setup_done=False))
    body = client.get(reverse("setup")).content.decode()
    assert "Flour" in body and "Olive Oil" in body


@pytest.mark.django_db
def test_seed_demo_still_builds_the_demo_neighbourhood(settings, tmp_path):
    from django.core.management import call_command

    settings.MEDIA_ROOT = tmp_path
    call_command("seed_demo", stdout=open(tmp_path / "out.txt", "w"))
    assert set(User.objects.values_list("username", flat=True)) == {"sean", "diana", "james", "jessica", "tom"}
    assert FoodItem.objects.filter(is_common=True).count() == 14
    assert Share.objects.filter(status=Share.Status.OPEN).count() == 8
    assert Seller.objects.count() == 4 and FoodBank.objects.count() == 4 and Coupon.objects.count() == 4
    assert KarmaEvent.score_for(User.objects.get(username="sean")) == 281


# ---------------------------------------------------------------------------
# Pilot mode
# ---------------------------------------------------------------------------


@pytest.fixture
def pilot(settings):
    settings.PILOT_MODE = True
    settings.DEMO_LOGIN = False
    return settings


@pytest.mark.django_db
def test_pilot_mode_is_off_by_default(settings):
    assert settings.PILOT_MODE is False


@pytest.mark.django_db
def test_pilot_root_opens_on_sign_in_not_the_investor_homepage(client, pilot):
    for name in ("home", "splash"):
        resp = client.get(reverse(name))
        assert resp.status_code == 302 and resp["Location"] == reverse("login")
    body = client.get(reverse("login")).content.decode()
    assert "Welcome back" in body and "Bring food back" not in body


@pytest.mark.django_db
def test_pilot_never_offers_the_demo_login(client, pilot):
    make_user("sean")
    # Even if the two settings were forced on together after start-up.
    pilot.DEMO_LOGIN = True
    assert client.get(reverse("demo_login", args=["sean"])).status_code == 404


@pytest.mark.django_db
def test_pilot_drawer_leaves_out_empty_sellers_and_food_banks(client, pilot):
    client.force_login(make_user("me"))

    def drawer():
        return [item["name"] for item in client.get(reverse("board")).context["secondary_nav"]]

    assert drawer() == ["promotions", "network", "settings"]
    FoodBank.objects.create(name="Erie Food Bank", slug="erie", address="1 Main St", is_active=False)
    assert "foodbanks" not in drawer()
    FoodBank.objects.update(is_active=True)
    Seller.objects.create(name="Mae", slug="mae", blurb="Bread")
    assert drawer() == ["sellers", "foodbanks", "promotions", "network", "settings"]


@pytest.mark.django_db
def test_drawer_is_unchanged_outside_pilot_mode(client):
    client.force_login(make_user("me"))
    names = [item["name"] for item in client.get(reverse("board")).context["secondary_nav"]]
    assert names == ["sellers", "foodbanks", "promotions", "network", "settings"]


@pytest.mark.django_db
def test_pilot_refuses_the_demo_seed_and_changes_nothing(pilot):
    from django.core.management import call_command
    from django.core.management.base import CommandError

    with pytest.raises(CommandError, match="pilot instance"):
        call_command("seed_demo")
    assert not User.objects.exists() and not FoodItem.objects.exists()


def test_settings_refuse_pilot_mode_with_demo_login(monkeypatch):
    import importlib

    from django.core.exceptions import ImproperlyConfigured

    import config.settings as module

    monkeypatch.setenv("KARMACOPIA_PILOT_MODE", "1")
    monkeypatch.setenv("DJANGO_DEMO_LOGIN", "1")
    try:
        with pytest.raises(ImproperlyConfigured, match="both on"):
            importlib.reload(module)
        # Pilot mode on its own turns the demo login off, even with DEBUG on.
        monkeypatch.delenv("DJANGO_DEMO_LOGIN")
        monkeypatch.setenv("DJANGO_DEBUG", "1")
        importlib.reload(module)
        assert module.PILOT_MODE is True and module.DEMO_LOGIN is False
    finally:
        monkeypatch.undo()
        importlib.reload(module)


# ---------------------------------------------------------------------------
# Terms, privacy and safety
# ---------------------------------------------------------------------------


@pytest.mark.django_db
def test_the_three_documents_are_public_and_show_the_version(client, settings):
    settings.TERMS_VERSION = "v-test-7"
    for name, title in [("terms", "Terms of Service"), ("privacy", "Privacy Policy"),
                        ("safety", "Food-Sharing Safety Notice")]:
        resp = client.get(reverse(name))
        body = resp.content.decode()
        assert resp.status_code == 200 and title in body and "v-test-7" in body
        assert "Placeholder" in body
    assert "sealed packaged goods and whole, uncut produce" in client.get(reverse("safety")).content.decode()


@pytest.mark.django_db
def test_signup_needs_the_terms_tick_box(client):
    from karma.models import TermsAcceptance

    body = client.get(reverse("signup")).content.decode()
    for name in ("terms", "privacy", "safety"):
        assert f'href="{reverse(name)}"' in body
    assert "18 or older" in body

    data = {k: v for k, v in SIGNUP.items() if k != "accept_terms"}
    resp = client.post(reverse("signup"), data)
    assert resp.status_code == 200 and not User.objects.exists()
    assert "tick the box" in resp.content.decode()
    assert not TermsAcceptance.objects.exists()


@pytest.mark.django_db
def test_signup_stores_the_acceptance_with_version_and_time(client, settings):
    from karma.models import TermsAcceptance

    settings.TERMS_VERSION = "v-test-7"
    before = timezone.now()
    client.post(reverse("signup"), SIGNUP)
    acceptance = TermsAcceptance.objects.get()
    assert acceptance.user.username == "tom" and acceptance.version == "v-test-7"
    assert before <= acceptance.accepted_at <= timezone.now()
    # User, version and time are the whole record: nothing that could hold an IP address.
    assert {f.name for f in TermsAcceptance._meta.get_fields()} == {"id", "user", "version", "accepted_at"}


@pytest.mark.django_db
def test_documents_are_linked_from_settings_and_the_drawer(client):
    client.force_login(make_user("me"))
    resp = client.get(reverse("settings"))
    body = resp.content.decode()
    for name in ("terms", "privacy", "safety"):
        assert body.count(f'href="{reverse(name)}"') >= 2  # the drawer and the Settings card
    assert client.get(reverse("terms")).status_code == 200


@pytest.mark.django_db
def test_demo_seed_records_acceptance_for_the_demo_neighbours(settings, tmp_path):
    from io import StringIO

    from django.core.management import call_command

    from karma.models import TermsAcceptance

    settings.MEDIA_ROOT = tmp_path
    call_command("seed_demo", stdout=StringIO())
    assert all(TermsAcceptance.has_current(u) for u in User.objects.all())
    assert User.objects.count() == 5


@pytest.mark.django_db
def test_member_who_has_not_accepted_is_sent_to_the_acceptance_page(client):
    from karma.models import TermsAcceptance

    me = make_user("me", accepted_terms=False)
    client.force_login(me)
    for name in ("board", "cupboard", "inbox", "me", "settings", "promotions"):
        resp = client.get(reverse(name))
        assert resp.status_code == 302 and resp["Location"].startswith(reverse("terms_accept")), name
    # A POST is stopped too, and nothing is created.
    resp = client.post(reverse("request_create"), {"food_name": "Milk"})
    assert resp["Location"] == reverse("terms_accept") and not Request.objects.exists()

    # Still reachable: the documents, the acceptance page, static files, the admin, sign-out.
    for name in ("terms", "privacy", "safety", "terms_accept"):
        assert client.get(reverse(name)).status_code == 200
    assert reverse("terms_accept") not in client.get("/admin/").get("Location", "")
    assert reverse("terms_accept") not in client.get("/static/css/app.css").get("Location", "")
    page = client.get(reverse("terms_accept")).content.decode()
    assert reverse("logout") in page and f'href="{reverse("board")}"' not in page  # no app menu

    # Ticking nothing does not get past it.
    resp = client.post(reverse("terms_accept"), {"next": "/cupboard/"})
    assert resp.status_code == 200 and not TermsAcceptance.objects.exists()

    resp = client.post(reverse("terms_accept"), {"next": "/cupboard/", "accept_terms": "on"})
    assert resp["Location"] == "/cupboard/"
    assert TermsAcceptance.has_current(me)
    assert client.get(reverse("cupboard")).status_code == 200

    client.post(reverse("logout"))
    assert reverse("terms_accept") not in client.get(reverse("board"))["Location"]


@pytest.mark.django_db
def test_acceptance_page_returns_the_member_to_where_they_were_going(client):
    client.force_login(make_user("me", accepted_terms=False))
    resp = client.get(reverse("board") + "?f=mine")
    assert resp["Location"] == reverse("terms_accept") + "?next=%2Fboard%2F%3Ff%3Dmine"
    resp = client.post(reverse("terms_accept"), {"next": "/board/?f=mine", "accept_terms": "on"})
    assert resp["Location"] == "/board/?f=mine"
    # An outside address is never followed.
    client.force_login(make_user("other", accepted_terms=False))
    resp = client.post(reverse("terms_accept"), {"next": "https://evil.example/", "accept_terms": "on"})
    assert resp["Location"] == reverse("board")


@pytest.mark.django_db
def test_raising_the_version_asks_everyone_again_and_only_once(client, settings):
    from karma.models import TermsAcceptance

    me = make_user("me")
    client.force_login(me)
    assert client.get(reverse("board")).status_code == 200  # accepted: never redirected

    settings.TERMS_VERSION = "next-version"
    settings.TERMS_CHANGE_NOTE = "We added a line about allergens."
    resp = client.get(reverse("board"))
    assert resp.status_code == 302 and reverse("terms_accept") in resp["Location"]
    page = client.get(reverse("terms_accept")).content.decode()
    assert "have changed" in page and "allergens" in page and "next-version" in page

    client.post(reverse("terms_accept"), {"accept_terms": "on"})
    assert client.get(reverse("board")).status_code == 200
    assert sorted(TermsAcceptance.objects.filter(user=me).values_list("version", flat=True)) == sorted(
        ["2026-11-draft", "next-version"]
    )


@pytest.mark.django_db
def test_htmx_requests_do_not_loop_when_terms_are_outstanding(client):
    client.force_login(make_user("me", accepted_terms=False))
    # The inbox badge poll gets an empty answer: nothing is swapped in and nothing redirects.
    resp = client.get(reverse("inbox_badge"), HTTP_HX_REQUEST="true")
    assert resp.status_code == 204 and "HX-Redirect" not in resp and "Location" not in resp
    # A tap that loads a panel sends the whole page to the acceptance screen instead.
    resp = client.get(reverse("share_create"), HTTP_HX_REQUEST="true")
    assert resp.status_code == 204 and resp["HX-Redirect"] == reverse("terms_accept")


# ---------------------------------------------------------------------------
# Invites
# ---------------------------------------------------------------------------


def make_invite(**kwargs):
    from karma.models import Invite

    kwargs.setdefault("label", "Red Hawk pickup line")
    kwargs.setdefault("max_uses", 30)
    return Invite.objects.create(**kwargs)


def signup_with(client, invite=None, **overrides):
    data = dict(SIGNUP, **overrides)
    if invite is not None:
        data["invite"] = invite if isinstance(invite, str) else invite.code
    return client.post(reverse("signup"), data)


@pytest.mark.django_db
def test_pilot_signup_needs_an_invite_even_when_the_form_is_bypassed(client, pilot):
    pilot.CONTACT_EMAIL = "founder@example.com"
    page = client.get(reverse("signup")).content.decode()
    assert "invite-only" in page and "mailto:founder@example.com" in page
    assert 'name="username"' not in page  # no form to fill in

    assert signup_with(client).status_code == 200  # a direct POST with no Invite
    assert signup_with(client, invite="not-a-real-code").status_code == 200
    assert not User.objects.exists()
    assert "recognise" in client.get(reverse("signup") + "?invite=nope").content.decode()
    # An old referral link is not an Invite.
    make_user("inviter")
    client.post(reverse("signup"), dict(SIGNUP, ref="inviter"))
    assert not User.objects.filter(username="tom").exists()


@pytest.mark.django_db
def test_pilot_signup_with_an_invite_records_it_on_the_household(client, pilot):
    invite = make_invite()
    page = client.get(invite.signup_path).content.decode()
    assert "Red Hawk pickup line" in page and 'name="username"' in page

    resp = signup_with(client, invite)
    assert resp.status_code == 302 and resp["Location"] == reverse("setup")
    tom = User.objects.get(username="tom")
    invite.refresh_from_db()
    assert tom.profile.household.invite == invite and invite.use_count == 1
    assert tom.profile.invited_by is None  # a founder Invite makes nobody the inviter


@pytest.mark.django_db
def test_each_unusable_invite_explains_itself(client, pilot):
    yesterday = timezone.localdate() - timedelta(days=1)
    cases = {
        "switched off": make_invite(is_active=False),
        "expired": make_invite(expires_on=yesterday),
        "used as many times": make_invite(max_uses=2, use_count=2),
    }
    messages = set()
    for phrase, invite in cases.items():
        page = client.get(invite.signup_path).content.decode()
        assert phrase in page and 'name="username"' not in page, phrase
        resp = signup_with(client, invite)
        assert phrase in resp.content.decode() and not User.objects.exists()
        messages.add(services.invite_problem(invite))
    assert len(messages) == 3
    # An Invite that expires today still works today.
    assert services.invite_problem(make_invite(expires_on=timezone.localdate())) is None


@pytest.mark.django_db
def test_invite_use_count_never_passes_the_maximum():
    invite = make_invite(max_uses=2)
    a, b, c = make_user("a"), make_user("b"), make_user("c")
    services.use_invite(invite, a)
    services.use_invite(invite, b)  # called with the stale object on purpose
    with pytest.raises(services.InviteError, match="used as many times"):
        services.use_invite(invite, c)
    invite.refresh_from_db()
    assert invite.use_count == 2
    assert c.profile.household.invite is None


@pytest.mark.django_db
def test_signup_that_loses_the_last_use_creates_no_account(client, pilot, monkeypatch):
    invite = make_invite(max_uses=1)
    real_lookup = services.lookup_invite

    calls = []

    def lookup_then_someone_else_uses_it(code):
        result = real_lookup(code)
        calls.append(code)
        if len(calls) == 2:  # the page and the form have both seen it as usable
            type(invite).objects.filter(pk=invite.pk).update(use_count=1)
        return result

    monkeypatch.setattr(services, "lookup_invite", lookup_then_someone_else_uses_it)
    resp = signup_with(client, invite)
    assert resp.status_code == 200 and "used as many times" in resp.content.decode()
    assert not User.objects.exists()
    from karma.models import Household, TermsAcceptance

    assert not Household.objects.exists() and not TermsAcceptance.objects.exists()


@pytest.mark.django_db
def test_open_signup_and_referral_links_still_work_outside_pilot_mode(client):
    inviter = make_user("inviter")
    page = client.get(reverse("signup") + "?ref=inviter").content.decode()
    assert "invited you" in page
    resp = client.post(reverse("signup"), dict(SIGNUP, ref="inviter"))
    assert resp.status_code == 302
    assert User.objects.get(username="tom").profile.invited_by == inviter
    client.post(reverse("logout"))

    # An Invite is optional here, and a dead one does not block sign-up.
    dead = make_invite(is_active=False)
    page = client.get(dead.signup_path).content.decode()
    assert "switched off" in page and 'name="username"' in page
    resp = signup_with(client, dead, username="ann", email="ann@example.com")
    assert resp.status_code == 302
    dead.refresh_from_db()
    assert dead.use_count == 0 and User.objects.get(username="ann").profile.household.invite is None
    client.post(reverse("logout"))

    live = make_invite()
    signup_with(client, live, username="bea", email="bea@example.com")
    assert User.objects.get(username="bea").profile.household.invite == live


@pytest.mark.django_db
def test_founder_manages_invites_in_the_admin(client):
    from karma.models import Invite

    boss = User.objects.create_superuser("boss", password="pw")
    client.force_login(boss)
    resp = client.post("/admin/karma/invite/add/", {
        "label": "Pickup line", "kind": "new_household", "max_uses": 30, "is_active": "on",
        "code": "pickup-2026",
    })
    assert resp.status_code == 302
    invite = Invite.objects.get()
    assert invite.created_by == boss and invite.code == "pickup-2026" and invite.use_count == 0

    services.use_invite(invite, make_user("tom"))
    listing = client.get("/admin/karma/invite/").content.decode()
    assert "1 of 30" in listing
    assert "/signup/?invite=pickup-2026" in client.get(f"/admin/karma/invite/{invite.pk}/change/").content.decode()
    # The Household list shows the Invite each home came through.
    assert "Pickup line" in client.get("/admin/karma/household/").content.decode()

    client.post(f"/admin/karma/invite/{invite.pk}/change/", {
        "label": "Pickup line", "kind": "new_household", "max_uses": 30, "code": "pickup-2026",
    })
    invite.refresh_from_db()
    assert not invite.is_active and invite.use_count == 1


@pytest.mark.django_db
def test_personal_invite_link_rewards_the_inviter_and_runs_out(client, pilot):
    from karma.models import Invite

    pilot.PERSONAL_INVITE_USES = 2
    inviter = make_user("inviter", karma=10)
    assert not Invite.objects.exists()
    client.force_login(inviter)
    page = client.get(reverse("network")).content.decode()
    invite = Invite.objects.get()  # created on first view
    assert invite.created_by == inviter and invite.is_personal and invite.max_uses == 2
    assert f"/signup/?invite={invite.code}" in page and "Good for 2 more sign-ups" in page
    client.get(reverse("network"))
    assert Invite.objects.count() == 1  # and only once
    client.post(reverse("logout"))

    # A neighbour signs up through it, in pilot mode.
    page = client.get(invite.signup_path).content.decode()
    assert "Inviter" in page and "invited you" in page
    assert signup_with(client, invite, username="newbie", email="n@example.com").status_code == 302
    newbie = User.objects.get(username="newbie")
    assert newbie.profile.invited_by == inviter
    assert KarmaEvent.score_for(inviter) == 10  # not until Setup is finished
    client.post(reverse("setup"), {"add_as_you_go": "on"})
    assert KarmaEvent.score_for(inviter) == 15 and inviter.pk in Friendship.friend_ids(newbie)
    client.post(reverse("setup"), {"add_as_you_go": "on"})
    assert KarmaEvent.score_for(inviter) == 15  # rewarded once
    client.post(reverse("logout"))

    signup_with(client, invite, username="second", email="s@example.com")
    client.post(reverse("logout"))
    resp = signup_with(client, invite, username="third", email="t@example.com")
    assert "used as many times" in resp.content.decode()
    assert not User.objects.filter(username="third").exists()

    client.force_login(inviter)
    assert "no longer works" in client.get(reverse("network")).content.decode()


@pytest.mark.django_db
def test_household_link_puts_a_partner_in_the_same_household(client, pilot):
    from karma.models import Household, Invite

    me = make_user("me")
    client.force_login(me)
    page = client.get(reverse("settings")).content.decode()
    link = Invite.objects.get(kind=Invite.Kind.JOIN_HOUSEHOLD)
    assert link.household == me.profile.household
    assert f"/signup/?invite={link.code}" in page and "5 places left" in page
    client.get(reverse("settings"))
    assert Invite.objects.count() == 1  # the same link every time
    client.post(reverse("logout"))

    page = client.get(link.signup_path).content.decode()
    assert "joining the household of" in page and "Me" in page
    households_before = Household.objects.count()
    assert signup_with(client, link, username="partner", email="p@example.com", first_name="Pat").status_code == 302
    partner = User.objects.get(username="partner")
    assert partner.profile.household == me.profile.household
    assert Household.objects.count() == households_before  # no new one
    assert partner.profile.invited_by is None

    # Both members see each other in Settings.
    for viewer in (me, partner):
        client.force_login(viewer)
        resp = client.get(reverse("settings"))
        assert [p.user for p in resp.context["household_members"]] == [me, partner]
    assert "4 places left" in resp.content.decode()


@pytest.mark.django_db
def test_household_link_stops_at_the_member_cap(client, settings):
    settings.HOUSEHOLD_MEMBER_CAP = 2
    me, partner, third = make_user("me"), make_user("partner"), make_user("third")
    link = services.household_invite_for(me)
    services.use_invite(link, partner)
    with pytest.raises(services.InviteError, match="already has 2 members"):
        services.use_invite(link, third)
    assert third.profile.household != me.profile.household
    assert me.profile.household.members.count() == 2

    # Through the page: refused in plain words, no account, and Settings says the home is full.
    resp = signup_with(client, link)
    assert resp.status_code == 302  # sign-up is open here, so they get a household of their own
    assert User.objects.get(username="tom").profile.household != me.profile.household
    client.post(reverse("logout"))
    assert "already has 2 members" in client.get(link.signup_path).content.decode()
    client.force_login(me)
    assert "household is full" in client.get(reverse("settings")).content.decode()

    # When someone leaves, the same link works again, however often it has been used.
    partner.delete()
    services.use_invite(link, third)
    link.refresh_from_db()
    assert link.use_count == 2 and me.profile.household.members.count() == 2


@pytest.mark.django_db
def test_full_household_link_is_refused_in_pilot_mode(client, pilot):
    pilot.HOUSEHOLD_MEMBER_CAP = 1
    link = services.household_invite_for(make_user("me"))
    resp = signup_with(client, link)
    assert resp.status_code == 200 and "already has 1 member," in resp.content.decode()
    assert not User.objects.filter(username="tom").exists()


# ---------------------------------------------------------------------------
# Redeeming a Coupon at the shop
# ---------------------------------------------------------------------------


def hold(user, **coupon_kwargs):
    coupon_kwargs.setdefault("grocer", "Erie Market")
    coupon_kwargs.setdefault("title", "$5 off $25")
    coupon_kwargs.setdefault("till_code", "Basil42")
    coupon = Coupon.objects.create(**coupon_kwargs)
    return UserCoupon.objects.create(user=user, coupon=coupon)


@pytest.mark.django_db
def test_redeem_coupon_marks_it_used_and_awards_no_karma():
    me = make_user("me", karma=30)
    uc = hold(me)
    events_before = KarmaEvent.objects.count()
    before = timezone.now()
    services.redeem_coupon(uc, "  bASIL42 ")  # case and stray spaces do not matter
    uc.refresh_from_db()
    assert before <= uc.redeemed_at <= timezone.now()
    assert KarmaEvent.objects.count() == events_before and KarmaEvent.score_for(me) == 30


@pytest.mark.django_db
def test_redeem_coupon_refusals_each_say_why():
    me = make_user("me")
    yesterday = timezone.localdate() - timedelta(days=1)

    wrong = hold(me)
    with pytest.raises(services.WrongTillCode, match="isn't right"):
        services.redeem_coupon(wrong, "parsley")
    with pytest.raises(services.WrongTillCode):
        services.redeem_coupon(wrong, "")

    used = hold(me, title="Used")
    services.redeem_coupon(used, "basil42")
    first_time = UserCoupon.objects.get(pk=used.pk).redeemed_at
    with pytest.raises(services.CouponError, match="already used"):
        services.redeem_coupon(used, "basil42")
    assert UserCoupon.objects.get(pk=used.pk).redeemed_at == first_time

    with pytest.raises(services.CouponError, match="expired"):
        services.redeem_coupon(hold(me, title="Old", expires_on=yesterday), "basil42")
    with pytest.raises(services.CouponError, match="withdrawn"):
        services.redeem_coupon(hold(me, title="Gone", is_active=False), "basil42")
    assert UserCoupon.objects.filter(redeemed_at__isnull=False).count() == 1

    # Valid through its last day, and no till code means the member confirms it.
    services.redeem_coupon(hold(me, title="Today", expires_on=timezone.localdate()), "basil42")
    services.redeem_coupon(hold(me, title="No code", till_code=""))


@pytest.mark.django_db
def test_use_at_the_shop_screen_and_redeemed_confirmation(client):
    me, other = make_user("me"), make_user("other")
    uc = hold(me, code="KARMA5", details="One per visit.")
    client.force_login(me)

    promotions = client.get(reverse("promotions")).content.decode()
    assert "Use at the shop" in promotions and reverse("coupon_use", args=[uc.pk]) in promotions

    page = client.get(reverse("coupon_use", args=[uc.pk])).content.decode()
    assert "Erie Market" in page and "$5 off $25" in page and "KARMA5" in page
    assert "Basil42" not in page and "basil42" not in page.lower()  # the till code is never shown

    resp = client.post(reverse("coupon_use", args=[uc.pk]), {"till_code": "nope"})
    assert "isn&#x27;t right" in resp.content.decode() and "Basil42" not in resp.content.decode()
    uc.refresh_from_db()
    assert uc.redeemed_at is None

    resp = client.post(reverse("coupon_use", args=[uc.pk]), {"till_code": "basil42"})
    assert resp.status_code == 302
    uc.refresh_from_db()
    done = client.get(resp["Location"]).content.decode()
    assert "Redeemed" in done and "Erie Market" in done and "$5 off $25" in done
    assert str(timezone.localtime(uc.redeemed_at).year) in done and 'name="till_code"' not in done

    promotions = client.get(reverse("promotions")).content.decode()
    assert "Used" in promotions and "Use at the shop" not in promotions

    # Someone else's held Coupon is not theirs to open.
    client.force_login(other)
    assert client.get(reverse("coupon_use", args=[uc.pk])).status_code == 404


@pytest.mark.django_db
def test_expired_and_withdrawn_coupons_offer_no_redemption(client):
    me = make_user("me")
    old = hold(me, title="Old", expires_on=timezone.localdate() - timedelta(days=1))
    gone = hold(me, title="Gone", is_active=False)
    client.force_login(me)
    promotions = client.get(reverse("promotions")).content.decode()
    assert "Expired" in promotions and "Withdrawn" in promotions and "Use at the shop" not in promotions
    for uc, word in ((old, "expired"), (gone, "withdrawn")):
        page = client.get(reverse("coupon_use", args=[uc.pk])).content.decode()
        assert word in page and 'name="till_code"' not in page
        client.post(reverse("coupon_use", args=[uc.pk]), {"till_code": "basil42"})
        uc.refresh_from_db()
        assert uc.redeemed_at is None


@pytest.mark.django_db
def test_wrong_till_codes_are_slowed_down_per_member(client):
    me, other = make_user("me"), make_user("other")
    uc, theirs = hold(me), hold(other, title="Theirs")
    client.force_login(me)
    for _ in range(5):
        assert client.post(reverse("coupon_use", args=[uc.pk]), {"till_code": "guess"}).status_code == 200
    resp = client.post(reverse("coupon_use", args=[uc.pk]), {"till_code": "basil42"})
    assert resp.status_code == 429 and "Too many wrong codes" in resp.content.decode()
    uc.refresh_from_db()
    assert uc.redeemed_at is None  # even the right code waits
    # The limit is the member's own: another member at the same address is unaffected.
    client.force_login(other)
    assert client.post(reverse("coupon_use", args=[theirs.pk]), {"till_code": "basil42"}).status_code == 302


@pytest.mark.django_db
def test_admin_sets_till_code_and_filters_held_coupons(client):
    boss = User.objects.create_superuser("boss", password="pw")
    a, b = make_user("ann"), make_user("bob")
    used = hold(a)
    services.redeem_coupon(used, "basil42")
    hold(b, grocer="Other Shop", title="Free tote")
    client.force_login(boss)

    form = client.get(f"/admin/karma/coupon/{used.coupon.pk}/change/").content.decode()
    assert 'name="till_code"' in form

    def rows(query):
        resp = client.get("/admin/karma/usercoupon/" + query)
        return sorted(uc.user.username for uc in resp.context["cl"].result_list)

    assert rows("") == ["ann", "bob"]
    assert rows("?redeemed=yes") == ["ann"] and rows("?redeemed=no") == ["bob"]
    assert rows("?coupon__grocer=Other+Shop") == ["bob"]


@pytest.mark.django_db
def test_one_redemption_per_household(client):
    me, partner, neighbour = make_user("me"), make_user("partner"), make_user("nb")
    join_household(partner, of=me)
    mine = hold(me)
    assert mine.coupon.one_per_household  # on by default
    theirs = UserCoupon.objects.create(user=partner, coupon=mine.coupon)
    next_door = UserCoupon.objects.create(user=neighbour, coupon=mine.coupon)

    services.redeem_coupon(mine, "basil42")
    with pytest.raises(services.CouponError, match="Me in your household already used this offer"):
        services.redeem_coupon(theirs, "basil42")
    theirs.refresh_from_db()
    assert theirs.redeemed_at is None
    services.redeem_coupon(next_door, "basil42")  # another Household is unaffected

    # The partner is told before reaching the till, in Promotions and on the shop screen.
    client.force_login(partner)
    promotions = client.get(reverse("promotions")).content.decode()
    assert "Used by your household" in promotions and "Use at the shop" not in promotions
    page = client.get(reverse("coupon_use", args=[theirs.pk])).content.decode()
    assert "once per household" in page and str(timezone.localdate().year) in page
    assert 'name="till_code"' not in page

    # Next month's offer is a new Coupon, so the Household can redeem again.
    services.redeem_coupon(hold(partner, title="December offer"), "basil42")


@pytest.mark.django_db
def test_household_members_can_each_redeem_when_the_flag_is_off():
    me, partner = make_user("me"), make_user("partner")
    join_household(partner, of=me)
    mine = hold(me, one_per_household=False)
    theirs = UserCoupon.objects.create(user=partner, coupon=mine.coupon)
    services.redeem_coupon(mine, "basil42")
    services.redeem_coupon(theirs, "basil42")
    with pytest.raises(services.CouponError, match="already used"):
        services.redeem_coupon(theirs, "basil42")  # still once each


# ---------------------------------------------------------------------------
# Pilot food rule
# ---------------------------------------------------------------------------

SHARE = {"food_name": "Rice", "quantity": "1 bag", "visibility": "neighbourhood"}


@pytest.mark.django_db
def test_pilot_share_form_states_the_rule_and_drops_homemade_and_opened(client, pilot):
    client.force_login(make_user("me"))
    page = client.get(reverse("share_create")).content.decode()
    assert "sealed packaged goods and whole, uncut produce" in page
    assert 'name="is_homemade"' not in page and 'name="is_opened"' not in page
    assert 'name="confirm_sealed"' in page


@pytest.mark.django_db
def test_pilot_share_needs_the_sealed_or_whole_confirmation(client, pilot):
    client.force_login(make_user("me"))
    resp = client.post(reverse("share_create"), SHARE)
    assert resp.status_code == 200 and "confirm the food is sealed or whole" in resp.content.decode()
    assert not Share.objects.exists()

    resp = client.post(reverse("share_create"), dict(SHARE, confirm_sealed="on"))
    assert resp.status_code == 302
    share = Share.objects.get()
    assert not share.is_homemade and not share.is_opened


@pytest.mark.django_db
@pytest.mark.parametrize("field", ["is_homemade", "is_opened"])
def test_pilot_refuses_a_post_marking_food_homemade_or_opened(client, pilot, field):
    client.force_login(make_user("me"))
    resp = client.post(reverse("share_create"), dict(SHARE, confirm_sealed="on", **{field: "on"}))
    assert resp.status_code == 200 and "Homemade or opened food" in resp.content.decode()
    assert not Share.objects.exists()


@pytest.mark.django_db
def test_pilot_refuses_prepared_food(client, pilot):
    FoodItem.objects.create(name="Pickles", category=FoodItem.Category.PREPARED)
    client.force_login(make_user("me"))
    resp = client.post(reverse("share_create"), dict(SHARE, food_name="pickles", confirm_sealed="on"))
    assert resp.status_code == 200 and "prepared food" in resp.content.decode()
    assert not Share.objects.exists()


@pytest.mark.django_db
def test_pilot_rule_applies_to_offers_on_requests(client, pilot):
    asker, helper = make_user("asker"), make_user("helper")
    req = services.create_request(asker, "Milk")
    client.force_login(helper)
    page = client.get(reverse("request_detail", args=[req.pk])).content.decode()
    assert "sealed packaged goods" in page and 'name="confirm_sealed"' in page

    resp = client.post(reverse("request_action", args=[req.pk, "offer"]), follow=True)
    assert "confirm the food is sealed or whole" in resp.content.decode()
    assert not req.offers.exists()

    client.post(reverse("request_action", args=[req.pk, "offer"]), {"confirm_sealed": "on"})
    offer = req.offers.get()
    share = services.accept_offer(offer, asker)
    assert not share.is_homemade and not share.is_opened

    # A request for prepared food cannot be filled during the pilot.
    FoodItem.objects.create(name="Pickles", category=FoodItem.Category.PREPARED)
    pickles = services.create_request(asker, "Pickles")
    with pytest.raises(services.ShareError, match="prepared food"):
        services.offer_on_request(pickles, helper, confirmed_sealed=True)


@pytest.mark.django_db
def test_share_form_is_unchanged_outside_pilot_mode(client):
    client.force_login(make_user("me"))
    page = client.get(reverse("share_create")).content.decode()
    assert 'name="is_homemade"' in page and 'name="is_opened"' in page
    assert 'name="confirm_sealed"' not in page and "During the pilot" not in page
    resp = client.post(reverse("share_create"), dict(SHARE, is_homemade="on", is_opened="on"))
    assert resp.status_code == 302
    share = Share.objects.get()
    assert share.is_homemade and share.is_opened


# ---------------------------------------------------------------------------
# Email
# ---------------------------------------------------------------------------


@pytest.mark.django_db
def test_owner_is_emailed_when_someone_asks_for_their_share(mailoutbox, settings):
    settings.SITE_URL = "https://app.example.test"
    giver, taker = make_user("giver"), make_user("taker")
    share = make_share(giver, "Garlic")
    services.claim_share(share, taker)
    (email,) = mailoutbox
    assert email.to == ["giver@example.com"]
    assert "Taker" in email.subject and "garlic" in email.subject
    assert f"https://app.example.test/shares/{share.pk}/" in email.body
    assert "https://app.example.test/settings/" in email.body
    assert email.content_subtype == "plain" and not getattr(email, "alternatives", [])


@pytest.mark.django_db
def test_requester_is_emailed_when_a_neighbour_offers(mailoutbox, settings):
    settings.SITE_URL = "https://app.example.test"
    asker, helper = make_user("asker"), make_user("helper")
    req = services.create_request(asker, "Milk")
    services.offer_on_request(req, helper)
    (email,) = mailoutbox
    assert email.to == ["asker@example.com"] and "Helper" in email.subject
    assert f"https://app.example.test/requests/{req.pk}/" in email.body


@pytest.mark.django_db
def test_no_email_when_the_preference_is_off_or_there_is_no_address(mailoutbox):
    quiet, no_address, taker = make_user("quiet"), make_user("noaddr"), make_user("taker")
    quiet.profile.notify_requests = False
    quiet.profile.save()
    no_address.email = ""
    no_address.save()
    services.claim_share(make_share(quiet, "Garlic"), taker)
    services.claim_share(make_share(no_address, "Eggs"), taker)
    services.offer_on_request(services.create_request(quiet, "Milk"), taker)
    assert mailoutbox == []
    assert Claim.objects.count() == 2 and RequestOffer.objects.count() == 1


@pytest.mark.django_db
def test_a_mail_failure_does_not_break_the_claim_or_the_offer(monkeypatch, mailoutbox):
    from django.core.mail import EmailMessage

    def boom(self, *args, **kwargs):
        raise OSError("mail server is down")

    monkeypatch.setattr(EmailMessage, "send", boom)
    giver, taker = make_user("giver"), make_user("taker")
    claim = services.claim_share(make_share(giver), taker)
    offer = services.offer_on_request(services.create_request(giver, "Milk"), taker)
    assert claim.pk and offer.pk and mailoutbox == []


def test_send_test_email_command(mailoutbox, settings):
    from io import StringIO

    from django.core.management import call_command

    settings.SITE_URL = "https://app.example.test"
    out = StringIO()
    call_command("send_test_email", "founder@example.com", stdout=out)
    (email,) = mailoutbox
    assert email.to == ["founder@example.com"] and "app.example.test" in email.body
    assert "founder@example.com" in out.getvalue()


def test_email_settings_come_from_the_environment(monkeypatch):
    import importlib

    import config.settings as module

    try:
        assert module.MAILERS["default"]["BACKEND"].endswith("console.EmailBackend")  # nothing configured
        monkeypatch.setenv("KARMACOPIA_EMAIL_HOST", "smtp.example.com")
        monkeypatch.setenv("KARMACOPIA_EMAIL_USER", "apikey")
        monkeypatch.setenv("KARMACOPIA_EMAIL_PASSWORD", "s3cret")
        monkeypatch.setenv("KARMACOPIA_EMAIL_FROM", "Karmacopia <hi@example.com>")
        importlib.reload(module)
        mailer = module.MAILERS["default"]
        assert mailer["BACKEND"].endswith("smtp.EmailBackend")
        assert mailer["OPTIONS"]["host"] == "smtp.example.com" and mailer["OPTIONS"]["use_tls"] is True
        assert mailer["OPTIONS"]["username"] == "apikey" and mailer["OPTIONS"]["password"] == "s3cret"
        assert module.DEFAULT_FROM_EMAIL == "Karmacopia <hi@example.com>"
    finally:
        monkeypatch.undo()
        importlib.reload(module)


@pytest.mark.django_db
def test_demo_seed_sends_no_email(settings, tmp_path, mailoutbox):
    from io import StringIO

    from django.core.management import call_command

    settings.MEDIA_ROOT = tmp_path
    call_command("seed_demo", stdout=StringIO())
    assert Claim.objects.exists() and mailoutbox == []


def make_thread(giver, taker, food="Bread"):
    share = make_share(giver, food)
    services.accept_claim(services.claim_share(share, taker), giver)
    return share.thread


@pytest.mark.django_db
def test_message_email_once_per_unread_burst(mailoutbox, settings):
    settings.SITE_URL = "https://app.example.test"
    giver, taker = make_user("giver"), make_user("taker")
    thread = make_thread(giver, taker)
    mailoutbox.clear()  # the claim email

    services.post_message(thread, giver, "It's on the front step.")
    (email,) = mailoutbox
    assert email.to == ["taker@example.com"]
    assert "Giver" in email.subject and "bread" in email.subject
    assert "It's on the front step." in email.body
    assert f"https://app.example.test/messages/{thread.pk}/" in email.body

    # A burst is one email, not one per message.
    services.post_message(thread, giver, "In a paper bag.")
    services.post_message(thread, giver, "Any time after six.")
    assert len(mailoutbox) == 1

    # Once the recipient has read the thread, the next message emails again.
    services.mark_thread_read(thread, taker)
    services.post_message(thread, giver, "Did you find it?")
    assert len(mailoutbox) == 2

    # A reply goes the other way, and the sender is never emailed about their own message.
    services.post_message(thread, taker, "Got it, thank you!")
    assert len(mailoutbox) == 3 and mailoutbox[-1].to == ["giver@example.com"]


@pytest.mark.django_db
def test_no_message_email_when_the_preference_is_off(mailoutbox):
    giver, taker = make_user("giver"), make_user("taker")
    taker.profile.notify_messages = False
    taker.profile.save()
    thread = make_thread(giver, taker)
    mailoutbox.clear()
    services.post_message(thread, giver, "Hello")
    assert mailoutbox == []


@pytest.mark.django_db
def test_a_mail_failure_does_not_break_posting_and_is_retried(monkeypatch, mailoutbox):
    from django.core.mail import EmailMessage

    giver, taker = make_user("giver"), make_user("taker")
    thread = make_thread(giver, taker)
    mailoutbox.clear()
    real_send = EmailMessage.send

    def boom(self, *args, **kwargs):
        raise OSError("mail server is down")

    monkeypatch.setattr(EmailMessage, "send", boom)
    message = services.post_message(thread, giver, "Hello")
    assert message.pk and thread.messages.count() == 1 and mailoutbox == []

    # Nothing was delivered, so the next message tries again.
    monkeypatch.setattr(EmailMessage, "send", real_send)
    services.post_message(thread, giver, "Hello again")
    assert len(mailoutbox) == 1


# ---------------------------------------------------------------------------
# Password reset
# ---------------------------------------------------------------------------


def reset_link(email):
    import re

    return re.search(r"https?://\S+", email.body).group(0)


@pytest.mark.django_db
def test_password_reset_by_email(client, mailoutbox, settings):
    settings.DEMO_LOGIN = False
    me = make_user("me")
    assert reverse("password_reset") in client.get(reverse("login")).content.decode()

    resp = client.post(reverse("password_reset"), {"email": "me@example.com"}, follow=True)
    known = resp.content.decode()
    assert "Check your email" in known
    (email,) = mailoutbox
    assert email.to == ["me@example.com"]
    link = reset_link(email)
    assert link.startswith("http://testserver/password/reset/")  # the instance's own hostname

    # The same confirmation whether or not the address has an account, and no email.
    resp = client.post(reverse("password_reset"), {"email": "nobody@example.com"}, follow=True)
    assert resp.content.decode() == known and len(mailoutbox) == 1

    resp = client.get(link, follow=True)
    assert "Choose a new password" in resp.content.decode()
    form_url = resp.redirect_chain[-1][0]
    new = {"new_password1": "an-even-stronger-passw0rd", "new_password2": "an-even-stronger-passw0rd"}
    resp = client.post(form_url, new)
    assert resp.status_code == 302 and resp["Location"] == reverse("board")
    me.refresh_from_db()
    assert me.check_password("an-even-stronger-passw0rd")
    assert client.get(reverse("board")).status_code == 200  # signed in

    # Single use: the link is dead once the password has changed.
    client.post(reverse("logout"))
    assert "no longer works" in client.get(link, follow=True).content.decode()


@pytest.mark.django_db
def test_password_reset_requests_are_rate_limited(client, mailoutbox):
    for _ in range(5):
        assert client.post(reverse("password_reset"), {"email": "x@example.com"}).status_code == 302
    assert client.post(reverse("password_reset"), {"email": "x@example.com"}).status_code == 429
    assert client.get(reverse("password_reset")).status_code == 200


@pytest.mark.django_db
def test_demo_neighbours_cannot_be_reset_where_demo_login_is_on(client, mailoutbox, settings):
    make_user("sean")
    make_user("ann")
    settings.DEMO_LOGIN = True
    resp = client.post(reverse("password_reset"), {"email": "sean@example.com"}, follow=True)
    assert "Check your email" in resp.content.decode() and mailoutbox == []
    client.post(reverse("password_reset"), {"email": "ann@example.com"})
    assert [m.to for m in mailoutbox] == [["ann@example.com"]]  # a real account still can
    # On a pilot instance someone called Sean is a real member.
    settings.DEMO_LOGIN = False
    client.post(reverse("password_reset"), {"email": "sean@example.com"})
    assert len(mailoutbox) == 2


# ---------------------------------------------------------------------------
# Pilot metrics
# ---------------------------------------------------------------------------


def backdate(obj, days, field="created_at"):
    when = timezone.now() - timedelta(days=days)
    type(obj).objects.filter(pk=obj.pk).update(**{field: when})
    setattr(obj, field, when)
    return obj


def hand_off(giver, taker, food="Bread", posted_days_ago=0, wait_hours=2):
    share = backdate(make_share(giver, food), posted_days_ago)
    claim = services.claim_share(share, taker)
    services.accept_claim(claim, giver)
    Claim.objects.filter(pk=claim.pk).update(decided_at=share.created_at + timedelta(hours=wait_hours))
    services.complete_share(share, giver)
    Share.objects.filter(pk=share.pk).update(completed_at=share.created_at + timedelta(hours=wait_hours + 1))
    return share


@pytest.mark.django_db
def test_match_rate_and_time_to_match():
    from karma import metrics

    a, b = make_user("ann"), make_user("bob")
    hand_off(a, b, "Bread", posted_days_ago=8, wait_hours=2)      # completed
    hand_off(a, b, "Milk", posted_days_ago=1, wait_hours=6)       # completed
    backdate(make_share(a, "Rice"), 1)                             # nobody took it
    # A Request filled through an offer counts once, as the Request.
    req = services.create_request(b, "Eggs")
    share = services.accept_offer(services.offer_on_request(req, a), b)
    RequestOffer.objects.filter(request=req).update(decided_at=req.created_at + timedelta(hours=4))
    services.complete_share(share, a)
    services.create_request(b, "Salt")                             # nobody had any

    rate = metrics.match_rate()
    assert (rate.count, rate.total) == (3, 5) and rate.percent == "60%"
    by_week = metrics.match_rate_by_week()
    assert sum(r.total for _, r in by_week) == 5 and all(week.weekday() == 0 for week, _ in by_week)
    assert metrics.median_time_to_match() == timedelta(hours=4)  # the median of 2, 4 and 6
    assert metrics.duration_label(timedelta(hours=4)) == "4.0 hours"
    assert metrics.match_rate([]).percent == "-" and metrics.median_time_to_match([]) is None


@pytest.mark.django_db
def test_retention_counts_households_by_weekly_cohort():
    from karma import metrics

    stayed, partner, left, new = make_user("ann"), make_user("pat"), make_user("bob"), make_user("cat")
    join_household(partner, of=stayed)
    for user in (stayed, left):
        backdate(user.profile.household, 45)
    # The partner, not the first member, is the one still active after day 30.
    backdate(make_share(partner, "Bread"), 10)   # day 35 for that Household
    backdate(make_share(left, "Milk"), 40)       # day 5 only
    make_share(new, "Rice")

    cohorts = metrics.retention_by_cohort()
    assert sum(c.households for c in cohorts) == 3  # three homes, four logins
    old = [c for c in cohorts if c.eligible]
    assert sum(c.eligible for c in old) == 2 and sum(c.retained for c in old) == 1
    young = [c for c in cohorts if not c.eligible]
    assert young and young[-1].percent == "too early"


@pytest.mark.django_db
def test_giver_share_of_active_households():
    from karma import metrics

    giver, taker, lurker, old_timer = make_user("ann"), make_user("bob"), make_user("cat"), make_user("dan")
    hand_off(giver, taker, posted_days_ago=3)
    services.create_request(lurker, "Salt")                 # active, never gave
    hand_off(old_timer, taker, "Milk", posted_days_ago=90)  # gave, but long ago
    share = metrics.giver_share(days=30)
    assert (share.count, share.total) == (1, 3)  # ann gave; ann, bob and cat were active


@pytest.mark.django_db
def test_redemptions_per_household_by_month():
    from karma import metrics

    a, partner, b = make_user("ann"), make_user("pat"), make_user("bob")
    join_household(partner, of=a)
    assert metrics.first_redemption() is None and metrics.redemptions_by_month() == []
    first = hold(a, title="November offer", one_per_household=False)
    services.redeem_coupon(first, "basil42")
    services.redeem_coupon(UserCoupon.objects.create(user=partner, coupon=first.coupon), "basil42")
    services.redeem_coupon(hold(b, title="Other offer"), "basil42")
    UserCoupon.objects.filter(pk=first.pk).update(redeemed_at=timezone.now() - timedelta(hours=1))

    assert metrics.first_redemption().pk == first.pk
    (month,) = metrics.redemptions_by_month()
    assert (month.redemptions, month.redeeming_households, month.households) == (3, 2, 2)
    assert month.per_household == "1.50"


@pytest.mark.django_db
def test_metrics_leave_out_staff_and_demo_neighbours():
    from karma import metrics

    demo = make_user("sean")  # sean@example.com, as the demo seed makes him
    staff = User.objects.create_superuser("boss", password="pw", email="boss@karmacopia.app")
    real = make_user("ann")
    for user in (demo, staff, real):
        make_share(user, "Bread")
    services.redeem_coupon(hold(demo), "basil42")
    assert metrics.match_rate().total == 1
    assert [h.pk for h in metrics.counted_households()] == [real.profile.household_id]
    assert metrics.first_redemption() is None
    # A pilot member who happens to be called Sean is a real member.
    demo.email = "sean@erie.example.org"
    demo.save()
    assert metrics.match_rate().total == 2


@pytest.mark.django_db
def test_pilot_metrics_page_is_for_staff_only(client):
    assert client.get(reverse("pilot_metrics")).status_code == 404
    member = make_user("ann")
    hand_off(member, make_user("bob"))
    client.force_login(member)
    resp = client.get(reverse("pilot_metrics"))
    assert resp.status_code == 404 and b"Karmacopia" in resp.content  # the branded 404

    client.force_login(User.objects.create_superuser("boss", password="pw"))
    resp = client.get(reverse("pilot_metrics"))
    body = resp.content.decode()
    assert resp.status_code == 200 and "2 households" in body and "100%" in body
    for heading in ("Match rate", "Time to match", "Day-30 retention", "Giver share", "Partner redemptions"):
        assert heading in body
    from karma import metrics

    import html

    for definition in metrics.DEFINITIONS.values():
        assert definition in html.unescape(body)  # every figure has its definition on the page


# ---------------------------------------------------------------------------
# The ask bar: what is already on the board
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "typed, name, expected",
    [
        ("tomatoes", "Tomatoes", "exact"),
        ("  TOMATOES ", "Tomatoes", "exact"),
        ("tomato", "Tomatoes", "exact"),  # plurals
        ("berry", "Berries", "exact"),
        ("cookie", "Cookies", "exact"),
        ("loaf", "Loaves", "exact"),
        ("cheese swiss", "Swiss Cheese", "exact"),  # word order
        ("cheese", "Swiss Cheese", "specific"),
        ("cheese", "Cheddar Cheese", "specific"),
        ("swiss cheese", "Cheese", "general"),
        ("a bag of rice", "Rice", "general"),
        ("swiss cheese", "Cheddar Cheese", None),  # a word in common is not enough
        ("peanut butter", "Peanut Brittle", None),
        ("rice", "Licorice", None),  # whole words only
        ("tomatos", "Tomatoes", "exact"),  # typos
        ("brocoli", "Broccoli", "exact"),
        ("avacado", "Avocado", "exact"),
        ("chese", "Swiss Cheese", "specific"),
        ("pasta", "Tomato Paste", None),  # close, but a different word
        ("pear", "Peas", None),
        ("tee", "Tea", None),  # too short to call a typo
        ("lemon", "Melon", None),
        ("", "Tomatoes", None),
        ("!!!", "Tomatoes", None),
    ],
)
def test_match_food_name(typed, name, expected):
    from karma import matching

    ranks = {"exact": matching.EXACT, "specific": matching.MORE_SPECIFIC, "general": matching.MORE_GENERAL}
    assert matching.match_food_name(typed, name) == ranks.get(expected)


def ask(client, food_name, quantity="", **extra):
    return client.post(reverse("request_create"), {"food_name": food_name, "quantity": quantity, **extra})


@pytest.mark.django_db
@pytest.mark.parametrize("quantity", ["", "2 slices"])
def test_asking_for_food_already_on_the_board_shows_it_instead(client, quantity):
    asker, giver = make_user("asker"), make_user("giver")
    share = make_share(giver, "Swiss Cheese")
    client.force_login(asker)
    resp = ask(client, "swiss cheese", quantity)
    assert resp.status_code == 200
    assert [s.pk for s in resp.context["matches"]] == [share.pk]
    assert not Request.objects.exists()
    body = resp.content.decode()
    assert reverse("share_detail", args=[share.pk]) in body and "Ask anyway" in body


@pytest.mark.django_db
def test_taking_a_match_claims_the_share_and_asks_for_nothing(client):
    asker, giver = make_user("asker"), make_user("giver")
    share = make_share(giver, "Milk")
    client.force_login(asker)
    assert ask(client, "milk").status_code == 200
    client.post(reverse("share_action", args=[share.pk, "take"]))
    assert share.claim_by(asker) is not None
    assert not Request.objects.exists()


@pytest.mark.django_db
def test_ask_anyway_creates_the_request_as_typed(client):
    asker, giver = make_user("asker"), make_user("giver")
    make_share(giver, "Cheese")
    client.force_login(asker)
    shown = ask(client, "swiss cheese", "2 slices")
    assert shown.status_code == 200 and 'name="anyway"' in shown.content.decode()
    resp = ask(client, "swiss cheese", "2 slices", anyway="1")
    req = Request.objects.get()
    assert resp["Location"] == reverse("request_detail", args=[req.pk])
    assert (req.requester, req.food_item.name, req.quantity) == (asker, "Swiss Cheese", "2 slices")


@pytest.mark.django_db
def test_matches_are_partial_both_ways_and_tolerate_typos(client):
    asker, giver = make_user("asker"), make_user("giver")
    plain, swiss, cheddar = (make_share(giver, n) for n in ("Cheese", "Swiss Cheese", "Cheddar Cheese"))
    make_share(giver, "Licorice")
    broccoli = make_share(giver, "Broccoli")
    client.force_login(asker)

    def found(typed):
        resp = ask(client, typed)
        return [s.pk for s in resp.context["matches"]] if resp.status_code == 200 else []

    # Exact first, then more specific, then more general.
    assert found("cheese") == [plain.pk, cheddar.pk, swiss.pk]
    assert found("swiss cheese") == [swiss.pk, plain.pk]
    assert "already on the board" in ask(client, "cheese").content.decode()
    assert "Something close" in ask(client, "blue cheese").content.decode()
    assert found("brocoli") == [broccoli.pk]
    assert found("rice") == []
    assert Request.objects.count() == 1  # only "rice" found nothing, so only it was asked


@pytest.mark.django_db
def test_only_shares_the_member_could_take_are_matches(client):
    asker, mate, stranger, friend = (make_user(n) for n in ("asker", "mate", "stranger", "friend"))
    far = make_user("far", zip_code="10001")
    mate.profile.household = asker.profile.household
    mate.profile.save()
    Friendship.connect(asker, friend)
    make_share(asker, "Eggs")
    make_share(mate, "Eggs")
    make_share(stranger, "Eggs", visibility=Share.Visibility.FRIENDS)
    make_share(far, "Eggs")
    make_share(stranger, "Eggs", status=Share.Status.CLAIMED)
    make_share(stranger, "Eggs", status=Share.Status.COMPLETED)
    make_share(stranger, "Eggs", status=Share.Status.CANCELLED)
    client.force_login(asker)
    assert ask(client, "eggs").status_code == 302  # nothing to offer, so the ask went through

    from_friend = make_share(friend, "Eggs", visibility=Share.Visibility.FRIENDS)
    resp = ask(client, "eggs")
    assert [s.pk for s in resp.context["matches"]] == [from_friend.pk]


@pytest.mark.django_db
def test_looking_for_a_match_leaves_no_new_food_item_behind(client):
    asker, giver = make_user("asker"), make_user("giver")
    make_share(giver, "Cheese")
    client.force_login(asker)
    before = FoodItem.objects.count()
    assert ask(client, "gorgonzola cheese").status_code == 200
    assert FoodItem.objects.count() == before
    ask(client, "gorgonzola cheese", anyway="1")
    assert FoodItem.objects.filter(name="Gorgonzola Cheese").exists()
