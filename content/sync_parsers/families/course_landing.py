"""Validate and store the ``landing:`` blocks of a source-managed course.

``course.yaml`` carries an optional ``landing:`` mapping whose keys feed the
building blocks of the public course page (hero tagline, facts strip,
checklists, FAQ, next step). Every key is optional; a wrong shape fails that
course's sync with a message naming the key. ``module.yaml`` may carry a
one-line ``summary:`` that feeds the outline block.
"""

import datetime
import os

from django.utils.dateparse import parse_date

from content.models import Module
from content.models.course import CourseExtension
from content.sync_parsers.checkout_view import checkout_is_file
from content.sync_parsers.common import GitHubSyncError
from content.sync_parsers.parsing import _parse_yaml_file
from content.utils.linkify import linkify_urls
from content.utils.markdown import render_markdown

TEXT_KEYS = ('tagline', 'duration', 'effort', 'level', 'prerequisites_note')
LIST_KEYS = ('audience', 'outcomes', 'prerequisites', 'deliverables')
NEXT_STEP_TEXT_KEYS = ('course', 'title', 'text', 'url', 'cta_label')
KNOWN_KEYS = frozenset(TEXT_KEYS + LIST_KEYS + ('faq', 'next_step'))


def parse_course_landing(course_data, rel_path):
    """Return the validated landing dict for ``course.yaml`` (may be empty)."""
    raw = course_data.get('landing')
    if raw is None:
        return {}
    where = f'{rel_path}/course.yaml'
    if not isinstance(raw, dict):
        raise GitHubSyncError(f'Invalid landing in {where}: expected a mapping')
    unknown = sorted(set(raw) - KNOWN_KEYS)
    if unknown:
        raise GitHubSyncError(
            f'Unknown landing key(s) in {where}: {", ".join(unknown)}'
        )
    landing = {}
    for key in TEXT_KEYS:
        _copy_text(raw, key, landing, f'landing.{key}', where)
    for key in LIST_KEYS:
        _copy_text_list(raw, key, landing, f'landing.{key}', where)
    if raw.get('faq') is not None:
        landing['faq'] = _parse_faq(raw['faq'], where)
    if raw.get('next_step') is not None:
        landing['next_step'] = _parse_next_step(raw['next_step'], where)
    return landing


def save_course_landing(course, landing, repo_dir):
    """Persist the landing blocks plus the per-module outline summaries."""
    data = dict(landing)
    summaries = _collect_module_summaries(course, repo_dir)
    if summaries:
        data['module_summaries'] = summaries
    extension, _ = CourseExtension.objects.get_or_create(course=course)
    if extension.landing == data:
        return
    extension.landing = data
    extension.save(update_fields=['landing'])


def _copy_text(raw, key, target, label, where):
    value = raw.get(key)
    if value is None:
        return
    if not isinstance(value, str) or not value.strip():
        raise GitHubSyncError(
            f'Invalid {label} in {where}: expected a non-empty string'
        )
    target[key] = value.strip()


def _copy_text_list(raw, key, target, label, where):
    value = raw.get(key)
    if value is None:
        return
    if not isinstance(value, list) or not value:
        raise GitHubSyncError(
            f'Invalid {label} in {where}: expected a non-empty list of strings'
        )
    items = []
    for item in value:
        if not isinstance(item, str) or not item.strip():
            raise GitHubSyncError(
                f'Invalid {label} in {where}: every item must be a non-empty string'
            )
        items.append(item.strip())
    target[key] = items


def _parse_faq(raw, where):
    if not isinstance(raw, list) or not raw:
        raise GitHubSyncError(
            f'Invalid landing.faq in {where}: expected a non-empty list'
        )
    entries = []
    for entry in raw:
        if not isinstance(entry, dict):
            raise GitHubSyncError(
                f'Invalid landing.faq entry in {where}: expected a mapping '
                'with question and answer'
            )
        parsed = {}
        _require_text(entry, 'question', parsed, 'landing.faq question', where)
        _require_text(entry, 'answer', parsed, 'landing.faq answer', where)
        parsed['answer_html'] = linkify_urls(render_markdown(parsed['answer']))
        entries.append(parsed)
    return entries


def _require_text(raw, key, target, label, where):
    if raw.get(key) is None:
        raise GitHubSyncError(f'Missing {label} in {where}')
    _copy_text(raw, key, target, label, where)


def _parse_next_step(raw, where):
    if not isinstance(raw, dict):
        raise GitHubSyncError(
            f'Invalid landing.next_step in {where}: expected a mapping'
        )
    next_step = {}
    _require_text(raw, 'course', next_step, 'landing.next_step.course', where)
    for key in NEXT_STEP_TEXT_KEYS[1:]:
        _copy_text(raw, key, next_step, f'landing.next_step.{key}', where)
    _copy_text_list(
        raw, 'show_in_modules', next_step,
        'landing.next_step.show_in_modules', where,
    )
    if raw.get('facts') is not None:
        next_step['facts'] = _parse_facts(raw['facts'], where)
    return next_step


def _parse_facts(raw, where):
    if not isinstance(raw, list) or not raw:
        raise GitHubSyncError(
            f'Invalid landing.next_step.facts in {where}: expected a non-empty list'
        )
    facts = []
    for entry in raw:
        facts.append(_parse_fact(entry, where))
    return facts


def _parse_fact(entry, where):
    label = 'landing.next_step.facts entry'
    if isinstance(entry, str):
        entry = {'text': entry}
    if not isinstance(entry, dict):
        raise GitHubSyncError(
            f'Invalid {label} in {where}: expected a string or a mapping '
            'with text and optional until'
        )
    fact = {}
    _require_text(entry, 'text', fact, f'{label} text', where)
    until = entry.get('until')
    if until is not None:
        fact['until'] = _parse_until(until, where)
    return fact


def _parse_until(value, where):
    """Normalise ``until`` (YAML date or ISO string) to ``YYYY-MM-DD``."""
    if isinstance(value, datetime.datetime):
        return value.date().isoformat()
    if isinstance(value, datetime.date):
        return value.isoformat()
    parsed = None
    if isinstance(value, str):
        parsed = parse_date(value.strip())
    if parsed is None:
        raise GitHubSyncError(
            f'Invalid landing.next_step.facts until in {where}: '
            f'{value!r} (expected YYYY-MM-DD)'
        )
    return parsed.isoformat()


def _collect_module_summaries(course, repo_dir):
    """Map top-level module slug to the ``summary:`` of its ``module.yaml``."""
    summaries = {}
    modules = Module.objects.filter(course=course, parent__isnull=True)
    for module in modules:
        if not module.source_path:
            continue
        yaml_path = os.path.join(repo_dir, module.source_path, 'module.yaml')
        if not checkout_is_file(yaml_path):
            continue
        summary = _parse_yaml_file(yaml_path).get('summary')
        if summary is None:
            continue
        if not isinstance(summary, str) or not summary.strip():
            raise GitHubSyncError(
                f'Invalid summary in {module.source_path}/module.yaml: '
                'expected a non-empty string'
            )
        summaries[module.slug] = summary.strip()
    return summaries
