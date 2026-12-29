"""HTTP to a friend's Headwind instance. Only http(s) URLs; redirects are followed only within the same origin, so a
peer can't bounce us (and our X-Feed-Token header) to another host or an internal service.

An address that the owner typed, or got in a code from a friend, can be on the home network or a VPN. One that another Headwind sent
(services/connect.py) can be anything, so it may only be a public one (public_only): each address that its name has is examined, and the
connection goes to the one that was examined, so a name that changes in between (DNS rebinding) changes nothing. The exception is a Headwind that
is itself reached on a private address: then the people in its challenges are on that network too (others_must_be_public)."""
import http.client
import socket
import urllib.error
import urllib.request
from urllib.parse import urlparse

from services import addresses

NOT_PUBLIC = ('That address is in a private network. Headwind does not connect to a private address that another Headwind sends. '
              'Ask the person for a friend code, and add them with it.')


def _origin(url):
    u = urlparse(url)
    return (u.scheme, u.hostname, u.port or (443 if u.scheme == 'https' else 80))


class _SameOriginRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        if _origin(newurl) != _origin(req.full_url):
            raise urllib.error.HTTPError(req.full_url, code, 'cross-origin redirect refused', headers, fp)
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def _connect_public(address, timeout=socket._GLOBAL_DEFAULT_TIMEOUT, source_address=None):
    """socket.create_connection for a public address alone."""
    host, port = address
    found = addresses.resolve(host, port)
    if not found or not all(addresses.is_public(ip) for ip in found):
        raise ValueError(NOT_PUBLIC)
    return socket.create_connection((found[0], port), timeout, source_address)


class _PublicHTTP(http.client.HTTPConnection):
    def __init__(self, *a, **kw):
        super().__init__(*a, **kw)
        self._create_connection = _connect_public


class _PublicHTTPS(http.client.HTTPSConnection):
    def __init__(self, *a, **kw):
        super().__init__(*a, **kw)
        self._create_connection = _connect_public


class _PublicHTTPHandler(urllib.request.HTTPHandler):
    def http_open(self, req):
        return self.do_open(_PublicHTTP, req)


class _PublicHTTPSHandler(urllib.request.HTTPSHandler):
    def https_open(self, req):
        return self.do_open(_PublicHTTPS, req)


_opener = urllib.request.build_opener(_SameOriginRedirect)
# No proxy from the environment: it would look the name up again
_public_opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), _PublicHTTPHandler, _PublicHTTPSHandler, _SameOriginRedirect)


def others_must_be_public():
    """Whether an address that another Headwind sends has to be a public one: yes, unless our own is private."""
    from services import external_url
    return not addresses.is_private(external_url.get())


def only(friend):
    """The argument for open_peer and post_peer that this friend's address needs: a Friend row, or a dict with its publicOnly."""
    return {'public_only': True} if 'publicOnly' in friend.keys() and friend['publicOnly'] else {}


def open_peer(url, headers=None, timeout=30, public_only=False):
    if urlparse(url).scheme not in ('http', 'https'):
        raise ValueError('friend URL must start with http:// or https://')
    from services import logs
    with logs.timed('GET', url):          # a friend's Headwind; the X-Feed-Token header is never logged
        return (_public_opener if public_only else _opener).open(urllib.request.Request(url, headers=headers or {}), timeout=timeout)


def post_peer(url, headers=None, payload=None, timeout=15, public_only=False):
    """POST JSON to a friend's Headwind (services/connect.py): (HTTP status, the JSON answer or {}). A refusal (4xx/5xx) is an answer, not an
    error; only an address that can't be reached, or one that isn't http(s), raises."""
    import json
    if urlparse(url).scheme not in ('http', 'https'):
        raise ValueError('friend URL must start with http:// or https://')
    from services import logs
    req = urllib.request.Request(url, data=json.dumps(payload or {}).encode(), method='POST',
                                 headers={'Content-Type': 'application/json', **(headers or {})})
    with logs.timed('POST', url):
        try:
            resp = (_public_opener if public_only else _opener).open(req, timeout=timeout)
            status, body = resp.status, resp.read(65536)
        except urllib.error.HTTPError as e:
            status, body = e.code, e.read(65536)
    try:
        answer = json.loads(body or b'{}')
    except ValueError:
        answer = {}
    return status, answer if isinstance(answer, dict) else {}
