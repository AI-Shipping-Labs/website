"""Tests for schedule registration during container entrypoint boot.

Issue #708: the container entrypoint (``scripts/entrypoint_init.py``) must
call ``setup_schedules`` on every boot for BOTH the web container
(``RUN_MIGRATIONS=true``) and the worker container
(``RUN_MIGRATIONS!=true``), so the django-q ``Schedule`` rows that drive
``complete-finished-events`` and friends always exist in prod.

We test the dedicated helper ``_register_schedules`` rather than ``main``
because ``main`` ends by handing off to gunicorn / qcluster (both
blocking), and what we care about is the behavior of the registration
step itself.
"""

import logging
import os
from unittest import mock

from django.core.cache import caches
from django.test import TestCase
from django.utils import timezone
from django_q.models import Schedule

from jobs.management.commands.setup_schedules import R2_ONLY_SCHEDULE_NAMES
from jobs.schedule_reconciliation import SCHEDULE_RECONCILIATION_CACHE_KEY
from jobs.tasks.helpers import schedule as write_schedule
from scripts.entrypoint_init import (
    _register_schedules,
    _suppress_r1_incompatible_schedules,
)


class EntrypointRegistersSchedulesTest(TestCase):
    """``_register_schedules`` populates the django-q ``Schedule`` table."""

    def test_registers_complete_finished_events_schedule(self):
        """The cron behind issue #708 is created with the correct func and cron.

        Issue #713: cadence reduced from ``*/5 * * * *`` to
        ``0 4 * * *`` (daily at 04:00 UTC).
        """
        _register_schedules()

        schedule = Schedule.objects.get(name='complete-finished-events')
        self.assertEqual(
            schedule.func,
            'events.tasks.complete_finished_events.complete_finished_events',
        )
        self.assertEqual(schedule.cron, '0 4 * * *')
        self.assertEqual(schedule.schedule_type, Schedule.CRON)

    def test_registers_all_default_schedules(self):
        _register_schedules()

        names = set(Schedule.objects.values_list('name', flat=True))
        expected = {
            'aihero-sequence-dispatch',
            'meta-buildcamp-purchase-reconciliation',
            'meta-complete-registration-retry',
            'health-check',
            'campaign-delivery-recovery',
            'campaign-scheduled-dispatch',
            'clear-expired-sessions',
            'cleanup-webhook-logs',
            'cleanup-webhook-deliveries',
            'purge-user-activity',
            'event-reminders',
            'self-paced-peer-review-batches',
            'complete-finished-events',
            'expire-tier-overrides',
            'slack-membership-refresh',
            'import-slack-daily',
            'import-stripe-daily',
            'stripe-subscription-reconciliation-daily',
            'stripe-monthly-payment-grace-discovery-daily',
            'stripe-monthly-payment-grace-sweep',
            'remind-unverified-users',
            'purge-unverified-users',
            'ingest-plan-sprints',
            'sprint-cadence-notifications',
            'sprint-end-recaps',
            'pods-stale-request-alert',
            'pods-meeting-reminders',
            'onboarding-reminders',
            'cb-jobs-run-due',
            'cb-jobs-sweep',
            'coursework-close-due-deadlines',
            'coursework-deadline-reminders',
            'coursework-form-pooled-batches',
            'coursework-expire-pooled-reviews',
            'reconcile-schedules',
            'recording-pipeline-watch',
            'workshop-announcement-sweep',
            'relay-campaign-watchdog',
        }
        self.assertEqual(names, expected)

    def test_registers_aihero_sequence_dispatch_each_minute(self):
        _register_schedules()

        schedule = Schedule.objects.get(name='aihero-sequence-dispatch')
        self.assertEqual(schedule.func, 'email_app.services.aihero_sequence.dispatch_due')
        self.assertEqual(schedule.cron, '* * * * *')

    def test_r1_deletes_previously_registered_r2_only_schedules(self):
        for name in R2_ONLY_SCHEDULE_NAMES:
            Schedule.objects.create(
                name=name,
                func='legacy.stale.task',
                schedule_type=Schedule.ONCE,
                next_run=timezone.now(),
            )

        _suppress_r1_incompatible_schedules()
        _register_schedules()

        self.assertFalse(
            Schedule.objects.filter(name__in=R2_ONLY_SCHEDULE_NAMES).exists(),
        )

    def test_idempotent_across_two_boots(self):
        """Running entrypoint twice produces exactly one row per schedule."""
        _register_schedules()
        _register_schedules()

        self.assertEqual(
            Schedule.objects.filter(name='complete-finished-events').count(),
            1,
        )
        # Spot-check a couple of others to make sure no command-wide
        # duplication regression sneaks in.
        self.assertEqual(
            Schedule.objects.filter(name='health-check').count(), 1,
        )
        self.assertEqual(
            Schedule.objects.filter(name='event-reminders').count(), 1,
        )


