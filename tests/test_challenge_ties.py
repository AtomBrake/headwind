"""Ties in challenges (services/ranking.py): athletes who are level share the place and nobody is the leader, on both sides of a friendship, on the
pages, in the API and in Home Assistant; and a segment race says what decided it when the points are equal."""
import html
from datetime import date, timedelta

import database
from services import challenges, mqtt, ranking
from tests.test_challenges import start
from tests.test_goal_news import _phone
from tests.test_goals import client, on, pair, ride, sync      # noqa: F401  (fixtures)
from tests.test_segment_race import add_segment

TODAY = date(2026, 10, 20)


def test_an_equal_total_is_a_tie_on_both_sides(pair):
    tom, alex = pair
    on(tom, lambda d: ride(d, 't1', '2026-10-05', climb=300))
    on(alex, lambda d: ride(d, 'm1', '2026-10-06', climb=300.0000001))      # a sum's last decimals are no lead
    start(tom)
    sync(alex)
    on(alex, lambda d: challenges.set_joined(d, 1, True))
    sync(tom)
    for app, friend in ((tom, 'Alex'), (alex, 'Tom')):
        c = on(app, lambda d: challenges.challenges(d, 1, today=TODAY))[0]
        assert [(s['place'], s['tied']) for s in c['standings']] == [(1, True), (1, True)]
        assert c['leader'] is None and sorted(c['leaders']) == ['Alex', 'Tom'] and c['tied_with'] == [friend]
        assert c['lead_line'].startswith(f'You are tied with {friend} for first place · ')
        place, _, leader = mqtt._challenge_sensors(c, 'https://hw.example')
        assert place['state'] == 1 and sorted(leader['state'].split(', ')) == ['Alex', 'Tom']
        assert leader['attrs']['tied'] and leader['attrs']['me'] and leader['attrs']['gap'] == 0


def test_nobody_is_tied_on_nothing(pair):
    tom, alex = pair
    start(tom)
    sync(alex)
    on(alex, lambda d: challenges.set_joined(d, 1, True))
    sync(tom)
    c = on(tom, lambda d: challenges.challenges(d, 1, today=TODAY))[0]
    assert len(c['standings']) == 2 and not any(s['tied'] for s in c['standings'])
    assert c['leader'] is c['lead_line'] is c['won_line'] is None and c['leaders'] == []


def test_the_words_for_who_leads():
    def lead(*rows, by=None):
        out = [{'name': n, 'value': v, 'fmt': f'{v} pts', 'me': n == 'Tom'} for n, v in rows]
        got = ranking.lead(ranking.mark_ties(ranking.give_places(out, lambda r: -r['value'])), by)
        return got['lead_line'], got['won_line'], got['tied_with']
    assert lead(('Tom', 9), ('Alex', 5)) == ('You lead', 'won by Tom', [])
    assert lead(('Tom', 5), ('Alex', 9), by='total time') == ('Alex leads on total time · 9 pts', 'won by Alex on total time', [])
    assert lead(('Alex', 9), ('Sam', 9), ('Tom', 5)) == ('Alex and Sam are tied for first place · 9 pts', 'a tie between Alex and Sam', [])
    assert lead(('Alex', 9), ('Sam', 9), ('Tom', 9)) == (
        'You are tied with Alex and Sam for first place · 9 pts', 'a tie between you, Alex and Sam', ['Alex', 'Sam'])
    assert lead(('Alex', 9), ('Sam', 5), ('Tom', 5)) == ('Alex leads · 9 pts', 'won by Alex', ['Sam'])


def _race(client, toms_second):
    """A race under way of two segments, each won by one of Tom and Alex: 18 points and one win each, Alex in 200 s in all, Tom in 100 s and
    `toms_second`. Its id."""
    today = date.today()
    day = (today - timedelta(days=1)).isoformat()
    with client.application.app_context():
        d = database.get_db()
        d.execute("INSERT INTO Rider (id, name, isDefault) VALUES (2, 'Alex', 0)")
        d.execute("INSERT INTO Friend (id, name, url, token, riderId, lastSynced) VALUES (1, 'Alex', 'https://alex.example', 't', 2, '2026-01-01')")
        cid = d.execute("INSERT INTO Challenge (uid, riderId, name, metric, sport, segClass, startDate, endDate, mine, joined) "
                        "VALUES ('abcdef0123', 1, 'Hills', 'segments', 'ride', 'bike', ?, ?, 1, 1)",
                        [(today - timedelta(days=5)).isoformat(), (today + timedelta(days=5)).isoformat()]).lastrowid
        d.execute('INSERT INTO ChallengeMember (challengeId, friendId) VALUES (?, 1)', [cid])
        n = 0
        for pos, times in enumerate(((100, 110), (toms_second, 90)), 1):
            sid = add_segment(d, f'S{pos}', x=pos * 3000)
            d.execute('INSERT INTO ChallengeSegment (challengeId, position, segmentId, name, startLat, startLng, endLat, endLng, family) '
                      "VALUES (?, ?, ?, ?, 0, 0, 0, 0, 'ride')", [cid, pos, sid, f'S{pos}'])
            for rider, secs in enumerate(times, 1):
                n += 1
                d.execute("INSERT INTO Activity (id, name, sportType, startDate, startDateLocal, riderId, rawData) VALUES (?, 'r', 'Ride', ?, ?, ?, '{}')",
                          [f'e{n}', f'{day}T08:00:00', f'{day}T08:00:00', rider])
                d.execute('INSERT INTO SegmentEffort (segmentId, activityId, activityDate, elapsedSecs, startSecs) VALUES (?,?,?,?,0)',
                          [sid, f'e{n}', day, secs])
        d.commit()
    return cid


def _pages(client, cid):
    return [html.unescape(client.get(u).get_data(as_text=True)) for u in ('/challenges', f'/challenges/{cid}', '/dashboard')]


def test_a_race_decided_on_total_time_says_so(client):
    cid = _race(client, 95)
    card, page, dash = _pages(client, cid)
    why = 'Equal on points: you are ahead of Alex on total time, 3:15 against 3:20.'
    assert why in card and why in page and '>Tied<' not in card + page
    assert 'You are 1 of 2 with 18 pts · 1 won. You lead on total time.' in dash
    c = _phone(client)('/api/v1/today').get_json()['challenges'][0]
    assert (c['place'], c['leader'], c['leader_is_me'], c['lead_line']) == (1, 'Tom', True, 'You lead on total time')


def test_a_race_level_on_everything_is_a_tie(client):
    cid = _race(client, 100)
    card, page, dash = _pages(client, cid)
    assert card.count('>Tied<') == page.count('>Tied<') == 2 and 'Equal on points:' not in card + page
    assert 'You are 1 of 2 with 18 pts · 1 won, tied with Alex.' in dash
    get = _phone(client)
    c = get('/api/v1/today').get_json()['challenges'][0]
    assert (c['place'], c['leader'], c['leader_is_me'], sorted(c['leaders'])) == (1, None, False, ['Alex', 'Tom'])
    assert c['lead_line'] == 'You are tied with Alex for first place · 18 pts · 1 won'
    assert [r['place'] for r in get('/api/v1/goals').get_json()['challenges'][0]['standings']] == [1, 1]
    with client.application.app_context():
        d = database.get_db()
        d.execute('UPDATE Challenge SET endDate=?', [(date.today() - timedelta(days=1)).isoformat()])
        d.commit()
    done = html.unescape(client.get('/challenges').get_data(as_text=True))
    assert 'a tie between you and Alex' in done and 'won by' not in done
