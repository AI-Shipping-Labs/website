"""
Playwright E2E tests for GitHub Content Sync (Issue #92).

Tests cover all 11 BDD scenarios from the issue:
- Admin triggers a sync for a single content source and sees updated status
- Admin triggers "Sync All" to update every content source at once
- Admin reviews sync history to investigate past sync results
- Admin reviews error details for a sync that had parsing failures
- Admin verifies that synced articles appear on the public blog listing
- Admin verifies that removing a file from the repo soft-deletes the corresponding article
- Admin creates an article directly in Studio and it coexists with synced content
- Synced content overwrites a manually-created article when slugs match
- Non-staff user cannot access the sync dashboard
- Admin verifies that synced courses include modules and units
- Anonymous visitor reads an open synced article without any access restriction
- Admin views all four seeded content sources on the sync dashboard

Usage:
    uv run pytest playwright_tests/test_github_content_sync.py -v
"""

import datetime
import os
import tempfile
import uuid

import pytest
from django.utils import timezone
from playwright.sync_api import expect

from playwright_tests.conftest import (
    VIEWPORT,
)
from playwright_tests.conftest import (
    auth_context as _auth_context,
)
from playwright_tests.conftest import (
    create_staff_user as _create_staff_user_base,
)
from playwright_tests.conftest import (
    create_user as _create_user,
)
from playwright_tests.conftest import (
    ensure_tiers as _ensure_tiers,
)

os.environ.setdefault("DJANGO_ALLOW_ASYNC_UNSAFE", "true")

# Issue #656: this module uses local-only fixtures (DB seeding,
# session-cookie injection, etc.) and cannot run against the
# deployed dev environment. See _docs/testing-guidelines.md.
pytestmark = pytest.mark.local_only


ADMIN_PASSWORD = "adminpass123"


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _create_staff_user(email="admin@test.com", password=ADMIN_PASSWORD):
    """Create a staff / superuser with admin password default."""
    return _create_staff_user_base(email=email, password=password)


def _login_admin_via_browser(page, base_url, email, password=ADMIN_PASSWORD):
    """Log in an admin user via the Django admin login page."""
    page.goto(f"{base_url}/admin/login/", wait_until="domcontentloaded")
    page.fill("#id_username", email)
    page.fill("#id_password", password)
    page.click('input[type="submit"]')
    page.wait_for_load_state("domcontentloaded")


def _clear_content_sources():
    """Delete all content sources and sync logs."""
    from integrations.models import ContentSource

    ContentSource.objects.all().delete()


def _clear_articles():
    """Delete all articles to ensure a clean state."""
    from content.models import Article

    Article.objects.all().delete()


def _clear_courses():
    """Delete all courses, modules, units."""
    from content.models import Course, UserCourseProgress

    UserCourseProgress.objects.all().delete()
    Course.objects.all().delete()


def _seed_content_sources():
    """Seed the four default content sources (one row per repo)."""
    from integrations.models import ContentSource

    sources_data = [
        {"repo_name": "AI-Shipping-Labs/blog", "is_private": False},
        {"repo_name": "AI-Shipping-Labs/courses", "is_private": True},
        {"repo_name": "AI-Shipping-Labs/resources", "is_private": False},
        {"repo_name": "AI-Shipping-Labs/projects", "is_private": False},
    ]
    created_sources = []
    for sd in sources_data:
        source, _ = ContentSource.objects.get_or_create(
            repo_name=sd["repo_name"],
            defaults={
                "is_private": sd["is_private"],
            },
        )
        created_sources.append(source)
    return created_sources


def _create_content_source(repo_name, content_type=None, is_private=False):
    """Create a single content source.

    ``content_type`` is accepted for call-site compatibility but ignored —
    issue #310 dropped per-type rows in favour of one row per repo.
    """
    from integrations.models import ContentSource

    source, _ = ContentSource.objects.get_or_create(
        repo_name=repo_name,
        defaults={
            "is_private": is_private,
        },
    )
    return source


def _create_sync_log(source, status="success", items_created=0,
                     items_updated=0, items_deleted=0, errors=None):
    """Create a SyncLog entry."""
    from integrations.models import SyncLog

    log = SyncLog.objects.create(
        source=source,
        status=status,
        items_created=items_created,
        items_updated=items_updated,
        items_deleted=items_deleted,
        errors=errors or [],
    )
    if status != "running":
        log.finished_at = timezone.now()
        log.save()
    return log


def _sync_blog_source_with_articles(source, articles_data):
    """Simulate a sync by writing markdown files and calling sync_content_source.

    Args:
        source: ContentSource instance (content_type='article').
        articles_data: list of dicts with keys: slug, title, body, extra frontmatter.

    Returns:
        SyncLog from the sync.
    """
    import shutil

    from integrations.services.github import sync_content_source

    temp_dir = tempfile.mkdtemp(prefix="e2e-blog-sync-")
    try:
        for article in articles_data:
            slug = article["slug"]
            title = article.get("title", slug)
            body = article.get("body", f"# {title}\n\nContent for {title}.")
            date = article.get("date", "2026-02-15")
            author = article.get("author", "Test Author")
            description = article.get("description", f"Description for {title}")
            required_level = article.get("required_level", 0)
            tags = article.get("tags", [])

            filepath = os.path.join(temp_dir, f"{slug}.md")
            with open(filepath, "w") as f:
                f.write("---\n")
                f.write(f'title: "{title}"\n')
                f.write(f'slug: "{slug}"\n')
                f.write(f'content_id: "{uuid.uuid4()}"\n')
                f.write(f'description: "{description}"\n')
                f.write(f'date: "{date}"\n')
                f.write(f'author: "{author}"\n')
                f.write(f"required_level: {required_level}\n")
                if tags:
                    f.write("tags:\n")
                    for tag in tags:
                        f.write(f'  - "{tag}"\n')
                f.write("---\n\n")
                f.write(body)

        sync_log = sync_content_source(source, repo_dir=temp_dir)
        return sync_log
    finally:
        shutil.rmtree(temp_dir, ignore_errors=True)


