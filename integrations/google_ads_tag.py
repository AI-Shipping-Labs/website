"""Resolve the dedicated Google Ads tag for consented production pages."""

import re

from integrations.config import get_config

_TAG_ID = re.compile(r"(?:AW-[0-9]{1,20}|GT-[A-Z0-9]{1,20})")
_PRODUCTION_HOST = "aishippinglabs.com"


def google_ads_tag_id(request, consent_granted):
    if not consent_granted or request.get_host().partition(":")[0] != _PRODUCTION_HOST:
        return ""
    tag_id = str(get_config("GOOGLE_ADS_TAG_ID", "")).strip()
    if _TAG_ID.fullmatch(tag_id):
        return tag_id
    return ""
