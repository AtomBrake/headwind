"""The page while the tables of the database change, before Headwind itself can answer (database.main, which Docker runs before Gunicorn). Only a
move from the original Headwind, or from a version before 1.0, has a change that takes longer than some seconds: the recordings go to a table of
their own. No page can open without that table, so this one stands in for them all, with the progress. static/js/wait.js asks again until Headwind
answers, then opens the page that was asked for.

It listens on Gunicorn's own address, which docker_entrypoint.py passes on, and only once the work has taken AFTER_S; it is gone before Gunicorn
starts. Every answer is a 503, so the health check, the phone apps and a proxy see that Headwind isn't ready yet. It says nothing of what's in the
database, as nobody has signed in. When it can't listen, the update goes on without it."""
import html
import json
import logging
import os
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

log = logging.getLogger(__name__)

AFTER_S = 1
_STATIC = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'static')
_FILES = {'/static/css/style.css': ('css/style.css', 'text/css'), '/static/js/scheme.js': ('js/scheme.js', 'text/javascript'),
          '/static/js/wait.js': ('js/wait.js', 'text/javascript')}
_now = {'what': '', 'done': 0, 'total': 0}


def tell(what, done=0, total=0):
    """What the update does now, and how far it is with that: database.py calls it from its long parts."""
    _now.update(what=what, done=done, total=total)


def status():
    n = dict(_now)
    pct = min(99, int(100 * n['done'] / n['total'])) if n['total'] else None
    return {'text': f"{n['what']}{f': {pct}%' if pct is not None else ''}.", 'pct': pct}


def page():
    s = status()
    return f'''<!DOCTYPE html>
<html lang="en" data-theme="auto">
<head>
<meta charset="UTF-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>Update in progress — Headwind</title>
<script src="/static/js/scheme.js"></script>
<link rel="stylesheet" href="/static/css/style.css">
<noscript><meta http-equiv="refresh" content="5"></noscript>
</head>
<body>
<main class="wait-page">
<div class="card">
<h1>Headwind updates your data</h1>
<p>The pages open when this step is complete. This can take some minutes if you have many activities. Do not stop Headwind during this time.</p>
<p id="waitText" role="status">{html.escape(s['text'])}</p>
<div class="progress-bar-wrap" role="progressbar" aria-label="Update" aria-valuemin="0" aria-valuemax="100" aria-valuenow="{s['pct'] or 0}">
<div class="progress-bar-fill" id="waitBar" style="width:{s['pct'] or 0}%"></div></div>
</div>
</main>
<script src="/static/js/wait.js"></script>
</body>
</html>
'''


class _Handler(BaseHTTPRequestHandler):
    server_version, sys_version = 'Headwind', ''
    timeout = 10

    def _answer(self):
        path = self.path.split('?')[0]
        code, kind = 503, 'text/html'
        if path in _FILES:
            name, kind = _FILES[path]
            try:
                with open(os.path.join(_STATIC, name), 'rb') as f:
                    code, body = 200, f.read()
            except OSError:
                code, body = 404, b''
        elif path.startswith('/api/') or path == '/update-status':
            kind, body = 'application/json', json.dumps({'error': 'Headwind updates its database. Try again later.', **status()}).encode()
        else:
            body = page().encode()
        self.send_response(code)
        for k, v in (('Content-Type', f'{kind}; charset=utf-8'), ('Content-Length', str(len(body))), ('Cache-Control', 'no-store'),
                     ('X-Headwind-Update', '1'), ('Connection', 'close')):
            self.send_header(k, v)
        if code == 503:
            self.send_header('Retry-After', '10')
        self.end_headers()
        if self.command != 'HEAD':
            self.wfile.write(body)

    do_GET = do_HEAD = do_POST = do_PUT = do_PATCH = do_DELETE = _answer

    def log_message(self, *a):
        pass


class _Server(ThreadingHTTPServer):
    daemon_threads, block_on_close = True, False

    def handle_error(self, request, client_address):
        log.debug('The page of the update: a request failed', exc_info=True)


class WaitPage:
    """with WaitPage('0.0.0.0:5001'): the work. address None: no page."""

    def __init__(self, address, after=AFTER_S):
        self.address, self.after = address, after
        self._over, self._thread = threading.Event(), None

    def __enter__(self):
        if self.address:
            self._thread = threading.Thread(target=self._run, daemon=True)
            self._thread.start()
        return self

    def __exit__(self, *exc):
        self._over.set()
        if self._thread:
            self._thread.join()                         # the address is free again for Gunicorn

    def _run(self):
        if self._over.wait(self.after):
            return
        host, _, port = self.address.rpartition(':')
        try:
            server = _Server((host, int(port)), _Handler)
        except (OSError, ValueError) as e:
            log.info('No page while the database is updated: %s', e)
            return
        with server:
            serving = threading.Thread(target=server.serve_forever, kwargs={'poll_interval': 0.2}, daemon=True)
            serving.start()
            self._over.wait()
            server.shutdown()
            serving.join()
