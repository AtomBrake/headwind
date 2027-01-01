"""A route from a GPX file in the planner (static/js/route_builder.js, route_heights.js) in Chromium through Playwright, for
tests/test_planner_file_browser.py, which starts the server: python3 -I tests/browser/planner_file.py <base url> <session cookie>
[<folder for screenshots>]. It imports a file without heights, calculates its climb, edits it as a copy, pulls its line, clicks it and moves a waypoint,
and looks which parts still have the line of the file. Every request off the test server is refused. Exits 0 when all is well, 1 with the
first thing wrong, 77 when Chromium can't be started."""
import sys
from urllib.parse import urlsplit

from playwright.sync_api import Error as PlaywrightError
from playwright.sync_api import sync_playwright

BASE = sys.argv[1]
COOKIE_NAME, COOKIE = sys.argv[2].split('=', 1)
SHOTS = sys.argv[3] if len(sys.argv) > 3 else None
GPX = ('<?xml version="1.0"?><gpx version="1.1" creator="x" xmlns="http://www.topografix.com/GPX/1/1"><trk><name>Long lane</name><type>hiking</type><trkseg>'
       + ''.join(f'<trkpt lat="{53.36 + i * 0.0003:.5f}" lon="-1.8"></trkpt>' for i in range(160)) + '</trkseg></trk></gpx>')


def check(what, got, want):
    if got != want:
        print(f'WRONG  {what}: got {got!r}, want {want!r}')
        sys.exit(1)
    print(f'ok  {what}')


def poll(fn, want, what, page):
    got = None
    for _ in range(100):
        got = fn()
        if got == want:
            break
        page.wait_for_timeout(50)
    check(what, got, want)


def legs(page):
    """One letter for each leg: l for the line of the file, r for roads and paths, s for a straight line, ? while the page waits."""
    return page.evaluate("() => legs.map(function (x) { return !x ? '?' : x.line ? 'l' : x.straight ? 's' : 'r'; }).join('')")


def at(page, lat, lng):
    """Where a place is on the screen."""
    return page.evaluate("""p => { var q = map.latLngToContainerPoint(p), b = map.getContainer().getBoundingClientRect();
                                   return [b.left + q.x, b.top + q.y]; }""", [lat, lng])


def drag(page, start, by, drop=True):
    page.mouse.move(*start)
    page.mouse.down()
    page.mouse.move(start[0] + by / 2, start[1], steps=3)
    page.mouse.move(start[0] + by, start[1], steps=3)
    if drop:
        page.mouse.up()


def shot(page, name):
    if SHOTS:
        page.screenshot(path=f'{SHOTS}/{name}.png')


def main():
    with sync_playwright() as p:
        try:
            browser = p.chromium.launch()
        except PlaywrightError as e:
            print(e)
            sys.exit(77)
        ctx = browser.new_context(viewport={'width': 1280, 'height': 900}, device_scale_factor=2 if SHOTS else 1)
        ctx.add_cookies([{'name': COOKIE_NAME, 'value': COOKIE, 'url': BASE}])
        ctx.route('**/*', lambda r: r.continue_() if urlsplit(r.request.url).netloc == urlsplit(BASE).netloc else r.abort())
        page = ctx.new_page()
        page.set_default_timeout(10_000)
        errors = []
        page.on('pageerror', lambda e: errors.append(str(e)))
        page.goto(BASE + '/planner/')
        check('the planner opens', urlsplit(page.url).path, '/planner/')

        page.set_input_files('#gpxFiles', {'name': 'lane.gpx', 'mimeType': 'application/gpx+xml', 'buffer': GPX.encode()})
        button = page.get_by_role('button', name='Calculate the climb')
        button.wait_for()
        check('a file without heights has no climb', page.locator('#trackGain').inner_text(), '—')
        shot(page, 'no-heights')
        button.click()
        poll(lambda: page.locator('#trackGain').inner_text(), '159 m', 'the button finds it', page)
        poll(lambda: page.locator('#trackHeights').is_visible(), False, 'and goes', page)
        check('with the profile', page.locator('#elevBox').is_visible(), True)
        shot(page, 'heights')

        page.get_by_role('button', name='Edit as a copy').click()
        poll(lambda: legs(page), 'l' * 11, 'a copy keeps the line, in parts', page)
        check('a hike is planned on foot, off road', page.evaluate('() => [by, surface, sport]'), ['foot', 'offroad', 'Hike'])
        check('the climb stays', page.locator('#statGain').inner_text(), '159 m')
        page.wait_for_timeout(400)                              # the map's move to the route
        wps = page.evaluate('() => waypoints')

        middle = (wps[4]['lat'] + wps[5]['lat']) / 2
        drag(page, at(page, middle, -1.8), 60, drop=False)
        page.keyboard.press('Escape')
        page.mouse.up()
        poll(lambda: legs(page), 'l' * 11, 'Esc puts the line back', page)
        check('with its points', page.evaluate('() => waypoints'), wps)

        drag(page, at(page, middle, -1.8), 60)
        poll(lambda: legs(page), 'llllrrllllll', 'the line pulled: the new part follows a way, and the rest stays', page)
        shot(page, 'pulled')
        page.wait_for_timeout(400)

        cut = page.evaluate("() => { var l = waypoints[2].line; return l[5]; }")
        page.mouse.click(*at(page, cut[0], cut[1]))
        poll(lambda: legs(page), 'lllllrrllllll', 'a click on the line adds a waypoint and keeps the line', page)
        page.wait_for_timeout(400)

        last = page.evaluate('() => waypoints[waypoints.length - 2]')
        drag(page, at(page, last['lat'], last['lng']), 50)
        poll(lambda: legs(page), 'lllllrrllllrr', 'a waypoint moved: the two parts beside it follow ways', page)

        page.wait_for_timeout(400)
        one = page.evaluate('() => waypoints[1]')
        page.mouse.click(*at(page, one['lat'], one['lng']))
        page.get_by_role('button', name='Remove').click()
        poll(lambda: legs(page), 'rlllrrllllrr', 'a waypoint removed: a way in its place', page)
        check('no message of an error', page.locator('#planError').is_visible(), False)
        check('no script errors', errors, [])
        browser.close()


main()
