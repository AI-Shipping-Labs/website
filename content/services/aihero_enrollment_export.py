"""AI Hero staff reporting across the enrollment, payment and CRM records."""

from django.db.models import BooleanField, Case, OuterRef, Subquery, Value, When

from accounts.utils.tags import user_ids_with_exact_tag
from content.services.aihero_qualification import PENDING_CALL_TAG, offers_call
from payments.models import ConversionAttribution


def with_aihero_qualification(enrollments):
    """Annotate current queue state and the earliest recorded community checkout."""
    checkout = (
        ConversionAttribution.objects.filter(
            user_id=OuterRef('user_id'),
            amount_eur__gt=0,
            tier__slug__in=('main', 'premium'),
        )
        .exclude(stripe_subscription_id='')
        .order_by('created_at')
        .values('created_at')[:1]
    )
    return enrollments.annotate(
        aihero_call_pending=Case(
            When(aihero_segment='', then=Value(None)),
            When(user_id__in=user_ids_with_exact_tag(PENDING_CALL_TAG), then=Value(True)),
            default=Value(False),
            output_field=BooleanField(),
        ),
        first_paid_community_checkout_at=Subquery(checkout),
    )


def aihero_call_state(enrollment):
    if enrollment.aihero_call_pending is None:
        return None
    if enrollment.aihero_call_pending:
        return 'pending'
    if offers_call(enrollment.aihero_call_consent, enrollment.aihero_payer):
        return 'cleared'
    return 'not_queued'


def qualification_data(enrollment):
    checkout_at = enrollment.first_paid_community_checkout_at
    if checkout_at is not None:
        checkout_at = checkout_at.isoformat()
    project = None
    if enrollment.aihero_segment:
        project = enrollment.aihero_project
    return {
        'user_id': enrollment.user_id,
        'enrollment_id': enrollment.pk,
        'is_staff': enrollment.user.is_staff,
        'aihero_project': project,
        'aihero_call_consent': enrollment.aihero_call_consent or None,
        'aihero_payer': enrollment.aihero_payer or None,
        'aihero_segment': enrollment.aihero_segment or None,
        'aihero_call_pending': enrollment.aihero_call_pending,
        'aihero_call_state': aihero_call_state(enrollment),
        'first_paid_community_checkout_at': checkout_at,
    }
