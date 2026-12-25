# Deep codebase audit (2026-12-25)

Audit only: no code was changed, nothing was sent, production was not touched.
Tree audited: `main` at `e52536cb7`. Modeled on the DTC audit of 2026-12-24
(`dtc-website/_docs/audits/2026-12-24-fable-deep-audit.md`).

Scope, as requested:

1. Correctness: broken flows, dead code paths, silent failures.
2. Data integrity: attribution, enrollment and signup records.
3. Performance: slow queries, N+1, heavy pages, growth with cohort size.
4. Security: auth and sessions, permission scoping, exposed endpoints, secrets.
5. Consistency: duplicated logic versus DTC and `community-base`, drift between similar flows.

## Summary

73 findings after merging duplicates between areas.

| Area | Critical | High | Medium | Low | Total |
|---|---|---|---|---|---|
| 1. Correctness | 1 | 4 | 5 | 5 | 15 |
| 2. Data integrity | 0 | 3 | 5 | 7 | 15 |
| 3. Performance | 0 | 3 | 6 | 6 | 15 |
| 4. Security | 0 | 3 | 7 | 5 | 15 |
| 5. Consistency | 0 | 1 | 7 | 5 | 13 |
| Total | 1 | 14 | 30 | 28 | 73 |

### Top 5 findings

| # | ID | Finding | Evidence |
|---|---|---|---|
| 1 | C1 | `ADMINS` is defined nowhere, so all five `mail_admins` alerts send nothing: Stripe dispute and refund review, failed cancellation webhook, both reconciliation alerts, failed imports. Two of them also record the alert as sent. Tests patch `mail_admins`, so CI is green. | `payments/services/webhook_dispatch.py:316`, `:382`; `payments/tasks/subscription_reconciliation.py:121`, `:147`; `accounts/tasks/imports.py:172` |
| 2 | S1, S2, S4 | Two stored XSS sinks reach staff sessions (project submission markdown shown in Studio review, notification bell `innerHTML`), CSP is report-only, and the device-login approval endpoint is `csrf_exempt` and mints a non-expiring full-power staff token. Chained, any signed-up account can obtain a permanent staff API token. S1 and S2 are open since the 2026-09-07 audit. | `content/models/project.py:133-138`; `templates/studio/projects/review.html:75`; `templates/includes/header.html:594-603`; `cb/device_login/views.py:362-364` |
| 3 | C5, C6 | Transactional mail that dies is reported by nothing. The durable runner swallows every handler exception and logs one line with no traceback or id; django-q shows success; no schedule reads dead intents or deliveries; `check_email_pipeline` watches function paths that are no longer django-q tasks, and nothing runs it. | `cb/jobs/runner.py:297-309`; `email_app/services/pipeline_stall.py:20-49`; `jobs/schedule_reconciliation.py:35-275` |
| 4 | C2, C3 | The R1 release gate has been closed since 2026-07-18, so nine schedules are deleted at every boot. Two features shipped after the gate never run (booking-call capture, stuck recording-upload reclaim), retention purges are off, and partner webhooks get exactly one delivery attempt. | `website/release_phase.py:10-11`; `jobs/schedule_reconciliation.py:72-263`; `triggers/tasks.py:195-198` |
| 5 | D1 | Six signup and import paths look up `User.email` only and ignore `EmailAlias`. A merged or aliased address creates a new duplicate account, and every alias-aware resolver (Stripe, Maven, SES) then prefers the duplicate over the canonical account. | `accounts/views/auth.py:404`; `email_app/views/newsletter.py:152`; `events/views/api.py:355`; `content/services/download_requests.py:67`; `accounts/services/email_resolution.py:54-58` |

Next in line: S3 (any staff user can become a superuser through
`plan_view_as_member`), D2 and D3 (OAuth and staff-created signups are
misattributed), P1 and P2 (Relay calls on web threads during registration and
recap fan-out), C4 (`max_retries` and `retry_backoff` are ignored by django-q2).

## How to read this

- Everything is static reading. Nothing was run against production, no test
  suite was run, no database was queried. Frequencies, traffic and timings are
  estimates unless a code comment or config value is cited.
- Evidence tags:
  - `[V]` the cited lines were traced end to end in the first pass, and for
    the top findings re-read again for this report;
  - `[S]` strong lead, read once, or dependent on behaviour outside this repo
    (Relay, live configuration). Confirm before acting.
- `cb/` means the installed `community-base` package (`v0.5.66`,
  `pyproject.toml:10`), path `community_base/` inside the package. Fixes there
  fall under the two-consumer rule in `AGENTS.md`. The local checkout
  `~/git/community-base` is at `v0.5.35-22` and was not cited.
- `dq/` means the installed `django_q` package (django-q2 1.9.0).
- Line numbers are for `e52536cb7`.
- IDs: `C` correctness, `D` data integrity, `P` performance, `S` security,
  `X` consistency. Findings that two passes reported independently are listed
  once and cross-referenced.
- "Still open since" refers to `2026-08-30-adversarial-code-audit.md` and
  `2026-09-07-website-code-audit-findings.md` in this folder.

Capacity context used in sections 1 and 3: gunicorn `gthread`, 2 workers x 4
threads = 8 request slots in the Coolify topology
(`deploy/coolify/topology.py:105-106`); the code default is 3 x 4
(`scripts/gunicorn_runtime.py:44-45`), and that file's docstring still
describes the old 0.25 vCPU task. Anonymous GETs are capped at half the
threads per worker (`website/middleware.py:191-236`). There is no per-request
wall-clock limit, only a 10 s SQL statement timeout
(`scripts/gunicorn_runtime.py:156-175`). The queue is django-q on the ORM
broker with 2 workers (`deploy/coolify/topology.py:45`), task timeout 300 s,
redelivery after 360 s, 3 attempts (`website/settings.py:922-925`). The live
container values were not verified.

---

## 1. Correctness

### C1. `ADMINS` is never defined: every `mail_admins` alert is a no-op (critical) `[V]`

- `git grep -w ADMINS` and `MANAGERS` over all tracked Python, YAML, shell and
  env files returns nothing. Django returns before sending when the setting is
  empty (`django/core/mail/__init__.py:161-163`).
- Call sites:
  - `payments/services/webhook_dispatch.py:316`: terminal failure of
    `customer.subscription.updated` / `deleted`.
  - `payments/services/webhook_dispatch.py:382`: refund and dispute "requires
    review". `_docs/integrations/stripe.md:487` names this as the operator
    signal.
  - `payments/tasks/subscription_reconciliation.py:121`: new actionable
    reconciliation findings.
  - `payments/tasks/subscription_reconciliation.py:147`: three failed
    reconciliations; `:155-157` then stamps `[alerted]`.
  - `accounts/tasks/imports.py:172`: scheduled import failed three times;
    `:181-184` then stores `failure_alert_sent = True`.
- Why it was not noticed: tests patch the function
  (`payments/tests/test_refund_dispute_review.py:112`,
  `payments/tests/test_reconciliation_tasks.py:59`).
- Scenario: a dispute is opened, or a cancellation webhook fails permanently
  (the member keeps paid access after cancelling, or loses it wrongly). The
  handler returns 200 so Stripe stops retrying and nobody is told.

### C2. R1 release gate still closed: nine schedules deleted at every boot (high) `[V]`

- `website/release_phase.py:10-11`: `R2_BACKGROUND_WORK_ENABLED = False`, last
  changed in `81da7a046` on 2026-07-18.
- `jobs/schedule_reconciliation.py:282` drops every `r2_only` definition, and
  `jobs/management/commands/suppress_r1_incompatible_schedules.py:16-18`
  deletes the rows at boot (`scripts/entrypoint_routines.py:46-51`).
- The nine: `cleanup-calendly-webhook-logs` (`:72`), `retry-calendly-webhooks`
  (`:79`), `resume-webhook-deliveries` (`:93`), `redact-maven-enrollment-pii`
  (`:100`), `retry-maven-enrollment-steps` (`:108`),
  `retry-stuck-recording-uploads` (`:115`), `purge-plan-sprints-raw-text`
  (`:137`), `onboarding-staff-notification-recovery` (`:250`),
  `booking-call-capture` (`:263`).
