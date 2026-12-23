"""Views for peer review: submission, review dashboard, review form, certificate."""

import json

from community_base.coursework.certificate_share import certificate_share
from django.http import Http404, HttpResponseForbidden, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.http import require_POST

from content.access import can_access
from content.models import (
    Course,
    CourseCertificate,
    CourseProject,
    PeerReview,
    ProjectSubmission,
)
from content.services.course_navigation import course_home_url
from content.services.course_next_step import build_next_step
from content.services.peer_review_notifications import notify_review_received
from content.services.peer_review_service import PeerReviewService
from content.services.project_form_adapter import (
    REMOVAL_UNAVAILABLE_MESSAGE,
    build_submission_form,
    certificate_cohort,
    lookup_curriculum_enrollment,
    submission_cohort,
    update_commit_action,
)
from integrations.config import site_base_url


def _require_auth(request):
    """Return a redirect response if user is not authenticated, else None."""
    if not request.user.is_authenticated:
        return redirect(f'/accounts/login/?next={request.path}')
    return None


def _require_course_access(request, course):
    """Return 404 if peer review not enabled, redirect/403 if no access."""
    if not course.peer_review_enabled:
        raise Http404
    auth_redirect = _require_auth(request)
    if auth_redirect:
        return auth_redirect
    if not can_access(request.user, course):
        raise Http404
    return None


# --- User-facing pages ---


def project_submit(request, slug):
    """GET/POST /courses/<slug>/submit -- submit or update project."""
    course = get_object_or_404(Course, slug=slug, status='published')
    guard = _require_course_access(request, course)
    if guard:
        return guard

    user = request.user
    submission = ProjectSubmission.objects.filter(user=user, course=course, course_project__isnull=True).first()
    if submission is None and CourseProject.objects.filter(course=course).exists():
        return redirect(course_home_url(course, section='projects'))

    # The undated slot has no deadline; its lock is the review lifecycle.
    readonly = bool(submission and submission.status != 'submitted')
    cert_cohort = certificate_cohort(user, course)
    enrollment = lookup_curriculum_enrollment(user, cert_cohort)
    context = {
        'course': course,
        'submission': submission,
        'readonly': readonly,
        'project_form': build_submission_form(
            submission=submission,
            enrollment=enrollment, user=user,
            certificate_cohort=cert_cohort,
            commit_id_enabled=False, resolve_commit=True,
        ),
    }

    if request.method == 'POST':
        if readonly:
            return render(request, 'content/peer_review/submit.html', context)

        if request.POST.get('action') == 'delete':
            context['error'] = REMOVAL_UNAVAILABLE_MESSAGE
            return render(request, 'content/peer_review/submit.html', context)

        if request.POST.get('action') == 'update_commit':
            if submission is None:
                context['error'] = 'Save your project first; the first save records the commit.'
                return render(request, 'content/peer_review/submit.html', context, status=400)
            form = build_submission_form(
                data=request.POST, submission=submission,
                enrollment=enrollment, user=user, course=course,
                cohort=submission_cohort(user, course),
                certificate_cohort=cert_cohort,
                commit_id_enabled=False, resolve_commit=True,
            )
            ok, message = update_commit_action(form, submission)
            context.update(
                project_form=form, submission=submission,
                commit_notice=message,
            )
            return render(
                request, 'content/peer_review/submit.html', context,
                status=200 if ok else 400,
            )

        form = build_submission_form(
            data=request.POST,
            submission=submission,
            enrollment=enrollment, user=user,
            course=course,
            cohort=submission_cohort(user, course),
            certificate_cohort=cert_cohort,
            commit_id_enabled=False, resolve_commit=True,
        )
        if form.is_valid():
            submission, _created = form.save()
            context['commit_notice'] = form.commit_notice
            context.update(submission=submission, just_submitted=True, project_form=form)
        else:
            context['project_form'] = form
            return render(request, 'content/peer_review/submit.html', context)

    return render(request, 'content/peer_review/submit.html', context)


def review_dashboard(request, slug):
    """GET /courses/<slug>/reviews -- peer review dashboard."""
    course = get_object_or_404(Course, slug=slug, status='published')
    guard = _require_course_access(request, course)
    if guard:
        return guard

    user = request.user
    submission = ProjectSubmission.objects.filter(user=user, course=course, course_project__isnull=True).first()
    if submission is None and CourseProject.objects.filter(course=course).exists():
        return redirect(course_home_url(course, section='projects'))

    # Reviews assigned to this student
    assigned_reviews = []
    if submission:
        assigned_reviews = list(
            PeerReview.objects.filter(
                reviewer=user,
                submission__course=course,
                submission__course_project__isnull=True,
            ).select_related('submission', 'submission__user')
        )

    # Reviews received on this student's submission
    received_reviews = []
    if submission and submission.status in ('review_complete', 'certified'):
        received_reviews = list(
            submission.reviews.filter(is_complete=True).select_related('reviewer')
        )

    # Certificate
    certificate = None
    if submission and submission.status == 'certified':
        certificate = CourseCertificate.objects.filter(
            user=user, course=course,
        ).first()

    # Waiting state
    waiting_for_batch = (
        submission
        and submission.status == 'submitted'
        and not assigned_reviews
    )

    context = {
        'course': course,
        'submission': submission,
        'assigned_reviews': assigned_reviews,
        'received_reviews': received_reviews,
        'certificate': certificate,
        'waiting_for_batch': waiting_for_batch,
    }
    return render(request, 'content/peer_review/dashboard.html', context)


