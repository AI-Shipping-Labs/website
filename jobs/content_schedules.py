"""Recurring schedules for course email, coursework, and conversion measurement."""


def content_schedule_definitions(definition):
    return (
        definition(
            'aihero-sequence-dispatch',
            'email_app.services.aihero_sequence.dispatch_due',
            '* * * * *',
            description='every minute',
        ),
        definition(
            'meta-buildcamp-purchase-reconciliation',
            'integrations.meta.roster.reconcile_meta_purchases',
            '10 * * * *',
            description='hourly at :10 UTC',
        ),
        definition(
            'meta-complete-registration-retry',
            'integrations.meta.registration.retry_registrations',
            '*/10 * * * *',
            description='every 10 min',
        ),
        definition(
            'coursework-deadline-reminders',
            'community_base.coursework.deadline_reminders.queue_due_reminders',
            '*/5 * * * *',
            description='every 5 min',
        ),
        definition(
            'coursework-close-due-deadlines',
            'community_base.coursework.deadlines.close_due_deadlines',
            '*/5 * * * *',
            description='every 5 min',
        ),
        definition(
            'self-paced-peer-review-batches',
            'content.tasks.peer_reviews.form_self_paced_review_batches',
            '*/15 * * * *',
            description='every 15 min',
        ),
        definition(
            'coursework-form-pooled-batches',
            'jobs.tasks.community_base_jobs.form_pooled_batches',
            '*/15 * * * *',
            description='every 15 min',
        ),
        definition(
            'coursework-expire-pooled-reviews',
            'jobs.tasks.community_base_jobs.expire_pooled_reviews',
            '*/15 * * * *',
            description='every 15 min',
        ),
    )
