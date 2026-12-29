"""Routes for repository-backed standalone content pages."""

from django.urls import path

from content.buildcamp_help import BUILDCAMP_HELP_ROUTES
from content.views.buildcamp_help import buildcamp_help
from content.views.comparison_pages import ai_hero_comparison, buildcamp_vs_alternatives

urlpatterns = [
    *[
        path(f'buildcamp/{slug}', buildcamp_help, {'slug': slug}, name=name)
        for name, slug in BUILDCAMP_HELP_ROUTES.items()
    ],
    path('buildcamp/vs-alternatives', buildcamp_vs_alternatives, name='buildcamp_vs_alternatives'),
    path('ai-hero-comparison', ai_hero_comparison, name='ai_hero_comparison'),
]
