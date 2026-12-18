from django import template

from content.knowledge_base_urls import page_url

register = template.Library()


@register.filter
def kb_page_url(page):
    """Slashless public path of a wiki or documentation page."""
    return page_url(page)
