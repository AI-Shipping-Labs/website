from types import SimpleNamespace
from unittest.mock import patch

from django.contrib.auth.models import AnonymousUser
from django.core.cache import cache
from django.db import connection
from django.template import engines
from django.test import RequestFactory, SimpleTestCase, TestCase

from scripts.request_stats import report
from website.request_timing import RequestTimingMiddleware, post_worker_init


class RequestTimingTests(TestCase):
    def test_components_and_identity_without_raw_parameters(self):
        def view(request):
            request._cached_user = SimpleNamespace(is_authenticated=True)
            request.resolver_match = SimpleNamespace(view_name="members:profile")
            with connection.cursor() as cursor:
                cursor.execute("SELECT 1")
            cache.get_many(["first", "second"])
            return engines["django"].from_string("hello").render()

        request = RequestFactory().get("/private/secret/")
        self.assertEqual(RequestTimingMiddleware(view)(request), "hello")
        meta = request.META
        self.assertEqual(meta["aisl.db_n"], "1")
        self.assertEqual(meta["aisl.cache_n"], "1")
        self.assertEqual(meta["aisl.render_n"], "1")
        self.assertEqual(meta["aisl.auth"], "user")
        self.assertEqual(meta["aisl.authenticated"], "1")
        self.assertEqual(meta["aisl.route"], "members:profile")
        self.assertEqual(meta["aisl.queue_ms"], "-")

    def test_anonymous_and_unresolved_are_distinct(self):
        request = RequestFactory().get("/")
        middleware = RequestTimingMiddleware(lambda request: None)
        with self.assertNumQueries(0):
            middleware(request)
            self.assertEqual(request.META["aisl.auth"], "-")
            request._cached_user = AnonymousUser()
            middleware(request)
        self.assertEqual(request.META["aisl.auth"], "anon")
        self.assertEqual(request.META["aisl.authenticated"], "0")
        self.assertEqual(request.META["aisl.db_n"], "0")


class SamplerTests(SimpleTestCase):
    def test_queue_reset_after_dispatch(self):
        from website.request_timing import _queue

        worker = SimpleNamespace(enqueue_req=lambda conn: None, handle=lambda conn: _queue.get())
        post_worker_init(worker)
        post_worker_init(worker)
        conn = SimpleNamespace()
        with patch("website.request_timing.perf_counter_ns", side_effect=[0, 7_000_000]):
            worker.enqueue_req(conn)
            self.assertEqual(worker.handle(conn), "7")
        self.assertEqual(_queue.get(), "-")

    def test_error_flood_and_polling_do_not_bias_signed_page_latency(self):
        def sample(duration, code=200, route="profile", renders=1):
            return (
                f' status={code} duration_ms={duration} auth=user authenticated=1 route="{route}" '
                f'queue_ms=3 app_ms=1 cpu_ms=1 db_n=4 db_ms=1 cache_n=1 cache_ms=0 render_ms=0 render_n={renders}'
            )

        lines = [sample(n) for n in range(1, 21)]
        lines.extend([sample(900, 400), sample(0, 200, "api_unread_count", 0), "invalid"])
        result = report(lines)
        pages = result["http_200_p50_p95"]["signed_rendered"]
        self.assertEqual(pages["duration_ms"], [10, 19])
        self.assertEqual(pages["sql_per_request"], 4)
        self.assertEqual(result["errors"], [[400, "profile", 1]])
        self.assertEqual(result["slowest_http_200"][0]["n"], 20)
        self.assertEqual(result["http_200_p50_p95"]["signed_poll"]["n"], 1)
