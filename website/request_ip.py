"""Deployment-aware client IP resolution for abuse controls."""

import ipaddress

# Traefik appends the observed peer to X-Forwarded-For. On the production
# CloudFront path that peer is an edge address.
TRUSTED_PROXY_HOPS = 1
PRODUCTION_EDGE_HOSTS = {'aishippinglabs.com', 'www.aishippinglabs.com'}


def _valid_ip(value):
    try:
        return str(ipaddress.ip_address(str(value or '').strip()))
    except ValueError:
        return ''


def client_ip_from_request(request):
    """Resolve the viewer on production or the observed peer on other paths."""
    return client_ip_from_environ(request.META)


def _cloudfront_viewer(environ):
    # These public hosts reach Gunicorn through the Traefik router that checks
    # the origin secret. CloudFront inserts that secret and overwrites the
    # viewer header. Dev and direct connections retain the one-hop policy.
    host = environ.get('HTTP_HOST', '').lower()
    if host not in PRODUCTION_EDGE_HOSTS or not environ.get('HTTP_X_ORIGIN_VERIFY'):
        return ''
    return _valid_ip(environ.get('HTTP_X_AISL_VIEWER_IP'))


def client_ip_from_environ(environ):
    return client_ip_from_addresses(
        environ.get('REMOTE_ADDR'),
        environ.get('HTTP_X_FORWARDED_FOR', ''),
        viewer=_cloudfront_viewer(environ),
    )


def client_ip_from_addresses(remote_address, forwarded_for='', *, viewer=''):
    """Resolve one trusted proxy hop from a remote address and forwarded list."""
    remote = _valid_ip(remote_address)
    if not remote:
        return ''
    parsed_remote = ipaddress.ip_address(remote)
    if parsed_remote.is_private or parsed_remote.is_loopback:
        if viewer:
            return viewer
        forwarded = str(forwarded_for or '').split(',')
        if len(forwarded) >= TRUSTED_PROXY_HOPS:
            # Do not search leftward when the trusted position is malformed:
            # those earlier values are outside the explicit one-hop policy.
            candidate = forwarded[-TRUSTED_PROXY_HOPS]
            return _valid_ip(candidate) or remote
    return remote


def client_network_for_logging(environ):
    """Return a coarse IPv4 /24 or IPv6 /64 for request logs, never a raw IP."""
    address = client_ip_from_environ(environ)
    if not address:
        return 'unknown'
    parsed_address = ipaddress.ip_address(address)
    prefix = 24 if parsed_address.version == 4 else 64
    return str(ipaddress.ip_network(f'{address}/{prefix}', strict=False))
