"""Wrong tokens (a phone's, a friend's, a backup script's): one line in the log for each, and a limit for an address that keeps sending them.
A token is checked first and only a wrong one comes here, so nobody can lock out a phone or a friend that shares the address. The tokens are far
too long to guess: this keeps the log and the database from filling with tries."""
from flask import jsonify, request

from services import security_log
from services.demo import RateLimiter

_limiter = RateLimiter(limit=30, window=60)          # in each web process
WHOSE = {'phone': 'a phone', 'friend': 'a friend', 'backup': 'a backup script', 'upload': 'a script that uploads activities'}


def wrong(kind):
    """A 429 to send once this address had too many, else None."""
    wait = _limiter.check(request.remote_addr or '?')
    if not wait:
        security_log.event('token refused', f'as {WHOSE[kind]}: {request.method} {request.path}')
        return None
    resp = jsonify(error='Too many tries. Wait one minute.')
    resp.status_code = 429
    resp.headers['Retry-After'] = str(wait)
    return resp
