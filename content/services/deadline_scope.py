"""Eligibility for dated, published AISL coursework mail."""

from content.models.cohort import COHORT_MODE_COHORT


def is_live_cohort(cohort):
    return bool(
        cohort is not None and cohort.is_active and cohort.mode == COHORT_MODE_COHORT
        and cohort.course.status == 'published'
    )
