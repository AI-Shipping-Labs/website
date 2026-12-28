"""AI Hero browser POST and qualification rules."""

from itertools import product

from django.contrib.auth import get_user_model
from django.test import SimpleTestCase, TestCase

from accounts.utils.tags import remove_tag, set_tags, user_ids_with_exact_tag
from content.models import Course, Enrollment
from content.models.aihero_qualification import PROJECT_MAX_LENGTH, CallConsent, Payer
from content.models.enrollment import SOURCE_ADMIN
from content.services.aihero_qualification import PENDING_CALL_TAG, classify_project
from content.services.enrollment import auto_enroll_on_progress, ensure_enrollment
from crm.models import CRMRecord

ENROLL_URL = '/courses/aihero/enroll'
User = get_user_model()


class AiHeroProjectClassificationTest(SimpleTestCase):
    def test_project_description_takes_precedence_over_learning(self):
        for answer in (
            'AI invoicing tool', "I'm learning by building a Slack bot",
            'AI invoicing tool. Just learning Python.', 'Building InvoicePilot',
            'Automating month-end reconciliation', "I'm building an AI invoicing tool",
            "I'm building AI-powered invoice software",
        ):
            with self.subTest(answer=answer):
                self.assertEqual(classify_project(answer), 'project')

    def test_blank_and_vague_learning_answers(self):
        for answer in (
            '', 'Just learning about agents', 'I want to learn how to build a Slack bot',
            'I am not building a product yet, just learning', 'building an AI agent',
            "I'm learning about building Slack bots", 'Building AI',
        ):
            with self.subTest(answer=answer):
                self.assertEqual(classify_project(answer), 'learner')


class AiHeroQualificationTest(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.course = Course.objects.create(slug='aihero', title='AI Hero', status='published')
        cls.member = User.objects.create_user(email='learner@example.com', email_verified=True)
        cls.staff = User.objects.create_user(email='operator@example.com', is_staff=True)

    def test_consent_and_payer_matrix_controls_queue_even_for_learners(self):
        for consent, payer in product(CallConsent.values, Payer.values):
            with self.subTest(consent=consent, payer=payer):
                user = User.objects.create_user(email=f'{consent}-{payer}@example.com', email_verified=True)
                self.client.force_login(user)
                response = self.client.post(ENROLL_URL, {'aihero_call_consent': consent, 'aihero_payer': payer})
                self.assertRedirects(response, '/courses/aihero/home', fetch_redirect_response=False)
                row = Enrollment.objects.get(user=user, course=self.course)
                self.assertEqual((row.aihero_project, row.aihero_segment), ('', 'learner'))
                self.assertIn(user.pk, user_ids_with_exact_tag('learner'))
                queued = consent == CallConsent.YES and payer in (Payer.SELF, Payer.EMPLOYER)
                self.assertEqual(user.pk in user_ids_with_exact_tag(PENDING_CALL_TAG), queued)
                self.assertEqual(CRMRecord.objects.filter(user=user).exists(), queued)
                if queued:
                    path = {'self': 'Self-pay', 'employer': 'Employer-pay'}[payer]
                    steps = CRMRecord.objects.get(user=user).next_steps
                    self.assertIn(path, steps)
                    self.assertLess(steps.index('paid-community fit'), steps.index('Buildcamp'))

    def test_duplicate_and_reenrollment_keep_original_and_do_not_requeue(self):
        self.client.force_login(self.member)
        set_tags(self.member, ['existing'])
        response = self.client.post(ENROLL_URL, {
            'aihero_project': '  AI invoicing tool  ', 'aihero_call_consent': 'yes', 'aihero_payer': 'self',
        })
        self.assertEqual(response.status_code, 302)
        row = Enrollment.objects.get(user=self.member, course=self.course)
        self.assertEqual((row.aihero_project, row.aihero_segment), ('AI invoicing tool', 'project'))
        self.member.refresh_from_db()
        self.assertCountEqual(self.member.tags, ['existing', 'project', PENDING_CALL_TAG])

        remove_tag(self.member, PENDING_CALL_TAG)
        self.client.post(ENROLL_URL, {'aihero_call_consent': 'yes', 'aihero_payer': 'employer'})
        self.client.post('/courses/aihero/unenroll')
        self.assertIsNone(self.client.get('/courses/aihero').context['aihero_qualification_form'])
        self.client.post(ENROLL_URL, {'aihero_call_consent': 'yes', 'aihero_payer': 'employer'})
        row.refresh_from_db()
        self.assertEqual(row.aihero_payer, 'self')
        self.assertNotIn(self.member.pk, user_ids_with_exact_tag(PENDING_CALL_TAG))
        self.assertEqual(CRMRecord.objects.get(user=self.member).next_steps.count('requested'), 1)
        self.assertEqual(Enrollment.objects.get(
            user=self.member, course=self.course, unenrolled_at__isnull=True,
        ).aihero_segment, '')

    def test_appends_next_steps_and_keeps_archived_contact_discoverable(self):
        CRMRecord.objects.create(user=self.member, status='archived', next_steps='Existing follow-up')
        self.client.force_login(self.member)
        self.client.post(ENROLL_URL, {'aihero_call_consent': 'yes', 'aihero_payer': 'employer'})
        record = CRMRecord.objects.get(user=self.member)
        self.assertEqual(record.status, 'archived')
        self.assertTrue(record.next_steps.startswith('Existing follow-up\n\n'))
        self.client.force_login(self.staff)
        response = self.client.get(f'/studio/crm/?filter=all&tag={PENDING_CALL_TAG}')
        self.assertContains(response, f'data-testid="crm-row-{record.pk}"')

    def test_requires_verified_email_for_questionnaire(self):
        self.member.email_verified = False
        self.member.save(update_fields=['email_verified'])
        self.client.force_login(self.member)
        self.assertIsNone(self.client.get('/courses/aihero').context['aihero_qualification_form'])
        response = self.client.post(ENROLL_URL, {'aihero_call_consent': 'yes', 'aihero_payer': 'self'})
        self.assertRedirects(response, '/courses/aihero', fetch_redirect_response=False)
        self.assertFalse(Enrollment.objects.filter(user=self.member, course=self.course).exists())

    def test_rejects_long_project_and_forged_options(self):
        self.client.force_login(self.member)
        response = self.client.post(ENROLL_URL, {
            'aihero_project': 'x' * (PROJECT_MAX_LENGTH + 1),
            'aihero_call_consent': 'maybe',
            'aihero_payer': 'unknown',
        })
        form = response.context['aihero_qualification_form']
        self.assertEqual(set(form.errors), {'aihero_project', 'aihero_call_consent', 'aihero_payer'})
        self.assertFalse(Enrollment.objects.filter(user=self.member, course=self.course).exists())

    def test_automatic_and_staff_enrollments_stay_unanswered(self):
        auto_enroll_on_progress(self.member, self.course)
        ensure_enrollment(self.staff, self.course, source=SOURCE_ADMIN)
        self.client.force_login(self.member)
        self.client.post(ENROLL_URL, {'aihero_call_consent': 'yes', 'aihero_payer': 'self'})
        rows = Enrollment.objects.filter(course=self.course)
        self.assertCountEqual(rows.values_list('aihero_segment', flat=True), ['', ''])
        self.assertFalse(CRMRecord.objects.filter(user__in=(self.member, self.staff)).exists())
