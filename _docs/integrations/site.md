# Site integration setup

This page documents every setting declared in
`integrations/settings_keys.py` under the `site` group. Each
section follows the same template — Purpose, Without it, Where to
find it, Prereqs, Rotation, Test vs live.

Unlike the other integration groups, these settings configure the
platform itself rather than a third-party service. They control link
generation, host-mismatch detection, default timezone display, and
operator-side notifications. There is no external dashboard to visit
for these values.

## SITE_BASE_URL

Purpose: Canonical absolute URL of this deploy
(e.g. `https://aishippinglabs.com`). Used everywhere the platform
needs to generate a full link rather than a relative path:

- OAuth callback URLs (Google/GitHub sign-in providers redirect here).
- Calendar invites embed it as the event landing-page URL
  (`events/services/calendar_invite.py`).
- Email templates render absolute links so they keep working when the
  user clicks from outside the browser session.
- UTM-campaign normalization
  (`integrations/models/utm_campaign.py:131`) prefixes site-relative
  paths with this value.
- Host-mismatch banner detection
  (`website/context_processors.py:168`) compares this URL to the
  request host.

Resolution order: package `cb_config.Setting` > read-only legacy fallback >
environment variable `SITE_BASE_URL` > Django setting `SITE_BASE_URL` (defaults
to `https://aishippinglabs.com`).

Without it: Falls back to the Django settings default. If that
default doesn't match the deploy's actual public hostname, OAuth
callbacks fail (Google/GitHub reject the mismatched redirect URI),
email links point at the wrong host, and the host-mismatch banner
shows on every request.

Where to find it: This is operator intent — set it to the canonical
HTTPS URL where this deploy is reachable, including the protocol but
no trailing slash:

```
https://aishippinglabs.com
```

For staging/dev environments, use the actual hostname
(e.g. `https://staging.aishippinglabs.com`).

Prereqs:
- The hostname must resolve to this deploy's load balancer.
- HTTPS must be working (the platform sets several security headers
  that assume HTTPS).
- Any OAuth provider used for sign-in must list the corresponding
  callback URL (typically `<SITE_BASE_URL>/accounts/<provider>/login/callback/`)
  as an authorised redirect URI.

Rotation: Stable for the lifetime of the deploy. Update when you:

- Migrate to a new domain (re-register OAuth callbacks at the new
  host first, then update this setting).
- Promote a staging environment to production (rare).

Window of impact: changing this value mid-deploy invalidates any
in-flight OAuth flow (the callback URL no longer matches) and breaks
the host-mismatch banner for a few seconds while caches drain.

Test vs live: n/a. One value per environment. Pin to the
environment's public hostname.

Shared-container note: the Contabo `aisl-staging` service answers for
both the production hostnames and `dev.aishippinglabs.com` with one
configured origin (the production default). Crawler surfaces
(`/sitemap.xml` origin, `/robots.txt` policy, the noindex header/meta,
canonical suppression) are derived per request host in
`website/search_indexing.py`: a dev-host request always gets dev
treatment regardless of this setting, so dev can never look indexable
even when the configured origin points at production. Do not pin the
dev URL here or in the Coolify compose — on the shared box it would
noindex production.

## SITE_BASE_URL_ALIASES

Purpose: Additional hostnames the platform recognises as "this
deploy" so they do not trigger the host-mismatch banner. Read by
`website/context_processors.py:128:_build_env_mismatch_payload`. Comma- or
whitespace-separated (newlines work too because the field is
multiline).

Use cases:
- A short link domain (`alab.community`) routed to the same backend.
- An apex + www variant (`aishippinglabs.com` and
  `www.aishippinglabs.com`) where only one is canonical.
- A region-specific CDN domain.

Without it: Empty list — only the host portion of `SITE_BASE_URL`
itself is treated as canonical. Any other host the request comes in
on shows the host-mismatch banner, asking the user to switch to the
canonical URL.

Where to find it: This is operator intent — list every alternate
hostname routed to this deploy. One per line works best:

```
www.aishippinglabs.com
alab.community
```

Prereqs: Each listed host must actually route to this backend (DNS +
load balancer config). Listing a host here does not make it work —
it only suppresses the banner.

