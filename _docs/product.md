# AI Shipping Labs -- Product Overview

## What is AI Shipping Labs

AI Shipping Labs is a paid membership community platform for action-oriented builders interested in AI engineering and AI tools. Founded by Alexey Grigorev (ML engineer, creator of DataTalks.Club and the Zoomcamp series) and Valeriia Kuka (content strategist), the platform provides structure, focus, and accountability to help members turn AI ideas into real, shipped projects. It combines tiered access to exclusive educational content (articles, tutorials, event recordings, courses), a private Slack community, live events and workshops, topic/course voting, and personalized career guidance -- all organized around a "learn by building, together" philosophy. Pricing is in euros, with monthly and annual billing via Stripe.

## User Personas

### Anonymous Visitor
Arrives from search, social, or referral. Can browse the public homepage, including its Blog, Workshops, and optional upcoming Events collections, and use the Resources navigation to reach open (level 0) projects, tutorials, curated links, recordings, and other standalone catalogs. Sees membership tiers, testimonials, FAQ, and newsletter signup CTAs. Cannot access gated content, vote, register for events, or use the dashboard.

### Free Member (Newsletter Subscriber)
Has an account (email + password or via newsletter signup with double opt-in). Can log in and see the personalized dashboard. Can access all open (level 0) content, register for open events, view notifications, and manage email preferences from the account page. Cannot access content gated at Basic or above.

### Basic Member (Level 10)
Pays 20 EUR/month or 200 EUR/year. Unlocks all content with `required_level <= 10`, including exclusive written content and the recordings, tutorials, and practical materials from most workshops. Self-directed; no community or live session access.

### Main Member (Level 20)
Pays 50 EUR/month or 500 EUR/year. Unlocks everything a Basic member has plus all content at `required_level <= 20`, community sprints, live events, the private Slack workspace, a personalized onboarding plan, and topic voting. This is the "Most Popular" highlighted tier.

### Premium Member (Level 30)
Pays 100 EUR/month or 1000 EUR/year. Unlocks everything a Main member has plus all content at `required_level <= 30`, structured courses, resume and LinkedIn teardown, and GitHub feedback.

### Staff / Admin
Uses Studio at `/studio/` for routine content, event, campaign, subscriber, and community operations, including content-source registration, sync history, and manual syncs. Django admin remains directly available at `/admin/` only as an unlinked low-level framework and forensic surface.

## Membership Tiers

| Tier | Slug | Level | Monthly Price | Annual Price | What It Unlocks |
|------|------|-------|---------------|--------------|-----------------|
| Free | `free` | 0 | 0 EUR | 0 EUR | Newsletter emails, open content (articles, recordings, projects, tutorials, curated links, events with `required_level = 0`), account dashboard |
| Basic | `basic` | 10 | 20 EUR | 200 EUR | Exclusive written content and content from most workshops, plus gated content and downloads at level 10 |
| Main | `main` | 20 | 50 EUR | 500 EUR | Everything in Basic + community sprints, live events, private Slack, personalized onboarding, topic voting, and content/events/downloads at level 20 |
| Premium | `premium` | 30 | 100 EUR | 1000 EUR | Everything in Main + courses, resume and LinkedIn teardown, GitHub feedback, and content/events/downloads at level 30 |

The paid-tier copy, prices, and benefit records are authored in the content repository's root `tiers.yaml`. The sync stores the complete YAML payload in `SiteConfig['tiers']` and copies operational scalar fields onto matching `payments.Tier` rows. Both the compact Membership plan bullets and the detailed benefit rows read the same `benefits` records. A benefit with an empty `description` stays in its plan card and is intentionally omitted from the detailed explanation list.

