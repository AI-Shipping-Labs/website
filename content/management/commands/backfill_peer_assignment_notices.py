"""Re-queue the peer-assignment bulk notice for an already-batched attempt.

Re-running assignment is a no-op once every waiting submission is batched
(notices are only queued alongside new assignments), so an attempt whose
notice was missed needs this explicit path. The Relay notice reference is
idempotent, so repeating the command sends no duplicate emails.

Refuses attempts whose review window is not open: notifying reviewers about
a completed (or not yet reviewing) attempt would misinform them.
"""

from django.core.management.base import BaseCommand, CommandError

from content.models import Course, CourseProject
from content.services.peer_review_service import PeerReviewService


class Command(BaseCommand):
    help = 'Re-queue the peer-assignment bulk notice for one already-batched project attempt.'

    def add_arguments(self, parser):
        parser.add_argument('--course', required=True, help='Course slug (e.g. ai-buildcamp).')
        parser.add_argument('--project', required=True, help='Project attempt slug (e.g. attempt-1).')
        parser.add_argument(
            '--cohort', default=None,
            help='Optional cohort external key (e.g. 4) to disambiguate the attempt.',
        )

    def handle(self, *args, **options):
        course = Course.objects.filter(slug=options['course']).first()
        if course is None:
            raise CommandError(f"Course not found: {options['course']}")
        attempt = CourseProject.objects.filter(course=course, slug=options['project'])
        if options['cohort']:
            attempt = attempt.filter(cohort__external_key=options['cohort'])
        project = attempt.select_related('cohort').first()
        if project is None:
            raise CommandError(
                f"Project attempt not found: {options['project']!r}"
                + (f" in cohort {options['cohort']!r}" if options['cohort'] else ""),
            )
        result = PeerReviewService.requeue_assignment_notices(project)
        if result['queued']:
            self.stdout.write(self.style.SUCCESS(
                f"Queued peer-assignment notices for {course.slug}/{project.slug} "
                f"({result['assignments']} assignments).",
            ))
            return
        raise CommandError(
            f"Not queued for {course.slug}/{project.slug}: {result['reason']}.",
        )
