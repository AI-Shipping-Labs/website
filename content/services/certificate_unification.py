"""Unification of AISL course certificates onto ``community_base.curriculum.Certificate``.

Mirrors ``content.CourseCertificate`` rows onto ``cb_curriculum.Certificate``
(preserving the exact UUID primary key and PDF URL) so ``cb_curriculum.Certificate``
is the serving record on AISL and powers self-service profile name correction and
reissue via ``community_base.coursework.certificate_reissue``.
"""

from __future__ import annotations

from community_base.coursework.certificate_reissue import (
    invalidate_cloudfront_paths,
    url_path_for_invalidation,
)
from community_base.curriculum.models import (
    Certificate as CBCertificate,
)
from community_base.curriculum.models import (
    Cohort as CBCohort,
)
from community_base.curriculum.models import (
    Enrollment as CBEnrollment,
)
from django.conf import settings
from django.db import transaction

from content.models import Cohort, CourseCertificate
from content.services.coursework_bridge import (
    ensure_curriculum_cohort,
    ensure_curriculum_enrollment,
)


def _resolve_cb_enrollment(course_cert: CourseCertificate) -> CBEnrollment:
    cohort = None
    if course_cert.submission_id and getattr(course_cert.submission, 'course_project_id', None):
        cohort = getattr(course_cert.submission.course_project, 'cohort', None)
    if cohort is None:
        cohort = (
            Cohort.objects.filter(course=course_cert.course)
            .order_by('-start_date', 'pk')
            .first()
        )
    if cohort is not None:
        ensure_curriculum_cohort(cohort)
        return ensure_curriculum_enrollment(course_cert.user, cohort)

    cb_cohort, _ = CBCohort.objects.get_or_create(
        course=course_cert.course,
        slug='default',
        defaults={
            'title': course_cert.course.title[:200],
            'mode': 'self_paced',
        },
    )
    cb_enrollment, _ = CBEnrollment.objects.get_or_create(
        user=course_cert.user,
        cohort=cb_cohort,
        defaults={'certificate_url': (course_cert.pdf_url or '')[:500]},
    )
    return cb_enrollment


@transaction.atomic
def ensure_cb_certificate_for_course_certificate(
    course_cert: CourseCertificate,
) -> CBCertificate:
    """Create or update the ``cb_curriculum.Certificate`` mirror for ``course_cert``."""
    cb_enrollment = _resolve_cb_enrollment(course_cert)
    target_url = (course_cert.pdf_url or '')[:500]
    cb_cert = CBCertificate.objects.filter(pk=course_cert.id).first()
    if cb_cert is None:
        cb_cert = CBCertificate.objects.filter(enrollment=cb_enrollment).first()
    if cb_cert is None:
        cb_cert = CBCertificate.objects.create(
            id=course_cert.id,
            enrollment=cb_enrollment,
            url=target_url,
            hash=str(course_cert.id),
        )
    else:
        changed = []
        if cb_cert.enrollment_id != cb_enrollment.pk:
            cb_cert.enrollment = cb_enrollment
            changed.append('enrollment')
        if cb_cert.url != target_url:
            cb_cert.url = target_url
            changed.append('url')
        if changed:
            cb_cert.save(update_fields=changed)

    if target_url and cb_enrollment.certificate_url != target_url:
        cb_enrollment.certificate_url = target_url
        cb_enrollment.save(update_fields=['certificate_url'])
    return cb_cert


def backfill_cb_certificates() -> int:
    """Backfill all existing ``CourseCertificate`` rows into ``cb_curriculum.Certificate``."""
    existing = dict(CBCertificate.objects.values_list('pk', 'url'))
    count = 0
    qs = CourseCertificate.objects.select_related(
        'user',
        'course',
        'submission__course_project__cohort',
    ).order_by('issued_at', 'pk')
    for cert in qs:
        target_url = (cert.pdf_url or '')[:500]
        if cert.id in existing and existing[cert.id] == target_url:
            continue
        ensure_cb_certificate_for_course_certificate(cert)
        count += 1
    return count


class ASLCertificateReissueBackend:
    """Community Base reissue backend for AI Shipping Labs."""

    def get_profile_name(self, user) -> str:
        full_name = (user.get_full_name() or '').strip()
        if full_name:
            return full_name
        return (user.email or '').strip()

    def set_profile_name(self, user, new_name: str) -> None:
        cleaned = new_name.strip()
        parts = cleaned.split(None, 1)
        user.first_name = parts[0] if parts else ''
        user.last_name = parts[1] if len(parts) > 1 else ''
        user.save(update_fields=['first_name', 'last_name'])
        # Keep CourseCertificate.recipient_name synced with the single profile name.
        CourseCertificate.objects.filter(user=user).update(recipient_name=cleaned[:200])

    def list_user_certificates(self, user) -> list[CBCertificate]:
        revoked_ids = set(
            CourseCertificate.objects.filter(
                user=user,
                revoked_at__isnull=False,
            ).values_list('id', flat=True)
        )
        certs = (
            CBCertificate.objects.filter(enrollment__user=user)
            .exclude(url='')
            .select_related('enrollment__cohort__course', 'enrollment__user')
            .order_by('issued_at', 'pk')
        )
        return [c for c in certs if c.pk not in revoked_ids]

    def reissue_certificate(
        self,
        certificate: CBCertificate,
        *,
        new_name: str,
        cloudfront_client=None,
    ) -> str:
        from integrations.config import get_config
        from integrations.services.banner_generator.certificates import (
            render_certificate_pdf_to_s3,
        )

        course_cert = CourseCertificate.objects.select_related('user', 'course').filter(
            pk=certificate.pk,
            user_id=certificate.enrollment.user_id,
        ).first()
        if course_cert is None:
            raise RuntimeError(f'No AISL CourseCertificate matches {certificate.pk}.')
        if course_cert.is_revoked:
            raise RuntimeError(f'Certificate {certificate.pk} is revoked and cannot be reissued.')

        cdn_url = render_certificate_pdf_to_s3(
            course_cert,
            course=course_cert.course,
            recipient_name=new_name.strip(),
        )
        CourseCertificate.objects.filter(pk=course_cert.pk).update(
            pdf_url=cdn_url,
            recipient_name=new_name.strip()[:200],
        )
        if certificate.url != cdn_url:
            certificate.url = cdn_url
            certificate.save(update_fields=['url'])

        dist_id = (
            get_config('CLOUDFRONT_DISTRIBUTION_ID', '')
            or getattr(settings, 'CLOUDFRONT_DISTRIBUTION_ID', '')
            or ''
        ).strip()
        cf_path = url_path_for_invalidation(cdn_url)
        if dist_id and cf_path:
            ok = invalidate_cloudfront_paths(dist_id, [cf_path], client=cloudfront_client)
            if not ok:
                raise RuntimeError(
                    f'CloudFront invalidation failed for distribution {dist_id}.'
                )
        return cdn_url
