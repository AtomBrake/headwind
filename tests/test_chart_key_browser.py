"""The key of a chart lists only what the chart shows: tests/browser/chart_key.py checks static/js/recolour.js in a real browser, with a Python
that has Playwright and Chromium. With none (CI, most installs) it skips."""
import subprocess
from pathlib import Path

import pytest

from tests.test_race_picker_browser import _python_with_playwright

HERE = Path(__file__).parent


def test_the_key_leaves_out_what_the_chart_does_not_show():
    pw = _python_with_playwright()
    if not pw:
        pytest.skip('no Python with Playwright (set HEADWIND_PLAYWRIGHT_PYTHON)')
    r = subprocess.run([pw, '-I', str(HERE / 'browser' / 'chart_key.py'), str(HERE.parent / 'static')],
                       capture_output=True, encoding='utf-8', timeout=120)
    if r.returncode == 77:
        pytest.skip('Chromium cannot be started')
    assert r.returncode == 0, r.stdout + r.stderr
