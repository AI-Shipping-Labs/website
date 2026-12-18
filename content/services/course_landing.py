"""Building blocks of the public course page (``/courses/<slug>``).

Typed blocks come from ``course.yaml`` (``landing:``); the rest is derived
from what the platform already knows about the course: its cohorts, peer
review settings, certificate template, syllabus and access state. Nothing
here branches on a course slug, so any course can fill the same blocks.
"""

from urllib.parse import urlencode

from content.services.course_landing_data import course_landing_data
from content.services.course_next_step import build_next_step

TYPED_FACTS = (
    ('duration', 'Duration', 'calendar-days'),
    ('effort', 'Effort', 'clock'),
    ('level', 'Level', 'signal'),
)


def build_course_landing_context(course, modules, state):
    """Return the template context for the landing blocks.

    ``state`` carries the access facts the view already computed:
    ``user_authenticated``, ``has_access``, ``takes_course``, ``cta_url``,
    ``gated_reason``, ``has_self_paced_cohort``, ``next_cohort`` and
    ``testimonials``.
    """
    landing = course_landing_data(course)
    testimonials = list(state['testimonials'] or [])
    featured = _featured_testimonial(landing, testimonials)
    remaining = testimonials
    if featured is not None:
        remaining = testimonials[1:]
    return {
        'landing': landing,
        'landing_facts': _facts(course, landing, state),
        'landing_outline': _outline(landing, modules),
        'landing_steps': _how_it_works(course, state),
        'landing_review_guide': bool(
            course.peer_review_enabled and state['has_self_paced_cohort'],
        ),
        'landing_hero_cta': _hero_cta(course, state),
        'landing_next_step': build_next_step(course),
        'featured_testimonial': featured,
        'testimonials': remaining,
        'testimonials_span_last': len(remaining) % 2 == 1,
    }


def _featured_testimonial(landing, testimonials):
    """Lead with one quote only on pages that fill the landing blocks."""
    if not landing or not testimonials:
        return None
    return testimonials[0]


def _facts(course, landing, state):
    """Typed facts first, then derived ones. Empty unless a fact is typed."""
    facts = []
    for key, label, icon in TYPED_FACTS:
        if landing.get(key):
            facts.append({'label': label, 'value': landing[key], 'icon': icon})
    if not facts:
        return []
    course_format = _format_label(state)
    if course_format:
        facts.append({'label': 'Format', 'value': course_format, 'icon': 'route'})
    if course.is_free:
        facts.append({'label': 'Price', 'value': 'Free', 'icon': 'tag'})
    if _has_certificate(course):
        facts.append({'label': 'Certificate', 'value': 'Included', 'icon': 'award'})
    return facts


def _format_label(state):
    has_dated = state['next_cohort'] is not None
    if state['has_self_paced_cohort'] and has_dated:
        return 'Cohort or self-paced'
    if state['has_self_paced_cohort']:
        return 'Self-paced'
    if has_dated:
        return 'Cohort'
    return ''


def _has_certificate(course):
    extension = getattr(course, 'aisl_extension', None)
    return bool(getattr(extension, 'certificate_template', ''))


def _outline(landing, modules):
    """One row per module, shown only when a module carries a summary."""
    summaries = landing.get('module_summaries') or {}
    rows = []
    has_summary = False
    for module in modules:
        if module.is_bonus:
            continue
        summary = summaries.get(module.slug, '')
        if summary:
            has_summary = True
        rows.append({'title': module.title, 'summary': summary})
    if not has_summary:
        return []
    return rows


def _how_it_works(course, state):
    """Pace, project, review and certificate, from the course settings.

    Learners who can open the course get the working project and review
    links instead, so the explainer is for visitors only.
    """
    if state['has_access'] and state['user_authenticated']:
        return []
    steps = []
    if state['has_self_paced_cohort'] and state['next_cohort'] is None:
        steps.append({
            'title': 'Learn at your own pace',
            'text': 'Start any time. There is no cohort to wait for.',
        })
    if course.peer_review_enabled:
        steps.extend(_peer_review_steps(course))
    if _has_certificate(course):
        steps.append({
            'title': 'Get your certificate',
            'text': _certificate_text(course),
        })
    if len(steps) < 2:
        return []
    return steps


def _peer_review_steps(course):
    count = course.peer_review_count
    return [
        {
            'title': 'Submit your project',
            'text': 'Build the course project and submit it when it is ready.',
        },
        {
            'title': f'Review {count} peer projects',
            'text': (
                f'You review {count} projects from other learners '
                'and get feedback on yours.'
            ),
        },
    ]


def _certificate_text(course):
    if not course.peer_review_enabled:
        return 'You get a certificate of completion when you finish the course.'
    if course.project_passing_score:
        return 'You earn the certificate when your project passes peer review.'
    return (
        'You earn the certificate after you submit your project '
        'and complete your peer reviews.'
    )


def _hero_cta(course, state):
    """The one primary action for a visitor who cannot open the course yet.

    Learners with access get the enrollment card right under the hero
    instead, so they are not offered a second primary button.
    """
    if state['gated_reason'] == 'unverified_email':
        return None
    if not state['user_authenticated'] and course.is_free:
        query = urlencode({'next': course.get_absolute_url()})
        return {
            'label': 'Start for free',
            'url': f'/accounts/register/?{query}',
            'external': False,
        }
    if state['has_access'] or not state['cta_url']:
        return None
    if state['gated_reason'] == 'entitlement_required':
        return {'label': 'Enroll now', 'url': state['cta_url'], 'external': True}
    return {'label': 'Upgrade', 'url': state['cta_url'], 'external': False}
