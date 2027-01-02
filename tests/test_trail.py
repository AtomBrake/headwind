"""Trail challenges (services/trail.py): the stretches of a long route that activities follow, over months, on your own or with friends.
A 5 km trail shaped like an L (3 km east, then 2 km north) in the Lake District, and walks made point by point along it, beside it and across
it. Throwaway DBs: the pair of linked instances from tests/test_goals."""
import json
import math
from datetime import date

from werkzeug.datastructures import MultiDict

from services import challenges, jobs, planned_routes, streams, trail
from tests.test_goals import client, on, pair, sync      # noqa: F401  (fixtures)

LAT0, LNG0 = 54.5, -3.0
KLAT = 111_195.0                                   # metres in a degree of latitude, as near as matters here
KLNG = KLAT * math.cos(math.radians(LAT0))
LEG = 3000                                         # the first leg, east; the second, 2 km north


def at(s, off=0.0):
    """[lat, lng] s metres along the trail, `off` metres to its left (north of the first leg, west of the second)."""
    if s <= LEG:
        return [LAT0 + off / KLAT, LNG0 + s / KLNG]
    return [LAT0 + (s - LEG) / KLAT, LNG0 + LEG / KLNG - off / KLNG]


def along(a, b, off=0.0, step=4.0):
    """Points every `step` metres from a to b along the trail (either way), `off` to its left."""
    n = max(1, int(abs(b - a) / step))
    return [at(a + (b - a) * i / n, off) for i in range(n + 1)]


def walk(d, aid, day, pts, sport='Walk', rider=1):
    d.execute("INSERT INTO Activity (id, name, sportType, startDateLocal, distance, movingTime, riderId, rawData) VALUES (?,?,?,?,?,?,?,'{}')",
              [aid, aid, sport, f'{day}T09:00:00', _length(pts), len(pts), rider])
    streams.save(d, aid, {'latlng': {'data': pts}, 'time': {'data': list(range(len(pts)))}})
    d.commit()


def _length(pts):
    return sum(math.hypot((b[0] - a[0]) * KLAT, (b[1] - a[1]) * KLNG) for a, b in zip(pts, pts[1:]))


def route(d, rider=1):
    track = [at(s) + [100 + s / 100] for s in range(0, 5001, 50)]
    rid, _ = planned_routes.save(d, rider, 'Lakes Way', track=track, source='gpx')
    return rid


def start(app, tokens=None, **form):
    """A trail challenge on app's Lakes Way, no dates, every sport, sent to these token ids (default: every one that can be invited)."""
    def go(d):
        fields = {'metric': 'trail', 'route': str(route(d)), 'startDate': '', 'endDate': '', 'name': '', 'every': '1', **form}
        ids = [t['id'] for t in challenges.invitable(d)] if tokens is None else tokens
        pairs = [(k, v) for k, v in fields.items() if not isinstance(v, list)] + [(k, x) for k, v in fields.items() if isinstance(v, list) for x in v]
        return challenges.start_challenge(d, 1, MultiDict(pairs + [('tokens', str(i)) for i in ids]))
    err = on(app, go)
    jobs.run_queued(app)
    return err


def settle(app):
    on(app, lambda d: trail.settle(d))
    jobs.run_queued(app)


def mine(app, today=date(2026, 11, 20)):
    """The trail challenge's progress on app: {name: (km covered, finished)}."""
    c = on(app, lambda d: challenges.challenges(d, 1, today=today))[0]
    return {o['name']: (round(o['covered_m'] / 1000, 1), o['finished']) for o in c['trail']['riders']}


def km(app, who='Tom'):
    return mine(app)[who][0]


def cid(app):
    return on(app, lambda d: d.execute("SELECT id FROM Challenge WHERE metric='trail'").fetchone()[0])


# ── Coverage ────────────────────────────────────────────────────

def test_a_linear_walk_covers_the_pieces_it_follows(pair):
    tom, _ = pair
    assert start(tom) is None
    on(tom, lambda d: walk(d, 'w1', '2026-03-11', along(1000, 2500, off=8)))      # 8 m to one side: the far side of the path
    settle(tom)
    assert km(tom) == 1.5
    pieces = on(tom, lambda d: [r[0] for r in d.execute('SELECT pieceIndex FROM TrailCoverage ORDER BY 1')])
    assert pieces == list(range(10, 25))


def test_round_a_corner_too(pair):
    tom, _ = pair
    start(tom)
    on(tom, lambda d: walk(d, 'w1', '2026-03-11', along(2500, 3500, off=-6)))
    settle(tom)
    assert km(tom) == 1.0


def test_a_circular_walk_covers_only_the_half_on_the_trail(pair):
    tom, _ = pair
    start(tom)
    out = along(0, 2000)
    back = [[p[0] + 400 / KLAT, p[1]] for p in reversed(out)]                   # 400 m north of it, home the other way
    link = [[out[-1][0] + i * 10 / KLAT, out[-1][1]] for i in range(41)]
    on(tom, lambda d: walk(d, 'loop', '2026-03-12', out + link + back + [out[0]]))
    settle(tom)
    assert km(tom) == 2.0


def test_the_same_stretch_twice_counts_once_and_backwards_counts(pair):
    tom, _ = pair
    start(tom)
    on(tom, lambda d: walk(d, 'a', '2026-03-11', along(0, 1000)))
    on(tom, lambda d: walk(d, 'b', '2026-03-18', along(1000, 0, off=5)))            # the same, the other way
    on(tom, lambda d: walk(d, 'c', '2026-03-25', along(2000, 1000, off=-5)))        # a new stretch, walked backwards
    settle(tom)
    assert km(tom) == 2.0
    acts = on(tom, lambda d: challenges.challenges(d, 1)[0]['trail']['riders'][0]['activities'])
    assert [(a['id'], round(a['added_m'])) for a in acts] == [('a', 1000), ('c', 1000)]     # b added nothing new


