from django.shortcuts import render

from content.caching import cache_anonymous_page
from content.services.team import load_team


@cache_anonymous_page()
def about(request):
    """About page; the Team section comes from the top-level ``team/`` files."""
    team = load_team()
    context = {
        'team_members': team.members,
        'cofounder_credits': team.cofounders,
    }
    return render(request, 'content/about.html', context)
