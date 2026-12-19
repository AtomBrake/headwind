"""Portable date formatting. The glibc-only "no leading zero" strftime flag works on Linux/macOS but raises 'Invalid format string' on Windows,
so it must never be used (tests/test_portable.py enforces that): these helpers give the same UK-style output everywhere. Also the earliest
date an activity is taken to be real (EARLIEST_ACTIVITY)."""
from datetime import date as _date


def day_month(d):
    """15 May"""
    return f"{d.day} {d:%b}"


def day_month_year(d):
    """15 May 2026"""
    return f"{d.day} {d:%b %Y}"


# The earliest date an activity is taken to be real. Before it, a start is a device whose clock was wrong (an unset watch stamped a ride 1999;
# a reset one 1970): saved, but flagged (services/sanity), so the rider can give the real date. 2000 lets in the earliest GPS loggers and history
# typed in from before them. Also the start of "everything" for health days (Apple Health) and of Garmin's full check (garmin_changes).
EARLIEST_ACTIVITY = _date(2000, 1, 1)
# Garmin's health data (sleep, steps, HRV, ...) has nothing older: its "all of it" backfill starts here, not at EARLIEST_ACTIVITY
GARMIN_HEALTH_EARLIEST = _date(2005, 1, 1)
