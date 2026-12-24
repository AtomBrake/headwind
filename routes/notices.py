"""Not now on the notices bar (services/notices.py)."""
from flask import Blueprint, redirect, request

from database import get_db
from services import notices

bp = Blueprint('notices', __name__)


@bp.route('/notices/not-now', methods=['POST'])
def not_now():
    """Put a notice away: off the bar until more are waiting than the page it was pressed on said. Back to that page."""
    notices.put_away(get_db(), request.form.get('key') or '', request.form.get('left', type=int))
    back = request.form.get('next') or ''
    return redirect(back if back.startswith('/') and not back.startswith('//') and '\\' not in back else '/')
