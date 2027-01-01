"""The map type picked on one map, on the others (static/js/maps.js), in Chromium through Playwright, for tests/test_map_type_browser.py:
python3 -I tests/browser/map_type.py <the repo's static folder>. The pages are made here, with the real Leaflet and maps.js; every other
request, map tiles included, is refused. Exits 0 when all is well, 1 with the first thing wrong, 77 when Chromium can't be started."""
import sys
from pathlib import Path
from urllib.parse import urlsplit

from playwright.sync_api import Error as PlaywrightError
from playwright.sync_api import sync_playwright

STATIC = Path(sys.argv[1])
BASE = 'http://headwind.test'
PAGES = {                                                        # path -> the maps on it
    '/activity': [{'page': 'activity', 'base': 'satlabel'}],
    '/heatmap': [{'page': 'heatmap', 'base': 'scheme', 'world': True}],
    '/late': [{'page': 'activity', 'base': 'satlabel', 'late': True}],       # its view comes after attach(), as on the real pages
    '/zwift': [{'page': 'activity', 'base': 'satlabel', 'types': False}],
    '/review': [{'page': 'segment-choice', 'base': 'satlabel'}, {'page': 'segment-choice', 'base': 'satlabel'}],
}


def html(maps):
    return ('<!DOCTYPE html><html data-scheme="dark"><head><link rel="stylesheet" href="/static/vendor/leaflet-1.9.4/leaflet.css">'
            '<script src="/static/vendor/leaflet-1.9.4/leaflet.js"></script><script type="application/json" id="mapKeys">{"os": "made-up"}</script>'
            '<script src="/static/js/maps.js"></script></head><body><script>var maps = []; var types = ' + repr(maps).replace('False', 'false').replace('True', 'true')
            + '.map(function (o) { var d = document.createElement("div"); d.style.height = "300px"; document.body.appendChild(d);'
              ' var m = L.map(d); if (!o.late) m.setView([51, -1], 10); maps.push(m); var t = HWMap.attach(m, o); if (o.late) m.setView([51, -1], 10); return t; });'
              '</script></body></html>')


def serve(route):
    url = urlsplit(route.request.url)
    if url.netloc == 'headwind.test' and url.path in PAGES:
        route.fulfill(content_type='text/html', body=html(PAGES[url.path]))
    elif url.netloc == 'headwind.test' and url.path.startswith('/static/'):
        route.fulfill(path=STATIC / url.path[len('/static/'):])
    else:
        route.abort()


def check(what, got, want):
    if got != want:
        print(f'WRONG  {what}: got {got!r}, want {want!r}')
        sys.exit(1)
    print(f'ok  {what}')


def types(page, path=None):
    if path:
        page.goto(BASE + path)
    return page.evaluate('() => types.map(function (t) { return t.type(); })')


def pick(page, name):
    page.locator('.leaflet-control-layers').first.hover()
    page.locator('.leaflet-control-layers').first.get_by_text(name, exact=True).click()


def scheme(page, s):
    page.evaluate("s => { document.documentElement.dataset.scheme = s; dispatchEvent(new CustomEvent('schemechange')); }", s)


def main():
    with sync_playwright() as p:
        try:
            browser = p.chromium.launch()
        except PlaywrightError as e:
            print(e)
            sys.exit(77)
        ctx = browser.new_context()
        ctx.route('**/*', serve)
        page = ctx.new_page()
        errors = []
        page.on('pageerror', lambda e: errors.append(str(e)))

        check('each page starts on its own type', [types(page, '/activity'), types(page, '/heatmap')], [['satlabel'], ['dark']])
        check('a map that gets its view late', types(page, '/late'), ['satlabel'])
        check('is not a pick for other maps', types(page, '/heatmap'), ['dark'])
        scheme(page, 'light')
        check('the grey follows the scheme', types(page), ['light'])
        check('which is not a pick for other maps', types(page, '/activity'), ['satlabel'])

        pick(page, 'OpenTopoMap')
        check('a pick is on another page', types(page, '/heatmap'), ['opentopo'])
        check('and in another tab', types(ctx.new_page(), '/review'), ['opentopo', 'opentopo'])
        types(page, '/review')
        pick(page, 'CyclOSM')
        check('the maps of one page change together', types(page), ['cyclosm', 'cyclosm'])
        types(page, '/zwift')
        check('a map with no types leaves the pick alone', types(page, '/activity'), ['cyclosm'])
        pick(page, 'MTB routes')

        ctx.clear_cookies()                                      # what closing the browser does to a session cookie
        check('next session: the type last picked on that page', types(page, '/activity'), ['opentopo'])
        check('next session: a page nothing was picked on', types(page, '/heatmap'), ['dark'])

        pick(page, 'Light')
        scheme(page, 'dark')
        check('a picked grey follows the scheme on every map', types(page, '/activity'), ['dark'])

        pick(page, 'OS Outdoor (GB)')
        check('a map of one country is a pick for other maps', types(page, '/review'), ['os', 'os'])
        check('but the heatmap does not start on it', types(page, '/heatmap'), ['dark'])
        check('so it can show the whole world', page.evaluate('() => maps[0].getMinZoom()'), 0)
        check('and it stays the pick of the others', types(page, '/activity'), ['os'])
        types(page, '/heatmap')
        pick(page, 'OS Outdoor (GB)')
        check('it can be picked on the heatmap', types(page), ['os'])
        ctx.clear_cookies()
        check('which does not start on it in the next session', types(page, '/heatmap'), ['dark'])
        check('no script errors', errors, [])
        browser.close()


main()
