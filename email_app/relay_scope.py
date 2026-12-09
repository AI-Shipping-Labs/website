"""The AISL scope on Relay: audience ``aisl`` with client slug ``aisl-website``.

Kept import-free so ``website/settings.py`` can read it. The contacts mirror
(``email_app.relay_sync``) and the package batch sends that service
announcements use (``COMMUNITY_BASE['RELAY_AUDIENCE']``/``['RELAY_CLIENT']``)
must name the same pair, so both read it from here.
"""

RELAY_AUDIENCE = "aisl"
RELAY_CLIENT = "aisl-website"
