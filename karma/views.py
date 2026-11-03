from django.shortcuts import render

# Side-nav entries in the order the mockup shows them.
NAV = [
    ("board", "Karma Board", "⌂"),
    ("cupboard", "Cupboard", "☖"),
    ("sellers", "Local Sellers", "⌂"),
    ("requests", "Requests", "✉"),
    ("network", "Karma Network", "☺"),
    ("foodbanks", "Food Banks", "☖"),
    ("promotions", "Promotions", "$"),
]

PAGE_TITLES = {name: label for name, label, _ in NAV}
PAGE_TITLES["settings"] = "Settings"


def nav_context(active):
    from django.urls import reverse

    return {
        "nav_items": [
            {"url": reverse(name), "label": label, "icon": icon, "active": name == active}
            for name, label, icon in NAV
        ]
    }


def board(request):
    return render(request, "karma/board.html", nav_context("board"))


def placeholder(request, page):
    ctx = nav_context(page)
    ctx["page_title"] = PAGE_TITLES[page]
    return render(request, "karma/placeholder.html", ctx)
