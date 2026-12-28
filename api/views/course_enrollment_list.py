"""Read the existing course enrollment collection with staff AI Hero reporting."""

from django.http import JsonResponse

from api.permissions import bearer_is_admin
from api.safety import error_response
from api.serializers.enrollments import serialize_course_enrollment
from content.models.enrollment import Enrollment
from content.services.aihero_certificates import AI_HERO_SLUG
from content.services.aihero_enrollment_export import qualification_data, with_aihero_qualification
from content.views.aihero_enrollment_export import aihero_enrollments_csv


def _course_enrollment_list(request, course):
    is_operator = bearer_is_admin(request.user)
    rows = Enrollment.objects.filter(course=course).select_related('user')
    if request.GET.get('include_unenrolled') != '1':
        rows = rows.filter(unenrolled_at__isnull=True)
    if not is_operator:
        rows = rows.filter(user=request.user)

    staff_aihero_export = is_operator and course.slug == AI_HERO_SLUG
    if course.slug == AI_HERO_SLUG and request.GET.get('format') == 'csv':
        if not staff_aihero_export:
            return error_response('AI Hero CSV export is staff-only', 'forbidden_export', status=403)
        return aihero_enrollments_csv(with_aihero_qualification(rows))
    if staff_aihero_export:
        rows = with_aihero_qualification(rows)
    enrollments = []
    for enrollment in rows:
        data = serialize_course_enrollment(enrollment)
        if staff_aihero_export:
            data.update(qualification_data(enrollment))
        enrollments.append(data)
    response = JsonResponse({'enrollments': enrollments})
    if staff_aihero_export:
        response['Cache-Control'] = 'private, no-store'
    return response
