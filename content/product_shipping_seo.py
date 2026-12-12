"""Course JSON-LD for the Product Shipping with AI hub.

The node is built only from module constants and carries one offer: direct
enrollment on Maven. The selected-place routes need an invitation, so they are
not offers a reader can buy.
"""
import json

from django.utils.safestring import mark_safe

from content.product_shipping import (
    COHORT_NAME,
    HUB_PATH,
    INSTRUCTOR,
    MAVEN_URL,
    META_DESCRIPTION,
    PRICE,
    PROFILE_URL,
    TITLE,
)
from integrations.config import site_base_url

DIRECT_ROUTE = PRICE['rows'][0]['route']
# The ISO dates and the unformatted $3,000 shown on the page.
COHORT_START = '2027-01-11'
COHORT_END = '2027-03-21'
DIRECT_PRICE = '3000'


def build_course_jsonld():
    """Return the Course node. Every value matches text visible on the page."""
    site_url = site_base_url().rstrip('/')
    return {
        '@context': 'https://schema.org',
        '@type': 'Course',
        'name': TITLE,
        'description': META_DESCRIPTION,
        'provider': {'@type': 'Person', 'name': INSTRUCTOR, 'url': PROFILE_URL},
        'url': f'{site_url}{HUB_PATH}',
        'offers': {
            '@type': 'Offer',
            'name': DIRECT_ROUTE,
            'price': DIRECT_PRICE,
            'priceCurrency': 'USD',
            'url': MAVEN_URL,
        },
        'hasCourseInstance': {
            '@type': 'CourseInstance',
            'name': COHORT_NAME,
            'startDate': COHORT_START,
            'endDate': COHORT_END,
        },
    }


def course_jsonld_html():
    """Return the JSON-LD script element for the hub page."""
    json_str = json.dumps(build_course_jsonld(), indent=2, ensure_ascii=False)
    return mark_safe(f'<script type="application/ld+json">\n{json_str}\n</script>')
