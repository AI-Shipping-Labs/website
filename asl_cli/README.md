# asl-cli

Command-line client for the AI Shipping Labs production API. Admin/operator tool wrapping the full `/api` surface with typed subcommands.

Stored course learning activity (lesson openings and video play starts) is
available through
`asl analytics course-activity ai-buildcamp --cohort 4 --all` (JSON) or
`--all -f csv` (CSV). This retrieves every retained cursor page sequentially;
play starts are distinguished from opens by the `event` column. It does not
measure watch duration. See the
[learning analytics contract](../_docs/integrations/learning-analytics.md)
for filters, retention and interpretation limits.

## Install

```bash
uv sync
uv run asl --help
```

### Installed CLI updates

Install the standalone CLI from the website repository with uv:

```bash
uv tool install "asl-cli @ git+https://github.com/AI-Shipping-Labs/website.git@main#subdirectory=asl_cli"
```

An installed `asl` checks the current `main` revision on each run. When a newer
revision is available, it upgrades itself and restarts before running the
requested command. The check needs `git` and repository access and times out
after 10 seconds; installation times out after 180 seconds. Failures exit
non-zero with an error. Set `ASL_AUTO_UPDATE=0` to run the installed version
without checking. Project commands such as `uv run asl` do not self-update.

## Auth

Device login is the preferred way to sign in. On a machine with a browser:

```bash
uv run asl login
```

The CLI prints a code and a verification URL. Open the URL in a signed-in
browser (staff account), confirm the code matches, and approve. The CLI stores
the resulting staff token in `~/.config/asl/credentials.json` (mode 0600) and
prints `Signed in as <email>.` Only admins (staff) can approve a device login;
other users get a clear refusal and no token is issued.

```bash
uv run asl whoami     # prove the stored credential against /api/whoami
uv run asl logout     # remove the stored credential from this machine
```

If this machine is untrusted, also revoke the server-side token in Studio:
`logout` removes the local file but the token stays valid until revoked.

The credential is resolved from `ASL_API_TOKEN` env var -> stored device-login
file (when it targets the current base URL) -> `API_SHIPPING_LABS_API_TOKEN` in
`.env` -> prompt. To refresh, run `asl login` again. Override the credentials
file location with `ASL_CREDENTIALS_PATH` (tests and agents on shared boxes).

Existing `/api` commands send the legacy `Token` header. The `integrations`
commands use the package `/api/v1/settings` routes and send the same credential
as a `Bearer` API key; create a `community_base` staff key with the required
`settings.read` and `settings.write` scopes for those commands. Device-login
tokens work on both surfaces: the server mirrors each staff token into
`community_base.api`.
Override base URL with `ASL_BASE_URL` (default `https://aishippinglabs.com`).

## Rate limits

The server throttles each staff token with a rate limit and a concurrency cap. A throttled call gets `429` with `Retry-After` and `code` `rate_limited` or `too_many_concurrent_requests` before the endpoint runs. The client waits and retries those up to 5 times with exponential backoff (capped at 30 seconds), printing `asl: throttled (...)` to stderr. Other 429s are returned as errors. Run commands sequentially; do not fan out parallel calls against production.

## Usage

Commands are organized into groups, max 2 levels: `asl <group> <command>`. Use `--help` at any level:

```bash
uv run asl events --help
uv run asl events create --help
uv run asl events invite-guest --help
```

### Flags instead of JSON

Create/update commands use individual `--flags`:

```bash
uv run asl events create \
  --title "Office Hours" \
  --start-datetime "2026-08-01T17:00:00+02:00" \
  --required-level open --create-zoom
```

Tier levels accept names: `open` (0), `registered` (5), `basic` (10), `main` (20), `premium` (30). Also integers.
Lists accept comma-separated values: `--tags sprint:aug-2026,workshop`, `--host-ids 1,2`.

### Output formats

```bash
uv run asl events list --format table    # aligned table
uv run asl events list --format raw      # compact JSON (for piping)
uv run asl events list                   # pretty JSON (default)
```

A few commands add `csv` to the same `-f` / `--format` option, but only where the
endpoint itself serves `text/csv`. `asl contacts export` is the one today:

```bash
uv run asl contacts export -f csv > contacts.csv       # or --format csv
```

