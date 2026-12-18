"""Validation and storage of the ``landing:`` blocks in ``course.yaml``."""

import datetime
import os
import tempfile

from django.test import SimpleTestCase, TestCase

from content.models import Course, Module
from content.models.course import CourseExtension
from content.sync_parsers.checkout_view import checkout_scope
from content.sync_parsers.common import GitHubSyncError
from content.sync_parsers.families.course_landing import (
    parse_course_landing,
    save_course_landing,
)


def _parse(landing):
    return parse_course_landing({'landing': landing}, 'courses/demo')


class ParseCourseLandingTests(SimpleTestCase):
    def test_course_without_landing_key_parses_to_empty(self):
        self.assertEqual(parse_course_landing({}, 'courses/demo'), {})

    def test_valid_blocks_are_normalised(self):
        landing = _parse({
            'tagline': ' Build an agent. ',
            'outcomes': ['Read docs', 'Search'],
            'faq': [{'question': 'Why free?', 'answer': 'It is **free**.'}],
            'next_step': {
                'course': 'camp',
                'facts': ['Live sessions', {
                    'text': 'Early bird', 'until': datetime.date(2026, 12, 15),
                }],
            },
        })

        self.assertEqual(landing['tagline'], 'Build an agent.')
        self.assertEqual(landing['outcomes'], ['Read docs', 'Search'])
        self.assertIn('<strong>free</strong>', landing['faq'][0]['answer_html'])
        self.assertEqual(landing['next_step']['facts'], [
            {'text': 'Live sessions'},
            {'text': 'Early bird', 'until': '2026-12-15'},
        ])

    def test_invalid_shapes_name_the_key_and_file(self):
        cases = {
            'landing.outcomes': {'outcomes': 'one string'},
            'landing.tagline': {'tagline': ['list']},
            'landing.faq answer': {'faq': [{'question': 'Q'}]},
            'landing.next_step.course': {'next_step': {'text': 'no target'}},
            'facts until': {'next_step': {
                'course': 'camp', 'facts': [{'text': 'x', 'until': 'soon'}],
            }},
            'Unknown landing key(s)': {'outcomez': ['typo']},
        }
        for expected, landing in cases.items():
            with self.subTest(expected=expected):
                with self.assertRaises(GitHubSyncError) as raised:
                    _parse(landing)
                self.assertIn(expected, str(raised.exception))
                self.assertIn('courses/demo/course.yaml', str(raised.exception))

    def test_landing_must_be_a_mapping(self):
        with self.assertRaises(GitHubSyncError):
            parse_course_landing({'landing': ['a']}, 'courses/demo')


class SaveCourseLandingTests(TestCase):
    def test_module_summaries_are_stored_with_the_blocks(self):
        course = Course.objects.create(
            title='Demo', slug='demo', status='published',
        )
        Module.objects.create(
            course=course, title='Day 1', slug='day-1', sort_order=1,
            source_path='courses/demo/01-day-1',
        )
        Module.objects.create(
            course=course, title='Day 2', slug='day-2', sort_order=2,
            source_path='courses/demo/02-day-2',
        )
        with tempfile.TemporaryDirectory() as repo_dir:
            for name, body in (
                ('01-day-1', 'title: Day 1\nsummary: Ingest the data.\n'),
                ('02-day-2', 'title: Day 2\n'),
            ):
                module_dir = os.path.join(repo_dir, 'courses', 'demo', name)
                os.makedirs(module_dir)
                with open(os.path.join(module_dir, 'module.yaml'), 'w') as handle:
                    handle.write(body)

            with checkout_scope(repo_dir):
                save_course_landing(course, {'tagline': 'Hello.'}, repo_dir)

        landing = CourseExtension.objects.get(course=course).landing
        self.assertEqual(landing['tagline'], 'Hello.')
        self.assertEqual(landing['module_summaries'], {'day-1': 'Ingest the data.'})
