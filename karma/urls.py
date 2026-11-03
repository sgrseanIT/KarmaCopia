from django.urls import path

from . import views

urlpatterns = [
    path("", views.board, name="board"),
    path("cupboard/", views.placeholder, {"page": "cupboard"}, name="cupboard"),
    path("sellers/", views.placeholder, {"page": "sellers"}, name="sellers"),
    path("requests/", views.placeholder, {"page": "requests"}, name="requests"),
    path("network/", views.placeholder, {"page": "network"}, name="network"),
    path("foodbanks/", views.placeholder, {"page": "foodbanks"}, name="foodbanks"),
    path("promotions/", views.placeholder, {"page": "promotions"}, name="promotions"),
    path("settings/", views.placeholder, {"page": "settings"}, name="settings"),
]