Rotation: Update whenever you add or remove an alias domain. Stale
entries are harmless — they just suppress the banner for a host
that no longer routes here.

Test vs live: n/a. One list per environment. Production lists prod
aliases, staging lists staging aliases.

## EVENT_DISPLAY_TIMEZONE

Purpose: Default IANA timezone for public event times when the
browser cannot provide one. Read by
`events/services/display_time.py:get_event_display_timezone`. Used
when rendering server-side event lists (e.g. in emails, RSS feeds,
calendar invites) where there is no browser context.

Default: `Europe/Berlin`.

Without it: Falls back to `Europe/Berlin` (the constant
`DEFAULT_EVENT_DISPLAY_TIMEZONE`). Acceptable for European
audiences; misleading for events run primarily for a US audience.

Where to find it: This is operator intent — pick the IANA timezone
name (e.g. `Europe/Berlin`, `America/New_York`, `Asia/Tokyo`) that
matches the cohort's primary location. The official list is at:

```
https://en.wikipedia.org/wiki/List_of_tz_database_time_zones
```

Prereqs: Must be a valid IANA timezone string. The display helper
falls back to `Europe/Berlin` silently on invalid names — there is
no user-visible error.

Rotation: Update when your audience shifts (e.g. a new cohort runs in
a different region). No restart required; the new value takes effect
on the next request.

Test vs live: n/a. One value per environment.

## SYNC_QUEUED_THRESHOLD_MINUTES

Purpose: Maximum number of minutes a content sync may remain queued before
the Studio watchdog marks it failed because no worker picked it up.

Default: `10`.

Without it: The runtime helper uses 10 minutes. Blank overrides resume the
process-start setting or environment fallback. Non-integer, zero, and negative
values also fall back to 10 instead of breaking the sync dashboard.

Where to find it: Studio > Settings > Site. Use the process environment only
as the baseline needed before Studio settings are available.

Prereqs: A django-q worker and the existing content-sync queue must be running
for queued work to progress.

Rotation: Safe to change without a restart. The next watchdog pass uses the
new value. Choose a window longer than normal queue pickup latency.

Test vs live: Keep a shorter value in test environments only when their
workers have predictably low queue latency. Production defaults to 10 minutes.

## SYNC_RUNNING_THRESHOLD_MINUTES

Purpose: Maximum number of minutes a content sync may remain running before
the Studio watchdog marks it failed because its worker stopped reporting
completion.

Default: `30`.

Without it: The runtime helper uses 30 minutes. Blank overrides resume the
process-start setting or environment fallback. Non-integer, zero, and negative
values also fall back to 30 instead of breaking the sync dashboard.

Where to find it: Studio > Settings > Site. Use the process environment only
as the baseline needed before Studio settings are available.

Prereqs: Measure the longest healthy content sync before lowering this value;
a window that is too short can mark slow but healthy work as failed.

Rotation: Safe to change without a restart. The next watchdog pass uses the
new value.

Test vs live: Non-production environments may use a shorter window for failure
drills. Production defaults to 30 minutes.

## EXPECT_WORKER

Purpose: Controls whether Studio expects a django-q worker and shows missing
worker warnings. Only case-insensitive `false` disables the expectation.

Default: `true`.

Without it: Worker monitoring remains enabled. Empty strings, `true`, `1`, and
all values other than case-insensitive `false` also keep monitoring enabled.

Where to find it: Studio > Settings > Site. Set it to false only for one-off
environments that intentionally run without a worker. The process environment
remains the startup fallback.

Prereqs: None. Normal web deployments should run django-q and keep this on.

Rotation: Safe to change without a restart. Studio banners and worker-health
responses use the new value on their next configuration read.

Test vs live: Keep it true in production and normal development deployments.
Disable it only in disposable or one-off environments with no worker.

## PRIVACY_REQUEST_EMAIL

Purpose: Validated team mailbox that receives account-deletion requests
submitted by signed-in members from the Privacy & data card on `/account/`.
The platform sends one transactional message To this address and visibly Cc's
the member's current login email. The message identifies the member by login
email and Support ID and links to the existing Studio member detail.

Default: `team@aishippinglabs.com`.

