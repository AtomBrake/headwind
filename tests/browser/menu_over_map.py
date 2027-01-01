"""The open menus (the side menu on a phone, a page's ⋯ menu) come above a map and the panels on it (static/css/style.css), in Chromium through Playwright, for
tests/test_menu_over_map_browser.py: python3 -I tests/browser/menu_over_map.py <the repo's static folder>. The page is made here, with the
real stylesheet and Leaflet and the frame of templates/base.html; every other request is refused. Exits 0 when all is well, 1 with the
first thing wrong, 77 when Chromium can't be started."""
import sys
from pathlib import Path
from urllib.parse import urlsplit

from playwright.sync_api import Error as PlaywrightError
from playwright.sync_api import sync_playwright

STATIC = Path(sys.argv[1])
PAGE = '''<!DOCTYPE html><html data-scheme="light"><head><meta name="viewport" content="width=device-width, initial-scale=1">
<link rel="stylesheet" href="/static/vendor/leaflet-1.9.4/leaflet.css"><link rel="stylesheet" href="/static/css/style.css">
<script src="/static/vendor/leaflet-1.9.4/leaflet.js"></script></head><body>
<div class="sidebar-overlay" id="sidebarOverlay"></div><nav class="sidebar" id="sidebar"></nav>
<main class="main"><div style="position:relative"><div id="map" style="height:600px"></div>
<div id="panel" style="position:absolute; top:200px; left:0; right:0; height:100px; z-index:1000">as on the Heatmap page</div></div></main>
<script>L.map('map').setView([51, -1], 10);</script></body></html>'''
# A page's ⋯ menu that opens over a map, and over a panel that floats on one. Tiles and lines ignore the mouse, so a click gets through a
# map that hides the menu: here everything takes it, and a picture stands in for the tiles.
MENU = '''<!DOCTYPE html><html data-scheme="light"><head>
<link rel="stylesheet" href="/static/vendor/leaflet-1.9.4/leaflet.css"><link rel="stylesheet" href="/static/css/style.css">
<style>* { pointer-events: auto !important; }</style>
<script src="/static/vendor/leaflet-1.9.4/leaflet.js"></script></head><body>
<main class="main"><div class="topbar"><h1>Segment</h1><div class="topbar-actions"><details class="more-menu" open><summary>⋯</summary>
<div class="more-menu-list"><button style="height:300px">Delete</button></div></details></div></div>
<div class="STAGE" style="position:relative"><div id="map" style="height:600px"></div>PANEL</div></main>
<script>var map = L.map('map').setView([51, -1], 10);
L.imageOverlay('data:image/gif;base64,R0lGODlhAQABAAAAACH5BAEKAAEALAAAAAABAAEAAAICTAEAOw==', [[40, -20], [60, 20]]).addTo(map);
L.control.layers({}, {}, { position: 'topright' }).addTo(map);</script></body></html>'''
FLOATING = '<div style="position:absolute; top:0; right:0; width:300px; height:400px; z-index:1000">as on the Heatmap page</div>'
PAGES = {'/': PAGE, '/menu': MENU.replace('STAGE', '').replace('PANEL', ''), '/panel': MENU.replace('STAGE', 'map-stage').replace('PANEL', FLOATING)}
# The share of a grid of points on the menu where the menu is what shows
SHOWN = '''() => { const m = document.querySelector('.more-menu-list'), r = m.getBoundingClientRect(); let n = 0;
  for (let i = 1; i < 10; i++) for (let j = 1; j < 10; j++)
    n += m.contains(document.elementFromPoint(r.x + r.width * i / 10, r.y + r.height * j / 10));
  return n / 81; }'''
# What is on top at a point, by its nearest named part.
ON_TOP = '''([x, y]) => document.elementFromPoint(x, y).closest('#sidebar, #sidebarOverlay, #panel, .leaflet-control-zoom, #map').id || 'zoom' '''
ZOOM, PANEL, MAP_RIGHT, PANEL_RIGHT = (25, 25), (25, 250), (380, 400), (380, 250)


def serve(route):
    url = urlsplit(route.request.url)
    if url.netloc == 'headwind.test' and url.path in PAGES:
        route.fulfill(content_type='text/html', body=PAGES[url.path])
    elif url.netloc == 'headwind.test' and url.path.startswith('/static/'):
        route.fulfill(path=STATIC / url.path[len('/static/'):])
    else:
        route.abort()


def check(what, got, want):
    if got != want:
        print(f'WRONG  {what}: got {got!r}, want {want!r}')
        sys.exit(1)
    print(f'ok  {what}')


def main():
    with sync_playwright() as p:
        try:
            browser = p.chromium.launch()
        except PlaywrightError as e:
            print(e)
            sys.exit(77)
        page = browser.new_page(viewport={'width': 390, 'height': 700})
        page.route('**/*', serve)
        page.goto('http://headwind.test/')

        def on_top(*points):
            return [page.evaluate(ON_TOP, list(point)) for point in points]

        check('the map can be used with the menu closed', on_top(ZOOM, PANEL, MAP_RIGHT), ['zoom', 'panel', 'map'])
        page.add_style_tag(content='.sidebar { transition: none !important; }')
        page.evaluate("() => ['sidebar', 'sidebarOverlay'].forEach(id => document.getElementById(id).classList.add('open'))")
        check('the open menu is above the map and its panel', on_top(ZOOM, PANEL), ['sidebar', 'sidebar'])
        check('and so is the dimming beside it', on_top(MAP_RIGHT, PANEL_RIGHT), ['sidebarOverlay', 'sidebarOverlay'])
        page.set_viewport_size({'width': 1200, 'height': 800})
        for path, what in (('/menu', 'a map'), ('/panel', 'a panel on a map')):
            page.goto('http://headwind.test' + path)
            check(f'all of a page’s ⋯ menu is above {what}', page.evaluate(SHOWN), 1)
        browser.close()


main()
