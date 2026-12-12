"""Inclusion tags for the Product Shipping with AI course blocks.

The copy comes from ``content.product_shipping``, so the host templates change
by one tag call and their view modules stay untouched.
"""
from django import template

from content.product_shipping import blog_link_context, course_block_context

register = template.Library()


@register.inclusion_tag('content/_product_shipping_course_block.html')
def product_shipping_course_block(placement):
    """Render the course block. ``placement`` is ``home`` or ``about``."""
    return course_block_context(placement)


@register.inclusion_tag('content/_product_shipping_link.html')
def product_shipping_link():
    """Render the compact course link used at the end of the blog pages."""
    return blog_link_context()
