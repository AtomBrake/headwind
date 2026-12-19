"""The app's home time zone: what "today" means for nutrition, goals, MQTT and run stats, and how a naive local time (what Garmin gives us) is
read. It is Settings.timeZone, or the server's own zone when that is blank. Installs from before the setting existed were set to Europe/London
when it was added (database.migrate_db), which is what every one of them had been using."""
import os
import time
from datetime import datetime, timezone
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError, available_timezones

_CACHE_SECONDS = 30
_cache = {}                 # DB path -> (read at, ZoneInfo)
_pinned = None              # set by a script working on a database outside the app (pin_from)


def server_zone_name():
    """The server's IANA zone name: $TZ, then where /etc/localtime points, then /etc/timezone. UTC when none of them says (a bare Docker
    container: set TZ there, or pick the zone in Settings)."""
    cands = [os.environ.get('TZ', '').lstrip(':')]
    try:
        real = os.path.realpath('/etc/localtime')
        if 'zoneinfo/' in real:
            cands.append(real.split('zoneinfo/', 1)[1])
    except OSError:
        pass
    try:
        with open('/etc/timezone', encoding='utf-8') as f:
            cands.append(f.read().strip())
    except OSError:
        pass
    for name in cands:
        if valid(name):
            return name
    return 'UTC'


def valid(name):
    if not name or name.startswith('/') or '..' in name:
        return False
    try:
        ZoneInfo(name)
        return True
    except (ZoneInfoNotFoundError, ValueError):
        return False


def names():
    """Every zone to offer in Settings, sorted."""
    return sorted(n for n in available_timezones() if '/' in n and not n.startswith(('Etc/', 'SystemV/', 'US/', 'posix/', 'right/'))) + ['UTC']


def _setting():
    from flask import current_app, has_app_context
    if not has_app_context():
        return None, None
    key = current_app.config.get('DATABASE')
    hit = _cache.get(key)
    if hit and time.monotonic() - hit[0] < _CACHE_SECONDS:
        return key, hit[1]
    from database import get_db
    try:
        row = get_db().execute('SELECT timeZone FROM Settings WHERE id=1').fetchone()
        name = row[0] if row else None
    except Exception:                                   # before the column exists (mid-migration)
        name = None
    z = ZoneInfo(name) if valid(name) else None
    _cache[key] = (time.monotonic(), z)
    return key, z


def zone():
    """The home zone as a ZoneInfo."""
    return _pinned or _setting()[1] or ZoneInfo(server_zone_name())


def zone_at(lat, lng, sport=None):
    """The time zone where a position is, as a ZoneInfo (tzfpy: an offline lookup, Etc/GMT±N at sea); the home zone when there's no position
    or no answer. An activity's local time is the clock where it happened: a ride in the Alps is at Paris time, whatever the home zone. Not a
    virtual one (`sport` 'VirtualRide', Strava's 'Virtual Ride', ...): Zwift's track is in Watopia or New York, the rider was at home."""
    if sport and 'virtual' in str(sport).lower():
        return zone()
    try:
        lat, lng = float(lat), float(lng)
    except (TypeError, ValueError):
        return zone()
    if not (-90 <= lat <= 90 and -180 <= lng <= 180) or (lat == 0 and lng == 0):      # 0,0: a GPS with no fix yet
        return zone()
    try:
        from tzfpy import get_tz
        found = get_tz(lng, lat)                         # longitude first
    except Exception:                                   # not installed, or a bad answer: never break an import over it
        return zone()
    return ZoneInfo(found) if valid(found) else zone()


def local_at(utc, lat, lng, sport=None):
    """A UTC instant (an aware datetime) as the naive local time string startDateLocal holds, at the clock where (lat, lng) is (zone_at)."""
    return utc.astimezone(zone_at(lat, lng, sport)).strftime('%Y-%m-%dT%H:%M:%S')