def _sync_blog_source_empty(source):
    """Simulate a sync with an empty repo (triggers soft-delete of stale content)."""
    import shutil

    from integrations.services.github import sync_content_source

    temp_dir = tempfile.mkdtemp(prefix="e2e-blog-empty-")
    try:
        sync_log = sync_content_source(source, repo_dir=temp_dir)
        return sync_log
    finally:
        shutil.rmtree(temp_dir, ignore_errors=True)


def _sync_blog_source_with_error(source, good_articles, bad_filename="bad-article.md"):
    """Simulate a sync that creates good articles but also has a parse error.

    Returns the sync log.
    """
    import shutil

    from integrations.services.github import sync_content_source

    temp_dir = tempfile.mkdtemp(prefix="e2e-blog-err-")
    try:
        for article in good_articles:
            slug = article["slug"]
            title = article.get("title", slug)
            body = article.get("body", f"# {title}\n\nContent.")
            filepath = os.path.join(temp_dir, f"{slug}.md")
            with open(filepath, "w") as f:
                f.write("---\n")
                f.write(f'title: "{title}"\n')
                f.write(f'slug: "{slug}"\n')
                f.write(f'content_id: "{uuid.uuid4()}"\n')
                f.write('date: "2026-02-15"\n')
                f.write('author: "Author"\n')
                f.write("---\n\n")
                f.write(body)

        # Write a bad file that will cause a parsing error
        bad_path = os.path.join(temp_dir, bad_filename)
        with open(bad_path, "wb") as f:
            f.write(b"\x00\x01\x02---\ntitle: bad\n---\n\x80\x81")

        sync_log = sync_content_source(source, repo_dir=temp_dir)
        return sync_log
    finally:
        shutil.rmtree(temp_dir, ignore_errors=True)


def _sync_courses_source(source):
    """Simulate a courses sync with one course, one module, two units."""
    import shutil

    from integrations.services.github import sync_content_source

    temp_dir = tempfile.mkdtemp(prefix="e2e-courses-sync-")
    try:
        course_dir = os.path.join(temp_dir, "python-data-ai")
        os.makedirs(course_dir)

        with open(os.path.join(course_dir, "course.yaml"), "w") as f:
            f.write('title: "Python for Data AI"\n')
            f.write('slug: "python-data-ai"\n')
            f.write(f'content_id: "{uuid.uuid4()}"\n')
            f.write('description: "Learn Python for data and AI engineering"\n')
            f.write('instructor_name: "Alexey Grigorev"\n')
            f.write("required_level: 0\n")
            f.write("tags:\n  - python\n  - data\n")

        module_dir = os.path.join(course_dir, "module-01-setup")
        os.makedirs(module_dir)

        with open(os.path.join(module_dir, "module.yaml"), "w") as f:
            f.write('title: "Getting Started"\n')
            f.write("sort_order: 1\n")

        with open(os.path.join(module_dir, "unit-01-intro.md"), "w") as f:
            f.write("---\n")
            f.write('title: "Introduction to the Course"\n')
            f.write("sort_order: 1\n")
            f.write("is_preview: true\n")
            f.write(f'content_id: "{uuid.uuid4()}"\n')
            f.write("---\n\n")
            f.write("# Introduction\n\nWelcome to Python for Data AI!\n")

        with open(os.path.join(module_dir, "unit-02-env.md"), "w") as f:
            f.write("---\n")
            f.write('title: "Setting Up Your Environment"\n')
            f.write("sort_order: 2\n")
            f.write(f'content_id: "{uuid.uuid4()}"\n')
            f.write("---\n\n")
            f.write("# Environment Setup\n\nInstall Python and dependencies.\n")

        sync_log = sync_content_source(source, repo_dir=temp_dir)
        return sync_log
    finally:
        shutil.rmtree(temp_dir, ignore_errors=True)


def _create_article(
    title, slug, description="", content_markdown="", author="",
    tags=None, required_level=0, published=True, date=None,
    source_repo=None, source_path=None, source_commit=None,
):
    """Helper to create an Article directly via the ORM."""
    from content.models import Article

    if tags is None:
        tags = []
    if date is None:
        date = datetime.date.today()

    article = Article(
        title=title,
        slug=slug,
        description=description,
        content_markdown=content_markdown,
        author=author,
        tags=tags,
        required_level=required_level,
        published=published,
        date=date,
        source_repo=source_repo,
        source_path=source_path,
        source_commit=source_commit,
    )
    article.save()
    return article


# ---------------------------------------------------------------------------
# Scenario 1: Admin triggers a sync for a single content source
#              and sees updated status
# ---------------------------------------------------------------------------


@pytest.mark.django_db(transaction=True)
class TestScenario1AdminTriggersSingleSync:
    """Admin triggers a sync for a single content source and sees updated status.

    Note: The Sync Now button enqueues an async task via django-q in the live
    server, which does not execute without a Q cluster. To test the full
    flow end-to-end, we run the sync via the ORM from the test process (which
    shares the database), then verify the dashboard reflects the result.
    """

    def test_admin_syncs_blog_and_sees_updated_status(self, django_server, page):
        """After a blog sync completes, the dashboard shows an updated
        timestamp and a success/partial status (not 'Never synced')."""
        _clear_content_sources()
        _clear_articles()
        _ensure_tiers()
        _create_staff_user("admin@test.com")
        sources = _seed_content_sources()
        blog_source = sources[0]  # AI-Shipping-Labs/blog

        _login_admin_via_browser(page, django_server, "admin@test.com")

        # Step 1: The retired bookmark is an unhandled 404 and leaks no source.
        old_response = page.goto(
            f"{django_server}/admin/sync/",
            wait_until="domcontentloaded",
        )
        assert old_response.status == 404
        assert "AI-Shipping-Labs/blog" not in page.content()

        from integrations.models import SyncLog
        initial_log_count = SyncLog.objects.count()
        for retired_action in (
            f"/admin/sync/{blog_source.pk}/trigger/",
            "/admin/sync/all/",
        ):
            result = page.evaluate(
                """async (url) => {
                    const response = await fetch(url, {method: 'POST'});
                    return {status: response.status, body: await response.text()};
                }""",
                retired_action,
            )
            assert result["status"] == 404
            assert "AI-Shipping-Labs/blog" not in result["body"]
        assert SyncLog.objects.count() == initial_log_count

        # Step 2: Navigate to the canonical Studio dashboard.
        page.goto(
            f"{django_server}/studio/sync/",
            wait_until="domcontentloaded",
        )
        body = page.content()

        # Step 3: Find the blog source row - initially "Never synced"
        assert "AI-Shipping-Labs/blog" in body
        blog_card = page.locator(
            '[data-repo-card][data-repo-name="AI-Shipping-Labs/blog"]'
        )
        assert "Never synced" in blog_card.inner_text()

        # Verify the Sync Now button exists
        sync_button = blog_card.locator('button:has-text("Sync Now")')
        assert sync_button.count() >= 1

        # Step 4: Run the sync via the ORM (equivalent to what
        # the Sync Now button does when the task executes)
        _sync_blog_source_with_articles(blog_source, [
            {
                "slug": "test-article",
                "title": "Test Article",
                "body": "# Test\n\nContent.",
            },
        ])

        # Step 5: Reload the dashboard
        page.goto(
            f"{django_server}/studio/sync/",
            wait_until="domcontentloaded",
        )

        # Then: Blog source shows updated "Last synced" timestamp
        blog_card = page.locator(
            '[data-repo-card][data-repo-name="AI-Shipping-Labs/blog"]'
        )
        blog_text = blog_card.inner_text()

        # Should no longer say "Never synced"
        assert "Never synced" not in blog_text

        # Then: Status displays as "success" or the new "Completed with N
        # error(s)" label (the operator-facing replacement for "partial").
        # See issue #245 — the bare word "partial" is no longer surfaced.
        assert (
            "success" in blog_text
            or "Completed with" in blog_text
        )
