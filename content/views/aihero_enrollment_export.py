"""The shared staff CSV response for AI Hero enrollment exports."""

import csv

from django.http import StreamingHttpResponse

from content.services.aihero_enrollment_export import qualification_data
from website.csv_export import spreadsheet_text_cell

_COLUMNS = (
    'user_id', 'user_email', 'is_staff', 'enrollment_id', 'enrolled_at',
    'unenrolled_at', 'source', 'aihero_project', 'aihero_call_consent',
    'aihero_payer', 'aihero_segment', 'aihero_call_pending', 'aihero_call_state',
    'first_paid_community_checkout_at',
)


class _CsvBuffer:
    def write(self, value):
        return value


def _csv_rows(enrollments):
    writer = csv.DictWriter(_CsvBuffer(), fieldnames=_COLUMNS)
    yield writer.writeheader()
    for enrollment in enrollments.iterator():
        row = qualification_data(enrollment)
        if row['aihero_project'] is not None:
            row['aihero_project'] = spreadsheet_text_cell(row['aihero_project'])
        unenrolled_at = None
        if enrollment.unenrolled_at is not None:
            unenrolled_at = enrollment.unenrolled_at.isoformat()
        row.update(
            user_email=spreadsheet_text_cell(enrollment.user.email),
            enrolled_at=enrollment.enrolled_at.isoformat(),
            unenrolled_at=unenrolled_at,
            source=enrollment.source,
        )
        yield writer.writerow(row)


def aihero_enrollments_csv(enrollments):
    response = StreamingHttpResponse(_csv_rows(enrollments), content_type='text/csv; charset=utf-8')
    response['Content-Disposition'] = 'attachment; filename="aihero-enrollments.csv"'
    response['Cache-Control'] = 'private, no-store'
    return response
