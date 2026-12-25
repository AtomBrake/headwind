"""Scan QR code on the Friends page in Chromium, for tests/test_friend_scan_browser.py: python3 -I tests/browser/friend_scan.py <base url>
<session cookie> <the friend's link> <film of its QR code> <film of another QR code> [<folder for screenshots>]. Chromium's camera plays the
film. Exits 0 when all is well, 1 with the first thing wrong, 77 when Chromium can't be started."""
import sys
from urllib.parse import urlsplit

from playwright.sync_api import Error as PlaywrightError
from playwright.sync_api import sync_playwright

BASE, COOKIE, LINK, FRIEND, OTHER = sys.argv[1:6]
SHOTS = sys.argv[6] if len(sys.argv) > 6 else None
COOKIE_NAME, COOKIE = COOKIE.split('=', 1)
HOST = urlsplit(BASE).netloc
# The tracks the page got from the camera, to see that they are stopped
WATCH = """window.tracks = []; const ask = navigator.mediaDevices.getUserMedia.bind(navigator.mediaDevices);
navigator.mediaDevices.getUserMedia = c => ask(c).then(s => { window.tracks.push(...s.getTracks()); return s; });"""
NO_DETECTOR = 'delete window.BarcodeDetector;'                                  # as Safari and Firefox
NO_CAMERA = "Object.defineProperty(navigator, 'mediaDevices', {value: undefined});"      # as a page on plain http
REFUSED = "navigator.mediaDevices.getUserMedia = () => Promise.reject(new DOMException('no', 'NotAllowedError'));"


def check(what, good, page):
    if not good:
        if SHOTS:
            page.screenshot(path=f'{SHOTS}/wrong.png')
        sys.exit(f"{what}: hint {page.inner_text('#scan-hint')!r}, code {page.input_value('#probe-code')!r}")
    print('ok ', what)


def poll(fn, page, secs=15):
    for _ in range(secs * 10):
        if fn():
            return True
        page.wait_for_timeout(100)
    return False


def visit(p, film, *scripts):
    try:
        b = p.chromium.launch(args=['--use-fake-ui-for-media-stream', '--use-fake-device-for-media-stream', f'--use-file-for-fake-video-capture={film}'])
    except PlaywrightError as e:
        print(e)
        sys.exit(77)
    ctx = b.new_context(viewport={'width': 420, 'height': 900})
    ctx.add_cookies([{'name': COOKIE_NAME, 'value': COOKIE, 'url': BASE}])
    page = ctx.new_page()
    page.errors, page.asked = [], []
    page.on('pageerror', lambda e: page.errors.append(str(e)))

    def route(r):
        if urlsplit(r.request.url).netloc not in ('', HOST):
            return r.abort()
        if r.request.url.endswith('/friends/probe'):
            page.asked.append(r.request.post_data_json)
            return r.fulfill(json={'url': 'https://alice.example', 'code': LINK, 'riders': [{'name': 'Alice', 'isDefault': True}]})
        r.continue_()
    page.route('**/*', route)
    for s in scripts:
        page.add_init_script(s)
    page.goto(BASE + '/friends')
    return b, page


def is_open(page):
    return page.evaluate("document.getElementById('scan-dialog').open")


def stopped(page):
    return page.evaluate("window.tracks.length > 0 && window.tracks.every(t => t.readyState === 'ended')")


with sync_playwright() as p:
    for how, more in (('with the browser\'s own detector', []), ('with no BarcodeDetector', [NO_DETECTOR])):
        b, page = visit(p, FRIEND, WATCH, *more)
        page.click('#scan-open')
        check(f'reads the code {how}', poll(lambda: page.is_visible('#add-form'), page), page)
        check('asks once, with the link', page.asked == [{'code': LINK}] and page.input_value('#form-code') == LINK, page)
        check('closes and stops the camera', not is_open(page) and poll(lambda: stopped(page), page), page)
        check('no script errors ' + str(page.errors), not page.errors, page)
        b.close()

    b, page = visit(p, OTHER, WATCH)
    page.click('#scan-open')
    check('says when it is another QR code', poll(lambda: 'not a friend code' in page.inner_text('#scan-hint'), page), page)
    if SHOTS:
        page.screenshot(path=f'{SHOTS}/scanning.png')
    check('and goes on', is_open(page) and not page.asked, page)
    page.keyboard.press('Escape')
    check('Escape stops the camera', poll(lambda: stopped(page), page), page)
    page.click('#scan-open')
    check('it can start again', poll(lambda: 'not a friend code' in page.inner_text('#scan-hint'), page), page)
    page.click('#scan-dialog button')
    check('Cancel stops the camera', not is_open(page) and poll(lambda: stopped(page), page), page)
    page.click('#scan-open')
    page.keyboard.press('Escape')                                    # before the camera has started
    page.wait_for_timeout(2000)
    check('closed at once, no camera stays on', stopped(page), page)
    page.errors = [e for e in page.errors if 'play() request was interrupted' not in e]        # html5-qrcode's own, and harmless
    check('no script errors ' + str(page.errors), not page.errors, page)
    b.close()

    for script, words in ((NO_CAMERA, 'https address'), (REFUSED, 'does not permit the camera')):
        b, page = visit(p, FRIEND, script)
        page.click('#scan-open')
        check(words, poll(lambda: words in page.inner_text('#scan-hint'), page), page)
        b.close()
