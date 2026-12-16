import uuid

from community_base.coursework.deadlines import deadline_is_due
from django.conf import settings
from django.core.exceptions import ValidationError
from django.core.validators import MinValueValidator, URLValidator
from django.db import models
from django.db.models import Q
from django.utils import timezone

SUBMISSION_STATUS_CHOICES = [
    ('submitted', 'Submitted'),
    ('in_review', 'In Review'),
    ('review_complete', 'Review Complete'),
    ('certified', 'Certified'),
]


class ProjectState(models.TextChoices):
    """CMP's ProjectState (courses/models/project.py), same codes and names."""

    CLOSED = 'CL', 'Closed'
    COLLECTING_SUBMISSIONS = 'CS', 'Collecting submissions'
    PEER_REVIEWING = 'PR', 'Peer reviewing'
    COMPLETED = 'CO', 'Completed'


class CourseProject(models.Model):
    """A project attempt, date-free only for an actual self-paced cohort."""

    course = models.ForeignKey(
        'cb_curriculum.Course', on_delete=models.CASCADE,
        related_name='course_projects',
    )
    cohort = models.ForeignKey(
        'content.Cohort', on_delete=models.SET_NULL, null=True, blank=True,
        related_name='course_projects',
    )
    module = models.ForeignKey(
        'cb_curriculum.Module', on_delete=models.SET_NULL, null=True, blank=True,
        related_name='course_projects',
    )
    slug = models.SlugField(max_length=100)
    title = models.CharField(max_length=200)
    submission_due_at = models.DateTimeField(null=True, blank=True)
    review_due_at = models.DateTimeField(null=True, blank=True)
    review_deadline_rescheduled_from = models.DateTimeField(null=True, blank=True, editable=False)
    state = models.CharField(
        max_length=2, choices=ProjectState.choices,
        default=ProjectState.COLLECTING_SUBMISSIONS,
        db_default=ProjectState.COLLECTING_SUBMISSIONS.value,
    )
    peer_review_count = models.PositiveSmallIntegerField(
        null=True, blank=True,
        validators=[MinValueValidator(1)],
        help_text='Reviews per learner; blank uses the course setting.',
    )
    evaluation_criteria = models.JSONField(default=list, blank=True, db_default=[])
    criteria_set = models.ForeignKey(
        'content.ProjectCriteriaSet', on_delete=models.RESTRICT,
        related_name='attempts', null=True, blank=True, editable=False,
    )
    criteria_set_operator_managed = models.BooleanField(default=False, db_default=False, editable=False)

    class Meta:
        ordering = ['submission_due_at', 'pk']
        constraints = [
            models.UniqueConstraint(
                fields=['course', 'slug'],
                name='course_project_course_slug_unique',
            ),
        ]

    def clean(self):
        super().clean()
        errors = {}
        if self.cohort_id and self.course_id and self.cohort.course_id != self.course_id:
            errors['cohort'] = 'The cohort must belong to this course.'
        if self.module_id and self.course_id and self.module.course_id != self.course_id:
            errors['module'] = 'The module must belong to this course.'
        if self.criteria_set_id and self.course_id and self.criteria_set.course_id != self.course_id:
            errors['criteria_set'] = 'The evaluation criteria set must belong to this course.'
        errors.update(self._deadline_errors())
        if errors:
            raise ValidationError(errors)

    def _deadline_errors(self):
        if self.is_self_paced:
            if self.submission_due_at is None and self.review_due_at is None:
                return {}
            return {
                'submission_due_at': 'Self-paced attempts must not have fixed deadlines.',
                'review_due_at': 'Self-paced attempts must not have fixed deadlines.',
            }
        if self.submission_due_at is None or self.review_due_at is None:
            return {
                'submission_due_at': 'Dated and unscoped attempts require both deadlines.',
                'review_due_at': 'Dated and unscoped attempts require both deadlines.',
            }
        if self.review_due_at <= self.submission_due_at:
            return {'review_due_at': 'Review deadline must follow submission deadline.'}
        return {}

    def __str__(self):
        return f'{self.course.title} - {self.title}'

    @property
    def is_self_paced(self):
        """Whether this attempt belongs to an actual self-paced cohort."""
        return bool(self.cohort_id and self.cohort.mode == 'self_paced')

    def is_submission_open(self, now=None):
        """Dated submissions close at the effective cutoff or a manual transition."""
        if self.is_self_paced:
            return True
        return self.state == ProjectState.COLLECTING_SUBMISSIONS and not self._deadline_reached(
            self.submission_due_at, now,
        )

    def is_review_open(self, now=None):
        """Dated reviews close at the effective cutoff or a manual transition."""
        if self.is_self_paced:
            return True
        return self.state == ProjectState.PEER_REVIEWING and not self._deadline_reached(
            self.review_due_at, now,
        )

    def _deadline_reached(self, deadline, now):
        if not self.cohort_id:
            return False
        return deadline_is_due(deadline, now or timezone.now())

    def is_completed(self):
        """Dated: results are visible only once staff move it to Completed."""
        return not self.is_self_paced and self.state == ProjectState.COMPLETED


