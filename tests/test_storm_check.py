"""The named-storm list keeps itself current (services/storms.py): the Met Office's page read, new storms added and their rides claimed, a corrected
storm's rides put right, and a page that can't be fetched or read leaving the list as it was. Saved copies of the pages, throwaway DB, no network."""
import json
import os
from datetime import date, datetime, timedelta, timezone

import pytest
from flask import Flask

import database
from services import storms, weather
from services import streams as _streams

PAGES = os.path.join(os.path.dirname(__file__), 'fixtures', 'metoffice')


def page(name):
    with open(os.path.join(PAGES, name), encoding='utf-8') as f:
        return f.read()


CENTRE = page('uk-storm-centre.html')           # 2026-27, as on 2026-12-04: Austen (23 Oct) and Boelo (24-25 Oct) so far
SEASON_2025_26 = page('uk-storm-season-202526.html')


def fetcher(pages, calls=None):
    """A stand-in for the request: the page for each address, or CheckFailed as an unreachable site gives."""
    def fetch(url):
        if calls is not None:
            calls.append(url)
        if url not in pages:
            raise storms.CheckFailed(f'the Met Office returned the status 404 for {url}')
        return pages[url]
    return fetch


SEASON_URL = 'https://weather.metoffice.gov.uk/warnings-and-advice/uk-storm-centre/uk-storm-season-202526'


@pytest.fixture
def db(tmp_path, monkeypatch):
    app = Flask(__name__)
    app.config['DATABASE'] = str(tmp_path / 't.db')
    monkeypatch.setattr(weather, 'fetch_weather', lambda *a, **kw: None)      # never the weather service
    with app.app_context():
        database.migrate_db()
        d = database.get_db()
        d.execute("INSERT OR IGNORE INTO Settings (id) VALUES (1)")
        d.execute("INSERT INTO Rider(name,isDefault) VALUES ('Rob',1)")
        d.execute("INSERT INTO Rider(name,isDefault) VALUES ('Sam',0)")
        d.execute("DELETE FROM NamedStorm WHERE name IN ('Austen', 'Boelo')")   # as an install from before they were named
        d.commit()
        yield d


def ride(db, rid, day, gust, rider=1, summary='Light rain, 9°C, wind 30kph', code=61, source=None):
    db.execute("INSERT INTO Activity (id,name,type,sportType,startDate,startDateLocal,distance,movingTime,elapsedTime,averageSpeed,startLat,startLng,rawData,riderId,"
               "weatherSummary,weatherCode,weatherGustKph,weatherSource,createdAt,updatedAt) VALUES (?,?,'Ride','Ride',?,?,10000,1800,1800,5.0,51.5,-0.12,'{}',?,?,?,?,?,"
               "datetime('now'),datetime('now'))", [rid, rid, f'{day}T10:00:00', f'{day}T10:00:00', rider, summary, code, gust, source])
    _streams.save(db, rid, json.dumps({'latlng': {'data': [[51.5, -0.12], [51.51, -0.13]]}}))
    db.commit()


def condition(db, rid):
    r = db.execute('SELECT weatherCode, weatherSummary, weatherSource FROM Activity WHERE id=?', [rid]).fetchone()
    return weather.bucket(r['weatherCode']), r['weatherSummary'], r['weatherSource']


def test_the_storm_centre_page_is_read():
    found, problems, links = storms.read(CENTRE)
    assert found == [('Austen', '2026-10-23', '2026-10-23'), ('Boelo', '2026-10-24', '2026-10-25')] and problems == []
    assert storms._archive(links, '2025-26') == SEASON_URL                      # no hyphen in this one's address
    assert storms._archive(links, '2024-25').endswith('/uk-storm-season-2024-25') and storms._archive(links, '2030-31') is None


def test_a_past_seasons_page_gives_the_starting_list():
    found, problems, _ = storms.read(SEASON_2025_26)
    assert problems == [] and found == [s for s in storms.NAMED_STORMS if storms.season(s[1]) == '2025-26']


@pytest.mark.parametrize('text, days', [
    ('23 October 2026', ('2026-10-23', '2026-10-23')),
    ('24-25 October 2026', ('2026-10-24', '2026-10-25')),
    ('12- 13 November 2015', ('2015-11-12', '2015-11-13')),
    ('28 February - 01 March 2020', ('2020-02-28', '2020-03-01')),
    ('30 December – 2 January 2027', ('2026-12-30', '2027-01-02')),
    ('8 and 9 December 2025', ('2025-12-08', '2025-12-09')),
    ('5 Aug 2023 (Ireland)', ('2023-08-05', '2023-08-05')),
    ('', None), ('October 2026', None), ('31 Smarch 2026', None), ('1 - 30 October 2026', None), ('25-24 October 2026', None),
])
def test_dates_of_impact(text, days):
    assert storms.parse_days(text) == days


