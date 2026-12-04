from datetime import timedelta
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.test import Client, TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from content.models import Cohort, Course, CourseCertificate, CourseProject, ProjectSubmission
from content.models.certificate_email import CertificateEmailBatch
from content.models.peer_review import ProjectState
from email_app.services.relay_campaigns import RelayCampaignApiError

User = get_user_model()
SUBMIT = "content.services.certificate_emails.submit_transient_list"
READY_PDF = "https://cdn.aishippinglabs.com/certificates/fixture.pdf"


@override_settings(RELAY_BASE_URL="https://relay.example.test", RELAY_API_KEY="fixture-key")
class CertificateEmailsTest(TestCase):
    @classmethod
    def setUpTestData(cls):
        now = timezone.now()
        cls.course = Course.objects.create(
            slug="ai-buildcamp",
            title="AI Engineering Buildcamp: From RAG to Agents",
            status="published",
        )
        cls.cohort = Cohort.objects.create(
            course=cls.course, name="Cohort 4", mode="cohort",
            start_date=now.date() - timedelta(days=30), end_date=now.date(),
        )
        cls.project = CourseProject.objects.create(
            course=cls.course, cohort=cls.cohort, slug="project-1", title="Project 1",
            state=ProjectState.COMPLETED, submission_due_at=now - timedelta(days=5),
            review_due_at=now - timedelta(days=1),
        )
        cls.staff = User.objects.create_user(email="staff@example.com", is_staff=True)

    def setUp(self):
        self.client.force_login(self.staff)
        route = {"course_id": self.course.pk, "project_id": self.project.pk}
        self.review_url = reverse("studio_certificate_emails", kwargs=route)
        self.send_url = reverse("studio_certificate_emails_send", kwargs=route)
        self.reference = f"aisl-certificate-notice-{self.project.pk}"

    def _certificate(self, name, project=None, **fields):
        project = project or self.project
        user = User.objects.create_user(email=f"{name}@example.com")
        submission = ProjectSubmission.objects.create(
            user=user, course=project.course, cohort=project.cohort, course_project=project,
            project_url=f"https://example.com/{name}", status="review_complete",
        )
        values = {"user": user, "course": self.course, "submission": submission, "pdf_url": READY_PDF}
        values.update(fields)
        return CourseCertificate.objects.create(**values)

    def _receipt(self, *, queued=0, skipped=0, replayed=0):
        return {
            "idempotency_key": self.reference,
            "template_key": "raw_transactional",
            "created_count": queued + skipped,
            "enqueued_count": queued,
            "skipped_count": skipped,
            "idempotent_replay_count": replayed,
        }

    def _token(self):
        return self.client.get(self.review_url).context["review"].token

    def _create_excluded_certificates(self):
        self._certificate("missing", pdf_url="")
        self._certificate("revoked", revoked_at=timezone.now())
        self._certificate("unattributed", submission=None)
        other_course = Course.objects.create(slug="elsewhere", title="Other Course")
        other_project = CourseProject.objects.create(
            course=other_course, slug="elsewhere", title="Other Attempt",
        )
        self._certificate("outside", other_project)
        outsider = User.objects.create_user(email="outsider@example.com")
        self._certificate("wrong-owner", user=outsider)

    @patch("email_app.services.relay_campaigns.requests.Session")
    def test_scoped_review_and_real_bulk_adapter(self, mock_session):
        issued = self._certificate("issued")
        another = self._certificate("second")
        self._create_excluded_certificates()
        response = self.client.get(self.review_url)
        self.assertContains(response, "issued@example.com")
        self.assertNotContains(response, "revoked@example.com")
        self.assertNotContains(response, "outside@example.com")
        self.assertNotContains(response, "outsider@example.com")
        self.assertNotContains(response, "From RAG to Agents certificate is ready")
        request = mock_session.return_value.request
        request.assert_not_called()
        self.assertFalse(CertificateEmailBatch.objects.exists())
        request.return_value.status_code = 202
        request.return_value.json.return_value = self._receipt(queued=1, skipped=1)
        self.assertRedirects(
            self.client.post(self.send_url, {"review_token": response.context["review"].token}),
            self.review_url,
        )
        self._assert_relay_request(request, [str(issued.pk), str(another.pk)])
        batch = CertificateEmailBatch.objects.get()
        self.assertEqual(batch.actor, self.staff)
        self.assertEqual((batch.receipt, batch.queued_count, batch.skipped_count), (
            CertificateEmailBatch.Receipt.ACKNOWLEDGED, 1, 1,
        ))
        self.assertContains(self.client.get(self.review_url), self.reference)

    def _assert_relay_request(self, request, expected_keys):
        self.assertEqual(len(request.call_args_list), 1)
        method, url = request.call_args.args
        self.assertEqual((method, url), (
            "POST", "https://relay.example.test/api/transient-recipient-lists/transactional-send",
        ))
        payload = request.call_args.kwargs["json"]
        self.assertEqual(payload["audience"], "aisl")
        self.assertEqual(payload["client"], "aisl-website")
        self.assertEqual(payload["idempotency_key"], self.reference)
        self.assertEqual(payload["list"]["key"], self.reference)
        self.assertEqual([member["source_object_key"] for member in payload["members"]], expected_keys)
        for member in payload["members"]:
            cert_path = f'/certificates/{member["source_object_key"]}'
            self.assertIn(cert_path, member["metadata"]["html_body"])
            self.assertIn(cert_path, member["metadata"]["text_body"])
            self.assertNotIn(READY_PDF, member["metadata"]["html_body"])

    @patch(SUBMIT)
    def test_empty_forged_and_learner_requests_do_not_submit(self, submit):
        response = self.client.get(self.review_url)
        self.assertContains(response, "There are no issued certificates ready to email for this attempt.")
        self.assertNotContains(response, 'data-testid="queue-certificate-emails"')
        self.client.post(self.send_url, {"review_token": response.context["review"].token})
        issued = self._certificate("later")
        self.client.post(self.send_url, {"review_token": "forged"})
        self.client.force_login(issued.user)
        self.assertContains(self.client.get(self.review_url), "Staff access required", status_code=403)
        self.assertContains(self.client.post(self.send_url), "Staff access required", status_code=403)
        submit.assert_not_called()
        self.assertFalse(CertificateEmailBatch.objects.exists())

    @patch(SUBMIT)
    def test_changed_recipient_requires_fresh_review(self, submit):
        issued = self._certificate("renamed")
        token = self._token()
        issued.user.email = "changed@example.com"
        issued.user.save(update_fields=["email"])
        response = self.client.post(self.send_url, {"review_token": token}, follow=True)
        self.assertContains(response, "The reviewed batch has changed")
        submit.assert_not_called()

    @patch(SUBMIT)
    def test_ambiguous_retry_and_later_recipient_reuse_same_message_identities(self, submit):
        first = self._certificate("first")
        token = self._token()
        submit.side_effect = [
            RelayCampaignApiError("timed out"),
            self._receipt(replayed=1),
            self._receipt(queued=1, replayed=1),
        ]
        uncertain = self.client.post(self.send_url, {"review_token": token}, follow=True)
        self.assertContains(uncertain, "Relay did not confirm the batch.")
        self.assertEqual(CertificateEmailBatch.objects.get().receipt, CertificateEmailBatch.Receipt.UNKNOWN)
        self.client.post(self.send_url, {"review_token": token})
        second = self._certificate("second")
        self.client.post(self.send_url, {"review_token": self._token()})
        calls = [call.kwargs for call in submit.call_args_list]
        self.assertEqual([call["idempotency_key"] for call in calls], [self.reference] * 3)
        self.assertEqual(calls[0], calls[1])
        self.assertEqual([member["source_object_key"] for member in calls[2]["members"]], [
            str(first.pk), str(second.pk),
        ])
        batch = CertificateEmailBatch.objects.first()
        self.assertEqual((batch.queued_count, batch.replayed_count), (1, 1))

    @patch(SUBMIT)
    def test_submit_requires_csrf_even_with_a_review_token(self, submit):
        self._certificate("issued")
        no_csrf = Client(enforce_csrf_checks=True)
        no_csrf.force_login(self.staff)
        response = no_csrf.post(self.send_url, {"review_token": self._token()})
        self.assertContains(response, "CSRF verification failed", status_code=403)
        submit.assert_not_called()
