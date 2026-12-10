"""Tests for self-hosted video poster resolution and clean chapter UI."""

import datetime

from django.template import Context, Template
from django.test import TestCase
from django.utils import timezone

from content.models import Workshop
from content.templatetags.video_tags import resolve_poster_url
from events.models import Event


class VideoPlayerPosterAndChaptersTest(TestCase):
    """Verify poster resolution and removal of the overflowing chapter bar."""

    def _render(self, template_str, context=None):
        template = Template(template_str)
        return template.render(Context(context or {}))

    def test_explicit_poster_url_renders_on_self_hosted_video(self):
        poster = 'https://cdn.example.com/posters/workshop.jpg'
        html = self._render(
            '{% load video_tags %}'
            '{% video_player video_url="https://cdn.example.com/video.mp4" '
            'poster_url=poster %}',
            {'poster': poster},
        )
        self.assertIn(f'poster="{poster}"', html)

    def test_poster_omitted_when_no_poster_or_banner(self):
        html = self._render(
            '{% load video_tags %}'
            '{% video_player video_url="https://cdn.example.com/video.mp4" %}'
        )
        self.assertNotIn('poster=', html)

    def test_poster_source_follows_banner_precedence(self):
        event = Event(
            title='Banner precedence',
            slug='banner-precedence',
            start_datetime=timezone.now(),
            cover_image_url='https://cdn.example.com/cover.jpg',
            custom_banner_url='https://cdn.example.com/custom.jpg',
            auto_banner_url='https://cdn.example.com/auto.jpg',
        )
        self.assertEqual(
            resolve_poster_url(poster_source=event),
            'https://cdn.example.com/cover.jpg',
        )
        event.cover_image_url = ''
        self.assertEqual(
            resolve_poster_url(poster_source=event),
            'https://cdn.example.com/custom.jpg',
        )
        event.custom_banner_url = ''
        self.assertEqual(
            resolve_poster_url(poster_source=event),
            'https://cdn.example.com/auto.jpg',
        )

    def test_poster_source_supports_dict(self):
        data = {'auto_banner_url': 'https://cdn.example.com/dict-auto.jpg'}
        self.assertEqual(
            resolve_poster_url(poster_source=data),
            'https://cdn.example.com/dict-auto.jpg',
        )

    def test_chapter_timeline_bar_and_filler_copy_are_not_rendered(self):
        html = self._render(
            '{% load video_tags %}'
            '{% video_player video_url="https://cdn.example.com/video.mp4" '
            'timestamps=ts %}',
            {
                'ts': [
                    {'time_seconds': 0, 'label': 'Intro'},
                    {'time_seconds': 240, 'label': 'Demo'},
                ],
            },
        )
        self.assertNotIn('data-testid="video-chapter-timeline"', html)
        self.assertNotIn('Play the video or choose a chapter to follow along.', html)
        self.assertIn('data-testid="video-chapters"', html)
        self.assertIn('Chapters (2)', html)


class EventRecordingPosterIntegrationTest(TestCase):
    """Verify event detail and workshop video pages emit video poster URLs."""

    @classmethod
    def setUpTestData(cls):
        cls.past = timezone.now() - datetime.timedelta(days=2)

    def test_event_detail_recording_uses_event_banner_as_poster(self):
        banner = 'https://cdn.aishippinglabs.com/banners/event/72-banner.jpg'
        event = Event.objects.create(
            title='Prompt Injection Workshop',
            slug='prompt-injection-poster-test',
            start_datetime=self.past,
            status='completed',
            required_level=0,
            recording_s3_url='https://s3.eu-central-1.amazonaws.com/bucket/recordings/prompt-injection.mp4',
            auto_banner_url=banner,
            timestamps=[
                {'time_seconds': 0, 'label': 'Intro'},
                {'time_seconds': 236, 'label': 'Attack patterns'},
            ],
            published=True,
        )
        response = self.client.get(event.get_absolute_url())
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, f'poster="{banner}"')
        self.assertNotContains(response, 'data-testid="video-chapter-timeline"')
        self.assertNotContains(
            response, 'Play the video or choose a chapter to follow along.',
        )
        self.assertContains(response, 'data-testid="video-chapters"')

    def test_workshop_video_prefers_workshop_banner_then_event_banner(self):
        event_banner = 'https://cdn.aishippinglabs.com/banners/event/ev.jpg'
        workshop_banner = 'https://cdn.aishippinglabs.com/banners/ws/ws.jpg'
        event = Event.objects.create(
            title='Workshop Poster Event',
            slug='workshop-poster-event',
            start_datetime=self.past,
            status='completed',
            kind='workshop',
            required_level=0,
            recording_url='https://cdn.example.com/ws.mp4',
            auto_banner_url=event_banner,
            published=True,
        )
        workshop = Workshop.objects.create(
            slug='workshop-poster-test',
            title='Workshop Poster Test',
            date=self.past.date(),
            status='published',
            landing_required_level=0,
            pages_required_level=0,
            recording_required_level=0,
            description='Workshop description.',
            event=event,
        )

        # Without a workshop banner, falls back to the linked event's banner.
        response = self.client.get(f'/workshops/{workshop.url_key}/video')
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, f'poster="{event_banner}"')

        # With a workshop banner, prefers the workshop's own banner.
        workshop.auto_banner_url = workshop_banner
        workshop.save(update_fields=['auto_banner_url'])
        response = self.client.get(f'/workshops/{workshop.url_key}/video')
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, f'poster="{workshop_banner}"')