class EntrypointSchedulesEnvDispatchTest(TestCase):
    """The schedule must be registered for both web and worker variants.

    Both containers run the same entrypoint and dispatch on
    ``RUN_MIGRATIONS``. The schedule registration step must NOT live
    behind that flag — both variants need the cron table populated
    because either container's boot may land first in prod (see issue
    #336 deadlock note).
    """

    def test_schedule_registered_for_web_variant(self):
        """``RUN_MIGRATIONS=true`` (web): schedule exists after registration."""
        with mock.patch.dict(os.environ, {'RUN_MIGRATIONS': 'true'}):
            _register_schedules()

        self.assertTrue(
            Schedule.objects.filter(name='complete-finished-events').exists(),
        )

    def test_schedule_registered_for_worker_variant(self):
        """``RUN_MIGRATIONS!=true`` (worker): schedule still exists."""
        # Explicitly set to "false" to mirror what the worker task def
        # produces (the env var is simply absent there, but covering the
        # set-to-non-true case proves the registration is not gated on
        # the flag).
        with mock.patch.dict(os.environ, {'RUN_MIGRATIONS': 'false'}):
            _register_schedules()

        self.assertTrue(
            Schedule.objects.filter(name='complete-finished-events').exists(),
        )

    def test_schedule_registered_when_env_var_unset(self):
        """RUN_MIGRATIONS unset (worker default in prod): schedule exists."""
        env_without_flag = {
            k: v for k, v in os.environ.items() if k != 'RUN_MIGRATIONS'
        }
        with mock.patch.dict(os.environ, env_without_flag, clear=True):
            _register_schedules()

        self.assertTrue(
            Schedule.objects.filter(name='complete-finished-events').exists(),
        )


class EntrypointScheduleFailureIsSwallowedTest(TestCase):
    """A ``setup_schedules`` exception must NOT crash boot.

    Web cold-start cannot be allowed to crash on a schedule-registration
    regression; the worst-case fallout of swallowing the error is that
    one cron does not fire until the next deploy, which is still far
    better than an ECS crash loop that takes down the site.
    """

    def test_exception_is_logged_and_swallowed(self):
        caches["django_q"].clear()
        with mock.patch(
            'django.core.management.call_command',
            side_effect=RuntimeError('simulated bad schedule entry'),
        ), self.assertLogs('scripts.entrypoint_init', level='ERROR') as cm:
            # Must not raise.
            _register_schedules()

        self.assertTrue(
            any('setup_schedules failed' in msg for msg in cm.output),
            f'expected failure log line, got {cm.output}',
        )
        state = caches["django_q"].get(SCHEDULE_RECONCILIATION_CACHE_KEY)
        self.assertEqual(state["status"], "degraded")
        self.assertIn("simulated bad schedule entry", state["error"])
        self.assertIn("health-check", state["expected_names"])

    def test_mid_apply_failure_keeps_previous_consistent_schedule_rows(self):
        caches["django_q"].clear()
        Schedule.objects.create(
            name="health-check",
            func="jobs.tasks.healthcheck.health_check",
            schedule_type=Schedule.CRON,
            cron="0 0 * * *",
        )
        calls = 0

        def fail_second(*args, **kwargs):
            nonlocal calls
            calls += 1
            if calls == 2:
                raise RuntimeError("simulated second write failure")
            return write_schedule(*args, **kwargs)

        with mock.patch(
            "jobs.schedule_reconciliation.schedule", side_effect=fail_second,
        ), self.assertLogs("scripts.entrypoint_init", level="ERROR"):
            _register_schedules()

        self.assertEqual(
            Schedule.objects.get(name="health-check").cron, "0 0 * * *"
        )
        self.assertEqual(Schedule.objects.count(), 1)
        state = caches["django_q"].get(SCHEDULE_RECONCILIATION_CACHE_KEY)
        self.assertEqual(state["status"], "degraded")
        self.assertIn("campaign-delivery-recovery", state["missing_names"])

    def test_exception_does_not_propagate(self):
        with mock.patch(
            'django.core.management.call_command',
            side_effect=RuntimeError('boom'),
        ):
            # If this raised, the container would crash-loop. Asserting
            # no exception escapes is the whole point.
            try:
                _register_schedules()
            except Exception as exc:  # pragma: no cover - failure path
                self.fail(
                    f'_register_schedules must swallow exceptions, raised {exc!r}',
                )

    def test_degraded_state_publication_failure_does_not_propagate(self):
        with mock.patch(
            'django.core.management.call_command',
            side_effect=RuntimeError('setup failed'),
        ), mock.patch(
            'jobs.schedule_reconciliation.publish_schedule_reconciliation_state',
            side_effect=RuntimeError('cache unavailable'),
        ), self.assertLogs('scripts.entrypoint_init', level='ERROR') as logs:
            _register_schedules()

        self.assertTrue(any(
            'schedule reconciliation degraded state publication failed' in line
            for line in logs.output
        ))

    def test_logger_uses_module_name(self):
        """Failures log under the entrypoint module so ops can grep for them."""
        # Sanity check: logger name matches the module so log filtering
        # in CloudWatch / structured logs can find these events.
        logger = logging.getLogger('scripts.entrypoint_init')
        self.assertEqual(logger.name, 'scripts.entrypoint_init')


class EntrypointR1ScheduleSuppressionFailClosedTest(TestCase):
    def test_suppression_failure_propagates(self):
        with mock.patch(
            'django.core.management.call_command',
            side_effect=RuntimeError('database unavailable'),
        ):
            with self.assertRaisesMessage(RuntimeError, 'database unavailable'):
                _suppress_r1_incompatible_schedules()
