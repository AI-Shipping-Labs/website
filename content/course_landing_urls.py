"""Public course overview routes shared by search and catalog visitors."""

from django.urls import path

from content.canonical_paths import BUILDCAMP_LANDING_ROUTE_NAME, BUILDCAMP_SLUG
from content.views.courses import course_detail
from content.views.product_shipping import product_shipping_hub

course_landing_urlpatterns = [
    path(BUILDCAMP_SLUG, course_detail, {'slug': BUILDCAMP_SLUG}, name=BUILDCAMP_LANDING_ROUTE_NAME),
    # Direct-access preview with the existing hub's canonical and enrollment links.
    path('product-shipping-with-ai', product_shipping_hub, name='product_shipping_preview'),
    # The literal hub path must stay above courses/<slug:slug>, or the
    # synced-course detail view would claim it and return 404.
    path('courses/product-shipping-with-ai', product_shipping_hub, name='product_shipping_hub'),
    path('courses/<slug:slug>', course_detail, name='course_detail'),
]
