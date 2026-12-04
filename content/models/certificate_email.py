from django.conf import settings
from django.db import models


class CertificateEmailBatch(models.Model):
    """Audit the Studio submission to Relay, not downstream delivery."""

    class Receipt(models.TextChoices):
        UNKNOWN = "unknown", "Relay response unconfirmed"
        REJECTED = "rejected", "Relay did not accept the batch"
        ACKNOWLEDGED = "acknowledged", "Relay acknowledged the batch"

    project = models.ForeignKey("content.CourseProject", on_delete=models.CASCADE)
    actor = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True)
    created_at = models.DateTimeField(auto_now_add=True)
    reference = models.CharField(max_length=100)
    snapshot_digest = models.CharField(max_length=64)
    recipient_count = models.PositiveIntegerField()
    receipt = models.CharField(max_length=12, choices=Receipt, default=Receipt.UNKNOWN)
    queued_count = models.PositiveIntegerField(default=0)
    skipped_count = models.PositiveIntegerField(default=0)
    replayed_count = models.PositiveIntegerField(default=0)

    class Meta:
        ordering = ["-pk"]
