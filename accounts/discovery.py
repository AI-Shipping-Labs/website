from django.db import models


class HeardFrom(models.TextChoices):
    """Keep these reporting categories aligned with DTC course registration."""

    FRIEND = "friend", "A friend or colleague recommended it"
    GOOGLE = "google", "Google search"
    YOUTUBE = "youtube", "YouTube"
    LINKEDIN = "linkedin", "LinkedIn"
    X = "x", "X (Twitter)"
    NEWSLETTER = "newsletter", "AI Shipping Labs newsletter"
    PODCAST = "podcast", "A podcast"
    OTHER = "other", "Other"


HEARD_FROM_OTHER_MAX_LENGTH = 255
