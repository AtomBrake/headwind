"""Where the heatmap opens, in a real browser (tests/browser/heatmap_view.py drives static/js/heatmap.js), at desktop and phone widths: the area with
the most activities, not a box around one abroad as well. On the race picker's test server. With no Playwright (CI, most installs) it skips."""
import os
import subprocess
from datetime import date, timedelta
from pathlib import Path

import pytest

import config
import database
from services import map_tiles
from tests.test_race_picker_browser import server      # noqa: F401  (fixture)
from tests.test_segment_race import add_ride, at, up

DRIVER = Path(__file__).parent / 'browser' / 'heatmap_view.py'
FAR = (25.0, 45.0)


def test_the_heatmap_opens_on_the_usual_area(server, tmp_path, monkeypatch):      # noqa: F811
    pw, base, cookie, _ = server
    monkeypatch.setattr(map_tiles, 'keys', lambda *a: {'thunderforest': '', 'os': 'made-up'})
    d = database.connect(config.Config.DATABASE)
    for i in range(6):
        add_ride(d, f'home{i}', (date.today() - timedelta(days=30 + i)).isoformat(), up(6, x=i * 500), sport='Run' if i % 2 else 'Ride')
    away = up(6)
    lat0, lng0 = at(0, 0)
    away['latlng']['data'] = [[lat - lat0 + FAR[0], lng - lng0 + FAR[1]] for lat, lng in away['latlng']['data']]
    add_ride(d, 'away', (date.today() - timedelta(days=20)).isoformat(), away)
    d.close()
    shots = os.environ.get('HEADWIND_SHOTS')
    home = at(0, 800)
    r = subprocess.run([pw, '-I', str(DRIVER), base, cookie, f'{home[0]},{home[1]}', f'{FAR[0]},{FAR[1]}'] + ([shots] if shots else []),
                       capture_output=True, encoding='utf-8', timeout=180, cwd=str(tmp_path))
    if r.returncode == 77:
        pytest.skip(r.stdout.strip() or 'Chromium could not be started')
    assert r.returncode == 0, r.stdout + r.stderr
