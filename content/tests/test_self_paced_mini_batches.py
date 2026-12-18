"""Tests for self-paced peer review mini-batches of 4 (AI Hero + Buildcamp)."""

from datetime import timedelta
from unittest.mock import patch

from community_base.knowledge_base.models import SECTION_DOCS, KnowledgeBasePage
from community_base.mail.jobs import deliver as deliver_job
from community_base.mail.models import EmailDelivery
from django.contrib.auth import get_user_model
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from content.models import (
    Cohort,
    CohortEnrollment,
    Course,
    CourseCertificate,
    CourseProject,
    PeerReview,
    ProjectSubmission,
)
from content.services.peer_review_notifications import notify_review_received
from content.services.peer_review_service import PeerReviewService
from content.services.project_results import project_result
from content.services.self_paced_batches import (
    expire_self_paced_batches,
    join_self_paced_batch,
    send_self_paced_deadline_reminders,
)
from email_app.services.context_guard import ensure_no_rendered_urls
from email_app.testing import StubRelayClient

User = get_user_model()

CRITERIA = [
    {
        'id': 'readme',
        'title': 'Problem description',
        'description': '',
        'type': 'scale',
        'options': [
            {'points': 0, 'text': 'Missing'},
            {'points': 2, 'text': 'Clear'},
            {'points': 4, 'text': 'Excellent'},
        ],
    },
    {
        'id': 'tests',
        'title': 'Tests',
        'description': '',
        'type': 'scale',
        'options': [
            {'points': 0, 'text': 'None'},
            {'points': 2, 'text': 'Present'},
        ],
    },
]


