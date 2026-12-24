"""A dated target on the weight graph: "72 kg by Christmas". One for the instance, as the goal weight is, in Settings.weightTargetKg,
weightTargetDate (YYYY-MM-DD) and weightTargetLabel (optional). It's only drawn and compared with the trend: the goal weight
(Settings.goalWeightKg, the projection's) and the calorie goal don't read it."""
from datetime import date

from database import query_db
from services.weight_trend import LB_PER_KG, MAX_SANE_KG, MIN_SANE_KG

MAX_LABEL = 40
EARLIEST = date(2000, 1, 1)      # before it, a year typed short (0026)
COLUMNS = (('weightTargetKg', 'REAL'), ('weightTargetDate', 'TEXT'), ('weightTargetLabel', 'TEXT'))


def clean(kg, day, label):
    """(kg, 'YYYY-MM-DD', label or None) as it's stored. Raises ValueError, with words for the page, for a weight or date that can't be one."""
    try:
        kg = float(kg)
    except (TypeError, ValueError):
        raise ValueError('Give the weight to aim for.') from None
    if not MIN_SANE_KG <= kg <= MAX_SANE_KG:                    # NaN isn't either
        raise ValueError(f'The weight must be between {MIN_SANE_KG} and {MAX_SANE_KG} kg.')
    try:
        d = date.fromisoformat(str(day or ''))
    except ValueError:
        raise ValueError('Give the date to reach it by.') from None
    if d < EARLIEST:
        raise ValueError(f'The date must be in {EARLIEST.year} or later.')
    return kg, d.isoformat(), ' '.join(str(label or '').split())[:MAX_LABEL].strip() or None


def ensure_schema(db):
    """The columns, and in a database from upstream's rewrite (0.8 onwards) its own dated target, which it kept in pounds: once, as the columns
    are made. Does not commit."""
    have = {r[1] for r in db.execute('PRAGMA table_info(Settings)').fetchall()}
    if 'weightTargetKg' in have:
        return
    for col, kind in COLUMNS:
        db.execute(f'ALTER TABLE Settings ADD COLUMN {col} {kind}')
    if not {'milestoneLb', 'milestoneDate', 'milestoneLabel'} <= have:
        return
    row = db.execute('SELECT milestoneLb, milestoneDate, milestoneLabel FROM Settings WHERE id=1').fetchone()
    if not row or not row[0]:
        return
    try:
        save(db, *clean(float(row[0]) / LB_PER_KG, row[1], row[2]))
    except ValueError:
        pass                                                    # half filled in, which upstream didn't draw either


def save(db, kg, day, label):
    """Does not commit. With None throughout, there's no target."""
    db.execute('UPDATE Settings SET weightTargetKg=?, weightTargetDate=?, weightTargetLabel=? WHERE id=1', [kg, day, label])


def load(trend, today):
    """The target for the Weight page and the phone, or None: kg, date and label; days_left, negative once the date has passed; and the trend
    ({date: kg}, services/weight_trend.compute_trend) it's held against, today's or the date's own once that has passed, with diffKg, how far
    the trend is above it (negative: below). Both None with no weigh-in by then."""
    s = query_db('SELECT weightTargetKg, weightTargetDate, weightTargetLabel FROM Settings WHERE id=1', one=True)
    if not s or not s['weightTargetKg'] or not s['weightTargetDate']:
        return None
    day = date.fromisoformat(s['weightTargetDate'])
    at = max((d for d in trend if d <= min(day, today)), default=None)
    kg = s['weightTargetKg']
    return {'kg': round(kg, 3), 'date': day.isoformat(), 'label': s['weightTargetLabel'], 'daysLeft': (day - today).days,
            'trendKg': round(trend[at], 2) if at else None, 'diffKg': round(trend[at] - kg, 2) if at else None}
