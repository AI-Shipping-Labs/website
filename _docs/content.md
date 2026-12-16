# Content Sync and Authoring

How content is structured, synced, and gated. Companion to `setup.md` (which covers GitHub App credentials and infrastructure).

## Architecture

Content lives in GitHub repos. Each repo is registered as a `ContentSource` row. A push to a registered repo triggers a webhook at `/api/webhooks/github` which enqueues a background sync job. The sync clones (or pulls) the repo, walks the cloned repo tree, parses YAML/markdown frontmatter, uploads images to S3 (rewriting relative paths to the CDN), and upserts rows into the relevant content models. Each file is dispatched by filename, frontmatter, and location — there is no per-type sub-path configuration.

Webhook deliveries are idempotent: the handler claims each `X-GitHub-Delivery` id in `WebhookLog.deduplication_key` after signature verification, so a GitHub retry or manual redelivery returns `{"status": "duplicate"}` without enqueueing a second sync. See `_docs/integrations/github.md` ("Webhook delivery idempotency") for the full contract.

Manual sync: `uv run python manage.py sync_content` (all sources) or `uv run python manage.py sync_content --from-disk <path>` (local clone, useful for previewing changes before they land in GitHub).

Sync code: `community_base.content_sync` drives the sync. Site-specific parsers live in `content/sync_parsers/families/` and register through `content/sync_parsers/__init__.py`. `integrations/services/content_sync.py` connects the site to the package engine; `integrations/services/github.py` preserves the historical import path and queued task name.

## ContentSource

