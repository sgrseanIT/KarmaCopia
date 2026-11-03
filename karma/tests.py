import pytest
from django.urls import reverse

PAGES = ["board", "cupboard", "sellers", "requests", "network", "foodbanks", "promotions", "settings"]


@pytest.mark.django_db
@pytest.mark.parametrize("name", PAGES)
def test_nav_pages_render(client, name):
    response = client.get(reverse(name))
    assert response.status_code == 200
    assert b"Karmacopia" in response.content
