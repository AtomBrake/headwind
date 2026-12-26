"""Places in a challenge's standings (services/challenges.py, segment_race.py, trail.py), and who leads, worked out once for the pages, the API and
Home Assistant. Athletes who are level on every rule of the challenge share a place. A name never decides one: it only sets the order in which
athletes who share a place are listed. A row is a dict with at least name, me, value and, after give_places, place."""
from datetime import date
from itertools import groupby

from services.dates import day_month_year


def give_places(rows, key):
    """Sort rows by key (best first; rows already in order keep it where they are level) and give each its place: 1, 1, 3 for two level at the top."""
    rows.sort(key=key)
    for i, r in enumerate(rows):
        r['place'] = rows[i - 1]['place'] if i and key(rows[i - 1]) == key(r) else i + 1
    return rows


def groups(rows):
    """The rows by place: [[the one or more in first], [the next], ...]."""
    return [list(g) for _, g in groupby(rows, key=lambda r: r['place'])]


def names(rows, you='you'):
    """'Alex', 'you and Alex', 'you, Alex and Sam': the athlete here first."""
    out = [you if r['me'] else r['name'] or '?' for r in sorted(rows, key=lambda r: not r['me'])]
    return out[0] if len(out) == 1 else ', '.join(out[:-1]) + ' and ' + out[-1]


def mark_ties(rows):
    """Each row's `tied`: it shares its place, with something to show for it (nobody is tied on nothing). Returns the rows."""
    for g in groups(rows):
        for r in g:
            r['tied'] = len(g) > 1 and r['value'] > 0
    return rows


def lead(rows, by=None):
    """Who leads: {leader (the one name in first place; None when it is shared, or when nobody has anything), leaders (every name in first
    place), tied_with (the names that share the place of the athlete here), lead_line ('You lead', 'Sam leads · 60.1 mi', 'You are tied with
    Alex for first place', None when nobody has anything), lead_by (by, when one athlete leads), won_line (the same for a finished one: 'won by Sam', 'a tie between Sam and
    Alex')}. When those in first place reached the challenge's target (`reached`, a day), lead_line says so in place of their totals, which don't
    decide it: 'Sam reached the target first, on 12 Oct 2026'. by: what decided the first place between athletes with equal points ('total time'), or None."""
    top = [r for r in rows if r['place'] == 1 and r['value'] > 0]
    me = next((r for r in rows if r['me']), None)
    out = {'leader': top[0]['name'] if len(top) == 1 else None, 'leaders': [r['name'] for r in top],
           'tied_with': [r['name'] for r in rows if me and r['tied'] and not r['me'] and r['place'] == me['place']],
           'lead_line': None, 'lead_by': by if len(top) == 1 else None, 'won_line': None}
    if not top:
        return out
    on = f' on {by}' if by else ''
    reached = top[0].get('reached')
    if len(top) > 1:
        others = [r for r in top if not r['me']]
        out['lead_line'] = (f'You are tied with {names(others)} for first place' if len(others) < len(top) else
                            f'{names(top)} are tied for first place') + f" · {top[0]['fmt']}"
        out['won_line'] = f'a tie between {names(top)}'
    else:
        first = top[0]
        out['lead_line'] = f'You lead{on}' if first['me'] else f"{first['name']} leads{on} · {first['fmt']}"
        out['won_line'] = f"won by {first['name']}{on}"
    if reached:
        out['lead_line'] = f"{names(top, 'You')} reached the target first, on {day_month_year(date.fromisoformat(reached))}"
    return out
