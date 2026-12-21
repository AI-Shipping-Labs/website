from django.shortcuts import render

from content.caching import cache_anonymous_page
from content.services.team import load_team


@cache_anonymous_page()
def about(request):
    """About page; the Team section comes from the top-level ``team/`` files."""
    context = {'team_members': load_team()}
    return render(request, 'content/about.html', context)