# ---------------------------------------------------------------------------
# Scenario 2: Admin triggers "Sync All" to update every content source at once
# ---------------------------------------------------------------------------


@pytest.mark.django_db(transaction=True)
class TestScenario2AdminTriggersSyncAll:
    """Admin triggers Sync All to update every content source at once.

    Note: Like scenario 1, we run the syncs via ORM to simulate what
    happens when all sources are synced, then verify the dashboard.
    """

    def test_admin_sync_all_updates_all_sources(self, django_server, page):
        """After all 4 sources are synced, dashboard shows updated timestamps."""
        _clear_content_sources()
        _clear_articles()
        _clear_courses()
        _ensure_tiers()
        _create_staff_user("admin@test.com")
        sources = _seed_content_sources()

        _login_admin_via_browser(page, django_server, "admin@test.com")

        # Step 1: Navigate to the Studio sync dashboard.
        page.goto(
            f"{django_server}/studio/sync/",
            wait_until="domcontentloaded",
        )

        # Verify all 4 sources show "Never synced" initially
        body = page.content()
        assert body.count("Never synced") >= 4

        # Verify Sync All button exists
        sync_all_btn = page.locator('button:has-text("Sync All")')
        assert sync_all_btn.count() >= 1

        # Step 2: Run syncs for all sources via ORM. Dispatch per repo
        # since per-type rows no longer exist (issue #310).
        for source in sources:
            if source.repo_name == "AI-Shipping-Labs/blog":
                _sync_blog_source_with_articles(source, [
                    {"slug": "sync-all-test", "title": "Sync All Test"},
                ])
            elif source.repo_name == "AI-Shipping-Labs/courses":
                _sync_courses_source(source)
            else:
                # For resource and project sources, run an empty
                # sync which still updates the source status
                _sync_blog_source_empty(source)

        # Step 3: Reload the dashboard
        page.goto(
            f"{django_server}/studio/sync/",
            wait_until="domcontentloaded",
        )

        # Then: All 4 sources show updated timestamps
        body = page.content()
        # Scope to direct source-card children so the global consent card is
        # not mistaken for a content source.
        cards = page.locator("[data-repo-card]").all()
        synced_count = 0
        for card in cards:
            card_text = card.inner_text()
            if "Never synced" not in card_text:
                synced_count += 1

        # All 4 sources should have been synced
        assert synced_count >= 4

        # Each source should display a sync status. ``partial`` is no
        # longer rendered as a bare word — see issue #245; it surfaces as
        # "Completed with N error(s)".
        for card in cards:
            card_text = card.inner_text()
            has_status = (
                "success" in card_text
                or "Completed with" in card_text
                or "running" in card_text
            )
            assert has_status, f"Card missing status: {card_text[:80]}"
# ---------------------------------------------------------------------------
# Scenario 3: Admin reviews sync history to investigate past sync results
# ---------------------------------------------------------------------------


@pytest.mark.django_db(transaction=True)
class TestScenario3AdminReviewsSyncHistory:
    """Admin reviews sync history to investigate past sync results."""

    def test_admin_views_sync_history_entries(self, django_server, page):
        """Blog source has 2 sync logs; admin sees them in history page."""
        _clear_content_sources()
        _clear_articles()
        _ensure_tiers()
        _create_staff_user("admin@test.com")

        blog_source = _create_content_source(
            "AI-Shipping-Labs/blog", "article"
        )

        # Create two sync log entries
        _create_sync_log(
            blog_source, status="success",
            items_created=5, items_updated=2, items_deleted=0,
        )
        _create_sync_log(
            blog_source, status="partial",
            items_created=3, items_updated=1, items_deleted=1,
            errors=[{"file": "bad.md", "error": "Parse error"}],
        )

        _login_admin_via_browser(page, django_server, "admin@test.com")

        # Step 1: Navigate to Studio's aggregated sync history.
        page.goto(
            f"{django_server}/studio/sync/history/",
            wait_until="domcontentloaded",
        )

        # Then: History page loads
        assert "/history/" in page.url

        body = page.content()

        # Then: At least 2 sync log entries visible. "partial" surfaces as
        # the new "Completed with N error(s)" label — see issue #245.
        assert "success" in body
        assert "Completed with" in body

        # Then: Item counts shown
        assert "created" in body
        assert "updated" in body

        # Step 3: Click "Back to Content Sync"
        back_link = page.locator('a:has-text("Back to Content Sync")')
        assert back_link.count() >= 1
        back_link.first.click()
        page.wait_for_load_state("domcontentloaded")

        # Then: Returns to the sync dashboard
        assert page.url.rstrip("/").endswith("/studio/sync")
# ---------------------------------------------------------------------------
# Scenario 4: Admin reviews error details for a sync that had parsing failures
# ---------------------------------------------------------------------------