def review_form(request, slug, submission_id):
    """GET/POST /courses/<slug>/reviews/<submission_id> -- review form."""
    course = get_object_or_404(Course, slug=slug, status='published')
    guard = _require_course_access(request, course)
    if guard:
        return guard

    user = request.user
    submission = get_object_or_404(
        ProjectSubmission, pk=submission_id, course=course,
    )
    if submission.course_project_id:
        return redirect('course_project_review_form', slug=course.slug,
                        attempt_slug=submission.course_project.slug, submission_id=submission_id)

    # Check that the user is assigned to review this submission
    try:
        review = PeerReview.objects.get(submission=submission, reviewer=user)
    except PeerReview.DoesNotExist:
        return HttpResponseForbidden('You are not assigned to review this submission')

    if request.method == 'POST' and not review.is_complete:
        score_raw = request.POST.get('score', '').strip()
        feedback = request.POST.get('feedback', '').strip()

        if not feedback:
            context = {
                'course': course,
                'submission': submission,
                'review': review,
                'error': 'Feedback is required.',
            }
            return render(request, 'content/peer_review/review_form.html', context)

        score = None
        if score_raw:
            try:
                score = int(score_raw)
                if score < 1 or score > 5:
                    score = None
            except (ValueError, TypeError):
                pass

        review.score = score
        review.feedback = feedback
        review.is_complete = True
        review.completed_at = timezone.now()
        review.save(update_fields=['score', 'feedback', 'is_complete', 'completed_at'])

        # Check if all reviews for this submission are now complete
        notify_review_received(review)
        PeerReviewService.check_and_update_submission_status(submission)

        return redirect('peer_review_dashboard', slug=course.slug)

    context = {
        'course': course,
        'submission': submission,
        'review': review,
    }
    return render(request, 'content/peer_review/review_form.html', context)


def _certificate_next_step(certificate):
    """Offer the course's next step on valid certificates only."""
    if certificate.is_revoked:
        return None
    return build_next_step(certificate.course)


def certificate_page(request, certificate_id):
    """GET /certificates/<uuid> -- public certificate page."""
    from community_base.curriculum.models import Certificate as CBCertificate
    from django.urls import reverse

    cb_certificate = (
        CBCertificate.objects.filter(pk=certificate_id)
        .select_related('enrollment__user', 'enrollment__cohort__course')
        .first()
    )
    certificate = get_object_or_404(CourseCertificate, pk=certificate_id)

    is_owner = (
        request.user.is_authenticated and request.user.pk == certificate.user_id
    )
    page_url = f'{site_base_url().rstrip("/")}{certificate.get_absolute_url()}'
    pdf_url = (
        cb_certificate.url.strip()
        if cb_certificate is not None and cb_certificate.url
        else (certificate.pdf_url or '').strip()
    )
    profile_name = (certificate.user.get_full_name() or '').strip()
    context = {
        'cb_certificate': cb_certificate,
        'certificate': certificate,
        'certificate_pdf_url': pdf_url,
        'recipient_name': (
            profile_name or certificate.recipient_name or certificate.user.email
        ),
        'course': certificate.course,
        'landing_next_step': _certificate_next_step(certificate),
        'is_owner': is_owner,
        'name_correction_url': reverse('coursework_name_correction') if is_owner else '',
        'certificate_page_url': page_url,
        # The shared community-base builder: LinkedIn, X, README, embed and
        # personal-page snippets, identical in shape to DataTalks.Club's.
        'share': certificate_share(
            page_url=page_url,
            course_title=certificate.course.title,
            organization_name='AI Shipping Labs',
            issued_at=certificate.issued_at,
            certificate_id=str(certificate.id),
        ),
    }
    return render(request, 'content/peer_review/certificate.html', context)


# --- API endpoints ---