The server's CSV body is written to stdout verbatim — no JSON quoting, original
line terminators, one trailing newline, and nothing else on stdout — so the
redirected file parses directly with `csv.reader` (first row is the export
header). `json` (default), `raw`, and `table` still return the
`{"contacts": [...]}` payload; `table` renders one row per contact.

### Shared comments

List discussions with generic filters or concise owner shortcuts:

```bash
uv run asl comments list --course aihero --module day-1 --unit frontmatter
uv run asl comments list --content-type course_unit --unanswered --limit 100 --format raw
```

JSON and raw formats preserve the complete API response. Table output uses the
stable `id`, `kind`, `content_type`, `author_email`, `created_at`,
`reply_count`, `context`, and `body` columns and may truncate long display
cells.

Every row carries `moderation_state` (`visible` or `hidden`, issue #1894).
Hidden rows left the public thread but keep their votes and replies. Filter
one state with `--moderation-state`; the default returns both so operators can
find what to restore:

```bash
uv run asl comments list --moderation-state hidden --limit 100
```

A homework unit with the homework stepper enabled binds Q&A to the stepper
page (issues #1897 and #1925): `intro` and each question step own a thread,
`learning-in-public` has no Q&A, and `review` shows the unit thread read-only
as the `Earlier homework discussion` archive. A unit filter returns the unit
thread and every homework step thread of that unit; each homework-step row's
`context` names the `homework_step` slug (`review` for the unit thread of a
stepper unit) and links to that step plus `#qa-section`. Isolate one step with
`--homework-step` and a public step slug: `intro` or an authored question id
such as `q2-reflect` returns that step's thread, `review` returns the unit
thread, and `learning-in-public` returns nothing. It requires `--course`,
`--module`, and `--unit`:

```bash
uv run asl comments list --course ai-buildcamp --module foundation \
  --unit homework --homework-step q2-reflect
```

Post one direct plain-text reply from an inline body or a UTF-8 file:

```bash
uv run asl comments reply 412 \
  --body "Here is the answer." \
  --idempotency-key agent-run-20260908-412
uv run asl comments reply 412 \
  --body-file answer.txt \
  --idempotency-key agent-run-20260908-412
```

Supply exactly one body source. The CLI sends one POST and never retries an
ambiguous network failure. Rerun explicitly with the same key to recover: the
server returns the original reply without repeating notifications. The command
uses the standard `ASL_API_TOKEN` / `.env` / hidden-prompt credential resolution
and `ASL_BASE_URL`; it has no token or actor override flag.

Moderate a thread with in-place edit, soft hide, and restore (issue #1894).
`edit` replaces one comment body from `--body` or `--body-file` — no new row,
no notification, and hidden rows are editable (for example to strip a spoiler
before restoring). `hide` removes the comment from every public listing
without deleting the row, its votes, or its replies; hiding a top-level
comment also removes its replies from the public thread until the parent is
restored. `restore` makes a hidden comment visible again; replies that were
not independently hidden come back with it. `hide` and `restore` are
idempotent. None of the three uses `Idempotency-Key`:

```bash
uv run asl comments edit 412 \
  --body "Please discuss the approach without posting the numbers."
uv run asl comments hide 412
uv run asl comments restore 412
```

Invite one ordinary attendee to one event by numeric ID. The command performs
the required event read, invitation write, and invitation read-back itself:

```bash
uv run asl events invite-guest 49 --email guest@example.com
uv run asl events invite-guest 49 --email guest@example.com --dry-run
```

Repeats after a successful send return `already_registered` / `already_sent`
without sending again. `failed_retryable` exits non-zero; rerun the same command
to retry the existing registration.

Announce a verified recap to everyone interested in an event by numeric ID:
registrants/attendees, members of cohorts linked to the event's series, and
readers of a linked book club. Preview first; the dry run sends nothing and
lists each recipient with the reasons they are included:

```bash
uv run asl events notify-recap 58 --dry-run
uv run asl events notify-recap 58
```

Each person gets one email per event; rerunning only reaches people not yet
emailed. A non-zero `failed` count exits non-zero; rerun to retry.

### Sharing one sprint plan with its member

A plan is a draft until it is shared. Until `shared_at` is set, the member's
dashboard keeps showing the "Your plan is being prepared" card, no matter how
complete the content is. Creating, importing, or patching plan content never
shares it.

One command performs the default delivery for exactly one plan:

```bash
uv run asl plans send-ready 116 --dry-run   # preview, zero writes
uv run asl plans send-ready 116             # share + notify once
uv run asl plans send-ready 116 --format table
```

It calls `POST /api/plans/<id>/send-ready-email`, which sets `shared_at`,
creates the `plan_shared` bell notification, sends the transactional
`plan_shared` email, and records the durable ready-email log — all exactly
once. `visibility` is never changed.

The `ready_email.status` field is one of:

| Status | Meaning |
|---|---|
| `eligible` | Preview only. A live run would send. |
| `sent` | This run completed the default delivery. |
| `already_sent` | A previous default delivery succeeded. Nothing was sent. |
| `already_shared` | The plan was shared through Studio Re-share or the legacy path without a ready log. Nothing was sent. |
| `failed_retryable` | Delivery failed. The plan is still unshared; run the same command again. |
| `in_progress` | Another send for this plan is mid-flight. Nothing was sent. |

`sent`, `already_sent`, `already_shared`, `in_progress`, and previews exit `0`.
`failed_retryable` prints the structured result and exits `1`, alongside the
usual API/auth/not-found exit `1`.

There is no `--force`, `--resend`, or bulk fallback. Default delivery is
idempotent and can never notify the same member twice. To notify a member again
on purpose, use the confirmed `Re-share with member` action on
`/studio/plans/<id>/`; that is the only path that deliberately fires a second
bell notification and email. `asl sprints send-plan-emails <slug>` remains the
separate sprint-wide bulk action.

### Stripe tier reconciliation reports

The primary paying-users-versus-Stripe check is one read-only command:

```bash
uv run asl tier-reconcile run
```

It enqueues the existing full-cohort reconciliation API and waits for the run by
default. It polls every 2 seconds for up to 15 minutes, then prints the persisted
summary and non-OK findings. `run`, `list`, `show`, and `wait` only report data.
They can't change website access or call Stripe directly from the CLI.
Their default format is `table` for operator review.

Use these commands to start, resume, filter, and export reports:

```bash
# Start a long run without waiting, then resume it later
uv run asl tier-reconcile run --no-wait
uv run asl tier-reconcile wait <run-id>

# Show one run without polling, or browse newest-first history
uv run asl tier-reconcile show <run-id>
uv run asl tier-reconcile list --page 1 --page-size 100
uv run asl tier-reconcile list --all-pages

# Narrow findings using server-owned filters (combined with AND)
uv run asl tier-reconcile show <run-id> \
  --filter actionable --tier main \
  --classification ended_subscription_still_entitled

# Fetch one bounded findings page; otherwise all next_cursor pages are followed
uv run asl tier-reconcile show <run-id> --page 2 --page-size 100

# Automation receives one JSON document even when pages are combined
uv run asl tier-reconcile wait <run-id> --format json
uv run asl tier-reconcile show <run-id> --format raw > report.json
```

`show`, `wait`, and completed `run` accept `--filter
all|actionable|scheduled|warnings`, `--tier basic|main|premium|free`, and any
server-supported `--classification` value. The CLI doesn't fix the
classification set in the client. Findings auto-page by following each returned
`next_cursor`. `--page N` selects one bounded page instead, and page sizes must
be 1–500. `list` defaults to page 1 with 100 rows. It follows every cursor only
when you pass `--all-pages`. Don't combine an explicit `--page` with
`--all-pages`.

Polling messages go to stderr, so JSON/raw stdout remains one parseable
document. Override waiting with positive `--poll-interval SECONDS` and
`--timeout SECONDS`. A timeout or Ctrl-C stops only local polling. The
server-side run continues, and the printed `asl tier-reconcile wait <run-id>`
command resumes it. The client never retries the enqueue POST after an ambiguous
network error.

The default output protects member data. Table output masks the email local part
and omits Stripe customer/subscription IDs. JSON/raw output redacts `email`,
`stripe_customer_id`, `current_subscription_id`, and `stripe_subscription_id`.
It also adds `pii_redacted: true`. Use `--include-pii` only when you need full
member emails and Stripe identifiers, and keep that output in an approved
location.

Use exit `0` for a successful report, even when it has findings. API, auth,
network, not-found, and failed-run errors use exit `1`. Invalid CLI usage uses
exit `2`, and a local wait timeout uses exit `3`. You can opt into exit `4`
after the report prints with `--fail-on actionable|warning|any`; the default is
`--fail-on never`.

The older synchronous/email-targeted `tier-reconcile diagnostics` command
remains read-only. Use the separate `tier-reconcile apply --data ...` command
only for guarded writes. The server still requires explicit `dry_run=false`
plus `confirm=apply_stripe_truth`, and report commands never invoke it. The
deprecated `scripts/tier_reconcile_prod.sh` path delegates only to
`uv run asl tier-reconcile run`.

Interpret canonical Stripe values literally. `past_due` and `unpaid` remain
dunning states and aren't relabelled canceled, non-paying, downgraded, or
churned. Members with scheduled cancellation keep paid access through Stripe's
period end. The report doesn't derive effective-tier/override state,
notification state, or a grace deadline. Issue #1413 owns the future seven-day
failed-payment grace policy. We can add new canonical server fields later
without moving that policy into the CLI.

### Content lookup by content_id

Resolve any synced row (article, project, tutorial, download, workshop,
workshop page, marketing page, event, course, course module, course unit) by
its frontmatter `content_id` UUID. Staff see drafts and gated lessons in full.

```bash
# Full JSON: metadata, source repo/path/commit, stored markdown and HTML
uv run asl content get 7c9e6679-7425-40de-944b-e07fc1f90ae7

# Metadata and body lengths only (sends include_body=false)
uv run asl content get 7c9e6679-7425-40de-944b-e07fc1f90ae7 --no-body

# One-row summary: type, title, url, is_public, short commit, updated_at
uv run asl content get 7c9e6679-7425-40de-944b-e07fc1f90ae7 -f table
```

Verify a content-repo edit reached prod: after pushing to, for example,
`AI-Shipping-Labs/ai-buildcamp-course`, print the stored text of the edited
lesson and compare `source.commit` with the pushed commit.

```bash
uv run asl content get <lesson-content-id> --body markdown | grep "New paragraph"
uv run asl content get <lesson-content-id> --no-body | jq -r .source.commit
uv run asl content get <lesson-content-id> --body html | grep -o '<h2 id="[^"]*"'
```

`--body markdown|html` writes only that raw string plus one newline, so it
pipes cleanly into `grep` or `diff`; it ignores `--format` and cannot be
combined with `--no-body`. Downloads store no HTML, so `--body html` exits
non-zero for them. A non-UUID argument fails locally without an HTTP call.

### Course cohorts and their event series

A dated cohort's session units show the event at their `session_position` in
the cohort's linked event series. List a course's cohorts with their series,
enrollment counts, and `warnings` (`no_event_series`, `empty_event_series`,
`missing_session_positions`), then relink a cohort by series slug or id. `KEY`
is the cohort's external key (the `?cohort=` value).

```bash
uv run asl sprints course-cohorts ai-buildcamp
uv run asl sprints course-cohort-update ai-buildcamp 4 --event-series buildcamp-office-hours-cohort-4
uv run asl sprints course-cohort-update ai-buildcamp 4 --start-date 2026-09-14 --end-date 2026-11-09
```

### Course announcements for one cohort

Every course announcement targets one cohort. Its first publish emails that
cohort's active enrollments once, and nobody else. `create` always makes a
draft and sends nothing. `preview` is read-only: it prints the exact recipient
count and the cohort name, next to the whole-course count for comparison.
`publish` previews first and prints the count. It then refuses to run in
these cases:

- no `--cohort`/`--cohort-id` on a course with more than one cohort;
- a cohort that differs from the draft's stored one;
- an announcement that was already published or emailed;
- no `--yes`.

The publish request carries the previewed count, so the server refuses it
with `409 recipient_count_mismatch` if the audience changed in between.
`--cohort` takes the external key (`4`); `--cohort-id` takes the numeric id.

```bash
uv run asl sprints course-cohorts ai-buildcamp            # cohort keys and ids
uv run asl announcements list ai-buildcamp --format table
uv run asl announcements create ai-buildcamp --cohort 4 \
  --title "Feedback form" --body @feedback.md            # draft only
uv run asl announcements update ai-buildcamp 5 --body @feedback.md
uv run asl announcements preview ai-buildcamp 5           # count + cohort, sends nothing
uv run asl announcements publish ai-buildcamp 5 --cohort 4 --dry-run
uv run asl announcements publish ai-buildcamp 5 --cohort 4 --yes
```

`asl announcement ...` (singular) is an alias.

### Course coursework inventory

Count a course's legacy project attempts, submissions, peer reviews, pooled
batches and certificates (read-only). This is the baseline for moving projects
onto `community_base.coursework`.

```bash
uv run asl sprints course-coursework-inventory ai-buildcamp
```

### Course peer review state and assignments

Read back peer-review state (course numeric `course_id`, project state,
submission counts, assignment counts, completed reviews, and deadline) and
create round-robin peer review assignments (same behavior as Studio's "Create
review assignments" button: moves eligible dated attempts to `Peer reviewing`,
creates on-site notifications and queues the assignment emails as one bulk
notice per attempt, and is idempotent; re-running after every submission is
batched queues nothing new -- use the `backfill_peer_assignment_notices`
management command to re-queue a missed notice while the review window is open).

```bash
uv run asl sprints course-peer-reviews ai-buildcamp --cohort 4 --project attempt-1
uv run asl sprints course-peer-review-assign ai-buildcamp --cohort 4 --project attempt-1
```

### Recording a submission on a member's behalf

When a member sends their homework or project some other way (an email, a
Slack message), record it as their submission. It is scored exactly like the
member's own submit, marked "Recorded by staff" with your note (Studio shows
the badge), and logged in the audit log with your token. Homework open/closed
state is not checked, so late and retroactive submissions work; use
`--submitted-at` to backdate. An existing submission is refused unless
`--replace`; inspect it first with `asl homework show`. The show command returns
pretty JSON by default, compact JSON with `--format raw`, or one answer per row
with `--format table`. A project already in peer review is never replaced. The member is
not notified unless `--notify` (bell + `submission_recorded` email). Always try
`--dry-run` first: it validates, scores, and shows the result without writing.

```bash
# Find the homework slug and the question keys --answer takes
uv run asl homework list ai-buildcamp

# Inspect an existing submission before deciding whether to replace it
uv run asl homework show --as member@example.com \
  --course ai-buildcamp --homework week-2-homework --cohort 4
uv run asl homework show --as member@example.com --homework-id 7 --format table

# Preview, then record. @file / @- read an answer from a file or stdin
uv run asl homework submit --as member@example.com \
  --course ai-buildcamp --homework week-2-homework \
  --answer project-idea=@idea-from-email.txt --answer q-model=2 \
  --submitted-at 2026-09-01T09:30:00Z --note "Sent by email on 2026-09-01" \
  --dry-run
uv run asl homework submit --as member@example.com \
  --course ai-buildcamp --homework week-2-homework \
  --answer project-idea=@idea-from-email.txt --answer q-model=2 \
  --submitted-at 2026-09-01T09:30:00Z --note "Sent by email on 2026-09-01"

# Projects: --project is the dated attempt slug (omit for an undated course)
uv run asl homework submit-project --as member@example.com --course ai-buildcamp \
  --project attempt-1 --url https://github.com/member/invoice-bot \
  --description @idea-from-email.txt --note "Emailed project" --dry-run
```

Choice questions take the 1-based option index (`2`, or `1,3` for checkboxes)
or the exact option text. When the slug exists in several cohorts, the
member's own cohort is used, otherwise pass `--cohort`.

### Homework and project state: close, set-state

Close a homework to new submissions or set its state, like CMP: `open`,
`closed` or `scored` (codes `OP`/`CL`/`SC` work too). The value is applied
as is: no transition rules, no scoring, no emails. Project (capstone) attempts
take `closed`, `collecting_submissions`, `peer_reviewing` or `completed`. Only
a peer-reviewing project can be completed, and self-paced attempts have no
state. To start peer review with assignments and emails, use
`asl sprints course-peer-review-assign` instead.

```bash
# Homework ids come from `asl homework list`
uv run asl homework list ai-buildcamp
uv run asl homework close ai-buildcamp 7
uv run asl homework set-state ai-buildcamp 7 open

# Project attempt ids come from `asl sprints course-peer-reviews`
uv run asl sprints course-peer-reviews ai-buildcamp --cohort 4
uv run asl homework close-project ai-buildcamp 45
uv run asl homework set-project-state ai-buildcamp 45 completed
```

The response shows `previous_state`, `state` and `changed` (false when the
state was already set).

### Tier campaigns: count, inspect, schedule, send, test-send

Drafts are managed with `asl campaigns list|get|create|update`. Sending and
scheduling are deliberate staff actions (same as Studio > Campaigns):

```bash
uv run asl campaigns recipient-count --target-min-level main --target-tags-any sprint:may-2026
uv run asl campaigns recipient-count --campaign-id 42
uv run asl campaigns send 42 --dry-run           # count and tier filter; sends nothing
uv run asl campaigns recipients 42 --format table
uv run asl campaigns recipients 42 --json       # complete API response
uv run asl campaigns waves 42 --format table
uv run asl campaigns waves 42 --json            # complete API response
uv run asl campaigns schedule 42 --at "2026-11-05T10:00:00" --tz Europe/Berlin
uv run asl campaigns get 42                     # scheduled_at (UTC) + scheduled_timezone
uv run asl campaigns unschedule 42              # cancel a scheduled send (draft only)
uv run asl campaigns send 42 --yes              # immediate send; --yes skips the prompt
uv run asl campaigns test-send 42 --recipient you@example.com
uv run asl campaigns relay-proof 42 --dry-run    # validate CAMPAIGN_TEST_RECIPIENTS, print a signed key
uv run asl campaigns relay-proof 42 --confirm aishl-test-42-...   # queue to the internal list only
uv run asl campaigns relay-proof-stats 42 aishl-test-42-...       # Relay counters and timing fields
```

`recipient-count` accepts the same audience filter flags as campaign creation;
`--campaign-id` reads a saved campaign and counts its existing filters. The
send `--dry-run` path reads that campaign and calls only the aggregate count
endpoint. `recipients` and `waves` are read-only; `--json` preserves the full
API response and `--format table` shows the collection rows. A campaign without
monitored waves returns the API's clear 409 error.

`test-send` posts one explicit address to
`/api/campaigns/<id>/test-send` with `{"email": "..."}`. It sends one probe
email and never dispatches to the campaign audience.

`--at` is an ISO 8601 datetime in the future; a naive value (no UTC offset)
is interpreted in `--tz` (`--tz` is required then). Local times skipped by a
daylight-saving change are rejected; repeated local times require an explicit
UTC offset in `--at`. The server dispatches
scheduled drafts every minute, so a campaign scheduled at 10:00 goes out
within a minute of that time. The schedule is visible in Studio on the
campaign detail page with a cancel button. Scheduling or sending a
non-draft returns 409. Verify every campaign with `test-send` to your own
address before any real `send`.

`asl crm-export` follows the API's `limit`/`offset` pages sequentially and
prints one complete response envelope only after every page succeeds. The
`members` array and `count` cover all rows; `total` remains the API's matching
row count.

### Escape hatch

```bash
uv run asl raw GET /api/events -p status=upcoming
uv run asl raw POST /api/v1/settings/import --data '{"settings":{"SITE_BASE_URL":"https://aishippinglabs.com"}}'
```

## Command groups

`events`, `event-series`, `homework`, `users`, `sprints`, `plans`, `comments`, `contacts`, `content`, `tier-overrides`, `campaigns`, `integrations`, `sync`, `worker`, `triggers`, `onboarding`, `redirects`, `utm-campaigns`, `hosts`, `articles`, `tier-reconcile`, `ses-events`, `crm-export`, `cleanup-gates`, `openapi`, `raw`

### Incoming peer review scores (staff)

The existing `GET /api/courses/<course>/peer-reviews` remains counts-only by
default. Request `--details`, `--student` (email or full-name substring), or
`--submission` to include incoming reviews. Existing `--project` and `--cohort`
filters also constrain the submissions. Results contain 20 submissions per page;
use `--page` and inspect `pagination.total_pages` for additional matches.

```bash
asl sprints course-peer-reviews ai-buildcamp --project attempt-1 --student 'George Cosmin Taschina' --format json
# Narrow a returned match to its exact submission ID:
asl sprints course-peer-reviews ai-buildcamp --project attempt-1 --submission 42 --format json
```

Each submission includes staff reviewer identities, completion status, criterion
points/max, selected option text, and overall feedback. Criterion `feedback` is
`null` because criterion comments are not stored. The `preliminary_score` takes
exact medians per criterion over valid completed reviews and sums them, without
rounding. Pending drafts are excluded; no completed reviews or no structured
criteria gives `total: null`. `passing_score` is the threshold;
`meets_pass_threshold` is provisional and does not award a pass or certificate.