@pytest.mark.django_db(transaction=True)
class TestScenario4AdminReviewsErrorDetails:
    """Admin reviews error details for a sync that had parsing failures."""

    def test_admin_sees_error_details_in_sync_history(self, django_server, page):
        """A partial sync log with errors shows file names and error messages."""
        _clear_content_sources()
        _clear_articles()
        _ensure_tiers()
        _create_staff_user("admin@test.com")

        blog_source = _create_content_source(
            "AI-Shipping-Labs/blog", "article"
        )

        # Create a sync log entry with errors alongside successful items
        _create_sync_log(
            blog_source, status="partial",
            items_created=3, items_updated=1, items_deleted=0,
            errors=[
                {"file": "malformed-article.md", "error": "Invalid YAML frontmatter"},
                {"file": "broken-encoding.md", "error": "UnicodeDecodeError: invalid start byte"},
            ],
        )

        _login_admin_via_browser(page, django_server, "admin@test.com")

        # Step 1: Navigate to Studio's aggregated sync history.
        page.goto(
            f"{django_server}/studio/sync/history/",
            wait_until="domcontentloaded",
        )

        body = page.content()

        # Then: Sync entry with the new "Completed with N error(s)" label
        # (DB enum is still 'partial'; only the surface label changed —
        # see issue #245).
        assert "Completed with" in body

        # Then: Error section lists specific files and messages
        assert "malformed-article.md" in body
        assert "Invalid YAML frontmatter" in body
        assert "broken-encoding.md" in body
        assert "UnicodeDecodeError" in body

        # Then: Item counts > 0 show successful operations alongside errors
        assert "created" in body
# ---------------------------------------------------------------------------
# Scenario 5: Admin verifies that synced articles appear on the public
#              blog listing
# ---------------------------------------------------------------------------


@pytest.mark.django_db(transaction=True)
class TestScenario5SyncedArticlesAppearOnBlog:
    """Admin verifies that synced articles appear on the public blog listing."""

    def test_synced_articles_visible_on_blog(self, django_server, page):
        """After syncing the blog source, articles appear on /blog and
        detail pages show correct content."""
        _clear_content_sources()
        _clear_articles()
        _ensure_tiers()
        _create_staff_user("admin@test.com")

        blog_source = _create_content_source(
            "AI-Shipping-Labs/blog", "article"
        )

        # Sync 3 articles
        articles_data = [
            {
                "slug": "building-ai-agents",
                "title": "Building AI Agents",
                "body": "# Building AI Agents\n\nLearn how to build AI agents with MCP.",
                "date": "2026-02-15",
                "author": "Alexey Grigorev",
                "tags": ["ai", "agents"],
            },
            {
                "slug": "shipping-features-fast",
                "title": "Shipping Features Fast",
                "body": "# Shipping Features Fast\n\nHow to ship from your phone.",
                "date": "2026-02-10",
                "author": "Valeriia Kuka",
                "tags": ["shipping", "productivity"],
            },
            {
                "slug": "data-pipeline-patterns",
                "title": "Data Pipeline Patterns",
                "body": "# Data Pipeline Patterns\n\nCommon patterns for data pipelines.\n\n## ETL\n\nExtract, transform, load.",
                "date": "2026-02-05",
                "author": "Test Author",
                "tags": ["data", "engineering"],
            },
        ]
        _sync_blog_source_with_articles(blog_source, articles_data)

        # Step 1: Navigate to /blog
        page.goto(
            f"{django_server}/blog",
            wait_until="domcontentloaded",
        )
        body = page.content()

        # Then: 3 synced articles appear
        assert "Building AI Agents" in body
        assert "Shipping Features Fast" in body
        assert "Data Pipeline Patterns" in body

        # Step 2: Click on one article
        page.locator(
            'h2:has-text("Data Pipeline Patterns")'
        ).first.click()
        page.wait_for_load_state("domcontentloaded")

        # Then: Detail page shows full content
        assert "/blog/data-pipeline-patterns" in page.url
        detail_body = page.content()
        assert "Data Pipeline Patterns" in detail_body
        assert "Common patterns for data pipelines" in detail_body
        assert "ETL" in detail_body

        # Step 3: Navigate back to /blog
        page.goto(
            f"{django_server}/blog",
            wait_until="domcontentloaded",
        )
        body = page.content()

        # Then: Other synced articles remain
        assert "Building AI Agents" in body
        assert "Shipping Features Fast" in body
# ---------------------------------------------------------------------------
# Scenario 6: Admin verifies that removing a file from the repo
#              soft-deletes the corresponding article
# ---------------------------------------------------------------------------


@pytest.mark.django_db(transaction=True)
class TestScenario6SoftDeleteOnFileRemoval:
    """Admin verifies that removing a file from repo soft-deletes the article."""

    def test_removed_file_soft_deletes_article(self, browser, django_server, page):
        """Sync creates an article; second sync without the file soft-deletes it."""
        _clear_content_sources()
        _clear_articles()
        _ensure_tiers()
        _create_staff_user("admin@test.com")

        blog_source = _create_content_source(
            "AI-Shipping-Labs/blog", "article"
        )

        # First sync: create an article with slug "old-article"
        _sync_blog_source_with_articles(blog_source, [
            {
                "slug": "old-article",
                "title": "Old Article",
                "body": "# Old Article\n\nThis article will be removed.",
            },
            {
                "slug": "staying-article",
                "title": "Staying Article",
                "body": "# Staying Article\n\nThis one stays.",
            },
        ])

        # Second sync: only "staying-article" remains, "old-article" removed
        _sync_blog_source_with_articles(blog_source, [
            {
                "slug": "staying-article",
                "title": "Staying Article",
                "body": "# Staying Article\n\nStill here.",
            },
        ])

        # Step 1: Navigate to /blog
        page.goto(
            f"{django_server}/blog",
            wait_until="domcontentloaded",
        )
        body = page.content()

        # Then: "old-article" no longer in published listing
        assert "Old Article" not in body

        # "staying-article" still visible
        assert "Staying Article" in body

        # A separate cookie jar keeps the anonymous consent token request
        # from replacing the CSRF cookie while the admin login form is open.
        studio_context = browser.new_context(viewport=VIEWPORT)
        try:
            page = studio_context.new_page()
            _login_admin_via_browser(page, django_server, "admin@test.com")
            page.goto(
                f"{django_server}/studio/articles/",
                wait_until="domcontentloaded",
            )
            old_article = page.get_by_role("row").filter(
                has=page.get_by_role("link", name="Old Article", exact=True),
            )
            expect(old_article.get_by_role("cell", name="Draft", exact=True)).to_be_visible()
            assert page.locator('[href*="/admin/"]').count() == 0
        finally:
            studio_context.close()