def test_a_walk_crossing_the_trail_at_right_angles_covers_nothing(pair):
    tom, _ = pair
    start(tom)
    across = [at(1500, off) for off in range(-500, 501, 2)]
    on(tom, lambda d: walk(d, 'x', '2026-03-11', across))
    settle(tom)
    assert km(tom) == 0.0


def test_a_stray_gps_point_ticks_nothing(pair):
    tom, _ = pair
    start(tom)
    beside = along(0, 1000, off=200)                                    # a parallel road 200 m away ...
    beside[120] = at(480)                                               # ... with one point that jumped onto the trail
    on(tom, lambda d: walk(d, 'road', '2026-03-11', beside))
    settle(tom)
    assert km(tom) == 0.0


def test_a_sparse_recording_still_covers(pair):
    tom, _ = pair
    start(tom)
    on(tom, lambda d: walk(d, 'smart', '2026-03-11', along(0, 1000, step=40)))       # a point every 40 m ("smart" recording)
    settle(tom)
    assert km(tom) == 1.0


def test_a_spur_out_and_back_is_covered_both_ways():
    """A trail that goes 1 km out along a lane to a viewpoint and back the same way (5 m beside, as two recordings of one lane are), then on
    north: walking it as it goes covers all of it, though every point of the way back is as near the way out."""
    lane = [[LAT0, LNG0 + s / KLNG] for s in range(0, 1001, 20)]
    back = [[LAT0 + 5 / KLAT, LNG0 + s / KLNG] for s in range(1000, -1, -20)]
    north = [[LAT0 + s / KLAT, LNG0] for s in range(20, 1001, 20)]
    g = trail.Geometry(trail.clean_line(lane + back + north))
    walked = [[p[0] + 2 / KLAT, p[1]] for p in lane + back + north]                   # a few metres off, as GPS is
    pts = [[a[0] + (b[0] - a[0]) * f / 5, a[1] + (b[1] - a[1]) * f / 5] for a, b in zip(walked, walked[1:]) for f in range(5)]
    assert trail.covered(g, pts) == set(range(g.n))
    out_only = [p for p in pts if p[0] < LAT0 + 3 / KLAT][:200]                         # out along the lane, not back yet
    assert len(trail.covered(g, out_only)) >= 2 * 7                                    # its pieces and their twins on the way back


def _lakes():
    """The Lakes Way's Geometry, as start() makes it, without the pair of instances."""
    return trail.Geometry(trail.make_line([at(s) + [100] for s in range(0, 5001, 50)]))


def _km(g, pts):
    return round(sum(g.piece_m(k) for k in trail.covered(g, pts)) / 1000, 1)


def test_a_loop_whose_start_and_finish_share_a_road_covers_both_passes_of_it():
    """A loop out along a lane and home along it, the way home recorded 15 m beside the way out (further apart than TWIN_M, as two
    recordings of a road can be): walking the lane once covers both passes of it, not only whichever pass each point was nearest."""
    pts = [[LAT0, LNG0 + s / KLNG] for s in range(0, 1001, 20)]                          # out east along the lane
    pts += [[LAT0 + s / KLAT, LNG0 + 1000 / KLNG] for s in range(20, 301, 20)]          # north
    pts += [[LAT0 + 300 / KLAT, LNG0 + s / KLNG] for s in range(980, -1, -20)]          # west
    pts += [[LAT0 + s / KLAT, LNG0] for s in range(280, 14, -20)] + [[LAT0 + 15 / KLAT, LNG0]]
    pts += [[LAT0 + 15 / KLAT, LNG0 + s / KLNG] for s in range(20, 1001, 20)]           # and home east along the lane, 15 m north
    g = trail.Geometry(trail.clean_line(pts))
    walked = [[LAT0 + (4 + 3 * (i % 2)) / KLAT, LNG0 + i * 5 / KLNG] for i in range(201)]   # the lane once, wobbling between 4 and 7 m north
    done = trail.covered(g, walked)
    assert set(range(10)) <= done                                                   # the way out
    assert {k for k in done if k >= 23} == set(range(g.n - 10, g.n))                # and the way home


def test_a_diversion_counts():
    """Back on the trail after a way beside it (the trail drawn on the other side of a river, a path closed round, a landslip sent inland):
    the stretch between counts, as the walk carried on along the trail either side."""
    g = _lakes()
    pts = along(0, 1000) + along(1000, 1400, off=70)[1:-1] + along(1400, 2000)
    assert _km(g, pts) == 2.0
    gappy = along(0, 1000) + along(1000, 1400, off=70)[1:-1] + along(1400, 1420)    # back on it only for a moment: still counts
    assert _km(g, gappy) == 1.4
    wide = along(0, 1000) + along(1000, 1400, off=200)[1:-1] + along(1400, 2000)    # round a closed path, 200 m away
    assert _km(g, wide) == 2.0
    long_way = along(0, 1000) + along(1000, 1700, off=90)[1:-1] + along(1700, 2600)  # beside it for 700 m
    assert _km(g, long_way) == 2.6
    wander = along(0, 1000) + [at(1000 + 20 * (i % 15), 60 + 4 * (i % 20)) for i in range(60)] + along(1300, 2000)   # round a field
    assert _km(g, wander) == 2.0
    inland = along(0, 1000) + [at(1000, o) for o in range(4, 500, 4)] + along(1000, 2200, off=500) + [at(2200, o) for o in range(496, 0, -4)]
    assert _km(g, inland + along(2200, 2800)) == 2.8                                # 1.2 km of landslip, round by a lane 500 m inland


def test_what_isnt_a_diversion():
    g = _lakes()
    far = along(0, 1000) + along(1000, 1400, off=400)[1:-1] + along(1400, 2000)     # too far from the trail for so short a gap: another way
    assert _km(g, far) == 1.6
    too_long = along(0, 500) + along(500, 3800, off=-90)[1:-1] + along(3800, 5000)  # beside it for longer than DIVERT_M
    assert _km(g, too_long) == 1.7
    corner = along(1500, 2400) + [[LAT0 + y / KLAT, LNG0 + (2400 + y) / KLNG] for y in range(4, 600, 4)] + along(3600, 4200)
    assert _km(g, corner) == 1.5                                                     # a short cut across the corner, 849 m for 1,200
    there_and_back = along(0, 1000) + along(1000, 1300, off=80)[1:] + along(1300, 1000, off=-80) + along(1000, 0)   # a lane beside it
    assert _km(g, there_and_back) == 1.0                                             # out and back again: back where it left


