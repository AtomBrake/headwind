"""Pointing at one chart of an activity marks the point on all of them (static/js/chart_link.js), in Chromium through Playwright, for
tests/test_chart_link_browser.py, which starts the server: python3 -I tests/browser/chart_link.py <base url> <session cookie> [<folder for
screenshots>]. Every request off the test server is refused, map tiles included. Exits 0 when all is well, 1 with the first thing wrong, 77
when Chromium can't be started."""
import sys
from urllib.parse import urlsplit

from playwright.sync_api import Error as PlaywrightError
from playwright.sync_api import sync_playwright

BASE = sys.argv[1]
COOKIE_NAME, COOKIE = sys.argv[2].split('=', 1)
SHOTS = sys.argv[3] if len(sys.argv) > 3 else None
HOST = urlsplit(BASE).netloc
# Each chart's marked points as [the tooltip's title, how many lines have one], or null with none. The tooltip must agree with the marks.
MARKS = '''() => Object.fromEntries([...document.querySelectorAll('canvas')].map((el, i) => [el.id || 'chart' + i, Chart.getChart(el)])
  .filter(([, c]) => c && c.canvas.id !== 'matchedChart').map(([id, c]) => {
    const on = c.getActiveElements(), tip = c.tooltip.getActiveElements();
    if (on.length !== tip.length) return [id, 'marks and tooltip differ'];
    return [id, on.length ? [c.tooltip.title[0], on.length] : null];
  }))'''
DOTS = '''() => document.querySelectorAll('.leaflet-overlay-pane path[stroke-width="2"]').length'''


def check(what, got, want):
    if got != want:
        print(f'WRONG  {what}: got {got!r}, want {want!r}')
        sys.exit(1)
    print(f'ok  {what}')


def spot(page, chart, f):
    """Where a chart's plot is, f of the way across, scrolled into view."""
    el = page.locator('#' + chart) if not chart.startswith('chart') else page.locator('canvas').nth(int(chart[5:]))
    el.scroll_into_view_if_needed()
    box = el.bounding_box()
    a = el.evaluate('el => { const a = Chart.getChart(el).chartArea; return [a.left, a.right, a.top, a.bottom]; }')
    return box['x'] + a[0] + f * (a[1] - a[0]), box['y'] + (a[2] + a[3]) / 2


def point(page, chart, f):
    page.mouse.move(*spot(page, chart, f))
    page.wait_for_timeout(250)
    return page.evaluate(MARKS)


def away(page):
    page.mouse.move(2, 2)
    page.wait_for_timeout(250)
    return set(page.evaluate(MARKS).values())


def shot(page, name):
    if SHOTS:
        page.screenshot(path=f'{SHOTS}/{name}.png')


def secs(title):
    """'7.01 km · 0:16:42' or '0:16:42' -> seconds"""
    h, m, s = title.split(' · ')[-1].split(':')
    return int(h) * 3600 + int(m) * 60 + int(s)


