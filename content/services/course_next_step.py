"""The "Next step" block: where a course sends its learners afterwards.

The block is declared in ``course.yaml`` under ``landing.next_step`` and
points at another course by slug. The heading, the start date and the link
are read from that target course and its next open cohort, so they follow
the real schedule. Only the pitch, the extra facts (each with an optional
``until`` date) and the lesson placement are typed.
"""

import datetime

from django.utils import timezone
from django.utils.formats import date_format

from content.models import Course
from content.services.course_landing_data import course_landing_data
from content.services.course_schedule import next_open_cohort


def build_next_step(course, *, today=None):
    """Return the next-step block for ``course``, or ``None`` to render nothing."""
    spec = course_landing_data(course).get('next_step')
    if not spec:
        return None
    target = Course.objects.filter(
        slug=spec['course'], status='published',
    ).select_related('aisl_extension').first()
    if target is None:
        return None
    today = today or timezone.localdate()
    cohort = next_open_cohort(target, today=today)
    url = _target_url(spec, target)
    return {
        'title': _heading(spec, target, cohort),
        'text': spec.get('text', ''),
        'facts': _start_facts(cohort, today) + _visible_facts(
            spec.get('facts', []), today,
        ),
        'url': url,
        'external': url.startswith('http'),
        'cta_label': _cta_label(spec, target, cohort, url),
    }


def next_step_for_module(course, module):
    """The block for a lesson page, only in modules the course opted into."""
    spec = course_landing_data(course).get('next_step')
    if not spec:
        return None
    if module.slug not in spec.get('show_in_modules', []):
        return None
    return build_next_step(course)


def _heading(spec, target, cohort):
    title = spec.get('title') or target.title
    if cohort is None:
        return title
    return f'{title} {cohort.name}'


def _start_facts(cohort, today):
    """The cohort start line, e.g. ``Starts Monday, January 25, 2027``."""
    if cohort is None or cohort.start_date is None:
        return []
    verb = 'Starts'
    if cohort.start_date <= today:
        verb = 'Started'
    return [f'{verb} {date_format(cohort.start_date, "l, F j, Y")}']


def _visible_facts(facts, today):
    visible = []
    for fact in facts:
        until = fact.get('until')
        if until and datetime.date.fromisoformat(until) < today:
            continue
        visible.append(fact['text'])
    return visible


def _target_url(spec, target):
    if spec.get('url'):
        return spec['url']
    if target.access_mode == 'entitlement' and target.enroll_url:
        return target.enroll_url
    return target.get_absolute_url()


def _cta_label(spec, target, cohort, url):
    if spec.get('cta_label'):
        return spec['cta_label']
    if cohort is None:
        return 'View course'
    if url.startswith('http') and target.program_label:
        return f'View {cohort.name} on {target.program_label}'
    return f'View {cohort.name}'