def test_a_trail_worked_out_by_an_older_matcher_is_worked_out_again(pair):
    tom, _ = pair
    start(tom)
    on(tom, lambda d: walk(d, 'w', '2026-03-11', along(0, 1000) + along(1000, 1400, off=70)[1:-1] + along(1400, 2000)))
    settle(tom)
    assert km(tom) == 2.0
    assert on(tom, lambda d: trail.rework(d)) == 0                                   # worked out with this one already
    c = cid(tom)
    on(tom, lambda d: (d.execute('UPDATE ChallengeTrail SET matcher=NULL'),
                       d.execute("DELETE FROM TrailCoverage WHERE pieceIndex BETWEEN 10 AND 13"), d.commit()))   # as the old one left it
    assert km(tom) == 1.6
    assert on(tom, lambda d: trail.rework(d)) == 1
    assert on(tom, lambda d: trail.rework(d)) == 0                                   # queued once
    jobs.run_queued(tom)
    assert km(tom) == 2.0
    assert on(tom, lambda d: d.execute('SELECT matcher FROM ChallengeTrail WHERE challengeId=?', [c]).fetchone()[0]) == trail.MATCHER


def test_activities_already_here_count_when_its_started(pair):
    tom, _ = pair
    on(tom, lambda d: walk(d, 'old', '2019-05-01', along(0, 1000)))     # years ago: no start date, so it counts
    on(tom, lambda d: walk(d, 'far', '2019-05-02', [[51.5, -0.1], [51.51, -0.1]]))   # London: never read
    on(tom, lambda d: trail.settle(d))                                  # no trail challenge yet: the queue just empties
    assert on(tom, lambda d: d.execute('SELECT COUNT(*) FROM TrailPending').fetchone()[0]) == 0
    start(tom)
    assert km(tom) == 1.0


def test_dates_and_sports_decide_what_counts(pair):
    tom, _ = pair
    start(tom, every='', sports=['group:foot'], startDate='2026-03-01', endDate='2026-09-30')
    on(tom, lambda d: walk(d, 'early', '2026-02-20', along(0, 1000)))             # before it started
    on(tom, lambda d: walk(d, 'ride', '2026-03-20', along(1000, 2000), sport='Ride'))   # not a sport it counts
    on(tom, lambda d: walk(d, 'zwift', '2026-03-21', along(1000, 2000), sport='VirtualRun'))   # virtual: never
    on(tom, lambda d: walk(d, 'run', '2026-03-22', along(2000, 2500), sport='Run'))     # on foot: counts
    on(tom, lambda d: walk(d, 'late', '2026-10-02', along(3000, 4000), sport='Hike'))   # after it ended
    settle(tom)
    assert km(tom) == 0.5


def test_unticking_removes_it_and_ticking_brings_it_back(pair):
    tom, _ = pair
    start(tom)
    on(tom, lambda d: walk(d, 'dog', '2026-03-11', along(0, 1500)))
    settle(tom)
    c = cid(tom)
    listed = on(tom, lambda d: trail.for_activity(d, 'dog'))
    assert [(x['name'], round(x['trail_m']), x['excluded'], x['can_toggle']) for x in listed] == [('Lakes Way', 1500, False, True)]
    assert on(tom, lambda d: trail.set_excluded(d, c, 'dog', True)) is None
    assert km(tom) == 0.0
    assert on(tom, lambda d: trail.for_activity(d, 'dog'))[0]['excluded'] is True
    on(tom, lambda d: trail.set_excluded(d, c, 'dog', False))
    assert km(tom) == 1.5


def test_a_changed_track_is_worked_out_again(pair):
    tom, _ = pair
    start(tom)
    on(tom, lambda d: walk(d, 'w', '2026-03-11', along(0, 1000)))
    settle(tom)
    assert km(tom) == 1.0
    on(tom, lambda d: streams.save(d, 'w', {'latlng': {'data': along(0, 2000)}, 'time': {'data': list(range(501))}}))   # re-imported
    settle(tom)
    assert km(tom) == 2.0
    on(tom, lambda d: d.execute("UPDATE Activity SET sportType='VirtualRun' WHERE id='w'"))    # its sport changed to one that can't count
    settle(tom)
    assert km(tom) == 0.0
    on(tom, lambda d: d.execute("DELETE FROM Activity WHERE id='w'"))
    assert on(tom, lambda d: d.execute('SELECT COUNT(*) FROM TrailCoverage').fetchone()[0]) == 0


def test_finishing_the_whole_trail(pair):
    tom, _ = pair
    start(tom)
    on(tom, lambda d: walk(d, 'one', '2026-03-11', along(0, 2600)))
    on(tom, lambda d: walk(d, 'two', '2026-11-19', along(5000, 2500)))
    settle(tom)
    c = on(tom, lambda d: challenges.challenges(d, 1, today=date(2026, 11, 20)))[0]
    assert c['status'] == 'finished' and c['end'] is None and c['days_left'] is None
    me = c['trail']['riders'][0]
    assert me['finished'] == '2026-11-19' and me['gaps'] == [] and me['left_m'] == 0
    assert me['note'] == 'Lakes Way finished: 2 walks, 11 Mar to 19 Nov 2026.'
    assert c['standings'][0]['done'] and c['standings'][0]['pct'] == 100


