"""The key of a chart lists only what the chart shows (static/js/recolour.js), in Chromium through Playwright, for
tests/test_chart_key_browser.py: python3 -I tests/browser/chart_key.py <the repo's static folder>. The page is made here, with the real
Chart.js, and the scripts in the order of templates/base.html; every other request is refused. Exits 0 when all is well, 1 with the first
thing wrong, 77 when Chromium can't be started."""
import sys
from pathlib import Path
from urllib.parse import urlsplit

from playwright.sync_api import Error as PlaywrightError
from playwright.sync_api import sync_playwright

STATIC = Path(sys.argv[1])
PAGE = '''<!DOCTYPE html><html data-scheme="light"><head><link rel="stylesheet" href="/static/css/style.css">
<script type="application/json" id="unitsData">{}</script><script src="/static/js/units.js"></script>
<script src="/static/vendor/chart.js-4.4.0/chart.umd.js"></script><script src="/static/js/recolour.js"></script></head>
<body><div style="width:600px; height:300px"><canvas id="c"></canvas></div></body></html>'''
KEY = '''([type, sets]) => {
  const c = new Chart(document.getElementById('c'), { type, data: { labels: ['a', 'b'], datasets: sets }, options: { animation: false } });
  const key = c.legend.legendItems.map(i => i.text);
  c.destroy();
  return key;
}'''


def serve(route):
    url = urlsplit(route.request.url)
    if url.netloc == 'headwind.test' and url.path == '/':
        route.fulfill(content_type='text/html', body=PAGE)
    elif url.netloc == 'headwind.test' and url.path.startswith('/static/'):
        route.fulfill(path=STATIC / url.path[len('/static/'):])
    else:
        route.abort()


def main():
    with sync_playwright() as p:
        try:
            browser = p.chromium.launch()
        except PlaywrightError as e:
            print(e)
            sys.exit(77)
        page = browser.new_page()
        page.route('**/*', serve)
        page.goto('http://headwind.test/')

        def check(what, kind, sets, want):
            got = page.evaluate(KEY, [kind, sets])
            if got != want:
                print(f'WRONG  {what}: got {got!r}, want {want!r}')
                sys.exit(1)
            print(f'ok  {what}')

        check('bars that are all 0 or empty are not in the key', 'bar',
              [{'label': 'Rides', 'data': [0, 2]}, {'label': 'Swims', 'data': [0, 0]}, {'label': 'Yoga', 'data': [None, 0]}], ['Rides'])
        check('a line at 0 is, and one without a value is not', 'line',
              [{'label': 'Form', 'data': [0, 0]}, {'label': 'Last 90 days', 'data': [None, None]}, {'label': 'Best', 'data': []}], ['Form'])
        check('points with x and y', 'line',
              [{'label': 'Alex', 'data': [{'x': 0, 'y': 5}]}, {'label': 'Sam', 'data': [{'x': 0, 'y': None}]}], ['Alex'])
        check('a line in a bar chart follows the rule for lines', 'bar',
              [{'label': 'Speed', 'data': [0, 0]}, {'type': 'line', 'label': 'Rides', 'data': [0, 0]}], ['Rides'])
        browser.close()


main()
