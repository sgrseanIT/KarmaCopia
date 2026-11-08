"""Create the demo neighbourhood: four users, their cupboards, open shares and Karma.

Re-runnable. The four demo accounts are deleted and recreated each time; other users
and the food catalog are left alone.
"""

from datetime import timedelta

from django.conf import settings
from django.contrib.auth import get_user_model
from django.core.files.base import ContentFile
from django.core.management.base import BaseCommand
from django.utils import timezone

from karma.models import (
    Claim,
    Coupon,
    CupboardItem,
    FoodBank,
    FoodItem,
    FriendRequest,
    Friendship,
    KarmaEvent,
    Product,
    Seller,
    Share,
)
from karma.services import accept_claim, claim_share, complete_share, create_request, post_message

User = get_user_model()

DEMO_PASSWORD = "karma1234"

# username, first name, zip, avatar colour, target karma
DEMO_USERS = [
    ("sean", "Sean", "94501", (42, 109, 176), 281),
    ("diana", "Diana", "94501", (233, 30, 99), 345),
    ("james", "James", "94502", (0, 150, 136), 120),
    ("jessica", "Jessica", "94501", (255, 152, 0), 210),
    ("tom", "Tom", "94501", (121, 85, 72), 60),  # a neighbour, not yet a friend
]
FRIEND_GROUP = ["sean", "diana", "james", "jessica"]

# name, slug, blurb, category, image, zip, rating, count, pickup, delivery
SELLERS = [
    ("Alia's Cupcakes", "alias-cupcakes", "Cupcakes made to order using the best organic ingredients. Gluten free options available.", "Bakery", "img/sellers/alias-cupcakes.jpg", "94501", 4.0, 23, True, False),
    ("Stephen's Cakes", "stephens-cakes", "A variety of cakes for weddings and other special occasions. Delivery available.", "Bakery", "img/sellers/stephens-cakes.jpg", "94502", 4.0, 11, True, True),
    ("Aunt Mae's Bakery", "aunt-maes-bakery", "Breads, cookies and more. Made with love and seasonal ingredients. Pickup only.", "Bakery", "img/sellers/aunt-maes.jpg", "94501", 4.0, 37, True, False),
    ("Thadius Grimley's Shop", "grimleys-shop", "Pickles, preserves and small-batch charcuterie from a backyard smokehouse.", "Preserves", "img/sellers/grimleys.jpg", "94502", 3.0, 6, True, False),
]
# seller slug, name, description, price, unit, image
PRODUCTS = [
    ("alias-cupcakes", "Raspberry buttercream", "Chocolate cupcakes, raspberry buttercream.", 15, "dozen", "img/food/cupcakes.jpg"),
    ("alias-cupcakes", "Vanilla bean", "Classic vanilla with Madagascar bean frosting.", 12, "dozen", "img/food/chocolate-cupcakes.jpg"),
    ("alias-cupcakes", "Gluten-free lemon", "Almond flour, lemon curd centre.", 18, "dozen", "img/food/_bakery.jpg"),
    ("stephens-cakes", "Celebration cake", "8 inch, serves 12. Two days notice.", 45, "each", "img/food/cake.jpg"),
    ("stephens-cakes", "Brownies", "Fudgy, walnuts optional.", 14, "dozen", "img/food/brownies.jpg"),
    ("aunt-maes-bakery", "Sourdough loaf", "Naturally leavened, baked Saturdays.", 9, "loaf", "img/food/bread.jpg"),
    ("aunt-maes-bakery", "Oatmeal cookies", "Soft, with raisins.", 8, "dozen", "img/food/cookies.jpg"),
    ("aunt-maes-bakery", "Seasonal pie", "Apple or pumpkin this month.", 22, "each", "img/food/pie-slice.jpg"),
    ("grimleys-shop", "Dill pickles", "Quart jar, garlic forward.", 9, "jar", "img/food/pickles.jpg"),
    ("grimleys-shop", "Heirloom tomato jam", "Half pint.", 7, "jar", "img/food/heirloom-tomatoes.jpg"),
]
# name, slug, address, zip, website, hours, needs, image
FOODBANKS = [
    ("Alameda County Community Food Bank", "accfb", "7900 Edgewater Dr, Oakland, CA 94621", "94621", "https://www.accfb.org/", "Mon to Fri 8am to 4pm", "Canned beans, Rice, Peanut butter, Cooking oil, Diapers", "img/banks/accfb.jpg"),
    ("Alameda Food Bank", "alameda-food-bank", "1900 Thau Way, Alameda, CA 94501", "94501", "https://www.alamedafoodbank.org/", "Tue, Thu, Sat mornings", "Fresh produce, Eggs, Pasta, Canned tuna", "img/banks/afb.jpg"),
    ("California Association of Food Banks", "cafb", "1624 Franklin St #722, Oakland, CA 94612", "94612", "https://www.cafoodbanks.org/", "", "Volunteers, Shelf-stable milk, Cereal", "img/banks/cafb.jpg"),
    ("South Hayward Parish", "south-hayward-parish", "27287 Patrick Ave, Hayward, CA 94544", "94544", "https://southhaywardparish.org/", "Wed and Fri 10am to 1pm", "Canned soup, Baby formula, Toiletries", "img/banks/shp.jpg"),
]