# ---------------------------------------------------------------------------
# Scenario 7: Admin creates an article directly in Studio and it
#              coexists with synced content
# ---------------------------------------------------------------------------


@pytest.mark.django_db(transaction=True)
class TestScenario7StudioArticleCoexistsWithSynced:
    """Admin creates an article in Studio; it coexists with synced content."""

    def test_studio_article_survives_sync(self, django_server, page):
        """Admin creates an article via Studio with source_repo=null. After
        a sync, the Studio article remains because it has no source_repo."""
        _clear_content_sources()
        _clear_articles()
        _ensure_tiers()
        _create_staff_user("admin@test.com")

        blog_source = _create_content_source(
            "AI-Shipping-Labs/blog", "article"
        )

        # Sync some articles from the blog repo
        _sync_blog_source_with_articles(blog_source, [
            {
                "slug": "synced-article-1",
                "title": "Synced Article One",
                "body": "# Synced Article One\n\nFrom the repo.",
            },
            {
                "slug": "synced-article-2",
                "title": "Synced Article Two",
                "body": "# Synced Article Two\n\nAlso from the repo.",
            },
        ])

        # Create an article directly (simulating Studio/admin creation)
        _create_article(
            title="Admin-Only Article",
            slug="admin-only",
            description="Created directly in Studio.",
            content_markdown="# Admin-Only Article\n\nThis was created by an admin.",
            author="Admin",
            published=True,
            date=datetime.date(2026, 2, 20),
            source_repo=None,
        )

        # Step 1: Navigate to /blog
        page.goto(
            f"{django_server}/blog",
            wait_until="domcontentloaded",
        )
        body = page.content()

        # Then: Both synced and admin articles appear
        assert "Synced Article One" in body
        assert "Synced Article Two" in body
        assert "Admin-Only Article" in body

        # Step 2: Trigger another sync (same articles, no admin-only)
        _sync_blog_source_with_articles(blog_source, [
            {
                "slug": "synced-article-1",
                "title": "Synced Article One",
                "body": "# Synced Article One\n\nUpdated from repo.",
            },
            {
                "slug": "synced-article-2",
                "title": "Synced Article Two",
                "body": "# Synced Article Two\n\nUpdated from repo.",
            },
        ])

        # Step 3: Navigate to /blog again
        page.goto(
            f"{django_server}/blog",
            wait_until="domcontentloaded",
        )
        body = page.content()

        # Then: Admin-Only Article still appears (not soft-deleted)
        assert "Admin-Only Article" in body
        assert "Synced Article One" in body
        assert "Synced Article Two" in body
# ---------------------------------------------------------------------------
# Scenario 8: Synced content overwrites a manually-created article when
#              slugs match
# ---------------------------------------------------------------------------


@pytest.mark.django_db(transaction=True)
class TestScenario8SyncOverwritesManualArticle:
    """Synced content overwrites a manually-created article when slugs match."""

    def test_sync_overwrites_studio_article_by_slug(self, django_server, page):
        """When a Studio article (source_repo=null) has the same slug as a
        synced file, the sync skips it to avoid overwriting manual edits."""
        _clear_content_sources()
        _clear_articles()
        _ensure_tiers()
        _create_staff_user("admin@test.com")

        blog_source = _create_content_source(
            "AI-Shipping-Labs/blog", "article"
        )

        # Create a Studio article with the slug that will conflict
        _create_article(
            title="Studio Version of Article",
            slug="conflicting-slug",
            description="Created in Studio.",
            content_markdown="# Studio Version\n\nOriginal studio content.",
            author="Admin",
            published=True,
            date=datetime.date(2026, 2, 10),
            source_repo=None,
        )

        # Step 1: Trigger sync with a file that has the same slug
        # (run before opening browser to avoid SQLite lock contention)
        _sync_blog_source_with_articles(blog_source, [
            {
                "slug": "conflicting-slug",
                "title": "Repo Version of Article",
                "body": "# Repo Version\n\nContent from the GitHub repository.",
                "author": "Repo Author",
            },
        ])
        from django.db import connection
        connection.close()

        # Verify via ORM that sync preserved the Studio article
        # (slug collisions from Studio sources are skipped)
        from content.models import Article
        article = Article.objects.get(slug="conflicting-slug")
        assert article.source_repo is None
        assert article.title == "Studio Version of Article"

        # Step 2: Navigate to the article
        page.goto(
            f"{django_server}/blog/conflicting-slug",
            wait_until="domcontentloaded",
        )
        body = page.content()

        # Then: Title and metadata match the Studio version (not overwritten)
        assert "Studio Version of Article" in body

        # Then: The article page title shows the Studio version
        assert page.title() == "Studio Version of Article | AI Shipping Labs"
# ---------------------------------------------------------------------------
# Scenario 9: Non-staff user cannot access the sync dashboard
# ---------------------------------------------------------------------------


@pytest.mark.django_db(transaction=True)
class TestScenario9NonStaffCannotAccessSyncDashboard:
    """Non-staff user cannot access the sync dashboard."""

    def test_basic_member_redirected_from_sync_dashboard(self, django_server, browser):
        """A Basic-tier member gets no old-route data and no Studio access."""
        _clear_content_sources()
        _ensure_tiers()
        _create_user("member@test.com", tier_slug="basic")

        context = _auth_context(browser, "member@test.com")
        page = context.new_page()
        # Step 1: The retired route is an unhandled 404 for every caller.
        old_response = page.goto(
            f"{django_server}/admin/sync/",
            wait_until="domcontentloaded",
        )
        assert old_response.status == 404

        # Then: No sync controls visible
        body = page.content()
        assert "Sync Now" not in body
        assert "Sync All" not in body

        # Step 2: The canonical Studio route denies an authenticated member.
        studio_response = page.goto(
            f"{django_server}/studio/sync/",
            wait_until="domcontentloaded",
        )
        assert studio_response.status == 403
        assert "Sync Now" not in page.content()
