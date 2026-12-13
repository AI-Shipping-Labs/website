"""Sitemap for published config-driven 3-day challenges."""

from django.contrib.sitemaps import Sitemap

from content.challenges import challenge_public_path, list_published_challenges


class ChallengeSitemap(Sitemap):
    """Include only published challenges; draft previews never enter sitemaps."""

    changefreq = "weekly"
    priority = 0.7

    def items(self):
        return list_published_challenges()

    def location(self, item):
        return challenge_public_path(item)