C = FoodItem.Category
# name, category, image file under static/img/food (or "" for category fallback), common in Setup
FOOD = [
    ("Flour", C.PANTRY, "flour.jpg", True),
    ("Sugar", C.PANTRY, "sugar.jpg", True),
    ("Brown Sugar", C.PANTRY, "brown-sugar.jpg", False),
    ("Butter", C.DAIRY, "butter.jpg", True),
    ("Eggs", C.DAIRY, "eggs.jpg", True),
    ("Milk", C.DAIRY, "milk.jpg", True),
    ("Swiss Cheese", C.DAIRY, "swiss-cheese.jpg", False),
    ("Olive Oil", C.PANTRY, "olive-oil.jpg", True),
    ("Salt", C.PANTRY, "salt.jpg", True),
    ("Pepper", C.PANTRY, "pepper.jpg", True),
    ("Hot Sauce", C.PANTRY, "hot-sauce.jpg", True),
    ("Rice", C.PANTRY, "rice.jpg", True),
    ("Pasta", C.PANTRY, "pasta.jpg", True),
    ("Mac & Cheese", C.PANTRY, "mac-and-cheese.jpg", False),
    ("Onions", C.PRODUCE, "onions.jpg", True),
    ("Garlic", C.PRODUCE, "garlic.jpg", True),
    ("Tomatoes", C.PRODUCE, "tomatoes.jpg", False),
    ("Carrots", C.PRODUCE, "carrots.jpg", False),
    ("Spinach", C.PRODUCE, "spinach.jpg", False),
    ("Mangos", C.PRODUCE, "mango.jpg", False),
    ("Peppers", C.PRODUCE, "peppers.jpg", False),
    ("Potatoes", C.PRODUCE, "potatoes.jpg", False),
    ("Bread", C.BAKERY, "bread.jpg", True),
    ("Cupcakes", C.BAKERY, "cupcakes.jpg", False),
    ("Cookies", C.BAKERY, "cookies.jpg", False),
    ("Pie", C.BAKERY, "pies.jpg", False),
    ("Cake", C.BAKERY, "cake.jpg", False),
    ("Donuts", C.BAKERY, "donuts.jpg", False),
    ("Pickles", C.PREPARED, "pickles.jpg", False),
]

CUPBOARDS = {
    "sean": ["Flour", "Sugar", "Olive Oil", "Salt", "Pepper", "Hot Sauce", "Spinach", "Eggs"],
    "diana": ["Butter", "Milk", "Swiss Cheese", "Tomatoes", "Pickles", "Bread"],
    "james": ["Garlic", "Onions", "Rice", "Pasta", "Potatoes"],
    "jessica": ["Mangos", "Cupcakes", "Cookies", "Sugar", "Peppers"],
    "tom": ["Flour", "Rice", "Olive Oil"],
}