class ProjectSubmissionQuerySet(models.QuerySet):
    def publicly_publishable(self):
        """Submissions whose learner consented to public publishing.

        Any public listing or page built from submissions must start here.
        """
        return self.filter(
            publish_consent=True,
            publish_consent_at__isnull=False,
            publish_opted_out_at__isnull=True,
        )

    def opted_out_of_publishing(self):
        """Submissions whose learner explicitly opted out of public publishing."""
        return self.filter(
            publish_consent=False,
            publish_opted_out_at__isnull=False,
        )


class ProjectSubmission(models.Model):
    """A student's submitted project for a course."""

    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        # ``aisl_`` prefix: community_base.coursework.ProjectSubmission.student
        # owns ``project_submissions`` on User (#1696 F2).
        related_name='aisl_project_submissions',
    )
    course = models.ForeignKey(
        'cb_curriculum.Course',
        on_delete=models.CASCADE,
        related_name='project_submissions',
    )
    course_project = models.ForeignKey(
        CourseProject,
        on_delete=models.CASCADE,
        null=True,
        blank=True,
        related_name='submissions',
    )
    cohort = models.ForeignKey(
        'content.Cohort',
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='project_submissions',
        help_text="Set if student is in a cohort; null for self-paced.",
    )
    project_url = models.URLField(max_length=500)
    description = models.TextField(blank=True, default='')
    # Shared project submission form fields (issue #1777). ``project_url``
    # stores the shared form's ``github_link`` value; ``description`` stays
    # for legacy records and reviewer context.
    commit_id = models.CharField(
        max_length=40,
        blank=True,
        # db_default keeps rolling-deploy inserts valid while old images
        # without the column still write (scripts/check_migration_safety.py).
        db_default='',
        default='',
        help_text='Short commit hash (7-40 hex characters) of the reviewed version.',
    )
    learning_in_public_links = models.JSONField(
        default=list,
        blank=True,
        db_default=[],
        help_text='Public progress post links, capped by the shared form contract.',
    )
    time_spent = models.FloatField(
        null=True,
        blank=True,
        help_text='Hours the learner spent on the project.',
    )
    status = models.CharField(
        max_length=20,
        choices=SUBMISSION_STATUS_CHOICES,
        default='submitted',
    )
    submitted_at = models.DateTimeField(auto_now_add=True)
    # Set when staff recorded this submission for the learner through
    # ``POST /api/submissions/on-behalf``; cleared when the learner saves
    # the submission form themselves.
    submitted_on_behalf_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='+',
    )
    on_behalf_note = models.TextField(blank=True, default='', db_default='')
    batch_assigned_at = models.DateTimeField(null=True, blank=True)
    review_batch = models.ForeignKey(
        'content.PeerReviewBatch',
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='submissions',
    )
    batch_position = models.PositiveSmallIntegerField(null=True, blank=True)
    review_deadline = models.DateTimeField(null=True, blank=True)
    certificate_issued_at = models.DateTimeField(null=True, blank=True)
    # Public sharing preference recorded from the project submission form.
    # The form defaults the checkbox to checked; unchecking records explicit
    # opt-out with a timestamp. Historical rows predate the prompt and remain
    # undecided (False with both timestamps null).
    publish_consent = models.BooleanField(
        default=False,
        db_default=False,
        help_text='Learner agreed to publish this project publicly.',
    )
    publish_consent_at = models.DateTimeField(
        null=True,
        blank=True,
        help_text='When the learner gave publish consent; empty when withdrawn.',
    )
    publish_opted_out_at = models.DateTimeField(
        null=True,
        blank=True,
        help_text='When the learner opted out of publishing publicly.',
    )

    objects = ProjectSubmissionQuerySet.as_manager()

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=['user', 'course'],
                condition=Q(course_project__isnull=True),
                name='legacy_submission_user_course_unique',
            ),
            models.UniqueConstraint(
                fields=['user', 'course_project'],
                name='submission_user_course_project_unique',
            ),
        ]
        ordering = ['-submitted_at']

    def clean(self):
        super().clean()
        errors = {}
        if self.course_project_id:
            if self.course_id and self.course_project.course_id != self.course_id:
                errors['course_project'] = 'The project attempt must belong to this course.'
            if (self.course_project.cohort_id
                    and self.course_project.cohort_id != self.cohort_id):
                errors['cohort'] = 'The cohort must match the project attempt.'
        if errors:
            raise ValidationError(errors)

    def __str__(self):
        return f'{self.user} - {self.course.title} ({self.status})'


