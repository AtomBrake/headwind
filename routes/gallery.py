"""The Gallery page: every photo and video of the athlete's activities, by month (services/gallery.py)."""
from itertools import groupby

from flask import Blueprint, current_app, render_template, request, url_for

from database import get_db
from services import gallery, photos, whose

bp = Blueprint('gallery', __name__)


def _tile(r):
    thumb = photos.thumb_of(r['filename'], current_app.config['DATABASE'])
    return {'url': url_for('activities.photo', name=r['filename']), 'thumb': thumb and url_for('activities.photo', name=thumb),
            'video': photos.is_video(r['filename']), 'caption': r['caption'] or '', 'activity_url': url_for('activities.detail', rid=r['activityId']),
            'name': r['name'] or r['sport'], 'start': r['start'], 'sport': r['sport']}


@bp.route('/gallery')
def index():
    """The page. With part=1, only the tiles from after= on, which static/js/gallery.js adds below the ones already there. The link to them is
    a plain one to the page itself, so it works without the script too."""
    g = gallery.Gallery(get_db(), whose.rider_id(), request.args)
    rows, after = g.page(request.args.get('after'))
    months = [(key, gallery.month_label(key), [_tile(r) for r in group]) for key, group in groupby(rows, key=lambda r: r['start'][:7])]
    more = url_for('gallery.index', after=after, **g.args()) if after else None
    if request.args.get('part'):
        return render_template('_gallery_months.html', months=months, more=more)
    n_photos, n_videos = g.counts()
    return render_template('gallery.html', g=g, months=months, more=more, n_photos=n_photos, n_videos=n_videos, show_choices=gallery.SHOW)
