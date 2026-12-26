"""Record a verified objection to Meta processing."""

import getpass
import sys

from django.core.exceptions import ValidationError
from django.core.management.base import BaseCommand, CommandError
from django.core.validators import validate_email

from accounts.services.email_resolution import normalize_email
from integrations.meta.privacy import suppress_email


class Command(BaseCommand):
    help = "Suppress Meta measurement for an address supplied on stdin."

    def handle(self, *args, **options):
        supplied = getpass.getpass("Email: ") if sys.stdin.isatty() else sys.stdin.readline(320)
        email = normalize_email(supplied)
        try:
            validate_email(email)
        except ValidationError:
            raise CommandError("Supply one valid email on stdin.") from None
        suppress_email(email)
        self.stdout.write("Meta measurement suppression recorded.")
