"""The text of the website of an event, for the plan builder (routes/training.py). The server gets one page, when the athlete asks for it, and shows
its text. Nothing goes to the AI from here.

The athlete types the address, but the server makes the request, from inside the home network. Thus it must not reach a router, a camera or a cloud's
metadata address, whatever the address says, or whatever the website sends it on to:
- only http and https, on their usual ports, and no name or password in the address
- each address that the name has must be a public one
- the connection goes to the address that was examined, so a name that changes between the two (DNS rebinding) changes nothing
- each redirect gets the same examination.
A proxy from the environment is not used, because it would look the name up again."""
import ipaddress
import logging
import re
import socket
import time
from html.parser import HTMLParser
from urllib.parse import urljoin, urlsplit

import certifi
import urllib3

from services import dem_tiles, logs

log = logging.getLogger(__name__)

MAX_BYTES, MAX_TEXT, MIN_TEXT = 2 << 20, 12000, 150
MAX_REDIRECTS = 5
TIMEOUT = urllib3.Timeout(connect=5, read=8)
DEADLINE_S = 20
_PORTS = {'http': 80, 'https': 443}
_WRAPPED = [ipaddress.ip_network(n) for n in ('64:ff9b::/96', '64:ff9b:1::/48', '2002::/16', '2001::/32', '::/96')]     # an IPv4 address inside an IPv6 one


class PageError(ValueError):
    """No text, with the reason for the page."""


def _public(ip):
    ip = ipaddress.ip_address(ip.split('%')[0])
    if ip.version == 6:
        if ip.ipv4_mapped:
            ip = ip.ipv4_mapped
        elif any(ip in n for n in _WRAPPED):
            return False
    return ip.is_global and not ip.is_multicast and not ip.is_reserved


def _where(url):
    """(scheme, host, port, path, the IP address to connect to) of an address that is safe to open. PageError if it is not."""
    try:
        u = urlsplit(url)
        port = u.port
    except ValueError:
        raise PageError('The address of the website is not correct.') from None
    if u.scheme not in _PORTS or not u.hostname:
        raise PageError('The address of the website must start with https:// or http://.')
    if u.username or u.password or port not in (None, _PORTS[u.scheme]):
        raise PageError('Headwind opens only a public website, without a port or a password in its address.')
    try:
        host = u.hostname.encode('idna').decode() if ':' not in u.hostname else u.hostname
        found = [a[4][0] for a in socket.getaddrinfo(host, _PORTS[u.scheme], type=socket.SOCK_STREAM)]
    except (OSError, UnicodeError):
        raise PageError(f'Headwind cannot find the website {u.hostname}.') from None
    if not found or not all(_public(ip) for ip in found):
        raise PageError('Headwind opens only a public website, and not an address in your home network.')
    return u.scheme, host, _PORTS[u.scheme], (u.path or '/') + (f'?{u.query}' if u.query else ''), found[0]


def _pool(scheme, host, port, ip):
    if scheme == 'http':
        return urllib3.HTTPConnectionPool(ip, port, timeout=TIMEOUT, retries=False)
    return urllib3.HTTPSConnectionPool(ip, port, timeout=TIMEOUT, retries=False, server_hostname=host, assert_hostname=host,
                                       cert_reqs='CERT_REQUIRED', ca_certs=certifi.where())


def _get(url):
    """(content type, bytes, None) of one address, or (None, None, the address that it redirects to)."""
    scheme, host, port, path, ip = _where(url)
    end = time.monotonic() + DEADLINE_S
    with _pool(scheme, host, port, ip) as pool, logs.timed('GET', f'{scheme}://{host}/'):
        path = urllib3.util.parse_url(path).url                 # spaces and accents as a browser sends them
        r = pool.request('GET', path, preload_content=False, redirect=False, headers={
            'Host': f'[{host}]' if ':' in host else host, 'User-Agent': dem_tiles.USER_AGENT, 'Accept': 'text/html,text/plain', 'Accept-Encoding': 'gzip'})
        try:
            if r.status in (301, 302, 303, 307, 308) and r.headers.get('Location'):
                return None, None, urljoin(url, r.headers['Location'])
            if r.status != 200:
                raise PageError(f'The website did not give the page to Headwind (status {r.status}). Copy the text from the website into the box below.')
            kind, body = r.headers.get('Content-Type', '').lower(), bytearray()
            if not kind.startswith(('text/html', 'application/xhtml', 'text/plain')):
                raise PageError('The address is not a web page. Copy the text from it into the box below.')
            while len(body) < MAX_BYTES:
                part = r.read(65536, decode_content=True)
                if not part:
                    break
                body += part
                if time.monotonic() > end:
                    raise PageError('The website is too slow.')
            return kind, bytes(body[:MAX_BYTES]), None
        finally:
            r.close()