@override_settings(SITE_BASE_URL='https://aishippinglabs.com')
class SelfPacedMiniBatchFlowTest(TestCase):
    def setUp(self):
        self.course = Course.objects.create(
            title='AI Hero',
            slug='aihero',
            status='published',
            peer_review_enabled=True,
            peer_review_count=3,
        )
        self.cohort = Cohort.objects.create(
            course=self.course,
            name='Self-paced',
            mode='self_paced',
            is_active=True,
        )
        self.project = CourseProject.objects.create(
            course=self.course,
            cohort=self.cohort,
            slug='capstone',
            title='Capstone',
            submission_due_at=None,
            review_due_at=None,
            peer_review_count=3,
            evaluation_criteria=CRITERIA,
        )

    def _create_member_submission(self, idx, *, now=None):
        user = User.objects.create_user(
            email=f'learner-{idx}@test.com',
            first_name=f'Learner{idx}',
        )
        CohortEnrollment.objects.create(user=user, cohort=self.cohort)
        sub = ProjectSubmission.objects.create(
            user=user,
            course=self.course,
            cohort=self.cohort,
            course_project=self.project,
            project_url=f'https://github.com/test/proj-{idx}',
        )
        batch, created = join_self_paced_batch(sub, now=now)
        sub.refresh_from_db()
        return user, sub, batch, created

    def test_progressive_4_learner_flow_and_early_certificate(self):
        t0 = timezone.now()
        u1, s1, b1, c1 = self._create_member_submission(1, now=t0)
        self.assertEqual(c1, 0)
        self.assertEqual(b1.status, 'open')
        self.assertEqual(s1.status, 'submitted')
        self.assertEqual(PeerReview.objects.filter(reviewer=u1).count(), 0)

        u2, s2, b2, c2 = self._create_member_submission(2, now=t0 + timedelta(hours=1))
        self.assertEqual(b2.pk, b1.pk)
        self.assertEqual(c2, 2)
        s1.refresh_from_db()
        self.assertEqual(s1.status, 'in_review')
        self.assertEqual(PeerReview.objects.filter(reviewer=u2).count(), 1)
        self.assertEqual(PeerReview.objects.filter(reviewer=u1).count(), 1)

        u3, s3, b3, c3 = self._create_member_submission(3, now=t0 + timedelta(hours=2))
        self.assertEqual(b3.pk, b1.pk)
        self.assertEqual(c3, 4)
        self.assertEqual(PeerReview.objects.filter(reviewer=u3).count(), 2)
        self.assertEqual(PeerReview.objects.filter(reviewer=u1).count(), 2)

        t_close = t0 + timedelta(hours=3)
        u4, s4, b4, c4 = self._create_member_submission(4, now=t_close)
        self.assertEqual(b4.pk, b1.pk)
        self.assertEqual(c4, 6)
        b4.refresh_from_db()
        self.assertEqual(b4.status, 'closed')
        self.assertEqual(b4.review_deadline, t_close + timedelta(days=7))
        for sub in (s1, s2, s3, s4):
            sub.refresh_from_db()
            self.assertEqual(sub.review_deadline, t_close + timedelta(days=7))
            self.assertEqual(PeerReview.objects.filter(reviewer=sub.user).count(), 3)

        # 5th learner starts a new open batch 1/4
        u5, s5, b5, c5 = self._create_member_submission(5, now=t_close + timedelta(hours=1))
        self.assertNotEqual(b5.pk, b1.pk)
        self.assertEqual(b5.status, 'open')
        self.assertEqual(c5, 0)

        # Learner 1 completes all 3 reviews early -> certificate issued immediately
        for review in PeerReview.objects.filter(reviewer=u1):
            review.criteria_scores = {'readme': 1, 'tests': 1}
            review.is_complete = True
            review.completed_at = t_close + timedelta(days=1)
            review.save()
        cert = PeerReviewService.check_certificate_eligibility(
            u1, self.course, course_project=self.project, now=t_close + timedelta(days=1),
        )
        self.assertIsNotNone(cert)
        self.assertEqual(CourseCertificate.objects.filter(user=u1, course=self.course).count(), 1)
        self.assertTrue(
            EmailDelivery.objects.filter(
                recipient_user=u1,
                idempotency_key=f'coursework.self_paced_certificate:{cert.pk}',
            ).exists()
        )

        # Verify all durable EmailDelivery rows pass URL guard and can resolve
        for delivery in EmailDelivery.objects.filter(purpose='raw_transactional'):
            ensure_no_rendered_urls(delivery.purpose, delivery.context_data)
            stub = StubRelayClient()
            with patch(
                'community_base.mail.backends.relay.configured_client',
                return_value=stub,
            ):
                deliver_job(None, {'delivery_id': str(delivery.id)})
            self.assertEqual(len(stub.calls), 1)
            self.assertTrue(stub.calls[0]['context']['subject'])

    def test_airbnb_review_received_only_sent_if_author_owes_reviews(self):
        t0 = timezone.now()
        u1, s1, _, _ = self._create_member_submission(1, now=t0)
        u2, s2, _, _ = self._create_member_submission(2, now=t0)
        u3, s3, _, _ = self._create_member_submission(3, now=t0)
        u4, s4, _, _ = self._create_member_submission(4, now=t0)

        # u1 has not reviewed anyone -> u2 reviews u1 -> u1 gets review_received reminder
        r21 = PeerReview.objects.get(submission=s1, reviewer=u2)
        r21.criteria_scores = {'readme': 1, 'tests': 1}
        r21.is_complete = True
        r21.completed_at = t0 + timedelta(hours=1)
        r21.save()
        notify_review_received(r21)
        self.assertEqual(
            EmailDelivery.objects.filter(
                recipient_user=u1, purpose='coursework.review_received',
            ).count(),
            1,
        )

        # u2 completes all 3 reviews -> u1 reviews u2 -> u2 does NOT get review_received
        for r in PeerReview.objects.filter(reviewer=u2):
            r.criteria_scores = {'readme': 1, 'tests': 1}
            r.is_complete = True
            r.completed_at = t0 + timedelta(hours=2)
            r.save()
        r12 = PeerReview.objects.get(submission=s2, reviewer=u1)
        r12.criteria_scores = {'readme': 1, 'tests': 1}
        r12.is_complete = True
        r12.completed_at = t0 + timedelta(hours=3)
        r12.save()
        notify_review_received(r12)
        self.assertEqual(
            EmailDelivery.objects.filter(
                recipient_user=u2, purpose='coursework.review_received',
            ).count(),
            0,
        )

    def test_deadline_reminder_and_expiry_no_certificate_if_missed(self):
        t0 = timezone.now()
        u1, s1, _, _ = self._create_member_submission(1, now=t0)
        u2, s2, _, _ = self._create_member_submission(2, now=t0)
        u3, s3, _, _ = self._create_member_submission(3, now=t0)
        u4, s4, batch, _ = self._create_member_submission(4, now=t0)

        # u1 finishes all 3 reviews; u2, u3, u4 do not
        for r in PeerReview.objects.filter(reviewer=u1):
            r.criteria_scores = {'readme': 2, 'tests': 1}
            r.is_complete = True
            r.completed_at = t0 + timedelta(days=1)
            r.save()

        # 24h before deadline -> reminder sent to u2, u3, u4, NOT u1
        t_remind = batch.review_deadline - timedelta(hours=24)
        sent = send_self_paced_deadline_reminders(now=t_remind)
        self.assertEqual(sent, 3)
        self.assertFalse(
            EmailDelivery.objects.filter(
                recipient_user=u1,
                idempotency_key=f'coursework.self_paced_deadline_reminder:{batch.pk}:{s1.pk}',
            ).exists()
        )
        # Idempotent re-run does not duplicate
        send_self_paced_deadline_reminders(now=t_remind)
        self.assertEqual(
            EmailDelivery.objects.filter(
                idempotency_key=f'coursework.self_paced_deadline_reminder:{batch.pk}:{s2.pk}',
            ).count(),
            1,
        )

        # Past deadline -> batch expires; u1 gets certificate (with max score since 0 received), u2 gets none
        t_after = batch.review_deadline + timedelta(hours=1)
        expired = expire_self_paced_batches(now=t_after)
        self.assertEqual(expired, 1)
        batch.refresh_from_db()
        self.assertEqual(batch.status, 'expired')
        self.assertTrue(CourseCertificate.objects.filter(user=u1, course=self.course).exists())
        self.assertFalse(CourseCertificate.objects.filter(user=u2, course=self.course).exists())
        self.assertTrue(
            EmailDelivery.objects.filter(
                recipient_user=u2,
                purpose='coursework.review_window_expired',
                idempotency_key=f'coursework.review_window_expired:{batch.pk}:{s2.pk}',
            ).exists()
        )

        # u2 cannot submit a review after deadline
        self.client.force_login(u2)
        resp = self.client.post(
            reverse('course_project_review_form', kwargs={
                'slug': self.course.slug,
                'attempt_slug': self.project.slug,
                'submission_id': s1.pk,
            }),
            {'criterion-readme': '1', 'criterion-tests': '1', 'feedback': 'Late'},
        )
        self.assertEqual(resp.status_code, 403)

    def test_scoring_median_and_max_when_no_reviews_received(self):
        # Median of 3 reviews: [0, 2, 4] -> 2; [0, 2, 2] -> 2 -> total 4
        r1 = PeerReview(criteria_scores={'readme': 0, 'tests': 0})
        r2 = PeerReview(criteria_scores={'readme': 1, 'tests': 1})
        r3 = PeerReview(criteria_scores={'readme': 2, 'tests': 1})
        med = project_result(CRITERIA, [r1, r2, r3], passing_score=4, reviewed_enough=True, no_review_strategy='max')
        self.assertEqual(med.total, 4)
        self.assertTrue(med.passed)

        # 0 reviews received + reviewed_enough=True + no_review_strategy='max' -> max (4 + 2 = 6)
        max_res = project_result(CRITERIA, [], passing_score=4, reviewed_enough=True, no_review_strategy='max')
        self.assertEqual(max_res.total, 6)
        self.assertTrue(max_res.passed)

    def test_ui_shows_batch_state_todo_airbnb_lock_and_public_guide(self):
        t0 = timezone.now()
        u1, s1, _, _ = self._create_member_submission(1, now=t0)
        u2, s2, _, _ = self._create_member_submission(2, now=t0)

        # u2 reviews u1, but u1 has not reviewed anyone yet
        r21 = PeerReview.objects.get(submission=s1, reviewer=u2)
        r21.criteria_scores = {'readme': 2, 'tests': 1}
        r21.feedback = 'Secret until u1 reviews'
        r21.is_complete = True
        r21.completed_at = t0 + timedelta(minutes=10)
        r21.save()

        self.client.force_login(u1)
        resp = self.client.get(reverse('course_project_reviews', kwargs={
            'slug': self.course.slug,
            'attempt_slug': self.project.slug,
        }))
        self.assertContains(resp, 'Mini-batch (2/4)')
        self.assertContains(resp, 'Who to review')
        self.assertContains(resp, 'Who reviewed you')
        self.assertContains(resp, '1 of 3 peer reviews received')
        self.assertContains(resp, 'Complete your 3 peer reviews')
        self.assertNotContains(resp, 'Secret until u1 reviews')
        # The guide is a docs page synced from the content repo.
        self.assertContains(
            resp,
            'href="/docs/how-self-paced-peer-review-works/"',
        )

    def test_guide_link_serves_the_synced_docs_page(self):
        KnowledgeBasePage.objects.create(
            section=SECTION_DOCS,
            slug='how-self-paced-peer-review-works',
            title='How self-paced peer review works',
            body='## Mini-batches of 4\n\nReview 3 peers.',
            body_html='<h2>Mini-batches of 4</h2><p>Review 3 peers.</p>',
        )
        self.client.logout()
        guide = self.client.get(reverse('self_paced_peer_review_guide'))
        self.assertContains(guide, 'Review 3 peers.')

    def test_old_guide_url_is_gone(self):
        self.client.logout()
        resp = self.client.get('/how-self-paced-peer-review-works')
        self.assertEqual(resp.status_code, 404)

    def test_course_detail_renders_guide_link_with_configured_projects(self):
        self.client.logout()
        resp = self.client.get(reverse('course_detail', kwargs={'slug': self.course.slug}))
        self.assertContains(resp, reverse('self_paced_peer_review_guide'))
        self.assertContains(resp, 'data-testid="how-it-works-guide-link"')
        self.assertContains(resp, 'Review 3 peer projects')
        # Visitors read the flow in "How it works"; the functional
        # peer-review card is for learners with access.
        self.assertNotContains(resp, 'data-testid="course-self-paced-peer-review"')
