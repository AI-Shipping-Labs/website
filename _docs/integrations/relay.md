# Relay email

Relay is the sole owner of outbound email source, layout rendering, immutable
template versions, and provider delivery. The website supplies recipient
context, consent decisions, idempotency keys, and audit relationships.

Configure `RELAY_BASE_URL` and `RELAY_API_KEY` as process environment secrets.
Production startup checks fail when either is missing. Operators edit Relay
templates in Studio at `/studio/email-templates/`; the list, draft save,
publish, version history, and preview actions call Relay directly and have no
local source or rendering fallback.

All 61 named website templates and `campaign-broadcast` are pinned to immutable
version 2 in `email_app/relay_versions.py`. `raw_transactional` remains a
read-only version-1 compatibility template. Published Markdown templates use
`markdown_layout_context=true`, which lets Relay render the validated
`footer_note`, `verify_email_url`, and `unsubscribe_url` values and produce the
matching plaintext part.

## RELAY_TRANSACTIONAL_FROM_EMAIL

Sender for required account and service email. It must match a sender
registered in Relay. The default is `noreply@aishippinglabs.com`.

## RELAY_PROMOTIONAL_FROM_EMAIL

Sender for campaigns, newsletters, and marketing email. It must match a sender
registered in Relay. The default is `content@aishippinglabs.com`.

## RELAY_CALENDAR_FROM_EMAIL

Sender and iCalendar `ORGANIZER` for event calendar invites (registration,
series, reschedule, cancellation, calendar feed). Defaults to
`AI Shipping Labs <content@aishippinglabs.com>`. The local part must be a sender
id registered for the Relay client (`content`). Do not use `alexey@`: it is not
a Relay sender and invites must come from content@ (decision 2026-11-02). If Relay returns the specific
`from_email=not_configured` validation error, event-registration sends retry
once with the configured promotional sender and the same idempotency key. Other
Relay errors are not retried. Avoid `noreply@`: Gmail only auto-adds invites
from senders the invitee has interacted with.

## Calendar sender incident, 2026-11-01

Website commit `b54f14bba` changed the default calendar sender to
`Alexey Grigorev <alexey@aishippinglabs.com>`, which Relay resolves as sender
id `alexey`. Relay production client 4 (`aisl-website`) had only the sender IDs
`noreply`, `content`, and `welcome`; `alexey` was absent. Relay rejected the
request with HTTP 400:

```json
{"error":{"code":"validation_error","fields":{"from_email":"not_configured"}}}
```

The failure matched four production `POST /api/transactional/send` 400 log
entries at 03:05 UTC and a read-only `dry_run=true` replay of all five failed
registrations. The affected registrations were 2064–2068 for events 67, 68,
69, and 70. No messages were accepted between 2026-10-31 16:23 UTC and the
incident investigation. Separate Relay 404 responses for `template_not_found`
were not the cause of these registration failures.

Commit `6b5c2a92a` added the narrow fallback: when Relay returns that exact
400 field error for a calendar sender, the website retries once using `content`
and the same idempotency key. A warning is logged and the Relay health summary
reports the fallback for up to 24 hours. Once Relay registers `alexey`, the
preferred sender succeeds and the fallback is not used.

Before promoting a release, run the sender contract preflight with the target
environment's Relay credentials:

```bash
uv run python manage.py check_relay_health --check-ready --check-senders --json
```

The preflight reads the authenticated Relay client sender policy from
`GET /api/client/senders` and fails if any sender ID selected by this website
is missing. It does not change Relay configuration.

For the five failed registrations, the prepared retry command defaults to a
network-free dry run and reuses the event-registration idempotency keys:

```bash
uv run python manage.py retry_incident_event_registration_emails
```

Only run with `--send --approval-note "resend approved by Alexey"` after that
exact approval note has been added to intake `ca96488a`. The command is limited
to registrations 2064–2068, skips already accepted deliveries, and refuses any
record whose registration, delivery state, or event-registration key differs
from the incident record.

## RELAY_WELCOME_FROM_EMAIL

Sender for welcome email types. Welcome messages remain transactional. The
default is `welcome@aishippinglabs.com`.

## RELAY_WELCOME_REPLY_TO_EMAIL

Optional monitored Reply-To mailbox for welcome messages. Blank omits the
header. The default is `welcome@aishippinglabs.com`.

## RELAY_UNSUBSCRIBE_EMAIL

Optional mailto address added beside the HTTPS one-click unsubscribe URL in
campaign `List-Unsubscribe` headers.

## EMAIL_BATCH_SIZE

Number of recipients in each campaign task. Invalid or non-positive values
fall back to 200.

