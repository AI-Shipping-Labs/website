from django.test import SimpleTestCase

from website.request_ip import client_ip_from_environ, client_network_for_logging


class ProductionViewerIPTest(SimpleTestCase):
    def test_viewers_on_the_same_edge_have_distinct_keys(self):
        environ = {
            'HTTP_HOST': 'aishippinglabs.com',
            'REMOTE_ADDR': '10.0.0.2',
            'HTTP_X_FORWARDED_FOR': '192.0.2.17, 15.158.4.20',
            'HTTP_X_ORIGIN_VERIFY': 'verified-by-traefik',
        }
        for viewer, network in (
            ('198.51.100.40', '198.51.100.0/24'),
            ('2001:4860:abcd::2', '2001:4860:abcd::/64'),
        ):
            environ['HTTP_X_AISL_VIEWER_IP'] = viewer
            with self.subTest(viewer=viewer):
                self.assertEqual(client_ip_from_environ(environ), viewer)
                self.assertEqual(client_network_for_logging(environ), network)

    def test_unverified_or_malformed_viewer_header_is_ignored(self):
        environ = {
            'HTTP_HOST': 'aishippinglabs.com',
            'REMOTE_ADDR': '10.0.0.2',
            'HTTP_X_FORWARDED_FOR': '15.158.4.20',
            'HTTP_X_AISL_VIEWER_IP': '198.51.100.40',
        }
        self.assertEqual(client_ip_from_environ(environ), '15.158.4.20')
        environ['HTTP_X_ORIGIN_VERIFY'] = 'verified-by-traefik'
        environ['HTTP_X_AISL_VIEWER_IP'] = '198.51.100.40, 192.0.2.17'
        self.assertEqual(client_ip_from_environ(environ), '15.158.4.20')
