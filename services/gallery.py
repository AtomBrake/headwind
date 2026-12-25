"""The gallery: every photo and video of the athlete's own activities (ActivityPhoto, services/photos.py), the newest activity first, in groups by
month. A photo is dated by its activity: many have no time of their own (a Strava export's never do). Within an activity they keep the order the
athlete gave them. Friends' photos aren't here: they stay on their Headwinds (services/friend_photos.py).

The filters come from the URL: sport= (a family of services/sports.TREE, such as run, or one sport, such as TrailRun), year= and show=photos or
show=videos. Any other value is no filter. It's read a page at a time, each from where the last ended (after=, the last one's place in the order)
and not by a count, so a photo added or deleted meanwhile neither repeats one nor skips one."""
from datetime import date

from services import sports
from services.sport_filter import COL_SQL

PAGE = 60
SHOW = (('', 'Photos and videos'), ('photos', 'Photos only'), ('videos', 'Videos only'))
_VIDEO = "p.filename LIKE '%.mp4'"
_START = "COALESCE(a.startDateLocal, '')"
_POSITION = 'COALESCE(p.position, 0)'
_SPORT = COL_SQL.format(col='a.sportType')
_FROM = 'FROM ActivityPhoto p JOIN Activity a ON a.id = p.activityId WHERE a.riderId = ?'


def cursor(row):
    """A row's place in the order, for after=."""
    return f"{row['start']}|{row['activityId']}|{row['position']}|{row['id']}"


def _place(text):
    """cursor()'s parts, or None for anything else."""
    try:
        start, rest = (text or '').split('|', 1)
        activity_id, position, pid = rest.rsplit('|', 2)
        return start, activity_id, int(position), int(pid)
    except ValueError:
        return None


class Gallery:
    def __init__(self, db, rider_id, args):
        self.db, self.rider_id = db, rider_id
        rows = db.execute(f'SELECT {_SPORT} AS sport, substr({_START}, 1, 4) AS year, COUNT(*) AS n {_FROM} GROUP BY 1, 2', [rider_id]).fetchall()
        self.any = bool(rows)
        self.tree = sports.tree({r['sport'] for r in rows})                     # only the sports with a photo
        self.years = sorted({r['year'] for r in rows if r['year'].isdigit()}, reverse=True)
        families = {f['key'] for f in self.tree}
        sport, year, show = args.get('sport') or '', args.get('year') or '', args.get('show') or ''
        self.sport = sport if sport in families or sport in {r['sport'] for r in rows} else ''
        self.year = year if year in self.years else ''
        self.show = show if show in dict(SHOW) else ''
        self._sports = [r['sport'] for r in rows if self.sport in (r['sport'], sports.family(r['sport']))] if self.sport else []

    def args(self):
        """The filters that are on, for links."""
        return {k: v for k, v in (('sport', self.sport), ('year', self.year), ('show', self.show)) if v}

    def sport_choices(self):
        """The sport filter's choices for the apps: [{group, choices: [{value, label}]}]. A family with one sport is a choice without a heading, and
        those come first, so that none looks like part of the family above it."""
        alone = [{'value': f['key'], 'label': f['label']} for f in self.tree if len(f['sports']) == 1]
        return ([{'group': '', 'choices': alone}] if alone else []) + [
            {'group': f['label'], 'choices': [{'value': f['key'], 'label': f"All {f['label'].lower()}"}] + [{'value': s, 'label': label} for s, label in f['sports']]}
            for f in self.tree if len(f['sports']) > 1]

    def _where(self):
        sql, params = '', []
        if self.sport:
            sql += f" AND {_SPORT} IN ({','.join('?' * len(self._sports))})"
            params += self._sports
        if self.year:
            sql += f' AND substr({_START}, 1, 4) = ?'
            params.append(self.year)
        if self.show:
            sql += f" AND {'' if self.show == 'videos' else 'NOT '}{_VIDEO}"
        return sql, params

    def counts(self):
        """(photos, videos) with the filters."""
        sql, params = self._where()
        r = self.db.execute(f'SELECT COUNT(*), COALESCE(SUM({_VIDEO}), 0) {_FROM}{sql}', [self.rider_id] + params).fetchone()
        return r[0] - r[1], r[1]

    def page(self, after=None, size=PAGE):
        """(rows, after): the next page from after= (the first without one), and the after= of the page that follows, None at the end."""
        sql, params = self._where()
        place = _place(after)
        if place:
            start, activity_id, position, pid = place
            sql += (f' AND (({_START}, a.id) < (?, ?) OR ({_START} = ? AND a.id = ? AND ({_POSITION}, p.id) > (?, ?)))')
            params += [start, activity_id, start, activity_id, position, pid]
        rows = self.db.execute(f'''SELECT p.id, p.filename, p.caption, {_POSITION} AS position, p.activityId, {_START} AS start, a.name, {_SPORT} AS sport
                                   {_FROM}{sql} ORDER BY {_START} DESC, a.id DESC, {_POSITION}, p.id LIMIT ?''',
                               [self.rider_id] + params + [size + 1]).fetchall()
        return rows[:size], cursor(rows[size - 1]) if len(rows) > size else None


def month_label(key):
    """'2026-10' as 'October 2026'."""
    try:
        return f"{date(int(key[:4]), int(key[5:7]), 1):%B %Y}"
    except ValueError:
        return 'No date'
