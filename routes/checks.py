"""Answering what was checked on an activity, and undoing a change, from the web (services/checks): the activity page's To check card and its
Changes card, and the same answer for many at once (the Import page, the activity lists' selection). The phone API answers the same way
(routes/api_v1 answer_finding)."""
from flask import Blueprint, abort, flash, redirect, request, session, url_for

from database import get_db
from services import checks, whose

bp = Blueprint('checks', __name__)


@bp.before_request
def _not_a_friends():
    """A friend's activity is only shown here: its checks are answered on their Headwind, as every other change to it (routes/activities)."""
    from services import friend_rides
    rid = (request.view_args or {}).get('rid')
    if request.method == 'POST' and rid and friend_rides.friend_of(get_db(), rid):
        abort(403, friend_rides.REFUSED)


def _back(rid, anchor):
    """Back where the answer was given: a `back` path on this server (the Import page's list), else the activity's page at `anchor`."""
    back = request.form.get('back') or ''
    if back.startswith('/') and not back.startswith('//') and '\\' not in back:
        return redirect(back)
    return redirect(url_for('activities.detail', rid=rid) + anchor)


@bp.route('/activities/<rid>/checks/<kind>/<answer>', methods=['POST'])
def answer(rid, kind, answer):
    """One answer to one of the activity's findings (an id from its answers), then back to the page: to the To check card, or to the Changes
    card once something changed. An activity that turned out to be a copy of another (a date set) goes to the one kept; one deleted, to the
    list it was opened from. 404 for a kind or answer there isn't, 409 when it isn't waiting for that answer; an input that can't be used (a
    date that can't be right either) is said on the page. Deleting is off in demo mode, as everywhere there."""
    from services import demo
    db = get_db()
    m = checks.kind(kind)
    if answer == 'delete' and demo.enabled():
        abort(403, 'Deleting is turned off in the demo.')
    given = request.form.getlist('input')               # one value, or several (the uplift day's lifts ticked, beside an empty one)
    try:
        kept = checks.answer(db, rid, whose.rider_id(), kind, answer, (given[0] if len(given) == 1 else given) if given else None)
    except LookupError:
        abort(404)
    except checks.NotWaiting as exc:
        abort(409, str(exc))
    except ValueError as exc:
        db.rollback()
        flash(str(exc), 'error')
        return _back(rid, '#checksCard')
    flash(m.DONE.get(answer, 'Done.'), 'success')
    if 'sport' in getattr(m, 'WRITES', ()) and answer != 'keep':
        from services.ingest import after_ride_removed
        after_ride_removed()                                # the Home Assistant totals follow an activity that became another sport
    if not db.execute('SELECT 1 FROM Activity WHERE id=?', [rid]).fetchone():
        if isinstance(kept, str) and kept != rid:           # set aside behind the copy that had it right
            return redirect(url_for('activities.detail', rid=kept))
        from services.ingest import after_ride_removed
        after_ride_removed()                                # deleted: every sensor, the day's burn too
        back = session.get('list_back')                     # the list it was opened from (dashboard.remember_list)
        return redirect(back['url'] if back else url_for('dashboard.activities_page'))
    return _back(rid, getattr(m, 'ANCHOR', {}).get(answer) or ('#checksCard' if answer == 'keep' else '#changesCard'))


@bp.route('/checks/<kind>/<answer>', methods=['POST'])
def answer_many(kind, answer):
    """The same answer for the activities picked on a list (the selection bar's answers for the kind the list is filtered to,
    services/activity_filters.ActivityFilters.answers), each done on its own, then back to the list with what was done. 404 for a kind or
    answer there isn't, or one not given to many."""
    m = checks.kind(kind)
    if not m or answer not in [a for a, _, _ in getattr(m, 'MANY', ())]:
        abort(404)
    ids = [i.strip() for i in request.form.getlist('id') if i.strip()]
    back = request.form.get('back') or ''
    back = back if back.startswith('/') and not back.startswith('//') and '\\' not in back else url_for('dashboard.activities_page')
    if not ids:
        return redirect(back)
    res = checks.answer_many(get_db(), ids, whose.rider_id(), kind, answer)
    label = dict((a, lab) for a, lab, _ in m.MANY)[answer]
    n = res.get('done', 0)
    msg = f"{label}: {n} activit{'y' if n == 1 else 'ies'}."
    left = len(dict.fromkeys(ids)) - n
    if left:
        msg += f" {left} {'was' if left == 1 else 'were'} left as {'it was' if left == 1 else 'they were'}: the answer doesn't fit " \
               f"{'it' if left == 1 else 'them'}, or {'it was' if left == 1 else 'they were'} answered already."
    flash(msg, 'success' if n else 'error')
    return redirect(back)


@bp.route('/activities/<rid>/changes/<int:change_id>/undo', methods=['POST'])
def undo(rid, change_id):
    """Undo one change in the activity's history (services/checks.undo). 409 when it can't be: undone already, or a later change in the way."""
    db = get_db()
    try:
        m = checks.undo(db, rid, whose.rider_id(), change_id)
    except checks.NotWaiting as exc:
        abort(409, str(exc))
    flash(m.DONE['undo'] if not getattr(m, 'ASK', True) else 'Undone.', 'success')     # a fix made without asking: kept as recorded now
    return _back(rid, '#changesCard')
