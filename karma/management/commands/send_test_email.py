"""Send one test email, to check the mail settings on an instance.

    manage.py send_test_email you@example.com
"""

from django.conf import settings
from django.core.mail import EmailMessage, mailers
from django.core.management.base import BaseCommand, CommandError


class Command(BaseCommand):
    help = "Send a test email to the given address using this instance's mail settings."

    def add_arguments(self, parser):
        parser.add_argument("address")

    def handle(self, *args, **options):
        address = options["address"]
        backend = type(mailers.default).__module__.rsplit(".", 1)[-1]
        body = (
            "This is a test email from Karmacopia.\n\n"
            f"Instance: {settings.SITE_URL}\n"
            f"From: {settings.DEFAULT_FROM_EMAIL}\n\n"
            "If you are reading this, email delivery works."
        )
        try:
            sent = EmailMessage("Karmacopia test email", body, None, [address]).send()
        except Exception as exc:  # noqa: BLE001 - report whatever the mail server said
            raise CommandError(f"Sending failed ({backend} backend): {exc}") from exc
        if not sent:
            raise CommandError(f"The {backend} backend did not accept the message.")
        self.stdout.write(self.style.SUCCESS(f"Sent a test email to {address} using the {backend} backend."))