# ---------------------------------------------------------------------------
# Scenario 10: Admin verifies that synced courses include modules and units
# ---------------------------------------------------------------------------


@pytest.mark.django_db(transaction=True)
class TestScenario10SyncedCoursesWithModulesAndUnits:
    """Admin verifies synced courses include modules and units."""

    def test_synced_course_appears_with_modules_and_units(self, django_server, browser):
        """After syncing the courses repo, a course with modules and units
        appears on /courses and its detail/unit pages work."""
        _clear_content_sources()
        _clear_courses()
        _ensure_tiers()
        _create_staff_user("admin@test.com")
        _create_user("free-course@test.com", tier_slug="free")

        courses_source = _create_content_source(
            "AI-Shipping-Labs/courses", "course", is_private=True
        )

        # Sync a course
        _sync_courses_source(courses_source)

        context = browser.new_context(viewport=VIEWPORT)
        page = context.new_page()
        # Step 1: Navigate to /courses
        page.goto(
            f"{django_server}/courses",
            wait_until="domcontentloaded",
        )
        body = page.content()

        # Then: Course appears in listing
        assert "Python for Data AI" in body

        # Step 2: Click on the course
        page.locator(
            'a[href="/courses/python-data-ai"]'
        ).first.click()
        page.wait_for_load_state("domcontentloaded")

        body = page.content()

        # Then: Modules listed in the syllabus
        assert "Getting Started" in body

        # Then: Units listed
        assert "Introduction to the Course" in body
        assert "Setting Up Your Environment" in body

        # Step 3: Click on the first unit (as authenticated user)
        # We need an authenticated context for unit access
        context.close()

        context = _auth_context(browser, "free-course@test.com")
        page = context.new_page()

        page.goto(
            f"{django_server}/courses/python-data-ai/module-01-setup/unit-01-intro",
            wait_until="domcontentloaded",
        )
        body = page.content()

        # Then: Unit page shows lesson content
        assert "Introduction" in body
        assert "Welcome to Python for Data AI" in body
# ---------------------------------------------------------------------------
# Scenario 11: Anonymous visitor reads an open synced article without
#              any access restriction
# ---------------------------------------------------------------------------


@pytest.mark.django_db(transaction=True)
class TestScenario11AnonymousReadsOpenSyncedArticle:
    """Anonymous visitor reads an open synced article without restriction."""

    def test_anonymous_reads_synced_open_article(self, django_server, page):
        """An open (required_level=0) synced article is fully readable
        by an anonymous visitor without login or paywall."""
        _clear_content_sources()
        _clear_articles()
        _ensure_tiers()

        blog_source = _create_content_source(
            "AI-Shipping-Labs/blog", "article"
        )

        # Sync an open article
        _sync_blog_source_with_articles(blog_source, [
            {
                "slug": "open-article",
                "title": "Open Synced Article",
                "body": "# Open Synced Article\n\nThis content is freely available to everyone.\n\n## Getting Started\n\nHere is how to get started.",
                "required_level": 0,
                "author": "Alexey Grigorev",
                "description": "A freely available synced article",
            },
        ])

        # Anonymous context (no session)
        # Step 1: Navigate to /blog
        page.goto(
            f"{django_server}/blog",
            wait_until="domcontentloaded",
        )
        body = page.content()

        # Then: Article visible without lock icon
        assert "Open Synced Article" in body

        # Step 2: Click on the article
        page.locator(
            'h2:has-text("Open Synced Article")'
        ).first.click()
        page.wait_for_load_state("domcontentloaded")

        body = page.content()

        # Then: Full content visible with no paywall
        assert "This content is freely available to everyone" in body
        assert "Getting Started" in body
        assert "Here is how to get started" in body

        # Then: No paywall or login prompt
        assert "Upgrade to" not in body

        # No gating overlay (the canonical gated card renders the upgrade
        # heading; an accessible article must not show it).
        gating_overlay = page.locator(
            'text="Upgrade to Main to read this article"'
        )
        assert gating_overlay.count() == 0
# ---------------------------------------------------------------------------
# Scenario 12: Admin views all four seeded content sources on the sync dashboard
# ---------------------------------------------------------------------------


@pytest.mark.django_db(transaction=True)
class TestScenario12AdminViewsSeededSources:
    """Admin views all four seeded content sources on the sync dashboard."""

    def test_four_seeded_sources_displayed_correctly(self, django_server, page):
        """After seeding, the sync dashboard shows all 4 sources with correct
        attributes: repo names, private flag, and 'Never synced'.

        Issue #310: per-content-type labels are no longer shown per-source
        on the dashboard — sources are one-row-per-repo and the per-type
        breakdown only appears in the sync results table after a sync runs.
        """
        _clear_content_sources()
        _ensure_tiers()
        _create_staff_user("admin@test.com")
        _seed_content_sources()

        _login_admin_via_browser(page, django_server, "admin@test.com")

        # Step 1: Navigate to the Studio sync dashboard.
        page.goto(
            f"{django_server}/studio/sync/",
            wait_until="domcontentloaded",
        )
        body = page.content()

        # Then: All 4 sources listed
        assert "AI-Shipping-Labs/blog" in body
        assert "AI-Shipping-Labs/courses" in body
        assert "AI-Shipping-Labs/resources" in body
        assert "AI-Shipping-Labs/projects" in body

        # Then: Courses source marked as "Private"
        courses_card = page.locator(
            '[data-repo-card][data-repo-name="AI-Shipping-Labs/courses"]'
        )
        courses_text = courses_card.inner_text()
        assert "Private" in courses_text

        # Then: Blog, resources, projects are NOT marked private
        blog_card = page.locator(
            '[data-repo-card][data-repo-name="AI-Shipping-Labs/blog"]'
        )
        blog_text = blog_card.inner_text()
        assert "Private" not in blog_text

        resources_card = page.locator(
            '[data-repo-card][data-repo-name="AI-Shipping-Labs/resources"]'
        )
        resources_text = resources_card.inner_text()
        assert "Private" not in resources_text

        projects_card = page.locator(
            '[data-repo-card][data-repo-name="AI-Shipping-Labs/projects"]'
        )
        projects_text = projects_card.inner_text()
        assert "Private" not in projects_text

        # Then: Each source shows "Never synced"
        assert body.count("Never synced") >= 4