def main():
    with sync_playwright() as p:
        try:
            browser = p.chromium.launch()
        except PlaywrightError as e:
            print(e)
            sys.exit(77)
        ctx = browser.new_context(viewport={'width': 1440, 'height': 1000}, device_scale_factor=2)
        ctx.add_cookies([{'name': COOKIE_NAME, 'value': COOKIE, 'url': BASE}])
        def local(r):
            r.continue_() if urlsplit(r.request.url).netloc == HOST else r.abort()
        ctx.route('**/*', local)
        page = ctx.new_page()
        errors = []
        page.on('pageerror', lambda e: errors.append(str(e)))

        # ── An activity with a map, a friend and a phone's sensors ──
        page.goto(BASE + '/activities/outdoor')
        streams = ['elevChart', 'speedChart', 'powerChart', 'cadenceChart']
        phone = ['roughChart', 'baroChart']
        plain = page.evaluate(DOTS)
        for axis in ('distance', 'time'):
            page.locator(f'#chartAxis [data-axis="{axis}"]').click()
            for source in ('powerChart', 'elevChart'):
                m = point(page, source, 0.25)
                check(f'{source} against {axis}: every chart has the same point', {k: m[k] for k in streams},
                      {k: [m[source][0], 2 if k == 'elevChart' else 1] for k in streams})
                check('and the map has one dot', page.evaluate(DOTS) - plain, 1)
                check('and the phone charts its minute', [m[k] and m[k][0] for k in phone], [f"{round(secs(m[source][0]) / 60)} min"] * 2)
            if axis == 'distance':
                shot(page, 'activity')
        check('past the end of the phone recording it has no point', [point(page, 'powerChart', 0.8)[k] for k in phone], [None, None])
        m = point(page, 'roughChart', 0.5)
        near = [abs(secs(m[k][0]) - 900) < 30 for k in streams]
        check('from a phone chart to the others', near, [True] * 4)
        check('away from the charts, no marks', away(page), {None})
        check('and no dot', page.evaluate(DOTS), plain)
        # The pointer leaves in the same frame as it moves: Chart.js tells of the move after it left
        x, y = spot(page, 'powerChart', 0.5)
        page.evaluate('''([x, y]) => { const el = document.getElementById('powerChart'), o = { clientX: x, clientY: y, bubbles: true };
          el.dispatchEvent(new PointerEvent('pointermove', o)); el.dispatchEvent(new MouseEvent('mousemove', o));
          el.dispatchEvent(new MouseEvent('mouseout', o)); el.dispatchEvent(new MouseEvent('mouseleave', o)); }''', [x, y])
        page.wait_for_timeout(250)
        check('a quick exit leaves no marks', set(page.evaluate(MARKS).values()), {None})

        # From the track, as before
        page.locator('#map').scroll_into_view_if_needed()
        box = page.locator('#map').bounding_box()
        x, y = page.evaluate('() => { const p = _rideMap.latLngToContainerPoint(_rideCoords[600]); return [p.x, p.y]; }')
        page.mouse.move(box['x'] + x, box['y'] + y)
        page.wait_for_timeout(250)
        m = page.evaluate(MARKS)
        check('from the track to every chart', [m[k] is not None for k in streams + phone], [True] * 6)
        check('away from the track, no marks', away(page), {None})

        # A new segment: the charts show only its part
        page.evaluate('() => { enterSegmentMode(); }')
        page.evaluate('''() => { document.getElementById('segStartSlider').value = 400; updateSegmentFromSliders('start');
                                 document.getElementById('segEndSlider').value = 700; updateSegmentFromSliders('end'); }''')
        page.wait_for_timeout(500)
        m = point(page, 'powerChart', 0.5)
        check('in a new segment, the same point', {m[k][0] for k in streams}, {m['powerChart'][0]})
        check('which is in the segment', 800 <= secs(m['powerChart'][0]) <= 1400, True)
        away(page)
        page.evaluate('() => cancelSegment()')
        page.wait_for_timeout(200)

        # A finger, on a page of its own with no mouse: the point stays until the next touch somewhere else
        phone_ctx = browser.new_context(**p.devices['Pixel 7'])
        phone_ctx.add_cookies([{'name': COOKIE_NAME, 'value': COOKIE, 'url': BASE}])
        phone_ctx.route('**/*', local)
        phone_page = phone_ctx.new_page()
        phone_page.on('pageerror', lambda e: errors.append(str(e)))
        phone_page.goto(BASE + '/activities/outdoor')
        x, y = spot(phone_page, 'powerChart', 0.3)
        # A drag and not a tap: after a tap, Chromium here moves its own mouse from 0,0, which ends the touch
        finger = phone_ctx.new_cdp_session(phone_page)

        def touch(kind, *at):
            finger.send('Input.dispatchTouchEvent', {'type': kind, 'touchPoints': [{'x': at[0], 'y': at[1]}] if at else []})
        touch('touchStart', x, y)
        for step in range(1, 6):
            touch('touchMove', x + step * 10, y)
        touch('touchEnd')
        phone_page.wait_for_timeout(250)
        m = phone_page.evaluate(MARKS)
        shot(phone_page, 'phone')
        check('a finger marks a point, which stays', m['powerChart'] is not None, True)
        check('on every chart', {m[k] and m[k][0] for k in streams}, {m['powerChart'][0]})
        touch('touchStart', 5, 300)
        touch('touchEnd')
        phone_page.wait_for_timeout(250)
        check('a touch elsewhere takes the marks away', set(phone_page.evaluate(MARKS).values()), {None})
        phone_ctx.close()

        # ── Indoors, with no map ──
        page.goto(BASE + '/activities/indoor')
        m = point(page, 'powerChart', 0.5)
        check('no map: every chart has the same point', m, {k: m['powerChart'] for k in ('hrChart', 'powerChart', 'cadenceChart')})
        check('with a time', abs(secs(m['powerChart'][0]) - 1800) < 30, True)
        shot(page, 'indoor')
        check('no map: away from the charts, no marks', away(page), {None})

        # ── Two recordings side by side ──
        page.goto(BASE + '/activities/kept/duplicate/aside?compare=1')
        plain = page.evaluate(DOTS)
        m = point(page, 'chart1', 0.5)
        check('recordings: every chart has both lines', [v and v[1] for v in m.values()], [2] * len(m))
        check('there are some', len(m) > 2, True)
        check('at the same minute', {v[0] for v in m.values()}, {m['chart1'][0]})
        check('and the map both dots', page.evaluate(DOTS) - plain, 2)
        shot(page, 'recordings')
        check('recordings: away from the charts, no marks', away(page), {None})

        # ── With a friend ──
        page.goto(BASE + '/activities/outdoor/together/sams')
        m = point(page, 'togetherHr', 0.5)
        check('with a friend: both charts have both lines', m, {k: [m['togetherHr'][0], 2] for k in ('togetherSpeed', 'togetherHr')})
        shot(page, 'together')
        check('with a friend: away from the charts, no marks', away(page), {None})
        check('no script errors', errors, [])
        browser.close()


main()
