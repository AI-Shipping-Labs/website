from django.contrib.auth.models import AbstractUser, BaseUserManager
from django.db import models, transaction
from django.db.models.functions import Upper

from accounts.discovery import HEARD_FROM_OTHER_MAX_LENGTH, HeardFrom

IMPORT_SOURCE_MANUAL = "manual"
IMPORT_SOURCE_SLACK = "slack"
IMPORT_SOURCE_COURSE_DB = "course_db"
IMPORT_SOURCE_STRIPE = "stripe"

IMPORT_SOURCE_CHOICES = [
    (IMPORT_SOURCE_MANUAL, "Manual / self signup"),
    (IMPORT_SOURCE_SLACK, "Slack workspace"),
    (IMPORT_SOURCE_COURSE_DB, "Course database"),
    (IMPORT_SOURCE_STRIPE, "Stripe customers"),
]

IMPORT_BATCH_SOURCE_CHOICES = [
    (IMPORT_SOURCE_SLACK, "Slack workspace"),
    (IMPORT_SOURCE_COURSE_DB, "Course database"),
    (IMPORT_SOURCE_STRIPE, "Stripe customers"),
]


class BounceState(models.TextChoices):
    """Tri-state SES bounce status for a User (issue #766).

    Replaces the legacy ``"bounced"`` contact tag. Stored as the
    lower-case slug so query strings like ``?bounce=permanent`` round-trip
    cleanly between the URL and the model field.
    """

    NONE = "none", "No bounce"
    SOFT = "soft", "Soft bounce"
    PERMANENT = "permanent", "Permanent bounce"


# Signup source values (issue #768). Tracks how a ``User`` row was
# originally created so downstream features (per-source retention TTLs,
# per-source verification email copy, UI gating for newsletter-only
# users) can branch on origin without re-deriving it. The ``unknown``
# default exists only as the fallback for pre-existing rows the schema
# migration leaves alone — all new rows are written by their entry
# point with an explicit non-``unknown`` value.
SIGNUP_SOURCE_UNKNOWN = "unknown"
SIGNUP_SOURCE_NEWSLETTER = "newsletter"
SIGNUP_SOURCE_DOWNLOAD = "download"
SIGNUP_SOURCE_SIGNUP = "signup"
SIGNUP_SOURCE_OAUTH = "oauth"
SIGNUP_SOURCE_IMPORTED = "imported"
SIGNUP_SOURCE_STAFF_CREATE = "staff_create"
# Issue #1732: accounts the Maven enrollment webhook creates. Deliberately
# NOT in ``accounts.lifecycle.ACCOUNT_CREATING_SIGNUP_SOURCES`` — the person
# did not create this account themselves, so the derived
# ``Imported / unknown`` lifecycle bucket is unchanged for them.
SIGNUP_SOURCE_MAVEN_WEBHOOK = "maven_webhook"

SIGNUP_SOURCE_CHOICES = [
    (SIGNUP_SOURCE_UNKNOWN, "Unknown (pre-existing row)"),
    (SIGNUP_SOURCE_NEWSLETTER, "Newsletter subscribe"),
    (SIGNUP_SOURCE_DOWNLOAD, "Download request"),
    (SIGNUP_SOURCE_SIGNUP, "Email + password signup"),
    (SIGNUP_SOURCE_OAUTH, "OAuth signup"),
    (SIGNUP_SOURCE_IMPORTED, "Bulk import (Stripe / CSV / course DB)"),
    (SIGNUP_SOURCE_STAFF_CREATE, "Staff-created (Studio)"),
    (SIGNUP_SOURCE_MAVEN_WEBHOOK, "Maven enrollment webhook"),
]


class UserManager(BaseUserManager):
    """Custom user manager where email is the unique identifier."""

    def create_user(self, email, password=None, **extra_fields):
        if not email:
            raise ValueError("Email is required")
        email = self.normalize_email(email)
        extra_fields.setdefault("is_staff", False)
        extra_fields.setdefault("is_superuser", False)
        user = self.model(email=email, **extra_fields)
        if password:
            user.set_password(password)
        else:
            user.set_unusable_password()
        user.save(using=self._db)
        return user

    def create_superuser(self, email, password=None, **extra_fields):
        extra_fields.setdefault("is_staff", True)
        extra_fields.setdefault("is_superuser", True)
        if extra_fields.get("is_staff") is not True:
            raise ValueError("Superuser must have is_staff=True.")
        if extra_fields.get("is_superuser") is not True:
            raise ValueError("Superuser must have is_superuser=True.")
        return self.create_user(email, password, **extra_fields)


