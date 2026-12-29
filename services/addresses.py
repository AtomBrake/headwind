"""Whether an IP address is on the public internet. For an address that someone else chose (a website typed for an event, the Headwind of a
person in a challenge), so that Headwind can't be made to open something on the home network or the server itself."""
import ipaddress
import socket
from urllib.parse import urlsplit

# an IPv4 address inside an IPv6 one
_WRAPPED = [ipaddress.ip_network(n) for n in ('64:ff9b::/96', '64:ff9b:1::/48', '2002::/16', '2001::/32', '::/96')]


def is_public(ip):
    ip = ipaddress.ip_address(ip.split('%')[0])
    if ip.version == 6:
        if ip.ipv4_mapped:
            ip = ip.ipv4_mapped
        elif any(ip in n for n in _WRAPPED):
            return False
    return ip.is_global and not ip.is_multicast and not ip.is_reserved


def resolve(host, port):
    """Every address of a host name, [ip]. Raises OSError or UnicodeError."""
    name = host.encode('idna').decode() if ':' not in host else host
    return [a[4][0] for a in socket.getaddrinfo(name, port, type=socket.SOCK_STREAM)]


def plain_on_the_internet(url):
    """Whether an address is http and looks like one on the internet, where others can read what goes there. Asks no name server: a name with no
    dot, or one of the endings for a home network, is at home."""
    try:
        u = urlsplit(url or '')
        host = (u.hostname or '').rstrip('.')
    except ValueError:
        return False
    if u.scheme != 'http' or not host:
        return False
    try:
        return is_public(host)
    except ValueError:
        return '.' in host and not host.endswith(('.local', '.lan', '.home', '.internal', '.home.arpa', '.localdomain', '.ts.net'))


def is_private(url):
    """Whether the host of an address leads anywhere but the public internet. False for one that can't be found: nothing can be reached there."""
    u = urlsplit(url)
    try:
        return bool(u.hostname) and not all(is_public(ip) for ip in resolve(u.hostname, u.port or (443 if u.scheme == 'https' else 80)))
    except (OSError, UnicodeError, ValueError):
        return False