def test_finishing_is_sent_once(pair, monkeypatch):
    from services import notify
    sent = []
    monkeypatch.setattr(notify, 'send_notification', lambda title, body, url=None: sent.append((title, body)))
    from services import mqtt
    monkeypatch.setattr(mqtt, 'push_news', lambda *a, **kw: None)
    tom, _ = pair
    start(tom)                                                          # its first look notes nobody, sends nothing
    on(tom, lambda d: walk(d, 'one', '2026-03-11', along(0, 2600)))
    settle(tom)
    assert sent == []
    on(tom, lambda d: walk(d, 'two', '2026-11-19', along(5000, 2500)))
    settle(tom)
    assert sent == [('Lakes Way: You finished the trail', 'Lakes Way finished: 2 walks, 11 Mar to 19 Nov 2026.')]
    on(tom, lambda d: walk(d, 'three', '2026-11-20', along(0, 1000)))     # already finished: nothing more
    settle(tom)
    assert len(sent) == 1


def test_home_assistant_has_its_distance_in_miles(pair):
    from services import mqtt
    tom, _ = pair
    start(tom)
    on(tom, lambda d: walk(d, 'one', '2026-03-11', along(0, 1609.344)))
    settle(tom)
    c = on(tom, lambda d: challenges.challenges(d, 1))[0]
    place, total, leader = mqtt._challenge_sensors(c, 'https://hw.example')
    assert place['state'] == 1 and total['state'] == 1.0 and total['unit'] == 'mi' and leader['state'] == 'Tom'
    assert total['attrs']['url'] == f"https://hw.example/challenges/{c['id']}" and total['attrs']['end'] is None


def test_the_demos_weekly_date_shift_keeps_the_coverage(pair):
    """services/demo.rebase_dates moves every date on by whole weeks, a trail challenge's too, so the coverage still holds: the activities the
    shift's own date changes queued aren't worked out again, while one that was waiting before still is."""
    from services import demo
    tom, _ = pair
    start(tom, startDate='2026-03-01')
    on(tom, lambda d: walk(d, 'w', '2026-03-11', along(0, 1000)))
    settle(tom)
    on(tom, lambda d: walk(d, 'waiting', '2026-03-12', along(2000, 2500)))      # stored, not worked out yet
    demo.rebase_dates(tom.config['DATABASE'], 14)
    assert on(tom, lambda d: [r[0] for r in d.execute('SELECT activityId FROM TrailPending')]) == ['waiting']
    assert on(tom, lambda d: d.execute("SELECT startDate FROM Challenge").fetchone()[0]) == '2026-03-15'
    settle(tom)
    assert km(tom) == 1.5


def test_the_gaps_are_the_next_sections(pair):
    tom, _ = pair
    start(tom)
    on(tom, lambda d: walk(d, 'one', '2026-03-11', along(0, 1000)))
    on(tom, lambda d: walk(d, 'two', '2026-03-12', along(2000, 3000)))
    settle(tom)
    me = on(tom, lambda d: challenges.challenges(d, 1))[0]['trail']['riders'][0]
    assert [(g['from_m'], g['to_m']) for g in me['gaps']] == [(1000, 2000), (3000, 5000)]
    assert me['runs'] == [[0, 1000], [2000, 3000]]


def test_each_activitys_own_stretches_for_the_maps_click(pair):
    """The map lists the activities that followed the trail where it's clicked: every one that counts, one that added nothing new too, each
    with the stretches it covered; a left-out one isn't there."""
    tom, _ = pair
    start(tom)
    on(tom, lambda d: walk(d, 'one', '2026-03-11', along(0, 1000)))
    on(tom, lambda d: walk(d, 'two', '2026-03-12', along(2000, 3000)))
    on(tom, lambda d: walk(d, 'again', '2026-03-13', along(0, 500)))          # all done already
    on(tom, lambda d: walk(d, 'dog', '2026-03-14', along(4000, 5000)))
    settle(tom)
    c = cid(tom)
    on(tom, lambda d: trail.set_excluded(d, c, 'dog', True))
    me = on(tom, lambda d: challenges.challenges(d, 1))[0]['trail']['riders'][0]
    assert [(a['id'], a['runs']) for a in me['covers']] == [('one', [[0, 1000]]), ('two', [[2000, 3000]]), ('again', [[0, 500]])]
    assert [a['id'] for a in me['activities']] == ['one', 'two']                # What counted: the ones that added to it
    assert me['covers'][0]['sport'] == 'Walk'


# ── With a friend ───────────────────────────────────────────────

def test_a_friends_walk_counts_once_it_syncs_and_their_untick_reaches_us(pair):
    tom, alex = pair
    start(tom)
    sync(alex)                                                         # Alex gets the invitation, with the trail's line
    c_alex = cid(alex)
    on(alex, lambda d: challenges.set_joined(d, c_alex, True))
    jobs.run_queued(alex)
    on(alex, lambda d: walk(d, 'a1', '2026-04-01', along(0, 2000)))
    on(alex, lambda d: walk(d, 'a2', '2026-04-02', along(3000, 4000)))
    settle(alex)
    assert mine(alex) == {'Alex': (3.0, None), 'Tom': (0.0, None)}

    sync(tom)                                                          # Alex's walks come to Tom's instance
    jobs.run_queued(tom)
    assert mine(tom) == {'Alex': (3.0, None), 'Tom': (0.0, None)}

    on(alex, lambda d: trail.set_excluded(d, c_alex, 'a2', True))       # Alex leaves the second out
    sync(tom)
    jobs.run_queued(tom)
    assert mine(tom)['Alex'] == (2.0, None)
    listed = on(tom, lambda d: trail.for_activity(d, 'f1_a2'))
    assert listed[0]['excluded'] and listed[0]['by'] == 'Alex' and not listed[0]['can_toggle']


def _news(monkeypatch):
    """What is sent from here on: [(title, body, page)]."""
    from services import mqtt, notify
    sent = []
    monkeypatch.setattr(notify, 'send_notification', lambda title, body, url=None: None)
    monkeypatch.setattr(mqtt, 'push_news', lambda title, body, page, *a, **kw: sent.append((title, body, page)))
    return sent


