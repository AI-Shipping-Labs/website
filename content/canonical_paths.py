"""Canonical paths for content with more than one public landing URL."""

BUILDCAMP_SLUG = 'ai-buildcamp'
BUILDCAMP_LANDING_PATH = f'/{BUILDCAMP_SLUG}'
BUILDCAMP_LANDING_ROUTE_NAME = 'buildcamp_landing'


def course_canonical_path(course):
    """Select the public landing without changing course and enrollment URLs."""
    if course.slug == BUILDCAMP_SLUG:
        return BUILDCAMP_LANDING_PATH
    return course.get_absolute_url()


def canonical_content_path(content, content_type):
    """Return the public canonical path for a content object or page variant."""
    if content_type == 'course':
        return course_canonical_path(content)
    if content_type == 'workshop_video':
        return f'{content.get_absolute_url()}/video'
    return content.get_absolute_url()
