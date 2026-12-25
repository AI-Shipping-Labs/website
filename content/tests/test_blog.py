"""Tests for Articles (Blog) - issue #72.

Covers:
- Article model fields (cover_image_url, status, published_at, etc.)
- Markdown rendering with syntax highlighting
- Auto-generated fields on save (content_html, reading_time, description)
- Tag filtering on /blog via ?tag=X
- Related articles on detail page
- Admin CRUD (publish/unpublish actions)
- Title tag format on detail page
- Publish/unpublish model methods
"""

from datetime import date
from uuid import UUID

from django.contrib.auth import get_user_model
from django.test import Client, TestCase, tag

from content.models import Article
from content.models.article import render_markdown
from website.search_indexing import NOINDEX_ROBOTS_DIRECTIVE

User = get_user_model()


# --- Model field tests ---


@tag('core')
class ArticleFieldsTest(TestCase):
    """Test that Article has all required fields from issue #72."""

    def test_cover_image_url_field_exists(self):
        article = Article.objects.create(
            title='Test', slug='test-fields', date=date(2025, 1, 1),
            cover_image_url='https://example.com/image.png',
        )
        self.assertEqual(article.cover_image_url, 'https://example.com/image.png')

    def test_status_field_exists(self):
        article = Article.objects.create(
            title='Test', slug='test-status', date=date(2025, 1, 1),
            published=True,
        )
        self.assertEqual(article.status, 'published')

    def test_published_at_field_exists(self):
        article = Article.objects.create(
            title='Test', slug='test-pub-at', date=date(2025, 1, 1),
            published=True,
        )
        self.assertIsNotNone(article.published_at)

    def test_published_at_null_for_draft(self):
        article = Article.objects.create(
            title='Test', slug='test-draft-pub-at', date=date(2025, 1, 1),
            published=False,
        )
        self.assertIsNone(article.published_at)

    def test_tags_field_is_list(self):
        article = Article.objects.create(
            title='Test', slug='test-tags', date=date(2025, 1, 1),
            tags=['python', 'ai', 'mcp'],
            published=True,
        )
        self.assertEqual(article.tags, ['python', 'ai', 'mcp'])

    def test_preview_token_generated_unique_and_stable_on_save(self):
        first = Article.objects.create(
            title='First', slug='preview-token-first', date=date(2025, 1, 1),
        )
        second = Article.objects.create(
            title='Second', slug='preview-token-second', date=date(2025, 1, 1),
        )

        UUID(str(first.preview_token))
        self.assertNotEqual(first.preview_token, second.preview_token)

        original_token = first.preview_token
        first.title = 'First renamed'
        first.slug = 'preview-token-first-renamed'
        first.save()
        first.refresh_from_db()

        self.assertEqual(first.preview_token, original_token)


# --- Status/Published sync tests ---


@tag('core')
class ArticleStatusSyncTest(TestCase):
    """Test that status and published stay in sync."""

    def test_published_true_sets_status_published(self):
        article = Article.objects.create(
            title='Published', slug='pub-sync', date=date(2025, 1, 1),
            published=True,
        )
        self.assertEqual(article.status, 'published')

    def test_published_false_sets_status_draft(self):
        article = Article.objects.create(
            title='Draft', slug='draft-sync', date=date(2025, 1, 1),
            published=False,
        )
        self.assertEqual(article.status, 'draft')

    def test_published_true_sets_published_at(self):
        article = Article.objects.create(
            title='Test', slug='pub-at-sync', date=date(2025, 1, 1),
            published=True,
        )
        self.assertIsNotNone(article.published_at)

    def test_published_false_no_published_at(self):
        article = Article.objects.create(
            title='Test', slug='no-pub-at', date=date(2025, 1, 1),
            published=False,
        )
        self.assertIsNone(article.published_at)

    def test_publish_method(self):
        article = Article.objects.create(
            title='Test', slug='publish-method', date=date(2025, 1, 1),
            published=False,
        )
        self.assertFalse(article.published)
        article.publish()
        article.refresh_from_db()
        self.assertTrue(article.published)
        self.assertEqual(article.status, 'published')
        self.assertIsNotNone(article.published_at)

    def test_unpublish_method(self):
        article = Article.objects.create(
            title='Test', slug='unpublish-method', date=date(2025, 1, 1),
            published=True,
        )
        self.assertTrue(article.published)
        article.unpublish()
        article.refresh_from_db()
        self.assertFalse(article.published)
        self.assertEqual(article.status, 'draft')


# --- Markdown rendering tests ---


