"""Choose the public learning pages that link to LLM Zoomcamp."""

from django import template

register = template.Library()

ZOOMCAMP_TOPICS = frozenset({'rag', 'agentic-rag', 'agents', 'ai-agents', 'llm-agents'})
# Some related catalog entries predate consistent topic tagging.
ZOOMCAMP_WORKSHOPS = frozenset({
    'cloudflare-workers-vectorize-agent',
    'end-to-end-agent-deployment',
    'lambda-agent-deployment',
    'vector-search-sqlite',
    'vercel-faq-agent',
})


@register.filter
def has_zoomcamp_workshop_link(workshop):
    """Match the workshop's topic tags and older related catalog entries."""
    if workshop.slug in ZOOMCAMP_WORKSHOPS:
        return True
    return bool(ZOOMCAMP_TOPICS.intersection(workshop.tags or ()))


@register.filter
def has_zoomcamp_course_link(course):
    """Match courses that cover RAG or agents, including both flagship courses."""
    if course.slug in ('ai-buildcamp', 'aihero'):
        return True
    return bool(ZOOMCAMP_TOPICS.intersection(course.tags or ()))
