from django.conf import settings
from django.db import models

__all__ = ["SignupGoogleClick"]

GCLID_MAX_LENGTH = 256


class SignupGoogleClick(models.Model):
    """The account's first recorded Google click at signup or AI Hero enrollment."""

    user = models.OneToOneField(
        settings.AUTH_USER_MODEL,
        related_name="signup_google_click",
        on_delete=models.CASCADE,
    )
    signup_gclid = models.CharField(max_length=GCLID_MAX_LENGTH)
    signup_gclid_ts = models.DateTimeField()
