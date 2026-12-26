"""What an athlete owns (services/athlete_data.py): every table of a new database is in the map, or listed as shared or the instance's; Delete
athlete leaves none of their rows or files, and touches nobody else's; keep_only leaves just one athlete's rows. The rows are made from the
map itself, one in every table it lists, so a table added to it is tested too. Full app, throwaway DB."""
import hashlib
import itertools
import os
import secrets
import sqlite3

import pytest
from flask import Flask

import app as app_module
import config
import database
from services import athlete_data, credentials, logs
from services.athlete_data import FILES, INSTANCE, OWNED, REFERENCES, RIDER, SHARED

OWNER, SAM, FRIEND = 1, 2, 3


class _NoThread:
    def __init__(self, *a, **kw): pass
    def start(self): pass


@pytest.fixture
def fresh(tmp_path):
    path = str(tmp_path / 'fresh.db')
    app = Flask('t')
    app.config['DATABASE'] = path
    app.teardown_appcontext(database.close_db)
    with app.app_context():
        database.migrate_db()
    conn = sqlite3.connect(path)
    yield conn
    conn.close()


def _columns(db, table):
    return {r[1] for r in db.execute(f'PRAGMA table_info("{table}")')}


def test_every_table_is_in_the_map_or_listed_as_shared_or_the_instances(fresh):
    tables = {r[0] for r in fresh.execute("SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'")}
    lists = (set(OWNED), set(SHARED), set(INSTANCE))
    missing = sorted(tables - set().union(*lists))
    assert not missing, (f'{missing}: say in services/athlete_data.py whose rows these are, in OWNED (with how a row leads to its athlete), '
                         'SHARED or INSTANCE')
    for a, b in itertools.combinations(lists, 2):
        assert not a & b, f'in two lists: {sorted(a & b)}'
    assert not set().union(*lists) - tables, f'listed, but no such table: {sorted(set().union(*lists) - tables)}'


def test_the_maps_columns_are_there(fresh):
    for table, links in OWNED.items():
        cols = _columns(fresh, table)
        for link in links:
            assert link.column in cols and set(link.only or ()) <= cols, (table, link)
            assert link.key in _columns(fresh, link.parent), (table, link)
    for r in REFERENCES:
        assert {r.column, *r.also} <= _columns(fresh, r.table) and r.key in _columns(fresh, r.parent), r
    for f in FILES:
        assert f.column in _columns(fresh, f.table), f
    assert athlete_data.order()[-1] == RIDER


def test_every_rider_column_and_file_column_is_in_the_map(fresh):
    """A column holding a rider's id is a link or a reference; a column naming a picture is in FILES."""
    linked = {(t, l.column) for t, links in OWNED.items() for l in links if l.parent == RIDER}
    referenced = {(r.table, r.column) for r in REFERENCES}
    pictures = {(f.table, f.column) for f in FILES}
    for (table,) in fresh.execute("SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'"):
        for col in _columns(fresh, table):
            if col == 'riderId' or col.endswith('RiderId'):
                assert (table, col) in linked | referenced, f'{table}.{col}: a link in OWNED, or in REFERENCES'
            if col in ('imageUrl', 'photo', 'avatarPath', 'filename'):
                assert (table, col) in pictures, f'{table}.{col}: in FILES'


def test_a_parent_leads_to_one_athlete():
    """keep_only keeps a child while its parent is the athlete's: a parent with two links could be half someone else's."""
    for table, links in OWNED.items():
        for link in links:
            if link.parent != RIDER:
                assert len(OWNED[link.parent]) == 1, f'{table} leads through {link.parent}, which has more than one link'


# ── An athlete with a row in every table the map lists ──────────────────────

@pytest.fixture
def client(tmp_path, monkeypatch):
    path = str(tmp_path / 't.db')
    pre = Flask('pre')
    pre.config['DATABASE'] = path
    with pre.app_context():
        database.migrate_db()
        db = database.get_db()
        db.execute("INSERT INTO Rider (id, name, isDefault) VALUES (1, 'Alex', 1), (2, 'Sam', 0), (3, 'Kim', 0)")
        db.execute("INSERT INTO Friend (id, name, url, riderId) VALUES (1, 'Kim', 'http://friend.invalid', 3)")
        db.commit()
    monkeypatch.delenv('LOG_DIR', raising=False)
    monkeypatch.setenv('AVATAR_DIR', str(tmp_path / 'avatars'))
    monkeypatch.setattr(config.Config, 'DATABASE', path)
    monkeypatch.setattr(app_module.threading, 'Thread', _NoThread)
    app = app_module.create_app()
    with app.app_context():
        av = credentials.auth_version()
    c = app.test_client()
    with c.session_transaction() as s:
        s['logged_in'] = True
        s['av'] = av
    c.base = str(tmp_path)
    yield c
    logs.setup()


def _file(base, folder, name, data=b'x'):
    d = os.path.join(base, folder)
    os.makedirs(d, exist_ok=True)
    with open(os.path.join(d, name), 'wb') as fh:
        fh.write(data)


