"""Small first-party Pixel frame with a canonical URL and empty referrer."""

from django.http import HttpResponseNotFound
from django.shortcuts import render
from django.urls import reverse
from django.views.decorators.cache import never_cache
from django.views.decorators.clickjacking import xframe_options_sameorigin
from django.views.decorators.http import require_GET

from content.models import Course
from integrations.meta.attribution import COURSES, capture_landing, landing_slug
from integrations.meta.config import request_config
from integrations.meta.registration import (
    BROWSER_SESSION_KEY,
    COMPLETION_PATH,
    REGISTRATION_EVENT,
    consume_browser_registration,
)


def frame_context(request):
    if request.method != "GET" or request.path.startswith("/api/"):
        return {}
    slug = landing_slug(request)
    pending = request.session.get(BROWSER_SESSION_KEY)
    if not slug and not pending:
        return {}
    config = request_config(request)
    if not config:
        return {}
    context = {}
    if slug:
        request._meta_landing_config = config
        context["meta_course_frame_url"] = reverse("meta_measurement_frame", args=[slug])
    if pending:
        context["meta_registration_frame_url"] = reverse("meta_measurement_frame", args=["registration"])
    return context


class MetaLandingMiddleware:
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        response = self.get_response(request)
        config = getattr(request, "_meta_landing_config", None)
        if config and response.status_code == 200:
            capture_landing(request, response, config)
        return response


@require_GET
@never_cache
@xframe_options_sameorigin
def measurement_frame(request, surface):
    if request.headers.get("Sec-Fetch-Dest") != "iframe":
        return HttpResponseNotFound()
    if request.headers.get("Sec-Fetch-Site") != "same-origin":
        return HttpResponseNotFound()
    config = request_config(request)
    if not config or (surface != "registration" and not _published_landing(surface)):
        return HttpResponseNotFound()
    registration_id = consume_browser_registration(request, config)
    if surface == "registration" and not registration_id:
        return HttpResponseNotFound()
    response = render(request, "includes/meta_measurement_frame.html", {
        "meta_frame_config": _frame_payload(surface, registration_id, config),
    })
    response["Referrer-Policy"] = "no-referrer"
    return response


def _published_landing(surface):
    return surface in COURSES and Course.objects.filter(slug=surface, status="published").exists()


def _frame_payload(surface, registration_id, config):
    path = COMPLETION_PATH
    slug = ""
    if surface in COURSES:
        slug = surface
        path = reverse("course_detail", args=[slug])
    return {
        "datasetId": config.dataset_id,
        "slug": slug,
        "path": path,
        "registrationId": registration_id,
        "registrationEvent": REGISTRATION_EVENT,
        "intercepted": config.intercepted,
    }
