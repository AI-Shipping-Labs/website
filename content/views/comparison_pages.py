"""Public course comparison pages backed by approved Markdown copy."""

from pathlib import Path

from django.shortcuts import render
from django.utils.safestring import mark_safe
from django.utils.text import Truncator

from content.utils.markdown import render_markdown, sanitize_html

COPY_DIR = Path(__file__).resolve().parents[1] / 'comparison_pages'


def buildcamp_vs_alternatives(request):
    return _comparison_page(request, 'buildcamp-vs-alternatives')


def ai_hero_comparison(request):
    return _comparison_page(request, 'ai-hero-comparison')


def _comparison_page(request, slug):
    source = (COPY_DIR / f'{slug}.md').read_text(encoding='utf-8')
    heading, body = source.split('\n\n', 1)
    title = heading.removeprefix('# ')
    intro = body.split('\n\n', 1)[0]
    context = {
        'title': title,
        'page_title': f'{title} | AI Shipping Labs',
        'meta_description': Truncator(intro).chars(160),
        'canonical_path': request.path,
        'body_html': mark_safe(sanitize_html(render_markdown(body))),
    }
    return render(request, 'content/comparison_page.html', context)