def _both_in(tom, alex, **form):
    """Tom starts the trail challenge and Alex joins, each side synced and every job run."""
    assert start(tom, **form) is None
    sync(alex)
    on(alex, lambda d: challenges.set_joined(d, cid(alex), True))
    jobs.run_queued(alex)
    _to(tom)


def _to(tom):
    sync(tom)
    jobs.run_queued(tom)


def _ahead(tom):
    from services import goal_news
    return on(tom, lambda d: goal_news.notes(d, trail.AHEAD))


def test_a_friend_passing_is_news_once_each_time(pair, monkeypatch):
    from services import goal_news
    tom, alex = pair
    sent = _news(monkeypatch)
    on(tom, lambda d: walk(d, 't1', '2026-03-11', along(0, 2000)))
    _both_in(tom, alex)
    c = cid(tom)
    on(alex, lambda d: walk(d, 'a1', '2026-04-01', along(0, 1000)))
    _to(tom)
    assert sent == [] and _ahead(tom) == {str(c): {'2': 1000}}
    on(alex, lambda d: walk(d, 'a2', '2026-04-02', along(1000, 2000)))             # level: neither ahead nor behind
    _to(tom)
    assert sent == [] and _ahead(tom) == {str(c): {}}
    on(tom, lambda d: walk(d, 't2', '2026-04-03', along(2000, 2500)))
    settle(tom)
    on(alex, lambda d: walk(d, 'a3', '2026-04-04', along(2000, 3700)))
    _to(tom)
    assert sent == [('Lakes Way: Alex overtook you', 'Alex 2.3 mi, you 1.6 mi.', f'/challenges/{c}')]
    _to(tom)
    on(tom, lambda d: goal_news.check(d))                                         # which forgets only its own notes
    assert len(sent) == 1 and str(c) in _ahead(tom)
    on(tom, lambda d: walk(d, 't3', '2026-04-05', along(2500, 4000)))              # ahead again ...
    settle(tom)
    assert len(sent) == 1
    on(alex, lambda d: walk(d, 'a4', '2026-04-06', along(3700, 4500)))             # ... and passed again
    _to(tom)
    assert [t for t, _, _ in sent] == ['Lakes Way: Alex overtook you'] * 2


def test_passing_says_the_days_left_and_tells_close_distances_apart(pair, monkeypatch):
    from datetime import timedelta
    from services import tz
    tom, alex = pair
    sent = _news(monkeypatch)
    end = tz.today() + timedelta(days=9)
    _both_in(tom, alex, startDate='2026-01-01', endDate=end.isoformat())
    on(tom, lambda d: walk(d, 't1', '2026-03-11', along(0, 1000)))
    settle(tom)
    on(alex, lambda d: walk(d, 'a1', '2026-04-01', along(0, 500)))
    _to(tom)
    on(alex, lambda d: walk(d, 'a2', '2026-04-02', along(500, 1100)))              # 0.6 and 0.7 mi
    _to(tom)
    assert [b for _, b, _ in sent] == ['Alex 0.7 mi, you 0.6 mi. 10 days left.']
    on(tom, lambda d: walk(d, 't2', '2026-04-03', along(1000, 1700)))
    settle(tom)
    on(alex, lambda d: walk(d, 'a3', '2026-04-04', along(1100, 1800)))             # both 1.1 mi to one place
    _to(tom)
    assert sent[1][1] == 'Alex 1.12 mi, you 1.06 mi. 10 days left.'


def test_a_friends_old_activities_after_joining_arent_a_pass(pair, monkeypatch):
    tom, alex = pair
    sent = _news(monkeypatch)
    on(tom, lambda d: walk(d, 't1', '2026-03-11', along(0, 1000)))
    on(alex, lambda d: walk(d, 'a1', '2025-04-01', along(0, 3000)))                # years of them, here before Alex joins
    sync(tom)
    jobs.run_queued(tom)
    start(tom)
    sync(alex)
    on(alex, lambda d: challenges.set_joined(d, cid(alex), True))
    jobs.run_queued(alex)
    sync(tom)                                                                      # Alex is in it: the backfill waits its turn
    on(tom, lambda d: walk(d, 't2', '2026-05-01', along(1000, 1200)))              # an import before it: Alex noted as behind
    on(tom, lambda d: trail.settle(d))
    assert _ahead(tom) == {str(cid(tom)): {'2': 0}}
    jobs.run_queued(tom)                                                           # and ahead after it
    assert mine(tom) == {'Alex': (3.0, None), 'Tom': (1.2, None)}
    assert sent == [] and _ahead(tom) == {str(cid(tom)): {}}


def test_a_friend_whose_first_sync_is_still_coming_isnt_noted(pair, monkeypatch):
    tom, alex = pair
    sent = _news(monkeypatch)
    on(tom, lambda d: walk(d, 't1', '2026-03-11', along(0, 1000)))
    _both_in(tom, alex)
    on(tom, lambda d: d.execute('UPDATE Friend SET lastSynced=NULL'))              # as while its first sync brings their history
    on(tom, lambda d: walk(d, 't2', '2026-03-12', along(0, 500)))
    settle(tom)
    assert _ahead(tom) == {str(cid(tom)): {}}
    on(alex, lambda d: walk(d, 'a1', '2025-04-01', along(0, 3000)))
    _to(tom)
    on(tom, lambda d: walk(d, 't3', '2026-03-13', along(0, 500)))
    settle(tom)
    assert sent == [] and mine(tom)['Alex'] == (3.0, None)


def test_finishing_and_passing_at_once_is_only_finishing(pair, monkeypatch):
    tom, alex = pair
    sent = _news(monkeypatch)
    on(tom, lambda d: walk(d, 't1', '2026-03-11', along(0, 2000)))
    _both_in(tom, alex)
    on(alex, lambda d: walk(d, 'a1', '2026-04-01', along(0, 5000)))
    _to(tom)
    assert [t for t, _, _ in sent] == ['Lakes Way: Alex finished the trail'] and _ahead(tom) == {str(cid(tom)): {}}
    _to(tom)
    assert len(sent) == 1