def test_names_lose_what_isnt_the_name():
    assert [storms._name(n) for n in ('Ex-Hurricane Ophelia', 'Fionn (F-yunn)', 'Storm Éowyn', 'Ciarán')] == ['Ophelia', 'Fionn', 'Éowyn', 'Ciarán']


def test_seasons_run_september_to_august():
    assert [storms.season(d) for d in ('2026-08-31', '2026-09-01', '2027-01-09')] == ['2025-26', '2026-27', '2026-27']


def test_a_new_storm_is_added_and_its_rides_claimed(db):
    ride(db, 'gusty', '2026-10-24', 62)                         # Boelo, gusty where it was ridden: Storm
    ride(db, 'sams', '2026-10-23', 55, rider=2)                 # Austen, another athlete's: left alone
    ride(db, 'breezy', '2026-10-25', 45)                        # Boelo, only breezy: listed on Analytics to confirm, not claimed
    ride(db, 'mine', '2026-10-24', 70, summary='Fog, 5°C', code=45, source='manual')     # a condition the athlete picked stays
    ride(db, 'before', '2026-10-22', 80)
    assert storms.storm_on('2026-10-24', db) == []
    calls = []
    res = storms.run_check(db, 1, fetch=fetcher({storms.SOURCE: CENTRE}, calls), today=date(2026, 12, 4))
    assert calls == [storms.SOURCE]                             # one request: the storm centre's page
    assert res['added'] == [('Austen', '2026-10-23', '2026-10-23'), ('Boelo', '2026-10-24', '2026-10-25')] and res['claimed'] == 1
    assert storms.storm_on('2026-10-24', db) == ['Boelo'] and storms.storm_on('2026-10-23') == ['Austen']     # the cache has moved on
    assert condition(db, 'gusty') == ('Storm', 'Storm Boelo, 9°C, wind 30kph', 'storm')
    assert condition(db, 'sams')[0] == 'Rain' and condition(db, 'breezy')[0] == 'Rain'     # another athlete's: the owner's rides only and condition(db, 'before')[0] == 'Rain'
    assert condition(db, 'mine') == ('Fog', 'Fog, 5°C', 'manual')
    assert {r['id']: r['confirmed'] for r in storms.storm_rides(db, 1)} == {'gusty': False, 'breezy': False, 'mine': True}
    added = db.execute("SELECT addedAt, changedAt FROM NamedStorm WHERE name='Boelo'").fetchone()
    assert added['addedAt'] and added['addedAt'] == added['changedAt']
    assert db.execute("SELECT addedAt FROM NamedStorm WHERE name='Dave'").fetchone()[0] is None
    st = storms.state(db)
    assert st['error'] is None and st['result'] == ('Added Storm Austen (23 Oct 2026) and Storm Boelo (24–25 Oct 2026); 1 activity on their days '
                                                    'now counted as Storm.')
    t = db.execute("SELECT status, label, result FROM TaskLog WHERE task='storm_check'").fetchone()
    assert t['status'] == 'done' and t['result'] == st['result']


def test_a_check_that_finds_nothing_new_changes_nothing(db):
    fetch = fetcher({storms.SOURCE: CENTRE})
    storms.run_check(db, 1, fetch=fetch, today=date(2026, 12, 4))
    before = [tuple(r) for r in db.execute('SELECT * FROM NamedStorm ORDER BY id')]
    res = storms.run_check(db, 1, fetch=fetch, today=date(2026, 12, 11))
    assert res == {'added': [], 'corrected': [], 'claimed': 0, 'released': 0, 'problems': []}
    assert [tuple(r) for r in db.execute('SELECT * FROM NamedStorm ORDER BY id')] == before
    assert storms.state(db)['result'] == f'No new storms: {len(before)} known, the latest Storm Boelo (24–25 Oct 2026).'


@pytest.mark.parametrize('pages, says', [
    ({}, 'The Met Office returned the status 404'),
    ({storms.SOURCE: '<html><body><h1>We are updating this page</h1></body></html>'}, "The page of the Met Office has no table of storm names"),
    ({storms.SOURCE: '<table><tr><th>Region</th><th>Warning</th></tr><tr><td>SW</td><td>Amber</td></tr></table>'}, 'no table of storm names'),
])
def test_a_page_that_cant_be_fetched_or_read_keeps_the_list(db, pages, says):
    ride(db, 'gusty', '2020-02-08', 62)                         # Ciara
    storms.claim_all(db, 1)
    before = [tuple(r) for r in db.execute('SELECT * FROM NamedStorm ORDER BY id')]
    assert storms.run_check(db, 1, fetch=fetcher(pages), today=date(2026, 12, 4)) is None
    assert [tuple(r) for r in db.execute('SELECT * FROM NamedStorm ORDER BY id')] == before and len(before) > 80
    assert condition(db, 'gusty')[0] == 'Storm'
    st = storms.state(db)
    assert st['result'] is None and says in st['error'] and st['error'].endswith('The list of storms did not change.')
    assert db.execute("SELECT status FROM TaskLog WHERE task='storm_check'").fetchone()[0] == 'failed'
    assert not storms.due(db) and storms.due(db, datetime.now(timezone.utc) + timedelta(days=1, minutes=1))    # tried again the next day