class User(AbstractUser):
    """Custom user model with email as the primary identifier.

    Includes profile, payment, and community fields as defined in
    specs 01 (membership tiers) and 02 (payments).
    """

    # Remove username field; email is the identifier
    username = None
    email = models.EmailField("email address", unique=True)

    USERNAME_FIELD = "email"
    REQUIRED_FIELDS = []

    objects = UserManager()

    # Re-export BounceState as a class attribute so callers can use
    # ``User.BounceState.PERMANENT`` (issue #766).
    BounceState = BounceState

    # Profile fields
    email_verified = models.BooleanField(
        default=False,
        help_text="Whether the user's email has been verified.",
    )
    # Lifecycle of an unverified email-signup account (issue #452).
    # ``verification_expires_at`` is set on email-only registration to
    # ``now + UNVERIFIED_USER_TTL_DAYS`` (default 7 days). Cleared to
    # NULL when the user verifies. Social signups never set this field
    # because OAuth providers already verify the address. Existing rows
    # are left NULL by the migration so the policy only applies forward.
    verification_expires_at = models.DateTimeField(
        null=True,
        blank=True,
        help_text=(
            "If set, the unverified user is hard-deleted by the daily "
            "purge task once this timestamp is in the past."
        ),
    )
    verification_reminder_sent_at = models.DateTimeField(
        null=True,
        blank=True,
        help_text=(
            "When the one-shot 'verify or expire' reminder email was "
            "sent. Prevents the daily reminder task from spamming."
        ),
    )
    # Cross-worker resend throttle claim (issue #449). The timestamp uses the
    # database clock; the opaque UUID is an operational compare-and-clear
    # token, never an email-verification credential.
    verification_resend_claimed_at = models.DateTimeField(
        null=True,
        blank=True,
        help_text=(
            "Database time when the current verification-email resend "
            "throttle window was claimed."
        ),
    )
    verification_resend_claim_token = models.UUIDField(
        null=True,
        blank=True,
        editable=False,
        help_text=(
            "Opaque operational token used to release only the matching "
            "failed resend claim; not an email-verification token."
        ),
    )
    unsubscribed = models.BooleanField(
        default=False,
        help_text="Whether the user has unsubscribed from emails.",
    )
    soft_bounce_count = models.PositiveSmallIntegerField(
        default=0,
        help_text=(
            "Running count of transient (soft) SES bounces. Reset to 0 once "
            "the user is auto-unsubscribed at the configured threshold."
        ),
    )
    # Structured bounce state (issue #766). Replaces the legacy "bounced"
    # contact tag with a first-class tri-state field so bounce data can
    # be filtered server-side and the eager-purge bucket can drop dead
    # rows quickly.
    bounce_state = models.CharField(
        max_length=16,
        choices=BounceState.choices,
        default=BounceState.NONE,
        db_index=True,
        help_text="Current SES bounce state for this user.",
    )
    bounce_recorded_at = models.DateTimeField(
        null=True,
        blank=True,
        help_text=(
            "When ``bounce_state`` last flipped to a non-``none`` value. "
            "Powers the 24h eager-purge gate for unverified bounced rows."
        ),
    )
    last_bounce_diagnostic = models.TextField(
        blank=True,
        default="",
        help_text=(
            "SMTP diagnostic from the most recent bounce (truncated to 500 "
            "chars for operator triage)."
        ),
    )
    email_preferences = models.JSONField(
        default=dict,
        blank=True,
        help_text="User email preferences as a JSON object.",
    )

    # Per-user dismissed dashboard cards (issue #1129). A list of stable
    # card-key strings (e.g. "onboarding_prompt", "slack_join"). Persisted
    # server-side so a dismissal survives across devices/sessions rather
    # than living only in the browser's localStorage. Mirrors the existing
    # per-user JSONField patterns (email_preferences, tags). Unknown keys
    # are ignored by the readers; the write endpoint allow-lists keys.
    dashboard_dismissals = models.JSONField(
        default=list,
        blank=True,
        help_text="Dismissed dashboard card keys (per-user member state).",
    )

    # Payment fields (spec 02)
    stripe_customer_id = models.CharField(
        max_length=255,
        blank=True,
        default="",
        help_text="Stripe customer ID.",
    )
    subscription_id = models.CharField(
        max_length=255,
        blank=True,
        default="",
        help_text="Stripe/MoR subscription ID.",
    )
    tier = models.ForeignKey(
        "payments.Tier",
        on_delete=models.PROTECT,
        related_name="users",
        null=True,
        blank=True,
        help_text="Current membership tier. Defaults to 'free' on creation.",
    )
    billing_period_end = models.DateTimeField(
        null=True,
        blank=True,
        help_text="End of the current billing period. Null for free users.",
    )
    pending_tier = models.ForeignKey(
        "payments.Tier",
        on_delete=models.SET_NULL,
        related_name="pending_users",
        null=True,
        blank=True,
        help_text="Tier scheduled after downgrade at billing_period_end.",
    )

    # Community fields (spec 09)
    slack_user_id = models.CharField(
        max_length=255,
        blank=True,
        default="",
        help_text="Slack user ID for community integration.",
    )
    slack_member = models.BooleanField(
        default=False,
        db_index=True,
        help_text="Whether the user's email is verified to be in the Slack workspace.",
    )
    slack_checked_at = models.DateTimeField(
        null=True,
        blank=True,
        db_index=True,
        help_text="When the user's Slack workspace membership was last verified.",
    )

    # UI preferences
    theme_preference = models.CharField(
        max_length=10,
        blank=True,
        default="",
        help_text="User's preferred theme: 'dark', 'light', or '' (follow system).",
    )
    preferred_timezone = models.CharField(
        max_length=100,
        blank=True,
        default="",
        help_text="IANA timezone used for signed-in event time display.",
    )

    # Operator-managed contact tags (issue #354). Free-form short slugs
    # ("early-adopter", "ai-hero-waitlist") used by Studio for segmentation.
    # Always stored as a list of normalized strings (see
    # accounts/utils/tags.py); empty list when there are no tags. SEPARATE
    # namespace from content tags -- never rendered on public pages.
    tags = models.JSONField(
        default=list,
        blank=True,
        help_text="Operator-managed contact tags (Studio-only; staff-only data).",
    )
    # Legacy contact-tag relation. A3.2 (#1692) moved the authoritative
    # relation to ``accounts_ext.MemberExtra.contact_tags``; this column set
    # stays through the expand window so an old image rolling alongside the
    # new one keeps reading and writing a populated table. The contract unit
    # removes it. Readers must go through ``MemberExtra``.
    contact_tags = models.ManyToManyField(
        "accounts_ext.ContactTag",
        related_name="users",
        blank=True,
        help_text="Indexed membership relation mirroring the tags JSON payload.",
    )

    # Import provenance for bulk-created or bulk-reconciled users.
    import_source = models.CharField(
        max_length=32,
        choices=IMPORT_SOURCE_CHOICES,
        default=IMPORT_SOURCE_MANUAL,
        db_index=True,
        help_text="Earliest non-manual source that imported or reconciled this user.",
    )
    imported_at = models.DateTimeField(
        null=True,
        blank=True,
        db_index=True,
        help_text="When the import pipeline first created or reconciled this user.",
    )
    import_metadata = models.JSONField(
        default=dict,
        blank=True,
        help_text="Source-keyed import metadata for audit/debugging, not querying.",
    )

    # Origin of the user row (issue #768). Set at creation by the
    # specific entry point (newsletter, register, OAuth, Stripe webhook,
    # bulk import, Studio create). Pre-existing rows sit at the
    # ``unknown`` default — no heuristic backfill.
    signed_up_for_aihero = models.BooleanField(default=False, db_default=False)
    signup_source = models.CharField(
        max_length=32,
        choices=SIGNUP_SOURCE_CHOICES,
        default=SIGNUP_SOURCE_UNKNOWN,
        db_index=True,
        help_text="How the user row was created (issue #768).",
    )
    # Going-forward signup-time channel attribution captured alongside
    # ``signup_source`` (mechanism). Pre-existing rows remain empty;
    # no backfill.
    signup_referrer = models.CharField(
        max_length=500,
        blank=True,
        default="",
        db_default="",
        help_text="External HTTP referrer URL or host captured at signup time.",
    )
    signup_utm_source = models.CharField(
        max_length=255,
        blank=True,
        default="",
        db_default="",
        db_index=True,
        help_text="UTM source captured at signup time.",
    )
    signup_utm_medium = models.CharField(
        max_length=255,
        blank=True,
        default="",
        db_default="",
        help_text="UTM medium captured at signup time.",
    )
    signup_utm_campaign = models.CharField(
        max_length=255,
        blank=True,
        default="",
        db_default="",
        db_index=True,
        help_text="UTM campaign captured at signup time.",
    )
    signup_utm_content = models.CharField(
        max_length=255,
        blank=True,
        default="",
        db_default="",
        help_text="UTM content captured at signup time.",
    )
    signup_utm_term = models.CharField(
        max_length=255,
        blank=True,
        default="",
        db_default="",
        help_text="UTM term captured at signup time.",
    )
    # Newsletter subscribers are stored on this account row. Keep database
    # defaults for workers still on the previous release during a rollout.
    heard_from = models.CharField(
        max_length=16, choices=HeardFrom, blank=True, default="", db_default="",
    )
    heard_from_other = models.CharField(
        max_length=HEARD_FROM_OTHER_MAX_LENGTH, blank=True, default="", db_default="",
    )
    # Flips True the first time the user does a platform action
    # (verifies email, pays, comments, registers for an event,
    # completes a course unit, links Slack). Idempotent.
    account_activated = models.BooleanField(
        default=False,
        db_index=True,
        help_text=(
            "True once the user has taken a platform action (issue #768). "
            "Used to gate platform-only UI for newsletter-only subscribers."
        ),
    )

    class Meta:
        ordering = ["-date_joined"]
        indexes = [
            # Django requires model index declarations on this nested Meta owner.
            # Issue #1854: ``email__iexact`` compiles to ``UPPER(email) =
            # UPPER(%s)`` on Postgres, which the unique ``email`` index
            # cannot serve. Without this expression index every user lookup
            # by email (``asl users get``, login, webhooks) scans the table.
            models.Index(Upper("email"), name="accounts_user_email_upper"),
        ]

    def __str__(self):
        return self.email

    def save(self, *args, **kwargs):
        """Save the user and keep tag JSON synchronized with its relation.

        Issue #1579 moves the free-tier default to Membership creation, so
        this method no longer assigns a default tier on the User row.
        """
        deactivating = False
        update_fields = kwargs.get("update_fields")
        saving_is_active = (
            update_fields is None or "is_active" in update_fields
        )
        if (
            not self._state.adding
            and self.pk
            and saving_is_active
            and not self.is_active
        ):
            deactivating = (
                type(self)
                .objects.filter(pk=self.pk, is_active=True)
                .exists()
            )

        tags_requested = update_fields is None or "tags" in update_fields
        tags_changed = False
        if tags_requested:
            from accounts.utils.tags import normalize_tags

            normalized_tags = normalize_tags(self.tags)
            self.tags = normalized_tags
            if self._state.adding:
                tags_changed = bool(normalized_tags)
            elif update_fields is not None:
                tags_changed = True
            else:
                stored_tags = (
                    type(self)
                    ._base_manager.filter(pk=self.pk)
                    .values_list("tags", flat=True)
                    .first()
                )
                tags_changed = normalize_tags(stored_tags) != normalized_tags

        if tags_changed:
            from accounts.utils.tags import sync_contact_tags

            with transaction.atomic():
                super().save(*args, **kwargs)
                sync_contact_tags(self)
        else:
            super().save(*args, **kwargs)

        if deactivating:
            from accounts.services.credentials import (
                revoke_api_credentials_on_deactivation,
            )

            revoke_api_credentials_on_deactivation(self)
