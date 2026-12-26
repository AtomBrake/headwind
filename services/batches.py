"""Many activities, a batch at a time: for chunk in batches.of(ids): read them, work out, write, db.commit(). The commit is what lets a page's save in
(services/startup_repairs.py), and whoever runs the work hears how far it has got (report())."""
import time
from contextvars import ContextVar

SIZE = 50                                   # the most in one batch
FIRST = 5
AIM_S = 0.5                                 # a page's save waits for one batch, on a slow server too
_report = ContextVar('batches_report', default=None)


def of(ids, size=SIZE):
    """ids in lists of at most `size`: a small one first, then as many as take about AIM_S here."""
    i, n = 0, min(FIRST, size)
    while i < len(ids):
        tell = _report.get()
        if tell and i:
            tell(i, len(ids))
        start = time.monotonic()
        yield ids[i:i + n]
        i += n
        n = max(1, min(size, 2 * n, int(n * AIM_S / max(time.monotonic() - start, 0.001))))


def each(db, items, size=SIZE):
    """items one at a time, committing after every batch of them, for work that is whole after each one: for act_id in batches.each(db, ids).
    What comes after the last batch is the caller's to commit."""
    items, first = list(items), True
    for chunk in of(items, size):
        if not first:
            db.commit()
        first = False
        yield from chunk


def report(fn):
    """fn(done, total) before each batch but the first, in this thread, until done(token)."""
    return _report.set(fn)


def done(token):
    _report.reset(token)
