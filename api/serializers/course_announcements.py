"""Serialize course announcements for the staff API (issue #1942)."""

from api.serializers.datetime import isoformat_or_none


def serialize_announcement_cohort(cohort):
    if cohort is None:
        return None
    return {
        'id': cohort.pk,
        'external_key': cohort.external_key,
        'name': cohort.name,
    }


def serialize_announcement_audience(announcement):
    """CMP-style audience block for staff API responses."""
    project = getattr(announcement, 'course_project', None)
    homework = getattr(announcement, 'homework', None)
    if project is not None:
        kind = 'project_submitters'
    elif homework is not None:
        kind = 'homework_submitters'
    else:
        kind = 'cohort'
    return {
        'kind': kind,
        'project': (
            None if project is None
            else {'id': project.pk, 'slug': project.slug}
        ),
        'homework': (
            None if homework is None
            else {'id': homework.pk, 'slug': homework.slug}
        ),
    }


def serialize_course_announcement(announcement):
    author = announcement.author
    return {
        'id': announcement.pk,
        'course': announcement.course.slug,
        'cohort': serialize_announcement_cohort(announcement.cohort),
        'audience': serialize_announcement_audience(announcement),
        'title': announcement.title,
        'body': announcement.body,
        'author_email': getattr(author, 'email', None),
        'status': announcement.status,
        'published_at': isoformat_or_none(announcement.published_at),
        'email_queued_at': isoformat_or_none(announcement.email_queued_at),
        'created_at': isoformat_or_none(announcement.created_at),
        'updated_at': isoformat_or_none(announcement.updated_at),
    }
