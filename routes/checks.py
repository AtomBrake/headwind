"""Answering what was checked on an activity, and undoing a change, from the web (services/checks): the activity page's To check card and its
Changes card, and the same answer for many at once (the Import page, the activity lists' selection). The phone API answers the same way
(routes/api_v1 answer_finding)."""
from flask import Blueprint, abort, flash, redirect, request, url_for

from database import get_db
from services import checks, whose

bp = Blueprint('checks', __name__)


def _back(rid, anchor):
    """Back where the answer was given: a `back` path on this server (the Import page's list), else the activity's page at `anchor`."""
    back = request.form.get('back') or ''
    if back.startswith('/') and not back.startswith('//') and '\\' not in back:
        return redirect(back)
    return redirect(url_for('activities.detail', rid=rid) + anchor)


@bp.route('/activities/<rid>/checks/<kind>/<answer>', methods=['POST'])
def answer(rid, kind, answer):
    """One answer to one of the activity's findings (an id from its answers), then back to the page: to the To check card, or to the Changes
    card once something changed. 404 for a kind or answer there isn't, 409 when it isn't waiting for that answer."""
    db = get_db()
    m = checks.kind(kind)
    given = request.form.getlist('input')               # one value, or several (the uplift day's lifts ticked, beside an empty one)
    try:
        checks.answer(db, rid, whose.rider_id(), kind, answer, (given[0] if len(given) == 1 else given) if given else None)
    except LookupError:
        abort(404)
    except checks.NotWaiting as exc:
        abort(409, str(exc))
    except ValueError as exc:
        db.rollback()
        abort(409, str(exc))
    flash(m.DONE.get(answer, 'Done.'), 'success')
    return _back(rid, getattr(m, 'ANCHOR', {}).get(answer) or ('#checksCard' if answer == 'keep' else '#changesCard'))


@bp.route('/activities/<rid>/changes/<int:change_id>/undo', methods=['POST'])
def undo(rid, change_id):
    """Undo one change in the activity's history (services/checks.undo). 409 when it can't be: undone already, or a later change in the way."""
    db = get_db()
    try:
        checks.undo(db, rid, whose.rider_id(), change_id)
    except checks.NotWaiting as exc:
        abort(409, str(exc))
    flash('Undone.', 'success')
    return _back(rid, '#changesCard')
