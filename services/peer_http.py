"""HTTP to a friend's Headwind instance. Only http(s) URLs; redirects are followed only within the same origin, so a
peer can't bounce us (and our X-Feed-Token header) to another host or an internal service.

An address that the owner typed, or got in a code from a friend, can be on the home network or a VPN. One that another Headwind sent
(services/connect.py) can be anything, so it may only be a public one (public_only): each address that its name has is examined, and the
connection goes to the one that was examined, so a name that changes in between (DNS rebinding) changes nothing. The exception is a Headwind that
is itself reached on a private address: then the people in its challenges are on that network too (others_must_be_public).

timeout is how long it may say nothing, and that alone would let it hold us for hours with one byte at a time. So each request also has a time it
must be complete in, after which the connection is cut: 3 times the timeout, or the second of a pair (timeout, all of it)."""
import functools
import http.client
import socket
import threading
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
        new = super().redirect_request(req, fp, code, msg, headers, newurl)
        if new is not None:
            new.in_all = req.in_all
        return new


def _connect_public(address, timeout=socket._GLOBAL_DEFAULT_TIMEOUT, source_address=None):
    """socket.create_connection for a public address alone."""
    host, port = address
    found = addresses.resolve(host, port)
    if not found or not all(addresses.is_public(ip) for ip in found):
        raise ValueError(NOT_PUBLIC)
    return socket.create_connection((found[0], port), timeout, source_address)


def _cut(sock):
    try:
        sock.shutdown(socket.SHUT_RDWR)          # not close(): whoever is reading it now gets an end, and closes it
    except OSError:
        pass                                     # closed already


class _Timed:
    """An HTTP connection that is cut in_all seconds after it was made, whatever part of the answer is being read (its headers too)."""
    def __init__(self, *a, in_all, public=False, **kw):
        super().__init__(*a, **kw)
        self._in_all = in_all
        if public:
            self._create_connection = _connect_public

    def connect(self):
        super().connect()
        self._timer = threading.Timer(self._in_all, _cut, [self.sock])
        self._timer.daemon = True
        self._timer.start()

    def getresponse(self):
        try:
            resp = super().getresponse()
        except BaseException:
            self._timer.cancel()
            raise
        close, timer = resp.close, self._timer

        def done():
            timer.cancel()
            close()
        resp.close = done
        return resp


class _HTTP(_Timed, http.client.HTTPConnection):
    pass


class _HTTPS(_Timed, http.client.HTTPSConnection):
    pass


class _HTTPHandler(urllib.request.HTTPHandler):
    public = False

    def http_open(self, req):
        return self.do_open(functools.partial(_HTTP, in_all=req.in_all, public=self.public), req)


class _HTTPSHandler(urllib.request.HTTPSHandler):
    public = False

    def https_open(self, req):
        return self.do_open(functools.partial(_HTTPS, in_all=req.in_all, public=self.public), req)


class _PublicHTTPHandler(_HTTPHandler):
    public = True


class _PublicHTTPSHandler(_HTTPSHandler):
    public = True


_opener = urllib.request.build_opener(_HTTPHandler, _HTTPSHandler, _SameOriginRedirect)
# No proxy from the environment: it would look the name up again
_public_opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), _PublicHTTPHandler, _PublicHTTPSHandler, _SameOriginRedirect)


def _send(req, timeout, public_only):
    timeout, req.in_all = timeout if isinstance(timeout, tuple) else (timeout, 3 * timeout)
    return (_public_opener if public_only else _opener).open(req, timeout=timeout)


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
        return _send(urllib.request.Request(url, headers=headers or {}), timeout, public_only)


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
            with _send(req, timeout, public_only) as resp:
                status, body = resp.status, resp.read(65536)
        except urllib.error.HTTPError as e:
            with e:
                status, body = e.code, e.read(65536)
    try:
        answer = json.loads(body or b'{}')
    except ValueError:
        answer = {}
    return status, answer if isinstance(answer, dict) else {}