Access control logic: a user can access any content object where `user.tier.level >= content.required_level`. Anonymous users are treated as level 0. The mapping is defined in `content/access.py` with constants `LEVEL_OPEN = 0`, `LEVEL_REGISTERED = 5`, `LEVEL_BASIC = 10`, `LEVEL_MAIN = 20`, `LEVEL_PREMIUM = 30`. `LEVEL_REGISTERED = 5` is a content-side sentinel (issue #465) meaning "any authenticated user"; it is not a real `Tier` row and is valid only on per-unit course gating.

## Product Taxonomy Contract

This taxonomy is the source of truth for public navigation, page copy, and future issue grooming.

| Term | Product Role | Current Routes / Surfaces |
|------|--------------|---------------------------|
| Community | Umbrella for membership and active participation. It includes membership tiers and benefits, community sprints, Slack/community access, and scheduled live events. | `/membership`, `/membership#activities`, `/sprints`, `/events`, Slack access |
| Events | Scheduled live/community sessions with registration, calendar, and join flows. Events are not the umbrella home for all recordings, workshops, or resources. | `/events`, `/events/calendar`, `/events/<id>/<slug>` |
| Workshops | Durable hands-on learning artifacts. A workshop can originate from a live event, but after publication the canonical learning surface is the workshop landing/video/tutorial pages. | `/workshops`, `/workshops/<slug>`, `/workshops/<slug>/video`, `/workshops/<slug>/<page_slug>` |
| Recordings | Recorded learning resources created from events. The Past events history includes every public published finished event and highlights recordings when available. Workshop-linked recordings point to the workshop; legacy standalone event recordings stay discoverable through the past filter and event detail URLs until a future recording-library decision. | `/events?filter=past`, `/events/<id>/<slug>`, workshop video pages |
| Resources | Passive or self-serve content. The Resources navigation group contains learning/content destinations. The `/resources` route itself is the curated-links collection, not a catch-all hub. | Resources dropdown; `/resources` for Curated Links |
| Member benefit | An entitlement or participation mode owned by a paid tier. Compact and extended versions are presented together on Membership. | `/membership` and `/membership#activities`; `/activities` is a permanent legacy redirect |

## Feature Inventory

### Homepage

| Feature | URL | Description | Access | State |
|---------|-----|-------------|--------|-------|
| Public homepage | `/` (anonymous) | Community marketing page ordered as hero, philosophy, real member activities, sprint format, optional upcoming Events, testimonials, tier comparison, a dedicated Free-account conversion section, Blog, Workshops, FAQ, and newsletter. Project Ideas and Curated Links remain standalone Resources destinations rather than homepage sections. Includes monthly/annual paid-tier switching and section-dot navigation. | Everyone | Shipped |
| Member dashboard | `/` (authenticated) | Personalized dashboard showing welcome banner with tier badge, continue-learning section (in-progress courses with progress bars), upcoming registered events, recent accessible content, active polls, quick actions, and unread notifications | Authenticated users | Shipped |

### Authentication & Account

| Feature | URL | Description | Access | State |
|---------|-----|-------------|--------|-------|
| Login | `/accounts/login/` | Email + password login form | Everyone | Shipped |
| Registration | `/accounts/register/` | Email + password registration (also accessible via `/register` redirect) | Everyone | Shipped |
| Password reset | `/accounts/password/reset/` | Request password reset via email | Everyone | Shipped |
| Email verification | `/api/verify-email` | API endpoint; verification link sent on registration | Everyone | Shipped |
| Account page | `/account/` | Shows current tier and level, billing period end date, pending downgrade/cancellation notices; paid members manage upgrade/downgrade/cancellation through the Stripe customer portal (`STRIPE_CUSTOMER_PORTAL_URL`); newsletter toggle; change password form | Authenticated users | Shipped |
| Email preferences | `/account/api/email-preferences` | Toggle newsletter subscription on/off | Authenticated users | Shipped |
| Change password | `/account/api/change-password` | Update password from account page | Authenticated users | Shipped |
| Manage / cancel subscription | Stripe customer portal (`STRIPE_CUSTOMER_PORTAL_URL`) | Upgrade, downgrade, or cancel at end of billing period via the hosted Stripe portal; no bespoke `/account/api/cancel` endpoint | Paid members | Shipped |

### Content -- Blog

| Feature | URL | Description | Access | State |
|---------|-----|-------------|--------|-------|
| Blog listing | `/blog` | Paginated list of published articles with author, date, reading time, tags; tag filtering via chips; gated articles show lock icon and tier badge | Everyone (listing visible; gated content requires tier) | Shipped |
| Article detail | `/blog/<slug>` | Full article with cover image, author, date, reading time, tags, rendered markdown content, related articles, newsletter CTA after content; tag rule components; SEO (canonical, OG tags, structured data) | Open articles: everyone; gated articles: tier-dependent | Shipped |
| Content gating overlay | (included partial) | Blurred placeholder with teaser text, lock icon, "Upgrade to [Tier] to read this article" CTA linking to `/membership` | Shown when user lacks access | Shipped |

### Content -- Past Event Recordings

| Feature | URL | Description | Access | State |
|---------|-----|-------------|--------|-------|
| Past events listing | `/events?filter=past` | Canonical Events surface for every public published finished event; includes date, tags, tag filtering, pagination, gated context, and recordings highlighted with workshop-linked handoffs when available | Everyone (listing visible) | Shipped |
| Workshop recording handoff | `/workshops/<slug>` -> `/workshops/<slug>/video` | Workshop-linked past recordings route from the past-recordings card to the workshop landing page, then to the workshop video page for playback, timestamps, and materials | Landing page: everyone if open; video: tier-dependent | Shipped |
| Standalone event recording detail | `/events/<id>/<slug>` | Standalone past events without a linked Workshop use the canonical event detail page and show post-event resources according to existing access rules | Open recordings: everyone; gated: tier-dependent | Shipped |

### Content -- Workshops

| Feature | URL | Description | Access | State |
|---------|-----|-------------|--------|-------|
| Workshops listing | `/workshops` | Catalog of published hands-on workshop learning artifacts with access filters, skill/tool/tag filters, instructor/date metadata, and tier badges | Everyone (listing visible) | Shipped |
| Workshop detail | `/workshops/<slug>` | Durable workshop landing page with description, tools, tutorial pages, materials, code repository link, and recording action | Landing may be open or tier-dependent; pages/recording are separately gated | Shipped |
| Workshop recording | `/workshops/<slug>/video` | Canonical recording page for workshop-linked events, with gated playback, timestamps, transcript, and materials when available | Open recordings: everyone; gated: tier-dependent | Shipped |
| Workshop tutorial page | `/workshops/<slug>/<page_slug>` | Step-by-step tutorial page in the workshop reader with breadcrumbs, navigation, progress controls, and paywall teaser when gated | Open pages: everyone; gated pages: tier-dependent | Shipped |

### Content -- Tutorials

| Feature | URL | Description | Access | State |
|---------|-----|-------------|--------|-------|
| Tutorials listing | `/tutorials` | List of published tutorials with date, reading time, tags; gated items show lock icon | Everyone (listing visible) | Shipped |
| Tutorial detail | `/tutorials/<slug>` | Full tutorial content | Open: everyone; gated: tier-dependent | Shipped |

### Content -- Project Ideas

| Feature | URL | Description | Access | State |
|---------|-----|-------------|--------|-------|
| Projects listing | `/projects` | Grid of project ideas with cover images, difficulty badges, author, tags; filter by difficulty and tags | Everyone (listing visible) | Shipped |
| Project detail | `/projects/<slug>` | Full project writeup | Open: everyone; gated: tier-dependent | Shipped |
| Submit project | `/api/projects/submit` | API endpoint for members to submit their own projects | Authenticated users | Shipped |

### Content -- Curated Links (Collection)

| Feature | URL | Description | Access | State |
|---------|-----|-------------|--------|-------|
| Curated links listing | `/resources` | Links grouped by category (tools, models, courses) with icons, descriptions, source attribution, tags; gated links show lock icon and "View Plans" CTA on click | Everyone (listing visible; gated links hidden behind paywall) | Shipped |

### Content -- Downloads

| Feature | URL | Description | Access | State |
|---------|-----|-------------|--------|-------|
| Downloads listing | `/downloads` | Clean grid of downloadable resources with file type, size, tags, and required-tier cues; cards deliberately do not render cover media or embedded forms | Everyone (listing visible) | Shipped |
| Download detail | `/downloads/<slug>` | Stable access/request surface. Free anonymous visitors request delivery by email here; signed-in eligible members receive a direct handoff; locked members see the required tier | Everyone (published resources) | Shipped |
| Download request | `POST /api/downloads/<slug>/request` | Enumeration-safe transactional delivery request with optional, separate newsletter consent and per-IP/email/resource throttles | Everyone (published resources) | Shipped |
| Download file | `GET /api/downloads/<slug>/file` | Re-checks publication, tier, validated metadata, and private-object existence before issuing a short-lived attachment URL; one-time grants and successful counts are consumed only after these checks | Verified mailbox or eligible signed-in member | Shipped |

### Content -- Courses

| Feature | URL | Description | Access | State |
|---------|-----|-------------|--------|-------|
| Courses listing | `/courses` | Grid of courses with cover images, instructor, tags, tier badges; tag filtering | Everyone (listing visible) | Shipped |
| Course detail | `/courses/<slug>` | Syllabus with modules and units; progress bar (for authorized users); active cohort enrollment/unenrollment; CTA for unauthorized users; discussion link; SEO metadata | Open courses: everyone; gated: tier-dependent | Shipped |
| Course unit detail | `/courses/<slug>/<module_sort>/<unit_sort>` | Lesson page with sidebar navigation, video player with timestamps, lesson text (rendered HTML), homework section, mark-as-completed toggle, next-unit navigation; breadcrumbs | Authorized users (with drip-lock support for cohort schedules) | Shipped |
| Unit completion toggle | `/api/courses/<slug>/units/<id>/complete` | POST toggles a unit as completed/not-completed for the current user | Authenticated users with access | Shipped |
| Cohort enrollment | `/api/courses/<slug>/cohorts/<id>/enroll` | Enroll in a course cohort | Authenticated users with access | Shipped |
| Cohort unenrollment | `/api/courses/<slug>/cohorts/<id>/unenroll` | Unenroll from a cohort | Authenticated users with access | Shipped |
| Course API | `/api/courses`, `/api/courses/<slug>`, `/api/courses/<slug>/units/<id>` | JSON API for course data | Varies | Shipped |
| Course announcements | `/courses/<slug>/home/announcements`; Studio `/studio/courses/<id>/announcements`; API `/api/courses/<slug>/announcements` | Staff posts on the course Home `Announcements` tab. Each announcement targets one cohort of the course (required in Studio and the API, changeable only while it is a draft). Learners see only their own cohorts' published announcements; staff see every cohort's, or one cohort's with `?cohort=<key>`. The first publish emails only the active enrollments of that cohort, once; other cohorts get nothing. An announcement without a cohort is hidden from learners and cannot be published | Members of the target cohort; staff author and see all | Shipped |
| Study groups tab | `/courses/<slug>/home/pods` | Course Home tab between `Syllabus` and `Live sessions`, listing the cohort's study groups as scannable rows with title, public purpose, member count, represented time zones, and exactly one `Join`, `Leave`, or `Closed` action. Eligible members may join any number of open groups immediately. `Start a study group` and `Edit my availability` sit below the heading. Only for courses listed in `PODS_COURSE_SLUGS` | Members enrolled in the dated cohort with course access; staff viewing the cohort | Shipped |
| Study group page | `/courses/<slug>/home/pods/<id>` | One group: reviewed public purpose, optional public scheduling guidance, members by display name and timezone, immediate join or confirmed leave, suggested meeting times in the viewer's timezone with a per-member local-time strip, Slack hand-off (Main or above), meetings and chat. Formation history stays staff-only | Enrolled cohort members (suggested times, Slack and availability details for group members and staff only) | Shipped |
| Pod meetings | `/courses/<slug>/home/pods/<id>` (Meetings section), `/courses/<slug>/home/pods/<id>/meetings/new`, `.../meetings/<meeting_id>/move` | Agreed pod meetings: propose a suggested or custom time (one meeting or a weekly series for the remaining meetings), confirm by required attendance, `Can't make it` with the next best time and a one-tap move, change time (optionally the rest of the series), cancel, mark held or didn't happen, held progress, one pod call link with `Join call` from 10 minutes before the start, clock-change notes, a `Same weekly time` suggestion, bell notifications and a reminder before each meeting (`PODS_MEETING_REMINDER_HOURS`) | Pod members (staff can move, cancel, record and set the call link) | Shipped |
| Pod notes and transcripts | `/courses/<slug>/home/pods/<id>` (`Notes and transcripts` section), `.../notes/new`, `.../notes/<artifact_id>` | After a meeting members paste notes or upload a `.txt`, `.md` or `.vtt` transcript (plain text, capped by `PODS_ARTIFACT_MAX_KB`); a recording tip on the next meeting, `Add notes` on past meeting rows (saving notes for a past scheduled meeting marks it held), `Notes: <title>` links on meeting rows, a newest-first section, an escaped plain-text artifact page, and author-only removal. Kill switch `PODS_ARTIFACTS_ENABLED` | Pod members add and read; staff read | Shipped |
| Pod meetings in Your week | `/` (authenticated) | The member's scheduled pod meetings in the next 7 days join the dashboard `Your week` list with the events, sorted by start, linking to the pod page; meetings they can't make are left out | Pod members | Shipped |
| Sprint study groups | `/sprints/<slug>/pods` | The sprint's study groups use the same scannable rows and immediate join/leave rules as the course tab, under a sprint header. Only for sprints with `Show pods to enrolled members` on; draft and cancelled sprints 404 for non-staff (issue #1921) | Members with a `SprintEnrollment` (no extra tier check); staff as operators | Shipped |
| Sprint study group page | `/sprints/<slug>/pods/<id>` and every active sub-route (`join`, `leave`, `edit`, `slack`, `messages`, `call-link`, `meetings/...`) | The full group page for a sprint group: public copy, availability, suggested times, meetings, call link and chat; Slack hand-off still needs Main or above | Enrolled sprint members; staff as operators | Shipped |
| Sprint page Study groups section | `/sprints/<slug>` (`Study groups` section after `Your partners`) | The viewer's groups in the sprint with member count and next scheduled meeting, a `Browse study groups` link, or `You're not in a study group yet`; `What the sprint includes` lists groups when they are on | Enrolled sprint members and staff | Shipped |
| Availability editor | `/courses/<slug>/home/pods/availability` | Weekly windows per weekday in the member's own timezone, 30-minute steps, `Works well` / `If needed`, presets; one profile reused by every pod | Enrolled cohort members | Shipped |

### Content -- Tags

| Feature | URL | Description | Access | State |
|---------|-----|-------------|--------|-------|
| Tags index | `/tags` | Cloud of all tags across content types with counts | Everyone | Shipped |
| Tag detail | `/tags/<tag>` | All content items matching a specific tag | Everyone | Shipped |

### Events

| Feature | URL | Description | Access | State |
|---------|-----|-------------|--------|-------|
| Events listing | `/events` | Scheduled live/community event discovery with upcoming sessions, default past-event history, status/tier badges, registration state, and a past-event-recordings filter | Everyone (listing visible) | Shipped |
| Events calendar | `/events/calendar` | Monthly calendar and mobile agenda for scheduled live/community events with links to event details | Everyone | Shipped |
| Event detail | `/events/<id>/<slug>` | Announcement page for a scheduled session: status, dates, location, timezone, description, registration button, and join link near start time. Workshop-linked past events show a "View workshop writeup" handoff because recording, materials, learning objectives, and core tools live on the workshop. Legacy past standalone events still render inline recording resources. | Open events: everyone; gated: tier-dependent | Shipped |
| Event registration | `/api/events/<slug>/register` | POST to register for an event. On a session that belongs to an event series the default scope is the whole series: it creates the standing series registration and registers the member for every eligible upcoming session they can access, including sessions added later. `scope="event"` is the secondary "Just this session" path. | Authenticated users with access; anonymous email signup on free sessions | Shipped |
| Event unregistration | `/api/events/<slug>/unregister` | POST to unregister from an event. On a session of a series the member stays registered for the rest of the series and the cancelled session is recorded as a deliberate skip. | Authenticated users | Shipped |

### Membership & Payments

| Feature | URL | Description | Access | State |
|---------|-----|-------------|--------|-------|
| Membership page | `/membership` | Canonical conversion page: all four plans and billing controls first, followed by extended paid-tier benefits, one active sprint, one upcoming event, and recent workshops using their canonical shared cards | Everyone | Shipped |
| Legacy pricing and activities routes | `/pricing`, `/activities` | Permanent redirects to `/membership` and `/membership#activities`, respectively | Everyone | Shipped |
| Stripe webhook | `/api/webhooks/payments` | Receives eleven required Stripe events for immediate/delayed Checkout, subscription changes/deletion, monthly payment failure/recovery, customer email sync, and review-only refund/dispute evidence. Refunds and disputes alert operators but never change access; cancellation in Stripe remains the authoritative way to end membership. | System | Shipped |
| Monthly payment grace | Studio reconciliation/member detail; `/api/payments/payment-graces` | Qualifying unpaid monthly renewals keep base access for 168 hours, warn at T-48, and change only base membership to Free after exact Stripe revalidation; active courtesy overrides/effective access survive | System / staff read-only | Shipped |

### Voting

| Feature | URL | Description | Access | State |
|---------|-----|-------------|--------|-------|
| Poll listing | `/vote` | List of active polls with type badge (Topic Poll or Course Poll), proposals-open indicator, option/vote counts, closing date | Authenticated users (filtered by tier level) | Shipped |
| Poll detail | `/vote/<uuid>` | Full poll with options, vote counts, vote buttons, votes-remaining counter; proposal form (if open); gating for insufficient tier | Main+ for topic polls; Premium for course polls | Shipped |
| Vote toggle | `/api/vote/<uuid>/vote` | POST to vote/unvote on an option | Tier-dependent (Main+ or Premium) | Shipped |
| Propose option | `/api/vote/<uuid>/propose` | POST to submit a new option for a poll | Tier-dependent, if proposals are open | Shipped |

### Notifications

| Feature | URL | Description | Access | State |
|---------|-----|-------------|--------|-------|
| Notification bell | (header) | Bell icon with unread count badge in header; dropdown with recent notifications; polls every 60 seconds | Authenticated users | Shipped |
| Notifications page | `/notifications` | Full paginated list of all notifications (read/unread); mark individual or all as read | Authenticated users | Shipped |
| Notification APIs | `/api/notifications`, `/api/notifications/unread-count`, `/api/notifications/<id>/read`, `/api/notifications/read-all` | JSON APIs for listing, counting, and marking notifications | Authenticated users | Shipped |

### Newsletter & Email

| Feature | URL | Description | Access | State |
|---------|-----|-------------|--------|-------|
| Subscribe page | `/subscribe` | Standalone newsletter signup page | Everyone | Shipped |
| Subscribe API | `/api/subscribe` | POST with email; double opt-in flow via verification email | Everyone | Shipped |
| Unsubscribe API | `/api/unsubscribe` | Unsubscribe from newsletters via token link | Everyone | Shipped |
| Email verification result | (template) | Confirmation page after clicking verify link | Everyone | Shipped |
| Unsubscribe result | (template) | Confirmation page after unsubscribing | Everyone | Shipped |

### Studio (Staff Content Management)

| Feature | URL | Description | Access | State |
|---------|-----|-------------|--------|-------|
| Studio dashboard | `/studio/` | Overview for staff with quick stats and links to manage content | Staff only | Shipped |
| Article management | `/studio/articles/`, `/studio/articles/<id>/edit` | List and edit articles (creation is source-sync only) | Staff only | Shipped |
| Recording management | `/studio/recordings/`, `/studio/recordings/<id>/edit` | List and edit event recordings (creation is source-sync only) | Staff only | Shipped |
| Course management | `/studio/courses/`, `/studio/courses/<id>/edit` | List and edit courses with modules and units; reorder modules/units (creation is source-sync only) | Staff only | Shipped |
| Event management | `/studio/events/`, `/studio/events/new`, `/studio/events/<id>/edit` | List, create, edit events | Staff only | Shipped |
| Download management | `/studio/downloads/`, `/studio/downloads/<id>/edit` | List tier, size, readiness and counts; inspect/edit manual rows; synced rows are read-only and link to their canonical GitHub source. Creation is source-sync only. | Staff only | Shipped |
| Project review | `/studio/projects/`, `/studio/projects/<id>/review` | List submitted projects; approve/reject | Staff only | Shipped |
| Campaign management | `/studio/campaigns/`, `/studio/campaigns/new`, `/studio/campaigns/<id>/` | List, create, view email campaigns | Staff only | Shipped |
| Subscriber management | `/studio/users/?filter=subscribers`, `/studio/users/export?filter=subscribers` | List subscribers; export to CSV | Staff only | Shipped |
| Study groups | `/studio/pods/`, `/studio/pods/new`, `/studio/pods/<id>/` | List groups with members, held meetings, next meeting, and stuck proposals; create groups with owner and member emails; edit public purpose, scheduling guidance, staff-only internal notes, call link, status, and owner; add/remove members without a size limit; inspect read-only historical join requests; schedule and manage meetings; moderate chat; view/delete notes and transcripts | Staff only | Shipped |

### Integrations & Webhooks

| Feature | URL | Description | Access | State |
|---------|-----|-------------|--------|-------|
| GitHub content sync | `/api/webhooks/github` | Webhook receives push events; syncs markdown/YAML content from configured GitHub repos into articles, recordings, projects, etc. | System (webhook secret) | Shipped |
| Studio sync dashboard | `/studio/sync/` | View configured content sources and worker status, trigger manual syncs, and open sync history at `/studio/sync/history/` | Staff only | Shipped |
| SES webhook | `/api/ses-events` | Receives Amazon SES bounce/complaint notifications | System | Shipped |

### Other Pages

| Feature | URL | Description | Access | State |
|---------|-----|-------------|--------|-------|
| About page | `/about` | Community introduction, Team (Alexey Grigorev, Vancesca Dinh, Valeriia Kuka) with photos, bios, and LinkedIn links; a former co-founder stays listed with a `No longer active` label, "Why AI Shipping Labs?" CTA. Team entries come from `team/*.md` in this repo (see `team/README.md`) | Everyone | Shipped |
| Community sprints index | `/sprints` | Public discovery page for current, future, and past community sprint cohorts with tier requirements and next-step CTAs | Everyone (joining requires authentication/tier access) | Shipped |
| Skill-gap analysis | `/skill-gap` | Pick one of five backgrounds; get strengths, ordered gaps, suggested path, timeline, and 3 platform next steps | Any signed-in member (anonymous: sign-in card) | Shipped |
| Sitemap | `/sitemap.xml` | XML sitemap for search engines | Everyone | Shipped |
| Django admin | `/admin/` | Unlinked low-level framework and forensic model surface; routine operator actions live in Studio | Superusers/staff | Shipped |

## Navigation & Information Architecture

### Header (Global)
The fixed header appears on every page and contains:
- Logo + site name linking to `/` (home)
- Primary navigation (desktop): Community, Learning, Blog, Membership, About
- Community dropdown: Events (`/events`), Community Sprints (`/sprints`), and Book Club (`/books`). Activities is not a separate navigation destination.
- Learning dropdown: Courses, Workshops, Learning Paths, Interview Prep, and Downloads when published downloads exist.
- About dropdown: Team and FAQ.
- Auth area (desktop): "Sign in" for anonymous users; for authenticated users: notification bell with unread badge dropdown, email link to account page, "Log out" button
- Mobile menu: Hamburger toggle mirroring the desktop groups plus account/notifications/logout controls

### Footer (Global)
Appears on every page:
- Newsletter signup form (email input + subscribe button, calls `/api/subscribe`)
- Site logo + tagline: "Where action-oriented builders turn AI ideas into real projects"
- Community links: About, Membership Tiers, Activities, Community Sprints, Events, FAQ, Past Recordings, Manage Subscription (Stripe customer portal)
- Copyright notice

### Homepage CTAs (Anonymous)
The homepage serves as the primary conversion funnel for anonymous visitors:
1. Hero: “See what members get” scrolls to activities; “View membership tiers” scrolls to tiers.
2. Member benefits: explains real participation modes and links to `/membership#activities`.
3. Tiers: Free scrolls to the separate `#join-free` account section; paid tiers retain monthly/annual Stripe links.
4. Dedicated Free conversion: one account-registration form outside every tier card and carousel.
5. Blog and Workshops: homepage collection previews link to their canonical catalogs; the optional upcoming Events section links to the upcoming Events listing when scheduled.
6. Project Ideas and Curated Links: discoverable through the Resources navigation at `/projects` and `/resources`, not rendered as homepage sections.
7. FAQ and footer newsletter: explanation and distinctly labeled newsletter subscription.

### Dashboard CTAs (Authenticated)
The dashboard surfaces personalized actions:
1. Continue Learning: Resume in-progress courses
2. Upcoming Events: View registered events
3. Recent Content: Click through to accessible articles/recordings
4. Active Polls: Vote on polls
5. Quick Actions: Browse Courses, View Recordings (`/events?filter=past`), Community (Main+ only), Submit Project
6. Notifications: Click through to notification targets

### Content-Level Cross-Links
- Gated content: When a user cannot access content, a CTA banner appears with "Upgrade to [Tier] to [action]" linking to `/membership`
- Article detail: Related articles section; newsletter CTA after content; tag links
- Course detail: "Sign Up Free" CTA for free courses (unauthenticated users); "View Pricing" CTA for paid courses
- Event listing: the Past recordings filter (`/events?filter=past`) is the canonical past-recordings list; workshop-linked cards hand off to the linked Workshop page, while standalone recordings use the canonical event detail page.
- Tag system: Tag chips on listings link to filtered views; global tag index at `/tags`

## Key User Journeys

### 1. Discovery to Free Member
Visitor lands on homepage (from search, social, or referral) -> reads hero and philosophy sections -> explores upcoming Events when scheduled, open Blog articles, and Workshops -> uses the Resources navigation for standalone destinations such as Project Ideas and Curated Links -> enters email in newsletter form (homepage, footer, or `/subscribe`) -> receives verification email -> clicks verification link -> becomes a confirmed newsletter subscriber. If they also create an account via `/accounts/register/`, they become a Free member with dashboard access.

### 2. Free Member to Paid Upgrade
Free member logs in -> sees dashboard with limited content -> browses blog and encounters a gated article (lock icon, blurred content overlay, "Upgrade to Basic to read this article") -> clicks "View Pricing" -> lands on `/membership` -> compares tiers (monthly/annual toggle) -> selects a tier -> redirected to Stripe Checkout -> completes payment -> Stripe webhook updates their tier -> returns to site with full access to content at their new level.

### 3. Member Takes a Course
Member navigates to `/courses` -> browses course catalog with tag filters -> clicks into a course -> reads syllabus and description -> enrolls in a cohort (if available) -> starts first unit -> watches embedded video, reads lesson text, completes homework -> clicks "Mark as completed" -> proceeds to next unit via "Next" button -> progress bar updates on course detail page -> returns to dashboard and sees course in "Continue Learning" section -> eventually completes all units.

Certificate eligibility comes from the completed project. Scored projects require a passing result, and unscored projects follow their peer-review completion rules. Staff generate certificates for finalized, scored dated attempts in Studio. The unit completion control records learning progress.

### 4. Member Registers for an Event
Member navigates to `/events` -> sees upcoming events with spots remaining -> clicks into an event detail page -> reads description and schedule -> clicks "Register" button -> event appears in their dashboard under "Upcoming Events" -> receives notification before event -> attends via the join link near start time -> after the event ends, it becomes discoverable in the full history at `/events?filter=past`, with a recording highlighted when available. Workshop-linked recordings hand off to `/workshops/<slug>` and `/workshops/<slug>/video`; standalone recordings remain on the canonical event detail page.

### 5. Visitor Uses Workshops and Past Event Recordings
Visitor opens `/workshops` from the Resources dropdown -> scans durable hands-on learning artifacts with writeups, recordings, tutorial pages, tools, and materials -> opens a workshop landing page -> watches the recording or reads tutorial pages if their tier allows it. If the visitor starts from `/events?filter=past`, workshop-linked recordings hand off to the workshop and standalone recordings keep the existing event detail URL.

### 6. Visitor to Paid Member via Pricing
Visitor clicks "View Membership Tiers" on homepage or navigates to `/membership` -> reviews all 4 tiers in the grid -> toggles between monthly and annual pricing (annual saves approximately 17%) -> clicks "Join" on their chosen tier -> redirected to Stripe Checkout -> creates account during checkout (or logs in) -> completes payment -> gains access at the purchased tier level.

### 7. Staff Manages Content via Studio
Staff member logs in -> navigates to `/studio/` -> uses the content sections for local records and reviews source-managed records in place -> opens `/studio/sync/` to register a GitHub content source or trigger a manual sync -> follows `/studio/sync/history/` and worker status for results -> articles, recordings, projects, and other source-managed content are created or updated from markdown and YAML frontmatter.

### 8. Member Votes on Topics
Main or Premium member navigates to `/vote` -> sees active polls filtered to their tier level (topic polls for Main+, course polls for Premium) -> clicks into a poll -> reads options -> votes on up to N options (toggle on/off) -> optionally proposes a new option (if proposals are open) -> poll results influence what the community builds next.

### 9. Member Manages Subscription
Member goes to `/account/` -> sees current tier, billing period end date -> wants to upgrade: clicks "Upgrade" -> modal shows higher tiers with prices -> selects one -> redirected to Stripe Checkout. Or wants to downgrade: clicks "Downgrade" -> modal shows lower tiers -> selects one -> change scheduled for end of billing period. Or wants to cancel: clicks "Cancel Subscription" -> confirmation modal -> confirms -> cancellation scheduled for end of billing period, access retained until then.

## Terminology Glossary

| Term | Meaning | Do NOT Call It |
|------|---------|----------------|
| Community | The membership and active-participation umbrella: tiers, benefits, Slack access, sprints, and scheduled live events | Resources, content library |
| Tier | A membership level (Free, Basic, Main, Premium) | Plan, package, subscription level |
| Level | The numeric access level associated with a tier (0, 10, 20, 30) | Rank, grade |
| Article | A blog post on the site | Post, blog entry |
| Workshop | A durable hands-on learning artifact with writeup/tutorial pages, recording, materials, tools, and optional code repository | Past event, webinar |
| Recording | A recorded learning resource created from an event. Workshop-linked recordings live on the workshop landing/video pages (`/workshops/<slug>` and `/workshops/<slug>/video`); the linked Event page announces the session and links out to the workshop. Legacy past events that have not been promoted to a Workshop still host their recording inline on the event detail page and list at `/events?filter=past`. | Generic event, workshop |
| Past Recording | A recording available for a completed Event and highlighted within the full finished-event history at `/events?filter=past`. Workshop-linked recordings live on the Workshop landing/video pages (`/workshops/<slug>` and `/workshops/<slug>/video`); standalone past event recordings use the canonical event detail page. | Video, replay, resource |
| Tutorial | A focused step-by-step guide on a narrow topic | How-to, guide |
| Course | A structured multi-module learning path with units | Class, program |
| Module | A grouping of units within a course | Section, chapter |
| Unit | A single lesson within a module (video + text + homework) | Lesson, lecture |
| Cohort | A time-bound group taking a course together (with drip scheduling) | Batch, class, group |
| Study group | A group of members inside one community activity (a dated course cohort or a community sprint) with a public purpose and meeting plan. Eligible members join open groups directly and may belong to several groups; the site never pairs people automatically | Pod, group, team, squad |
| Historical join request | A preserved audit row from the retired approval and waiting-list flow. Historical rows are read-only and open rows are cancelled during the transition | Waiting list, request queue |
| Availability | A member's weekly windows in their own timezone (`Works well` or `If needed`), reused by every pod to suggest meeting times | Schedule, calendar |
| Pod meeting | One agreed (or proposed) meeting of a pod, stored as a time plus the timezone it was set in; a pod meets `meeting_count` times | Call, session, event |
| Proposed time | A pod meeting time one member put forward; it becomes a confirmed meeting once enough members can make it | Invite, poll |
| Call link | The one optional video-call link (Meet, Zoom or other) a pod shares for all its meetings; members bring their own | Meeting URL, Zoom link |
| Project | A project idea or portfolio project writeup | Showcase, portfolio item |
| Resource | Passive or self-serve content surfaced through the Resources navigation group. The `/resources` route itself is Curated Links. | Activity, live event |
| Curated Link | An external link categorized by type (workshop, course, article, other) on `/resources` | Resource hub, activity, recording library |
| Download | A downloadable file (PDF, slides, notebook) | Asset, attachment |
| Member Benefit | A tier-owned entitlement or participation mode shown compactly and, when it has a description, explained on `/membership#activities` | Resource, content type |
| Event | A scheduled live/community session with registration and join flow | Resource, recording library |
| Event series | A recurring set of related events (book club, cohort calls) sharing one series page. Registering for any one of them registers the member for the whole series, including sessions added later. | Recurring event, group |
| Session | One event inside an event series, in all user-facing copy. `Occurrence` stays internal (code, API field names, Studio). | Occurrence, instance, episode |
| Instructor | A person who teaches courses, workshops, or speaks at events; identified by a stable `instructor_id` slug and referenced from yaml | Speaker, presenter, author |
| Poll | A vote on a topic or course idea | Survey, questionnaire |
| Option | A choice within a poll that members can vote on | Answer, item |
| Proposal | A member-submitted option for a poll | Suggestion |
| Notification | An in-app alert shown in the bell dropdown and notifications page | Alert, message |
| Newsletter | The email subscription powered by the email_app | Mailing list |
| Subscriber | Someone who has signed up for the newsletter (may or may not have an account) | Lead, contact |
| Campaign | A single email send to subscribers | Blast, email |
| Studio | The staff-facing content management interface at `/studio/` | CMS, admin panel, back-office |
| Content Source | A GitHub repo configured to sync content into the platform | Integration, feed |
| Gated | Content that requires a specific tier level to access | Locked, restricted, premium |
| Lead Magnet | A download with `required_level = 0` that requires an account but not payment | Freebie, opt-in |
| Account | The user-facing page at `/account/` for managing membership and preferences | Profile, settings |
| Billing Period | The current monthly or annual subscription cycle | Cycle, term |
