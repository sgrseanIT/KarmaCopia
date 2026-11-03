from django.contrib.auth import views as auth_views
from django.urls import path

from . import views

urlpatterns = [
    path("", views.splash, name="splash"),
    path("signup/", views.signup, name="signup"),
    path(
        "login/",
        auth_views.LoginView.as_view(template_name="karma/login.html", redirect_authenticated_user=True),
        name="login",
    ),
    path("logout/", auth_views.LogoutView.as_view(), name="logout"),
    path("setup/", views.setup, name="setup"),
    path("board/", views.board, name="board"),
    path("shares/new/", views.share_create, name="share_create"),
    path("shares/<int:pk>/", views.share_detail, name="share_detail"),
    path("shares/<int:pk>/<slug:action>/", views.share_action, name="share_action"),
    path("cupboard/", views.cupboard, name="cupboard"),
    path("cupboard/add/", views.cupboard_add, name="cupboard_add"),
    path("cupboard/<int:pk>/remove/", views.cupboard_remove, name="cupboard_remove"),
    path("inbox/", views.inbox, name="inbox"),
    path("me/", views.me, name="me"),
    path("karma/", views.karma, name="karma"),
    path("sellers/", views.placeholder, {"page": "sellers"}, name="sellers"),
    path("foodbanks/", views.placeholder, {"page": "foodbanks"}, name="foodbanks"),
    path("promotions/", views.placeholder, {"page": "promotions"}, name="promotions"),
    path("network/", views.placeholder, {"page": "network"}, name="network"),
    path("settings/", views.placeholder, {"page": "settings"}, name="settings"),
]