def test_falling_behind_by_leaving_out_or_deleting_isnt_being_passed(pair, monkeypatch):
    tom, alex = pair
    sent = _news(monkeypatch)
    for i in range(3):
        on(tom, lambda d, i=i: walk(d, f't{i}', '2026-03-11', along(1000 * i, 1000 * i + 1000)))
    _both_in(tom, alex)
    c = cid(tom)
    on(alex, lambda d: walk(d, 'a1', '2026-04-01', along(0, 1500)))
    _to(tom)
    assert _ahead(tom) == {str(c): {'2': 1500}}
    on(tom, lambda d: trail.set_excluded(d, c, 't1', True))                         # 2 km: still ahead
    on(tom, lambda d: trail.set_excluded(d, c, 't2', True))                         # 1 km: behind, though nobody passed
    assert sent == [] and _ahead(tom) == {str(c): {}}
    on(alex, lambda d: walk(d, 'a2', '2026-04-02', along(1500, 1800)))
    _to(tom)
    assert sent == []                                                              # Alex was ahead already
    on(tom, lambda d: trail.set_excluded(d, c, 't1', False))                        # put back: ahead again, 2 km to 1.8
    assert _ahead(tom) == {str(c): {'2': 1800}}
    on(tom, lambda d: d.execute("DELETE FROM Activity WHERE id='t1'"))              # deleted, which nothing notes until something else comes
    on(alex, lambda d: walk(d, 'a3', '2026-04-03', along(1800, 1900)))
    _to(tom)
    assert sent == [] and _ahead(tom) == {str(c): {}}
    on(tom, lambda d: trail.set_excluded(d, c, 't2', False))                        # 2 km again
    on(alex, lambda d: walk(d, 'a4', '2026-04-04', along(1900, 2500)))
    _to(tom)
    assert [t for t, _, _ in sent] == ['Lakes Way: Alex overtook you']              # a real one


def test_a_friends_untick_is_noted_so_their_next_pass_is_news(pair, monkeypatch):
    tom, alex = pair
    sent = _news(monkeypatch)
    on(tom, lambda d: walk(d, 't1', '2026-03-11', along(0, 1000)))
    on(alex, lambda d: walk(d, 'a1', '2026-04-01', along(0, 1500)))
    _both_in(tom, alex)
    assert _ahead(tom) == {str(cid(tom)): {}}                                      # ahead from the start
    on(alex, lambda d: trail.set_excluded(d, cid(alex), 'a1', True))
    _to(tom)                                                                       # no activity came with it
    assert _ahead(tom) == {str(cid(tom)): {'2': 0}} and sent == []
    on(alex, lambda d: walk(d, 'a2', '2026-04-02', along(0, 2000)))
    _to(tom)
    assert [t for t, _, _ in sent] == ['Lakes Way: Alex overtook you']


def test_what_is_noted_without_sending_and_what_isnt_looked_at(pair, monkeypatch):
    from services import features, goal_news
    tom, alex = pair
    sent = _news(monkeypatch)
    on(tom, lambda d: walk(d, 't1', '2026-03-11', along(0, 1000)))
    _both_in(tom, alex)
    c = cid(tom)
    behind = {'2': 0}

    def again(**kw):
        """Alex, 2 km on, looked at as when the note had them behind; what note_news says of it."""
        on(tom, lambda d: goal_news.note(d, trail.AHEAD, c, behind))
        return on(tom, lambda d: trail.note_news(d, **kw))
    on(alex, lambda d: walk(d, 'a1', '2026-04-01', along(0, 2000)))
    _to(tom)
    sent.clear()
    said = ['Lakes Way: Alex overtook you']
    assert again(send=False) == said and sent == [] and _ahead(tom) == {str(c): {}}     # noted, not sent
    with monkeypatch.context() as m:
        m.setattr(features, 'off', lambda rid: {'challenges'})
        assert again() == said and sent == [] and _ahead(tom) == {str(c): {}}
    assert again() == said and len(sent) == 1                                      # and as it is otherwise
    assert [r[0] for r in on(tom, lambda d: d.execute('SELECT title FROM News').fetchall())] == said * 2      # kept as sent: by _to, and just now
    on(tom, lambda d: goal_news.forget(d, trail.AHEAD, [c]))
    assert on(tom, lambda d: trail.note_news(d)) == [] and _ahead(tom) == {str(c): {}}  # the first look only notes
    for change, back in (("joined=0", "joined=1"), ("dismissed=1", "dismissed=0"), ("endDate='2026-05-01'", "endDate=NULL"),
                         ("startDate='2099-01-01'", "startDate=NULL"), ("riderId=9", "riderId=1")):        # 9: a leftover athlete's
        on(tom, lambda d: d.execute("INSERT OR IGNORE INTO Rider (id, name, isDefault) VALUES (9, 'Lee', 0)"))
        on(tom, lambda d: d.execute(f'UPDATE Challenge SET {change}'))
        assert again() == [] and _ahead(tom) == {}, change                         # not looked at, and its note forgotten
        on(tom, lambda d: d.execute(f'UPDATE Challenge SET {back}'))
    again()
    on(tom, lambda d: challenges.delete_challenge(d, c))
    assert _ahead(tom) == {}
    monkeypatch.setattr(trail, 'progress', lambda *a, **kw: 1 / 0)                  # never raises
    assert on(tom, lambda d: trail.note_news(d)) == []


def test_finishing_and_passing_read_the_progress_once(pair, monkeypatch):
    tom, alex = pair
    _both_in(tom, alex)
    calls, real = [], trail.progress
    monkeypatch.setattr(trail, 'progress', lambda *a, **kw: calls.append(1) or real(*a, **kw))
    on(tom, lambda d: trail.note_news(d))
    assert calls == [1]


