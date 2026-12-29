"""Template tags for the course landing blocks."""

import json

from django import template
from django.utils.html import strip_tags
from django.utils.safestring import mark_safe

from content.canonical_paths import course_canonical_path

register = template.Library()
register.simple_tag(course_canonical_path)


def build_faq_jsonld(faq):
    """Return schema.org FAQPage data for ``landing.faq`` entries."""
    questions = []
    for entry in faq:
        questions.append({
            '@type': 'Question',
            'name': entry['question'],
            'acceptedAnswer': {
                '@type': 'Answer',
                'text': strip_tags(entry.get('answer_html', '')).strip(),
            },
        })
    return {
        '@context': 'https://schema.org',
        '@type': 'FAQPage',
        'mainEntity': questions,
    }


@register.simple_tag
def course_faq_jsonld(faq):
    """Render the FAQPage JSON-LD script, or nothing without FAQ entries."""
    if not faq:
        return ''
    payload = json.dumps(build_faq_jsonld(faq), indent=2, ensure_ascii=False)
    # "</" cannot appear inside a script element; JSON allows the escape.
    payload = payload.replace('</', '<\\/')
    return mark_safe(
        f'<script type="application/ld+json">\n{payload}\n</script>',
    )