class PeerReview(models.Model):
    """One student's review of another student's submission."""

    submission = models.ForeignKey(
        ProjectSubmission,
        on_delete=models.CASCADE,
        related_name='reviews',
    )
    reviewer = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name='peer_reviews_given',
    )
    score = models.IntegerField(
        null=True, blank=True,
        help_text="Numeric score from 1 to 5.",
    )
    feedback = models.TextField(blank=True, default='')
    criteria_scores = models.JSONField(default=dict, blank=True, db_default={})
    is_complete = models.BooleanField(default=False)
    assigned_at = models.DateTimeField(auto_now_add=True)
    completed_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        unique_together = [('submission', 'reviewer')]
        ordering = ['-assigned_at']

    def __str__(self):
        status = 'complete' if self.is_complete else 'pending'
        return f'Review by {self.reviewer} on {self.submission} ({status})'


class CourseCertificate(models.Model):
    """Certificate of completion for a course."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name='course_certificates',
    )
    course = models.ForeignKey(
        'cb_curriculum.Course',
        on_delete=models.CASCADE,
        related_name='certificates',
    )
    issued_at = models.DateTimeField(auto_now_add=True)
    recipient_name = models.CharField(max_length=200, blank=True, default='', db_default='')
    submission = models.ForeignKey(
        ProjectSubmission,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='certificates',
    )
    pdf_url = models.URLField(
        blank=True,
        default='',
        max_length=500,
        validators=[URLValidator(schemes=['http', 'https'])],
        help_text=(
            'Optional external URL to a PDF version of the certificate. '
            'Surfaced as a Download PDF button on the public cert page.'
        ),
    )
    # Soft-revoke fields (issue #949). A revoked certificate is retained
    # (the public /certificates/<uuid> page stays reachable and renders a
    # "revoked" state) so shared links never 404 and the audit trail is
    # preserved. Revocation is reversible by clearing all three fields.
    revoked_at = models.DateTimeField(null=True, blank=True)
    revoked_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='+',
        help_text='Staff user who revoked this certificate.',
    )
    revoked_reason = models.CharField(max_length=200, blank=True, default='')

    class Meta:
        unique_together = [('user', 'course')]

    def __str__(self):
        return f'Certificate: {self.user} - {self.course.title}'

    def get_absolute_url(self):
        return f'/certificates/{self.id}'

    @property
    def is_revoked(self):
        """True when this certificate has been revoked."""
        return self.revoked_at is not None