Without a valid value: Runtime validation rejects malformed overrides and the
request page returns a truthful retryable error with a direct
`mailto:team@aishippinglabs.com` fallback. No request is marked received and no
account state changes. A corrected setting lets the member retry the same
durable request without creating duplicate accepted mail.

Where to find it: This is operator intent. Use the shared mailbox responsible
for privacy requests rather than an individual address.

Prereqs: Relay transactional delivery must be configured and enabled. The
sender must be registered in Relay; Relay owns provider verification.

Rotation: Safe to change at any time. New requests and failed-delivery retries
use the current validated value; an already accepted request is not resent.

Test vs live: Use a non-production team mailbox when exercising Relay in a
non-production environment. Local and automated tests use offline transports.

## PAYMENT_NOTIFICATION_EMAIL

Purpose: Operator email address that receives an internal
notification whenever a Stripe checkout completes — a new paid
signup, tier upgrade, or course purchase. Read by
`payments/services/webhook_handlers.py:210`. Best-effort: if the
email service is unavailable, the webhook still processes the
payment and updates the user's tier; the notification is dropped
silently.

Optional. Leave blank to disable internal notifications entirely —
there is no hard-coded default, so a blank setting means nobody is
notified.

Without it (blank): No internal notification fires on checkout
completion. The user still receives their own receipt from Stripe,
and their tier still updates on the platform side. Only the
operator loses real-time visibility into new paid signups.

Where to find it: This is operator intent — set it to whichever
inbox should receive these alerts. Typically a shared
ops/notifications mailbox (`ops@<your-domain>`,
`payments@<your-domain>`) so the alert is not tied to one human.

Prereqs:
- Relay outbound delivery must be configured — internal notifications use
  the same `RELAY_TRANSACTIONAL_FROM_EMAIL` sender as account email.
- The sender and any restricted test recipient must be approved in Relay.

Rotation: Safe to change at any time. The next checkout-complete
event uses the new value.

Test vs live: n/a. Use a per-environment value if you want
non-production checkout test events routed to a different inbox.

## STAFF_SIGNUP_NOTIFY_EMAIL

Purpose: Single staff mailbox used for two paid-signup email routes
(Basic and above):

- Hidden BCC on the actual member-facing paid welcome/invite email.
- Separate structured internal paid-signup heads-up email addressed To
  staff.

Read by `community/services/staff_notifications.py::notify_paid_signup`.
Distinct from `PAYMENT_NOTIFICATION_EMAIL` — the latter is the
short operator audit ping; this one drives the founder-led
high-touch onboarding loop.

The same mailbox receives the course unenroll note
(`course_unenroll_notification`, sent by
`community/services/staff_notifications.py::notify_course_unenroll`): one
short email whenever a learner unenrolls from a course, leaves a cohort, or
loses course access. Maven cohort removals send their own removal summary
instead. Blank skips the note.

Without it (blank): The co-founder welcome still goes to the new
user without any staff CC/BCC, and the structured staff heads-up
email is skipped. The Slack post still fires if
`STAFF_SIGNUP_NOTIFY_CHANNEL_ID` is set.

Invalid value: Studio rejects a malformed email address before saving any
setting in the Site group. Runtime delivery also validates values supplied by
the environment, imports, or legacy rows; an invalid value is omitted from the
BCC and structured heads-up so Relay can still deliver the member welcome. The
operator log names the setting key but never prints the rejected value.

Reply rule: Do not use this setting as Reply-To and do not visible-CC
staff on paid welcomes. Member replies go only to
`RELAY_WELCOME_REPLY_TO_EMAIL` so there is one monitored conversation
path.

Where to find it: This is operator intent — pick the mailbox the
founders read. A shared list address (`founders@<your-domain>`) so
the alert is not tied to one human.

Prereqs: Same as `PAYMENT_NOTIFICATION_EMAIL` — Relay configured per
`relay.md`.

Rotation: Safe to change at any time. The next paid checkout uses
the new value.

Test vs live: n/a. Use per-environment values if non-production
test checkouts should route somewhere else.

## CRM_EXPORT_MAX_LIMIT