# owner, food, quantity, days until expiry, kwargs
SHARES = [
    ("sean", "Spinach", "1 bag", 2, dict(pickup_spot="Porch cooler", pickup_window="Weekday evenings")),
    ("diana", "Tomatoes", "3 tomatoes", 2, dict(pickup_spot="Front step", pickup_window="Any time after 5pm")),
    ("james", "Garlic", "3 heads", 12, dict(pickup_spot="Apartment 2B lobby")),
    ("jessica", "Mangos", "2 ripe", 3, dict(pickup_window="Weekends", note="Very ripe, eat soon")),
    ("tom", "Flour", "half a 5 lb bag", 90, dict(is_opened=True, pickup_spot="Garage side door")),
    ("diana", "Pickles", "1 jar", 30, dict(is_homemade=True, note="Dill, made in August")),
    ("jessica", "Cupcakes", "6", 1, dict(is_homemade=True, note="Contains nuts", pickup_window="Today before 8pm")),
    ("sean", "Eggs", "half a dozen", 9, dict(visibility=Share.Visibility.FRIENDS)),
]

# grocer, title, details, code, min_karma
COUPONS = [
    ("Whole Foods Market", "$10 off $50", "Any purchase of $50 or more. One per customer.", "KARMA10", 250),
    ("Safeway", "15% off produce", "Fresh fruit and vegetables, in store only.", "KARMA15", 150),
    ("Alameda Natural Grocery", "$5 off $25", "Welcome offer for Karmacopians.", "KARMA5", 0),
    ("Farmers Market", "Free tote bag", "Show this at the info booth, Saturdays 9 to 1.", "", 50),
]


def make_avatar(initial: str, rgb) -> bytes:
    from io import BytesIO

    from PIL import Image, ImageDraw, ImageFont

    size = 160
    im = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    d.ellipse((0, 0, size - 1, size - 1), fill=rgb + (255,))
    font_path = settings.BASE_DIR / "static" / "fonts" / "Roboto-Bold.ttf"
    font = ImageFont.truetype(str(font_path), 84)
    d.text((size / 2, size / 2 + 2), initial, font=font, fill="white", anchor="mm")
    buf = BytesIO()
    im.save(buf, "PNG")
    return buf.getvalue()


