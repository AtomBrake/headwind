import base64
import logging
import requests
from database import query_db

log = logging.getLogger(__name__)


def _header(text):
    """A header value as it can travel: as it is when it's Latin-1, else RFC 2047, which ntfy reads (a friend's name or a challenge's can be
    anything)."""
    try:
        text.encode('latin-1')
        return text
    except UnicodeEncodeError:
        return '=?UTF-8?B?' + base64.b64encode(text.encode('utf-8')).decode('ascii') + '?='


def send_notification(title, body, click_url=None):
    from services import demo
    if demo.enabled():
        return                                  # the demo sends nothing out
    settings = query_db('SELECT ntfyUrl FROM Settings WHERE id=1', one=True)
    url = settings['ntfyUrl'] if settings else None
    if not url:
        return

    headers = {'Title': _header(title)}
    if click_url:
        headers['Click'] = click_url

    try:
        requests.post(url, data=body.encode('utf-8'), headers=headers, timeout=5)
    except Exception:
        log.warning('ntfy notification failed', exc_info=True)