@tag('core')
class MarkdownRenderingTest(TestCase):
    """Test markdown rendering with syntax highlighting."""

    def test_headings_rendered(self):
        html = render_markdown('# Heading 1\n## Heading 2\n### Heading 3')
        self.assertIn('<h1 id="heading-1">Heading 1</h1>', html)
        self.assertIn('<h2 id="heading-2">Heading 2</h2>', html)
        self.assertIn('<h3 id="heading-3">Heading 3</h3>', html)

    def test_bold_italic_rendered(self):
        html = render_markdown('**bold** and *italic*')
        self.assertIn('<strong>bold</strong>', html)
        self.assertIn('<em>italic</em>', html)

    def test_links_rendered(self):
        # External links are rewritten to open in a new tab (issue #303),
        # so we assert on the href + Click here body and the
        # target/rel separately rather than on a literal anchor string.
        html = render_markdown('[Click here](https://example.com)')
        self.assertIn('href="https://example.com"', html)
        self.assertIn('>Click here</a>', html)
        self.assertIn('target="_blank"', html)

    def test_images_rendered(self):
        html = render_markdown('![Alt text](https://example.com/image.png)')
        self.assertIn('<img', html)
        self.assertIn('src="https://example.com/image.png"', html)

    def test_code_blocks_with_language(self):
        md = '```python\nprint("hello")\n```'
        html = render_markdown(md)
        # codehilite wraps code blocks in a div with class "codehilite"
        self.assertIn('codehilite', html)

    def test_code_blocks_have_syntax_classes(self):
        md = '```python\ndef hello():\n    return "world"\n```'
        html = render_markdown(md)
        # Pygments should add span elements with syntax classes
        self.assertIn('codehilite', html)
        # Should have actual syntax highlighting spans
        self.assertIn('<span', html)

    def test_fenced_code_without_language(self):
        md = '```\nsome code\n```'
        html = render_markdown(md)
        self.assertIn('code', html)

    def test_tables_rendered(self):
        md = '| A | B |\n|---|---|\n| 1 | 2 |'
        html = render_markdown(md)
        self.assertIn('<table>', html)
        self.assertIn('<td>1</td>', html)


@tag('core')
class ArticleSaveRendersMarkdownTest(TestCase):
    """Test that saving an article auto-renders markdown to HTML."""

    def test_content_html_generated_on_save(self):
        article = Article.objects.create(
            title='Test', slug='md-render', date=date(2025, 1, 1),
            content_markdown='# Hello\nThis is **bold** content.',
            published=True,
        )
        self.assertIn('<h1 id="hello">Hello</h1>', article.content_html)
        self.assertIn('<strong>bold</strong>', article.content_html)

    def test_reading_time_auto_calculated(self):
        # 200 words = 1 min read
        words = ' '.join(['word'] * 400)
        article = Article.objects.create(
            title='Test', slug='reading-time', date=date(2025, 1, 1),
            content_markdown=words,
            published=True,
        )
        self.assertEqual(article.reading_time, '2 min read')

    def test_description_auto_generated_from_markdown(self):
        article = Article.objects.create(
            title='Test', slug='auto-desc', date=date(2025, 1, 1),
            content_markdown='This is a long markdown body that will be used to auto-generate the description field.',
            published=True,
        )
        self.assertTrue(article.description.startswith('This is a long'))

    def test_description_derives_prose_without_event_widget_directive(self):
        article = Article.objects.create(
            title='Widget article', slug='widget-auto-desc',
            date=date(2025, 1, 1),
            content_markdown=(
                '# Widget article\n\nIntro **paragraph**.\n\n'
                '```eventwidget\nslug: active-or-inactive\n```\n\n'
                'Outro [paragraph](https://example.com).'
            ),
            published=True,
        )

        self.assertEqual(
            article.description,
            'Intro paragraph. Outro paragraph.',
        )
        self.assertNotIn('eventwidget', article.description)
        self.assertNotIn('slug:', article.description)
        self.assertNotIn('Loading', article.description)

    def test_update_fields_persists_clean_auto_description(self):
        article = Article.objects.create(
            title='Widget update', slug='widget-update-desc',
            date=date(2025, 1, 1), published=True,
        )
        article.content_markdown = (
            'Readable intro.\n\n'
            '```eventwidget\nslug: unknown-widget\n```\n\n'
            'Readable outro.'
        )
        article.save(update_fields=['content_markdown'])
        article.refresh_from_db()

        self.assertEqual(
            article.description,
            'Readable intro. Readable outro.',
        )

    def test_explicit_description_not_overridden(self):
        article = Article.objects.create(
            title='Test', slug='explicit-desc', date=date(2025, 1, 1),
            description='My custom description',
            content_markdown='Some content here',
            published=True,
        )
        self.assertEqual(article.description, 'My custom description')

    def test_syntax_highlighting_in_saved_html(self):
        md = '```python\ndef hello():\n    return "world"\n```'
        article = Article.objects.create(
            title='Code', slug='code-highlight', date=date(2025, 1, 1),
            content_markdown=md,
            published=True,
        )
        self.assertIn('codehilite', article.content_html)


# --- Tag filtering tests ---