## CAMPAIGN_DELIVERY_MAX_ATTEMPTS

Maximum attempts for a definitively failed campaign delivery. Ambiguous Relay
outcomes are not automatically retried.

## CAMPAIGN_BATCH_INTERVAL_SECONDS

Requested spacing between scheduled campaign batches. The effective interval
is at least 300 seconds and at least the configured batch size multiplied by
the 1.5-second per-send delay. Lower values, including zero, are clamped to
that minimum. The initial fan-out and automatic recovery use the same spacing.

## CAMPAIGN_TEST_RECIPIENTS

Optional exact addresses suggested in the campaign test-send form. The explicit
`queue_relay_test_campaign <campaign_id> --dry-run` command can also use this
setting for a native Relay bulk tracking proof. Review its campaign key, count,
and domain counts, then pass that exact key to `--confirm`. The command refuses
an empty or invalid list, fewer than 200 or more than 500 unique addresses,
and any address outside
`aishippinglabs.com`, `datatalks.club`, `dtcdev.click` or their subdomains, or
reserved test domains (`.test`, `.example`, `.invalid`, `.localhost`). It uses a fresh Relay campaign
and recipient-list key, never resolves the campaign's normal audience, and
prints no recipient addresses. Relay's preflight and queue counts must exactly
match the configured list. Leave blank to disable the bulk proof path.

The same proof is available to staff tokens through the API, and through
`asl campaigns relay-proof` and `asl campaigns relay-proof-stats`:

| Route | Purpose |
|-------|---------|
| `POST /api/campaigns/<id>/relay-proof/dry-run` | Validate the list and return the signed key. No Relay call. |
| `POST /api/campaigns/<id>/relay-proof/confirm` | Queue the proof with `{"campaign_key": "..."}`. |
| `GET /api/campaigns/<id>/relay-proof/<campaign_key>` | Read an allowlist of Relay's counters and timing fields. |

Confirm also marks every list member verified through Relay's contacts
upsert: the dispatch-time suppression recheck skips unverified contacts even
for `allow_unverified` campaigns, so an unverified proof list would queue
successfully and silently send to nobody.

The stats route accepts only `aishl-test-<id>-...` keys for that campaign. It
does not recheck the signature, because a list change after sending must not
make a sent proof unreadable. Test sends have no local row, so the stall
watchdog does not cover them; watch them through the stats route.

Relay has no start timestamp, so msg/s is computed by the reader:

- `created_at` is set by the `PUT`, after the recipient list upload and before
  recount and queue.
- `sent_at` is set once when no recipient is unfinished, and only when
  `sent_count > 0`. It is null while sending.
- Finished rate: `sent_count / (sent_at - created_at)`. This is a lower bound,
  because it includes time before the first send.
- In-progress rate: `sent_count / (updated_at - created_at)`, valid only while
  `status` is `sending`.

## AIHERO_SEQUENCE_PILOT_EMAIL

Set this override in Studio under Email (Relay) to the pilot member's primary account email.
The pilot accepts one valid address. Clearing the override removes the pilot exception to the rollout setting.

An eligible pilot member's new AI Hero enrollment schedules eight daily emails. The first is due
immediately, and delivery waits for email confirmation. For a member with an older active AI Hero
enrollment, call `POST /api/aihero-sequence/pilot-start` with `{"recipient": "<pilot email>"}`.
This action requires a confirmed address and a newsletter subscription. A repeated request returns
the original schedule.

The published `campaign-broadcast` v2 template renders the subject and Markdown body. Mail clients
generate their inbox preview snippets from the rendered message.

Read the schedule with `GET /api/aihero-sequence/schedule?recipient=<email>`. Both endpoints
require a staff API token. The schedule can be read for any learner when rollout is enabled.
`scheduled_at` is the nominal due time for each day, and `next_at` is
the next dispatch time after consent checks and delivery pacing. The schedule shows the Relay ID
when Relay accepts the message.

## AIHERO_SEQUENCE_ROLLOUT_ENABLED

Enable this setting in Studio under Email (Relay) to start the approved sequence for new
manual AI Hero course enrollments and skip the generic welcome for accounts created from
AI Hero. Day 1 is due at enrollment, and the worker sends subsequent steps at least 24
hours apart. An active enrollment, verified address and newsletter subscription are required
for delivery. Disabling rollout stops non-pilot runs as the worker encounters them.

For a verified-audience broadcast to past AI Hero starters, include this exact Markdown link
in the ASL campaign body.

```markdown
[Get the AI Hero emails](https://aishippinglabs.com/courses/aihero/reactivate)
```

