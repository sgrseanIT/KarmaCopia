"""Emails the app sends to members. Plain text, one link to the thing, one to turn it off.

Sending never raises: a mail server that is down must not stop a claim, an offer or a
message from going through. Failures are logged.
"""

from __future__ import annotations

import logging
from contextlib import contextmanager

from django.conf import settings
from django.core.mail import EmailMessage
from django.urls import reverse

logger = logging.getLogger(__name__)

_muted = False


@contextmanager
def muted():
    """Send nothing inside this block. The demo seed uses it: its neighbours are fictional."""
    global _muted
    before, _muted = _muted, True
    try:
        yield
    finally:
        _muted = before


def absolute(path: str) -> str:
    """A link on this instance's own address."""
    return f"{settings.SITE_URL}{path}"


def send(user, subject: str, lines: list[str], link: str, preference: str) -> bool:
    """Email one member. Returns True if a message was handed to the mail server."""
    if _muted or not user.email:
        return False
    body = "\n".join(
        [
            f"Hi {user.profile.display_name},",
            "",
            *lines,
            "",
            link,
            "",
            "--",
            f'You get this because "{preference}" is switched on.',
            f"Turn it off in Settings: {absolute(reverse('settings'))}",
        ]
    )
    try:
        return bool(EmailMessage(f"Karmacopia: {subject}", body, None, [user.email]).send())
    except Exception:  # noqa: BLE001 - whatever the mail server did, the caller carries on
        logger.exception("Could not email user %s (%s)", user.pk, subject)
        return False


def claim_made(claim) -> bool:
    """Someone asked to take a Share: tell its owner."""
    share = claim.share
    owner = share.owner
    if not owner.profile.notify_requests:
        return False
    who = claim.claimant.profile.display_name
    return send(
        owner,
        f"{who} would like your {share.title.lower()}",
        [
            f"{who} asked for the {share.title.lower()} you put on the Karma Board.",
            "Open it to accept or decline:",
        ],
        absolute(reverse("share_detail", args=[share.pk])),
        "Someone asks for my food",
    )


def offer_made(offer) -> bool:
    """A neighbour offered on a Request: tell the requester."""
    request = offer.request
    requester = request.requester
    if not requester.profile.notify_requests:
        return False
    who = offer.offerer.profile.display_name
    return send(
        requester,
        f"{who} has {request.title.lower()} for you",
        [
            f"You asked your neighbours for {request.title.lower()}, and {who} has some.",
            "Open your request to accept the offer:",
        ],
        absolute(reverse("request_detail", args=[request.pk])),
        "Someone asks for my food",
    )
