"""The race picker in a real browser (Chromium, through Playwright), for tests/test_race_picker_browser.py, which starts the server and runs this
with a Python that has Playwright: python3 -I tests/browser/race_picker.py <base url> <session cookie> [<folder for screenshots>]. The
cookie is name=value: each Headwind's cookie has a name of its own (config.SESSION_COOKIE_NAME).

It checks the list's search and its sorts (done by all of you, most done, recently done, nearest to: the map's centre, typed coordinates, a
segment, a saved route and a place looked up), Show all, and dragging the tray to reorder it with a mouse at desktop width and with a finger
at phone width. The page's script is only parsed elsewhere (tests/test_js_syntax.py). Every request off the test server is refused, so no
map tile or anything else leaves the machine. Prints what it checked; exits 0 when all is well, 1 with the first thing wrong, 77 when
Chromium can't be started (the test then skips)."""
import json
import re
import sys
from urllib.parse import urlsplit

from playwright.sync_api import Error as PlaywrightError
from playwright.sync_api import sync_playwright

BASE = sys.argv[1]
COOKIE_NAME, COOKIE = sys.argv[2].split('=', 1)
SHOTS = sys.argv[3] if len(sys.argv) > 3 else None
HOST = urlsplit(BASE).netloc
DONE = ['Alpha hill', 'Beta lane', 'Castle climb']             # the ones somebody in the race has done
ALL = DONE + ['Dale road', 'Echo rise']


class Wrong(Exception):
    pass


def check(what, got, want):
    if got != want:
        raise Wrong(f'{what}: got {got!r}, want {want!r}')
    print(f'ok  {what}')


def poll(fn, want, what, page, tries=40, quiet=False):
    """fn() until it gives want (the page redraws after events): the CSP has no unsafe-eval, so no wait_for_function."""
    got = None
    for _ in range(tries):
        got = fn()
        if got == want:
            break
        page.wait_for_timeout(50)
    if quiet and got == want:
        return
    check(what, got, want)


def settle(page):
    """Wait for the map to finish a zoom: Leaflet puts off a new view asked for meanwhile, and the nearest sort reads the map's centre."""
    poll(lambda: page.evaluate('() => !!(rp.map && rp.map._animatingZoom)'), False, 'the map settles', page, quiet=True)


def names(page):
    """The list's names, in order, without the race number a picked one has."""
    return [re.sub(r'^\d+\s+', '', n.strip()) for n in page.locator('#rpList .rp-row .rp-name').all_text_contents()]


def tray(page):
    return [n.strip() for n in page.locator('#rpTrayList li .rp-name').all_text_contents()]


def posted(page):
    return [int(v) for v in page.locator('#rpPicked input[name=segments]').evaluate_all('els => els.map(e => e.value)')]


def guard(context):
    """Refuse every request off the test server, and the server's own map tile proxy."""
    def route(r):
        u = urlsplit(r.request.url)
        if u.netloc != HOST or u.path.startswith('/heatmap/tile/'):
            r.abort()
        else:
            r.continue_()
    context.route('**/*', route)
    context.add_cookies([{'name': COOKIE_NAME, 'value': COOKIE, 'url': BASE}])


def open_picker(context, errors, query=''):
    page = context.new_page()
    page.on('pageerror', lambda e: errors.append(str(e)))
    page.on('console', lambda m: errors.append(m.text) if m.type == 'error' and 'ERR_FAILED' not in m.text else None)
    page.goto(BASE + '/challenges/new?kind=segments' + query)
    data = json.loads(page.locator('#rpData').text_content())
    page.click('text=Next: segments')
    page.wait_for_selector('#rpStep2:not([hidden])')
    return page, data


def ids(data):
    return {s['name']: s['id'] for s in data['segments']}


def shot(page, name):
    if SHOTS:
        page.screenshot(path=f'{SHOTS}/{name}.png', full_page=False)


def pick_near(page, text, kind):
    page.fill('#rpNear', text)
    poll(lambda: page.locator('#rpNearList li').first.text_content().split(' ', 1)[0] if page.locator('#rpNearList li').count() else None,
         kind, f'"{text}" offers a {kind} first', page)
    page.press('#rpNear', 'Enter')
    page.wait_for_timeout(50)
    settle(page)


