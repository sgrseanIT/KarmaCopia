"""A small per-client rate limit for abuse-prone endpoints.

Counts live in Django's cache. With the default local-memory cache each gunicorn worker
keeps its own count, so the effective limit is roughly limit x workers; good enough to
blunt scripted sign-ups and password guessing without another service. Point CACHES at
Redis or the database cache for an exact limit.
"""

from functools import wraps

from django.core.cache import cache
from django.http import HttpResponse


def client_ip(request) -> str:
    # Behind Cloudflare only Cloudflare reaches gunicorn, so its header is trustworthy;
    # on the LAN or in development fall back to the socket address.
    return request.META.get("HTTP_CF_CONNECTING_IP") or request.META.get("REMOTE_ADDR", "unknown")


def over_limit(scope: str, ident, limit: int) -> bool:
    """True once `ident` has used up its attempts in the current window."""
    return cache.get(f"throttle:{scope}:{ident}", 0) >= limit


def count_attempt(scope: str, ident, window_seconds: int) -> None:
    """Record one attempt. The window starts at the first attempt."""
    key = f"throttle:{scope}:{ident}"
    if cache.get(key, 0) == 0:
        cache.set(key, 1, timeout=window_seconds)
    else:
        try:
            cache.incr(key)
        except ValueError:
            cache.set(key, 1, timeout=window_seconds)


def throttle(scope: str, limit: int, window_seconds: int, methods=("POST",)):
    """Allow `limit` requests per client per window on the given methods, else 429."""

    def decorator(view):
        @wraps(view)
        def wrapped(request, *args, **kwargs):
            if request.method in methods:
                ident = client_ip(request)
                if over_limit(scope, ident, limit):
                    resp = HttpResponse("Too many attempts. Please wait a few minutes and try again.", status=429)
                    resp["Retry-After"] = str(window_seconds)
                    return resp
                count_attempt(scope, ident, window_seconds)
            return view(request, *args, **kwargs)

        return wrapped

    return decorator
