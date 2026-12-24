"""One way for every kind of check (services/checks, docs/CHECKS-PLAN.md): the findings table and the history, what undo may do, what is kept
through Recently deleted, the climb's move from its old table, and what re-runs what."""
import json

import pytest

from services import checks
from services.checks import climb
from tests.test_elevation import add_activity, db  # noqa: F401  (a fixture)


def _old_table(db):
    db.execute('''CREATE TABLE ActivityElevationCheck (activityId TEXT PRIMARY KEY, status TEXT NOT NULL, result TEXT, error TEXT,
                  checkedAt TEXT DEFAULT (datetime('now')))''')


def test_the_climbs_old_rows_move_over_with_their_answers(db):
    for aid in ('waits', 'fine', 'kept', 'fixed', 'patched', 'broke'):
        add_activity(db, aid, gain=900)
    db.execute("UPDATE Activity SET elevationSource='ground', elevationGainRecorded=900, totalElevationGain=340 WHERE id='fixed'")
    db.execute("UPDATE Activity SET elevationSource='patched', elevationGainRecorded=900, totalElevationGain=420 WHERE id='patched'")
    _old_table(db)
    found = json.dumps({'ground_gain_m': 340, 'reasons': ['recording_left_the_ground'], 'stretches': [{'start_m': 1}]})
    for aid, status in (('waits', 'review'), ('fine', 'checked'), ('kept', 'dismissed'), ('fixed', 'applied'), ('patched', 'applied'),
                        ('broke', 'error')):
        db.execute("INSERT INTO ActivityElevationCheck (activityId, status, result, error, checkedAt) VALUES (?, ?, ?, ?, '2026-12-01 10:00:00')",
                   [aid, status, found if status != 'error' else None, 'timed out' if status == 'error' else None])
    assert climb.migrate(db) == 6
    got = {r['activityId']: (r['status'], r['answer']) for r in db.execute("SELECT * FROM ActivityCheck WHERE kind='climb'")}
    assert got == {'waits': ('open', None), 'fine': ('fine', None), 'kept': ('kept', 'keep'), 'fixed': ('fixed', 'ground'),
                   'patched': ('fixed', 'stretches'), 'broke': ('failed', None)}
    assert checks.row(db, 'waits', 'climb')['detail']['ground_gain_m'] == 340
    assert not db.execute("SELECT 1 FROM sqlite_master WHERE name='ActivityElevationCheck'").fetchone()
    fixed = checks.history(db, 'fixed')
    assert len(fixed) == 1 and fixed[0]['answer'] == 'ground' and fixed[0]['at'] == '2026-12-01 10:00:00' and fixed[0]['can_undo']
    assert fixed[0]['figures'] == [{'column': 'totalElevationGain', 'before': 900.0, 'after': 340.0}]
    kept = checks.history(db, 'kept')
    assert [(h['answer'], h['figures'], h['can_undo']) for h in kept] == [('keep', [], False)]
    assert checks.history(db, 'waits') == []
    assert climb.migrate(db) == 0                                   # nothing left to move


def test_only_the_newest_change_to_the_same_figures_can_be_undone(db):
    add_activity(db, 'a', gain=900)
    db.execute("UPDATE Activity SET elevationSource='ground' WHERE id='a'")
    first = checks.record(db, 'a', 'climb', 'Heights from the map', 'ground', before={'totalElevationGain': 900}, after={'totalElevationGain': 340})
    later = checks.record(db, 'a', 'climb', 'Something else', 'ground', before={'totalElevationGain': 340}, after={'totalElevationGain': 300})
    kept = checks.record(db, 'a', 'climb', 'Kept as recorded', 'keep')
    h = {x['id']: x for x in checks.history(db, 'a')}
    assert [x['id'] for x in checks.history(db, 'a')] == [kept, later, first]          # newest first
    assert h[later]['can_undo'] and not h[first]['can_undo'] and h[first]['blocked_by'] == 'Something else'
    assert not h[kept]['can_undo'] and not h[kept]['blocked_by']                     # an answer that changed nothing has nothing to undo
    with pytest.raises(checks.NotWaiting, match='First undo the later change'):
        checks.undo(db, 'a', 1, first)
    assert checks.mark_undone(db, 'a', 'climb') == later
    h = {x['id']: x for x in checks.history(db, 'a')}
    assert h[later]['undone'] and not h[later]['can_undo'] and h[first]['can_undo']
    db.execute("UPDATE Activity SET elevationSource='recorded' WHERE id='a'")      # the heights aren't the map's any more
    assert not checks.history(db, 'a')[-1]['can_undo']
    with pytest.raises(checks.NotWaiting):
        checks.undo(db, 'a', 1, 999)