Purpose: Hard ceiling on the page size for the CRM export endpoint
(`GET /api/crm/export`, issue #1079). The requested `limit` query
param is clamped to this value so a single call cannot pull an
unbounded per-user aggregate. Read by
`api/views/crm_export.py:_export_max_limit` via
`get_config("CRM_EXPORT_MAX_LIMIT", 200)`.

Default: `200`.

Without it (blank): Falls back to `200`. A blank, non-numeric, or
non-positive override is ignored and the default is used.

Where to find it: This is operator intent — pick the largest page
size you are comfortable serving in one call. Larger values make the
deeply-nested aggregate response heavier; raise it only if a trusted
analyst job needs bigger pages.

Prereqs: None beyond a staff-owned API token to call the endpoint.

Rotation: Safe to change at any time. The next export request uses
the new value (no redeploy).

Test vs live: n/a. Use per-environment values if a staging analyst
job needs a different ceiling.

## STAFF_API_RATE_LIMIT_PER_MINUTE

Purpose: Per-token rate limit for staff API token calls (issue #1854).
Every request authenticated by `accounts.auth.token_required` spends one
token from a per-token bucket that refills at this many requests per
minute and holds 10 seconds of burst (`120` gives a burst of 20). An
empty bucket returns `429` with `Retry-After` and
`{"code": "rate_limited"}` before token verification or the view runs,
so a retry never repeats work. Admission uses a SHA-256 digest of the
complete submitted credential; raw tokens are not retained in limiter
state. Inactive full buckets expire and process-local bucket storage is
bounded. Read by `accounts/services/staff_api_throttle.py`.

Default: `120`. `0` disables the rate limit.

Without it (blank): Falls back to `120`. A non-numeric or negative
override is ignored and the default is used.

Where to find it: Operator intent. The counters live in each gunicorn
worker process (no database round trip per call), so with
`GUNICORN_WORKERS=3` one token can reach up to about three times this
number across the task. A human using `asl` or one sequential agent stays
well below it. Studio and other session traffic is never limited.

Prereqs: None.

Rotation: Safe to change at any time; the next API call reads the new
value.

Test vs live: Off under the Django test runner unless a test configures
it.

## STAFF_API_MAX_CONCURRENT_PER_TOKEN

Purpose: Concurrency cap for staff API token calls (issue #1854). One
token may have at most this many requests in flight at once in each
gunicorn worker; extra concurrent calls get `429` with `Retry-After: 1`
and `{"code": "too_many_concurrent_requests"}`. With the default 4
threads per worker, a cap of 2 keeps at least two threads in every
worker free for `/ping`, members, and Studio, even when a script fans out
dozens of parallel calls (the 2026-09-30 outage was 56 parallel
`asl users get` calls).

Default: `2`. `0` disables the cap.

Without it (blank): Falls back to `2`. A non-numeric or negative
override is ignored and the default is used.

Where to find it: Operator intent. Keep it below `GUNICORN_THREADS`.
Sequential callers never hit it.

Prereqs: None.

Rotation: Safe to change at any time; the next API call reads the new
value.

Test vs live: Off under the Django test runner unless a test configures
it.

## ONBOARDING_REMINDER_ENABLED

Purpose: Master switch for the one-week onboarding reminder sweep (issue
#1133). When on, a daily job emails paid members who received their
onboarding-link welcome but have not completed onboarding after
`ONBOARDING_REMINDER_DELAY_DAYS`. When off, the sweep is a no-op (no
emails, no logs).

Default: `true` (on).

Without it: Defaults on; switchable without a redeploy.

Where to find it: Studio integration settings (Site group). Boolean toggle.

Prereqs: The daily reminder job must be scheduled; Relay outbound delivery
must be configured.

Rotation: Safe to flip at any time.

Test vs live: Configure independently in each deployment.

## ONBOARDING_REMINDER_DELAY_DAYS

Purpose: Days after the onboarding-link welcome email before the reminder
is due (issue #1133). A member whose earliest welcome is older than this and
who has not onboarded is reminded once.

Default: `7`.

Without it: A blank, non-numeric, or non-positive override falls back to 7.

Where to find it: Studio integration settings (Site group). Set a positive
integer.

Prereqs: `ONBOARDING_REMINDER_ENABLED` must be on for the delay to matter.

Rotation: Safe to change; the next sweep uses the new window.

Test vs live: Configure independently in each deployment.

## EVENT_REMINDERS_INCLUDE_COHORT

Purpose: When on, the automatic 24-hour and 20-minute event reminders also
go to the members of every dated cohort whose `event_series` is the event's
series, not only to the registrants. Cohort members' links point at their
course session unit (`?cohort=<key>`). Works for hidden-series and
unpublished events. A registrant who is also in the cohort gets one email.
The course session unit's "You'll get an email reminder" sentence follows
the same rule, so a cohort member who is not registered only sees it while
this is on.

Default: `true` (on).

Without it: Defaults on; switchable without a redeploy.

Where to find it: Studio integration settings (Site group). Boolean toggle.

Rotation: Safe to change; the next reminder tick uses the new value.

Test vs live: Configure independently in each deployment.

## RECAP_AUTO_NOTIFY

Purpose: When on, the recap-ready email and bell go out automatically once,
when an event's recap becomes ready (saved in Studio, through the API, or by
the recap draft), to registrants, linked cohort members and linked book-club
readers. A later edit of the recap never resends. The manual
`notify_recap_ready` command, `asl events notify-recap` and the Studio
button keep working as a fallback.

Default: `true` (on).

Without it: Defaults on; switchable without a redeploy.

Where to find it: Studio integration settings (Site group). Boolean toggle.

Rotation: Safe to change; applies to the next recap that becomes ready.

Test vs live: Configure independently in each deployment.

## SPRINT_BADGE_WINDOW_DAYS

Purpose: Window in days around a sprint start / end that flips the
date-derived sprint badge to "Starting soon" (within this many days before
start) and "Ending soon" (within this many days of end). A larger window
surfaces the soon-states earlier.

Default: `7`.

Without it: A blank, non-numeric, or non-positive override falls back to 7.

Where to find it: Studio integration settings (Site group). Set a positive
integer.

Prereqs: None.

Rotation: Safe to change; badge computation is per-request.

Test vs live: Configure independently in each deployment.

## SPRINT_END_AUTO_DISTRIBUTE_FEEDBACK_ENABLED

Purpose: When on, the daily sprint-end recap job distributes attached
sprint feedback requests before sending member recaps, so the recap can link
to each member feedback form.

Default: `false` (off).

Without it: Defaults off for staff-controlled distribution.

Where to find it: Studio integration settings (Site group). Boolean toggle.

Prereqs: Sprint feedback requests must be attached to the sprint; the
sprint-end recap job must be scheduled.

Rotation: Safe to flip at any time.

Test vs live: Configure independently in each deployment.

## SOCIAL_YOUTUBE_URL

Purpose: Public YouTube channel URL rendered as a YouTube icon in the
footer social row (issue #1356). Read by
`website.context_processors.site_context` via
`get_config("SOCIAL_YOUTUBE_URL", "")` and exposed to templates as
`footer_social.youtube`.

Default: empty (no default handle).

Without it (blank): The YouTube icon does not render in the footer; the
rest of the social row (Join Slack and any other configured icons) is
unaffected.

Where to find it: Your community's public YouTube channel URL.

Prereqs: None.

Rotation: Safe to change at any time; the next page render uses the new
value (no redeploy).

Test vs live: Set per-environment values if staging should point at a
different channel.

## SOCIAL_LINKEDIN_URL

Purpose: Public LinkedIn page URL rendered as a LinkedIn icon in the
footer social row (issue #1356). Read by
`website.context_processors.site_context` via
`get_config("SOCIAL_LINKEDIN_URL", "")` and exposed to templates as
`footer_social.linkedin`.

Default: empty (no default handle).

Without it (blank): The LinkedIn icon does not render in the footer.

Where to find it: Your community's public LinkedIn page URL.

Prereqs: None.

Rotation: Safe to change at any time (no redeploy).

Test vs live: Set per-environment values if needed.

## SOCIAL_GITHUB_URL

Purpose: Public GitHub organisation URL rendered as a GitHub icon in the
footer social row (issue #1356). Read by
`website.context_processors.site_context` via
`get_config("SOCIAL_GITHUB_URL", "")` and exposed to templates as
`footer_social.github`.

Default: empty (no default handle).

Without it (blank): The GitHub icon does not render in the footer.

Where to find it: Your community's public GitHub organisation URL.

Prereqs: None.

Rotation: Safe to change at any time (no redeploy).

Test vs live: Set per-environment values if needed.

## SOCIAL_X_URL

Purpose: Public X (formerly Twitter) profile URL rendered as an X icon
in the footer social row (issue #1356). Read by
`website.context_processors.site_context` via
`get_config("SOCIAL_X_URL", "")` and exposed to templates as
`footer_social.x`.

Default: empty (no default handle).

Without it (blank): The X icon does not render in the footer.

Where to find it: Your community's public X profile URL.

Prereqs: None.

Rotation: Safe to change at any time (no redeploy).

Test vs live: Set per-environment values if needed.

## INDEXNOW_KEY

Purpose: Public IndexNow verification key served at `/<key>.txt` with the key
itself as the plain-text body so search engines can verify URL submissions from
post-deploy IndexNow pings. Read by `website.indexnow` via
`get_config("INDEXNOW_KEY", "")`.

Default: empty (endpoint returns 404 when unset).

Without it (blank): `/<key>.txt` returns 404 and IndexNow verification is
inactive.

Where to find it: Generate a unique 32-character hexadecimal key (valid format:
8 to 128 ASCII letters, digits, or dashes) and store the same value in
Studio > Settings > Site (`INDEXNOW_KEY`) and the GitHub Actions secret
`INDEXNOW_KEY`.

Prereqs: None.

Rotation: Safe to change at any time (no redeploy); update the GitHub Actions
secret `INDEXNOW_KEY` to match.

Test vs live: Production only; requests on `dev.aishippinglabs.com` always
return 404.

## `COURSEWORK_DEADLINE_START_AT`

Set this in Studio → Settings → Site to the earliest nominal deadline to manage automatically, as an ISO 8601 timestamp with an explicit timezone. Leave it blank to disable scheduling. Dated coursework due before this timestamp stays on its existing manual workflow. The deadline worker closes eligible homework, project submissions and peer review after a 12-hour buffer. It queues the related notices through Relay and generates certificate PDFs from the course's assigned template. If delayed assignment catches up after the published review deadline, reviewers get a fresh window of the configured course length.

Set each eligible course's published Banner Generator PDF template in the course's AISL extension under Django admin. The existing `ai-buildcamp-certificate` and `ai-hero-certificate` templates are assigned to Buildcamp and AI Hero during migration or their first import from the official course source. An eligible course with no assigned template generates an actionable worker error when it has certificates to issue.

The normal staff actions share the same notifications as automatic closure. Marking homework scored queues results for its submitters. Moving a dated live project to peer review forms assignments and queues the reviewer email. Completing peer review queues results independently of certificate generation, and certificate notices go out after PDFs are ready. Retry controls remain available for recovery.

The reminder worker checks published deadlines every five minutes. It emails enrolled learners who are missing homework or a project one day before the published deadline. Assigned reviewers who still have work receive a midpoint reminder and a final reminder one day before the published review deadline. Each reminder checks the latest deadline, enrollment, and submission or review state before sending. Relay applies the `deadline-reminders` category preference and suppression, alongside the member's Maven course email preference for Maven courses.

## `CHALLENGES_CONFIG_JSON`

Optional JSON object in Studio > Settings > Site keyed by challenge slug (for example `product-shipping`) to override dates, copy slots, `status` (`draft` or `published`), or define additional challenge instances without a redeploy. Leave it blank to use the bundled defaults in `content/challenge_defaults.py` (`draft` preview only, `noindex`). Invalid JSON or non-object overrides log an error and fall back to the bundled defaults so a malformed edit cannot break live routes or publish an unreviewed draft.

## SITE_DESCRIPTION

Purpose: Default meta description, OpenGraph/Twitter description, and homepage `Organization` JSON-LD description. Read by `website.context_processors.site_context` and `content.templatetags.seo_tags` via `get_config("SITE_DESCRIPTION", settings.SITE_DESCRIPTION)`.

Without it (blank): Falls back to the `SITE_DESCRIPTION` default in `website/settings.py`.

Where to find it: Operator-authored site positioning summary (target 150-160 characters for search snippets).

Prereqs: None.

Rotation: Safe to edit at any time in Studio > Settings > Site (no redeploy).

Test vs live: Set per-environment values if needed, or leave blank to use the default.
