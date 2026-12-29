"""Enrollment destinations for the two direct-link course landings."""

import re
from html import escape, unescape
from urllib.parse import parse_qsl, urlencode, urlsplit

from django.urls import reverse

AIHERO_VIDEO_CAMPAIGN = 'aihero_video_b'
BUILDCAMP_VIDEO_CAMPAIGN = 'buildcamp_video_b'
VIDEO_HERO_IDS = {'ai-buildcamp': 'buildcamp-hero', 'aihero': 'aihero-hero'}
MAVEN_LINK = re.compile(r'<a\b[^<>]*?\shref="(?P<href>https://maven\.com/[^"<>]+)"')


def campaign_url(url, campaign, **extra):
    parts = urlsplit(url)
    removed_keys = {'utm_campaign', *extra}
    params = []
    for key, value in parse_qsl(parts.query, keep_blank_values=True):
        if key not in removed_keys:
            params.append((key, value))
    params.extend({'utm_campaign': campaign, **extra}.items())
    return parts._replace(query=urlencode(params)).geturl()


def _maven_course_path(url):
    parts = urlsplit(url)
    if parts.scheme != 'https' or parts.netloc != 'maven.com':
        return ''
    return '/'.join(parts.path.split('/')[:3]).rstrip('/')


def maven_description_link(course):
    """Find the editorial link to the same Maven course as the main CTA."""
    course_path = _maven_course_path(course.enroll_url)
    if not course_path:
        return None, ''
    for anchor in MAVEN_LINK.finditer(course.description_html):
        url = unescape(anchor['href'])
        if urlsplit(url).path.rstrip('/') == course_path:
            return anchor, url
    return None, ''


def maven_enrollment_url(course, *, editorial=False):
    if editorial:
        _, url = maven_description_link(course)
        return url
    if _maven_course_path(course.enroll_url):
        return course.enroll_url
    return ''


def _maven_click_url(route):
    return campaign_url(
        reverse(route), BUILDCAMP_VIDEO_CAMPAIGN, utm_content='enrollment_click',
    )


def _buildcamp_context(context):
    course = context['course']
    hero_cta = context['landing_hero_cta']
    if hero_cta and hero_cta['external']:
        url = campaign_url(hero_cta['url'], BUILDCAMP_VIDEO_CAMPAIGN)
        if maven_enrollment_url(course):
            url = _maven_click_url('buildcamp_video_maven')
        context.update(landing_hero_cta={**hero_cta, 'url': url}, cta_url=url)

    anchor, _ = maven_description_link(course)
    if anchor:
        url = escape(_maven_click_url('buildcamp_video_maven_editorial'), quote=True)
        start, end = anchor.span('href')
        html = course.description_html
        context['course_video_description_html'] = html[:start] + url + html[end:]


def _aihero_context(context):
    course = context['course']
    hero_cta = context['landing_hero_cta']
    if hero_cta and not context['user_authenticated'] and course.is_free:
        signup_url = campaign_url(hero_cta['url'], AIHERO_VIDEO_CAMPAIGN)
        context.update(landing_hero_cta={**hero_cta, 'url': signup_url}, signup_url=signup_url)
        query = urlencode({'next': course.get_absolute_url(), 'utm_campaign': AIHERO_VIDEO_CAMPAIGN})
        context['oauth_google_url'] = f"{reverse('google_login')}?{query}"
        context['oauth_github_url'] = f"{reverse('github_login')}?{query}"
    if context['user_authenticated'] and context['has_access'] and not context['takes_course']:
        url = reverse('enroll_course', kwargs={'slug': course.slug})
        context['course_video_enroll_url'] = campaign_url(url, AIHERO_VIDEO_CAMPAIGN)


def course_video_context(context, enabled):
    if not enabled:
        return context
    slug = context['course'].slug
    context['course_video_hero_id'] = VIDEO_HERO_IDS[slug]
    if slug == 'ai-buildcamp':
        _buildcamp_context(context)
    else:
        _aihero_context(context)
    return context