class _Text(HTMLParser):
    SKIP = {'script', 'style', 'noscript', 'template', 'svg', 'nav', 'footer', 'select', 'button', 'iframe'}
    BLOCK = {'p', 'div', 'li', 'tr', 'br', 'h1', 'h2', 'h3', 'h4', 'h5', 'h6', 'section', 'article', 'dt', 'dd', 'table', 'ul', 'ol', 'title', 'header', 'main'}

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.out, self.main, self.title, self.about = [], [], '', ''      # main: only what is inside <main> or <article>
        self._skip, self._title, self._inside = [], False, 0

    def handle_starttag(self, tag, attrs):
        self._inside += tag in ('main', 'article')
        if tag in self.SKIP:
            self._skip.append(tag)
        elif tag in self.BLOCK:
            self._add('\n')
        elif tag in ('td', 'th'):
            self._add(' ')
        if tag == 'title' and not self.title and not self._skip:
            self._title = True
        if tag == 'meta':
            a = dict(attrs)
            if (a.get('name') or a.get('property') or '').lower() in ('description', 'og:description') and not self.about:
                self.about = a.get('content') or ''

    def handle_endtag(self, tag):
        if tag in self._skip:                                   # and what was not closed inside it
            del self._skip[self._skip.index(tag):]
        elif tag in self.BLOCK:
            self._add('\n')
        if tag == 'title':
            self._title = False
        self._inside = max(0, self._inside - (tag in ('main', 'article')))

    def handle_data(self, data):
        if self._title:
            self.title += data
        elif not self._skip:
            self._add(data)

    def _add(self, text):
        self.out.append(text)
        if self._inside:
            self.main.append(text)


def read(kind, body):
    """(title, text) of a page: its words, one line for each part, without menus and scripts."""
    m = re.search(r'charset=["\']?([\w-]+)', kind) or re.search(rb'charset=["\']?([\w-]+)', body[:2048])
    name = m.group(1) if m else 'utf-8'
    try:
        text = body.decode(name if isinstance(name, str) else name.decode(), errors='replace')
    except LookupError:
        text = body.decode('utf-8', errors='replace')
    if kind.startswith('text/plain'):
        return '', _tidy(text)[:MAX_TEXT]
    p = _Text()
    p.feed(text)
    p.close()
    main = ''.join(p.main)
    return ' '.join(p.title.split())[:120], _tidy('\n'.join([p.about, main if len(_tidy(main)) >= MIN_TEXT else ''.join(p.out)]))[:MAX_TEXT]


def _tidy(text):
    lines = (' '.join(x.split()) for x in text.replace('\x00', '').splitlines())
    return '\n'.join(dict.fromkeys(x for x in lines if x))      # a line that is there again (a menu, a button) says nothing new


def fetch(url):
    """{url, title, text} of the page at an address that the athlete typed. PageError with the reason."""
    url = (url or '').strip()
    if '://' not in url:
        url = f'https://{url}'
    if len(url) > 1000 or any(c.isspace() for c in url):
        raise PageError('The address of the website is not correct.')
    at = url
    try:
        for _ in range(MAX_REDIRECTS + 1):
            kind, body, to = _get(at)
            if to is None:
                break
            at = to
        else:
            raise PageError('The website sends Headwind to too many different addresses.')
    except urllib3.exceptions.SSLError:
        raise PageError('The certificate of the website is not correct.') from None
    except (urllib3.exceptions.HTTPError, OSError) as e:
        log.info('The website of an event could not be read: %s', type(e).__name__)
        raise PageError('Headwind could not open the website. Try again, or copy its text into the box below.') from None
    title, text = read(kind, body)
    if len(text) < MIN_TEXT:
        raise PageError('This page has almost no text that Headwind can read. Copy the text from the website into the box below.')
    return {'url': url, 'title': title, 'text': text}
