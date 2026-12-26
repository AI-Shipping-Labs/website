# Meta conversion measurement

Measurement covers the public AI Buildcamp and AI Hero course landing routes, first verified ASL account signups, and proven paid Maven Buildcamp Cohort 5 enrollments. Purchase processing uses a separate daily paid-roster import and requires an authorized source mapping. [Maven paid roster operations](meta-paid-roster.md)

## Activate and stop measurement

1. Obtain the operator's explicit approval for the basis used for the integration and publish the approved policy from [#2184](https://github.com/AI-Shipping-Labs/website/issues/2184). The live mode supports the documented legitimate-interests basis with staff-processed objections. An approved consent basis requires a separate affirmative Meta choice flow before live activation. The existing Analytics grant is never treated as consent for Meta. An explicit Analytics denial on the request also prevents Meta collection and emission.
2. Enter the newly approved dataset ID and its scoped CAPI token in Studio Settings → Analytics. Verify the dataset belongs to the intended account before storing the credentials.
3. Review the site and roster controls with synthetic data. Switch to live mode only when the policy, approved basis, approved dataset, and verification prerequisites are satisfied. Leave Purchase disabled until the positive-payment, enrollment identifier, cohort and timezone-qualified timestamp mapping has been verified against actual Maven records.
4. To stop traffic, disable `META_CONVERSIONS_ENABLED`. The first-party measurement frame and CAPI worker check current configuration before emitting. To stop only Purchase dispatch, disable `META_PURCHASE_ENABLED`. Resume with the same dataset to retry still-eligible events. Pending attempts tied to a different dataset fail closed.

The browser frame runs from the first-party site with no referrer and a fixed, query-free URL. Automatic Pixel configuration is disabled. Page events run only in the two allowed course landings. Registration emits only after a real account completion, using the same opaque ID as CAPI. The registration click and browser identifiers are kept on a user-linked record. A verification token stays on its private, no-referrer request.

## Verify with synthetic data

- Use local or isolated dev, never production. Set a synthetic numeric dataset ID, set mode to `intercepted`, and enable the gate. The browser only requests the same-origin `/accounts/meta-intercept-sdk.js` placeholder. Fulfill this request in the browser lab and intercept all other outbound requests. No SDK downloads by default in intercepted mode.
- Authorize only the synthetic browser with a short-lived `aslab_meta_intercept` cookie. In a Django shell use `get_cookie_signer(salt="aslab_meta_interceptaslab.meta.synthetic-browser").sign("synthetic")` from `django.core.signing`. Use a host-only browser cookie and expire it after the run. The signature is scoped to the deployment.
- Mock the HTTP boundary to inspect the exact CAPI JSON, token header handling, retries, and shared event ID. The isolated dev worker returns a simulated acknowledgement with no Meta HTTP request. This verifies app behavior without putting synthetic rows in Events Manager.
- To verify Test Events after live activation has been separately approved, use the code shown in Events Manager. The code only annotates server events and does not authorize delivery. [Meta Test Events documentation](https://developers.facebook.com/docs/marketing-api/conversions-api/using-the-api/)

## Objections and retries

After verifying the request, use `uv run python manage.py suppress_meta_measurement` and supply the address on standard input. The command records keyed email digests for the primary and known aliases, or for the supplied address when no account matches. It deletes stored Meta attribution and current matching roster candidates, and suppresses queued sends. Account erasure uses the same suppression before cascading the user-linked records. Keyed digests remain only to prevent a subsequent import from rematching that address. Keep the suppression key material intact across ordinary service restarts.

The `meta-complete-registration-retry` job retries pending account events with the same event ID and reports aggregate outcomes in task history. It stops retrying after 47 hours, within Meta's documented 48-hour browser/server deduplication window. Review successful, failed, blocked, suppressed and expired totals. The roster job records its results independently. [Meta event parameters](https://developers.facebook.com/docs/marketing-api/conversions-api/parameters/v25.0)

## Settings

### `META_CONVERSIONS_ENABLED`

Master switch, off by default.

### `META_CONVERSIONS_MODE`

Blank is disabled. `intercepted` authorizes only the isolated dev workflow or loopback. `live` requires the production deployment and the policy and basis gates.

### `META_DATASET_ID`

Operator-approved numeric dataset ID with no default.

### `META_POLICY_PUBLISHED`

Attests publication of the approved policy in #2184.

### `META_APPROVED_BASIS`

Blank fails closed. Set `legitimate-interests` only after approval and documentation of that basis.

### `META_CAPI_ACCESS_TOKEN`

Secret server-only token. Enter via Studio Settings. Keep it out of tickets, shell arguments and screenshots.

### `META_TEST_EVENT_CODE`

Optional secret Test Events code used in the authenticated CAPI payload for an approved live verification.

### `META_PURCHASE_ENABLED`

Separate default-off switch for the paid Cohort 5 sweep.

### `META_PURCHASE_ACTIVATED_AT`

Timezone-bearing ISO 8601 lower bound on enrollment time. Prevents tracking enrollments that occurred before activation.