ASL appends `?token=<signed-token>` per recipient when building Relay’s campaign snapshot.
Studio test sends to an existing subscriber also personalize the link. Links expire 30 days
after generation and are tied to the recipient’s current primary account address.
Opening the URL shows a confirmation. Selecting **Start from Day 1** starts the schedule
for eligible active learners who have never had an AI Hero sequence run. Everyone sees
the same confirmation result. Existing runs, including completed, stopped and pilot runs,
keep their original schedule.

For an individual learner, staff can issue the same link with
`POST /api/aihero-sequence/reactivation-link` and `{"recipient": "<primary email>"}`.

## RELAY_CAMPAIGN_STALL_TIMEOUT_MINUTES

Minutes a native Relay campaign may go without progress before the
`relay-campaign-watchdog` job (every 5 minutes) marks it `Needs attention`.
Default 30; invalid, zero, or negative overrides use 30. Any increase in Relay's
total `sent_count` restarts the clock, and retries of the same Relay key do not.
A send paused at Relay never times out, and a Relay-reported `failed` or
`cancelled` is raised immediately. Attention clears by itself when Relay reports
all keys `sent` or `sent_count` rises.

A partly sent campaign with pending recipients also raises a `stuck partial
send` alert after this timeout. Recipients in monitored waves that are not
released yet are waiting for an operator and do not count. Releasing a wave
restarts the clock.

The watchdog sends one attention alert per stalled Relay key and retries on the
next run if no route accepted it. Relay failure alerts post to the staff Slack
channel first, so they still arrive while Relay itself is failing; the email to
`dev@dtcdev.click` is the fallback for when Slack is disabled, unconfigured, or
rejects the post. Other Relay failure alerts have a 60-minute cooldown per
campaign and operation.

## RECORDING_AVAILABLE_SUBJECT_TEMPLATE

Subject prefilled into an operator-reviewed recording campaign draft.
`{event_title}` is replaced with the event title.

## RECORDING_AVAILABLE_BODY_TEMPLATE

Markdown body prefilled into an operator-reviewed recording campaign draft.
`{event_title}` and `{recording_url}` are replaced before the draft opens.

## Migration from legacy sender keys

Migration `integrations.0035_rename_relay_sender_settings` copies effective
non-empty `SES_*` sender values to their `RELAY_*` equivalents while preserving
existing neutral overrides. A general `SES_FROM_EMAIL` value fills each
missing From-address setting. The guarded email migration removes the legacy
rows only after confirming there are no unpublished local template overrides,
so a failed deploy can still roll back to code that reads the old keys.

## Verified contacts for normal campaigns

Relay's dispatch-time suppression recheck skips contacts that are unverified
at Relay, and list upsert creates unverified contacts. `queue_native_campaign`
therefore marks every locally `email_verified` recipient verified through
`POST /api/contacts` before creating the Relay campaign, and aborts the queue
(alerting staff) if any call fails. Without this, campaign 18 preflighted with
47 recipients and 1335 skipped of 1382.

## Campaign CTA button markup

Campaign bodies are Markdown rendered by Relay with `attr_list` enabled. To
render a link as a visible CTA button instead of an underlined text link,
append `{: .email-btn }` after the Markdown link:

```markdown
[Join the launch stream](https://luma.com/xey7h50c){: .email-btn }
[Apply for free](https://example.com/apply){: .email-btn }
```

`email_app.services.email_buttons.prepare_campaign_body_markdown` applies
inline button styling (`display:inline-block`, `#6b8e23` background, `#ffffff`
text, padding, rounded corners) and container image sizing at render time for
Studio preview, test sends, and campaign submission without mutating the stored
Markdown. Standard Markdown links without `.email-btn` stay underlined text
links, and `class="email-btn"` is allowed on `<a>` in `content.utils.markdown.sanitize_html`.

## Stopping and resuming partial campaigns (pending-only)

If a native Relay campaign stalls or needs to be halted mid-send, stop the active Relay wave(s) and reconcile the local delivery ledger first:

```bash
uv run asl campaigns stop <campaign_id> --yes
```

This calls `POST /api/campaigns/<id>/stop`, which halts any `queued`/`snapshotting`/`sending` Relay waves via Relay's `POST /api/campaigns/{external_key}/stop`, syncs Relay's `sent_count`, marks confirmed deliveries `sent`, and reverts any unconfirmed deliveries back to `pending`.

When ready to send ONLY to the remaining `pending` recipients (never re-sending to anyone already confirmed `sent` in Relay):

```bash
uv run asl campaigns resume <campaign_id> --yes
```

This calls `POST /api/campaigns/<id>/resume`, which reconciles against all prior Relay keys on the campaign and queues only `pending` deliveries under a fresh `aishl-campaign-<id>-resume-N` key.
