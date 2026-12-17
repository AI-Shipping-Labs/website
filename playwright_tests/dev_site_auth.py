"""Preemptive BasicAuth for browser requests to the protected dev site.

The proxy in front of ``dev.aishippinglabs.com`` routes by the presence of an
``Authorization`` header: requests that already carry Basic credentials take an
unlimited authenticated router, and everything else takes an unauthenticated
router guarded by one rate-limit bucket shared by the whole host. That limit
exists to slow credential guessing, not the scheduled suite.

Playwright's ``http_credentials`` does not cover browser traffic on the first
request. Chromium attaches the header only after a ``401`` challenge, and the
``send`` option applies to ``APIRequestContext`` alone. Every fresh browser
context therefore opened with one unauthenticated navigation. When the shared
bucket happened to be empty, that navigation got ``429`` instead of ``401``:
no challenge, no credentials, and the test failed with ``returned 429``.
Failed tests finish quickly, so back-to-back contexts kept the bucket empty and
one rejection cascaded through a whole shard.

This module closes that gap for the suite only. A context route adds the
Authorization header to each request for the dev origin before it leaves the
browser, so the suite never waits on the unauthenticated bucket. The pattern is
scoped to the dev origin: CDN assets, embeds, and any other origin are not
routed and never receive the credential.
"""

from __future__ import annotations

import base64


def basic_authorization(credentials):
    """Return the HTTP Basic ``Authorization`` value for ``credentials``."""
    pair = f"{credentials['username']}:{credentials['password']}"
    return f"Basic {base64.b64encode(pair.encode()).decode()}"


def _continue_with_authorization(route, authorization):
    headers = dict(route.request.all_headers())
    # A request that brings its own Authorization (an API bearer token, for
    # example) keeps it: the dev credential is a default, never an override.
    headers.setdefault("authorization", authorization)
    route.continue_(headers=headers)


def install_preemptive_authorization(context, credentials):
    """Send dev-site BasicAuth on every ``context`` request, first one included."""
    authorization = basic_authorization(credentials)
    context.route(
        f"{credentials['origin']}/**",
        lambda route: _continue_with_authorization(route, authorization),
    )
    return context