@tag('core')
class BlogListTagFilteringTest(TestCase):
    """Test tag filtering on /blog via ?tag=X query param."""

    def setUp(self):
        self.client = Client()
        self.python_article = Article.objects.create(
            title='Python Tutorial',
            slug='python-tutorial',
            description='Learn Python',
            date=date(2025, 6, 15),
            tags=['python', 'tutorial'],
            published=True,
        )
        # Title deliberately avoids the string "AI Engineering", which is now
        # the AI Engineering topic pill label / card eyebrow chrome, so these
        # assertions stay specific to the article body (Rule 2).
        self.ai_article = Article.objects.create(
            title='Neural Networks Intro',
            slug='ai-engineering',
            description='AI stuff',
            date=date(2025, 6, 14),
            tags=['ai', 'engineering'],
            published=True,
        )
        self.both_article = Article.objects.create(
            title='Python AI',
            slug='python-ai',
            description='Python for AI',
            date=date(2025, 6, 13),
            tags=['python', 'ai'],
            published=True,
        )

    def test_no_filter_shows_all_articles(self):
        response = self.client.get('/blog')
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'Python Tutorial')
        self.assertContains(response, 'Neural Networks Intro')
        self.assertContains(response, 'Python AI')

    def test_filter_by_python_tag(self):
        response = self.client.get('/blog?tag=python')
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'Python Tutorial')
        self.assertContains(response, 'Python AI')
        self.assertNotContains(response, 'Neural Networks Intro')

    def test_filter_by_ai_tag(self):
        response = self.client.get('/blog?tag=ai')
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'Neural Networks Intro')
        self.assertContains(response, 'Python AI')
        self.assertNotContains(response, 'Python Tutorial')

    def test_filter_by_nonexistent_tag(self):
        response = self.client.get('/blog?tag=nonexistent')
        self.assertEqual(response.status_code, 200)
        self.assertNotContains(response, 'Python Tutorial')
        self.assertNotContains(response, 'Neural Networks Intro')

    def test_filter_by_nonexistent_tag_shows_empty_state_and_reset_link(self):
        response = self.client.get('/blog?tag=rust')
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'No articles found with the selected tags')
        self.assertContains(response, 'data-testid="member-empty-state"')
        self.assertContains(response, 'data-empty-kind="filter"')
        self.assertContains(response, 'href="/blog"')
        self.assertContains(response, 'View all articles')
        self.assertNotContains(response, 'Python Tutorial')

    def test_topic_pills_link_to_topic_filter(self):
        # The curated topic row links to ?topic=<slug>, not per-tag chips.
        # python -> Production & Infra, ai -> AI Engineering.
        response = self.client.get('/blog')
        content = response.content.decode()
        self.assertIn('/blog?topic=ai-engineering', content)
        self.assertIn('/blog?topic=production-infra', content)

    def test_card_shows_primary_topic_eyebrow(self):
        response = self.client.get('/blog')
        # Each card surfaces a non-clickable primary-topic eyebrow.
        self.assertContains(response, 'data-testid="blog-card-topic"')
        # both_article (python, ai) and ai_article map to AI Engineering.
        self.assertContains(response, 'AI Engineering')

    def test_current_tag_in_context(self):
        response = self.client.get('/blog?tag=python')
        self.assertEqual(response.context['current_tag'], 'python')
        self.assertEqual(response.context['selected_tags'], ['python'])


# --- Page-level tag filter row tests (issue #1319) ---


def _opening_anchor(content, testid):
    """Return the full opening <a ...> tag carrying the given data-testid."""
    marker = f'data-testid="{testid}"'
    idx = content.index(marker)
    start = content.rindex('<a ', 0, idx)
    end = content.index('>', idx)
    return content[start:end + 1]


@tag('core')
class BlogTopicFilterRowTest(TestCase):
    """The /blog page renders a curated topic pill row (Fable redesign)."""

    def setUp(self):
        self.client = Client()
        # python -> Production & Infra; tutorial -> no topic; ai -> AI Engineering.
        self.python_article = Article.objects.create(
            title='Python Tutorial', slug='python-tutorial-row',
            date=date(2025, 6, 15), tags=['python', 'tutorial'],
            published=True,
        )
        self.ai_article = Article.objects.create(
            title='AI Engineering', slug='ai-engineering-row',
            date=date(2025, 6, 14), tags=['ai'], published=True,
        )

    def test_filter_row_rendered_with_all_and_topic_pills(self):
        response = self.client.get('/blog')
        self.assertContains(response, 'data-testid="blog-tag-filter"')
        self.assertContains(response, 'data-testid="blog-topic-all"')
        # Curated topic pills, one per matching topic (not per raw tag).
        self.assertContains(response, 'data-testid="blog-topic-ai-engineering"')
        self.assertContains(response, 'data-testid="blog-topic-production-infra"')
        self.assertContains(response, 'AI Engineering')
        self.assertContains(response, 'Production &amp; Infra')
        # The old per-tag pills and caption are gone.
        self.assertNotContains(response, 'data-testid="blog-tag-python"')
        self.assertNotContains(response, 'data-testid="blog-tag-all"')
        self.assertNotContains(response, 'Filter by topic')

    def test_all_pill_active_when_no_topic_selected(self):
        response = self.client.get('/blog')
        all_pill = _opening_anchor(response.content.decode(), 'blog-topic-all')
        self.assertIn('aria-current="page"', all_pill)
        self.assertIn('bg-accent', all_pill)

    def test_selected_topic_pill_active_and_all_inactive(self):
        response = self.client.get('/blog?topic=ai-engineering')
        content = response.content.decode()
        # The selected topic pill is active.
        topic_pill = _opening_anchor(content, 'blog-topic-ai-engineering')
        self.assertIn('aria-current="page"', topic_pill)
        self.assertIn('bg-accent', topic_pill)
        # The All pill is no longer active.
        all_pill = _opening_anchor(content, 'blog-topic-all')
        self.assertNotIn('aria-current="page"', all_pill)
        self.assertNotIn('bg-accent', all_pill)

    def test_all_pill_links_to_unfiltered_blog(self):
        response = self.client.get('/blog?topic=ai-engineering')
        all_pill = _opening_anchor(response.content.decode(), 'blog-topic-all')
        self.assertIn('href="/blog"', all_pill)

    def test_topic_pill_links_to_topic_filter(self):
        response = self.client.get('/blog')
        pill = _opening_anchor(
            response.content.decode(), 'blog-topic-ai-engineering',
        )
        self.assertIn('href="/blog?topic=ai-engineering"', pill)

    def test_pills_use_accessible_focus_and_target_classes(self):
        response = self.client.get('/blog')
        all_pill = _opening_anchor(response.content.decode(), 'blog-topic-all')
        for css in (
            'min-h-[44px]',
            'focus-visible:ring-accent',
            'focus-visible:ring-offset-background',
        ):
            self.assertIn(css, all_pill)

    def test_filter_row_hidden_when_no_topics_match(self):
        Article.objects.all().delete()
        # Tag maps to no curated topic, so no pill should render.
        Article.objects.create(
            title='Untagged', slug='untagged-row',
            date=date(2025, 6, 15), tags=['some-unmapped-tag'], published=True,
        )
        response = self.client.get('/blog')
        self.assertNotContains(response, 'data-testid="blog-tag-filter"')
        self.assertNotContains(response, 'data-testid="blog-topic-all"')


