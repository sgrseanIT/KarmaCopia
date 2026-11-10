"""Load the food catalog and the Setup staples. Creates nothing else.

Re-runnable: rows are matched by name, so a second run changes nothing. Foods that people
typed in themselves are left alone.
"""

from django.core.management.base import BaseCommand

from karma.models import FoodItem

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


class Command(BaseCommand):
    help = "Load the food catalog, including which items the Setup checklist offers."

    def handle(self, *args, **options):
        created = 0
        for name, category, image, common in FOOD:
            _, was_created = FoodItem.objects.update_or_create(
                name=name,
                defaults={
                    "category": category,
                    "image": f"img/food/{image}" if image else "",
                    "is_common": common,
                },
            )
            created += was_created
        if options["verbosity"]:
            self.stdout.write(self.style.SUCCESS(
                f"Food catalog: {len(FOOD)} items, {created} new, "
                f"{sum(1 for row in FOOD if row[3])} offered in Setup."
            ))
