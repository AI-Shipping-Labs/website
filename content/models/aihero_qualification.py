"""Allowed values for qualification captured on an AI Hero Enrollment."""

from django.db import models

PROJECT_MAX_LENGTH = 1000


class CallConsent(models.TextChoices):
    YES = 'yes', 'Yes'
    NOT_NOW = 'not_now', 'Not now'


class Payer(models.TextChoices):
    SELF = 'self', "I'd pay myself"
    EMPLOYER = 'employer', 'My employer would pay'
    EMPLOYER_APPROVAL = 'employer_approval', "I'd need my employer's approval"
    CANNOT_PAY = 'cannot_pay', "I can't pay that"


class Segment(models.TextChoices):
    PROJECT = 'project', 'Project'
    LEARNER = 'learner', 'Learner'