# --- Curated topic (?topic=) filtering tests ---


@tag('core')
class BlogTopicFilterTest(TestCase):
    """`?topic=<slug>` is the primary single-select filter (Fable redesign)."""

    def setUp(self):
        self.client = Client()
        self.ai_article = Article.objects.create(
            title='Agents Deep Dive', slug='agents-deep-dive',
            date=date(2026, 3, 3), tags=['ai'], published=True,
        )
        self.infra_article = Article.objects.create(
            title='Cloud Infra Guide', slug='cloud-infra-guide',
            date=date(2026, 3, 2), tags=['aws'], published=True,
        )
        self.career_article = Article.objects.create(
            title='Landing A Role', slug='landing-a-role',
            date=date(2026, 3, 1), tags=['careers'], published=True,
        )

    def test_topic_filter_narrows_results(self):
        response = self.client.get('/blog?topic=ai-engineering')
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'Agents Deep Dive')
        self.assertNotContains(response, 'Cloud Infra Guide')
        self.assertNotContains(response, 'Landing A Role')

    def test_selected_topic_in_context(self):
        response = self.client.get('/blog?topic=ai-engineering')
        self.assertEqual(response.context['selected_topic'], 'ai-engineering')

    def test_active_pill_highlighted_when_topic_selected(self):
        response = self.client.get('/blog?topic=ai-engineering')
        content = response.content.decode()
        active = _opening_anchor(content, 'blog-topic-ai-engineering')
        self.assertIn('aria-current="page"', active)
        self.assertIn('bg-accent', active)
        all_pill = _opening_anchor(content, 'blog-topic-all')
        self.assertNotIn('aria-current="page"', all_pill)

    def test_unknown_topic_treated_as_no_filter(self):
        response = self.client.get('/blog?topic=does-not-exist')
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.context['selected_topic'], '')
        # All articles remain visible when the topic slug is invalid.
        self.assertContains(response, 'Agents Deep Dive')
        self.assertContains(response, 'Cloud Infra Guide')
        self.assertContains(response, 'Landing A Role')


# --- Related articles tests ---


