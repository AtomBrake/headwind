"""The map type picked on one map is every map's for the session: tests/browser/map_type.py checks static/js/maps.js in a real browser, with
a Python that has Playwright and Chromium. With none (CI, most installs) it skips."""
import subprocess
from pathlib import Path

import pytest

from tests.test_race_picker_browser import _python_with_playwright

HERE = Path(__file__).parent


def test_a_picked_map_type_is_every_maps_for_the_session():
    pw = _python_with_playwright()
    if not pw:
        pytest.skip('no Python with Playwright (set HEADWIND_PLAYWRIGHT_PYTHON)')
    r = subprocess.run([pw, '-I', str(HERE / 'browser' / 'map_type.py'), str(HERE.parent / 'static')],
                       capture_output=True, encoding='utf-8', timeout=120)
    if r.returncode == 77:
        pytest.skip('Chromium cannot be started')
    assert r.returncode == 0, r.stdout + r.stderr