def _named(base, rid, table, col):
    """A valid file name for this column, its file made on disk."""
    folder = next(f.folder for f in FILES if (f.table, f.column) == (table, col))
    if table == 'ActivityPhoto':
        name = f'act_{secrets.token_hex(6)}.jpg'
        _file(base, folder, name[:-4] + '_t.jpg')
    elif table in ('Bike', 'Kit'):
        name = f'{table.lower()}_{rid}_{secrets.token_hex(4)}.jpg'
    else:                                               # a food's picture taken here
        sha = hashlib.sha1(secrets.token_bytes(8)).hexdigest()
        _file(base, folder, f'{sha}.jpg')
        return f'local:{sha}.jpg'
    _file(base, folder, name)
    return name


_SET = {('ActivityDuplicate', 'status'): 'deleted', ('ActivityDuplicate', 'rowJson'): '{"name": "In the bin"}'}   # in Recently deleted


def _fill(db, rid, base):
    """One row of this athlete's in every OWNED table (one for each link, where links share a column or hold only for some rows), each
    leading to the athlete through rows made before it, and the files the rows name."""
    n = itertools.count()
    made = {}
    files = {(f.table, f.column) for f in FILES if f.table in OWNED and f.table != 'StravaExport'}
    last = ['ActivityTrack', 'ActivityLoad', 'RodeWithChecked', 'ZwiftLap', 'ZwiftLooked']   # a stream written drops its activity's track, load and check (triggers): after the streams
    for table in [t for t in reversed(athlete_data.order()) if t not in last] + last:
        if table == RIDER:
            continue
        links = OWNED[table]
        shared_col = len({l.column for l in links}) < len(links)
        for these in ([l] for l in links) if shared_col or any(l.only for l in links) else [links]:
            row = {}
            for l in these:
                row[l.column] = rid if l.parent == RIDER else made[l.parent][l.key]
                row.update(l.only or {})
            info = db.execute(f'PRAGMA table_info("{table}")').fetchall()
            one_int_key = [r['type'].upper() for r in info if r['pk']] == ['INTEGER']
            for r in info:
                name, typ = r['name'], r['type'].upper()
                if name in row or (r['pk'] and one_int_key):
                    continue
                if (table, name) in _SET:
                    row[name] = _SET[(table, name)]
                elif (table, name) in files:
                    row[name] = _named(base, rid, table, name)
                elif r['pk'] or name in ('clientId', 'tokenHash') or (r['notnull'] and r['dflt_value'] is None):
                    row[name] = (1 if 'INT' in typ else 1.0 if 'REAL' in typ else f'{table}.{name}.{rid}.{next(n)}')
            cur = db.execute(f'INSERT OR IGNORE INTO {table} ({",".join(row)}) VALUES ({",".join("?" * len(row))})', list(row.values()))
            if table not in made:
                made[table] = dict(row, id=row.get('id', cur.lastrowid))
    db.execute('UPDATE Rider SET avatarPath=? WHERE id=?', [f'rider_{rid}.jpg', rid])
    _file(base, 'avatars', f'rider_{rid}.jpg')
    _file(base, 'strava_exports', f'{rid}.zip')
    return made


def _counts(db, rid):
    return {t: db.execute(f'SELECT COUNT(*) FROM {t} WHERE {athlete_data.mine(t, [rid])}').fetchone()[0] for t in OWNED}


def _totals(db):
    return {t: db.execute(f'SELECT COUNT(*) FROM {t}').fetchone()[0] for t in OWNED}


def _files_of(db, rid):
    return athlete_data.files(db, lambda t: athlete_data.mine(t, [rid]))


def _on_disk(base, names):
    return {(folder, n) for folder, these in names.items() for n in these
            if os.path.isfile(os.path.join(base, folder, n))}


def _filled(client):
    with client.application.app_context():
        db = database.get_db()
        made = {rid: _fill(db, rid, client.base) for rid in (OWNER, SAM, FRIEND)}
        db.commit()
        return made