def test_the_rows_stay_while_the_activity_is_in_the_bin_and_go_with_it(db):
    from services import duplicates, recently_deleted
    for aid in ('binned', 'gone', 'here'):
        add_activity(db, aid)
        checks.save(db, aid, 'climb', checks.OPEN, {'ground_gain_m': 1})
        checks.record(db, aid, 'climb', 'Kept as recorded', 'keep')
    db.commit()
    for aid in ('binned', 'gone'):
        assert duplicates.delete_activity(db, aid)                  # into Recently deleted, whole
    recently_deleted.empty(db, ['gone'], None, everyone=True, files=False)       # cut down to the bare tombstone, as after 30 days
    checks.prune(db)
    assert {r[0] for r in db.execute('SELECT activityId FROM ActivityCheck')} == {'binned', 'here'}
    assert {r[0] for r in db.execute('SELECT activityId FROM ActivityChange')} == {'binned', 'here'}
    assert recently_deleted.restore(db, 'binned') == 'binned'
    assert checks.row(db, 'binned', 'climb')['status'] == 'open' and len(checks.history(db, 'binned')) == 1


def test_a_new_id_takes_the_rows_along(db):
    add_activity(db, 'old')
    checks.save(db, 'old', 'climb', checks.OPEN, {})
    checks.record(db, 'old', 'climb', 'Kept as recorded', 'keep')
    db.execute("UPDATE Activity SET id='new' WHERE id='old'")
    assert checks.row(db, 'new', 'climb') and not checks.row(db, 'old', 'climb')
    assert len(checks.history(db, 'new')) == 1


def test_the_lists_and_the_dashboard_count_only_what_waits(db):
    for aid in ('a', 'b', 'c'):
        add_activity(db, aid)
    checks.save(db, 'a', 'climb', checks.OPEN, {})
    checks.save(db, 'b', 'climb', checks.OPEN, {})
    checks.save(db, 'c', 'climb', checks.FINE, {})
    assert checks.set_status(db, 'b', 'climb', checks.KEPT, 'keep', only_from=(checks.OPEN,))
    assert not checks.set_status(db, 'b', 'climb', checks.KEPT, 'keep', only_from=(checks.OPEN,))
    assert [(c['kind'], c['n']) for c in checks.counts(db, 1)] == [('climb', 1)]
    assert checks.counts(db, 1)[0]['text'].startswith('1 activity has a climb that is very different from')
    assert [r[0] for r in db.execute(f"SELECT id FROM Activity a WHERE {checks.open_sql('a', 'climb')}")] == ['a']
    assert [r[0] for r in db.execute(f"SELECT id FROM Activity a WHERE {checks.status_sql('a', (checks.KEPT,))}")] == ['b']
    with pytest.raises(ValueError):
        checks.open_sql('a', "climb' OR 1=1 --")
    with pytest.raises(ValueError):
        checks.status_sql('a', ('nonsense',))


def test_a_change_to_the_heights_looks_again_at_an_uplift_day_and_the_limits(db, monkeypatch):
    add_activity(db, 'a')
    seen = []
    monkeypatch.setattr('services.checks.uplift.note', lambda d, aid: seen.append(('uplift', aid)))
    monkeypatch.setattr('services.checks.looks_wrong.note', lambda d, aid: seen.append(('sanity', aid)))
    monkeypatch.setattr('services.duplicates.rebuild_derived', lambda d, aid: seen.append(('derived', aid)))
    checks.changed(db, 'a', {'heights'})
    assert seen == [('uplift', 'a'), ('sanity', 'a')]
    seen.clear()
    checks.changed(db, 'a', {'start'}, derived=True)                # the start: only the limits read it, and nothing derived changes
    assert seen == [('sanity', 'a')]
    with pytest.raises(ValueError):
        checks.changed(db, 'a', {'colour'})


def test_an_answer_there_isnt_is_not_found(db):
    with pytest.raises(LookupError):
        checks.answer(db, 'a', 1, 'climb', 'shout')
    with pytest.raises(LookupError):
        checks.answer(db, 'a', 1, 'weather', 'keep')
