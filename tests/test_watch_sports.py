"""The Watch's list of sports is the web's: /ping sends services/sports.TREE, every sport in it can be recorded (ios/Shared/Sport.swift has it, under
the web's name), and the server stores what the Watch then uploads."""
import re
from pathlib import Path

import pytest

from services import sports
from services.parser import _map_sport
from tests.test_ios_api import phone  # noqa: F401  (the fixture)

IOS = Path(__file__).resolve().parent.parent / 'ios'
SWIFT = (IOS / 'Shared' / 'Sport.swift').read_text(encoding='utf-8')
INTENTS = (IOS / 'HeadwindWatch' / 'WorkoutIntents.swift').read_text(encoding='utf-8')
CASES = dict(re.findall(r'^    case (\w+) = "(\w+)"', SWIFT, re.M))                  # {'alpineSki': 'AlpineSki'}
NAMES = {c: {'poolSwim': 'PoolSwim'}.get(c, raw) for c, raw in CASES.items()}         # stored as "Swim" on the device, from before there were two
TITLES = dict(re.findall(r'case \.(\w+): "([^"]+)"', SWIFT[SWIFT.index('var title'):SWIFT.index('var nameWord')]))


def _timed():
    block = SWIFT[SWIFT.index('var usesGPS'):]
    return {NAMES[c] for c in re.findall(r'\.(\w+)', block[:block.index(': false')])}


@pytest.mark.guard
def test_the_watch_can_record_every_sport_of_the_web():
    assert set(NAMES.values()) == set(sports.SPORTS) - {'Swim'}, 'add the sport to ios/Shared/Sport.swift and HeadwindWatch/WorkoutIntents.swift'
    assert {NAMES[c]: t for c, t in TITLES.items()} == {s: sports.label(s) for s in NAMES.values()}


@pytest.mark.guard
def test_the_action_button_offers_every_sport_under_the_same_name():
    shown = dict(re.findall(r'\.(\w+): DisplayRepresentation\(title: "([^"]+)"', INTENTS))
    assert shown == TITLES


@pytest.mark.guard
def test_the_server_reads_the_type_of_the_watchs_gpx_back():
    own = dict(re.findall(r'case \.(\w+): "([^"]+)"', SWIFT[SWIFT.index('var gpxType'):SWIFT.index('init(stored')]))
    tracks = {c: s for c, s in NAMES.items() if s not in _timed() and s != 'OpenWaterSwim'}      # its GPX says swimming, and the upload which
    assert {s: _map_sport(own.get(c, CASES[c])) for c, s in tracks.items()} == {s: s for s in tracks.values()}


def test_ping_sends_the_webs_list(phone):  # noqa: F811
    got = phone.get('/api/v1/ping', headers=phone.H).get_json()['sports']
    assert [(f['key'], f['label'], f['icon'], [(s['sport'], s['label']) for s in f['sports']]) for f in got] == \
        [(f['key'], f['label'], f['icon'], f['sports']) for f in sports.tree()]


@pytest.mark.parametrize('sport', sorted(_timed()))
def test_every_timed_sport_is_stored_under_its_own_name(phone, sport):  # noqa: F811
    distance = 1000 if sport in ('VirtualRide', 'VirtualRun', 'PoolSwim') else None                 # Sport.hasDistance
    r = phone.post('/api/v1/activities', headers=phone.H, json={
        'sport': sport, 'start': '2026-10-01T18:00:00+01:00', 'duration_s': 1800, 'distance_m': distance, 'client_id': f'w-{sport}', 'source': 'ios'})
    assert r.status_code == 201, r.get_json()
    assert phone.get(f"/api/v1/activities/{r.get_json()['id']}", headers=phone.H).get_json()['sport'] == sport


def test_a_ride_or_a_run_still_needs_its_distance(phone):  # noqa: F811
    r = phone.post('/api/v1/activities', headers=phone.H, json={'sport': 'Run', 'date': '2026-10-01', 'duration_s': 1800})
    assert r.status_code >= 400 and 'distance is required' in r.get_json()['error']