def test_a_row_that_cant_be_read_doesnt_stop_the_rest(db):
    odd = CENTRE.replace('<p>23 October 2026</p>', '<p>Late October</p>')
    res = storms.run_check(db, 1, fetch=fetcher({storms.SOURCE: odd}), today=date(2026, 12, 4))
    assert [s[0] for s in res['added']] == ['Boelo'] and res['problems'] == ['the days of Austen ("Late October")']
    st = storms.state(db)
    assert st['error'] == 'Added Storm Boelo (24–25 Oct 2026). Headwind could not read the days of Austen ("Late October").'
    assert not storms.due(db, datetime.now(timezone.utc) + timedelta(days=2))        # asking again tomorrow would read the same row: a week


def test_a_corrected_storm_moves_its_rides(db):
    storms.run_check(db, 1, fetch=fetcher({storms.SOURCE: CENTRE}), today=date(2026, 12, 4))
    ride(db, 'sat', '2026-10-24', 62)
    ride(db, 'mon', '2026-10-26', 64)
    storms.claim_all(db, 1)
    assert condition(db, 'sat')[0] == 'Storm' and condition(db, 'mon')[0] == 'Rain'
    moved = CENTRE.replace('<p>24-25 October 2026</p>', '<p>25-26 October 2026</p>')
    res = storms.run_check(db, 1, fetch=fetcher({storms.SOURCE: moved}), today=date(2026, 12, 11))
    assert res['corrected'] == [('Boelo', ('2026-10-24', '2026-10-25'), ('2026-10-25', '2026-10-26'))]
    assert res['released'] == 1 and res['claimed'] == 1
    assert condition(db, 'sat')[2] is None and condition(db, 'mon')[:2] == ('Storm', 'Storm Boelo, 9°C, wind 30kph')     # sat back to the lookup
    assert storms.storm_on('2026-10-24', db) == [] and storms.storm_on('2026-10-26', db) == ['Boelo']
    assert db.execute("SELECT COUNT(*) FROM NamedStorm WHERE name='Boelo'").fetchone()[0] == 1


def test_in_september_the_season_just_ended_is_read_once_more(db):
    calls = []
    res = storms.run_check(db, 1, fetch=fetcher({storms.SOURCE: CENTRE, SEASON_URL: SEASON_2025_26}, calls), today=date(2026, 9, 8))
    assert calls == [storms.SOURCE, SEASON_URL]
    assert res['corrected'] == [] and [s[0] for s in res['added']] == ['Austen', 'Boelo']       # the starting list agrees with the archive
    res = storms.run_check(db, 1, fetch=fetcher({storms.SOURCE: CENTRE}), today=date(2026, 9, 15))  # the season's page gone: the rest still counts
    assert res['problems'] == ["the 2025-26 season's own page (the Met Office returned the status 404 for " + SEASON_URL + ')']


def test_a_new_install_has_the_starting_list_and_an_update_adds_to_it(db):
    assert db.execute('SELECT COUNT(*) FROM NamedStorm').fetchone()[0] == len(storms.NAMED_STORMS) - 2
    db.execute("UPDATE NamedStorm SET firstDay='2026-04-03' WHERE name='Dave'")      # corrected by a check: kept, not added again
    storms.ensure_schema(db)
    db.commit()
    assert db.execute('SELECT COUNT(*) FROM NamedStorm').fetchone()[0] == len(storms.NAMED_STORMS)
    assert [tuple(r) for r in db.execute("SELECT firstDay FROM NamedStorm WHERE name='Dave'")] == [('2026-04-03',)]
    assert db.execute("SELECT COUNT(*) FROM NamedStorm WHERE name='Barbara'").fetchone()[0] == 2            # 2016 and 2020: two storms


def test_the_check_is_weekly(db):
    assert storms.due(db)
    storms.run_check(db, 1, fetch=fetcher({storms.SOURCE: CENTRE}), today=date(2026, 12, 4))
    now = datetime.now(timezone.utc)
    assert not storms.due(db, now + timedelta(days=6)) and storms.due(db, now + timedelta(days=7, minutes=1))
