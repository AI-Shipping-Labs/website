"""API URL patterns for the ``content`` app, included by ``content.urls``."""

from django.urls import path

from content.views.api import download_file, request_download, submit_project
from content.views.course_video_play import api_course_unit_video_play
from content.views.courses import (
    api_cohort_enroll,
    api_cohort_unenroll,
    api_course_detail,
    api_course_unit_complete,
    api_course_unit_detail,
    api_courses_list,
)
from content.views.homework_steps import save_homework_step_answer
from content.views.peer_review import (
    api_review_dashboard,
    api_submit_project,
    api_submit_review,
)
from content.views.workshops import api_workshop_page_complete

api_urlpatterns = [
    path(
        'api/homework-reader/drafts/<int:homework_id>/questions/<slug:question_id>',
        save_homework_step_answer,
        name='save_homework_step_answer',
    ),
    path('api/projects/submit', submit_project, name='submit_project'),
    path('api/downloads/<slug:slug>/file', download_file, name='download_file'),
    path('api/downloads/<slug:slug>/request', request_download, name='request_download'),
    path('api/courses', api_courses_list, name='api_courses_list'),
    path('api/courses/<slug:slug>', api_course_detail, name='api_course_detail'),
    path(
        'api/courses/<slug:slug>/units/<int:unit_id>',
        api_course_unit_detail,
        name='api_course_unit_detail',
    ),
    path(
        'api/courses/<slug:slug>/units/<int:unit_id>/complete',
        api_course_unit_complete,
        name='api_course_unit_complete',
    ),
    path(
        'api/courses/<slug:slug>/units/<int:unit_id>/video-play',
        api_course_unit_video_play,
        name='api_course_unit_video_play',
    ),
    path(
        'api/workshops/<slug:slug>/pages/<slug:page_slug>/complete',
        api_workshop_page_complete,
        name='api_workshop_page_complete',
    ),
    path(
        'api/courses/<slug:slug>/cohorts/<int:cohort_id>/enroll',
        api_cohort_enroll,
        name='api_cohort_enroll',
    ),
    path(
        'api/courses/<slug:slug>/cohorts/<int:cohort_id>/unenroll',
        api_cohort_unenroll,
        name='api_cohort_unenroll',
    ),
    path('api/courses/<slug:slug>/submit', api_submit_project, name='api_submit_project'),
    path('api/courses/<slug:slug>/reviews', api_review_dashboard, name='api_review_dashboard'),
    path(
        'api/courses/<slug:slug>/reviews/<int:submission_id>',
        api_submit_review,
        name='api_submit_review',
    ),
]
