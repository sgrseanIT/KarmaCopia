"""Create or repair the one real admin account, and make sure no demo user is staff.

    manage.py ensure_admin [--password-file PATH]

The admin's password comes from DJANGO_ADMIN_PASSWORD if set; otherwise a random one is
generated and written to --password-file (default: ADMIN_PASSWORD_FILE env, else
printed once to stdout). The demo accounts used by the one-tap demo login are stripped
of staff and superuser rights every time this runs.
"""

import os
import secrets
from pathlib import Path

from django.contrib.auth import get_user_model
from django.core.management.base import BaseCommand

DEMO_USERNAMES = ["sean", "diana", "james", "jessica", "tom"]
ADMIN_USERNAME = "admin"


class Command(BaseCommand):
    help = "Ensure the admin account exists with a strong password and demo users are not staff."

    def add_arguments(self, parser):
        parser.add_argument("--password-file", default=os.environ.get("ADMIN_PASSWORD_FILE", ""))
        parser.add_argument("--rotate", action="store_true", help="Set a new password even if the admin exists")

    def handle(self, *args, **options):
        User = get_user_model()
        demoted = User.objects.filter(username__in=DEMO_USERNAMES).filter(
            is_staff=True
        ) | User.objects.filter(username__in=DEMO_USERNAMES).filter(is_superuser=True)
        n = demoted.distinct().update(is_staff=False, is_superuser=False)
        if n:
            self.stdout.write(f"Removed staff rights from {n} demo user(s).")

        admin, created = User.objects.get_or_create(
            username=ADMIN_USERNAME, defaults={"is_staff": True, "is_superuser": True, "first_name": "Admin"}
        )
        if not (admin.is_staff and admin.is_superuser):
            admin.is_staff = admin.is_superuser = True
            admin.save(update_fields=["is_staff", "is_superuser"])
        if admin.profile.setup_done is False:
            admin.profile.setup_done = True
            admin.profile.save(update_fields=["setup_done"])

        if created or options["rotate"] or not admin.has_usable_password():
            password = os.environ.get("DJANGO_ADMIN_PASSWORD") or secrets.token_urlsafe(18)
            admin.set_password(password)
            admin.save(update_fields=["password"])
            path = options["password_file"]
            if path:
                p = Path(path)
                p.write_text(password + "\n")
                try:
                    p.chmod(0o600)
                except OSError:
                    pass
                self.stdout.write(self.style.SUCCESS(f"Admin '{ADMIN_USERNAME}' password written to {p}"))
            else:
                self.stdout.write(self.style.SUCCESS(f"Admin '{ADMIN_USERNAME}' password: {password}"))
        else:
            self.stdout.write(f"Admin '{ADMIN_USERNAME}' already set up; password unchanged (use --rotate to change).")
