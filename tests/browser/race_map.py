"""A segment race's map in Chromium, through Playwright, for tests/test_challenge_race_map_browser.py, which starts the server and makes the race:
python3 -I tests/browser/race_map.py <base url> <session cookie> <race id> <Alpha hill's id> <Alpha twin's id> <Beta lane's id> [<folder for
screenshots>]. The race has two segments under one another (Alpha hill and Alpha twin), one alone (Beta lane) and one that isn't found here
yet (Castle climb). Every request off the test server is refused. Exits 0 when all is well, 1 with the first thing wrong, 77 when Chromium
can't be started."""
import json
import sys
from urllib.parse import urlsplit

from playwright.sync_api import Error as PlaywrightError
from playwright.sync_api import sync_playwright

BASE, COOKIE, CID, HILL, TWIN, LANE = sys.argv[1:7]
SHOTS = sys.argv[7] if len(sys.argv) > 7 else None
HOST = urlsplit(BASE).netloc
RACE = f'{BASE}/challenges/{CID}'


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


def open_race(page):
    page.goto(RACE)
    page.locator('#raceMap').scroll_into_view_if_needed()
    page.wait_for_timeout(300)


def middle(page, n):
    """The middle of segment n's line on the screen: halfway between its number's start and its flag. The lines of the test run due north."""
    segs = json.loads(page.locator('#raceData').text_content())
    i = [s['n'] for s in segs].index(n)
    start = page.locator('#raceMap .leaflet-overlay-pane path[fill-opacity="1"]').nth(i).bounding_box()
    flag = page.locator('#raceMap .leaflet-marker-icon', has_text='🏁').nth(i).bounding_box()
    x = start['x'] + start['width'] / 2
    return x, (start['y'] + start['height'] / 2 + flag['y'] + 18) / 2


def names(page):
    return page.locator('.seg-pick li').all_text_contents()


def run(browser, name, **ctx_args):
    context = browser.new_context(**ctx_args)
    context.route('**/*', route)
    key, value = COOKIE.split('=', 1)
    context.add_cookies([{'name': key, 'value': value, 'url': BASE}])
    page, errors = context.new_page(), []
    page.on('pageerror', lambda e: errors.append(str(e)))
    press = page.touchscreen.tap if ctx_args.get('has_touch') else page.mouse.click

    open_race(page)
    x, y = middle(page, 3)
    with page.expect_navigation():
        press(x + 5, y)                                        # beside the line: near enough
    check(f'{name}: a click by a line opens its segment', page.url, f'{BASE}/segments/{LANE}')

    open_race(page)
    with page.expect_navigation():
        page.locator('#raceMap .race-num', has_text='3').click()
    check(f'{name}: and so does its number', page.url, f'{BASE}/segments/{LANE}')

    open_race(page)
    press(*middle(page, 1))
    page.wait_for_selector('.seg-pick')
    check(f'{name}: two under the click are a list', sorted(names(page)), ['1. Alpha hill', '2. Alpha twin'])
    page.wait_for_timeout(400)
    if SHOTS:
        page.screenshot(path=f'{SHOTS}/race-map-{name}.png')
    with page.expect_navigation():
        page.locator('.seg-pick a', has_text='Alpha twin').click()
    check(f'{name}: a name in the list opens its segment', page.url, f'{BASE}/segments/{TWIN}')

    open_race(page)
    page.locator('#raceMap .race-num', has_text='2').click()
    page.wait_for_selector('.seg-pick')
    check(f'{name}: numbers on top of each other are a list', names(page), ['1. Alpha hill', '2. Alpha twin'])

    open_race(page)
    press(*middle(page, 4))
    page.wait_for_selector('.seg-pick')
    check(f'{name}: one that is not here yet says so', names(page), ['4. Castle climbNot found here yet'])
    check(f'{name}: and has no link', page.locator('.seg-pick a').count(), 0)

    open_race(page)
    x3, y3 = middle(page, 3)
    x1, _ = middle(page, 1)
    press((x1 + x3) / 2, y3)
    page.wait_for_timeout(300)
    check(f'{name}: a click on no segment does nothing', [page.url, page.locator('.seg-pick').count()], [RACE, 0])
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
