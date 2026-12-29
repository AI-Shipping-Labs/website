"""Infer AI Hero control signup clicks on their first-party destinations."""

from urllib.parse import parse_qs, urlsplit

AIHERO_CONTROL_CAMPAIGN = 'aihero_video_a'
AIHERO_CONTROL_LANDING = '/courses/aihero'
AIHERO_SIGNUP_PATHS = frozenset({
    '/accounts/register/', '/accounts/google/login/', '/accounts/github/login/',
})


def aihero_control_signup_campaign(request, destination_campaign):
    """Return a visit-only campaign when the control link omitted the tag.

    Existing OAuth navigation can forward the tag itself. The usual UTM
    handler has already covered that case, including signup attribution.
    """
    if request.method != 'GET' or request.path not in AIHERO_SIGNUP_PATHS:
        return ''
    if destination_campaign or request.GET.getlist('next') != [AIHERO_CONTROL_LANDING]:
        return ''
    if getattr(getattr(request, 'user', None), 'is_authenticated', False):
        return ''
    try:
        referrer = urlsplit(request.META.get('HTTP_REFERER') or '')
    except ValueError:
        return ''
    if referrer.scheme != request.scheme or referrer.netloc.lower() != request.get_host().lower():
        return ''
    if referrer.path != AIHERO_CONTROL_LANDING:
        return ''
    if parse_qs(referrer.query).get('utm_campaign') != [AIHERO_CONTROL_CAMPAIGN]:
        return ''
    return AIHERO_CONTROL_CAMPAIGN
