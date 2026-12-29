"""Every install sends the anti-framing / nosniff / referrer headers, not only the public demo; HSTS only over HTTPS."""
import pytest

import app as app_module
import config


class _NoThread:
    def __init__(self, *a, **kw): pass
    def start(self): pass


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setattr(config.Config, 'DATABASE', str(tmp_path / 't.db'))
    monkeypatch.setattr(app_module.threading, 'Thread', _NoThread)
    monkeypatch.delenv('HEADWIND_DEMO', raising=False)
    app = app_module.create_app()
    return app.test_client()


def _check(resp):
    assert resp.headers['X-Frame-Options'] == 'DENY'
    assert resp.headers['X-Content-Type-Options'] == 'nosniff'
    assert resp.headers['Referrer-Policy'] == 'same-origin'
    assert "frame-ancestors 'none'" in resp.headers['Content-Security-Policy']


def test_headers_outside_demo_mode(client):
    for path in ('/login', '/', '/static/does-not-exist.css'):
        resp = client.get(path)
        _check(resp)
        assert 'Strict-Transport-Security' not in resp.headers, path


def test_hsts_only_over_https(client):
    resp = client.get('/login', base_url='https://localhost')
    _check(resp)
    assert resp.headers['Strict-Transport-Security'].startswith('max-age=')


def test_hsts_via_trusted_proxy(client):
    resp = client.get('/login', headers={'X-Forwarded-Proto': 'https'}, environ_base={'REMOTE_ADDR': '127.0.0.1'})
    assert 'Strict-Transport-Security' in resp.headers
    resp = client.get('/login', headers={'X-Forwarded-Proto': 'https'}, environ_base={'REMOTE_ADDR': '203.0.113.5'})
    assert 'Strict-Transport-Security' not in resp.headers


def test_csp_limits_script_sources(client):
    csp = client.get('/login').headers['Content-Security-Policy']
    script_src = next(d for d in csp.split(';') if d.strip().startswith('script-src')).split()[1:]
    assert "'self'" in script_src
    assert not any(s in script_src for s in ('*', 'https:', "'unsafe-eval'", "'unsafe-inline'", 'https://cdn.jsdelivr.net', 'https://unpkg.com'))


@pytest.mark.guard
def test_no_page_loads_from_another_site():
    """The libraries are served from static/vendor (scripts/vendor.py): no script or stylesheet from a CDN, and every vendored file a
    template names is there (a version bumped in scripts/vendor.py but not in the templates would 404)."""
    import pathlib
    import re
    root = pathlib.Path(app_module.__file__).parent
    assert not any(s.startswith('http') for s in app_module.SCRIPT_SOURCES)
    named = 0
    for f in (root / 'templates').rglob('*.html'):
        text = f.read_text(encoding='utf-8', errors='replace')
        assert not re.findall(r'<(?:script|link)[^>]*\b(?:src|href)=["\']https?://', text), f.name
        for path in re.findall(r"url_for\('static', filename='(vendor/[^']+)'\)", text):
            named += 1
            assert (root / 'static' / path).is_file(), f'{f.name}: static/{path} is missing'
    assert named


@pytest.mark.guard
def test_a_name_on_a_map_is_text():
    """Leaflet reads a tooltip or a popup given as text as HTML. So it gets a fixed text, an element, or HWMap.label(name) (docs/UI.md, Page
    scripts): a name can come from a friend's Headwind or from a file."""
    import pathlib
    import re
    only_numbers = {"bindTooltip('Roughness ' + c.r", "bindTooltip('Start place ' + (i + 1)"}
    call = re.compile(r"(?:bind|set)(?:Tooltip|Popup|PopupContent|TooltipContent|Content)\((?!\))(.*)")
    fixed = re.compile(r"""(?:'[^'+]*'|"[^"+]*")\s*[,)]""")
    bad = []
    for f in sorted((pathlib.Path(__file__).parent.parent / 'static' / 'js').glob('*.js')):
        for n, line in enumerate(f.read_text(encoding='utf-8').splitlines(), 1):
            m = call.search(line)
            if not m or any(ok in line for ok in only_numbers):
                continue
            arg = m.group(1)
            element = 'Content(' in m.group(0) and re.match(r"[A-Za-z_]+(\([^'\"`+]*\))?\)", arg)      # a variable or a function that makes the element
            if not (arg.startswith('HWMap.label(') or fixed.match(arg) or element):
                bad.append(f'{f.name}:{n}: {line.strip()[:120]}')
    assert not bad, bad


@pytest.mark.guard
def test_no_query_has_the_request_in_its_text():
    """What a browser or a phone sends goes in a query as a parameter (?), never in an f-string that makes the SQL."""
    import ast
    import pathlib
    root, bad = pathlib.Path(__file__).parent.parent, []
    for f in [root / 'app.py', *sorted((root / 'routes').glob('*.py')), *sorted((root / 'services').glob('*.py'))]:
        for node in ast.walk(ast.parse(f.read_text(encoding='utf-8'))):
            if isinstance(node, ast.Call) and node.args and getattr(node.func, 'attr', getattr(node.func, 'id', '')) in ('execute', 'executemany', 'query_db'):
                sql = node.args[0]
                if isinstance(sql, (ast.JoinedStr, ast.BinOp)) and any(isinstance(n, ast.Name) and n.id == 'request' for n in ast.walk(sql)):
                    bad.append(f'{f.name}:{node.lineno}')
    assert not bad, bad
