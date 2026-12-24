"""The News page: what has happened lately, kept by services/news.py."""
from flask import Blueprint, abort, redirect, render_template, request, url_for

from database import get_db
from services import news

bp = Blueprint('news', __name__)


@bp.route('/news')
def index():
    """The last 90 days, newest first. Looking at the list marks nothing seen: opening an item does, or Dismiss."""
    rows = news.listing(get_db())
    return render_template('news.html', news=rows, unseen=sum(r['seenAt'] is None for r in rows), days=news.KEEP_DAYS)


@bp.route('/news/<int:nid>')
def open_item(nid):
    """An item's link: marks it seen, then goes to the page it's about."""
    page = news.open_item(get_db(), nid)
    if page is None:
        abort(404)
    return redirect(page)


@bp.route('/news/dismiss', methods=['POST'])
def dismiss():
    """Everything seen, up to the newest item the page showed (`upto`), then back to `next`, a path here, or the News page."""
    news.dismiss(get_db(), request.form.get('upto', type=int))
    nxt = request.form.get('next') or ''
    return redirect(nxt if nxt.startswith('/') and not nxt.startswith('//') and '\\' not in nxt else url_for('news.index'))
