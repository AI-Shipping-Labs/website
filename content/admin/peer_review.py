from django import forms
from django.contrib import admin
from django.db import transaction

from content.models import CourseCertificate, CourseProject, PeerReview, ProjectSubmission
from content.services.project_results import review_points
from content.services.project_state import ProjectStateError, set_project_state, validate_project_state_change


@admin.register(ProjectSubmission)
class ProjectSubmissionAdmin(admin.ModelAdmin):
    list_display = ['user', 'course', 'status', 'submitted_at']
    list_filter = ['status', 'course']
    raw_id_fields = ['user', 'course', 'cohort']
    search_fields = ['user__email', 'course__title', 'project_url']
    readonly_fields = ['submitted_at']


@admin.register(PeerReview)
class PeerReviewAdmin(admin.ModelAdmin):
    list_display = ['reviewer', 'submission', 'is_complete', 'score', 'criteria_total', 'assigned_at']
    list_filter = ['is_complete']
    raw_id_fields = ['submission', 'reviewer']
    search_fields = ['reviewer__email', 'submission__user__email']
    readonly_fields = ['assigned_at']

    def get_queryset(self, request):
        return super().get_queryset(request).select_related(
            'submission__course_project',
        )

    @admin.display(description='Criteria total (pts)')
    def criteria_total(self, obj):
        points = review_points(obj)
        if points is None:
            return '-'
        return f'{points} pts'


@admin.register(CourseCertificate)
class CourseCertificateAdmin(admin.ModelAdmin):
    list_display = ['user', 'course', 'issued_at', 'id']
    raw_id_fields = ['user', 'course', 'submission']
    search_fields = ['user__email', 'course__title']
    readonly_fields = ['issued_at']


class CourseProjectAdminForm(forms.ModelForm):
    class Meta:
        model = CourseProject
        fields = '__all__'

    def clean_state(self):
        state = self.cleaned_data['state']
        if self.instance.pk and state != self.instance.state:
            try:
                validate_project_state_change(self.instance, self.instance.state, state)
            except ProjectStateError as error:
                raise forms.ValidationError(str(error)) from error
        return state


@admin.register(CourseProject)
class CourseProjectAdmin(admin.ModelAdmin):
    """``state`` is CMP's Project.state: staff move it by hand (dated attempts)."""

    form = CourseProjectAdminForm
    list_display = ['title', 'course', 'cohort', 'state', 'submission_due_at', 'review_due_at']
    list_filter = ['state', 'course']
    search_fields = ['title', 'slug']
    raw_id_fields = ['course', 'cohort', 'module']

    def get_readonly_fields(self, request, obj=None):
        if obj and obj.criteria_set_id:
            return ('course', 'criteria_set', 'evaluation_criteria')
        if obj and obj.submissions.filter(reviews__isnull=False).exists():
            return ('criteria_set', 'evaluation_criteria')
        return ('criteria_set',)

    @transaction.atomic
    def save_model(self, request, obj, form, change):
        if not change:
            super().save_model(request, obj, form, change)
            return
        target = obj.state
        obj.state = CourseProject.objects.select_for_update().values_list('state', flat=True).get(pk=obj.pk)
        super().save_model(request, obj, form, change)
        if 'state' in form.changed_data:
            set_project_state(obj, target, actor=request.user)
