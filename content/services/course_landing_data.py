"""Read access to the synced ``landing`` blocks of a course."""


def course_landing_data(course):
    """Return the course's landing dict, or an empty dict when it has none."""
    extension = getattr(course, 'aisl_extension', None)
    landing = getattr(extension, 'landing', None)
    if not isinstance(landing, dict):
        return {}
    return landing
