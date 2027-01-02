"""Where the heatmap opens, in Chromium through Playwright, for tests/test_heatmap_view_browser.py, which starts the server and makes the
activities: python3 -I tests/browser/heatmap_view.py <base url> <session cookie> <home lat,lng> <far lat,lng> [<folder for screenshots>]. All the
activities but one are at home, and none is in 2001. Every request off the test server is refused. Exits 0 when all is well, 1 with the first
thing wrong, 77 when Chromium can't be started."""
import sys
from urllib.parse import urlsplit

from playwright.sync_api import Error as PlaywrightError
from playwright.sync_api import sync_playwright

BASE, COOKIE, HOME, FAR = sys.argv[1:5]
SHOTS = sys.argv[5] if len(sys.argv) > 5 else None
HOST = urlsplit(BASE).netloc


def check(what, got, want):
    if got != want:
        print(f'WRONG {what}: got {got!r}, want {want!r}')
        sys.exit(1)
    print(f'ok  {what}')


def route(r):
    u = urlsplit(r.request.url)
    if u.netloc != HOST or u.path.startswith('/heatmap/tile/'):
        r.abort()
    else:
        r.continue_()


def loaded(page):
    page.wait_for_selector('#trackCount:not(:empty)')          # emptied while it loads
    page.wait_for_timeout(500)                                 # the zoom's animation


def seen(page):
    """(home is in view, the far place is in view, the map is close enough to read)"""
    return page.evaluate(f'[map.getBounds().contains([{HOME}]), map.getBounds().contains([{FAR}]), map.getZoom() >= 9]')


# The filters and map buttons that something else covers, each tried at its left end, its middle and its right end
COVERED = """() => [...document.querySelectorAll('#mapOverlay :is(button, input, select), .leaflet-control-zoom a, .leaflet-control-layers-toggle')]
  .filter(el => el.getClientRects().length && [0.1, 0.5, 0.9].some(part => {
    el.scrollIntoView({ block: 'center' });
    const r = el.getBoundingClientRect(), top = document.elementFromPoint(r.x + r.width * part, r.y + r.height / 2);
    return !el.contains(top);
  })).map(el => el.id || el.title || el.textContent)"""


def dates(page, a, b):
    """The dates typed in the two boxes, as one change."""
    page.evaluate(f"document.getElementById('fromDate').value = '{a}'; document.getElementById('toDate').value = '{b}'; applyCustom()")
    loaded(page)


def run(browser, name, **ctx_args):
    context = browser.new_context(**ctx_args)
    context.route('**/*', route)
    key, value = COOKIE.split('=', 1)
    context.add_cookies([{'name': key, 'value': value, 'url': BASE}])
    page, errors = context.new_page(), []
    page.on('pageerror', lambda e: errors.append(str(e)))

    def shot(what):
        if SHOTS:
            page.screenshot(path=f'{SHOTS}/heatmap-{what}-{name}.png')

    page.goto(f'{BASE}/heatmap')
    loaded(page)
    check(f'{name}: opens with the last 12 months', page.locator('#datePresets .active').text_content(), '12 Months')
    check(f'{name}: on the usual area', seen(page), [True, False, True])
    shot('opens')
    page.locator('.leaflet-control-layers-toggle').dispatch_event('click')
    page.wait_for_timeout(200)
    shot('map-types')
    check(f'{name}: the list of map types stays in the map', page.evaluate("""() => {
      const list = document.querySelector('.leaflet-control-layers').getBoundingClientRect(), m = map.getContainer().getBoundingClientRect();
      return list.width > 100 && list.bottom <= m.bottom; }"""), True)
    page.evaluate("document.querySelector('.leaflet-control-layers').classList.remove('leaflet-control-layers-expanded')")
    page.evaluate(f'map.fire("click", {{latlng: L.latLng({HOME}), originalEvent: {{pointerType: "touch"}}}})')
    page.wait_for_timeout(500)
    shot('picked')
    check(f'{name}: the map buttons do not cover the picked activities', page.evaluate("""() => [...document.querySelectorAll('.pick-item')].map(a => {
      const r = a.getBoundingClientRect(); return a.contains(document.elementFromPoint(r.x + 8, r.y + 12)); })"""), [True] * 4)
    page.evaluate('map.closePopup()')
    check(f'{name}: and come back after it', page.locator('.leaflet-control-zoom-in').is_visible(), True)
    button = page.locator('#viewBtn')
    button.click()
    page.wait_for_timeout(500)
    check(f'{name}: the button shows all the tracks', seen(page), [True, True, False])
    shot('all')
    check(f'{name}: and then goes back', button.text_content(), 'Show usual area')
    button.click()
    page.wait_for_timeout(500)
    check(f'{name}: to the usual area', [seen(page), button.text_content()], [[True, False, True], 'Show all tracks'])

    page.evaluate('map.setView([0, 0], 5, {animate: false})')
    dates(page, '2001-01-01', '2001-12-31')
    check(f'{name}: dates with no activities', page.locator('#trackCount').text_content(), '0 activities')
    check(f'{name}: still show the usual area', [seen(page), button.is_visible()], [[True, False, True], False])
    shot('no-activities')
    page.reload()
    loaded(page)

    # The Ordnance Survey map, picked here: it has Great Britain only, and no zoom below 7
    os = "Object.values(map._layers).some(l => (l._url || '').includes('api.os.uk'))"
    page.evaluate("""[...document.querySelectorAll('.leaflet-control-layers-base label')].find(l => l.textContent.includes('OS Outdoor'))
                     .querySelector('input').click()""")
    check(f'{name}: the OS map can be picked', page.evaluate(os), True)
    page.locator('#datePresets button', has_text='All Time').click()
    loaded(page)
    check(f'{name}: and stays for a place it can show', [page.evaluate(os), seen(page)], [True, [True, False, True]])
    button.click()
    page.wait_for_timeout(500)
    check(f'{name}: but not for one it cannot', [page.evaluate(os), seen(page)], [False, [True, True, False]])
    check(f'{name}: the pick is kept for other maps', 'headwind_map_type=os' in page.evaluate('document.cookie'), True)

    # The side menu: open from a wide window, and over the page in a narrow one
    page.evaluate("for (const id of ['sidebar', 'sidebarOverlay']) document.getElementById(id).classList.remove('open')")
    for width in (320, 390, 600, 768, 800, 900, 901, 1280):
        page.set_viewport_size({'width': width, 'height': 800})
        page.wait_for_timeout(200)
        check(f'{name}: {width} px wide, the filters and the map buttons do not cover each other', page.evaluate(COVERED), [])
        check(f'{name}: {width} px wide, the map knows its size',
              page.evaluate('[map.getSize().x, map.getSize().y].join() === [map.getContainer().clientWidth, map.getContainer().clientHeight].join()'), True)
    check(f'{name}: no script errors', errors, [])
    context.close()


def main():
    with sync_playwright() as p:
        try:
            browser = p.chromium.launch()
        except PlaywrightError as e:
            print(f'Chromium could not be started: {e}'.splitlines()[0])
            sys.exit(77)
        run(browser, 'desktop', viewport={'width': 1280, 'height': 900}, device_scale_factor=2)
        run(browser, 'phone', viewport={'width': 390, 'height': 844}, is_mobile=True, has_touch=True, device_scale_factor=2)
        browser.close()


if __name__ == '__main__':
    main()
