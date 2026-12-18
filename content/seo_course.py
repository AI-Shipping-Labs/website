"""Course-specific additions to the Course JSON-LD."""

from content.services.course_landing_data import course_landing_data


def course_jsonld_extras(course):
    """Instructor, delivery mode and level, only where the data exists."""
    extras = {
        'hasCourseInstance': {
            '@type': 'CourseInstance',
            'courseMode': 'Online',
        },
    }
    instructors = _instructors(course)
    if instructors:
        extras['instructor'] = instructors
        extras['hasCourseInstance']['instructor'] = instructors
    level = course_landing_data(course).get('level')
    if level:
        extras['educationalLevel'] = level
    return extras


def _instructors(course):
    people = []
    if not getattr(course, 'pk', None):
        return people
    for instructor in course.ordered_instructors:
        people.append({'@type': 'Person', 'name': instructor.name})
    return people
