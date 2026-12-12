import json

from django import forms
from django.contrib import admin
from django.utils import timezone

from content.admin.widgets import TimestampEditorWidget
from events.models import (
    Event,
    EventFeedback,
    EventInstructor,
    EventRegistration,
    Host,
)
from events.services.post_event_transitions import schedule_followup_check
from notifications.services import notify_safely
from studio.admin_links import studio_link


def make_upcoming(modeladmin, request, queryset):
    """Transition selected events to upcoming status and send notifications."""
    draft_events = list(queryset.filter(status='draft'))
    queryset.filter(status='draft').update(status='upcoming')
    for event in draft_events:
        notify_safely('event', event.pk)
        schedule_followup_check(event.pk)


make_upcoming.short_description = 'Set status to Upcoming'


def make_completed(modeladmin, request, queryset):
    """Transition selected events to completed status."""
    candidates = queryset.filter(status='upcoming')
    event_ids = list(candidates.values_list('pk', flat=True))
    candidates.filter(pk__in=event_ids).update(status='completed')
    for event_id in event_ids:
        schedule_followup_check(event_id)


make_completed.short_description = 'Set status to Completed'


def make_cancelled(modeladmin, request, queryset):
    """Cancel selected events (from any state)."""
    queryset.update(status='cancelled')


make_cancelled.short_description = 'Cancel selected events'


def publish_recordings(modeladmin, request, queryset):
    """Publish selected events as recordings and send notifications."""
    new_publications = list(queryset.filter(published=False).values_list('pk', flat=True))
    queryset.update(published=True, published_at=timezone.now())
    for event_id in new_publications:
        schedule_followup_check(event_id)
    for event in queryset:
        notify_safely('recording', event.pk)


publish_recordings.short_description = 'Publish selected as recordings'


def unpublish_recordings(modeladmin, request, queryset):
    """Unpublish selected events as recordings."""
    queryset.update(published=False, published_at=None)


unpublish_recordings.short_description = 'Unpublish selected recordings'


class EventAdminForm(forms.ModelForm):
    """Custom form for Event that uses the TimestampEditorWidget."""

    class Meta:
        model = Event
        fields = '__all__'
        widgets = {
            'timestamps': TimestampEditorWidget(),
        }

    def clean_timestamps(self):
        """Parse the JSON string back into a Python list."""
        value = self.cleaned_data.get('timestamps', '[]')
        if isinstance(value, list):
            return value
        if isinstance(value, str):
            try:
                parsed = json.loads(value)
                if isinstance(parsed, list):
                    return parsed
            except (json.JSONDecodeError, TypeError):
                pass
        return []


class EventRegistrationInline(admin.TabularInline):
    model = EventRegistration
    extra = 0
    readonly_fields = ['user', 'registered_at']
    can_delete = True


class EventFeedbackInline(admin.TabularInline):
    """Issue #679: inline EventFeedback on the Event change form."""
    model = EventFeedback
    extra = 0
    readonly_fields = ['user', 'created_at', 'updated_at']
    fields = ['user', 'rating', 'comment', 'would_change', 'created_at']
    can_delete = True


class EventInstructorInline(admin.TabularInline):
    """Inline editor for Event-Instructor through rows with ordering."""
    model = EventInstructor
    extra = 0
    ordering = ['position']
    fields = ['instructor', 'position']
    raw_id_fields = ['instructor']


@admin.register(Host)
class HostAdmin(admin.ModelAdmin):
    """Admin for event hosts."""

    list_display = ['name', 'title', 'slug', 'email', 'is_active', 'updated_at']
    list_filter = ['is_active']
    search_fields = ['name', 'title', 'slug', 'email', 'bio']
    prepopulated_fields = {'slug': ('name',)}
    readonly_fields = ['bio_html', 'created_at', 'updated_at']
    ordering = ['name']


@admin.register(Event)
class EventAdmin(admin.ModelAdmin):
    form = EventAdminForm
    list_display = [
        'title', 'slug', 'platform', 'external_host', 'status',
        'start_datetime', 'required_level', 'has_recording_display',
        'registration_count_display', 'studio_link',
    ]
    list_filter = ['status', 'platform', 'external_host', 'required_level', 'published']
    search_fields = ['title', 'description']
    prepopulated_fields = {'slug': ('title',)}
    actions = [
        make_upcoming, make_completed, make_cancelled,
        publish_recordings, unpublish_recordings,
    ]
    inlines = [
        EventInstructorInline,
        EventRegistrationInline,
        EventFeedbackInline,
    ]

    fieldsets = (
        (None, {
            'fields': (
                'title', 'slug', 'description', 'platform', 'external_host',
            ),
        }),
        ('Schedule', {
            'fields': (
                'start_datetime', 'end_datetime', 'timezone', 'location',
            ),
        }),
        ('Join Details', {
            'fields': ('zoom_meeting_id', 'zoom_join_url'),
            'classes': ('collapse',),
        }),
        ('Access', {
            'fields': ('tags', 'required_level'),
        }),
        ('Status', {
            'fields': ('status',),
        }),
        ('Recording', {
            'fields': (
                'recording_url', 'recording_s3_url', 'recording_embed_url',
                'recording_zoom_download_url',
                'recording_upload_enqueued_at',
                'transcript_url', 'transcript_text',
                'timestamps', 'materials', 'core_tools',
                'learning_objectives', 'outcome',
                'cover_image_url',
                'published', 'published_at',
            ),
            'classes': ('collapse',),
        }),
        ('Content Sync', {
            'fields': (
                'content_id', 'source_repo', 'source_path', 'source_commit',
                'related_course',
            ),
            'classes': ('collapse',),
        }),
        ('Studio', {
            'fields': ('studio_link',),
        }),
    )

    readonly_fields = [
        'published_at', 'recording_zoom_download_url',
        'recording_upload_enqueued_at', 'studio_link',
    ]

    @admin.display(description='Studio')
    def studio_link(self, obj):
        return studio_link(
            obj,
            'studio_event_edit',
            lambda o: {'event_id': o.pk},
        )

    def has_recording_display(self, obj):
        return bool(obj.recording_url)

    has_recording_display.short_description = 'Recording'
    has_recording_display.boolean = True

    def registration_count_display(self, obj):
        return str(obj.registration_count)

    registration_count_display.short_description = 'Registrations'

    def save_model(self, request, obj, form, change):
        """Save the event. Zoom meeting creation is handled via Studio."""
        super().save_model(request, obj, form, change)


@admin.register(EventRegistration)
class EventRegistrationAdmin(admin.ModelAdmin):
    list_display = ['event', 'user', 'registered_at']
    list_filter = ['event']
    search_fields = ['user__email', 'event__title']
    readonly_fields = ['registered_at']


@admin.register(EventFeedback)
class EventFeedbackAdmin(admin.ModelAdmin):
    """Issue #679: cross-event feedback browser."""
    list_display = ['event', 'user', 'rating', 'created_at']
    list_filter = ['event', 'rating']
    search_fields = ['user__email', 'event__title', 'comment', 'would_change']
    readonly_fields = ['created_at', 'updated_at']
