from django.conf import settings
from django.http import HttpResponse
from django.shortcuts import redirect
from django.urls import reverse
from django.utils.http import urlencode

from .models import TermsAcceptance

# Reachable without accepting: the documents themselves, the acceptance page and sign-out.
EXEMPT_URL_NAMES = {"terms", "privacy", "safety", "terms_accept", "logout", "pilot_metrics"}
SESSION_KEY = "terms_accepted_version"


class TermsMiddleware:
    """Send a signed-in member who has not accepted the current terms to the acceptance page.

    Raising settings.TERMS_VERSION is all it takes to ask everyone again.
    """

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        return self.get_response(request)

    def process_view(self, request, view_func, view_args, view_kwargs):
        user = getattr(request, "user", None)
        if user is None or not user.is_authenticated:
            return None
        match = request.resolver_match
        if match and (match.url_name in EXEMPT_URL_NAMES or match.app_name == "admin"):
            return None
        if request.path.startswith(("/" + settings.STATIC_URL.lstrip("/"), "/" + settings.MEDIA_URL.lstrip("/"))):
            return None
        version = settings.TERMS_VERSION
        if request.session.get(SESSION_KEY) == version:
            return None
        if TermsAcceptance.has_current(user):
            request.session[SESSION_KEY] = version
            return None

        accept_url = reverse("terms_accept")
        if getattr(request, "htmx", False):
            if match and match.url_name == "inbox_badge":
                # The background poll: answer with nothing so it neither loops nor swaps a page in.
                return HttpResponse(status=204)
            response = HttpResponse(status=204)
            response["HX-Redirect"] = accept_url
            return response
        target = request.get_full_path() if request.method == "GET" else ""
        return redirect(f"{accept_url}?{urlencode({'next': target})}" if target else accept_url)