class Command(BaseCommand):
    help = "Seed the demo neighbourhood (users sean, diana, james, jessica; password karma1234)."

    def handle(self, *args, **options):
        today = timezone.localdate()

        # Food catalog: upsert so re-runs keep ids stable.
        foods = {}
        for name, category, image, common in FOOD:
            item, _ = FoodItem.objects.update_or_create(
                name=name,
                defaults={
                    "category": category,
                    "image": f"img/food/{image}" if image else "",
                    "is_common": common,
                },
            )
            foods[name] = item

        # Demo users: wipe and recreate.
        User.objects.filter(username__in=[u[0] for u in DEMO_USERS]).delete()
        users = {}
        for username, first, zip_code, rgb, _target in DEMO_USERS:
            user = User.objects.create_user(
                username=username,
                password=DEMO_PASSWORD,
                email=f"{username}@example.com",
                first_name=first,
            )
            profile = user.profile
            profile.zip_code = zip_code
            profile.setup_done = True
            profile.avatar.save(f"{username}.png", ContentFile(make_avatar(first[0], rgb)), save=False)
            profile.save()
            users[username] = user

        for i, a in enumerate(FRIEND_GROUP):
            for b in FRIEND_GROUP[i + 1 :]:
                Friendship.connect(users[a], users[b])
        # Tom just moved in and has asked Sean to connect.
        FriendRequest.objects.create(from_user=users["tom"], to_user=users["sean"])

        for username, items in CUPBOARDS.items():
            for food_name in items:
                CupboardItem.objects.create(owner=users[username], food_item=foods[food_name])

        # A little history so profiles are not empty: Diana gave Sean carrots last week.
        past = Share.objects.create(
            owner=users["diana"], food_item=foods["Carrots"], quantity="a bunch",
            expires_on=today - timedelta(days=2),
        )
        claim = claim_share(past, users["sean"])
        accept_claim(claim, users["diana"])
        complete_share(past, users["diana"])

        # Open shares that match the mockups.
        for owner, food_name, qty, days, extra in SHARES:
            cupboard_item = CupboardItem.objects.filter(owner=users[owner], food_item=foods[food_name]).first()
            Share.objects.create(
                owner=users[owner],
                cupboard_item=cupboard_item,
                food_item=foods[food_name],
                quantity=qty,
                expires_on=today + timedelta(days=days),
                **extra,
            )

        # Jessica has already asked Sean for the spinach, so his inbox is not empty.
        spinach = Share.objects.get(owner=users["sean"], food_item=foods["Spinach"], status=Share.Status.OPEN)
        claim_share(spinach, users["jessica"])

        # James is picking up Diana's bread; they have started coordinating.
        bread = Share.objects.create(
            owner=users["diana"], food_item=foods["Bread"], quantity="1 loaf",
            expires_on=today + timedelta(days=3), pickup_spot="Front step", pickup_window="After 6pm",
        )
        bread_claim = claim_share(bread, users["james"])
        accept_claim(bread_claim, users["diana"])
        post_message(bread.thread, users["diana"], "Hey James! It's on the front step in a paper bag.")
        post_message(bread.thread, users["james"], "Perfect, I'll swing by after work. Thanks!")

        # Jessica needs Swiss cheese; Diana has some in her Cupboard, so she can offer.
        create_request(users["jessica"], "Swiss Cheese", "a couple of slices", "For a sandwich tonight")

        # Local Sellers and their products.
        Product.objects.filter(seller__slug__in=[s[1] for s in SELLERS]).delete()
        for name, slug, blurb, category, image, zip_code, rating, count, pickup, delivery in SELLERS:
            seller, _ = Seller.objects.update_or_create(
                slug=slug,
                defaults=dict(name=name, blurb=blurb, category=category, image=image, zip_code=zip_code,
                              rating=rating, rating_count=count, pickup=pickup, delivery=delivery, is_active=True),
            )
            for s_slug, p_name, desc, price, unit, p_image in PRODUCTS:
                if s_slug == slug:
                    Product.objects.create(seller=seller, name=p_name, description=desc, price=price, unit=unit, image=p_image)

        # Food banks. Needs are illustrative until real partner data replaces them.
        for name, slug, address, zip_code, website, hours, needs, image in FOODBANKS:
            FoodBank.objects.update_or_create(
                slug=slug,
                defaults=dict(name=name, address=address, zip_code=zip_code, website=website,
                              hours=hours, needs=needs, image=image, is_active=True),
            )

        # Grocer coupons for Promotions and the fallback flow.
        for grocer, title, details, code, min_karma in COUPONS:
            Coupon.objects.update_or_create(
                grocer=grocer, title=title,
                defaults={"details": details, "code": code, "min_karma": min_karma, "is_active": True},
            )

        # Top up Karma to the scores shown in the mockups.
        for username, _first, _zip, _rgb, target in DEMO_USERS:
            current = KarmaEvent.score_for(users[username])
            if target - current:
                KarmaEvent.award(users[username], KarmaEvent.Reason.SEED, delta=target - current)

        self.stdout.write(self.style.SUCCESS(
            f"Seeded {len(users)} demo users (password: {DEMO_PASSWORD}), "
            f"{FoodItem.objects.count()} foods, {Share.objects.filter(status='open').count()} open shares, "
            f"{Coupon.objects.count()} coupons, {Seller.objects.count()} sellers, {FoodBank.objects.count()} food banks."
        ))
