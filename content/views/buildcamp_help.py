"""Public standalone Buildcamp help pages."""

from django.shortcuts import render

from content.buildcamp_help import build_help_page_context


def buildcamp_help(request, slug):
    context = build_help_page_context(slug)
    context['canonical_path'] = request.path
    return render(request, 'content/buildcamp_help.html', context)