class RelatedArticlesTest(TestCase):
    """Test related articles on blog detail page."""

    def setUp(self):
        self.client = Client()
        self.main_article = Article.objects.create(
            title='Main Article',
            slug='main-article',
            description='Main description',
            content_markdown='# Main\nContent here.',
            date=date(2025, 6, 15),
            tags=['python', 'ai'],
            published=True,
        )
        self.related1 = Article.objects.create(
            title='Related Python',
            slug='related-python',
            description='Related Python article',
            date=date(2025, 6, 14),
            tags=['python'],
            published=True,
        )
        self.related2 = Article.objects.create(
            title='Related AI',
            slug='related-ai',
            description='Related AI article',
            date=date(2025, 6, 13),
            tags=['ai', 'engineering'],
            published=True,
        )
        self.unrelated = Article.objects.create(
            title='Unrelated',
            slug='unrelated',
            description='Unrelated article',
            date=date(2025, 6, 12),
            tags=['golang'],
            published=True,
        )

    def test_related_articles_shown_on_detail(self):
        response = self.client.get('/blog/main-article')
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'Related content')
        self.assertContains(response, 'Related Python')
        self.assertContains(response, 'Related AI')

    def test_unrelated_article_not_shown(self):
        response = self.client.get('/blog/main-article')
        self.assertNotContains(response, 'Unrelated')

    def test_article_not_related_to_itself(self):
        related = self.main_article.get_related_articles()
        self.assertNotIn(self.main_article, related)

    def test_no_related_articles_section_when_none(self):
        response = self.client.get('/blog/unrelated')
        self.assertNotContains(response, 'Related Articles')

    def test_related_articles_limited_to_3(self):
        # Create 5 related articles
        for i in range(5):
            Article.objects.create(
                title=f'Extra Related {i}',
                slug=f'extra-related-{i}',
                date=date(2025, 6, 1),
                tags=['python'],
                published=True,
            )
        related = self.main_article.get_related_articles(limit=3)
        self.assertEqual(related.count(), 3)

    def test_unpublished_articles_not_in_related(self):
        Article.objects.create(
            title='Unpublished Related',
            slug='unpublished-related',
            date=date(2025, 6, 10),
            tags=['python', 'ai'],
            published=False,
        )
        related = self.main_article.get_related_articles()
        slugs = [a.slug for a in related]
        self.assertNotIn('unpublished-related', slugs)

    def test_no_tags_returns_empty(self):
        article = Article.objects.create(
            title='No Tags',
            slug='no-tags',
            date=date(2025, 6, 1),
            tags=[],
            published=True,
        )
        related = article.get_related_articles()
        self.assertEqual(related.count(), 0)


# --- Blog listing display tests ---


class BlogListDisplayTest(TestCase):
    """Test that blog listing shows required fields."""

    def setUp(self):
        self.client = Client()
        self.article = Article.objects.create(
            title='Full Article',
            slug='full-article',
            description='Full description',
            cover_image_url='https://example.com/cover.jpg',
            date=date(2025, 6, 15),
            author='Test Author',
            tags=['python', 'ai'],
            published=True,
        )

    def test_shows_title(self):
        response = self.client.get('/blog')
        self.assertContains(response, 'Full Article')

    def test_shows_description(self):
        response = self.client.get('/blog')
        self.assertContains(response, 'Full description')

    def test_shows_author(self):
        response = self.client.get('/blog')
        self.assertContains(response, 'Test Author')

    def test_shows_date(self):
        response = self.client.get('/blog')
        self.assertContains(response, 'June 15, 2025')

    def test_shows_topic_eyebrow(self):
        # Per-card raw-tag chips were replaced by a single primary-topic
        # eyebrow (article tags python, ai -> AI Engineering).
        response = self.client.get('/blog')
        self.assertContains(response, 'data-testid="blog-card-topic"')
        self.assertContains(response, 'AI Engineering')

    def test_listing_uses_text_first_rows_without_cover_image(self):
        response = self.client.get('/blog')
        self.assertNotContains(response, 'https://example.com/cover.jpg')

    def test_empty_blog_shows_archive_empty_state_without_inline_newsletter_cta(self):
        Article.objects.all().delete()
        response = self.client.get('/blog')
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'Browse all articles as the archive grows.')
        self.assertContains(response, 'data-testid="member-empty-state"')
        self.assertContains(response, 'data-empty-kind="fresh"')
        self.assertNotContains(response, 'Get articles in the Friday newsletter')
        main_html = response.content.decode().split('<main', 1)[1].split('</main>', 1)[0]
        self.assertNotIn('href="/#newsletter"', main_html)

    # Listing-page lock icon and tier-name badge tests removed in #261:
    # `playwright_tests/test_articles_blog.py` exercises the lock icon
    # rendering, and `BlogDetailAccessControlTest` keeps the gating
    # smoke at the detail-view layer. Listing-page string-match tests
    # only verified that the template literal exists (Rule 4).


# --- Title tag tests ---


class BlogDetailTitleTagTest(TestCase):
    """Test that detail page title follows '{Article Title} | AI Shipping Labs' format."""

    def setUp(self):
        self.client = Client()
        self.article = Article.objects.create(
            title='My Great Article',
            slug='my-great-article',
            description='Description',
            content_markdown='Content here',
            date=date(2025, 6, 15),
            published=True,
        )

    def test_title_tag_format(self):
        response = self.client.get('/blog/my-great-article')
        self.assertEqual(response.status_code, 200)
        content = response.content.decode()
        self.assertIn('<title>My Great Article | AI Shipping Labs</title>', content)


# --- Blog detail display tests ---