def drag(page, grip, target_y, touch=None):
    """Drag a grip to target_y (page pixels) in small steps: with the mouse, or with a finger through the DevTools protocol (touch)."""
    box = grip.bounding_box()
    x, y = box['x'] + box['width'] / 2, box['y'] + box['height'] / 2
    steps = 12
    if touch is None:
        page.mouse.move(x, y)
        page.mouse.down()
        for i in range(1, steps + 1):
            page.mouse.move(x, y + (target_y - y) * i / steps)
        page.mouse.up()
    else:
        touch.send('Input.dispatchTouchEvent', {'type': 'touchStart', 'touchPoints': [{'x': x, 'y': y}]})
        for i in range(1, steps + 1):
            touch.send('Input.dispatchTouchEvent', {'type': 'touchMove', 'touchPoints': [{'x': x, 'y': y + (target_y - y) * i / steps}]})
        touch.send('Input.dispatchTouchEvent', {'type': 'touchEnd', 'touchPoints': []})
    page.wait_for_timeout(100)


def desktop(browser):
    errors = []
    context = browser.new_context(viewport={'width': 1280, 'height': 900})
    guard(context)
    page, data = open_picker(context, errors)
    seg = ids(data)
    check('the friend in the race is invited', page.locator('input[name=tokens]').first.is_checked(), True)
    page.uncheck('#rpInView')                                  # the whole list, whatever the map shows

    poll(lambda: names(page), DONE, 'Done by all of you: both of you first, then most done', page)
    page.select_option('#rpSort', 'most')
    poll(lambda: names(page), ['Castle climb', 'Alpha hill', 'Beta lane'], 'Most done', page)
    page.select_option('#rpSort', 'recent')
    poll(lambda: names(page), ['Beta lane', 'Alpha hill', 'Castle climb'], 'Recently done', page)
    page.select_option('#rpSort', 'name')
    page.fill('#rpSearch', 'LANE')
    poll(lambda: names(page), ['Beta lane'], 'the search, any case', page)
    page.fill('#rpSearch', 'road')
    poll(lambda: names(page), ['Dale road'], 'the search finds one nobody has done', page)
    page.fill('#rpSearch', '')
    poll(lambda: names(page), DONE, 'cleared, only the ones done', page)
    page.check('#rpShowAll')
    poll(lambda: names(page), ALL, 'Show all', page)
    settle(page)

    page.select_option('#rpSort', 'near')
    check('Nearest to shows its box', page.locator('#rpNearBox').is_visible(), True)
    check('and says where names go', 'Headwind sends the text of a place name to the Nominatim of OpenStreetMap' in ' '.join(page.locator('#rpNearNote').text_content().split()), True)
    echo = data['segments'][[s['name'] for s in data['segments']].index('Echo rise')]['start']
    pick_near(page, f'{echo[0]:.5f}, {echo[1]:.5f}', 'Coordinates')
    poll(lambda: names(page), ['Echo rise', 'Dale road', 'Castle climb', 'Beta lane', 'Alpha hill'], 'nearest to typed coordinates', page)
    check('each row says how far', page.locator('#rpList .rp-row .rp-meta').first.text_content().startswith('0.'), True)
    poll(lambda: page.evaluate('() => [Math.round(rp.map.getCenter().lat * 1000), Math.round(rp.map.getCenter().lng * 1000)]'),
         [round(echo[0] * 1000), round(echo[1] * 1000)], 'the map moves to the coordinates', page)
    page.fill('#rpNear', '')                                   # back to the map's centre, which is where those coordinates were
    page.dispatch_event('#rpNear', 'input')
    poll(lambda: names(page)[0], 'Echo rise', 'nearest the map’s centre once the box is empty', page)
    pick_near(page, 'alpha', 'Segment')
    poll(lambda: names(page), ALL, 'nearest to a segment, by name', page)
    pick_near(page, 'beta ro', 'Saved')
    poll(lambda: names(page)[:2], ['Beta lane', 'Alpha hill'], 'nearest to a saved route, by name', page)
    pick_near(page, 'Echoville', 'Look')                        # the test's server answers for Nominatim
    poll(lambda: names(page)[0], 'Echo rise', 'nearest to a place looked up', page)
    check('the place is in the box', page.input_value('#rpNear'), 'Echoville, Somewhere')
    shot(page, 'desktop-nearest')

    page.select_option('#rpSort', 'name')
    for n in ('Alpha hill', 'Beta lane', 'Castle climb'):
        page.click(f'#rpList .rp-row[data-seg="{seg[n]}"] .rp-name')
    poll(lambda: tray(page), DONE, 'ticked rows go in the tray in order', page)
    rows = page.locator('#rpTrayList li')
    drag(page, rows.nth(2).locator('.rp-grip'), rows.nth(0).bounding_box()['y'] + 2)
    poll(lambda: tray(page), ['Castle climb', 'Alpha hill', 'Beta lane'], 'drag the last to the top (mouse)', page)
    check('the form posts that order', posted(page), [seg['Castle climb'], seg['Alpha hill'], seg['Beta lane']])
    check('and says so', page.locator('#rpTrayHint').text_content(), 'Castle climb is number 1 now.')
    box = rows.nth(2).bounding_box()
    drag(page, rows.nth(0).locator('.rp-grip'), box['y'] + box['height'] - 2)
    poll(lambda: tray(page), DONE, 'drag the first to the bottom (mouse)', page)
    page.click('#rpTrayList li >> nth=0 >> [aria-label=Later]')
    poll(lambda: tray(page), ['Beta lane', 'Alpha hill', 'Castle climb'], 'the down button still works', page)
    check('the list numbers follow the tray', page.locator(f'#rpList .rp-row[data-seg="{seg["Beta lane"]}"] .race-num').text_content(), '1')
    shot(page, 'desktop-tray')
    check('no script errors at desktop width', errors, [])
    context.close()