Database-backed. One row per repo (`repo_name` is `unique=True`). The sync walker walks the cloned repo tree and dispatches per file by filename, frontmatter, and location, so there is no per-type or per-sub-path row (issue #310).

| Field | Purpose |
|-------|---------|
| `repo_name` | e.g. `AI-Shipping-Labs/content`. Unique — one row per repo. |
| `is_private` | If true, sync uses the GitHub App token. Public repos clone over HTTPS without auth. |
| `webhook_secret` | Required (enforced by `clean()`); validates incoming GitHub webhook signatures. |
| `max_files` | Safety cap on how many files a single sync run will process. |

The model also carries sync-bookkeeping fields (`last_synced_at`, `last_sync_status`, `last_synced_commit`, `sync_locked_at`, etc.) used to skip no-op syncs and serialise concurrent runs.

Register sources in Studio at `/studio/sync/sources/new`, import a source configuration through Studio, or edit `integrations/management/commands/seed_content_sources.py` and re-run it.

## Authentication

One GitHub App services all content repos. Credentials and installation scope are documented in `setup.md` under "GitHub App (content sync)". The recommended scope is "All repositories" so any new repo in the org becomes syncable without admin clicks.

Verify the App can reach a specific repo with the snippet in `setup.md`.

## Content types

All content carries a `content_id` (UUID or stable slug) used as the upsert key. Most types also carry `required_level` for tier gating, `tags`, and a date field. Beyond that the schema varies by type.

### Course (3-level: course → module → unit)

Three-level hierarchy. Each course is a top-level directory in the repo (identified by its `course.yaml`). Each module is a subdirectory of the course. Each unit is a markdown file inside a module.

```yaml
# courses/<course-slug>/course.yaml
content_id: <UUID>
slug: aihero
title: 'AI Hero: 7-Day AI Agents Crash-Course'
description: ...
instructor_name: Alexey Grigorev
instructor_bio: ...
required_level: 0                # 0=open, 10=basic, 20=main, 30=premium
default_unit_access: registered  # optional; default access for every unit
discussion_url: ...
tags: [ai-agents, rag]
testimonials:
  - quote: ...
    name: ...
    role: ...
    source_url: ...
```

```yaml
# courses/<slug>/<module-dir>/module.yaml
content_id: <UUID>
sort_order: 5
title: 'Day 5: Offline Evaluation and Testing'
```

```markdown
<!-- courses/<slug>/<module>/<NN>-unit.md -->
---
content_id: <UUID>
sort_order: 2
title: Logging
video_url: https://www.youtube.com/embed/...   # optional
access: open                                   # optional, per-unit override
is_preview: true                               # legacy alias for `access: open`
---
markdown body
```

Course directory naming convention: numeric prefix (e.g. `01-intro`) determines `sort_order` if `module.yaml` doesn't override it.

#### Project evaluation criteria

Define reusable, course-scoped sets in `course.yaml` under `project_criteria_sets`. Put one `criteria_set` slug in each attempt that uses a named set. Several attempts can use the same slug.

```yaml
project_criteria_sets:
  research:
    title: Research
    criteria:
      - id: hypothesis
        title: Research hypothesis
        options:
          - {points: 0, text: Missing}
          - {points: 4, text: Testable and clearly stated}
```

In the existing `projects` entry for a Research attempt, add `criteria_set: research` alongside its title, module, cohort and dates. Existing `project_criteria` defaults and attempt-level inline `criteria` remain supported. An attempt can declare either inline criteria or a named set. If you select a set for an attempt in Studio, future imports keep that choice and continue updating the title, dates, and other source fields. Create a new slug for a revised set so previous attempts keep their scoring options.

#### Default unit access

`required_level` controls course-wide gating: the course catalog tier badge, the course detail page CTA, the individual-purchase button, and the discussion link visibility. Use it to mark a course as a paid perk.

`default_unit_access` controls per-lesson gating: the access wall the visitor hits when they click into a unit. When unset, units inherit `required_level` (legacy behavior). Use it to decouple "what tier markets this course" from "who can read the lessons".

Accepted values for `default_unit_access` and unit-level `access:` (case-insensitive): `open`, `registered`, `basic`, `main`, `premium`. Raw integers (`0`, `5`, `10`, `20`, `30`) are also accepted.

| Use case                                                                | `required_level` | `default_unit_access` | Per-unit `access:` |
|-------------------------------------------------------------------------|------------------|-----------------------|--------------------|
| Fully open course (everything readable, no sign-in required)            | `0`              | (omit)                | (omit)             |
| Free with sign-in (any logged-in user reads lessons)                    | `0`              | `registered`          | (omit)             |
| Sign-in walled with one anonymous teaser (e.g. unit 1)                  | `0`              | `registered`          | `open` on unit 1   |
| Paid course, no anonymous access                                        | `10` / `20` / `30` | (omit)              | (omit)             |
| Paid course with one free intro lesson                                  | `10` / `20` / `30` | (omit)              | `open` on unit 1   |
| Paid course (catalog) with sign-in-walled lessons (members-only access) | `10` / `20` / `30` | `registered`        | (omit)             |

`is_preview: true` on a unit stays supported as a legacy alias for `access: open`. When both are set, `access:` wins and the sync log records an info-level note suggesting authors drop the redundant key.

### Article / Blog post

`blog/<slug>.md`. One file per article.

```markdown
---
content_id: <UUID>
title: AI Engineer Learning Path
author: Alexey Grigorev
date: '2025-12-15'
description: ...
tags: [...]
event_slug: mock-interviews-for-ai-engineering-roles  # optional source event
data: {...}        # optional structured payload for rich pages
---
markdown body
```

Article publish state is controlled by one optional frontmatter field:
`status`.

Supported article states:

| Frontmatter | Result |
|-------------|--------|
| `status` omitted | Published |
| `status: published` | Published |
| `status: draft` | Draft/unpublished |

Draft example:

```markdown
---
content_id: <UUID>
title: Draft AI Engineering Notes
author: Alexey Grigorev
date: '2026-07-03'
status: draft
---
draft body
```

Implicit published example, with `status` omitted:

```markdown
---
content_id: <UUID>
title: Published AI Engineering Notes
author: Alexey Grigorev
date: '2026-07-03'
---
published body
```

#### Source event attribution

An article produced from a live session can declare one existing Event with
either `event_id` or `event_slug` at the top level of its frontmatter:

```yaml
event_slug: mock-interviews-for-ai-engineering-roles
```

Use `event_slug` for portable, human-readable links to Studio-authored events.
The known rollout above links article content id
`2f8d02cb-ad72-4923-bb9e-a7b5592776ac` to the Studio event without relying on
an environment-specific database id. `event_id` is also supported when the
database id is deliberately known. If both keys are present, `event_id` takes
precedence.

Resolution is explicit: sync never guesses from an article title or date. A
blank, malformed, or unresolved supplied reference records an error naming the
source file and reference, and skips that article so its last-known-good row
and source-event link remain unchanged. Removing both keys explicitly clears a
previous link on the next successful sync. Repeating the same reference is
idempotent and only assigns the article foreign key; it never changes Event
ownership, scheduling, registration, recording, source metadata, or Workshop
links.

Explicit published example:

```markdown
---
content_id: <UUID>
title: Published AI Engineering Notes
author: Alexey Grigorev
date: '2026-07-03'
status: published
---
published body
```

Do not use `published: false` or `published: true` for synced article state.
Those keys are not article authoring syntax. Use `status: draft` for drafts,
or omit `status` for the default published state.

To test a draft locally before pushing the content repo, run:

```bash
uv run python manage.py sync_content --from-disk <content-repo-path>
```

Article markdown can include trusted content-repo HTML snippets with
`<!-- include:PATH -->`. During sync the snippet is rendered with the article
frontmatter payload available as `data`, then stored in `Article.content_html`.

Path resolution is explicit:

- `<!-- include:widgets/name.html -->` resolves from the content repo root,
  for shared article snippets such as `widgets/learning_stages.html`.
- Other include paths resolve relative to the article source file directory.

Shared article snippets should read structured frontmatter as `{{ data.KEY }}`,
for example `{{ data.learning_stages }}` or `{{ data.skill_categories }}`.
The legacy `<!-- widget:... -->` marker is not supported.

### Project

`projects/<slug>.md`. One file per project showcase.

```markdown
---
content_id: <UUID>
title: Habit Builder Agent
author: Vancesca Dinh
date: '2025-12-15'
description: ...
difficulty: advanced
tags: [agents, RAG, ...]
---
markdown body with images
```

### Event

`events/<slug>.yaml`. One file per event. Optional `recap_file:` points at a
markdown file in the same content repo and renders it on the event's dedicated
`/events/<id>/<slug>/recap` page. The event detail page links to that canonical
recap page. Recap markdown can include repo-local HTML snippets with
`<!-- include:relative-file.html -->`; those snippets are rendered during sync
and stored as HTML, so page-specific markup stays in the content repo instead
of Django templates. Recap-specific structured data belongs directly in the
recap file frontmatter, so there is a single source for the recap content.
Generic event fields, such as the recording URL, stay on the event. Recap
markdown and include files are trusted content-repo inputs, like other synced
markdown HTML; do not point `recap_file` or include markers at user uploads or
unreviewed external content.

```yaml
content_id: <UUID>
slug: example-event
title: Example Event
status: upcoming
start_datetime: "2026-04-13T16:30:00Z"
end_datetime: "2026-04-13T18:00:00Z"
location: Zoom
required_level: 0
speaker_name: Alexey Grigorev
hosts:
  - alexey-grigorev
  - valeriia-kuka
recording_embed_url: https://www.youtube.com/embed/...
recap_file: example-event/recap.md
description: |
  multi-line markdown
```

`hosts:` is the canonical host-display field for events. It is an ordered
list of existing `Host.slug` strings; do not use numeric database ids in
source files. If `hosts:` is omitted, sync falls back to `speaker_name` by
slugifying the name and matching an existing `Host.slug`. Use `hosts: []` to
intentionally clear synced hosts.

Example recap file:

```markdown
---
hero:
  title: Example Event Recap
  subtitle: If you missed the stream, start here.
cta_label: Join now
---

# Event recap

<!-- include:recording.html -->
```

If the event file is `events/example-event.yaml`, the include above is
resolved relative to the recap file directory, for example
`events/example-event/recording.html`.

### Turning an article into an event recap

An article linked to an event is not automatically a recap. The article's
`event_slug` or `event_id` frontmatter only populates the event's
`Articles from this event` section. The event recap is a separate field with
its own `/events/<id>/<slug>/recap` URL.

Use this sequence when converting an existing article:

1. Identify the exact event from the article's `event_slug` (or `event_id`)
   and confirm the article belongs to that session. Do not match by title or
   date alone.
2. Copy the article Markdown body only. Do not copy its YAML frontmatter or
   article title; the recap page supplies the event title and `Recap` label.
3. For a Studio-origin event, open the event in Studio and paste the body into
   `Recap / event notes (Markdown)`, then save. This field is also writable
   through `PATCH /api/events/<slug>` as `{"recap_notes": "..."}` for
   authenticated automation. For a reviewed file, use
   `uv run asl events update <slug> --recap-notes-file <path>`; it performs
   GET-before, PATCH, and GET-after verification. GitHub-origin events are
   read-only through that API.
4. If the event already has a synced `recap_file`, merge deliberately: saved
   Studio notes take precedence over the synced recap, and clearing the notes
   restores the synced version.
5. Verify the event API reports `has_recap: true`, `recap_published: true`,
   and a `recap_url`. Open that URL anonymously and open the event detail
   page; the latter should show the `Read the recap` card. Notification
   readiness additionally requires the event itself to be `published`, its
   status to be publicly visible (`upcoming` or `completed`), and it must not
   be `draft` or `cancelled`. A recap is public only after the event's
   effective end time; a staff preview does not satisfy the public guard.
6. If the recap is public and interested members should be told now, preview
   with `uv run asl events notify-recap <event-id> --dry-run`, then run it
   without `--dry-run`. This sends the canonical absolute `recap_url` (plus a
   recording link when there is one) by transactional email and in-app
   notification to everyone interested: registrants of this occurrence,
   members of cohorts linked to its series, and readers of a linked book
   club. Saving or syncing a recap never sends automatically; sends are
   idempotent per event, user and channel.
7. After the recap is verified, choose what to do with the source article:
   remove `event_slug`/`event_id` if the article should remain a standalone
   blog post, or delete its file from `blog/` if it is being fully converted.
   A deleted synced article is soft-unpublished (`published: false`,
   `status: draft`) on the next content sync; its database row is not hard-
   deleted.
8. Trigger or wait for content sync, then verify the old blog URL and the
   event's source-article section. There is no automatic blog-to-recap
   redirect, so keep the article or add a separately reviewed redirect if the
   old URL must remain live.

For a GitHub-origin event, use the content repo as the canonical source
instead: add `recap_file: <relative-path>` to the event YAML, create the
referenced recap Markdown file, commit and push both files, then run the
content sync. Do not create a second event YAML for an existing Studio event
just to add a recap.

If no matching source article exists, this is new recap authoring rather than
an article conversion. Use the verified recording transcript as the drafting
source, confirm the video belongs to the exact event, add the recording URL if
the event is missing it, and then follow the same recap and live-page checks.
Do not delete or invent a blog article in this case.

### Workshop

`<date>-<slug>/workshop.yaml`. A recording-backed workshop can create or link
an event row for the recording. Use `hosts:` to control the linked event's host
display metadata.

```yaml
content_id: <UUID>
slug: example-workshop
title: Example Workshop
date: "2026-04-28"
pages_required_level: 0
skill_level: beginner
instructor_name: Alexey Grigorev
hosts:
  - alexey-grigorev
core_tools:
  - Claude Code
  - OpenAI API
  - Django
recording:
  url: https://www.youtube.com/watch?v=...
  required_level: 0
```

`skill_level:` is optional and describes the visitor prerequisite level, not
membership access. Allowed values are `beginner`, `intermediate`, and
`advanced`; omit it or leave it blank when the workshop should not show a
skill badge or match a skill filter.

`hosts:` is an ordered list of existing `Host.slug` strings. It updates
`EventHost` rows on GitHub-origin generated/linked workshop events only; a
workshop explicitly linked to a Studio-origin event keeps the hosts managed in
Studio/API. If `hosts:` is omitted, sync falls back to `instructor_name` by
slugifying the name and matching an existing `Host.slug`. Use `hosts: []` to
intentionally clear synced hosts.

`core_tools:` is an optional top-level list of tool or technology display names
used in the public workshop catalog. The sync stores the ordered list on the
workshop, shows it on cards and detail pages, and powers `/workshops/catalog?tool=...`
filtering. Missing or empty `core_tools` is valid. When present, each item must
be a string; blank entries are ignored and duplicate names are removed
case-insensitively while keeping the first spelling.

### Recording

`recordings/<slug>.yaml`. One file per recorded session.

```yaml
content_id: <UUID>
slug: ai-coding-tools-compared
description: ...
materials:
  - title: Workshop Code Repository
    type: code
    url: https://github.com/...
published_at: '2025-07-21'
tags: [...]
```

### Curated Link

`curated-links/<slug>.md`. Lightweight bookmarks for the resources page.

```markdown
---
content_id: <slug-or-UUID>
title: Cursor
url: https://cursor.com
date: '2026-03-15'
required_level: 0
category: tools
published: true
sort_order: 2
tags: []
---
short description
```

### Interview Question

`interview-questions/<topic>.md`. One file per topic (`behavioral.md`, `coding.md`, `home-assignments.md`).

Refresh from the field guide: the question banks originate in the
`ai-engineering-field-guide` repo and drift stale. To regenerate the six
files from a local guide checkout:

```bash
uv run python manage.py sync_field_guide_interview \
    --from-disk ~/git/ai-engineering-field-guide \
    --content-repo ~/git/ai-shipping-labs-content --write
```

Dry run by default (drop `--write` to preview). Review the diff, commit and
push the content repo, then let the webhook sync run. The converter never
touches the database, never flips `status`, and reuses the existing
`content_id` values (new files default to `status: coming-soon`).

### Job-market data article (generated)

`blog/ai-engineering-job-market/index.md`, plus the two widget templates its
`<!-- include:widgets/... -->` markers reference
(`widgets/job_market_skills.html`, `widgets/job_market_trends.html`). The
article is a public (`required_level: 0`, `status: published`) data page:
per-category skill demand bars, month-over-month skill and role-mix tables,
top employers, top locations, and a dataset provenance footer. The
aggregates ride in the `data:` frontmatter payload and are rendered
server-side at sync time — no JavaScript.

The source data is the field guide's monthly job-posting scrapes
(`job-market/data_structured/<date>/*.yaml`). Refresh after a new monthly
scrape lands:

```bash
uv run python manage.py sync_field_guide_job_market \
    --from-disk ~/git/ai-engineering-field-guide \
    --content-repo ~/git/ai-shipping-labs-content --write
```

Dry run by default (drop `--write` to preview the per-scrape summary).
Review the diff, commit and push the content repo, then let the webhook sync
run. The converter reads posting YAML files only: it never touches the
database and never runs git. It reuses the generated article's `content_id`,
so a second run over unchanged data is a byte-identical diff. The
`data_through` stamp in the article shows which month the data covers, so
staleness is visible.

### Company Interview

`interview-companies/<slug>.yaml`. One file per company (`nearform.yaml`,
`speechify.yaml`, ...), synced by the `company_interviews` family into the
`InterviewCompany` model and served at `/interview/companies` (open list)
and `/interview/companies/<slug>` (detail gated at `required_level`, Basic
by default). Detail URLs stay out of `sitemap.xml` (open-only convention).

Refresh from the field guide: the data originates in the
`ai-engineering-field-guide` repo's per-posting
`interview/data/job-descriptions/` YAMLs; postings for the same company
(Nearform currently appears twice) merge into one file. To regenerate from
a local guide checkout:

```bash
uv run python manage.py sync_field_guide_companies \
    --from-disk ~/git/ai-engineering-field-guide \
    --content-repo ~/git/ai-shipping-labs-content --write
```

Dry run by default (drop `--write` to preview). Review the diff, commit and
push the content repo, then let the webhook sync run. The converter never
touches the database and reuses the existing `content_id`, `status`, and
`required_level` values (new files default to `status: published` and
`required_level: 10`; the reviewed diff is the publish gate).

### Repo-level files

| File | Purpose |
|------|---------|
| `tiers.yaml` | Global tier definitions (used by the monorepo only) |
| `STYLING_GUIDE.md` | Author-facing reference, not synced |
| `README.md` | GitHub-facing landing page, currently not synced |

## Tier gating

Single uniform check across all content types: `user.tier.level >= content.required_level`. Anonymous users are treated as level 0.

| `required_level` | Meaning |
|------------------|---------|
| `0` | Open (everyone, including anonymous) |
| `5` | Registered users (any tier; anonymous denied) — courses only |
| `10` | Basic and above |
| `20` | Main and above |
| `30` | Premium only |

Constants in `content/access.py` (`LEVEL_OPEN`, `LEVEL_REGISTERED`, `LEVEL_BASIC`, `LEVEL_MAIN`, `LEVEL_PREMIUM`).

`LEVEL_REGISTERED` (level `5`) is a content-side sentinel introduced in #465. It is not a real Tier row — Tier rows stay at 0/10/20/30 — and is only valid on per-unit course gating (`default_unit_access` and unit `access:`). It draws a sign-in wall: anonymous visitors are denied, every authenticated tier is allowed (free users still need email verification, same rule as level 0).

Per-unit override on courses: `is_preview: true` in unit frontmatter makes that unit visible to everyone regardless of the course's gating. Use sparingly for free teasers in paid courses. The new `access:` key accepts any of the level names above; `is_preview: true` is the legacy alias for `access: open`.

## Adding a new content repo

Same steps regardless of which content type the repo holds.

1. Restructure the repo to match the content type's expected layout (see schemas above). Add `content_id` to every item.
2. Confirm the GitHub App has access to the repo (org settings → installation → "All repositories", or add the specific repo). Verify with the snippet in `setup.md`.
3. Add a `ContentSource` in Studio at `/studio/sync/sources/new`, import a source configuration, or edit `seed_content_sources.py` and re-run it.
4. Configure the GitHub webhook on the repo to point at `/api/webhooks/github`, using the `webhook_secret` from the `ContentSource` row.
5. Trigger the first sync: `uv run python manage.py sync_content` or push a commit to the repo.

### Single-course repos

The registered `CoursesParser` processes each directory classified as a course, including the repository root when it contains `course.yaml`. It calls `_sync_single_course` for each course and `_cleanup_stale_courses_for_source` after processing the source.

## Conventions and gotchas

- Image references in markdown use relative paths (`![alt](images/foo.png)`). The sync uploads images to S3 and rewrites the URLs to point at `https://cdn.aishippinglabs.com`.
- `content_id` must be stable. Changing it creates a new row instead of updating the existing one.
- Validation errors during sync are reported in `SyncLog` rows and surfaced in the Studio sync page (`/studio/sync/`).
- Files without recognizable frontmatter are skipped; files with broken frontmatter raise a sync error.
- Test fixtures for the sync live in `integrations/tests/test_github_sync.py`.

## Embeddable widgets

Authors can drop a one-click event claim widget into synced markdown using
the `eventwidget` shortcode (a markdown-render-time expansion, not a Django
template tag). See `_docs/event-widgets.md` for the embed syntax and the
list of available widgets and parameters.
