"""Public confirmation for a signed AI Hero campaign link."""

from django.shortcuts import redirect, render
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_http_methods

from email_app.services.aihero_reactivation import redeem_reactivation

REACTIVATION_SESSION_KEY = "aihero_reactivation_token"


@never_cache
@require_http_methods(["GET", "POST"])
def aihero_reactivate(request):
    submitted = request.method == "POST"
    if submitted:
        redeem_reactivation(request.session.pop(REACTIVATION_SESSION_KEY, ""))
    if not submitted and "token" in request.GET:
        # Keep the bearer out of the page URL before any analytics scripts run.
        request.session[REACTIVATION_SESSION_KEY] = request.GET["token"][:512]
        response = redirect("aihero_reactivate")
    else:
        response = render(request, "content/aihero_reactivation.html", {
            "can_confirm": bool(request.session.get(REACTIVATION_SESSION_KEY)),
            "submitted": submitted,
        })
    response["Referrer-Policy"] = "no-referrer"
    response["X-Robots-Tag"] = "noindex, nofollow"
    return response