# ---------------------------------------------------------------------------
# Issue #246: Sync button shows one-shot "Sync queued" confirmation
# ---------------------------------------------------------------------------


@pytest.mark.django_db(transaction=True)
class TestScenario13SyncQueuedButtonConfirmation:
    """Sync buttons briefly flash 'Sync queued ✓' then revert (no spinner)."""

    def _setup(self, django_server, page):
        _clear_content_sources()
        _ensure_tiers()
        _create_staff_user("admin@test.com")
        _seed_content_sources()
        _login_admin_via_browser(page, django_server, "admin@test.com")
        page.goto(
            f"{django_server}/studio/sync/",
            wait_until="domcontentloaded",
        )
        # Stop forms from actually navigating so the test can observe the
        # button state transition. Our submit listener still fires (it's
        # registered first, in DOMContentLoaded), but preventDefault keeps
        # the page on /studio/sync/.
        page.evaluate(
            """
            document.querySelectorAll('form.sync-form, #sync-all-form')
              .forEach(function(f) {
                f.addEventListener('submit', function(e) {
                  e.preventDefault();
                });
              });
            """
        )

    def test_sync_now_button_flashes_queued_then_reverts(
        self, django_server, page,
    ):
        """Per-source 'Sync now' button text becomes 'Sync queued ✓' on click
        and reverts to 'Sync now' within 2 seconds, with no spinner SVG."""
        self._setup(django_server, page)

        blog_card = page.locator(
            '[data-repo-card][data-repo-name="AI-Shipping-Labs/blog"]'
        )
        # The card has two `button.sync-btn` buttons: 'Sync now' (first)
        # and 'Force resync' (second). Pick the first one explicitly so
        # `.inner_text()` / `.wait_for()` don't trip Playwright's
        # strict-mode check.
        sync_btn = blog_card.locator('button.sync-btn').first
        sync_btn_text = sync_btn.locator('span.sync-btn-text')

        # Pre-condition: original label is "Sync now", button enabled.
        assert sync_btn_text.inner_text().strip() == "Sync now"
        assert sync_btn.is_enabled()

        # Click the button — the form will submit but we have aborted
        # the POST, so the page stays.
        # Capture the inner-text element handle BEFORE the click so we can
        # observe the transition synchronously.
        sync_btn_text.wait_for()
        text_handle = sync_btn_text.element_handle()

        sync_btn.click()

        # Immediately after the click the label flashes to "Sync queued ✓".
        page.wait_for_function(
            "el => el.textContent.indexOf('Sync queued') !== -1",
            arg=text_handle,
            timeout=2000,
        )
        flashed_text = sync_btn_text.inner_text()
        assert "Sync queued" in flashed_text
        assert "\u2713" in flashed_text  # check mark
        assert not sync_btn.is_enabled()

        # No spinner inside the button while in the queued state.
        # (The .sync-spinner SVG was removed from this code path.)
        assert sync_btn.locator('svg.animate-spin').count() == 0

        # Within 2 seconds the label reverts to "Sync now" and re-enables.
        page.wait_for_function(
            "el => el.textContent.trim() === 'Sync now'",
            arg=sync_btn_text.element_handle(),
            timeout=2000,
        )
        assert sync_btn_text.inner_text().strip() == "Sync now"
        assert sync_btn.is_enabled()

    def test_sync_all_button_flashes_queued_then_reverts(
        self, django_server, page,
    ):
        """The header 'Sync All' button shows 'Sync queued ✓' then reverts."""
        self._setup(django_server, page)

        sync_all_btn = page.locator('#sync-all-btn')
        sync_all_label = sync_all_btn.locator('span').first

        # Pre-condition: original label "Sync All", enabled.
        assert sync_all_label.inner_text().strip() == "Sync All"
        assert sync_all_btn.is_enabled()

        sync_all_btn.click()

        page.wait_for_function(
            "el => el.textContent.indexOf('Sync queued') !== -1",
            arg=sync_all_label.element_handle(),
            timeout=500,
        )
        flashed_text = sync_all_label.inner_text()
        assert "Sync queued" in flashed_text
        assert "\u2713" in flashed_text
        assert not sync_all_btn.is_enabled()
        # No spinner SVG inside the Sync All button.
        assert sync_all_btn.locator('svg.animate-spin').count() == 0

        page.wait_for_function(
            "el => el.textContent.trim() === 'Sync All'",
            arg=sync_all_label.element_handle(),
            timeout=2000,
        )
        assert sync_all_label.inner_text().strip() == "Sync All"
        assert sync_all_btn.is_enabled()

    def test_rapid_clicks_do_not_stack_resets(self, django_server, page):
        """Two rapid form submits within the queued window must clearTimeout
        the first timer so the button doesn't revert prematurely.

        We dispatch the submit event directly via JS rather than clicking
        twice, because the first click disables the button and a normal
        click on a disabled button is a no-op. Dispatching the event
        verifies the clearTimeout guard in the JS handler itself.
        """
        self._setup(django_server, page)

        blog_card = page.locator(
            '[data-repo-card][data-repo-name="AI-Shipping-Labs/blog"]'
        )
        # First sync-btn = 'Sync now' (second is 'Force resync').
        sync_btn = blog_card.locator('button.sync-btn').first
        sync_btn_text = sync_btn.locator('span.sync-btn-text')

        sync_btn_text.wait_for()
        text_handle = sync_btn_text.element_handle()

        # First submit — triggers the queued flash and a 1.5s timer.
        sync_btn.click()
        page.wait_for_function(
            "el => el.textContent.indexOf('Sync queued') !== -1",
            arg=text_handle,
            timeout=2000,
        )

        # Wait until the first queued state has survived the race window, then
        # dispatch a second submit on the same form.
        # If the previous timer was not cleared, it would fire ~500ms
        # after this point and the label would revert too early.
        first_submit_at = page.evaluate("Date.now()")
        page.wait_for_function(
            """
            startedAt => {
                const card = document.querySelector(
                  '[data-repo-card][data-repo-name="AI-Shipping-Labs/blog"]'
                );
                const el = card && card.querySelector(
                  'button.sync-btn span.sync-btn-text'
                );
                return el
                && Date.now() - startedAt >= 1000
                && el.textContent.includes('Sync queued');
            }
            """,
            arg=first_submit_at,
            timeout=1500,
        )
        page.evaluate(
            """
            const card = document.querySelector(
              '[data-repo-card][data-repo-name="AI-Shipping-Labs/blog"]'
            );
            const btn = card.querySelector('button.sync-btn');
            const form = btn.closest('form');
            form.dispatchEvent(
              new Event('submit', {bubbles: true, cancelable: true})
            );
            """
        )

        # 1100ms after the second submit (i.e., ~2100ms after the first
        # submit's timer was set), the label must still say "Sync queued"
        # — proves the second submit reset the timer.
        second_submit_at = page.evaluate("Date.now()")
        page.wait_for_function(
            """
            startedAt => {
                const card = document.querySelector(
                  '[data-repo-card][data-repo-name="AI-Shipping-Labs/blog"]'
                );
                const el = card && card.querySelector(
                  'button.sync-btn span.sync-btn-text'
                );
                return el
                && Date.now() - startedAt >= 1100
                && el.textContent.includes('Sync queued');
            }
            """,
            arg=second_submit_at,
            timeout=1600,
        )
        assert "Sync queued" in sync_btn_text.inner_text()

        # And it eventually reverts cleanly after the second timer fires.
        page.wait_for_function(
            "el => el.textContent.trim() === 'Sync now'",
            arg=text_handle,
            timeout=1500,
        )

    def test_dashboard_html_does_not_contain_syncing_label(
        self, django_server, page,
    ):
        """The 'Syncing...' / 'Syncing All...' labels and the inline
        spinner SVG inside .sync-btn must be gone from this code path."""
        self._setup(django_server, page)

        body = page.content()
        assert "Syncing..." not in body
        assert "Syncing All..." not in body

        # The .sync-btn buttons should have no .sync-spinner SVG inside.
        sync_btns = page.locator('button.sync-btn')
        for i in range(sync_btns.count()):
            assert sync_btns.nth(i).locator('.sync-spinner').count() == 0