def local_and_zone(utc, lat, lng, sport=None):
    """(startDateLocal, timezone) for a UTC instant (an aware datetime): local_at's time and the IANA name of the zone it was read in, which
    Activity.timezone keeps so the local time can be worked out again."""
    z = zone_at(lat, lng, sport)
    return utc.astimezone(z).strftime('%Y-%m-%dT%H:%M:%S'), z.key


def zone_name(value):
    """The IANA name in a stored time zone, or None: 'Europe/Paris' as it is, and Strava's old API form '(GMT+01:00) Europe/Paris' (in rows
    moved from upstream) read for the name after the offset."""
    s = str(value or '').strip()
    if s.startswith('(') and ')' in s:
        s = s.split(')', 1)[1].strip()
    return s if valid(s) else None


def _utc(value):
    """A UTC start as an aware datetime: an ISO string ('Z', an offset, or naive meaning UTC) or a datetime. None when it isn't one."""
    if isinstance(value, datetime):
        dt = value
    else:
        try:
            dt = datetime.fromisoformat(str(value or '').strip().replace('Z', '+00:00'))
        except ValueError:
            return None
    return (dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)).astimezone(timezone.utc)


def zone_for(utc, local, lat=None, lng=None, sport=None, first=None):
    """The IANA name of the zone that turns an activity's UTC start into its saved local start (startDate, startDateLocal: strings or
    datetimes), for one whose zone wasn't kept: `first` (a name to try before the others), where it started (zone_at, for the sport and then
    without it, in case the sport has changed since), else the home zone. None when none of them gives that time, to the minute: a time
    someone moved by hand, or a device's own clock in a zone it doesn't say."""
    at = _utc(utc)
    if at is None or not local:
        return None
    want = str(local)[:16].replace(' ', 'T')
    seen = set()
    for z in ([ZoneInfo(first)] if valid(first) else []) + [zone_at(lat, lng, sport), zone_at(lat, lng), zone()]:
        if z.key in seen:
            continue
        seen.add(z.key)
        if at.astimezone(z).strftime('%Y-%m-%dT%H:%M') == want:
            return z.key
    return None


def fixed_zone(offset):
    """The IANA name of a fixed offset (a timedelta) from UTC: 'Etc/GMT-2' for +02:00 (the Etc names count the other way), 'UTC' for none.
    None for a part hour, which has no such name."""
    if offset is None:
        return None
    secs = int(offset.total_seconds())
    if secs % 3600:
        return None
    h = secs // 3600
    if h == 0:
        return 'UTC'
    name = f"Etc/GMT{'-' if h > 0 else '+'}{abs(h)}"
    return name if valid(name) else None


def of(row):
    """An activity's own zone as a ZoneInfo (its timezone column), or None when it has none kept: then work it out (zone_at), as before."""
    name = zone_name(row['timezone'] if 'timezone' in row.keys() else None)
    return ZoneInfo(name) if name else None


def away_label(row):
    """The short name of an activity's zone at its start ('CEST', or '+03' where the zone has no abbreviation), for showing beside its start
    time; None when it started in the home zone, or none was kept."""
    z = of(row)
    at = _utc(row['startDate']) if z and 'startDate' in row.keys() else None
    if not z or at is None:
        return None
    local = at.astimezone(z)
    home = at.astimezone(zone())
    if z.key == zone().key or (local.utcoffset() == home.utcoffset() and local.tzname() == home.tzname()):
        return None
    return local.tzname()


def pin_from(db):
    """For a script with its own sqlite connection (no Flask app): use that database's setting."""
    global _pinned
    try:
        row = db.execute('SELECT timeZone FROM Settings WHERE id=1').fetchone()
    except Exception:
        row = None
    _pinned = ZoneInfo(row[0]) if row and valid(row[0]) else None


def name():
    return zone().key


def now():
    return datetime.now(zone())


def today():
    return now().date()


def forget():
    """Call after saving Settings.timeZone, so the next read sees it."""
    _cache.clear()
