"""Self-paced peer review mini-batch model."""

from django.db import models
from django.utils import timezone

SELF_PACED_BATCH_SIZE = 4
SELF_PACED_REVIEW_DAYS = 7

BATCH_STATUS_OPEN = 'open'
BATCH_STATUS_CLOSED = 'closed'
BATCH_STATUS_EXPIRED = 'expired'

BATCH_STATUS_CHOICES = [
    (BATCH_STATUS_OPEN, 'Open'),
    (BATCH_STATUS_CLOSED, 'Closed'),
    (BATCH_STATUS_EXPIRED, 'Expired'),
]


class PeerReviewBatch(models.Model):
    """A rolling mini-batch of up to 4 learners for self-paced peer review."""

    course = models.ForeignKey(
        'cb_curriculum.Course',
        on_delete=models.CASCADE,
        related_name='peer_review_batches',
    )
    course_project = models.ForeignKey(
        'content.CourseProject',
        on_delete=models.CASCADE,
        null=True,
        blank=True,
        related_name='review_batches',
    )
    cohort = models.ForeignKey(
        'content.Cohort',
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='peer_review_batches',
    )
    status = models.CharField(
        max_length=16,
        choices=BATCH_STATUS_CHOICES,
        default=BATCH_STATUS_OPEN,
        db_default=BATCH_STATUS_OPEN,
    )
    max_size = models.PositiveSmallIntegerField(
        default=SELF_PACED_BATCH_SIZE,
        db_default=SELF_PACED_BATCH_SIZE,
    )
    closed_at = models.DateTimeField(null=True, blank=True)
    review_deadline = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['created_at', 'pk']

    def __str__(self):
        return f'Batch #{self.pk} ({self.course.slug}, {self.status})'

    def is_review_open(self, now=None):
        """Return True while the batch has not passed its 7-day review deadline."""
        if self.status == BATCH_STATUS_EXPIRED:
            return False
        if self.review_deadline is None:
            return True
        current = now or timezone.now()
        return current <= self.review_deadline
