"""Django sitemaps for all public content."""

from community_base.knowledge_base.models import (
    SECTION_DOCS,
    SECTION_WIKI,
    KnowledgeBasePage,
)
from django.contrib.sitemaps import Sitemap
from django.urls import reverse

from content.buildcamp_help import BUILDCAMP_HELP_ROUTES
from content.canonical_paths import course_canonical_path
from content.challenge_sitemap import ChallengeSitemap
from content.knowledge_base_urls import page_url
from content.models import (
    Article,
    Course,
    MarketingPage,
    Project,
    Tutorial,
    Workshop,
)
from content.qa_hub import COURSE_GROUPS
from content.student_projects import (
    LEGACY_COHORT_1_PROJECT_SLUGS,
    STUDENT_PROJECTS,
    filter_opted_out_projects,
    get_student_project,
)
from content.student_projects.visibility import opted_out_repo_urls
from events.models import Event
from topics.models import STATUS_PUBLISHED, TopicPage


class ArticleSitemap(Sitemap):
    """Sitemap for all published articles, open and gated."""
    changefreq = 'weekly'
    priority = 0.8

    def items(self):
        return Article.objects.filter(
            published=True,
        ).order_by('-date')

    def lastmod(self, obj):
        return obj.updated_at

    def location(self, obj):
        return obj.get_absolute_url()


class CourseSitemap(Sitemap):
    """Sitemap for published courses (always public catalog)."""
    changefreq = 'weekly'
    priority = 0.9

    def items(self):
        return Course.objects.filter(
            status='published',
        ).order_by('-created_at')

    def lastmod(self, obj):
        return obj.updated_at

    def location(self, obj):
        return course_canonical_path(obj)


class EventSitemap(Sitemap):
    """Sitemap for event detail pages reachable by anonymous visitors."""
    changefreq = 'daily'
    priority = 0.7

    def items(self):
        return Event.objects.exclude(
            status='draft',
        ).exclude(
            status='cancelled', published=False,
        ).exclude(
            event_series__visibility='hidden',
        ).order_by('-start_datetime')

    def lastmod(self, obj):
        return obj.updated_at

    def location(self, obj):
        return obj.get_absolute_url()


class ProjectSitemap(Sitemap):
    """Sitemap for published, open projects."""
    changefreq = 'weekly'
    priority = 0.6

    def items(self):
        projects = Project.objects.filter(published=True, required_level=0)
        visible_showcase_slugs = {
            project.slug for project in filter_opted_out_projects(STUDENT_PROJECTS, opted_out_repo_urls())
        }
        hidden_redirect_slugs = set(LEGACY_COHORT_1_PROJECT_SLUGS) - visible_showcase_slugs
        return projects.exclude(slug__in=hidden_redirect_slugs).order_by('-date')

    def lastmod(self, obj):
        return obj.updated_at

    def location(self, obj):
        if obj.slug in LEGACY_COHORT_1_PROJECT_SLUGS:
            return get_student_project(obj.slug).get_absolute_url()
        return obj.get_absolute_url()


class TutorialSitemap(Sitemap):
    """Sitemap for published, open tutorials."""
    changefreq = 'weekly'
    priority = 0.7

    def items(self):
        return Tutorial.objects.filter(
            published=True,
            required_level=0,
        ).order_by('-date')

    def lastmod(self, obj):
        return obj.updated_at

    def location(self, obj):
        return obj.get_absolute_url()


class WorkshopSitemap(Sitemap):
    """Sitemap for published workshop landing pages."""
    changefreq = 'weekly'
    priority = 0.8

    def items(self):
        return Workshop.objects.filter(
            status='published',
        ).order_by('-date')

    def lastmod(self, obj):
        return obj.updated_at

    def location(self, obj):
        return obj.get_absolute_url()


class MarketingPageSitemap(Sitemap):
    """Sitemap for published standalone marketing pages."""
    changefreq = 'monthly'
    priority = 0.6

    def items(self):
        return MarketingPage.objects.filter(
            status='published',
            show_in_sitemap=True,
        ).order_by('public_path')

    def lastmod(self, obj):
        return obj.updated_at

    def location(self, obj):
        return obj.get_absolute_url()


class KnowledgeBaseSitemap(Sitemap):
    """Sitemap for one knowledge base section's published pages (#1685)."""
    changefreq = 'weekly'
    priority = 0.6
    section = ''

    def items(self):
        return KnowledgeBasePage.objects.filter(
            section=self.section,
            status='published',
        ).order_by('slug')

    def lastmod(self, obj):
        return obj.updated_at

    def location(self, obj):
        return page_url(obj)


class WikiPageSitemap(KnowledgeBaseSitemap):
    section = SECTION_WIKI


class DocsPageSitemap(KnowledgeBaseSitemap):
    section = SECTION_DOCS


class TopicsSitemap(Sitemap):
    """Sitemap for the open topics wiki: the hub plus published pages (#1804).

    The hub is itself a published TopicPage whose ``get_absolute_url`` is
    ``/topics/``, so one published-only query covers the hub and every
    detail page; drafts drop out with the status filter.
    """
    changefreq = 'weekly'
    priority = 0.6

    def items(self):
        return TopicPage.objects.filter(
            status=STATUS_PUBLISHED,
        ).order_by('slug')

    def lastmod(self, obj):
        return obj.updated_at

    def location(self, obj):
        return obj.get_absolute_url()


class StaticViewSitemap(Sitemap):
    """Sitemap for static pages."""
    changefreq = 'monthly'
    priority = 0.5

    def items(self):
        return [
            'home',
            'about',
            'pricing',
            'sprints_index',
            'bookclub_index',
            'blog_list',
            'student_projects_list',
            'courses_list',
            'product_shipping_hub',
            *BUILDCAMP_HELP_ROUTES,
            'buildcamp_programme',
            'buildcamp_vs_alternatives',
            'ai_hero_comparison',
            'events_list',
            'downloads_list',
            'tutorials_list',
            'workshops_list',
            'faq',
            # Issue #1712: the company-interviews list is open; the gated
            # /interview/companies/<slug> detail pages stay out (open-only
            # sitemap convention; #1723 owns the gated-URL policy).
            'company_interviews_list',
            'terms',
            'privacy',
            'impressum',
        ]

    def location(self, item):
        return reverse(item)


class QAHubSitemap(Sitemap):
    """Public course Q&A index and panel question pages."""
    changefreq = 'monthly'
    priority = 0.6

    def items(self):
        paths = [reverse('qa_index')]
        for group in COURSE_GROUPS:
            paths.extend(reverse('qa_question', args=[code]) for code in group.codes)
        return paths

    def location(self, item):
        return item


# Collected sitemaps dict for use in urls.py
sitemaps = {
    'articles': ArticleSitemap,
    'challenges': ChallengeSitemap,
    'courses': CourseSitemap,
    'events': EventSitemap,
    'projects': ProjectSitemap,
    'tutorials': TutorialSitemap,
    # List workshop landings only. Lessons are outside the public sitemap.
    'workshops': WorkshopSitemap,
    'marketing_pages': MarketingPageSitemap,
    'wiki_pages': WikiPageSitemap,
    'docs_pages': DocsPageSitemap,
    'topics': TopicsSitemap,
    'qa': QAHubSitemap,
    'static': StaticViewSitemap,
}
