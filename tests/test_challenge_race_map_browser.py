"""The map of a segment race in a real browser: a click on a segment opens its page (tests/browser/race_map.py drives static/js/challenge_race.js),
at desktop and phone widths. On the race picker's test server. With no Playwright (CI, most installs) it skips."""
import os
import subprocess
import urllib.parse
import urllib.request
from datetime import date
from pathlib import Path

import pytest

import config
import database
from tests.test_race_picker_browser import server      # noqa: F401  (fixture)
from tests.test_segment_race import add_segment

DRIVER = Path(__file__).parent / 'browser' / 'race_map.py'


def test_a_click_on_the_map_opens_a_segment(server, tmp_path):      # noqa: F811
    pw, base, cookie, seg = server
    d = database.connect(config.Config.DATABASE)
    twin = add_segment(d, 'Alpha twin', x=3)                         # three metres from Alpha hill: under the same click
    d.close()
    ids = [seg['Alpha hill'], twin, seg['Beta lane'], seg['Castle climb']]
    today = date.today().isoformat()
    form = urllib.parse.urlencode({'metric': 'segments', 'segClass': 'bike', 'sport': 'all', 'segments': ids, 'tokens': 1,
                                   'startDate': today, 'endDate': today}, doseq=True)
    with urllib.request.urlopen(urllib.request.Request(base + '/challenges', form.encode(), {'Cookie': cookie})) as made:
        assert 'error=' not in made.url, made.url
    d = database.connect(config.Config.DATABASE)
    cid = d.execute('SELECT id FROM Challenge').fetchone()[0]
    d.execute('UPDATE ChallengeSegment SET segmentId=NULL WHERE position=4')      # Castle climb: not matched to one here yet
    d.commit()
    d.close()
    shots = os.environ.get('HEADWIND_SHOTS')
    r = subprocess.run([pw, '-I', str(DRIVER), base, cookie, str(cid), *map(str, ids[:3])] + ([shots] if shots else []), capture_output=True,
                       encoding='utf-8', timeout=180, cwd=str(tmp_path))
    if r.returncode == 77:
        pytest.skip(r.stdout.strip() or 'Chromium could not be started')
    assert r.returncode == 0, r.stdout + r.stderr