@require_POST
def api_submit_project(request, slug):
    """POST /api/courses/<slug>/submit -- submit or update project."""
    if not request.user.is_authenticated:
        return JsonResponse({'error': 'Authentication required'}, status=401)

    course = get_object_or_404(Course, slug=slug, status='published')
    if not course.peer_review_enabled:
        return JsonResponse({'error': 'Peer review not enabled'}, status=404)
    if not can_access(request.user, course):
        return JsonResponse({'error': 'Access denied'}, status=403)

    user = request.user
    try:
        data = json.loads(request.body)
    except (json.JSONDecodeError, ValueError):
        data = {}

    submission = ProjectSubmission.objects.filter(user=user, course=course, course_project__isnull=True).first()
    if submission is None and CourseProject.objects.filter(course=course).exists():
        return JsonResponse({'error': 'Choose a project attempt on the course page'}, status=409)
    if submission and submission.status != 'submitted':
        return JsonResponse(
            {'error': 'Cannot update submission after review has started'},
            status=400,
        )

    payload = dict(data) if isinstance(data, dict) else {}
    payload['github_link'] = str(payload.get('github_link') or payload.get('project_url') or '')
    payload.setdefault('learning_in_public_links', [])
    # A payload without a commit_id key is a legacy client: the commit field
    # is not collected, so an update keeps the stored value. Payloads that do
    # send one validate through the shared required/format rules.
    legacy_client = 'commit_id' not in payload
    cert_cohort = certificate_cohort(user, course)
    form = build_submission_form(
        data=payload,
        submission=submission,
        user=user,
        course=course,
        cohort=submission_cohort(user, course),
        certificate_cohort=cert_cohort,
        enrollment=lookup_curriculum_enrollment(user, cert_cohort),
        commit_id_enabled=not legacy_client,
    )
    if not form.is_valid():
        errors = {
            field: [str(message) for message in message_list]
            for field, message_list in form.errors.items()
        }
        return JsonResponse({'error': 'Invalid submission', 'errors': errors}, status=400)

    submission, created = form.save()
    return JsonResponse({
        'id': submission.pk,
        'status': submission.status,
        'project_url': submission.project_url,
        'description': submission.description,
        'commit_id': submission.commit_id,
        'learning_in_public_links': submission.learning_in_public_links,
        'time_spent': submission.time_spent,
        'created': created,
    })


def api_review_dashboard(request, slug):
    """GET /api/courses/<slug>/reviews -- review dashboard data."""
    if not request.user.is_authenticated:
        return JsonResponse({'error': 'Authentication required'}, status=401)

    course = get_object_or_404(Course, slug=slug, status='published')
    if not course.peer_review_enabled:
        return JsonResponse({'error': 'Peer review not enabled'}, status=404)
    if not can_access(request.user, course):
        return JsonResponse({'error': 'Access denied'}, status=403)

    user = request.user
    submission = ProjectSubmission.objects.filter(user=user, course=course, course_project__isnull=True).first()

    data = {'submission': None, 'assigned_reviews': [], 'certificate': None}

    if submission:
        data['submission'] = {
            'id': submission.pk,
            'project_url': submission.project_url,
            'description': submission.description,
            'status': submission.status,
            'submitted_at': submission.submitted_at.isoformat(),
        }

        # Assigned reviews
        reviews = PeerReview.objects.filter(
            reviewer=user,
            submission__course=course,
            submission__course_project__isnull=True,
        ).select_related('submission')
        data['assigned_reviews'] = [
            {
                'submission_id': r.submission.pk,
                'project_url': r.submission.project_url,
                'is_complete': r.is_complete,
            }
            for r in reviews
        ]

        # Certificate
        cert = CourseCertificate.objects.filter(user=user, course=course).first()
        if cert:
            data['certificate'] = {
                'id': str(cert.id),
                'url': cert.get_absolute_url(),
                'issued_at': cert.issued_at.isoformat(),
            }

    return JsonResponse(data)


@require_POST
def api_submit_review(request, slug, submission_id):
    """POST /api/courses/<slug>/reviews/<submission_id> -- submit review."""
    if not request.user.is_authenticated:
        return JsonResponse({'error': 'Authentication required'}, status=401)

    course = get_object_or_404(Course, slug=slug, status='published')
    if not course.peer_review_enabled:
        return JsonResponse({'error': 'Peer review not enabled'}, status=404)
    if not can_access(request.user, course):
        return JsonResponse({'error': 'Access denied'}, status=403)
    submission = get_object_or_404(
        ProjectSubmission, pk=submission_id, course=course,
    )

    if submission.course_project_id:
        return JsonResponse({'error': 'Use the project attempt review page'}, status=409)

    user = request.user
    try:
        review = PeerReview.objects.get(submission=submission, reviewer=user)
    except PeerReview.DoesNotExist:
        return JsonResponse(
            {'error': 'You are not assigned to review this submission'},
            status=403,
        )

    if review.is_complete:
        return JsonResponse({'error': 'Review already submitted'}, status=400)

    try:
        data = json.loads(request.body)
    except (json.JSONDecodeError, ValueError):
        data = {}

    feedback = data.get('feedback', '').strip()
    if not feedback:
        return JsonResponse({'error': 'feedback is required'}, status=400)

    score = data.get('score')
    if score is not None:
        try:
            score = int(score)
            if score < 1 or score > 5:
                score = None
        except (ValueError, TypeError):
            score = None

    review.score = score
    review.feedback = feedback
    review.is_complete = True
    review.completed_at = timezone.now()
    review.save(update_fields=['score', 'feedback', 'is_complete', 'completed_at'])

    notify_review_received(review)
    PeerReviewService.check_and_update_submission_status(submission)

    return JsonResponse({
        'id': review.pk,
        'is_complete': True,
        'score': review.score,
    })
