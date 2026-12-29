"""Published Buildcamp help copy and routes."""

from pathlib import Path

from django.utils.safestring import mark_safe

from content.utils.markdown import markdown_to_plain_text, render_markdown, sanitize_html

BUILDCAMP_HELP_ROUTES = {
    'buildcamp_price': 'price',
    'buildcamp_dates': 'dates',
    'buildcamp_format': 'format',
    'buildcamp_prerequisites': 'prerequisites',
    'buildcamp_enrolment': 'enrolment',
}


def build_help_page_context(slug):
    source = Path(__file__).with_name(f'{slug}.md').read_text(encoding='utf-8')
    heading, body = source.split('\n\n', 1)
    title = heading.removeprefix('# ')
    answer, details = body.split('\n', 1)
    # Keep the opening answer and its follow-up on separate lines in the browser.
    body_html = sanitize_html(render_markdown(f'{answer}  \n{details}'))
    return {
        'title': title,
        'page_title': f'{title} | AI Shipping Labs',
        'meta_description': markdown_to_plain_text(answer),
        'body_html': mark_safe(body_html),
    }