- Two were added after the gate and inherited it:
  - `booking-call-capture` (`9689fc576`, issue #1951).
    `crm/services/call_capture.py:164` has one non-test caller,
    `crm/tasks/call_capture.py:17`, reachable only through this schedule. The
    feature never runs.
  - `retry-stuck-recording-uploads` (`df02fc137`), the remediation for
    2026-08-30 finding H-06. `events/services/recording_upload.py:97` is only
    reachable through it, so H-06 is in effect still open.
- Retention is not enforced: the Maven PII redaction and the 365-day
  `plan-sprints` raw-text purge (`crm/tasks/purge_plan_sprints_raw_text.py:22`)
  never run.

### C3. Partner webhooks get one delivery attempt (high) `[V]`

- `triggers/dispatch.py:149-171`: with the gate closed, each subscription gets
  one `async_task("triggers.tasks.deliver_webhook", ...)`.
- `triggers/tasks.py:195-198`: on failure the task records the attempt, logs a
  warning and returns, so django-q records success. `:142-146` leaves the job
  `pending` with a future `next_attempt_at`.
- The only waker is `resume_due_webhook_deliveries` (`triggers/tasks.py:205`),
  scheduled only as `resume-webhook-deliveries`, which C2 deletes.
- `triggers/dispatch.py:135-142`: a repeated emit for the same user and event
  does not re-dispatch.
- Scenario: the partner endpoint returns 502 once. The job stays at attempt 1
  of 4 forever; for the credits partner the member never gets the grant.

### C4. `max_retries` and `retry_backoff` are ignored by django-q2 (high) `[V]`

- `jobs/tasks/helpers.py:71-79` writes `q_options['max_attempts']` and
  `q_options['retry']`. `dq/tasks.py:24-37` reads only twelve option keys from
  `q_options`; of the three the helper sets, only `timeout` is among them.
- The redelivery lock is always the global `retry` of 360 s
  (`dq/brokers/orm.py:27-28`, `website/settings.py:924`), and attempts are
  capped only by the global 3 (`dq/monitor.py:151-156`).
- `jobs/tests/test_helpers.py:39`, `:57`, `:67` assert only that the keys are
  placed in `q_options`.
- Consequences:
  - Recording upload (`events/services/recording_upload.py:54-56`,
    `timeout=900`, `retry_backoff=960`): any upload longer than 6 minutes is
    dequeued again and run concurrently by the second worker, with no lease
    check on entry (`jobs/tasks/recording_upload.py:83-84`). Both production
    queue workers can be held by one file while mail and reminders wait.
  - Recap draft (`events/services/recap_draft.py:229-231`, `timeout=600`): a
    slow draft runs twice.
  - Transcript (`jobs/tasks/recording_transcript.py:114`): the "mark
    unavailable" step is on attempt 4, which django-q never reaches.
  - `max_retries=0` callers (`events/services/dataops_queue.py:101`,
    `events/services/workshop_announcement.py:87`, `triggers/dispatch.py:202`)
    run three times; a DataOps outage sends three Slack and three mail alerts.

### C5. Durable-job failures are invisible and carry no diagnostics (high) `[V]`

Reported independently by the correctness and consistency passes. Same defect
as DTC finding 1, and worse here because no push monitor exists at all.

- `website/settings.py:1043-1044`: `JOBS_BACKEND: 'django_q'`,
  `MAIL_BACKEND: 'relay'`. All package mail (`email_app/package_mail.py:52-58`),
  content sync and coursework jobs run as `community_base.jobs.runner.run_intent`.
- `cb/jobs/runner.py:297-309`: `except Exception:` then `fail_job(...,
  error_code="handler_error")` and `logger.warning("durable_job_handler_failed",
  extra={...})`. No `exc_info`; the exception text is not stored. The
  production formatter does not render `extra` (`website/settings.py:877-884`),
  so the log line is the bare message.
- `cb/mail/backends/relay.py:75-80`: an ambiguous send is dead on the first
  attempt; a retryable one gives up after 12 (`cb/mail/service.py:20`).
- Nothing in the repo alerts on `JobIntent` or `EmailDelivery` state. The only
  consumers are pull surfaces: `api/views/worker_intents.py:30-31`,
  `api/views/mail_deliveries.py:89-98` and the Studio page at
  `studio/urls.py:1887`. `jobs/dead_intent_summary.py:52-53` states
  `"retry_policy": "no_automatic_retry"`.
- Scenario: Relay is unreachable for a few minutes, or one template's context
  resolver raises. Verification links, password resets and registration
  confirmations go dead. django-q shows every task as successful. Dedup keys
  such as `{template}:{user.pk}` (`accounts/tasks/remind_unverified_users.py:22`)
  mean the mail is never queued again.

### C6. `check_email_pipeline` cannot fire (medium) `[V]`

- `email_app/services/pipeline_stall.py:20-27` matches django-q `Failure.func`
  against names such as `send_verification_email` and
  `accounts.services.free_welcome` (`:45-49`).
- Those functions run inline in views and signals
  (`accounts/views/auth.py:194`, `:438`, `:535`; `accounts/signals.py:79`;
  `payments/services/webhook_handlers.py:932`, `:1622`) and only insert a
  durable delivery. The send is `run_intent`, which never produces a `Failure`
  row (C5).
- `git grep check_email_pipeline` finds the command and its test only.

### C7. A failed content sync is a successful job (medium) `[V]`

- `cb/content_sync/jobs.py:4-16` ignores the log returned by
  `sync_content_source`. The outer `except Exception` in
  `cb/content_sync/orchestration.py` sets `SyncStatus.FAILED` and returns, so
  the intent succeeds and is not retried.
- No recurring content-sync schedule exists
  (`jobs/schedule_reconciliation.py:35-275`), and nothing alerts on
  `last_sync_status`.
- Scenario: GitHub returns 5xx or S3 is briefly unavailable when an author
  pushes a workshop. Content stays stale until the next push or until someone
  opens `/studio/sync/`.

### C8. 24h Slack event announcement is lost on any Slack error (medium) `[V]`

Still open since 2026-09-07 (IAM-10).

- `notifications/services/event_reminders.py:132-143`: the guard row is
  created first, then `post_slack_announcement('event', event)` is called and
  its return value discarded.
- `notifications/services/slack_announcements.py:463-519`: every failure path
  logs and returns `False`; none raises.

### C9. `RelayEmailBackend` drops attachments and flattens Cc (medium) `[V]`

Reported by both the correctness and consistency passes.

- `email_app/backends/relay.py:100-120` builds the payload from subject,
  bodies, sender and `reply_to`. The file has no reference to attachments, cc
  or bcc. `:93-97` sends one separate message per recipient.
- `booking/services/calendar.py:264-268` attaches `booking.ics`; the body
  (`:236`) says the invitation is attached. It never arrives, and the function
  returns `True`.
- Cc users become private copies: `crm/services/call_capture.py:409-415`,
  `plans/views/sprints.py:611-618`.

### C10. Post-event follow-up cannot send a second wave (medium) `[S]`

- `events/tasks/send_post_event_followup.py:82-83`: one constant key
  `event-followup-{event.pk}-combined` as both `list_key` and
  `idempotency_key`.
- `events/services/post_event_attendees.py:26-39` excludes people already
  delivered, so a later run submits a different member list under the same
  key; `:104-105` of the task then raises "Incomplete Relay receipt".
- Readiness can flip again (`events/services/post_event_transitions.py:51-55`).
- Depends on Relay's replay semantics, which are not in this repo.

### Lower-severity correctness findings

| ID | Finding | Evidence |
|---|---|---|
| C11 | The Relay sender-fallback flag is written to the per-process LocMem cache and read by `check_relay_health` in a fresh process, so the warning is always empty. `[V]` | `email_app/relay_transactional.py:127-134`; `website/settings.py:857-864`; `email_app/health.py:141` |
| C12 | `scheduled_community_removal` is a guaranteed no-op: it is enqueued immediately while the user still holds the paid tier, then returns on the tier check. The docstring claims it runs at period end. `[V]` | `payments/services/webhook_handlers.py:1740-1745`; `community/tasks/removal.py:50-56` |
| C13 | Webhook and Studio syncs bypass the site wrapper `run_sync`, so the manifest-reconciliation force and fail-closed boundary status apply only to the management command. `[V]` | `integrations/services/content_sync.py:73-227`; `integrations/services/content_sync_queue.py:97-102`; `cb/content_sync/jobs.py:4-16` |
| C14 | A quarantined checkout (money taken, no access granted) writes a mismatch row and raises no alert; the legacy course branch with an unknown user writes no row at all. `[S]` | `payments/services/webhook_handlers.py:1276-1302`, `:1494-1511` |
| C15 | 13 management commands have no in-repo caller. Two are monitors, which reads as coverage that does not exist: `check_email_pipeline`, `check_dataops_completion`. `send_onboarding_reminders` looks superseded by the schedule. `[V]` | `email_app/management/commands/check_email_pipeline.py`; `events/management/commands/check_dataops_completion.py`; `jobs/schedule_reconciliation.py:243-248` |

### Checked and fine

- Every schedule target exists and is validated before any write
  (`jobs/schedule_reconciliation.py:292-299`); reconciliation is atomic and
  re-runs every 15 minutes. 2026-08-30 M-27 is fixed.
- Stripe webhook: signature before any write, per-event row lock, terminal
  re-check, 500 on transient outcomes so Stripe retries
  (`payments/views/webhooks.py:51-59`, `payments/services/webhook_dispatch.py:390-394`, `:540-549`).
- Workshop release announcement is row-locked, attempt-capped and alerts
  (`events/services/workshop_announcement.py:136-168`, `:210-259`).
- Reminder windows survive one missed tick; reminder mail is keyed per
  `(event, user, interval)` (`notifications/services/notification_service.py:864-870`).
- Content sync does not advance `last_synced_commit` on a partial run.

---

## 2. Data integrity

### D1. Signup and import paths ignore `EmailAlias` (high) `[V]`

- Invariant: an alias must not equal any `User.email`
  (`accounts/models/email_alias.py:14`). After a merge the secondary's address
  is scrubbed and survives only as an alias
  (`accounts/services/account_merge.py:1033-1037`, `:1093`).
- Lookups that check `User.email` only, then create:
  - `accounts/views/auth.py:404`, create at `:416`
  - `email_app/views/newsletter.py:152`, create at `:164`
  - `events/views/api.py:355`, create at `:439`
  - `content/services/download_requests.py:67`, create at `:70`
  - `content/services/challenge_registrations.py:88`, create at `:91`
  - `accounts/services/import_users.py:233`, create at `:235`
- `accounts/services/email_resolution.py:54-58` returns an active primary
  before it looks at aliases.
- No database constraint, `pre_save` guard or check in
  `create_user_conflict_safe` (`accounts/services/user_creation.py:15-31`)
  prevents it.
- Scenario: `old@x.com` is merged into `new@x.com`. The person later registers
  for an event with `old@x.com`. A new unverified user is created, the
  invariant is broken, and Stripe, Maven, SES feedback and the tier-override
  API now route `old@x.com` to the duplicate. A later payment lands on it.

### D2. The OAuth callback `Referer` overrides the real referrer (high) `[V]`

`[V]` for the code path. The header value rests on Google and GitHub sending
their origin, which was not observed at runtime.

- `analytics/signup_context.py:182-187`: the request `HTTP_REFERER` is a
  referrer candidate on whichever request creates the user. For social signup
  that is `/accounts/<provider>/login/callback/`.
- `analytics/signup_context.py:243-250`: the request-level value beats the
  stash captured at OAuth start (`:212-222`).
- `:317-325`: the signup referrer always becomes last touch, and first touch
  whenever there is no first-touch cookie, which is the default because
  cookies are consent-gated (`analytics/middleware.py:247`).
- `analytics/referrer_source.py:80`, `:95`, `:116` bucket `accounts.google.com`
  as `google` and `github.com` as `github`.
- `analytics/middleware.py:60` defines `REFERRER_SKIP_PATH_PREFIXES` and never
  uses it; `_capture_referrer` (`:367-412`) has no path filter.
- Scenario: a visitor arrives from `chatgpt.com` and signs up with Google.
  First and last touch become `google`; the stashed `chatgpt.com` is
  discarded. The Studio referrer table and the monthly AI-referral read
  overcount organic search and GitHub and undercount AI assistants for every
  OAuth signup.

### D3. Users created inside a staff request inherit the staff member's attribution (high) `[V]`

- `analytics/middleware.py:231` stores every request, Studio POSTs included.
- `analytics/signals.py:160-187` reads first-touch and last-touch cookies and
  the anonymous id from that request, with no check that the new user is the
  requester. `:255-260` reassigns the staff member's anonymous `CampaignVisit`
  rows to the first created user.
- Creation paths in a staff browser: `studio/services/contacts_import.py:467`,
  `events/services/guest_invitation.py:174`, `studio/views/users.py:886-897`,
  `accounts/services/import_users.py:235`.
- Scenario: a staff member who once clicked their own UTM test link imports
  300 contacts. All 300 get that campaign as first touch and the same
  anonymous id. API-token imports are clean because they carry no cookies.

### D4. The unverified-account purge is blocked for every account that was sent mail (medium) `[V]`

- `accounts/tasks/purge_unverified_users.py:31-56`: any reverse relation not
  in the ignore set blocks deletion. `:59-62`: the eager-bounce pass adds only
  `email_logs` and `ses_events`.
- The verification mail goes through the package
  (`accounts/views/auth.py:215`), which creates an `EmailDelivery` with
  `related_name="community_base_email_deliveries"` (`cb/mail/models.py:30-35`)
  and then an `EmailLog` (`email_app/hooks.py:1240-1248`).
- The author knew: `accounts/services/verify_deadline_purge.py:54` adds
  `community_base_email_deliveries` to the campaign purge only.
- Tests build users directly and never create a delivery row
  (`accounts/tests/test_purge_unverified_users.py:141-161`).
- Scenario: a typo signup is never deleted although the mail states a deletion
  window. User and signup counts keep the dead rows. Only the task's
  `blocker_counts` log line shows it; reading that line in production would
  confirm the size.

### D5. Event, challenge and download signups lose their source (medium) `[V]`

- `static/js/events/event_detail.js:171-177` posts email and timezone only.
  `challenge_landing.html` and `download_detail.html` do not send attribution
  either.
- `analytics/signup_context.py:182-197`: without a body referrer the only
  candidate is the same-origin POST `Referer`, which is dropped.
- `analytics/signals.py:139-150`: `_resolve_signup_path` knows only
  `/api/register` and `/api/subscribe`; the others become `unknown`.
- `events/views/api.py:140-145`, `events/services/guest_invitation.py:174-178`:
  `signup_source="signup"`, labelled "Email + password signup"
  (`accounts/models/user.py:61`) and lifecycle "Full account"
  (`accounts/lifecycle.py:28-32`), for accounts created by typing an email.

### D6. Account merge drops or re-dates `UserAttribution` (medium) `[V]`

- `accounts/services/account_merge.py:146-165`: if the canonical user has a
  row, the secondary's is deleted even when the canonical one is blank. If the
  canonical has none, the row is recreated and `created_at` (`auto_now_add`,
  `analytics/models/user_attribution.py:105`) becomes now.
- Dashboards window on `created_at`
  (`analytics/services/signup_analytics.py:193`, `:451-453`), so the person
  shows up as a new signup today.

### D7. Unsubscribe from a merged-away account is lost (medium) `[V]`

- `email_app/views/newsletter.py:250-255`, `:284`, `:300`: the token names the
  secondary user, which is updated and shown a success page.
- `accounts/services/account_merge.py:883-885` ORs `unsubscribed` once, at
  merge time. Nothing redirects the old id to the canonical account, which
  stays subscribed.

### D8. Merge deletes the secondary's sprint `Plan` on collision (medium) `[V]`

- `plans/models.py:795-797`: one plan per member per sprint.
- `accounts/services/account_merge.py:640-642`: on a unique-key collision the
  secondary row is deleted. `Plan` is not in `_SPECIAL_STRATEGIES`
  (`:521-535`), so there is no completeness comparison. Weeks, checkpoints and
  next steps cascade (`plans/models.py:1225`, `:1262`, `:1347`).
- Scenario: the real plan was imported onto a second account; the login
  account holds an empty shell. Merging keeps the shell. The dry run shows
  only `plans.Plan dropped: 1`.

### Lower-severity data findings

| ID | Finding | Evidence |
|---|---|---|
| D9 | A purchase over an existing `granted` `CourseAccess` row stays `granted`; a later revoke or Maven removal deletes paid access. `[V]` | `payments/services/webhook_handlers.py:1541-1548`; `content/services/course_access.py:86-91`; `integrations/services/maven_course_state.py:49-52` |
| D10 | A staff grant on a Maven-owned row is a no-op, so a later Maven removal still revokes it; provenance is inferred from a nullable `granted_by`. `[S]` | `content/services/course_access.py:44-56`; `content/models/course.py:156-160` |
| D11 | UTM dashboard windows signups by touch time and conversions by payment time, so the ratio can exceed 100%; MRR is list price and never decreases on refund or cancel. `[V]` | `analytics/aggregations.py:161-169`, `:202`, `:385`; `payments/services/conversion_attribution.py:55-62` |
| D12 | Pre-signup visits are joined by `anonymous_id`, so one browser's visits count for every account created from it. `[V]` | `analytics/services/signup_analytics.py:485-515`, `:664-689` |
| D13 | The Stripe signup flag is a thread-local that leaks if `create_user` raises; `admin_created` is a declared path that is never assigned. `[V]` | `payments/services/webhook_handlers.py:253-258`; `analytics/signals.py:139-150`, `:167-171` |
| D14 | Merge skips hidden user FKs (`related_name='+'`), for example `WeekNote.author`. `[V]` | `accounts/services/account_merge.py:695-702`; `plans/models.py:1374` |
| D15 | Bulk enroll and tier reconcile match emails with `email__in` (case-sensitive, alias-blind); `User.email` has no case-insensitive unique constraint. `[S]` | `api/views/enrollments.py:181-186`; `studio/views/sprints_enroll.py:68-72`; `accounts/models/user.py:105`, `:407` |

### Checked and fine

- User creation and registration inserts on the public paths are
  conflict-safe; prior M-04, M-05 and IAM-05 are fixed. OPS-09 is partly
  fixed: `events/views/api.py:140` still uses bare `create_user`.
- `UserAttribution` is one row per user; first-touch cookies are sticky;
  UTMs survive the OAuth redirect through the session stash.
- `Enrollment`, `CourseAccess`, `CohortEnrollment`, `SprintEnrollment` and
  `Plan` have database uniqueness that matches the code's assumptions.
- Stripe checkout fulfillment is idempotent (row lock, unique
  `stripe_session_id`); no double-apply path was found.
- SES feedback identity refuses conflicts instead of guessing
  (`email_app/services/ses_identity.py`).
- Maven tags `maven`, `ai-buildcamp`, `ai-buildcamp-<n>` are applied and
  retracted consistently.

---

## 3. Performance

No hot-path N+1 was found on the main public pages; the anonymous page cache
and the per-request context processors hold up. The costs are synchronous
remote calls on web threads, and per-member fan-out inside requests.

### P1. Event registration makes two synchronous Relay calls on the web thread (high) `[V]`

- `events/views/api.py:568`: `_send_registration_emails(...)` is called inline
  before the 201; the anonymous path does the same (`:417`, `:451`).
- `events/services/registration_email.py:44`: `relay_template_subject(...)` is
  a POST to the template preview endpoint
  (`email_app/services/relay_templates.py:79-82`), 15 s timeout
  (`email_app/relay_transactional.py:27`). `:149`: `send_relay_transactional`
  is a second POST (`email_app/relay_transactional.py:148-153`), and a third on
  sender fallback (`:101-108`).
- Scenario: an announcement goes out and members register while Relay is busy
  delivering that campaign. Eight concurrent registrations with a slow Relay
  hold every slot; registration is a POST, so the anonymous load shed does not
  apply.
- See X1 for the reliability side of the same path.

### P2. Recap and workshop notify run the whole audience fan-out inside a request (high) `[V]`

- Callers: `api/views/events.py:1947`, `:2072`, `:2239`;
  `studio/views/events.py:1487`, `:1510`.
- `events/services/event_recap_notification.py:591-592`: `select_for_update`
  on the event row for the whole run. `:378-381`: one Relay preview POST per
  pending recipient, plus 3-5 queries per member before it (`:320-345`).
- Same shape: `events/services/workshop_ready_notification.py:54-56`, `:86-96`.
- An async variant already exists (`send_recap_auto_notify`, `:188`).
- Scenario: a recap for 300 interested people makes about 300 sequential Relay
  calls on one thread with an open transaction. The proxy times out, the
  caller retries, and the retry blocks on the row lock until the 10 s
  statement timeout.

### P3. `GET /book/<slug>/slots` is unauthenticated and makes up to three uncached remote calls (high) `[V]`

- `booking/views/public.py:113-114`: no login check on the JSON endpoint; the
  HTML page redirects anonymous users (`:74-77`). `:130` allows 62 days.
- `booking/services/calendly_slots.py:157-170`: one Calendly call per 28-day
  chunk, 15 s timeout (`:69`), results not cached. The non-Calendly path calls
  Google freeBusy with the same timeout (`booking/services/calendar.py:37`, `:56`).
- Scenario: four parallel requests hold all anonymous capacity for up to 45 s
  each; real visitors get 429.

### Medium performance findings

| ID | Finding | Evidence |
|---|---|---|
| P4 | Every API request pays a PBKDF2 verification at Django's default 1.2M iterations. The staff API is throttled for this reason; the member API is not. Keys are 32 random bytes, so the slow KDF adds nothing. `[V]` | `accounts/models/token.py:185`; `accounts/models/member_api_key.py:135`, `:164-166`; `accounts/auth.py:93-96`, `:204` |
| P5 | Email signup blocks on a Slack lookup that can sleep up to 30 s on rate limit, inside the request. `[V]` | `accounts/views/auth.py:434`; `community/services/slack.py:89`, `:172-189` |
| P6 | The Stripe webhook calls the Stripe API inline with SDK defaults: 80 s timeout, 2 retries. `[V]` | `payments/services/stripe_client.py:27`; `payments/services/webhook_handlers.py:401`, `:679`, `:784` |
| P7 | Download redemption calls S3 `head_object` with a fresh boto3 client and default timeouts, inside a row lock. `[V]` | `content/views/api.py:345-351`, `:375`; `content/services/download_delivery.py:143-150` |
| P8 | The related-content rail loads every published row of six models with full columns on each cache miss, event transcripts included. Still open since 2026-09-07 (WEB-10), partly hidden by a 5-minute per-process cache. `[V]` | `content/services/related_content.py:169-221`, `:314` |
| P9 | The Studio user list recomputes 14 whole-table aggregates with per-row override subqueries on every page view; the CSV export materialises every user. `[V]` | `studio/views/users.py:258-262`, `:383-409`, `:545-555`, `:592` |

### Lower-severity performance findings

| ID | Finding | Evidence |
|---|---|---|
| P10 | `get_user_level` re-queries `TierOverride` on every call; loops over gated occurrences and courses multiply it. `[V]` | `content/access.py:160-162`, `:178`; `events/views/pages.py:781-782`; `content/views/courses.py:991-992` |
| P11 | Comment thread API: one reply query per top-level comment, no pagination. Still open since 2026-09-07 (WEB-12). `[V]` | `comments/views/api.py:112-136` |
| P12 | Poll list: two `COUNT` queries per open poll. Still open since 2026-09-07 (WEB-11). `[V]` | `voting/views/pages.py:17-28`; `voting/models/poll.py:87`, `:92` |
| P13 | The public calendar feed is rebuilt from the database on every poll, before the conditional check, and competes for anonymous slots. `[V]` | `events/views/pages.py:1552-1579` |
| P14 | UTM dashboard: two aggregate queries per campaign row; no index on the attribution columns it groups by. `[S]` | `studio/views/utm_analytics.py:88-141`; `analytics/models/user_attribution.py:41-105` |
| P15 | The plan-request view posts to Slack and sends mail inline (rate-limited to one per member per day). `[V]` | `plans/views/sprints.py:559-570`, `:618` |

### Checked and fine

- Every `requests` and `urlopen` call in non-test code passes a timeout. The
  gaps are SDK clients only (P6, P7).
- Context processors add at most one or two constant queries per request.
  Prior H-05 (DatabaseCache amplification) is fixed.
- Anonymous public pages use `cache_anonymous_page` with single-flight
  (`content/caching.py:68-306`); the sitemap is cached for an hour.
- Markdown is rendered at sync time, not per request.
- `EmailLog.ses_message_id` partial index exists (prior M-09 fixed);
  `Upper(email)` backs `email__iexact`.
- The cohort board is one query with `select_related` and `prefetch_related`
  (`plans/views/cohort.py:116-139`).

---

## 4. Security

Authorized static review. No live system was probed.

### S1. Member-submitted project markdown is rendered as raw HTML to staff (high) `[V]`

Still open since 2026-09-07 (WEB-01).

- `content/views/api.py:95`: the only gate on `POST /api/projects/submit` is
  `is_authenticated`. A new unverified account is logged in at registration
  (`accounts/views/auth.py:442`).
- `content/models/project.py:133-138`: `render_markdown`, video replace,
  `linkify_urls`. No `sanitize_html` call, although it exists at
  `content/utils/markdown.py:178`.
- `templates/studio/projects/review.html:75`: `{{ project.content_html|safe }}`.
  The same sink is on the public page after approval
  (`templates/content/project_detail.html:106`).
- `:56`, `:62` of the review template link `source_code_url` with an
  unvalidated scheme.
- `website/security_headers.py:3-21`: CSP is report-only.
- Scenario: the review page is the first place the submission is displayed.
  Script runs in the staff session before any approve or reject decision.

### S2. The notification bell writes comment text into `innerHTML` (high) `[V]`

Still open since 2026-09-07 (WEB-02).

- `notifications/services/notification_service.py:769-773`: the body is the
  commenter name plus the verbatim comment text.
- `notifications/views/api.py:62-65` returns title, body and url as JSON.
- `templates/includes/header.html:594-603` concatenates them into markup and
  an inline `onclick`, then sets `listEl.innerHTML`.
- `comments/views/api.py:173-193`: any authenticated user can comment.
  Recipients include content owners, so potentially staff.

### S3. Any staff user can become a superuser through `plan_view_as_member` (high) `[V]`

- `studio/views/impersonate.py:31-41`: the normal view refuses superuser
  targets.
- `studio/views/plans.py:429-438`: `impersonate_as(request, plan.member)` with
  no such check. Route at `studio/urls.py:1574`.
- The codebase treats superuser as a separate boundary
  (`studio/decorators.py:25-31`; token pages and user-create are
  `@superuser_required`).
- Staff can create a plan for any member (`api/views/plans.py:1203`).

### S4. Device-login approval is `csrf_exempt` and mints a permanent staff token (medium) `[V]`

Critical impact, but it needs a same-site foothold or S1 / S2.

- `cb/device_login/views.py:362-364`: `@csrf_exempt @require_POST`,
  authenticated by the session cookie only. `:141-146` parses the body as JSON
  regardless of content type. `:194-196`: `device_start` is anonymous, so the
  attacker owns the codes.
- `cb/device_login/hooks.py:21-27`: the default admin check is staff or
  superuser; the site sets only the minter (`website/settings.py:1054`).
- `accounts/device_login.py:16-18` mints a token with no scope and no expiry
  (`accounts/models/token.py:3-6`, `:128-137`).
- Policy gap: Studio restricts token minting to superusers
  (`studio/views/api_tokens.py:67-156`); `/device` lets any staff user mint the
  same credential.

### Medium security findings

| ID | Finding | Evidence |
|---|---|---|
| S5 | The hidden-series audience gate is enforced on pages and recordings but not on registration. A member can walk integer event ids in the member API, register and get the join URL. Impact depends on each series' `required_level`, which was not checked. `[V]` | `events/views/api.py:491-530` (no `is_hidden` anywhere in the file); `member_api/views/events.py:199-223`, `:395-474`; `events/views/pages.py:703-707` |
| S6 | A pre-registered account keeps a working `MemberAPIKey` after the real owner signs in with OAuth. allauth wipes the password only. `[V]` | `accounts/views/auth.py:416-442`; `accounts/views/account.py:539-564`; `website/settings.py:709-710`; `accounts/models/member_api_key.py:129-133` |
| S7 | The SES/SNS webhook never pins `TopicArn` and auto-confirms any `SubscribeURL`; the shared secret is optional and is the only real origin check. With validation off, the same `urlopen` is a blind SSRF. `[V]` | `api/views/ses_events.py:195-204`, `:248-261`; `integrations/services/ses.py:85-101` |
| S8 | Staff impersonation leaves no audit trail in production: the only record is `logger.info`, and the root level is WARNING. `[V]` | `studio/views/impersonate.py:45-52`; `studio/views/plans.py:439-444`; `website/settings.py:894-897` |
| S9 | Three abuse limits key on raw `REMOTE_ADDR` (the proxy) and the per-process cache: anonymous event registration, trigger claims, device login. The device approval page's "same network" signal is always true. `[V]` | `events/views/api.py:76-80`; `triggers/views/widget.py:54`; `cb/device_login/views.py:155-156`, `:357` |
| S10 | Course-unit and workshop comment threads bypass the parent access policy; any UUID creates a comment row. Still open since 2026-09-07 (WEB-04). `[V]` | `comments/views/api.py:35-73`, `:189-193` |

### Lower-severity security findings

| ID | Finding | Evidence |
|---|---|---|
| S11 | `/api/courses/<slug>` returns `discussion_url` to anonymous callers; the unit API skips the drip lock. `[V]` | `content/views/courses.py:1014-1063`, `:1754-1785`, `:1321-1326` |
| S12 | The social adapter connects an OAuth login to an existing account without requiring a provider-verified email. `[S]` | `accounts/adapters.py:61-82` |
| S13 | The Zoom OAuth token is appended to whatever URL is stored in `event.transcript_url`, which content frontmatter can set. `[S]` | `jobs/tasks/recording_transcript.py:43-62`; `content/sync_parsers/families/events.py:497` |
| S14 | `seed_data` has no production guard: it creates a known-password superuser and `--flush` deletes all registrations and cohort enrollments. `[V]` | `content/management/commands/seed_data.py:44-47`, `:182-198`, `:212-218` |
| S15 | Hardening gaps: logout on GET; signup reveals whether an email exists; the Maven secret is accepted in the query string; HSTS without `includeSubDomains`; booking takes `invitee_email` from the form. `[V]`, the last `[S]` | `accounts/views/auth.py:150-164`, `:404-407`; `integrations/views/maven_webhook.py:42`; `website/settings.py:143`; `booking/views/public.py:186` |

### Checked and fine

- No database, `.env`, key or dump file is tracked; the `*.sqlite3` files in
  the repo root are untracked.
- `SECRET_KEY` fails closed outside `DEBUG`; cookies are `Secure`; HSTS is one
  year (`website/settings.py:60-94`, `:138-152`).
- Operator tokens and member keys are stored hashed; merge revokes
  credentials. Prior H-02, H-03, H-04, M-01 and M-02 are fixed.
- `next=` handling rejects schemes, hosts and control characters
  (`accounts/return_context.py:23-42`).
- Stripe, Calendly, GitHub and Maven webhooks verify signatures or secrets and
  refuse when unset.
- An AST scan of `studio/views/*` found no request view without a staff,
  superuser or token decorator except `stop_impersonation`.
- Member-facing plan, pod, onboarding and key views filter by owner.
- Secret settings are redacted in the settings API and the Studio export.

---

## 5. Consistency

Both sites pin `community-base v0.5.66`, so there is no version skew. The
drift is in which package apps and backends each site turns on, and in local
paths that duplicate a package path.

| Concern | AI Shipping Labs | DTC |
|---|---|---|
| Jobs backend | `django_q` (`website/settings.py:1027`) | `relay`, own `jobs_worker` |
| Durable mail | `community_base.mail` | `community_base.mail` |
| Other mail paths | three local: direct adapter, Django `EMAIL_BACKEND`, Relay campaigns | none |
| Events | local `events` app; `cb.events` not installed | `cb.events` |
| Curriculum | `cb.curriculum` installed; `content.Cohort` stays authoritative | package rows authoritative |

### DTC top-10 findings checked against this repo

| DTC # | DTC finding | Status here |
|---|---|---|
| 1 | Dead mail counted by no monitor | Same defect, worse: no push monitor at all (C5, C6) |
| 2 | Schedules stop while the heartbeat stays fresh | Different code (django-q `Schedule` rows, reconciled every 15 min); not traced further `[S]` |
| 4 | Open pixel and click proxy to Relay on a web thread | Same defect (X5) |
| 5 | `send_mail` with console backend | Not affected: `EMAIL_BACKEND` is the Relay backend (`website/settings.py:764-767`); local variants C1, C9, X2 |
| 6 | Verification expiry never scheduled | Not affected: `cb.events` is not installed |
| 7 | Single-attempt post-commit mail | Local variant (X1) |
| 8 | `/internal/jobs/run` on web threads | Not affected: `community_base.jobs.urls` is not mounted |
| 5.2 #6 | `handler_error` stores no cause | Same defect (C5) |

### X1. Two Relay transactional paths with opposite reliability (high) `[V]`

- Package path: `email_app/package_mail.py:52-57`, durable, 12 attempts.
- Direct path: `email_app/relay_transactional.py:146-153`, one synchronous
  POST in the caller's thread. A failure is recorded as `FAILED` or
  `OUTCOME_UNKNOWN` (`:293-296`) and nothing re-reads those rows.
- The only recovery tool is hard-coded to one past incident:
  `email_app/management/commands/retry_incident_event_registration_emails.py:49`, `:99`.
- Callers of the direct path: event registration
  (`events/services/registration_email.py:149`), series invite
  (`events/services/series_invite.py:122`), recording-processing notice
  (`events/services/recording_processing_started.py:78`), privacy mail
  (`accounts/services/privacy_delivery.py:175`).
- The reason for the separate adapter is gone: the package accepts
  `calendar_alternative` and `cc` at `v0.5.66` (`cb/mail/service.py:163`,
  `:187-195`).
- Its failure alert mails a hard-coded address through Relay, the system that
  just failed (`email_app/relay_transactional.py:339-350`).

### Medium consistency findings

| ID | Finding | Evidence |
|---|---|---|
| X2 | The payment-notification mail catches `(BadHeaderError, OSError, SMTPException)`, but the Relay backend raises `RuntimeError`. A Relay error returns 500 to Stripe and the fulfilment handler re-runs on every retry. `[V]` | `payments/services/webhook_handlers.py:1438-1445`, `:932`, `:1622`; `email_app/backends/relay.py:31`, `:132-143` |
| X3 | Turning the newsletter back on in account settings is never pushed to Relay (off is). A later Relay suppression callback flips the member back to unsubscribed. `[V]` code, `[S]` Relay | `accounts/views/account.py:671-694`; `email_app/services/newsletter_preferences.py:10-14`; `email_app/relay_sync.py:92-97`, `:290-296` |
| X4 | Six writers of `User.unsubscribed`; only two keep `email_preferences`, the Relay contact and the sequence stop in step. The staff API `PATCH`, bounce, complaint and merge do none. A complaint over the Relay callback is not handled. `[V]` | `api/views/users.py:600-605`; `accounts/utils/bounce.py:54`, `:82`; `email_app/services/ses_feedback.py:236-239`; `email_app/relay_sync.py:284-298` |
| X5 | The open pixel and click redirect proxy to Relay on a web thread. `[V]` code, `[S]` volume | `website/urls.py:106`; `cb/mail/views.py:48-49`; `cb/mail/relay_links.py:154`, `:162-171` |
| X6 | `RelayEmailBackend` derives its idempotency key from recipient, subject and body, so a repeated alert with identical text can be swallowed as a replay and still be logged as delivered. `[S]` | `email_app/backends/relay.py:131-143`, `:151-154` |
| X7 | Two bounce feeds (`/api/ses-events` and the Relay callback) increment the same soft-bounce counter with no cross-dedup. `RELAY_WEBHOOK_SECRET` is read with raw `os.getenv` and is documented nowhere. `[S]` | `email_app/services/ses_feedback.py:150-157`; `email_app/relay_sync.py:273-289`; `accounts/utils/bounce.py:78-80`; `website/settings.py:1060` |
| X8 | Alert recipients follow three conventions: dead `mail_admins` (C1), `dev@dtcdev.click` hard-coded in six places plus one personal fallback, and `get_config` keys. This breaks the `AGENTS.md` settings rule. All mail alerts travel through Relay. `[V]` | `email_app/relay_transactional.py:348`; `email_app/services/relay_campaign_alerts.py:23`; `events/services/dataops_queue.py:28`; `events/services/recording_pipeline_alerts.py:8`; `events/services/recording_pipeline_watch.py:41`; `events/services/workshop_announcement.py:59`; `booking/services/calendar.py:260` |

### Lower-severity consistency findings

| ID | Finding | Evidence |
|---|---|---|
| X9 | Cohort enrollment lives in two tables; the package mirror is created lazily and never closed, so a learner who leaves keeps receiving peer-review deadline mail. `[V]` code, `[S]` impact | `content/services/coursework_bridge.py:151-168`; `content/views/courses.py:1965`; `content/services/enrollment.py:205-208` |
| X10 | The workshop release mail ignores `unsubscribed` and `workshop_emails`, which the other workshop mail honours, although the type is classified promotional and the account toggle promises control. `[V]` | `events/services/workshop_announcement.py:182`; `events/services/event_audience.py:230-231`; `email_app/services/email_classification.py:152`; `templates/accounts/account.html:229` |
| X11 | Process documents contradict each other: `AGENTS.md:116` says open a PR and `gh pr merge`; `_docs/PROCESS.md:128` says no PRs. `AGENTS.md:37` still describes ECS. `[V]` | `AGENTS.md:37`, `:116`; `_docs/PROCESS.md:128`, `:188` |
| X12 | Imported-welcome dedup reads an `EmailLog` row the worker writes later and passes no stable idempotency key, so two runs before delivery send two welcomes. `[S]` | `email_app/tasks/welcome_imported.py:43-49`; `email_app/package_mail.py:50` |
| X13 | The workshop announcement holds an `Event` row lock and an open transaction across the DataOps gate and the Relay submit. `[V]` | `events/services/workshop_announcement.py:136-141`, `:164`, `:173`, `:201-208` |

### Checked and fine

- `get_config` discipline is good outside the alert mailbox and
  `RELAY_WEBHOOK_SECRET`.
- Email normalisation at public entry points is consistent.
- Tier checks go through one resolver (`content/access.py:125-170`).
- Transactional versus promotional classification is one table, used by the
  package preference resolver (`email_app/hooks.py:41-59`).
- Coursework schedules are wired through django-q wrappers
  (`jobs/content_schedules.py:30-41`).

---

## Method and limits

- Five parallel read-only passes, one per section, each required to attempt a
  disproof before reporting. The findings in the top 5 and the high-severity
  ones in sections 1 to 4 were then re-read line by line for this report.
- Nothing was executed against a server or database; no test was run.
- Not covered:
  - the campaign send pipeline and SES ingestion cost;
  - Zoom meeting creation; pods, book club, peer review, CRM and
    questionnaire pages;
  - Django admin permissions for staff-only users;
  - gating of workshops, downloads, wiki, search and OpenGraph for body
    leakage; sanitisation of content-repo HTML (WEB-03);
  - `payments` replay, reconciliation and grace internals; privacy deletion;
  - deploy scripts, GitHub Actions and the infra repo.
- Not verifiable from this repository:
  - whether a host cron or external poller calls the monitors and pull
    endpoints named in C5, C6 and C14;
  - whether `SES_WEBHOOK_SHARED_SECRET` and `RELAY_WEBHOOK_SECRET` are set;
  - which `required_level` hidden-series events carry (S5);
  - Relay's idempotency retention and suppression behaviour (C10, X3, X6, X7);
  - live gunicorn and container values.

---

## What to do

Each item names the exact change, the owning repo or surface, and the
severity of the finding it closes. Order is the recommended order of work.
`website` means this repo; `community-base` changes need both sites tested.

| # | Severity | Owner | Scope | Closes |
|---|---|---|---|---|
| 1 | Critical | `website`, `payments` + `accounts` | Replace the five `mail_admins` calls (`payments/services/webhook_dispatch.py:316`, `:382`; `payments/tasks/subscription_reconciliation.py:121`, `:147`; `accounts/tasks/imports.py:172`) with one `notify_ops(subject, body)` helper: staff Slack first, then mail to a new `OPS_ALERT_EMAIL` key declared in `integrations/settings_keys.py`. Add one unpatched test per call site asserting a message leaves. Reset the two "alerted" stamps only after a real send. | C1, X8 |
| 2 | High | `website`, `content` + `templates/studio` | Call `sanitize_html` in `Project.save()` (`content/models/project.py:133-138`), backfill stored `content_html` with a data migration, restrict `source_code_url` and sibling URL fields to `http(s)` in `content/views/api.py:153-157`. Add a test with a script payload. | S1 |
| 3 | High | `website`, `templates/includes/header.html` | Rebuild the notification list at `:590-603` with DOM APIs and `textContent`; bind the click with `addEventListener`. Add a Playwright test with an HTML comment body. | S2 |
| 4 | High | `website`, `studio` | Move the superuser refusal from `impersonate_user` into `impersonate_as` (`studio/views/impersonate.py:17-23`) so `plan_view_as_member` inherits it; write a Studio audit row on start and stop and log at WARNING. Add a test for `/studio/plans/<id>/view-as-member/` with a superuser-owned plan. | S3, S8 |
| 5 | High | `community-base`, `device_login`; then `website` settings | Remove `csrf_exempt` from `device_approve` (`cb/device_login/views.py:362-364`), give device tokens an expiry, make the client-IP resolver a site hook. In `website/settings.py` set `DEVICE_LOGIN_ADMIN_CHECK` to the superuser rule used by `studio/views/api_tokens.py`. | S4, S9 (device part) |
| 6 | High | `website`, `jobs` + `email_app` | Add a scheduled, non-`r2_only` check in `jobs/schedule_reconciliation.py` that counts `JobIntent` in `DEAD` and `EmailDelivery` in `DEAD`, `AMBIGUOUS`, and `RETRYABLE` / `PENDING` older than 30 minutes, and calls `notify_ops`. Rewrite `failed_user_facing_jobs` (`email_app/services/pipeline_stall.py:44-49`) to read `EmailDelivery` by purpose. Delete `check_email_pipeline` or schedule it. | C5, C6, C15 |
| 7 | High | `community-base`, `jobs` | In `cb/jobs/runner.py:297-309` log with `exc_info=True`, put the intent id and handler in the message text, and store a truncated exception string on the intent. | C5 (diagnostics), DTC 5.2 #6 |
| 8 | High | `website`, `website/release_phase.py` + `jobs` | Decide R2. Either ship the R2 artifact per `_docs/expand-contract-releases.md`, or remove `r2_only=True` from `booking-call-capture`, `retry-stuck-recording-uploads`, `resume-webhook-deliveries`, `redact-maven-enrollment-pii`, `purge-plan-sprints-raw-text` and `retry-maven-enrollment-steps` in `jobs/schedule_reconciliation.py:72-263` after confirming none needs the R2 schema. | C2, C3 |
| 9 | High | `website`, `jobs/tasks/helpers.py` + callers | Raise the global `Q_CLUSTER['retry']` above the largest task timeout (at least 1000 s) in `website/settings.py:924`. Make `async_task` reject `max_retries` / `retry_backoff` or implement them; move attempt limits into the tasks (count on the row, return instead of raising). Add a lease check on entry to `jobs/tasks/recording_upload.py:83-84`. | C4 |
| 10 | High | `website`, `accounts` + `email_app` + `events` + `content` | Route the six find-or-create lookups (`accounts/views/auth.py:404`, `email_app/views/newsletter.py:152`, `events/views/api.py:355`, `content/services/download_requests.py:67`, `content/services/challenge_registrations.py:88`, `accounts/services/import_users.py:233`) through `resolve_user_by_email`. Add a Django system check or scheduled check that reports any `EmailAlias.email` equal to an active `User.email`. Use `resolve_users_by_emails` in `api/views/enrollments.py:181-186`, `studio/views/sprints_enroll.py:68-72` and `api/views/tier_reconcile.py:515`. | D1, D15 |
| 11 | High | `website`, `analytics` | In `analytics/signup_context.py:182-197` ignore the request `Referer` on `/accounts/*/login/callback/` and let the OAuth stash win; apply `REFERRER_SKIP_PATH_PREFIXES` in `_capture_referrer` (`analytics/middleware.py:367`). Add a test with a callback `Referer` of `accounts.google.com`. | D2 |
| 12 | High | `website`, `analytics/signals.py` | In `create_user_attribution` (`:160-187`, `:255-260`) use request-derived attribution only when the request is anonymous or the created user is the request user; otherwise write an empty row with path `admin_created` or `imported`, and skip the `CampaignVisit` backfill. | D3, D13 (dead path) |
| 13 | High | `website`, `events` + `email_app` | Move the four direct-adapter callers (`events/services/registration_email.py:149`, `events/services/series_invite.py:122`, `events/services/recording_processing_started.py:78`, `accounts/services/privacy_delivery.py:175`) to `send_package_mail` with `calendar_alternative`; drop the per-send `relay_template_subject` preview call. Then retire `email_app/relay_transactional.py` and `retry_incident_event_registration_emails`. | P1, X1, C11 |
| 14 | High | `website`, `events` + `api` + `studio` | Make `notify_recap_ready` and `notify_workshop_ready` queue the fan-out and return 202 with a task id (`api/views/events.py:1947`, `:2072`, `:2239`; `studio/views/events.py:1487`, `:1510`); render the audit subject once per batch (`events/services/event_recap_notification.py:378-381`); hold the row lock only while claiming. Apply the same split to `events/services/workshop_announcement.py:136-208`. | P2, X13 |
| 15 | High | `website`, `booking` | Require login on `host_slots` (`booking/views/public.py:113`) and cache remote availability per host and range for 60-120 s in `booking/services/calendly_slots.py:157-170`. | P3 |
| 16 | Medium | `website`, `events` + `member_api` | Add one shared hidden-series predicate and call it from `register_for_event` and `_register_anonymous` (`events/views/api.py:329`, `:491-530`), the series registration view, and `_event_or_error` (`member_api/views/events.py:217-223`); return 404. | S5 |
| 17 | Medium | `website`, `accounts` | Require `email_verified` in `member_api_key_create_view` (`accounts/views/account.py:539-564`); revoke existing `MemberAPIKey` rows when an account is first claimed through social email authentication (`accounts/signals.py:13-23`). | S6 |
| 18 | Medium | `website`, `api` + `integrations` | Add a `SES_SNS_TOPIC_ARN` setting and reject other topics before any side effect in `api/views/ses_events.py:195-261`; restrict `SubscribeURL` to `https://sns.<region>.amazonaws.com/`; fail closed outside `DEBUG` when neither secret nor topic pin is set. | S7 |
| 19 | Medium | `website`, `events` + `triggers` | Use `client_ip_from_request` and the shared `django_q` cache in `events/views/api.py:76-80` and `triggers/views/widget.py:54`. | S9 |
| 20 | Medium | `website`, `comments` | Add course-unit and workshop resolvers to `_resolve_gated_thread` (`comments/views/api.py:35-73`) that delegate to the page's access decision; reject UUIDs that resolve to no owner. Prefetch replies and cap the page at `:112-136`. | S10, P11 |
| 21 | Medium | `website`, `accounts/tasks/purge_unverified_users.py` | Add the verification send's `email_logs` and `community_base_email_deliveries` rows to the ignore sets (filtered to signup-bookkeeping purposes); add a test that registers through the real view, delivers the mail, then purges. Read `blocker_counts` from the production task log first to size the backlog. | D4 |
| 22 | Medium | `website`, `static/js` + `templates` + `analytics` + `events` | Send `collectSignupAttribution()` from `static/js/events/event_detail.js:171-177`, `challenge_landing.html` and `download_detail.html`; add `event_registration`, `download`, `challenge` to `_resolve_signup_path` (`analytics/signals.py:139-150`); give event-created accounts their own `signup_source` (`events/views/api.py:140-145`, `events/services/guest_invitation.py:174-178`). | D5 |
| 23 | Medium | `website`, `accounts/services/account_merge.py` | Field-level merge of `UserAttribution` keeping the earlier `created_at` (`:146-165`); a `Plan` strategy that keeps the plan with content or refuses the merge (`:521-535`, `:640-642`); iterate hidden FKs and repoint member-owned ones (`:695-702`); show content-bearing drops in the dry run. | D6, D8, D14 |
| 24 | Medium | `website`, `email_app` + `accounts` + `api` | Introduce one `set_newsletter_state(user, subscribed, *, source)` service owning `unsubscribed`, `email_preferences["newsletter"]`, the Relay dispatch (with `allow_subscribe=True` for an authenticated opt-in) and `stop_for_user`. Call it from all six writers listed in X4, and from `unsubscribe_api` after resolving a merged-away token user to its canonical account (`email_app/views/newsletter.py:284-300`). Handle Relay complaint callbacks in `email_app/relay_sync.py:284-298`. | D7, X3, X4 |
| 25 | Medium | `website`, `email_app/backends/relay.py` | Raise when `message.attachments` is non-empty (`:100-120`); send Cc as a Relay `cc`; add a time bucket to the derived idempotency key (`:151-154`) and log replays. Move the booking `.ics` alert (`booking/services/calendar.py:264-268`) to the package path with `calendar_alternative`. | C9, X6 |
| 26 | Medium | `website`, `payments/services/webhook_handlers.py` | Catch `Exception` around the payment-notification mail (`:1438-1445`) or send it through `send_package_mail`; add a test raising `RelayEmailBackendError`. On purchase, upgrade an existing `granted` row to `purchased` and store the session id (`:1541-1548`). Call `notify_ops` when a `PaymentAccountMismatch` row is created (`:1276-1302`). | X2, D9, C14 |
| 27 | Medium | `website`, `integrations` + `notifications` | Wrap the content-sync handler so a `failed` log raises a retryable error and persistent `failed` / `partial` calls `notify_ops`; route the durable job through `run_sync` (`integrations/services/content_sync.py:73-227`). Create the `24h_slack` guard row only after `post_slack_announcement` returns `True` (`notifications/services/event_reminders.py:132-143`). | C7, C13, C8 |
| 28 | Medium | `website`, remote-call bounds | Construct the Stripe client with a 10 s timeout and `max_network_retries=0` on the webhook path (`payments/services/stripe_client.py:27`); use one module-level boto3 client with `Config(connect_timeout=2, read_timeout=3, retries={'max_attempts': 1})` in `content/services/download_delivery.py:118-150`; enqueue the Slack signup probe instead of calling it inline (`accounts/views/auth.py:434`). | P5, P6, P7 |
| 29 | Medium | `website`, `accounts` API auth | Store an HMAC-SHA256 digest for high-entropy keys in `accounts/models/token.py:167-185` and `accounts/models/member_api_key.py:101-135` (keep the prefix lookup), with a migration that re-hashes on next use; apply the existing slot limiter to the member decorators (`accounts/auth.py:204`). | P4 |
| 30 | Medium | `website`, `content` + `studio` | Add `.only()` card projections and one shared candidate list to `content/services/related_content.py:169-221`; cache `_user_listing_counts()` for 60 s and stream the CSV in `studio/views/users.py:383-409`, `:545-555`. | P8, P9 |
| 31 | Medium | `community-base`, `mail` | Answer the open GIF first and record the open after the response; redirect clicks before recording (`cb/mail/views.py:48-66`). Shared with DTC finding 4. Before that, confirm where the AISL Relay tenant's tracking base URL points. | X5 |
| 32 | Medium | `website`, `email_app` + docs | Make `/api/ses-events` the single owner of `User` bounce mutations and the Relay callback record-only (`email_app/relay_sync.py:284-298`); declare `RELAY_WEBHOOK_SECRET` in `integrations/settings_keys.py` and document it in `_docs/configuration.md`. Replace the seven hard-coded alert addresses listed in X8 with `OPS_ALERT_EMAIL`. | X7, X8 |
| 33 | Medium | `website`, `events/tasks/send_post_event_followup.py` | Add a wave discriminator (hash of member keys) to the key at `:82-83`. Confirm Relay's replay behaviour first. | C10 |
| 34 | Low | `website`, small fixes, one issue | `content/views/courses.py:1063` emit `discussion_url` only under `show_discussion`, and apply the drip lock at `:1754-1785` (S11). `accounts/adapters.py:61-82` connect only on a verified provider email and only via an alias (S12). `jobs/tasks/recording_transcript.py:43-62` and `crm/services/call_capture.py:553-559` attach the Zoom token only for Zoom hosts, as a header (S13). `content/management/commands/seed_data.py` raise `CommandError` unless `DEBUG` (S14). `accounts/views/auth.py:150-164` require POST for logout; `integrations/views/maven_webhook.py:42` stop accepting the secret in the query string (S15). | S11-S15 |
| 35 | Low | `website`, small fixes, one issue | Memoise the resolved level on the user per request in `content/access.py:160-178` (P10). Annotate poll counts in `voting/views/pages.py:17-28` (P12). Cache the rendered calendar feed bytes and ETag for 60-300 s in `events/views/pages.py:1552-1579` (P13). Delete `scheduled_community_removal` and its call (`community/tasks/removal.py`, `payments/services/webhook_handlers.py:1740-1745`) (C12). Window UTM signups by `created_at` and store the charged amount (`analytics/aggregations.py:161-169`, `payments/services/conversion_attribution.py:55-62`) (D11). Join pre-signup visits on `CampaignVisit.user_id` (`analytics/services/signup_analytics.py:485-515`) (D12). Add an explicit `source` field to `CourseAccess` (D10). | P10, P12-P14, C12, D10-D12 |
| 36 | Low | `website`, `content` + `events` + `email_app` | Close the package enrollment mirror in `content/views/courses.py:1965` and `content/services/enrollment.py:205-208` (X9). Decide whether the workshop release mail is transactional; then either honour `workshop_emails` in `events/services/post_event_attendees.py:21` or reclassify the type and reword `templates/accounts/account.html:229` (X10). Pass `idempotency_key=f"welcome_imported:{user.pk}"` in `email_app/tasks/welcome_imported.py:49` (X12). | X9, X10, X12 |
| 37 | Low | `website`, docs; owner decision | Make `AGENTS.md:116` and `_docs/PROCESS.md:126-143` state the same merge rule; replace the ECS description at `AGENTS.md:37` and the stale capacity docstring at `scripts/gunicorn_runtime.py:10` with the Coolify topology. | X11 |
| 38 | Medium | `website`, security headers | After items 2 and 3 land, move the CSP in `website/security_headers.py:3-21` from report-only to enforcing for `script-src`, starting with Studio. | S1, S2 (second line of defence) |
