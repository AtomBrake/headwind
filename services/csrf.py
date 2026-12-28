"""Whether a request that changes something came from one of Headwind's own pages. A browser says so in Sec-Fetch-Site and Origin, and no page
can change what it says. Something that isn't a browser (curl, a phone app) sends neither, and has no login cookie that another site could use."""
from urllib.parse import urlparse

from flask import request


def problem():
    """Why the request is refused, or None. 'same-site' is another program on the same machine or domain (another port, another subdomain), and
    Origin 'null' a page that hides where it is from: neither is one of ours."""
    came_from = request.headers.get('Sec-Fetch-Site')
    if came_from not in (None, 'same-origin', 'none'):
        return 'cross-site request blocked'
    origin = request.headers.get('Origin')
    if origin is not None and urlparse(origin).netloc != request.host:
        return 'cross-origin request blocked'
    return None
