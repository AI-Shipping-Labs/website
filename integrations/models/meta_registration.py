"""First-party Meta attribution and durable registration delivery state."""

import uuid

from django.conf import settings
from django.db import models

__all__ = ["MetaAttribution", "MetaRegistration", "MetaSuppression"]


class MetaAttribution(models.Model):
    user = models.OneToOneField(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)
    fbc = models.CharField(max_length=280, blank=True)
    fbp = models.CharField(max_length=100, blank=True)
    dataset_id = models.CharField(max_length=24)
    intercepted = models.BooleanField(default=False)


class MetaRegistration(models.Model):
    user = models.OneToOneField(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)
    event_id = models.UUIDField(default=uuid.uuid4, unique=True, editable=False)
    completed_at = models.DateTimeField()
    user_agent = models.CharField(max_length=512, blank=True)
    dataset_id = models.CharField(max_length=24)
    intercepted = models.BooleanField(default=False)
    browser_consumed_at = models.DateTimeField(null=True)
    sent_at = models.DateTimeField(null=True)
    finished_at = models.DateTimeField(null=True)

    class Meta:
        indexes = [models.Index(fields=["finished_at", "completed_at"])]


class MetaSuppression(models.Model):
    # The digest is keyed separately from Meta's customer-matching email hash.
    email_key = models.CharField(max_length=64, unique=True, editable=False)
