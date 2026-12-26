"""Tests for RequestIdMiddleware and the gunicorn access-log contract."""

from unittest.mock import patch

from django.http import HttpResponse
from django.test import RequestFactory, SimpleTestCase

from website.gunicorn_logging import (
    RecipientTokenSafeLogger,
    is_token_bearing_path,
    redact_query_string,
    redact_token_path,
)
from website.request_id_middleware import RequestIdMiddleware

factory = RequestFactory()


def _respond(request):
    return HttpResponse('ok')


class RequestIdMiddlewareTest(SimpleTestCase):
    def test_valid_ids_propagate_to_response(self):
        request = factory.get(
            '/', HTTP_X_REQUEST_ID='req-1.0_A',
            HTTP_X_CORRELATION_ID='corr-2.0_B',
        )
        response = RequestIdMiddleware(_respond)(request)

        self.assertEqual(response['X-Request-ID'], 'req-1.0_A')
        self.assertEqual(response['X-Correlation-ID'], 'corr-2.0_B')
        self.assertEqual(request.request_id, 'req-1.0_A')

    def test_missing_ids_are_minted_and_correlated(self):
        request = factory.get('/')
        response = RequestIdMiddleware(_respond)(request)
        minted = response['X-Request-ID']

        self.assertTrue(minted)
        self.assertEqual(response['X-Correlation-ID'], minted)
        self.assertEqual(request.correlation_id, minted)

    def test_invalid_ids_are_replaced_not_echoed(self):
        request = factory.get(
            '/', HTTP_X_REQUEST_ID='has space',
            HTTP_X_CORRELATION_ID='also bad!',
        )
        response = RequestIdMiddleware(_respond)(request)

        self.assertNotEqual(response['X-Request-ID'], 'has space')
        self.assertEqual(response['X-Request-ID'], response['X-Correlation-ID'])


class RecipientTokenRedactionTest(SimpleTestCase):
    def test_token_segments_are_redacted(self):
        self.assertEqual(
            redact_token_path('/t/o/abc123.gif'),
            '/t/o/[token].gif',
        )
        self.assertEqual(
            redact_token_path('/t/c/abc123'),
            '/t/c/[token]',
        )
        self.assertEqual(
            redact_token_path('/unsubscribe/abc123'),
            '/unsubscribe/[token]',
        )
        self.assertEqual(
            redact_token_path('/book/reschedule/abc123'),
            '/book/reschedule/[token]',
        )
        self.assertEqual(
            redact_token_path('/blog/preview/12345678-1234-5678-9abc-123456789abc'),
            '/blog/preview/[token]',
        )
        self.assertTrue(is_token_bearing_path('/book/ics/abc123'))
        self.assertTrue(
            is_token_bearing_path(
                '/marketing-pages/preview/12345678-1234-5678-9abc-123456789abc'
            )
        )

    def test_plain_paths_are_untouched(self):
        self.assertEqual(redact_token_path('/about/'), '/about/')
        self.assertFalse(is_token_bearing_path('/about/'))
        self.assertTrue(is_token_bearing_path('/t/c/abc123'))

    def test_sensitive_query_values_are_redacted(self):
        self.assertEqual(
            redact_query_string(
                '?tag=ai&%65mail=person%40example.com&api_key=private&sig=abc'
            ),
            '?tag=ai&%65mail=[redacted]&api_key=[redacted]&sig=[redacted]',
        )

    def test_meta_click_ids_and_nested_return_values_are_redacted(self):
        logged = redact_query_string(
            '?fbclid=click&other=keep&next=%2Fcourses%2Faihero%3Ffbclid%3Dclick&_fbp=browser'
        )
        self.assertEqual(logged, '?fbclid=[redacted]&other=keep&next=[redacted]&_fbp=[redacted]')

    @patch(
        'gunicorn.glogging.Logger.atoms',
        return_value={
            'h': 'raw-proxy-address',
            'q': 'topic=ai&email=private%40example.com',
            'a': 'crawler\nforged "entry"',
            'U': '/book/confirmed/booking-secret',
        },
    )
    def test_access_log_atoms_use_coarse_ip_and_sanitized_values(self, _atoms):
        logger = object.__new__(RecipientTokenSafeLogger)
        atoms = logger.atoms(
            None,
            None,
            {
                'REMOTE_ADDR': '10.0.0.2',
                'HTTP_X_FORWARDED_FOR': '198.51.100.27',
                'PATH_INFO': '/book/confirmed/booking-secret',
            },
            0,
        )

        self.assertEqual(atoms['h'], '198.51.100.0/24')
        self.assertEqual(atoms['q'], 'topic=ai&email=[redacted]')
        self.assertEqual(atoms['a'], 'crawler forged \\"entry\\"')
        self.assertEqual(atoms['U'], '/book/confirmed/[token]')
