"""Notifications through ntfy (https://ntfy.sh), set under Settings → Notifications and email: the address of a topic, on ntfy.sh
or a server of your own, and an access token for a server whose topics need one (Settings.ntfyUrl, Settings.ntfyToken, which is sealed by
services/vault.py). What's sent: gear alerts, goals reached, a friend overtaking you, a trail finished (services/goal_news.py), a change
suggested to a challenge started here (services/suggestions.py), an invitation from a friend in a challenge and someone they invited waiting to
join ours (services/challenge_invites.py), a segment race's new leaders (services/segment_race.py), an automatic change to a training plan
(services/training_auto.py), a backup or
troubleshooting copy ready (services/downloads.py) and the AI coach's notes on a new activity (services/auto_analyse.py). The demo sends
nothing."""
import base64
import logging
from urllib.parse import urlsplit

import requests
from database import query_db

log = logging.getLogger(__name__)

TIMEOUT_S = 5


def _header(text):
    """A header value as it can travel: as it is when it's Latin-1, else RFC 2047, which ntfy reads (a friend's name or a challenge's can be
    anything)."""
    try:
        text.encode('latin-1')
        return text
    except UnicodeEncodeError:
        return '=?UTF-8?B?' + base64.b64encode(text.encode('utf-8')).decode('ascii') + '?='


def clean_url(value):
    """A typed topic address as it's saved: http(s), a server and a topic, nothing after it. '' for none. Raises ValueError with the reason."""
    url = (value or '').strip().rstrip('/')
    if not url:
        return ''
    if any(c.isspace() for c in url):
        raise ValueError('an address cannot contain spaces')
    parts = urlsplit(url)
    if parts.scheme not in ('http', 'https') or not parts.hostname:
        raise ValueError('enter the full address, which starts with https:// (for example https://ntfy.sh/your-topic)')
    if parts.query or parts.fragment:
        raise ValueError('enter only the address of the topic, without a ? or # and the text after it')
    if parts.username or parts.password:
        raise ValueError('enter the access token in its own box, and not in the address')
    if not parts.path.strip('/'):
        raise ValueError('the address must end with the topic (for example https://ntfy.sh/your-topic)')
    return url


def config(row=None):
    """{'url': the topic's address or '', 'token': the access token or ''}, as saved: from the Settings row when the caller already has it
    (the Settings page), else one query."""
    if row is None:
        try:
            row = query_db('SELECT ntfyUrl, ntfyToken FROM Settings WHERE id=1', one=True)
        except Exception:                   # no Settings row or column yet (a fresh database before migrate_db)
            row = None
    elif 'ntfyToken' not in row.keys():
        row = None
    return {'url': ((row['ntfyUrl'] if row else '') or '').strip(), 'token': ((row['ntfyToken'] if row else '') or '').strip()}


def send(url, token, title, body, click_url=None):
    """Post one message to the topic at url. None when ntfy took it, else what went wrong, in words."""
    headers = {'Title': _header(title)}
    if click_url:
        headers['Click'] = click_url
    if token:
        headers['Authorization'] = f'Bearer {token}'
    try:
        r = requests.post(url, data=body.encode('utf-8'), headers=headers, timeout=TIMEOUT_S, allow_redirects=False)
    except requests.Timeout:
        return f'no reply from {urlsplit(url).hostname} in {TIMEOUT_S} s'
    except requests.RequestException as e:
        return f'could not connect to {urlsplit(url).hostname} ({type(e).__name__})'
    if r.status_code in (401, 403):
        return ('this topic needs an access token' if not token else
                'the server did not accept the access token. Make sure that it is correct and that it can write to this topic')
    if 300 <= r.status_code < 400:
        return f'the server sent the message to a different address ({r.status_code}). Enter that address'
    if r.status_code >= 400:
        return f'the server returned the status {r.status_code}'
    return None


def send_notification(title, body, click_url=None):
    from services import demo
    if demo.enabled():
        return                                  # the demo sends nothing out
    cfg = config()
    if not cfg['url']:
        return
    try:
        err = send(cfg['url'], cfg['token'], title, body, click_url)
    except Exception:                       # never let a notification break what sent it
        log.warning('ntfy notification failed', exc_info=True)
        return
    if err:
        log.warning('ntfy notification failed: %s', err)
