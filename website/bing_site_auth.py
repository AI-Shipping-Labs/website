"""Bing Webmaster Tools XML-file site verification (``/BingSiteAuth.xml``)."""

from django.http import HttpResponse
from django.views.decorators.http import require_GET

# Public verification code of the Bing Webmaster account orin@datatalks.club
# (the same value Bing shows as the msvalidate.01 meta tag). It is meant to be
# published; Bing re-checks the file, so keep it served after verification.
BING_SITE_AUTH_USER = '9D7341191E7D40AC802E2964DD66A339'

BING_SITE_AUTH_XML = (
    '<?xml version="1.0"?>\n'
    '<users>\n'
    f'\t<user>{BING_SITE_AUTH_USER}</user>\n'
    '</users>\n'
)


@require_GET
def bing_site_auth_xml(request):
    """Serve the Bing verification file at the site root."""
    return HttpResponse(BING_SITE_AUTH_XML, content_type='application/xml; charset=utf-8')