def test_the_line_on_the_feed(pair):
    tom, alex = pair
    start(tom, startDate='2026-01-01')
    lines = [json.loads(x) for x in tom.test_client().get('/api/feed?manifest=1', headers={'X-Feed-Token': 'for-alex'}).get_data(as_text=True).splitlines()]
    line = next(x for x in lines if x['type'] == 'challenge')
    assert line['metric'] == 'trail' and line['startDate'] == '2026-01-01' and line['endDate'] is None and line['sports'] is None
    assert line['trail']['name'] == 'Lakes Way' and round(line['trail']['distanceM']) == 5000 and len(line['trail']['line']) <= 4
    assert line['excluded'] == []
    # A line without a usable trail, or with sports that aren't any, makes nothing
    for bad in ({**line, 'trail': {'name': 'x', 'line': [[1, 2]]}}, {**line, 'trail': None}, {**line, 'sports': ['nope']},
                {**line, 'startDate': '2026-05-01', 'endDate': '2026-04-01'}):
        assert on(alex, lambda d: challenges.store_from_friend(d, 1, bad, 1)) is None
    assert on(alex, lambda d: d.execute('SELECT COUNT(*) FROM Challenge').fetchone()[0]) == 0


def test_a_300_km_trail_fits_on_its_line():
    """About 9 points a kilometre at 5 m of thinning: a winding 300 km route goes on the feed in well under 100 KB."""
    pts, lat, lng, heading = [], LAT0, LNG0, 90.0
    for i in range(60_000):                                            # a point every 5 m, wandering as a path does
        heading += 25 * math.sin(i / 40) + 10 * math.sin(i / 7)
        pts.append([lat, lng, 100.0])
        lat += 5 * math.cos(math.radians(heading)) / KLAT / 3
        lng += 5 * math.sin(math.radians(heading)) / KLNG
    line = trail.make_line(pts)
    size = len(json.dumps(line, separators=(',', ':')))
    assert len(line) <= trail.MAX_POINTS and size < 300_000
    g = trail.Geometry(line)
    assert g.n == math.ceil(g.length / trail.PIECE_M)


def test_a_route_into_a_privacy_zone_is_refused(pair):
    tom, _ = pair
    from services import privacy_zones
    on(tom, lambda d: privacy_zones.add(d, 1, 'Home', *at(2000), radius=400))
    assert start(tom) == '“Lakes Way” goes into one of your privacy zones, thus Headwind cannot send it to friends.'


def test_a_trail_can_be_done_alone_but_a_total_still_needs_a_friend(pair):
    tom, _ = pair
    assert start(tom, tokens=[]) is None
    assert on(tom, lambda d: challenges.start_challenge(d, 1, MultiDict({'metric': 'climb', 'sport': 'ride', 'startDate': '2026-10-01',
                                                                         'endDate': '2026-10-31'}))) == 'Select at least one friend to invite.'


def test_changing_its_sports_works_it_out_again(pair):
    tom, _ = pair
    start(tom)
    on(tom, lambda d: walk(d, 'ride', '2026-03-20', along(0, 1000), sport='Ride'))
    settle(tom)
    assert km(tom) == 1.0
    c = cid(tom)
    err = on(tom, lambda d: challenges.edit_challenge(d, c, 1, MultiDict([('metric', 'trail'), ('name', 'Lakes Way'), ('sports', 'group:foot')])))
    assert err is None
    jobs.run_queued(tom)
    assert km(tom) == 0.0


# ── The pages ───────────────────────────────────────────────────

def test_the_pages(client):
    from database import get_db
    from tests.page_data import page_data
    app = client.application
    with app.app_context():
        d = get_db()
        rid = route(d)
        walk(d, 'w1', '2026-03-11', along(0, 1200))
        walk(d, 'off', '2026-03-12', along(0, 1200, off=500))                    # nowhere near the trail
        d.commit()
    page = client.get('/challenges/new?kind=trail').get_data(as_text=True)
    assert 'Lakes Way' in page and page_data(page, 'trailNewData')['routes'][0]['id'] == rid
    assert 'Start a trail challenge' in client.get('/challenges').get_data(as_text=True)

    resp = client.post('/challenges', data={'rider': '1', 'metric': 'trail', 'from': 'trail', 'route': str(rid), 'every': '1'})
    assert resp.status_code == 302
    jobs.run_queued(app)
    with app.app_context():
        c = get_db().execute("SELECT id, startDate, endDate, sports FROM Challenge").fetchone()
    assert (c['startDate'], c['endDate'], c['sports']) == (None, None, None)
    from services import privacy_zones
    held = 'This trail goes into one of your privacy zones.'
    assert held not in client.get(f"/challenges/{c['id']}").get_data(as_text=True)
    with app.app_context():
        zone = privacy_zones.add(get_db(), 1, 'Home', *at(2000))
    assert held in client.get(f"/challenges/{c['id']}").get_data(as_text=True)
    with app.app_context():
        privacy_zones.remove(get_db(), 1, zone['id'])

    page = client.get(f'/challenges/{c["id"]}').get_data(as_text=True)
    data = page_data(page, 'trailData')
    assert data['riders'][0]['runs'] == [[0, 1200]] and len(data['line']) == len(data['cum'])
    assert [(a['id'], a['runs']) for a in data['riders'][0]['covers']] == [('w1', [[0, 1200]])]
    assert 'From 1.2 km to 5.0 km' in page                                   # the gap (the client is metric)
    assert data['id'] == c['id']
    assert len(data['ele']) == len(data['line']) and data['ele'][0] == 100 and data['ele'][-1] == 150      # the elevation profile
    assert 'id="trailProfileChart"' in page and 'chart.umd.js' in page
    with app.app_context():
        d = get_db()
        line = json.loads(d.execute('SELECT line FROM ChallengeTrail').fetchone()[0])
        d.execute('UPDATE ChallengeTrail SET line=?', [json.dumps([[p[0], p[1], None if i else p[2]] for i, p in enumerate(line)])])
        d.commit()
    data = page_data(client.get(f'/challenges/{c["id"]}').get_data(as_text=True), 'trailData')
    assert data['ele'] == [100] + [None] * (len(line) - 1)                    # not known at some: sent as not known, never 0
    with app.app_context():
        d = get_db()
        d.execute('UPDATE ChallengeTrail SET line=?', [json.dumps([[p[0], p[1], None] for p in line])])
        d.commit()
    page = client.get(f'/challenges/{c["id"]}').get_data(as_text=True)          # known at none: no profile, the map as before
    assert page_data(page, 'trailData')['ele'] is None and 'trailProfileChart' not in page and 'chart.umd.js' not in page
    assert 'id="trailMap"' in page
    whole = client.get(f'/challenges/{c["id"]}/trail-track?activity=w1')       # the whole track, for hovering over it in a stretch's list
    assert whole.status_code == 200 and whole.json['line'][0] == [round(x, 5) for x in at(0)] and len(whole.json['line']) >= 2
    assert client.get(f'/challenges/{c["id"]}/trail-track?activity=off').status_code == 404      # covers none of it
    assert client.get(f'/challenges/{c["id"]}/trail-track?activity=nonesuch').status_code == 404
    assert 'Open the trail' in client.get('/challenges').get_data(as_text=True)
    assert client.get('/', follow_redirects=True).status_code == 200          # the dashboard's row

    act = client.get('/activities/w1').get_data(as_text=True)
    assert 'Trail challenges' in act and 'Leave it out' in act
    assert f'class="link-chip" href="/challenges/{c["id"]}">🧭 Lakes Way: 1.2 km of the trail</a>' in act      # near the top too
    resp = client.post(f'/challenges/{c["id"]}/trail-exclude', data={'activity': 'w1', 'out': '1', 'next': '/activities/w1'})
    assert resp.status_code == 302 and resp.headers['Location'].endswith('/activities/w1')
    act = client.get('/activities/w1').get_data(as_text=True)
    assert 'Count it' in act and 'link-chip' not in act                       # left out: only the card, to count it again
    page = client.get(f'/challenges/{c["id"]}').get_data(as_text=True)
    assert page_data(page, 'trailData')['riders'][0]['runs'] == [] and 'Left out' in page

    edit = client.get(f'/challenges/{c["id"]}/edit').get_data(as_text=True)
    assert 'You cannot change the trail after the start' in edit
    resp = client.post(f'/challenges/{c["id"]}/edit', data={'rider': '1', 'metric': 'trail', 'name': 'Lakes', 'sports': 'group:foot',
                                                            'startDate': '2026-01-01'})
    assert resp.status_code == 302
    with app.app_context():
        c = get_db().execute("SELECT name, startDate, endDate, sports FROM Challenge").fetchone()
    assert tuple(c) == ('Lakes', '2026-01-01', None, '["group:foot"]')