def phone(browser):
    errors = []
    context = browser.new_context(viewport={'width': 390, 'height': 844}, device_scale_factor=2, is_mobile=True, has_touch=True)
    guard(context)
    page, data = open_picker(context, [])
    seg = ids(data)
    page.close()
    q = ''.join(f'&segment={seg[n]}' for n in DONE)
    page, data = open_picker(context, errors, q)
    poll(lambda: tray(page), DONE, 'a phone opens with the picks it came with', page)
    page.uncheck('#rpInView')
    page.select_option('#rpSort', 'recent')
    poll(lambda: names(page), ['Beta lane', 'Alpha hill', 'Castle climb'], 'Recently done at phone width', page)
    page.fill('#rpSearch', 'castle')
    poll(lambda: names(page), ['Castle climb'], 'the search at phone width', page)
    page.fill('#rpSearch', '')
    poll(lambda: page.locator('#rpTray').bounding_box()['y'] < 844, True, 'the tray is on screen', page)
    grip = page.locator('#rpTrayList li').nth(2).locator('.rp-grip')
    gb = grip.bounding_box()
    check('the grip is big enough for a finger', gb['width'] >= 32 and gb['height'] >= 28, True)
    touch = context.new_cdp_session(page)
    before = page.evaluate('() => window.scrollY')
    drag(page, grip, page.locator('#rpTrayList li').nth(0).bounding_box()['y'] + 2, touch)
    poll(lambda: tray(page), ['Castle climb', 'Alpha hill', 'Beta lane'], 'drag the last to the top (finger)', page)
    check('the page didn’t scroll under the finger', page.evaluate('() => window.scrollY'), before)
    check('the form posts that order', posted(page), [seg['Castle climb'], seg['Alpha hill'], seg['Beta lane']])
    shot(page, 'phone-tray')
    page.select_option('#rpSort', 'near')
    pick_near(page, 'castle', 'Segment')
    poll(lambda: names(page)[0], 'Castle climb', 'Nearest to at phone width', page)
    shot(page, 'phone-nearest')
    check('no script errors at phone width', errors, [])
    context.close()


def main():
    with sync_playwright() as p:
        try:
            browser = p.chromium.launch()
        except PlaywrightError as e:
            print(f'Chromium could not be started: {e}'.splitlines()[0])
            return 77
        try:
            desktop(browser)
            phone(browser)
        except (Wrong, PlaywrightError) as e:
            print(f'WRONG {e}')
            return 1
        finally:
            browser.close()
    return 0


if __name__ == '__main__':
    sys.exit(main())
