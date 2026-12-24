"""Strava's climb in place of the file's, put right without asking: a Strava export's file whose climb can't be real (over services/sanity's
MAX_ELEV_M or MAX_GRADE, or an altitude stream that can't be: parser.altitude_broken) takes the climb Strava worked out again
(routes/import_rides._strava_climb_if_impossible). The file's climb goes in `before`, and an altitude stream dropped as impossible is kept
under the streams' altitudeFile (the entry's streamKey), so Undo puts both back; kept, the climb is never put right again.

Told apart from "looks wrong"'s answer "Use Strava's climb" by kind: since step 5 the import writes this kind's entry and the answer its own
(services/checks/looks_wrong). Before step 5 both wrote rawData.fileClimb, and the one-off pass (migrate) tells them apart by when the activity
was saved: the import has made this fix since 0.7.12, the release that brought both, so it never left an impossible climb from a Strava export
for the athlete to answer. One saved before that came in without the fix, so its fileClimb is the athlete's answer."""
import json

from services.checks import auto as _auto

KIND = 'file_climb'
LIST_LABEL = "Strava's climb in place of an impossible one"
ASK = False
SHOWN = 93
VERSION = 1
READS = frozenset({'heights'})
WRITES = frozenset({'heights'})
ANSWER_IDS = ('undo',)
COLUMNS = ('totalElevationGain',)
WHAT = 'The climb from Strava, because the climb from the file is not possible'
STREAM_KEY = 'altitudeFile'          # where the streams keep the altitude dropped as impossible (as "looks wrong"'s Use Strava's climb does)
DONE = {'undo': 'The climb from the file is in use again. Headwind will not correct it again.'}
FIX_SINCE = '2026-10-20 12:54:47'    # 0.7.12, which brought the import's fix and "Use Strava's climb" (UTC, as Activity.createdAt)


def count_text(n):
    return f"{n:,} climb{'' if n == 1 else 's'} from Strava, because the climb from the file was not possible"


def finding(db, act_id, rider_id, web=False, inputs=False):
    return None


def can_undo(db, act_id, change):
    return _auto.can_undo(db, act_id, change, COLUMNS)


def _restore(db, act_id, before, stream_key):
    """The file's climb back, and its altitude stream when the streams kept it. Does not commit."""
    from services import streams as stream_store
    if 'totalElevationGain' in before:
        db.execute("UPDATE Activity SET totalElevationGain=?, updatedAt=datetime('now') WHERE id=?", [before['totalElevationGain'], act_id])
    if stream_key:
        streams = stream_store.load(db, act_id)
        if streams.get(stream_key):
            streams['altitude'] = streams.pop(stream_key)
            stream_store.save(db, act_id, streams)


def _put_back(db, act_id, change):
    _restore(db, act_id, change['before'], change.get('streamKey'))
    return {'heights'}, ('totalElevationGain',), True


def put_back_parsed(db, act_id, f):
    """A file read again for an activity whose climb is kept as recorded: the file's climb and altitude, not Strava's (auto.saved)."""
    _restore(db, act_id, f.get('before') or {}, f.get('streamKey'))


def undo(db, act_id, rider_id, change):
    _auto.undo(db, act_id, rider_id, change, _put_back)


def answer(db, act_id, rider_id, answer_id, given=None):
    return _auto.answer(db, act_id, rider_id, KIND, answer_id)


def file_said(db, activity):
    """The file's climb while this fix is what's saved, for the small line under the activity page's climb; else None."""
    ch = _auto.newest(db, activity['id'], KIND)
    if ch and 'totalElevationGain' in ch['before'] and ch['after'].get('totalElevationGain') == activity['totalElevationGain']:
        return ch['before']['totalElevationGain']
    return None


def migrate(db):
    """The one-off pass (database step 49): rawData.fileClimb, which the import's fix and "Use Strava's climb" both wrote before step 5,
    becomes a history entry that undoes to it, and leaves rawData. Saved since 0.7.12 (FIX_SINCE): the import's, this kind's auto entry.
    Saved before (or not known when): the athlete's answer, "looks wrong"'s strava_climb entry, the activity fixed by it unless it's open or
    kept again since. Only while the climb is still Strava's: one changed since (a re-import, heights from the map) has nothing to undo to,
    and only leaves rawData. An altitude stream dropped then wasn't kept, so Undo puts back the figure only. Does not commit. Returns
    {'auto', 'answer'}."""
    from services import checks
    from services.checks import looks_wrong
    out = {'auto': 0, 'answer': 0}
    rows = db.execute('''SELECT id, createdAt, updatedAt, totalElevationGain, json_extract(rawData, '$.fileClimb') AS fileClimb,
                                json_extract(rawData, '$.stravaClimb') AS stravaClimb
                         FROM Activity WHERE json_valid(rawData) AND json_extract(rawData, '$.fileClimb') IS NOT NULL''').fetchall()
    for r in rows:
        now = r['totalElevationGain']
        still = r['stravaClimb'] is None or now == r['stravaClimb']
        if still and now != r['fileClimb']:
            before, after = {'totalElevationGain': r['fileClimb']}, {'totalElevationGain': now}
            if r['createdAt'] and str(r['createdAt']).replace('T', ' ')[:19] >= FIX_SINCE:
                out['auto'] += bool(_auto.note(db, r['id'], KIND, before, after, at=r['createdAt']))
            else:
                checks.record(db, r['id'], looks_wrong.KIND, looks_wrong.WHAT['strava_climb'], 'strava_climb', before=before, after=after,
                              at=r['updatedAt'])
                db.execute(f"""UPDATE ActivityCheck SET status='fixed', answer='strava_climb', answeredAt=? WHERE activityId=? AND kind=?
                               AND status='fine'""", [r['updatedAt'], r['id'], looks_wrong.KIND])
                out['answer'] += 1
        db.execute("UPDATE Activity SET rawData=json_remove(rawData, '$.fileClimb') WHERE id=?", [r['id']])
    return out


def keep_dropped(streams, act):
    """The altitude a Strava export's import drops as impossible, kept under STREAM_KEY for an Undo (routes/import_rides). Returns the streams
    JSON, or None when there was none to drop."""
    alt = streams.pop('altitude', None)
    if alt is None:
        return None
    streams[STREAM_KEY] = alt
    return json.dumps(streams)
