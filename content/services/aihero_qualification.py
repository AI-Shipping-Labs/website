"""Qualification captured once through the explicit AI Hero enrollment form."""

import re

from django.contrib.auth import get_user_model
from django.db import transaction
from django.db.models import Q

from accounts.utils.tags import add_tag
from content.models.aihero_qualification import CallConsent, Payer, Segment
from content.models.enrollment import Enrollment
from content.services.aihero_certificates import AI_HERO_SLUG
from content.services.enrollment import ensure_enrollment
from crm.models import CRMRecord

PENDING_CALL_TAG = 'aihero-community-call-pending'


# A noun such as "agents" can be either a topic or a deliverable.
_ARTIFACT = re.compile(
    r'\b(?:app(?:lication)?|tool|bot|chatbot|copilot|agent|assistant|automation|workflow|'
    r'website|dashboard|platform|prototype|product|pipeline|integration|system|'
    r'extension|plugin|generator|service|game|project|classifier|tracker|'
    r'search engine|api|saas)s?\b',
    re.IGNORECASE,
)
_EXPLORATION = re.compile(
    r"\b(?:learning|learn|explor(?:e|ing)|experiment(?:ing)?|practic(?:e|ing)|"
    r"studying|understand(?:ing)?|curious)\b",
    re.IGNORECASE,
)
_BUILD = re.compile(
    r'\b(?:build(?:ing)?|mak(?:e|ing)|creat(?:e|ing)|develop(?:ing)?|'
    r'ship(?:ping)?|automat(?:e|ing)|launch(?:ing)?|work(?:ing)? on)\s+([^,.;!?]+)',
    re.IGNORECASE,
)
_NON_PROJECT_INTENT = re.compile(
    r'\b(?:how to|learn(?:ing)? (?:to|about)|studying|not(?: currently)?|never)\s*$', re.IGNORECASE,
)
_GENERIC_OBJECT = re.compile(
    r'^(?:(?:an?|the|my|our)\s+)?(?:something|stuff|things|'
    r'with\b|using\b|skills?\b|knowledge\b)',
    re.IGNORECASE,
)
_GENERIC_ARTIFACT = re.compile(
    r'^(?:(?:an?|the)\s+)?(?:ai|(?:ai\s+)?(?:agents?|apps?|tools?|products?|projects?))$',
    re.IGNORECASE,
)
_NO_BUILD = re.compile(r"\b(?:nothing|no (?:plans?|(?:specific )?project)|not building|not working on)\b", re.IGNORECASE)


def _describes_project(answer):
    for build in _BUILD.finditer(answer):
        if _NON_PROJECT_INTENT.search(answer[:build.start()]):
            continue
        deliverable = build.group(1).strip()
        if _GENERIC_ARTIFACT.fullmatch(deliverable) or _GENERIC_OBJECT.match(deliverable):
            continue
        if _ARTIFACT.search(deliverable):
            return True
        named = len(deliverable.split()) == 1 and any(char.isupper() for char in deliverable)
        if len(deliverable.split()) >= 2 or named:
            return True
    if _GENERIC_ARTIFACT.fullmatch(answer) or _EXPLORATION.search(answer) or _NO_BUILD.search(answer):
        return False
    return bool(_ARTIFACT.search(answer) and len(answer.split()) >= 2 and not _BUILD.search(answer))


def classify_project(answer):
    """Give named or described deliverables precedence over learning terms."""
    clauses = re.split(r'[,.;!?]+|\b(?:and|but|although|while)\b', answer, flags=re.IGNORECASE)
    if any(_describes_project(clause.strip()) for clause in clauses):
        return Segment.PROJECT
    return Segment.LEARNER


def offers_call(consent, payer):
    return consent == CallConsent.YES and payer in (Payer.SELF, Payer.EMPLOYER)


def asks_qualification(course, user):
    """Skip active enrollments and learners who have answered on an earlier row."""
    if course.slug != AI_HERO_SLUG or not user.is_authenticated or not user.email_verified:
        return False
    return not Enrollment.objects.filter(user=user, course=course).filter(
        Q(unenrolled_at__isnull=True) | ~Q(aihero_segment=''),
    ).exists()


def _add_pending_call(user, payer):
    record, _ = CRMRecord.objects.select_for_update().get_or_create(user=user)
    add_tag(user, PENDING_CALL_TAG)
    payer_path = 'Self-pay.'
    if payer == Payer.EMPLOYER:
        payer_path = 'Employer-pay. Discuss invoicing and what the employer covers.'
    next_step = (
        f'AI Hero requested a free 15-minute call. {payer_path} '
        'Discuss paid-community fit and the right AI Shipping Labs membership first. '
        'Then discuss where Buildcamp could fit later.'
    )
    record.next_steps = '\n\n'.join(filter(None, (record.next_steps, next_step)))
    record.save(update_fields=['next_steps', 'updated_at'])


@transaction.atomic
def enroll_with_qualification(user, course, answers):
    """Apply answers, the segment tag and any CRM work with the new enrollment."""
    enrollment, created = ensure_enrollment(user, course)
    if not created:
        return enrollment, created
    # Match the enrollment sequence's lock order and preserve existing tags.
    user = get_user_model().objects.select_for_update().get(pk=user.pk)
    if Enrollment.objects.filter(user=user, course=course).exclude(
        aihero_segment='',
    ).exists():
        return enrollment, created
    enrollment.aihero_project = answers['aihero_project']
    enrollment.aihero_call_consent = answers['aihero_call_consent']
    enrollment.aihero_payer = answers['aihero_payer']
    enrollment.aihero_segment = classify_project(enrollment.aihero_project)
    enrollment.save(update_fields=[
        'aihero_project', 'aihero_call_consent', 'aihero_payer', 'aihero_segment',
    ])
    add_tag(user, enrollment.aihero_segment)
    if offers_call(enrollment.aihero_call_consent, enrollment.aihero_payer):
        _add_pending_call(user, enrollment.aihero_payer)
    return enrollment, created
