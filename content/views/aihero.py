"""Learner entry point for the AI Hero project and completion certificate."""

from django import forms
from django.contrib.auth.decorators import login_required
from django.core.validators import URLValidator
from django.http import Http404
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_http_methods

from content.access import can_access
from content.models import Course, CourseCertificate, ProjectSubmission
from content.services.aihero_certificates import AI_HERO_SLUG, submit_aihero_project
from content.views.peer_review import project_submit

INPUT_CLASSES = (
    'w-full min-h-[44px] rounded-md border border-border bg-background px-3 text-foreground '
    'focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent disabled:opacity-75'
)


class AiHeroProjectForm(forms.Form):
    recipient_name = forms.CharField(
        label='Name on certificate', max_length=200,
        widget=forms.TextInput(attrs={'class': INPUT_CLASSES, 'autocomplete': 'name'}),
    )
    project_url = forms.URLField(
        label='Project URL', max_length=500, assume_scheme='https',
        validators=[URLValidator(schemes=['http', 'https'])],
        widget=forms.URLInput(attrs={'class': INPUT_CLASSES, 'autocomplete': 'url'}),
    )

    def __init__(self, data=None, *, user, course):
        super().__init__(data, initial={'recipient_name': user.get_full_name()})
        submission = ProjectSubmission.objects.filter(user=user, course=course, course_project=None).first()
        if submission is not None:
            self.initial['project_url'] = submission.project_url
            self.fields['project_url'].disabled = True


@require_http_methods(['GET', 'HEAD', 'POST'])
@login_required(login_url='/accounts/login/')
def aihero_project_submit(request):
    course = get_object_or_404(Course, slug=AI_HERO_SLUG, status='published')
    if course.peer_review_enabled:
        return project_submit(request, AI_HERO_SLUG)
    if not can_access(request.user, course):
        raise Http404

    template = 'content/peer_review/aihero_submit.html'
    context = {'course': course}
    if not request.user.email_verified:
        return render(request, template, context, status=403)

    certificate = CourseCertificate.objects.filter(user=request.user, course=course).first()
    if certificate is not None:
        return redirect(certificate.get_absolute_url())

    data = None
    if request.method == 'POST':
        data = request.POST
    form = AiHeroProjectForm(data, user=request.user, course=course)
    if form.is_bound and form.is_valid():
        certificate = submit_aihero_project(request.user, course, **form.cleaned_data)
        return redirect(certificate.get_absolute_url())
    context['form'] = form
    return render(request, template, context)
