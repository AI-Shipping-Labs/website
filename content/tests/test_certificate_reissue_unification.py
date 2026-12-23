"""End-to-end tests for AISL certificate unification and self-service name correction/reissue."""

from unittest.mock import MagicMock, patch

from community_base.coursework.models import CertificateReissueItem, ProfileNameCorrectionAudit
from community_base.curriculum.models import Certificate as CBCertificate
from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.test import TestCase, override_settings
from django.urls import reverse

from content.models import (
    Cohort,
    Course,
    CourseCertificate,
    CourseProject,
    PeerReview,
    ProjectSubmission,
)
from content.models.peer_review import ProjectState
from content.services.attempt_certificates import generate_attempt_certificates
from integrations.services.banner_generator.certificates import render_certificate_pdf_to_s3

User = get_user_model()


class ASLCertificateUnificationAndReissueTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.course = Course.objects.create(
            slug='ai-buildcamp',
            title='AI Buildcamp',
            status='published',
            peer_review_enabled=True,
            project_passing_score=8,
        )
        cls.extension = cls.course.aisl_extension
        cls.extension.certificate_template = 'ai-buildcamp-certificate'
        cls.extension.save()

        cls.cohort = Cohort.objects.create(
            course=cls.course,
            name='Spring 2026',
            mode='cohort',
            is_active=True,
        )
        cls.project = CourseProject.objects.create(
            course=cls.course,
            cohort=cls.cohort,
            slug='final-project',
            title='Final Project',
            submission_due_at='2026-03-01T00:00:00Z',
            review_due_at='2026-03-08T00:00:00Z',
            state=ProjectState.COMPLETED,
            evaluation_criteria=[
                {
                    'id': 'quality',
                    'title': 'Quality',
                    'type': 'scale',
                    'options': [
                        {'text': 'Low', 'points': 0},
                        {'text': 'Pass', 'points': 10},
                    ],
                }
            ],
        )

        cls.student_a = User.objects.create_user(
            email='alice@example.com',
            password='pw',
            first_name='Alice',
            last_name='Typo',
        )
        cls.sub_a = ProjectSubmission.objects.create(
            user=cls.student_a,
            course=cls.course,
            cohort=cls.cohort,
            course_project=cls.project,
            project_url='https://github.com/alice/proj',
            status='review_complete',
        )

        cls.student_b = User.objects.create_user(
            email='bob@example.com',
            password='pw',
            first_name='Bob',
            last_name='Untouched',
        )
        cls.sub_b = ProjectSubmission.objects.create(
            user=cls.student_b,
            course=cls.course,
            cohort=cls.cohort,
            course_project=cls.project,
            project_url='https://github.com/bob/proj',
            status='review_complete',
        )
        PeerReview.objects.create(
            submission=cls.sub_a,
            reviewer=cls.student_b,
            is_complete=True,
            criteria_scores={'quality': 1},
        )
        PeerReview.objects.create(
            submission=cls.sub_b,
            reviewer=cls.student_a,
            is_complete=True,
            criteria_scores={'quality': 1},
        )

    @override_settings(
        CONTENT_CDN_BASE='https://cdn.aishippinglabs.com',
        CLOUDFRONT_DISTRIBUTION_ID='EASL123456',
    )
    def test_issuance_unifies_onto_cb_certificate_and_reissues_on_name_correction(self):
        rendered_names = []

        def fake_render_to_s3(cert, *, course, recipient_name=None):
            name = (recipient_name or '').strip() or cert.user.get_full_name()
            rendered_names.append((cert.id, name))
            return f'https://cdn.aishippinglabs.com/banners/certificates/{course.slug}/{cert.id}.pdf'

        result = generate_attempt_certificates(
            self.course,
            self.project,
            render_to_s3_fn=fake_render_to_s3,
        )
        self.assertEqual(result.created_count, 2, msg=repr(result))

        cert_a = CourseCertificate.objects.get(user=self.student_a, course=self.course)
        cert_b = CourseCertificate.objects.get(user=self.student_b, course=self.course)

        # Unification: cb_curriculum.Certificate exists for both with identical UUID & URL
        cb_cert_a = CBCertificate.objects.get(pk=cert_a.id)
        cb_cert_b = CBCertificate.objects.get(pk=cert_b.id)
        self.assertEqual(cb_cert_a.url, cert_a.pdf_url)
        self.assertEqual(cb_cert_b.url, cert_b.pdf_url)

        # Student A corrects their profile name via shared Community Base flow
        self.client.force_login(self.student_a)
        rendered_names.clear()
        cf_client = MagicMock()

        with (
            patch(
                'integrations.services.banner_generator.certificates.render_certificate_pdf_to_s3',
                side_effect=fake_render_to_s3,
            ),
            patch('boto3.client', return_value=cf_client),
        ):
            resp = self.client.post(
                reverse('coursework_name_correction'),
                {'profile_name': 'Alice Corrected', 'confirm': '1'},
            )
        self.assertEqual(resp.status_code, 302)

        # Profile name is the single source of truth
        self.student_a.refresh_from_db()
        self.assertEqual(self.student_a.get_full_name(), 'Alice Corrected')

        # Reissued at the SAME URL, CloudFront invalidated
        cert_a.refresh_from_db()
        cb_cert_a.refresh_from_db()
        self.assertEqual(cb_cert_a.url, cert_a.pdf_url)
        self.assertEqual(rendered_names, [(cert_a.id, 'Alice Corrected')])
        self.assertEqual(cf_client.create_invalidation.call_count, 1)
        invalidated = cf_client.create_invalidation.call_args.kwargs['InvalidationBatch'][
            'Paths'
        ]['Items']
        self.assertEqual(
            invalidated,
            [f'/banners/certificates/{self.course.slug}/{cert_a.id}.pdf'],
        )

        # Public certificate page at unchanged URL shows the new name & LinkedIn add link
        page_resp = self.client.get(reverse('certificate_page', args=[cert_a.id]))
        self.assertEqual(page_resp.status_code, 200)
        self.assertContains(page_resp, 'Alice Corrected')
        self.assertContains(page_resp, 'linkedin.com/profile/add')

        # Audit record exists
        audit = ProfileNameCorrectionAudit.objects.get(user=self.student_a)
        self.assertEqual(audit.old_name, 'Alice Typo')
        self.assertEqual(audit.new_name, 'Alice Corrected')
        self.assertEqual(audit.origin, 'self_service')
        self.assertEqual(audit.status, ProfileNameCorrectionAudit.Status.COMPLETED)
        self.assertEqual(len(audit.certificates_reissued), 1)

        # Future issuance uses the corrected profile name
        with patch(
            'integrations.services.banner_generator.certificates.render_to_s3',
        ) as mock_r2s3:
            render_certificate_pdf_to_s3(cert_a, course=self.course)
            self.assertEqual(mock_r2s3.call_args.kwargs['data']['name'], 'Alice Corrected')

        # Student B untouched
        self.student_b.refresh_from_db()
        self.assertEqual(self.student_b.get_full_name(), 'Bob Untouched')
        self.assertFalse(ProfileNameCorrectionAudit.objects.filter(user=self.student_b).exists())

    def test_backfill_command_promotes_existing_course_certificates(self):
        cert = CourseCertificate.objects.create(
            user=self.student_a,
            course=self.course,
            submission=self.sub_a,
            pdf_url='https://cdn.aishippinglabs.com/banners/certificates/ai-buildcamp/legacy.pdf',
        )
        self.assertEqual(CBCertificate.objects.count(), 0)

        call_command('backfill_cb_certificates')

        cb_cert = CBCertificate.objects.get(pk=cert.id)
        self.assertEqual(cb_cert.url, cert.pdf_url)

    def test_reissue_failure_is_recorded_and_retryable(self):
        cert = CourseCertificate.objects.create(
            user=self.student_a,
            course=self.course,
            submission=self.sub_a,
            pdf_url=f'https://cdn.aishippinglabs.com/banners/certificates/{self.course.slug}/x.pdf',
        )
        call_command('backfill_cb_certificates')

        self.client.force_login(self.student_a)
        with patch(
            'integrations.services.banner_generator.certificates.render_certificate_pdf_to_s3',
            side_effect=RuntimeError('Lambda timeout'),
        ):
            resp = self.client.post(
                reverse('coursework_name_correction'),
                {'profile_name': 'Alice Retry', 'confirm': '1'},
            )
        self.assertEqual(resp.status_code, 302)
        item = CertificateReissueItem.objects.get(user=self.student_a)
        self.assertEqual(item.status, CertificateReissueItem.Status.FAILED)

        with patch(
            'integrations.services.banner_generator.certificates.render_certificate_pdf_to_s3',
            return_value=cert.pdf_url,
        ):
            retry_resp = self.client.post(reverse('coursework_name_correction_retry'))
        self.assertEqual(retry_resp.status_code, 302)
        item.refresh_from_db()
        self.assertEqual(item.status, CertificateReissueItem.Status.SUCCEEDED)

    @override_settings(
        CONTENT_CDN_BASE='https://cdn.aishippinglabs.com',
        CLOUDFRONT_DISTRIBUTION_ID='EASL123456',
    )
    def test_cloudfront_invalidation_failure_is_recorded_and_retryable(self):
        cert = CourseCertificate.objects.create(
            user=self.student_a,
            course=self.course,
            submission=self.sub_a,
            pdf_url=f'https://cdn.aishippinglabs.com/banners/certificates/{self.course.slug}/cf-fail.pdf',
        )
        call_command('backfill_cb_certificates')

        failing_cf = MagicMock()
        failing_cf.create_invalidation.side_effect = RuntimeError('CloudFront error')

        self.client.force_login(self.student_a)
        with (
            patch(
                'integrations.services.banner_generator.certificates.render_certificate_pdf_to_s3',
                return_value=cert.pdf_url,
            ),
            patch('boto3.client', return_value=failing_cf),
        ):
            resp = self.client.post(
                reverse('coursework_name_correction'),
                {'profile_name': 'Alice CF Retry', 'confirm': '1'},
            )
        self.assertEqual(resp.status_code, 302)
        item = CertificateReissueItem.objects.get(user=self.student_a)
        self.assertEqual(item.status, CertificateReissueItem.Status.FAILED)
        self.assertIn('CloudFront invalidation failed', item.error)
        audit = ProfileNameCorrectionAudit.objects.get(user=self.student_a)
        self.assertEqual(audit.status, ProfileNameCorrectionAudit.Status.FAILED)

        working_cf = MagicMock()
        with (
            patch(
                'integrations.services.banner_generator.certificates.render_certificate_pdf_to_s3',
                return_value=cert.pdf_url,
            ),
            patch('boto3.client', return_value=working_cf),
        ):
            retry_resp = self.client.post(reverse('coursework_name_correction_retry'))
        self.assertEqual(retry_resp.status_code, 302)
        item.refresh_from_db()
        audit.refresh_from_db()
        self.assertEqual(item.status, CertificateReissueItem.Status.SUCCEEDED)
        self.assertEqual(audit.status, ProfileNameCorrectionAudit.Status.COMPLETED)
        self.assertEqual(working_cf.create_invalidation.call_count, 1)