class BlogDetailDisplayTest(TestCase):
    """Test that blog detail page shows all required elements."""

    def setUp(self):
        self.client = Client()
        self.article = Article.objects.create(
            title='Detail Article',
            slug='detail-article',
            description='Detail description',
            content_markdown='# Hello\n\nThis is the **full** content.\n\n```python\nprint("hello")\n```',
            cover_image_url='https://example.com/detail-cover.jpg',
            date=date(2025, 6, 15),
            author='Detail Author',
            tags=['python', 'tutorial'],
            published=True,
        )

    def test_shows_cover_image(self):
        response = self.client.get('/blog/detail-article')
        self.assertContains(response, 'https://example.com/detail-cover.jpg')

    def test_shows_author(self):
        response = self.client.get('/blog/detail-article')
        self.assertContains(response, 'Detail Author')

    def test_shows_rendered_markdown(self):
        response = self.client.get('/blog/detail-article')
        content = response.content.decode()
        self.assertIn('<h1 id="hello">Hello</h1>', content)
        self.assertIn('<strong>full</strong>', content)

    def test_shows_syntax_highlighted_code(self):
        response = self.client.get('/blog/detail-article')
        content = response.content.decode()
        self.assertIn('codehilite', content)

    def test_tag_links_point_to_filter(self):
        response = self.client.get('/blog/detail-article')
        content = response.content.decode()
        # Detail chips still link to the legacy ?tag= filter, wrapped in the
        # article-tags container and humanized for display.
        self.assertContains(response, 'data-testid="article-tags"')
        self.assertIn('?tag=python', content)
        self.assertIn('?tag=tutorial', content)
        self.assertContains(response, 'Python')
        self.assertContains(response, 'Tutorial')

    def test_widget_directive_absent_from_header_metadata_and_excerpts(self):
        article = Article.objects.create(
            title='Widget metadata', slug='widget-metadata',
            date=date(2025, 6, 15), published=True,
            content_markdown=(
                'Reader-facing intro.\n\n'
                '```eventwidget\nslug: any-widget-state\n```\n\n'
                'Reader-facing outro.'
            ),
        )

        detail = self.client.get(article.get_absolute_url())
        self.assertContains(
            detail,
            'data-testid="article-description">'
            'Reader-facing intro. Reader-facing outro.</p>',
        )
        self.assertContains(detail, 'data-event-widget="any-widget-state"')
        detail_html = detail.content.decode()
        self.assertNotIn('```eventwidget', detail_html)
        self.assertNotIn('slug: any-widget-state', detail_html)

        listing = self.client.get('/blog')
        self.assertContains(
            listing,
            'Reader-facing intro. Reader-facing outro.',
        )
        self.assertNotContains(listing, 'eventwidget')

    # Detail-page gating CTA test removed in #261: covered at the
    # detail layer by `BlogDetailAccessControlTest` and end-to-end by
    # `playwright_tests/test_access_control.py::TestScenario2FreeMemberHitsBasicGatedArticle`.


# --- Admin tests ---


class ArticleAdminTest(TestCase):
    """Test admin CRUD for articles."""

    def setUp(self):
        self.client = Client()
        self.admin_user = User.objects.create_superuser(
            email='admin@test.com', password='testpass',
        )
        self.client.login(email='admin@test.com', password='testpass')

    def test_admin_create_article(self):
        self.client.post('/admin/content/article/add/', {
            'title': 'New Article',
            'slug': 'new-article',
            'description': 'A new article',
            'content_markdown': '# New\nContent here.',
            'cover_image_url': '',
            'author': 'Admin',
            'tags': '[]',
            'required_level': 0,
            'published': True,
            'date': '2025-06-15',
        })
        self.assertEqual(Article.objects.filter(slug='new-article').count(), 1)
        article = Article.objects.get(slug='new-article')
        self.assertEqual(article.title, 'New Article')

    def test_admin_publish_action(self):
        article = Article.objects.create(
            title='Draft', slug='draft-action', date=date(2025, 6, 15),
            published=False,
        )
        self.client.post('/admin/content/article/', {
            'action': 'publish_articles',
            '_selected_action': [article.pk],
        })
        article.refresh_from_db()
        self.assertTrue(article.published)
        self.assertEqual(article.status, 'published')
        self.assertIsNotNone(article.published_at)
        self.assertContains(self.client.get('/blog'), 'Draft')
        self.assertEqual(self.client.get('/blog/draft-action').status_code, 200)

    def test_admin_unpublish_action(self):
        article = Article.objects.create(
            title='Published', slug='published-action', date=date(2025, 6, 15),
            published=True,
        )
        self.assertContains(self.client.get('/blog'), 'Published')
        self.client.post('/admin/content/article/', {
            'action': 'unpublish_articles',
            '_selected_action': [article.pk],
        })
        article.refresh_from_db()
        self.assertFalse(article.published)
        self.assertEqual(article.status, 'draft')
        self.assertNotContains(self.client.get('/blog'), 'Published')
        self.assertEqual(self.client.get('/blog/published-action').status_code, 404)

    def test_admin_list_filter_by_status(self):
        Article.objects.create(
            title='Draft Article', slug='filter-draft',
            date=date(2025, 6, 15), published=False,
        )
        Article.objects.create(
            title='Published Article', slug='filter-pub',
            date=date(2025, 6, 15), published=True,
        )
        response = self.client.get('/admin/content/article/?status__exact=published')
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'Published Article')
        self.assertNotContains(response, 'Draft Article')

    def test_admin_search(self):
        Article.objects.create(
            title='Searchable Article', slug='searchable',
            description='find me', date=date(2025, 6, 15),
            published=True,
        )
        Article.objects.create(
            title='Hidden Article', slug='hidden-search',
            description='other', date=date(2025, 6, 15),
            published=True,
        )
        response = self.client.get('/admin/content/article/?q=Searchable')
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'Searchable Article')
        self.assertNotContains(response, 'Hidden Article')


