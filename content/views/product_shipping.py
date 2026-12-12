"""Public hub page for the Product Shipping with AI course."""
from django.shortcuts import render

from content.product_shipping import build_hub_context
from content.product_shipping_seo import course_jsonld_html


def product_shipping_hub(request):
    context = {**build_hub_context(), 'course_jsonld_html': course_jsonld_html()}
    return render(request, 'content/product_shipping_hub.html', context)
