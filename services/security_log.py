"""One line in the log for each thing that matters to who can get in: sign-ins and their failures, sign-outs, a changed password, tokens and
codes made or revoked, requests refused. docs/SECURITY-DESIGN.md lists them. Never a password, a code or a token."""
import logging

from flask import has_request_context, request

log = logging.getLogger('headwind.security')


def _plain(text):
    """Without line breaks and other control characters, so nothing typed can look like a line of its own."""
    return ''.join(c if c.isprintable() else '?' for c in str(text))[:200]


def event(what, detail='', ok=False):
    """ok: something the owner did, at INFO; else WARNING."""
    where = f' from {_plain(request.remote_addr or "?")}' if has_request_context() else ''
    log.log(logging.INFO if ok else logging.WARNING, 'Security: %s%s%s', what, where, f' ({_plain(detail)})' if detail else '')