def test_delete_athlete_leaves_nothing_of_theirs_and_touches_nobody_elses(client):
    made = _filled(client)
    base = client.base
    with client.application.app_context():
        db = database.get_db()
        # what crosses between athletes: the owner's activity on Sam's bike, the owner's default bike Sam's, a segment drawn on Sam's
        # activity, a food picture both have
        sam_bike, sam_act = made[SAM]['Bike']['id'], made[SAM]['Activity']['id']
        db.execute('UPDATE Activity SET bikeId=? WHERE id=?', [sam_bike, made[OWNER]['Activity']['id']])
        db.execute('UPDATE Rider SET defaultBikeId=? WHERE id=?', [sam_bike, OWNER])
        db.execute("INSERT INTO Segment (id, name, startLat, startLng, endLat, endLng, sourceActivityId) VALUES (50, 'Hill', 51, 0, 51.01, 0, ?)",
                   [sam_act])
        both = db.execute('SELECT imageUrl FROM CustomFood WHERE riderId=?', [SAM]).fetchone()[0]
        db.execute('UPDATE FoodLog SET imageUrl=? WHERE riderId=?', [both, OWNER])
        db.commit()

        sam = _counts(db, SAM)
        assert all(sam.values()), f'no row of Sam\'s in {[t for t, k in sam.items() if not k]}'
        keep = {rid: _counts(db, rid) for rid in (OWNER, FRIEND)}
        totals = _totals(db)
        sam_files = _on_disk(base, _files_of(db, SAM))
        kept_files = _on_disk(base, _files_of(db, OWNER)) | _on_disk(base, _files_of(db, FRIEND))
        folders = {f for f, _ in sam_files}
        assert folders == {'avatars', 'rideimg', 'bikeimg', 'foodimg', 'strava_exports'}, folders

    assert client.post(f'/athletes/{SAM}/delete').status_code == 302

    with client.application.app_context():
        db = database.get_db()
        assert {t: n for t, n in _counts(db, SAM).items() if n} == {}
        assert {rid: _counts(db, rid) for rid in (OWNER, FRIEND)} == keep
        assert _totals(db) == {t: totals[t] - sam[t] for t in OWNED}, 'only Sam\'s rows went'
        assert _on_disk(base, {f: {n} for f, n in sam_files}) - kept_files == set(), 'Sam\'s files are gone'
        assert all(os.path.isfile(os.path.join(base, f, n)) for f, n in kept_files), 'the owner\'s and the friend\'s files stay'
        assert os.path.isfile(os.path.join(base, 'foodimg', both[len('local:'):])), 'a picture the owner still has stays'
        assert db.execute('SELECT bikeId FROM Activity WHERE id=?', [made[OWNER]['Activity']['id']]).fetchone()[0] is None
        assert db.execute('SELECT defaultBikeId FROM Rider WHERE id=?', [OWNER]).fetchone()[0] is None
        assert db.execute('SELECT sourceActivityId FROM Segment WHERE id=50').fetchone()[0] is None
        assert db.execute('SELECT riderId FROM Friend WHERE id=1').fetchone()[0] == FRIEND


def test_a_delete_that_fails_part_way_leaves_every_row_and_file(client, monkeypatch):
    """The services' clean-up takes rows only: a failure after it (here the map's part) rolls everything back, and no file has gone that a row
    still names, the photos, the bin's and the Strava export included."""
    _filled(client)
    base = client.base

    def boom(*a, **kw):
        raise RuntimeError('part-way')
    monkeypatch.setattr(athlete_data, '_remove', boom)
    with client.application.app_context():
        db = database.get_db()
        before = _totals(db)
        sam_files = _on_disk(base, _files_of(db, SAM))
        assert {f for f, _ in sam_files} >= {'rideimg', 'strava_exports'}
        with pytest.raises(RuntimeError):
            athlete_data.delete_athlete(db, SAM, client.application.config['DATABASE'], os.path.join(base, 'avatars'))
        db.rollback()
        assert _totals(db) == before
        assert all(os.path.isfile(os.path.join(base, f, n)) for f, n in sam_files), 'no file of Sam\'s went'


def test_the_owner_and_a_friends_athlete_are_never_deleted(client):
    _filled(client)
    with client.application.app_context():
        db = database.get_db()
        before = _totals(db)
    assert client.post(f'/athletes/{OWNER}/delete').status_code == 400
    assert client.post(f'/athletes/{FRIEND}/delete').status_code == 400       # their next sync would bring every activity back
    assert client.post('/athletes/99/delete').status_code == 404
    with client.application.app_context():
        assert _totals(database.get_db()) == before


def test_the_profile_offers_delete_for_another_local_athlete_only(client):
    pages = {rid: client.get(f'/athletes/{rid}').get_data(as_text=True) for rid in (OWNER, SAM, FRIEND)}
    assert ['Delete Athlete' in pages[rid] for rid in (OWNER, SAM, FRIEND)] == [False, True, False]


def test_keep_only_leaves_one_athletes_rows(client):
    """The other direction, for moving an athlete to a Headwind of their own: on a copy, everyone else's rows go, with rows left behind by an
    athlete deleted before; what is nobody's stays."""
    _filled(client)
    with client.application.app_context():
        db = database.get_db()
        db.execute("INSERT INTO FoodLog (riderId, logDate, foodName) VALUES (99, '2026-01-01', 'left behind')")
        db.execute("INSERT INTO PlannedRoute (name, waypoints, riderId) VALUES ('Everyone''s', '[]', NULL)")
        db.execute("INSERT INTO GoalNews (kind, ref, value) VALUES ('ha', 'goal_x', '1')")      # Home Assistant's, the instance's
        db.commit()
        sam = _counts(db, SAM)
        athlete_data.keep_only(db, SAM)
        assert _counts(db, SAM) == sam
        for rid in (OWNER, FRIEND, 99):
            assert {t: n for t, n in _counts(db, rid).items() if n} == {}, rid
        assert [r[0] for r in db.execute('SELECT id FROM Rider')] == [SAM]
        assert db.execute("SELECT COUNT(*) FROM PlannedRoute WHERE riderId IS NULL").fetchone()[0] == 1
        assert db.execute("SELECT COUNT(*) FROM GoalNews WHERE kind='ha'").fetchone()[0] == 1
        assert db.execute('SELECT riderId FROM Friend').fetchone()[0] is None
        db.rollback()
