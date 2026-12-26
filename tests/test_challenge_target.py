"""A challenge with a target: the first to reach it wins (services/challenges.order), on both sides of a friendship, whatever the totals are since;
on the pages, in the API, in Home Assistant and in the news of who overtook whom (services/goal_news)."""
import html
from datetime import date, timedelta

import database
from services import challenges, goal_news, goals, mqtt, notify
from tests.test_challenges import edit, start
from tests.test_goal_news import _phone
from tests.test_goals import client, on, pair, ride, sync      # noqa: F401  (fixtures)

TODAY = date(2026, 10, 20)


def _race(tom, alex, **form):
    """First to 1,000 m of climbing (3,280.84 ft), in October, which Tom started and Alex joined."""
    assert start(tom, target='3280.84', **form) is None
    sync(alex)
    on(alex, lambda d: challenges.set_joined(d, 1, True))
    sync(tom)


def _board(app, today=TODAY):
    c = on(app, lambda d: challenges.challenges(d, 1, today=today))[0]
    return c, [(s['name'], s['place'], s['reached'], round(s['value'])) for s in c['standings']]


def test_the_first_to_reach_it_wins_with_the_lower_total_on_both_sides(pair):
    tom, alex = pair
    on(tom, lambda d: ride(d, 't1', '2026-10-05', climb=1001))
    on(alex, lambda d: ride(d, 'a1', '2026-10-04', climb=900))
    on(alex, lambda d: ride(d, 'a2', '2026-10-08', climb=5000))
    _race(tom, alex)
    for app, line in ((tom, 'You reached the target first, on 5 Oct 2026'), (alex, 'Tom reached the target first, on 5 Oct 2026')):
        c, rows = _board(app)
        assert rows == [('Tom', 1, '2026-10-05', 1001), ('Alex', 2, '2026-10-08', 5900)]
        assert (c['leader'], c['lead_line'], c['won_line'], c['status']) == ('Tom', line, 'won by Tom', 'on')      # goes on to its last day
        assert _board(app, date(2026, 11, 2))[0]['status'] == 'finished' and _board(app, date(2026, 11, 2))[1] == rows
    leader = mqtt._challenge_sensors(_board(alex)[0], 'https://hw.example')[2]
    assert leader['state'] == 'Tom' and leader['attrs']['gap'] == 0            # never a negative one


def test_the_same_day_shares_the_place(pair):
    tom, alex = pair
    on(tom, lambda d: ride(d, 't1', '2026-10-05', climb=1100))
    on(alex, lambda d: ride(d, 'a1', '2026-10-05', climb=2000))
    _race(tom, alex)
    for app, friend in ((tom, 'Alex'), (alex, 'Tom')):
        c, rows = _board(app)
        assert [r[1:3] for r in rows] == [(1, '2026-10-05')] * 2 and all(s['tied'] for s in c['standings'])
        assert c['leader'] is None and c['tied_with'] == [friend]
        assert c['lead_line'] == f'You and {friend} reached the target first, on 5 Oct 2026'
        assert c['won_line'] == f'a tie between you and {friend}'


def test_those_who_have_not_reached_it_follow_by_total(pair):
    tom, alex = pair
    on(tom, lambda d: ride(d, 't1', '2026-10-05', climb=400))
    on(alex, lambda d: ride(d, 'a1', '2026-10-06', climb=700))
    _race(tom, alex)
    c, rows = _board(tom)
    assert rows == [('Alex', 1, None, 700), ('Tom', 2, None, 400)] and c['lead_line'].startswith('Alex leads · ')


def test_the_day_is_the_one_whose_activity_got_there(pair):
    tom, _ = pair

    def go(d):
        for aid, day, km, sport in (('c', '2026-10-09', 0.3, 'Run'), ('a', '2026-10-01', 0.1, 'Run'), ('b', '2026-10-03', 0.2, 'Run'),
                                    ('x', '2026-10-02', 90, 'Ride'), ('y', '2026-09-30', 90, 'Run')):          # another sport, and before it
            ride(d, aid, day, dist=km, sport=sport)
        span = (date(2026, 10, 1), date(2026, 10, 31))
        def day(target):
            return goals.total_and_day(d, 1, 'distance', 'foot', *span, target)[1]
        assert day(0.6) == '2026-10-09' and day(0.3) == '2026-10-03'           # 0.1 + 0.2 + 0.3 isn't quite 0.6 in every order
        assert day(0.7) is None
        assert goals.total_and_day(d, 1, 'count', 'foot', *span, 2) == (3, '2026-10-03')
    on(tom, go)