# ---------------------------------------------------------------------------
# Scenario 14: Sync dashboard auto-refreshes while a sync is in flight (#243)
# ---------------------------------------------------------------------------


@pytest.mark.django_db(transaction=True)
class TestScenario14SyncDashboardAutoRefresh:
    """Sync dashboard polls itself while a row is 'running' and flips the
    pill to its final status without the operator pressing reload (#243).

    We don't run a real sync (the worker is not started in E2E); instead
    we set ``last_sync_status='running'`` on the row, load the dashboard
    so the JS poller starts, then flip the row to 'success' from the
    test process and assert the dashboard picks up the change within the
    poll interval.
    """

    def _setup(self, django_server, page):
        from integrations.models import ContentSource

        _clear_content_sources()
        _ensure_tiers()
        _create_staff_user("admin@test.com")
        # Single source pinned to 'running' so the poller starts immediately.
        source = ContentSource.objects.create(
            repo_name="AI-Shipping-Labs/blog",
            last_sync_status="running",
        )
        _login_admin_via_browser(page, django_server, "admin@test.com")
        page.goto(
            f"{django_server}/studio/sync/",
            wait_until="domcontentloaded",
        )
        return source

    def test_live_indicator_visible_while_a_source_is_running(
        self, django_server, page,
    ):
        """When the page loads with at least one running row, the Live
        indicator becomes visible and the poller flips its
        ``data-polling`` attribute to 'true'.
        """
        self._setup(django_server, page)

        live = page.locator('#sync-live-indicator')
        page.wait_for_function(
            "el => el && el.dataset.polling === 'true'",
            arg=live.element_handle(),
            timeout=2000,
        )
        assert live.is_visible()
        assert live.inner_text().strip().endswith("Live")

    def test_row_flips_from_running_to_success_without_reload(
        self, django_server, page,
    ):
        """The headline behavior: row shows 'running' → worker writes
        'success' → dashboard auto-refreshes the card and the pill flips,
        all without ``page.reload()``.
        """
        source = self._setup(django_server, page)

        # Pre-condition: the running card is on the page.
        card = page.locator('[data-repo-card][data-repo-name="AI-Shipping-Labs/blog"]')
        page.wait_for_function(
            "el => el && el.dataset.status === 'running'",
            arg=card.element_handle(),
            timeout=2000,
        )

        # Worker finishes — write the final status to the source row.
        # In a real sync this is what ``sync_content_source`` does in its
        # finally block.
        source.last_sync_status = "success"
        source.last_synced_at = timezone.now()
        source.save()

        # Within ~1 poll interval (3s) plus jitter the poller swaps the
        # cards section and the new card carries data-status="success".
        page.wait_for_function(
            (
                "() => {"
                "  const c = document.querySelector("
                "    '[data-repo-card][data-repo-name=\"AI-Shipping-Labs/blog\"]'"
                "  );"
                "  return c && c.dataset.status === 'success';"
                "}"
            ),
            timeout=8000,
        )

    def test_polling_stops_once_nothing_is_running(
        self, django_server, page,
    ):
        """After the row flips to success, ``data-any-running`` becomes
        'false' and the Live indicator hides again.
        """
        source = self._setup(django_server, page)

        # Wait for the first polling cycle to start.
        live = page.locator('#sync-live-indicator')
        page.wait_for_function(
            "el => el && el.dataset.polling === 'true'",
            arg=live.element_handle(),
            timeout=2000,
        )

        # Worker writes terminal status; poller should swap then stop.
        source.last_sync_status = "success"
        source.last_synced_at = timezone.now()
        source.save()

        page.wait_for_function(
            (
                "() => {"
                "  const s = document.getElementById('sync-repos-section');"
                "  return s && s.dataset.anyRunning === 'false';"
                "}"
            ),
            timeout=8000,
        )
        # Indicator hides shortly after (same JS callback).
        page.wait_for_function(
            "el => el && el.dataset.polling === 'false'",
            arg=live.element_handle(),
            timeout=2000,
        )
