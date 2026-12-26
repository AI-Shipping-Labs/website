# Meta Purchase from the Buildcamp paid roster

The Purchase job checks the latest Maven Buildcamp `from-rag-to-agents` cohort
`5` snapshot hourly at :10 UTC. Refresh the snapshot from authoritative records
at least daily and after a known refund or cancellation. The application
expires snapshots 36 hours after their source timestamp.

## Prepare a normalized snapshot

Use the staff-accessible Maven Cohort 5 roster and official payment records.
Verify the live mapping for the cohort key, a stable enrollment ID, a usable
enrollment email, the actual timezone-bearing enrollment time, the current
enrollment state, and positive settled payment for that enrollment. A Maven
`payment.success` event may be used as evidence when it can be joined to the
same enrollment and reconciled with current refunds and cancellations.
[Maven webhooks](https://help.maven.com/en/articles/5597266-webhooks-api-integrations)
· [Maven student CRM exports](https://help.maven.com/en/articles/6069488-your-student-crm)

ASL tags, CRM exports, and `user_cohort.enrolled` events establish cohort
membership. Payment confirmation must come from Maven. Access to genuine
paid Cohort 5 records and their exact field mapping are production activation
checks. There is currently no verified connected feed that supplies them.

Normalize the complete current snapshot to UTF-8 CSV using these columns.
Keep source files in authorized staff storage.

| Column | Accepted values |
| --- | --- |
| `course_key` | `from-rag-to-agents` |
| `cohort_key` | `5` |
| `enrollment_id` | Stable, non-email Maven enrollment identifier. Keep it identical across imports and updates. |
| `email` | Enrollment email from the verified source. |
| `enrolled_at` | Actual enrollment date and time with offset, e.g. `2027-01-03T11:20:00-05:00`. |
| `enrollment_status` | `enrolled`, `cancelled`, or `unconfirmed`. |
| `payment_status` | `paid`, `free`, `comp`, `fully_refunded`, or `unconfirmed`. |
| `payment_reference` | Stable reference to the positive payment verified for this enrollment. Required for an enrolled and paid row. |
| `net_paid_amount` | Current amount paid after refunds, in decimal currency units without a symbol or separators. Must be strictly positive for an enrolled and paid row. |

Enrollment IDs and payment references accept up to 128 ASCII letters, digits,
periods, underscores, colons, or hyphens. Use verified enrollment-specific
references and exclude card data. A header-only CSV represents a verified
empty Cohort 5 snapshot. Rows from other course/cohort pairs are excluded.
A file containing only out-of-scope rows, contradictory identities, or missing
evidence for any row presented as paid is invalid.

## Validate and import

From an authenticated operator shell with access to the target application's
database, use `import_meta_paid_roster`. Set `--captured-at` to the actual time of
the source snapshot, including its timezone. Supply a protected CSV file path
or `-` for stdin. The command emits aggregate counts.

```bash
uv run python manage.py import_meta_paid_roster verified-roster.csv --captured-at 2027-01-03T17:00:00Z --check
uv run python manage.py import_meta_paid_roster verified-roster.csv --captured-at 2027-01-03T17:00:00Z
```

The example timestamp is synthetic. `--check` validates the format without
updating the source. Importing an invalid current snapshot marks the source
unusable and clears its pending rows. An older snapshot cannot replace a newer
one. Accepted purchases stay in the delivery ledger when records are removed or
re-imported.

## Verification and activation

Use synthetic rows on local or dev with the shared Meta integration in
`intercepted` mode with a synthetic `META_DATASET_ID`. Set
`META_PURCHASE_ENABLED` and provide an explicit timezone-bearing
`META_PURCHASE_ACTIVATED_AT` before the synthetic enrollment time. Import a paid
row, a comp, a refunded seat, and a wrong-cohort row.
Wait for the hourly job or enqueue one immediately from the authenticated dev
shell. Check its `intercepted` count on the Worker page, then repeat the import
and run to verify `already_intercepted`. The intercepted record is independent
of live acceptance.

```bash
uv run python manage.py shell -c 'from jobs.tasks import async_task; async_task("integrations.meta.roster.reconcile_meta_purchases", task_name="meta-buildcamp-purchase-reconciliation")'
```

Before live activation, confirm the authorization and policy publication in
[#2184](https://github.com/AI-Shipping-Labs/website/issues/2184), the approved
privacy controls, the intended dataset and live CAPI configuration, and the
mapping against genuine paid Maven records. Confirm the latest source is
fresh, set `META_PURCHASE_ACTIVATED_AT` to the agreed start time including its
timezone, and then enable `META_PURCHASE_ENABLED`. The defaults prevent
Purchase delivery. The job skips enrollments earlier than the recorded
activation timestamp.

The job sends the enrollment time, standard USD 1799 value, hashed
enrollment email, and eligible ASL account match fields. The provider
payload identifies the third-party Maven checkout with `action_source=other`.
The unmapped source data and actual paid amount stay out of the payload.
[Meta server event parameters](https://developers.facebook.com/documentation/ads-commerce/conversions-api/parameters/server-event)

## Monitor and stop

On the Worker page, open the recent `meta-buildcamp-purchase-reconciliation`
task. Its result shows `source_status` even while delivery is blocked.

| Result | Operator action |
| --- | --- |
| `no_source`, `invalid_source`, `stale_source` | Obtain a complete source snapshot, validate it, and re-import with the actual verification time. |
| `blocked` | Check the reported configuration reason. If the source changed during dispatch, confirm its current status and let the next run check it. |
| `dataset_changed` | An attempted Purchase is bound to the dataset used on its first live attempt. Reconcile acceptance against the original dataset before taking any out-of-band action. |
| `sent`, `no_new_eligible` | Review the aggregate outcome for the run. |
| `failed` | Inspect aggregate counters. An ambiguous response is retried using the same event ID while the source stays current. |
| `retry_expired` | The automatic retry window has closed. Reconcile acceptance before taking any out-of-band action. |
| `event_too_old` | The enrollment is outside Meta's event-time window. Review source freshness and enrollment timestamp mapping. |

Turn off `META_PURCHASE_ENABLED` to stop Purchase delivery, or turn off
`META_CONVERSIONS_ENABLED` to stop Meta measurement entirely. An in-flight
request may already have reached Meta. Keep the original activation timestamp
and ledger when restoring delivery.
