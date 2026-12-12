# Recording pipeline: operator post-deploy checks

Names only; never paste secret values into tickets.

## 1. Stage-2 Hub config (values by name)

- `RECORDING_PREPARATION_HUB_URL`: `https://hub.dtcdev.click/webhooks/<route UUID>` of the
  Hub inbound webhook route that runs the workshop-preparation job. Must be https, no
  userinfo, no query string.
- `RECORDING_PREPARATION_HUB_TOKEN`: that route's producer secret, sent as `X-Webhook-Token`.
- Set both in Studio integration settings (secret setting for the token). Whether a Hub2
  inbound route exists for this job is NOT verified by the repo; the operator must confirm
  the route before setting the URL.
- Misconfiguration is loud: `dispatch_preparation` posts a staff Slack alert (dev mailbox
  fallback) "Recording workshop preparation cannot start" the first time the URL/token is
  missing, once per distinct error, retrying the alert if no route accepts it.

## 2. Live Relay template `event_recording_ready` (AC4/AC11)

The code context (`events/services/recording_ready_context.py`) already gives every state
its own next-step line in `{{ publish_copy }}`. Edit the live template (staff API
`PUT /api/email-templates/event_recording_ready`, then publish) so the `else`-branch of
`is_available_to_watch` no longer contains the static line
"Next step: review the recording in Studio, publish it when it is ready for members..."
and renders only `{{ publish_state }}` and `{{ publish_copy }}`. Verify with
`POST /api/email-templates/event_recording_ready/preview` using no-send fixtures for the
three states (published+workshop, published only, unpublished): none may say both
"published" and "publish when ready".

## 3. Event 73 (Memory, 14 Dec 13:00Z) verification, read-only

1. After the Zoom recording is available: read `Event.recording_zoom_available_at`.
2. Read the S3 upload time (`recording_upload_status == uploaded`, upload task finish time).
3. Read `EmailLog` rows with template `event_recording_ready` for the event: exactly one per
   recipient, timestamp within the documented stage-1 bound of `recording_zoom_available_at`.
4. Check `RecordingPreparation` for the event: `started_at - ready_at <= 5 min`,
   `finished_at - ready_at <= 60 min`, artifacts present, processing-started email once.
5. Confirm no "Recording workshop ... stalled/cannot start" alert fired, or that it fired
   on the real breach.
