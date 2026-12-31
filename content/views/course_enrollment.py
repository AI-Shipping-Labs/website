"""Browser entry points for explicit course enrollment."""

from django import forms
from django.contrib.auth.decorators import login_required
from django.db import transaction
from django.shortcuts import get_object_or_404, redirect
from django.views.decorators.http import require_POST

from accounts.services.signup_gclid import remember_signup_gclid
from content.access import can_access
from content.models import Course
from content.models.aihero_qualification import PROJECT_MAX_LENGTH, CallConsent, Payer
from content.services.aihero_certificates import AI_HERO_SLUG
from content.services.aihero_qualification import asks_qualification, enroll_with_qualification
from content.services.course_navigation import course_home_url
from content.services.course_video_variant import AIHERO_VIDEO_CAMPAIGN
from content.services.enrollment import ensure_enrollment, unenroll


class AiHeroQualificationForm(forms.Form):
    aihero_project = forms.CharField(
        label='What are you building with AI right now — or planning to build in the next 3 months? '
              'One or two sentences is fine.',
        required=False,
        max_length=PROJECT_MAX_LENGTH,
        help_text=f'Optional. Up to {PROJECT_MAX_LENGTH:,} characters.',
        widget=forms.Textarea(attrs={
            'rows': 3,
            'class': 'w-full rounded-md border border-border bg-background px-3 py-2 text-sm '
                     'text-foreground focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent',
        }),
    )
    aihero_call_consent = forms.ChoiceField(
        label="Want a free 15-minute call with our team? We'll map your project to what Buildcamp covers "
              "and tell you honestly if it fits.",
        help_text='We’ll start with paid-community fit and discuss where Buildcamp could fit later.',
        choices=CallConsent.choices,
        widget=forms.RadioSelect,
        error_messages={'required': 'Choose Yes or Not now.'},
    )
    aihero_payer = forms.ChoiceField(
        label='Buildcamp costs $1,799. If you join, who would pay?',
        choices=Payer.choices,
        widget=forms.RadioSelect,
        error_messages={'required': 'Choose who would pay.'},
    )


def qualification_form(course, user, bound_form):
    if bound_form is not None:
        return bound_form
    if asks_qualification(course, user):
        return AiHeroQualificationForm()
    return None


def _enrollment_success(request, course, created):
    if created:
        # The next page render consumes this one-shot GA4 event.
        request.session['gtag_event_pending'] = {
            'event': 'course_enroll',
            'params': {'course_slug': course.slug, 'login_state': 'authenticated'},
        }
    next_unit = course.get_next_unit_for(request.user)
    if next_unit is not None:
        return redirect(next_unit.get_absolute_url())
    return redirect(course_home_url(course))


@require_POST
@login_required(login_url='/accounts/login/')
def enroll_course(request, slug):
    course = get_object_or_404(Course, slug=slug, status='published')
    user = request.user
    if not can_access(user, course) or (slug == AI_HERO_SLUG and not user.email_verified):
        return redirect(course.get_absolute_url())

    form = None
    if asks_qualification(course, user):
        form = AiHeroQualificationForm(request.POST)
        if not form.is_valid():
            # The same landing card renders bound fields and errors.
            from content.views.courses import course_detail

            video_variant = slug == AI_HERO_SLUG and request.GET.get('utm_campaign') == AIHERO_VIDEO_CAMPAIGN
            return course_detail(request, slug, bound_qualification_form=form, video_variant=video_variant)
    with transaction.atomic():
        if form is None:
            _, created = ensure_enrollment(user, course)
        else:
            _, created = enroll_with_qualification(user, course, form.cleaned_data)
        if created and slug == AI_HERO_SLUG:
            remember_signup_gclid(request, user)
    return _enrollment_success(request, course, created)


@require_POST
@login_required(login_url='/accounts/login/')
def unenroll_course(request, slug):
    """Soft-delete the active enrollment."""
    course = get_object_or_404(Course, slug=slug, status='published')
    unenroll(request.user, course)
    return redirect(course.get_absolute_url())