def test_nobody_overtakes_the_first_to_reach_it(pair, monkeypatch):
    tom, alex = pair
    sent = []
    monkeypatch.setattr(notify, 'send_notification', lambda title, body, url=None: sent.append((title, body)))
    on(tom, lambda d: ride(d, 't1', '2026-10-05', climb=1100))
    on(alex, lambda d: ride(d, 'a1', '2026-10-06', climb=300))
    _race(tom, alex, startDate='2026-10-01', endDate='2027-12-31', name='Hills')
    on(alex, lambda d: ride(d, 'a2', '2026-10-08', climb=5000))
    sync(tom)
    assert sent == []
    on(alex, lambda d: ride(d, 'a0', '2026-10-02', climb=1000))                # an older one, uploaded late: it was Alex after all
    sync(tom)
    assert [t for t, _ in sent] == ['Hills: Alex reached the target before you']
    assert '(target reached on 2 Oct 2026), you ' in sent[0][1] and '(target reached on 5 Oct 2026). ' in sent[0][1]
    sync(tom)
    assert len(sent) == 1


def test_overtaking_short_of_the_target_is_still_news(pair):
    tom, alex = pair
    on(tom, lambda d: ride(d, 't1', '2026-10-05', climb=300))
    on(alex, lambda d: ride(d, 'a1', '2026-10-06', climb=200))
    _race(tom, alex)

    def check():
        return on(tom, lambda d: goal_news.check_overtakes(d, send=False, today=TODAY))
    check()
    rider = on(tom, lambda d: d.execute('SELECT riderId FROM Friend').fetchone()[0])
    on(tom, lambda d: ride(d, 'a2', '2026-10-07', climb=200, rider=rider))
    assert check() == ['October climbing: Alex overtook you']


def test_the_places_put_right_or_a_new_target_are_no_news(pair):
    """The note of an older Headwind, by total alone, and a target changed since the last look: noted again, and nothing is sent."""
    tom, alex = pair
    on(tom, lambda d: ride(d, 't1', '2026-10-08', climb=1500))
    on(alex, lambda d: ride(d, 'a1', '2026-10-06', climb=1100))
    _race(tom, alex)
    rider = on(tom, lambda d: d.execute('SELECT riderId FROM Friend').fetchone()[0])

    def check():
        return on(tom, lambda d: goal_news.check_overtakes(d, send=False, today=TODAY))
    on(tom, lambda d: goal_news.note(d, 'ahead', 1, [rider]))                  # ahead by total, but Alex got there first
    assert check() == [] and _board(tom)[0]['leader'] == 'Alex'
    assert edit(tom, target='') is None                                        # the most wins: Tom leads
    assert check() == [] and _board(tom)[0]['leader'] == 'Tom'
    assert edit(tom, target='3280.84') is None
    assert check() == [] and _board(tom)[0]['leader'] == 'Alex'


def test_the_pages_and_the_phone_say_who_was_first(client):      # noqa: F811
    today = date.today()
    first, second = today - timedelta(days=3), today - timedelta(days=1)
    with client.application.app_context():
        d = database.get_db()
        d.execute("INSERT INTO Rider (id, name, isDefault) VALUES (2, 'Alex', 0)")
        d.execute("INSERT INTO Friend (id, name, url, token, riderId, lastSynced) VALUES (1, 'Alex', 'https://alex.example', 't', 2, '2026-01-01')")
        d.execute("INSERT INTO Challenge (uid, riderId, name, metric, sport, startDate, endDate, target, mine, joined) "
                  "VALUES ('abcdef0123', 1, 'Hills', 'climb', 'ride', ?, ?, 1000, 1, 1)",
                  [(today - timedelta(days=5)).isoformat(), (today + timedelta(days=5)).isoformat()])
        d.execute('INSERT INTO ChallengeMember (challengeId, friendId) VALUES (1, 1)')
        ride(d, 'mine', second.isoformat(), climb=4000)
        ride(d, 'theirs', first.isoformat(), climb=1000, rider=2)
    from services.dates import day_month_year
    line = f'Alex reached the target first, on {day_month_year(first)}'
    page, dash = (html.unescape(client.get(u).get_data(as_text=True)) for u in ('/challenges', '/dashboard'))
    assert f'Reached it on {day_month_year(first)}' in page and f'Reached it on {day_month_year(second)}' in page
    assert 'You are 2 of 2 with' in dash and line in dash
    get = _phone(client)
    c = get('/api/v1/goals').get_json()['challenges'][0]
    assert (c['place'], c['leader'], c['lead_line']) == (2, 'Alex', line)
    assert [(s['name'], s['place'], s['done'], s['done_on']) for s in c['standings']] == [
        ('Alex', 1, True, first.isoformat()), ('Tom', 2, True, second.isoformat())]