# --- Sorting tests ---


@tag('core')
class BlogListSortingTest(TestCase):
    """Test that articles are sorted by date descending."""

    def setUp(self):
        self.client = Client()
        self.old_article = Article.objects.create(
            title='Old Article',
            slug='old-article',
            date=date(2025, 1, 1),
            published=True,
        )
        self.new_article = Article.objects.create(
            title='New Article',
            slug='new-article',
            date=date(2025, 6, 15),
            published=True,
        )

    def test_newer_article_appears_first(self):
        response = self.client.get('/blog')
        content = response.content.decode()
        new_pos = content.index('New Article')
        old_pos = content.index('Old Article')
        self.assertLess(new_pos, old_pos)


# --- Draft article visibility tests ---


@tag('core')
class DraftArticleVisibilityTest(TestCase):
    """Test that draft articles are not visible on public pages."""

    def setUp(self):
        self.client = Client()
        self.draft = Article.objects.create(
            title='Draft Article',
            slug='draft-visibility',
            date=date(2025, 6, 15),
            published=False,
        )

    def test_draft_not_in_listing(self):
        response = self.client.get('/blog')
        self.assertNotContains(response, 'Draft Article')

    def test_draft_returns_404_on_detail(self):
        response = self.client.get('/blog/draft-visibility')
        self.assertEqual(response.status_code, 404)

    def test_draft_preview_token_renders_full_gated_article_for_anonymous(self):
        self.draft.required_level = 10
        self.draft.content_markdown = '# Private Draft\n\nFull draft body.'
        self.draft.save()

        response = self.client.get(self.draft.get_preview_url())

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'Draft preview')
        self.assertContains(response, '<h1 id="private-draft">Private Draft</h1>')
        self.assertContains(response, 'Full draft body.')
        self.assertNotContains(response, 'Upgrade to Main')
        self.assertEqual(
            response.headers['X-Robots-Tag'],
            NOINDEX_ROBOTS_DIRECTIVE,
        )

    def test_preview_page_omits_discovery_seo_for_draft(self):
        response = self.client.get(self.draft.get_preview_url())
        content = response.content.decode()

        self.assertIn('name="robots" content="noindex,nofollow"', content)
        self.assertNotIn('<link rel="canonical"', content)
        self.assertNotIn('property="og:url"', content)
        self.assertNotIn('application/ld+json', content)
        self.assertNotIn(str(self.draft.preview_token), self.client.get('/blog').content.decode())
        self.assertNotIn(str(self.draft.preview_token), self.client.get('/sitemap.xml').content.decode())

    def test_unknown_preview_token_404s(self):
        response = self.client.get('/blog/preview/00000000-0000-4000-8000-000000000000')
        self.assertEqual(response.status_code, 404)

    def test_published_preview_token_redirects_to_canonical_article(self):
        self.draft.publish()
        response = self.client.get(self.draft.get_preview_url())
        self.assertRedirects(
            response,
            '/blog/draft-visibility',
            fetch_redirect_response=False,
        )

    def test_unpublishing_makes_existing_preview_token_work_again(self):
        token = self.draft.preview_token
        self.draft.publish()
        self.draft.unpublish()
        self.draft.refresh_from_db()

        self.assertEqual(self.draft.preview_token, token)
        self.assertEqual(self.client.get('/blog/draft-visibility').status_code, 404)
        response = self.client.get(self.draft.get_preview_url())
        self.assertEqual(response.status_code, 200)


# --- Conversions from playwright_tests/test_seo_tags.py (issue #256) ---


