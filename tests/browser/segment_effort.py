"""The page of one effort on a segment (static/js/segment_effort.js), in Chromium through Playwright, for tests/test_segment_effort_browser.py,
which starts the server: python3 -I tests/browser/segment_effort.py <base url> <session cookie> <{activity: effort id}> [<folder for
screenshots>]. Every request off the test server is refused, map tiles included. Exits 0 when all is well, 1 with the first thing wrong, 77
when Chromium can't be started."""
import json
import sys
from urllib.parse import urlsplit

from playwright.sync_api import Error as PlaywrightError
from playwright.sync_api import sync_playwright

BASE = sys.argv[1]
COOKIE_NAME, COOKIE = sys.argv[2].split('=', 1)
IDS = json.loads(sys.argv[3])
SHOTS = sys.argv[4] if len(sys.argv) > 4 else None
HOST = urlsplit(BASE).netloc
# The tooltip of each chart: its title and its lines, or null
MARKS = '''() => Object.fromEntries([...document.querySelectorAll('canvas')].map(el => [el.id, Chart.getChart(el)]).filter(([, c]) => c)
  .map(([id, c]) => [id, c.tooltip.getActiveElements().length ? [c.tooltip.title[0], ...c.tooltip.body.map(b => b.lines[0])] : null]))'''
DOTS = '''() => document.querySelectorAll('.leaflet-overlay-pane path[stroke-width="2"]').length'''


def check(what, got, want=True):
    if got != want:
        print(f'WRONG  {what}: got {got!r}, want {want!r}')
        sys.exit(1)
    print(f'ok  {what}')


def point(page, chart, f):
    el = page.locator('#' + chart)
    el.scroll_into_view_if_needed()
    box = el.bounding_box()
    a = el.evaluate('el => { const a = Chart.getChart(el).chartArea; return [a.left, a.right, a.top, a.bottom]; }')
    page.mouse.move(box['x'] + a[0] + f * (a[1] - a[0]), box['y'] + (a[2] + a[3]) / 2)
    page.wait_for_timeout(200)
    return page.evaluate(MARKS)


def shot(page, name):
    if SHOTS:
        page.evaluate('() => window.scrollTo(0, 0)')
        page.screenshot(path=f'{SHOTS}/{name}.png', full_page=True)


def main():
    with sync_playwright() as p:
        try:
            browser = p.chromium.launch()
        except PlaywrightError as e:
            print(e)
            sys.exit(77)
        ctx = browser.new_context(viewport={'width': 1440, 'height': 1000}, device_scale_factor=2 if SHOTS else 1)
        ctx.add_cookies([{'name': COOKIE_NAME, 'value': COOKIE, 'url': BASE}])
        ctx.route('**/*', lambda r: r.continue_() if urlsplit(r.request.url).netloc == HOST else r.abort())
        ctx.set_default_timeout(8000)
        page = ctx.new_page()
        errors = []
        page.on('pageerror', lambda e: errors.append(str(e)))

        # ── From the segment, against the PR ──
        page.goto(BASE + '/segments/1')
        page.locator(f'a[href="/segments/1/efforts/{IDS["today"]}"]').click()
        page.wait_for_selector('#effortGap')
        plain = page.evaluate(DOTS)
        for chart in ('effortGap', 'effortPower'):
            m = point(page, chart, 0.3)
            check(f'{chart}: every chart has the same place', len({v[0] for v in m.values()}), 1)
            check('and both athletes, or the gap', [len(m[k]) - 1 for k in ('effortGap', 'effortSpeed', 'effortHr', 'effortPower')], [1, 2, 2, 2])
            check('and the map has two dots', page.evaluate(DOTS) - plain, 2)
        check('ahead before the stop', point(page, 'effortSpeed', 0.3)['effortGap'][1].endswith(' ahead'))
        check('behind after it', point(page, 'effortSpeed', 0.6)['effortGap'][1].endswith(' behind'))
        page.mouse.move(2, 2)
        page.wait_for_timeout(200)
        check('away from the charts, no marks', set(page.evaluate(MARKS).values()), {None})
        check('and no dots', page.evaluate(DOTS), plain)
        shot(page, 'effort')

        purple = page.evaluate("() => cssVar('--c-purple')")
        lit = f'.leaflet-overlay-pane path[stroke="{purple}"]'
        buttons = page.locator('.span-pick')
        check('a part gained, a part lost and the stop', buttons.count(), 3)
        for i in range(3):
            buttons.nth(i).click()
            check(f'part {i} shows on the map, alone', (page.locator(lit).count(), page.locator('.span-pick[aria-pressed="true"]').count()), (1, 1))
        shot(page, 'effort-stop')
        buttons.nth(2).click()
        check('and goes when selected again', (page.locator(lit).count(), page.locator('.span-pick[aria-pressed="true"]').count()), (0, 0))

        # ── Against a friend, who keeps a place private ──
        page.select_option('#effortWith', str(IDS['sams']))
        page.wait_for_url(f'**/efforts/{IDS["today"]}?with={IDS["sams"]}')
        page.wait_for_selector('#effortGap')
        m = point(page, 'effortSpeed', 0.7)
        check('only you in the private place', len(m['effortSpeed']), 2)
        check('and one dot', page.evaluate(DOTS) - plain, 1)
        m = point(page, 'effortSpeed', 0.3)
        check('both before it, the name as text', m['effortSpeed'][2].startswith('Sam <b>: '))
        page.mouse.move(2, 2)
        shot(page, 'effort-friend')

        # ── A run: pace ──
        page.goto(f'{BASE}/segments/2/efforts/{IDS["run2"]}')
        check('pace on foot', point(page, 'effortSpeed', 0.5)['effortSpeed'][1].endswith(' /km'))
        page.mouse.move(2, 2)
        shot(page, 'effort-run')

        page.set_viewport_size({'width': 390, 'height': 844})
        page.goto(f'{BASE}/segments/1/efforts/{IDS["today"]}')
        check('a phone does not scroll sideways', page.evaluate('() => document.documentElement.scrollWidth <= window.innerWidth'))
        shot(page, 'effort-phone')
        page.goto(f'{BASE}/segments/1')
        shot(page, 'segment-phone')
        check('no script errors', errors, [])
        browser.close()


main()