def test_starting_with_no_route_says_why(client):
    resp = client.post('/challenges', data={'rider': '1', 'metric': 'trail', 'from': 'trail', 'every': '1'})
    assert resp.status_code == 302 and 'kind=trail' in resp.headers['Location'] and 'error=' in resp.headers['Location']
    assert 'no saved route with a line' in client.get('/challenges/new?kind=trail').get_data(as_text=True)


def test_finishing_on_the_same_day_shares_the_place(pair):
    tom, _ = pair
    start(tom)

    def go(d):
        d.execute("INSERT INTO Rider (id, name, isDefault) VALUES (7, 'Alex', 0)")
        d.execute("INSERT INTO Friend (id, name, url, token, riderId, lastSynced) VALUES (9, 'Alex', 'https://alex.example', 't', 7, '2026-01-01')")
        d.execute('INSERT INTO ChallengeMember (challengeId, friendId) SELECT id, 9 FROM Challenge')
        for aid, rider in (('a', 7), ('t', 1)):
            walk(d, aid, '2026-03-11', along(0, 5000), rider=rider)
    on(tom, go)
    settle(tom)

    def places(d):
        c = d.execute('SELECT * FROM Challenge').fetchone()
        people = [(1, 'Tom', None, True), (7, 'Alex', None, False)]
        return [(o['name'], o['finished'], o['place']) for o in trail.progress(d, c, people, date(2026, 11, 20))['riders']]
    assert on(tom, places) == [('Alex', '2026-03-11', 1), ('Tom', '2026-03-11', 1)]


def test_a_zone_made_after_the_trail_holds_it_back_from_friends_not_in_it_yet(pair):
    tom, alex = pair
    from services import privacy_zones

    def sent():
        r = tom.test_client().get('/api/feed?manifest=1', headers={'X-Feed-Token': 'for-alex'}).get_data(as_text=True)
        return [x for x in map(json.loads, r.splitlines()) if x['type'] == 'challenge']
    start(tom, tokens=[])
    c, token_id = cid(tom), on(tom, lambda d: challenges.invitable(d)[0]['id'])
    form = MultiDict({'metric': 'trail', 'every': '1', 'tokens': str(token_id)})
    zone = on(tom, lambda d: privacy_zones.add(d, 1, 'Home', *at(2025), radius=200))        # between two of its points
    assert on(tom, lambda d: challenges.edit_challenge(d, c, 1, form)) == 'This trail goes into one of your privacy zones, thus you cannot invite more friends to it.'
    on(tom, lambda d: privacy_zones.remove(d, 1, zone['id']))
    assert on(tom, lambda d: challenges.edit_challenge(d, c, 1, form)) is None and len(sent()) == 1
    on(tom, lambda d: privacy_zones.add(d, 1, 'Home', *at(2025), radius=200))
    assert sent() == [] and on(tom, lambda d: trail.in_a_zone(d, 1, c))

    def joined(d):
        d.execute('INSERT INTO ChallengeMember (challengeId, friendId, ref, tokenId) VALUES (?, 1, ?, ?)', [c, 'a' * 16, token_id])
        d.commit()
    on(tom, joined)
    assert len(sent()) == 1, 'a friend in it has the line, and would be out of it without one'
    assert on(tom, lambda d: challenges.edit_challenge(d, c, 1, form)) is None, 'the others can still be changed'