class BlogTagFilterTest(TestCase):
    """Behaviour previously covered by Playwright Scenarios 3, 4, 5, 6, 11
    on /blog. Tag filtering uses ?tag=X query params and resolves entirely
    server-side, so no JS is needed.
    """

    def test_single_tag_filter_narrows_results(self):
        # Replaces playwright_tests/test_seo_tags.py::TestScenario3SingleTagFilter::test_single_tag_filter_narrows_results
        Article.objects.create(
            title='Python Basics', slug='python-basics',
            description='Learn Python basics.',
            date=date(2026, 1, 3), tags=['python'], published=True,
        )
        Article.objects.create(
            title='AI Overview', slug='ai-overview',
            description='Overview of AI concepts.',
            date=date(2026, 1, 2), tags=['ai'], published=True,
        )
        Article.objects.create(
            title='Python AI', slug='python-ai',
            description='Python for AI.',
            date=date(2026, 1, 1), tags=['python', 'ai'], published=True,
        )

        # Unfiltered: all three articles visible.
        all_articles = self.client.get('/blog')
        self.assertContains(all_articles, 'Python Basics')
        self.assertContains(all_articles, 'AI Overview')
        self.assertContains(all_articles, 'Python AI')

        # Following ?tag=python: only python-tagged articles remain.
        filtered = self.client.get('/blog?tag=python')
        self.assertContains(filtered, 'Python Basics')
        self.assertContains(filtered, 'Python AI')
        self.assertNotContains(filtered, 'AI Overview')

    def test_multi_tag_filter_narrows_to_intersection(self):
        # Replaces playwright_tests/test_seo_tags.py::TestScenario4MultiTagAndLogic::test_multi_tag_filter_narrows_to_intersection
        Article.objects.create(
            title='Python Basics', slug='python-basics',
            date=date(2026, 1, 3), tags=['python'], published=True,
        )
        Article.objects.create(
            title='AI Overview', slug='ai-overview',
            date=date(2026, 1, 2), tags=['ai'], published=True,
        )
        Article.objects.create(
            title='Python AI', slug='python-ai',
            date=date(2026, 1, 1), tags=['python', 'ai'], published=True,
        )

        # Filtering on python alone keeps the two python articles.
        python_only = self.client.get('/blog?tag=python')
        self.assertContains(python_only, 'Python Basics')
        self.assertContains(python_only, 'Python AI')

        # Adding the ai filter narrows the result to the intersection.
        both = self.client.get('/blog?tag=python&tag=ai')
        self.assertContains(both, 'Python AI')
        self.assertNotContains(both, 'Python Basics')
        self.assertNotContains(both, 'AI Overview')

        # Both selected tags are reflected in the view context.
        self.assertEqual(
            sorted(both.context['selected_tags']), ['ai', 'python'],
        )

    def test_remove_tag_filter_and_clear_all(self):
        # Replaces playwright_tests/test_seo_tags.py::TestScenario5RemoveTagFilter::test_remove_tag_filter_and_clear_all
        Article.objects.create(
            title='Python AI', slug='python-ai',
            date=date(2026, 1, 2), tags=['python', 'ai'], published=True,
        )
        Article.objects.create(
            title='Python Basics', slug='python-basics',
            date=date(2026, 1, 1), tags=['python'], published=True,
        )

        # Both filters applied → only the article with both tags.
        both = self.client.get('/blog?tag=python&tag=ai')
        self.assertContains(both, 'Python AI')
        self.assertNotContains(both, 'Python Basics')

        # Removing the ai filter broadens results to all python articles.
        python_only = self.client.get('/blog?tag=python')
        self.assertEqual(python_only.context['selected_tags'], ['python'])
        self.assertContains(python_only, 'Python AI')
        self.assertContains(python_only, 'Python Basics')

        # Clearing all filters returns the full listing.
        cleared = self.client.get('/blog')
        self.assertEqual(cleared.context['selected_tags'], [])
        self.assertContains(cleared, 'Python AI')
        self.assertContains(cleared, 'Python Basics')

    def test_tag_filter_on_blog(self):
        # Replaces playwright_tests/test_seo_tags.py::TestScenario6TagFiltersAcrossPages::test_tag_filter_on_blog
        Article.objects.create(
            title='Python Article', slug='python-article',
            date=date(2026, 1, 1), tags=['python'], published=True,
        )
        Article.objects.create(
            title='Go Article', slug='go-article',
            date=date(2026, 1, 2), tags=['go'], published=True,
        )

        # The curated topic row links to ?topic=<slug> (python -> Production
        # & Infra); the legacy ?tag= filter still resolves inbound links.
        listing = self.client.get('/blog')
        self.assertContains(listing, '/blog?topic=production-infra')

        # Following that filter shows only the python article.
        filtered = self.client.get('/blog?tag=python')
        self.assertContains(filtered, 'Python Article')
        self.assertNotContains(filtered, 'Go Article')

    def test_article_detail_tag_chip_links_to_filtered_blog(self):
        # Replaces playwright_tests/test_seo_tags.py::TestScenario11TagChipOnArticleDetail::test_tag_chip_navigates_to_filtered_blog
        Article.objects.create(
            title='AI Patterns', slug='ai-patterns',
            description='Patterns for AI systems.',
            content_markdown='# AI Patterns\n\nContent about AI patterns.',
            date=date(2026, 2, 10),
            tags=['ai', 'design-patterns'], published=True,
        )
        Article.objects.create(
            title='Design Patterns Explained',
            slug='design-patterns-explained',
            description='Explaining common design patterns.',
            content_markdown='# Design Patterns\n\nContent.',
            date=date(2026, 2, 5),
            tags=['design-patterns'], published=True,
        )

        # The article detail surfaces a tag chip linking to /blog?tag=design-patterns.
        detail = self.client.get('/blog/ai-patterns')
        self.assertEqual(detail.status_code, 200)
        self.assertContains(detail, 'AI Patterns')
        self.assertContains(detail, 'data-testid="article-tags"')
        self.assertContains(detail, '?tag=design-patterns')
        # The chip label is humanized, not the raw slug.
        self.assertContains(detail, 'Design Patterns')

        # Following that link lands on a blog listing showing both
        # design-patterns articles.
        filtered = self.client.get('/blog?tag=design-patterns')
        self.assertContains(filtered, 'AI Patterns')
        self.assertContains(filtered, 'Design Patterns Explained')
