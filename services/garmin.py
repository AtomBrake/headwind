import logging
import contextlib
import io
import json
import secrets
import time
import zipfile
from datetime import date, timedelta
from pathlib import Path

# The types the sync left out until 2026-10-25 (no GPS, it thought them not worth having). Full re-sync brings in the ones it passed over: they were
# never here, so none of them can have been deleted (services/garmin_changes._left_behind).
ONCE_SKIPPED = {
    'strength_training', 'yoga', 'fitness_equipment', 'elliptical',
    'stair_climbing', 'indoor_rowing', 'pilates', 'barre', 'floor_climbing',
    'breathwork', 'meditation',
}


def garmin_sport(type_key):
    """Garmin's activity type (`typeKey`, e.g. 'mountain_biking', 'lap_swimming', 'treadmill_running') -> our sport. Rides are Ride / VirtualRide /
    EBikeRide (an e-bike ride races other e-bike rides for segment PRs: services/sports.segment_class);
    everything else is saved as a workout under its own sport. Anything not recognised is 'Other', never a ride: a ride that is really a
    swim breaks the ride totals and the sanity checks."""
    from services.sports import from_type
    return from_type(type_key)                                # the same rules as a file's own sport (services/parser._map_sport)


import os as _os
from services import jobs
from services.dates import GARMIN_HEALTH_EARLIEST
from services import streams as _streams

log = logging.getLogger(__name__)

TOKEN_DIR = Path(_os.environ['HEADWIND_TOKEN_DIR']) if _os.environ.get('HEADWIND_TOKEN_DIR') else Path(__file__).parent.parent / '.garmin_tokens'

# In-memory holding pen for logins paused on an MFA challenge. Keyed by a random
# token handed to the browser; the value is the *live* Garmin client object,
# because the installed garminconnect library stores MFA-pending state on the
# client instance itself (see resume_login below), with a curl_cffi session,
# rather than in anything serializable — there is no token we could stash in
# the DB and hand to a fresh client on the next request. So both steps run in
# the worker (the jobs below), one process however many serve pages.
_PENDING_MFA = {}
_MFA_TTL_SECS = 300  # Garmin's own SMS/email codes expire on a similar timescale


def _prune_pending():
    now = time.time()
    for tok in [t for t, (_, exp, _e) in _PENDING_MFA.items() if exp < now]:
        _PENDING_MFA.pop(tok, None)


TOKEN_FILE = 'garmin_tokens.json'     # what garminconnect writes in TOKEN_DIR (client/tokens.py token_file_path), 0600 in a 0700 folder
SIGN_IN_AGAIN = 'The Garmin sign-in has expired. Sign in again in Settings → Garmin.'


class SignInNeeded(RuntimeError):
    """Garmin no longer accepts the saved sign-in (or there isn't one). Only signing in again on the Settings page fixes it."""


def signed_in():
    return (TOKEN_DIR / TOKEN_FILE).is_file()


def connected(s):
    """Garmin is set up, given a Settings row with garminEmail and garminPassword: signed in (tokens saved), or an install from before the
    password stopped being kept, which still has it until _client() swaps it for tokens on its first run."""
    return bool(s and s['garminEmail'] and (signed_in() or s['garminPassword']))


def forget_tokens():
    """Sign out here: delete the token file (and garth's from before garminconnect 0.3), leaving TOKEN_DIR, which is a Docker volume."""
    for name in (TOKEN_FILE, 'oauth1_token.json', 'oauth2_token.json'):
        with contextlib.suppress(FileNotFoundError):
            (TOKEN_DIR / name).unlink()


def _sealed(api):
    """`api` (a garminconnect.Garmin) with its token file kept encrypted by the database's secrets key (services/vault.py), so a copy of
    TOKEN_DIR without the data folder gives no way into the Garmin account. garminconnect reads the file through client.loads() and writes it
    (at sign-in and after each refresh) through client.dumps(), so these two are wrapped. A file from before, still plain JSON, reads as it is
    and is written encrypted the next time; one this server's key can't open fails to load, so Garmin asks to sign in again."""
    from services import vault
    client = api.client
    dumps, loads = client.dumps, client.loads

    def _loads(text):
        opened = vault.unseal(text.strip())
        if opened is None:
            raise ValueError('the Garmin token file is encrypted with a key this server does not have')
        loads(opened)
    client.dumps = lambda: vault.seal(dumps())
    client.loads = _loads
    return api


def _plain_tokens():
    """The token file is there and still plain JSON (from before it was encrypted)."""
    from services import vault
    try:
        with open(TOKEN_DIR / TOKEN_FILE, encoding='utf-8') as f:
            return not f.read(len(vault.PREFIX)).startswith(vault.PREFIX)
    except OSError:
        return False


def _client():
    """Garmin, signed in with the saved tokens, which renew themselves (garminconnect refreshes them and writes them back). The password is never
    kept: when Garmin stops accepting the tokens, raises SignInNeeded and sets Settings.garminSignInNeeded for the Settings and Status and logs pages; the
    next run that works clears it, so a passing fault at Garmin doesn't need a sign-in. An install from before this still has the password once:
    it signs in with it if the tokens don't work, and it's deleted as soon as there are tokens, or when Garmin turns it down."""
    from garminconnect import Garmin, GarminConnectAuthenticationError
    from database import get_db

    db = get_db()
    s = db.execute('SELECT garminEmail, garminPassword, garminSignInNeeded FROM Settings WHERE id=1').fetchone()
    old_pw = s['garminPassword'] if s else None
    TOKEN_DIR.mkdir(exist_ok=True)
    api = _sealed(Garmin(email=s['garminEmail'] if old_pw else None, password=old_pw or None))
    try:
        api.login(tokenstore=str(TOKEN_DIR))
    except GarminConnectAuthenticationError as e:
        from datetime import datetime, timezone
        log.warning('Garmin turned down the saved sign-in: %s', e)
        db.execute('UPDATE Settings SET garminSignInNeeded=COALESCE(garminSignInNeeded, ?), garminPassword=NULL WHERE id=1',
                   [datetime.now(timezone.utc).isoformat(timespec='seconds')])
        db.commit()
        raise SignInNeeded(SIGN_IN_AGAIN) from e
    if s and (old_pw or s['garminSignInNeeded']):
        db.execute('UPDATE Settings SET garminPassword=NULL, garminSignInNeeded=NULL WHERE id=1')
        db.commit()
    if _plain_tokens():
        api.client.dump(str(TOKEN_DIR))           # encrypted now
    return api


def start_login(email, password):
    """
    First step of interactive first-time Garmin auth (setup wizard / Settings). The password is used for this sign-in and never saved.
    Returns {'ok': True} once tokens are cached and ready for _client() to use,
    or {'ok': False, 'needs_mfa': True, 'token': ...} when Garmin wants a code —
    pass that token + the code to complete_mfa() within 5 minutes.
    Raises garminconnect's GarminConnectAuthenticationError / …TooManyRequestsError
    / …ConnectionError on real failures — callers should catch and show str(e).
    """
    from garminconnect import Garmin

    TOKEN_DIR.mkdir(exist_ok=True)
    _prune_pending()

    # Deliberately no tokenstore= here: login()'s tokenstore path loads and trusts
    # whatever tokens already exist on disk, silently ignoring the password we were
    # just given (that's fine for the routine _client() background-sync path, but
    # this function's whole job is to actually check the credentials someone just
    # typed — otherwise a wrong password, or stale tokens from a previous account,
    # would come back as a false "connected").
    api = _sealed(Garmin(email=email, password=password, return_on_mfa=True))
    status, _ = api.login()
    if status == 'needs_mfa':
        token = secrets.token_urlsafe(16)
        _PENDING_MFA[token] = (api, time.time() + _MFA_TTL_SECS, email)
        return {'ok': False, 'needs_mfa': True, 'token': token}

    # return_on_mfa=True makes the library skip its own post-login token dump
    # even on a clean, no-MFA success — do it ourselves so _client() finds it next time.
    # Not suppressed: the tokens are all that's kept, so failing to save them is a failed sign-in.
    api.client.dump(str(TOKEN_DIR))
    return {'ok': True}


def complete_mfa(token, code):
    """
    Second step: finishes a login start_login() paused on 'needs_mfa'.
    Returns {'ok': True, 'email': the account it signed in to} on success. Raises the same garminconnect exceptions
    as start_login() on a wrong/expired code (str(e) is safe to show the user) —
    a wrong code leaves the pending entry in place so the same live session can
    be retried with a corrected code, rather than forcing a whole new login attempt.
    """
    _prune_pending()
    entry = _PENDING_MFA.get(token)
    if not entry:
        from garminconnect import GarminConnectAuthenticationError
        raise GarminConnectAuthenticationError(
            'That code has expired. Connect Garmin again and enter the new code.'
        )
    api, _, email = entry
    api.resume_login(None, code)  # raises on a wrong code; entry stays pending for a retry
    _PENDING_MFA.pop(token, None)
    api.client.dump(str(TOKEN_DIR))
    return {'ok': True, 'email': email}


@jobs.handler('garmin_sign_in', quick=True)
def _sign_in_job(job):
    """start_login, in the worker (routes/garmin.py waits for it). The password came sealed, for this alone: it's gone from the job before
    Garmin is asked."""
    from database import get_db
    from services import vault
    db = get_db()
    db.execute("UPDATE Job SET args='{}' WHERE id=?", [job['id']])
    db.commit()
    result = start_login(job['args']['email'], vault.unseal(job['args']['password']) or '')
    jobs.progress(db, job['id'], result=result)


@jobs.handler('garmin_mfa', quick=True)
def _mfa_job(job):
    """complete_mfa, in the worker, which holds the login _sign_in_job left waiting for the code."""
    from database import get_db
    db = get_db()
    db.execute("UPDATE Job SET args='{}' WHERE id=?", [job['id']])
    db.commit()
    jobs.progress(db, job['id'], result=complete_mfa(job['args']['token'], job['args']['code']))


def _parse_rhr(stats):
    try:
        return int(stats.get('restingHeartRate') or 0) or None
    except Exception:
        return None


def _parse_hrv(hrv_data):
    try:
        summary = hrv_data.get('hrvSummary') or {}
        last_night = summary.get('lastNight')
        status     = summary.get('status') or ''
        balanced   = 1 if 'BALANCED' in status.upper() else 0
        return (int(last_night) if last_night else None, balanced)
    except Exception:
        return (None, 0)


SLEEP_STAGES = {'sleepDeep': 'deepSleepSeconds', 'sleepRem': 'remSleepSeconds', 'sleepLight': 'lightSleepSeconds', 'sleepAwake': 'awakeSleepSeconds'}


def _parse_sleep(sleep_data):
    """(hours asleep, sleep score, {stage column: hours}). A night without stages (an older watch, or sleep entered by hand) has none."""
    try:
        dto   = sleep_data.get('dailySleepDTO') or {}
        secs  = dto.get('sleepTimeSeconds') or 0
        hours = round(secs / 3600, 1) if secs else None
        score_obj = (dto.get('sleepScores') or {}).get('overall') or {}
        score = score_obj.get('value')
        stages = {col: round(dto[key] / 3600, 2) for col, key in SLEEP_STAGES.items() if isinstance(dto.get(key), (int, float))}
        if not any(stages.get(c) for c in ('sleepDeep', 'sleepRem', 'sleepLight')):
            stages = {}
        return (hours, int(score) if score is not None else None, stages)
    except Exception:
        return (None, None, {})


def _parse_night_vitals(sleep_data):
    """{column: value} of the vitals in the same answer as the night's sleep: breathing rate, blood oxygen and the skin temperature's difference
    from the usual one. Which of them there are depends on the watch and its settings."""
    data = sleep_data if isinstance(sleep_data, dict) else {}
    dto = data.get('dailySleepDTO') or {}
    out = {}
    for col, value, lo, hi in (('sleepRespiration', dto.get('averageRespirationValue'), 5, 40), ('sleepSpo2', dto.get('averageSpO2Value'), 70, 100),
                               ('sleepTempDelta', data.get('avgSkinTempDeviationC'), -5, 5)):
        if isinstance(value, (int, float)) and not isinstance(value, bool) and lo <= value <= hi:
            out[col] = round(float(value), 2)
    return out


NIGHT_VITALS = ('sleepRespiration', 'sleepSpo2', 'sleepTempDelta')


def _parse_body_battery(bb_data):
    try:
        if not bb_data:
            return None
        charged = bb_data[-1].get('charged') if isinstance(bb_data, list) else None
        return int(charged) if charged is not None else None
    except Exception:
        return None


def _parse_steps(steps_data):
    try:
        if not steps_data:
            return None
        total = sum(x.get('steps', 0) or 0 for x in steps_data)
        return int(total) if total > 0 else None
    except Exception:
        return None


def _parse_stress(stress_data):
    try:
        val = (stress_data or {}).get('avgStressLevel')
        # Garmin returns -1 when there's no data
        if val is None or val < 0:
            return None
        return int(val)
    except Exception:
        return None


def _parse_calories(stats):
    try:
        total  = stats.get('totalKilocalories')
        active = stats.get('activeKilocalories')
        return (
            int(total)  if total  and total  > 0 else None,
            int(active) if active and active > 0 else None,
        )
    except Exception:
        return None, None


def _parse_weigh_ins(data):
    """{'YYYY-MM-DD': (kg, sourceType)} from get_weigh_ins(): each day's last weigh-in (Garmin stores grams).
    sourceType is Garmin's word for where it came from (MANUAL when typed into Connect), or None if absent."""
    from services.weight_trend import MIN_SANE_KG, MAX_SANE_KG
    days = {}
    for s in (data or {}).get('dailyWeightSummaries') or []:
        try:
            entries = [w for w in (s.get('allWeightMetrics') or []) if w.get('weight')]
            last = max(entries, key=lambda w: w.get('timestampGMT') or w.get('date') or 0) if entries else s.get('latestWeight')
            day = s.get('summaryDate') or (last or {}).get('calendarDate')
            if not last or not last.get('weight') or not day:
                continue
            kg = round(float(last['weight']) / 1000, 2)
            if MIN_SANE_KG <= kg <= MAX_SANE_KG:
                days[day[:10]] = (kg, last.get('sourceType') or None)
        except Exception:
            continue
    return days


def _sync_weigh_ins(api, db, rider_id, start, end):
    """Upsert Garmin weigh-ins into WeightLog. Only rows Garmin wrote are updated: a manual entry
    (or another scale's, e.g. Home Assistant) for the same day is left alone.
    Returns (days Garmin had a weigh-in, rows changed)."""
    found = _parse_weigh_ins(api.get_weigh_ins(start, end))
    changed = 0
    for day, (kg, kind) in found.items():
        existing = db.execute('SELECT id, weightKg, source, sourceDetail FROM WeightLog WHERE riderId=? AND logDate=?',
                              [rider_id, day]).fetchone()
        if not existing:
            db.execute("INSERT INTO WeightLog (riderId, logDate, weightKg, source, sourceDetail) VALUES (?,?,?,'garmin',?)",
                       [rider_id, day, kg, kind])
            changed += 1
        elif existing['source'] == 'garmin' and (abs(existing['weightKg'] - kg) > 0.001 or existing['sourceDetail'] != kind):
            db.execute('UPDATE WeightLog SET weightKg=?, sourceDetail=? WHERE id=?', [kg, kind, existing['id']])
            changed += 1
    return len(found), changed


def fetch_ride_hr(api, start_utc_iso, elapsed_secs, time_stream=None):
    """
    Pull minute-by-minute HR from Garmin for the ride's time window.
    Checks GarminDaily.hrStream first (already synced locally), falls back to live API.
    If time_stream (list of elapsed seconds from Strava) is provided, interpolates
    HR values onto it so the chart aligns with distance/speed.
    Returns {'avg': int, 'max': int, 'stream_data': [bpm, ...]} or None.
    """
    import bisect
    from datetime import datetime, timezone

    start_dt = datetime.fromisoformat(start_utc_iso.replace('Z', '+00:00'))
    start_ms = int(start_dt.timestamp() * 1000)
    end_ms   = start_ms + int(elapsed_secs) * 1000
    date_str = start_dt.strftime('%Y-%m-%d')

    # Prefer locally-stored hrStream from GarminDaily (already synced, no extra API call)
    raw = []
    try:
        from database import query_db
        row = query_db('SELECT hrStream FROM GarminDaily WHERE date=?', [date_str], one=True)
        if row and row['hrStream']:
            raw = json.loads(row['hrStream'])
    except Exception:
        log.debug('Reading the stored Garmin HR day failed', exc_info=True)

    # Fall back to live API if local data is absent
    if not raw:
        hr_data = api.get_heart_rates(date_str)
        raw     = hr_data.get('heartRateValues') or []

    # Ride-only pairs for avg/max
    ride_pairs = [(ts, bpm) for ts, bpm in raw if bpm is not None and start_ms <= ts <= end_ms]
    if not ride_pairs:
        return None

    bpms = [bpm for _, bpm in ride_pairs]
    avg  = round(sum(bpms) / len(bpms))
    peak = max(bpms)

    if time_stream:
        # Include up to 5 min before start so interpolation has a proper anchor
        # at elapsed=0 rather than snapping to the first in-window Garmin point.
        buffer_ms = 5 * 60 * 1000
        interp_pairs = [(ts, bpm) for ts, bpm in raw
                        if bpm is not None and (start_ms - buffer_ms) <= ts <= end_ms]
        timestamps = [ts for ts, _ in interp_pairs]
        hr_vals    = [bpm for _, bpm in interp_pairs]
        stream_data = []
        for elapsed in time_stream:
            t   = start_ms + elapsed * 1000
            idx = bisect.bisect_left(timestamps, t)
            if idx == 0:
                stream_data.append(hr_vals[0])
            elif idx >= len(timestamps):
                stream_data.append(hr_vals[-1])
            else:
                t0, t1 = timestamps[idx - 1], timestamps[idx]
                v0, v1 = hr_vals[idx - 1], hr_vals[idx]
                frac = (t - t0) / (t1 - t0) if t1 > t0 else 0
                stream_data.append(round(v0 + frac * (v1 - v0)))
    else:
        stream_data = bpms

    return {'avg': avg, 'max': peak, 'stream_data': stream_data}


def _is_rate_limit(e):
    return type(e).__name__ == 'GarminConnectTooManyRequestsError' or '429' in str(e)


def sync_error(e):
    """What a sync started from a page shows when it failed with e (logged by the caller): what to do when that's known, else the log id."""
    from services import logs
    if isinstance(e, SignInNeeded):
        return str(e)
    if _is_rate_limit(e):
        return 'Garmin limits the number of requests at this time. Try again later.'
    return logs.failed('Garmin sync failed')


class _Calls:
    """Makes Garmin calls for a run of days. An ordinary failure comes back as None, so one missing metric doesn't lose
    the rest of the day. With raise_rate_limit a rate limit is raised instead, so the history backfill can stop and resume
    later. `ok` counts the calls that answered, so a total outage isn't mistaken for days with no data."""

    def __init__(self, raise_rate_limit=False):
        self.raise_rate_limit, self.ok = raise_rate_limit, 0

    def __call__(self, fn, *args):
        try:
            r = fn(*args)
        except Exception as e:
            if self.raise_rate_limit and _is_rate_limit(e):
                raise
            return None
        self.ok += 1
        return r


def _fetch_day(call, api, d):
    """One day's Garmin daily metrics as a dict (any value may be None)."""
    stats = call(api.get_stats, d)
    total_cal, active_cal = _parse_calories(stats)
    hrv, balanced = _parse_hrv(call(api.get_hrv_data, d))
    sleep_data = call(api.get_sleep_data, d)
    sleep_hrs, sleep_score, stages = _parse_sleep(sleep_data)
    vitals = _parse_night_vitals(sleep_data)

    bb_data = call(api.get_body_battery, d, d)
    bb_stream = []
    try:
        if isinstance(bb_data, list):
            for item in bb_data:
                for pair in (item.get('bodyBatteryValuesArray') or []):
                    if isinstance(pair, (list, tuple)) and len(pair) >= 2 and pair[1] is not None:
                        bb_stream.append([int(pair[0]), int(pair[1])])
    except Exception:
        bb_stream = []

    hr_raw = call(api.get_heart_rates, d)
    try:
        hr_stream = [[int(ts), int(bpm)] for ts, bpm in ((hr_raw or {}).get('heartRateValues') or []) if bpm is not None]
    except Exception:
        hr_stream = []

    return {
        'restingHR': _parse_rhr(stats), 'hrv': hrv, 'hrvBalanced': balanced,
        'sleepHours': sleep_hrs, 'sleepScore': sleep_score,
        **{col: stages.get(col) for col in SLEEP_STAGES},
        **{col: vitals.get(col) for col in NIGHT_VITALS},
        'bodyBattery': _parse_body_battery(bb_data),
        'steps': _parse_steps(call(api.get_steps_data, d)),
        'stressScore': _parse_stress(call(api.get_stress_data, d)),
        'hrStream': json.dumps(hr_stream) if hr_stream else None,
        'bodyBatteryStream': json.dumps(bb_stream) if bb_stream else None,
        'totalCalories': total_cal, 'activeCalories': active_cal,
    }


def _day_has_data(m):
    return any(v is not None for k, v in m.items() if k != 'hrvBalanced')


def _save_day(db, d, m):
    """Upsert one day into GarminDaily; a value Garmin didn't return never blanks one already stored."""
    from services.calorie_adjust import apply as _kcal_apply
    total_cal, active_cal = m['totalCalories'], m['activeCalories']
    total_adj = int(round(_kcal_apply(total_cal))) if total_cal is not None else None     # global burn adjustment (raw kept alongside)
    active_adj = int(round(_kcal_apply(active_cal))) if active_cal is not None else None
    db.execute('''
        INSERT INTO GarminDaily (date, restingHR, hrv, hrvBalanced, sleepHours, sleepScore, bodyBattery, steps, stressScore, hrStream, bodyBatteryStream, totalCalories, activeCalories, totalCaloriesRaw, activeCaloriesRaw,
                                 sleepDeep, sleepRem, sleepLight, sleepAwake, sleepRespiration, sleepSpo2, sleepTempDelta)
        VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
        ON CONFLICT(date) DO UPDATE SET
            restingHR           = COALESCE(excluded.restingHR,          restingHR),
            hrv                 = COALESCE(excluded.hrv,                hrv),
            hrvBalanced         = excluded.hrvBalanced,
            sleepHours          = COALESCE(excluded.sleepHours,         sleepHours),
            sleepScore          = COALESCE(excluded.sleepScore,         sleepScore),
            bodyBattery         = COALESCE(excluded.bodyBattery,        bodyBattery),
            steps               = COALESCE(excluded.steps,              steps),
            stressScore         = COALESCE(excluded.stressScore,        stressScore),
            hrStream            = COALESCE(excluded.hrStream,           hrStream),
            bodyBatteryStream   = COALESCE(excluded.bodyBatteryStream,  bodyBatteryStream),
            totalCalories       = COALESCE(excluded.totalCalories,      totalCalories),
            activeCalories      = COALESCE(excluded.activeCalories,     activeCalories),
            totalCaloriesRaw    = COALESCE(excluded.totalCaloriesRaw,   totalCaloriesRaw),
            activeCaloriesRaw   = COALESCE(excluded.activeCaloriesRaw,  activeCaloriesRaw),
            sleepDeep           = COALESCE(excluded.sleepDeep,          sleepDeep),
            sleepRem            = COALESCE(excluded.sleepRem,           sleepRem),
            sleepLight          = COALESCE(excluded.sleepLight,         sleepLight),
            sleepAwake          = COALESCE(excluded.sleepAwake,         sleepAwake),
            sleepRespiration    = COALESCE(excluded.sleepRespiration,   sleepRespiration),
            sleepSpo2           = COALESCE(excluded.sleepSpo2,          sleepSpo2),
            sleepTempDelta      = COALESCE(excluded.sleepTempDelta,     sleepTempDelta)
    ''', [d, m['restingHR'], m['hrv'], m['hrvBalanced'], m['sleepHours'], m['sleepScore'], m['bodyBattery'], m['steps'], m['stressScore'],
          m['hrStream'], m['bodyBatteryStream'], total_adj, active_adj, total_cal, active_cal,
          *(m.get(col) for col in (*SLEEP_STAGES, *NIGHT_VITALS))])


def _push_weights():
    try:
        from services.mqtt import push_update_nutrition
        push_update_nutrition()   # the weight-trend sensors changed
    except Exception:
        log.warning('Home Assistant nutrition update after Garmin weigh-ins failed', exc_info=True)


def health_days(prev_upload, new_upload, last_sweep, now=None):
    """How many days (today back) the regular sync reads Garmin's daily metrics for: seven calls a day. The watch's data only reaches Garmin
    when it uploads (Settings.garminDeviceSync, the last upload a sync was done for), so with no upload since there is nothing new, and after one,
    the days since the one before. Once a day all HISTORY_RECENT, which also catches what that misses (a second device, Garmin's own late
    recalculation). Returns (days, is the daily sweep)."""
    from datetime import datetime, timezone
    now = now or datetime.now(timezone.utc)
    def when(v):
        try:
            t = datetime.fromisoformat(str(v).replace('Z', '+00:00'))
            return t if t.tzinfo else t.replace(tzinfo=timezone.utc)
        except (TypeError, ValueError):
            return None
    sweep = when(last_sweep)
    if sweep is None or (now - sweep).total_seconds() >= 23.5 * 3600:      # a little under a day, so a 30 minute interval doesn't drift past it
        return HISTORY_RECENT, True
    new, prev = when(new_upload), when(prev_upload)
    if new is None:
        return 2, False                                  # couldn't tell: today and yesterday
    if prev is not None and new <= prev:
        return 0, False                                  # nothing uploaded since the last sync
    if prev is None:
        return HISTORY_RECENT, False
    return max(2, min(HISTORY_RECENT, (now.date() - prev.date()).days + 2)), False


def device_upload(api):
    """When the watch last uploaded to Garmin's cloud (ISO, UTC), or None."""
    from datetime import datetime, timezone
    try:
        up = api.get_device_last_used().get('lastUsedDeviceUploadTime')
        return datetime.fromtimestamp(up / 1000, tz=timezone.utc).isoformat(timespec='seconds') if up else None
    except Exception:
        return None


def health_reads(rider_id):
    """(daily, weigh_ins): whether the sync reads Garmin's daily figures and the weigh-ins, from rider_id's feature switches
    (services/features.py). The daily figures (GarminDaily) feed Recovery, Steps and Nutrition's calorie burn, so they're read while any of
    those is on; the weigh-ins feed Weight and Nutrition's calorie goals. Health off turns all of them off, so neither is read. No rider yet:
    both, as before there were switches."""
    if rider_id is None:
        return True, True
    from services import features
    return features.any_on(('recovery', 'steps', 'nutrition'), rider_id), features.any_on(('weight', 'nutrition'), rider_id)


def sync_garmin(rider_id, days=7, api=None, strict=False):
    """Fetch the last `days` days of Garmin daily metrics and upsert into GarminDaily. Weigh-ins (a scale uploads by itself, not through the
    watch) are read for at least the last two days, into rider_id's weights. `api`: a client already logged in. `strict`: raise when Garmin answered none of the
    daily-metric calls (an outage), instead of passing it off as days with no data. Either is skipped when the rider's switches don't need it
    (health_reads). Returns the days of daily figures read: 0 when they're switched off."""
    from database import get_db

    daily, weigh_ins = health_reads(rider_id)
    if not daily:
        days = 0
    if not daily and not weigh_ins:
        return 0
    api = api or _client()
    db  = get_db()
    call = _Calls()

    today = date.today()
    for i in range(days):
        d = (today - timedelta(days=i)).isoformat()
        _save_day(db, d, _fetch_day(call, api, d))
        db.commit()                                     # a day at a time: no write held open across the next day's calls
    if strict and days and not call.ok:
        raise RuntimeError('Garmin answered none of the daily-metric calls')

    # Weigh-ins (Index scale or typed into Garmin Connect) feed the Nutrition weight trend
    weights = 0
    if rider_id is not None and weigh_ins:
        try:
            _, weights = _sync_weigh_ins(api, db, rider_id, (today - timedelta(days=max(days, 2) - 1)).isoformat(), today.isoformat())
        except Exception as e:
            import logging
            logging.getLogger(__name__).warning('Garmin weigh-in sync failed: %s', e)

    db.commit()
    if weights:
        _push_weights()
    return days


# ── First-run health history ─────────────────────────────────────────────
# When Garmin is first connected the rider is asked how far back to pull health history (default: all of it).
# The regular sync covers the last HISTORY_RECENT days; backfill_history() walks back from there in windows of
# HISTORY_WINDOW days, saving its place after each one so a restart, a rate limit or an outage just resumes.

HISTORY_RECENT = 14
HISTORY_WINDOW = 28            # get_daily_steps answers up to 28 days in one request
HISTORY_FLOOR = GARMIN_HEALTH_EARLIEST    # Garmin's health data has nothing older
HISTORY_EMPTY_STOP = 13        # 'all' stops after ~a year of windows with no steps and no weigh-ins
HISTORY_RETRY_MINS = 60        # wait after a rate limit or outage
HISTORY_WAKE = jobs.Wake('garmin_history')   # set to start the backfill now instead of at its next check (from a page: the worker runs it)
SYNC_WAKE = jobs.Wake('garmin_sync')         # set to run the regular Garmin sync now instead of after its interval (the Status and logs page's "Sync now")


def history_from(choice, today=None):
    """The first-run answer ('all', 'none' or a number of days back) as Settings.garminHistoryFrom."""
    if choice in ('all', 'none'):
        return choice
    days = int(choice)
    if days <= HISTORY_RECENT:
        return 'none'
    return ((today or date.today()) - timedelta(days=days)).isoformat()


def _days_with_steps(steps):
    """Dates get_daily_steps() shows any steps on, or None when the answer can't be read (then every day is fetched)."""
    if not isinstance(steps, list) or any(not isinstance(x, dict) or 'calendarDate' not in x for x in steps):
        return None
    return {x['calendarDate'][:10] for x in steps if (x.get('totalSteps') or 0) > 0}


def _history_status(db, **cols):
    sets = ', '.join(f'{k}=?' for k in cols)
    db.execute(f'UPDATE Settings SET {sets} WHERE id=1', list(cols.values()))
    db.commit()


def backfill_history(rider_id, today=None, pause=0.5):
    """Pull older Garmin health history (daily metrics and weigh-ins, the weigh-ins into rider_id's) back to Settings.garminHistoryFrom, newest first.
    Days already stored are skipped, and only days get_daily_steps() shows activity on get the full set of calls.
    Returns the status line it saved, or None when there was nothing to do."""
    import logging
    from datetime import datetime, timezone
    from database import get_db

    log = logging.getLogger(__name__)
    db = get_db()
    s = db.execute('SELECT garminHistoryFrom, garminHistoryCursor, garminHistoryDone FROM Settings WHERE id=1').fetchone()
    if not s or not s['garminHistoryFrom'] or s['garminHistoryDone']:
        return None
    target = s['garminHistoryFrom']
    if target == 'none':
        msg = 'Headwind syncs only the recent days, because you did not ask for older history.'
        _history_status(db, garminHistoryDone=1, garminHistoryStatus=msg)
        return msg

    today = today or date.today()
    floor = HISTORY_FLOOR if target == 'all' else max(date.fromisoformat(target), HISTORY_FLOOR)
    cursor = date.fromisoformat(s['garminHistoryCursor']) if s['garminHistoryCursor'] else today - timedelta(days=HISTORY_RECENT - 1)
    call = _Calls(raise_rate_limit=True)
    empty_run, weights = 0, 0

    def retry_later(why):
        at = datetime.now(timezone.utc) + timedelta(minutes=HISTORY_RETRY_MINS)
        msg = f'{why} Headwind will continue from {cursor:%d %b %Y} at {at.astimezone():%H:%M}.'
        _history_status(db, garminHistoryRetryAt=at.isoformat(timespec='seconds'), garminHistoryStatus=msg)
        return msg

    try:
        api = _client()
        while cursor > floor:
            end = cursor - timedelta(days=1)
            start = max(end - timedelta(days=HISTORY_WINDOW - 1), floor)
            call.ok = 0
            found = 0
            active = _days_with_steps(call(api.get_daily_steps, start.isoformat(), end.isoformat()))
            if rider_id is not None:
                w = call(_sync_weigh_ins, api, db, rider_id, start.isoformat(), end.isoformat())
                if w is None and call.ok:           # Garmin answered, but not with the weigh-ins: don't move past this stretch, they'd never be asked for again
                    db.rollback()
                    return retry_later('Garmin did not send the weigh-ins.')
                if w:
                    found += w[0]
                    weights += w[1]
            have = {r[0] for r in db.execute('SELECT date FROM GarminDaily WHERE date BETWEEN ? AND ? AND (steps IS NOT NULL OR restingHR IS NOT NULL)',
                                             [start.isoformat(), end.isoformat()])}
            found += len(have)
            d = end
            while d >= start:
                ds = d.isoformat()
                if ds not in have and (active is None or ds in active):
                    db.commit()                     # no write held open across Garmin's calls; a day saved stays saved, and is skipped on a retry
                    m = _fetch_day(call, api, ds)
                    if _day_has_data(m):
                        _save_day(db, ds, m)
                        found += 1
                    if pause:
                        time.sleep(pause)
                d -= timedelta(days=1)
            if not call.ok:
                db.rollback()
                return retry_later('Garmin did not answer.')
            cursor = start
            empty_run = 0 if found else empty_run + 1
            _history_status(db, garminHistoryCursor=cursor.isoformat(), garminHistoryRetryAt=None,
                            garminHistoryStatus=f'Headwind is getting the health history. It is complete back to {cursor:%d %b %Y}.')
            if target == 'all' and empty_run >= HISTORY_EMPTY_STOP:
                break
    except Exception as e:
        db.rollback()
        if _is_rate_limit(e):
            return retry_later('Garmin asked Headwind to send fewer requests.')
        log.warning('Garmin history backfill failed: %s', e)
        return retry_later('Headwind could not connect to Garmin.')
    finally:
        if weights:
            _push_weights()

    oldest = db.execute('SELECT MIN(date) FROM GarminDaily WHERE steps IS NOT NULL OR restingHR IS NOT NULL').fetchone()[0]
    msg = f'The health history is complete, back to {date.fromisoformat(oldest):%d %b %Y}.' if oldest else ('The health history is complete. Garmin '
                                                                                                      'has no older data.')
    _history_status(db, garminHistoryDone=1, garminHistoryRetryAt=None, garminHistoryStatus=msg)
    return msg


WEIGHT_WINDOW = 365            # days of weigh-ins asked for in one request
WEIGHT_EMPTY_STOP = 3          # 'all': stop after this many years in a row with no weigh-ins


def backfill_weigh_ins(rider_id, today=None):
    """rider_id's weigh-ins on their own, a year per request, back as far as the health-history choice (Settings.garminHistoryFrom) allows. The day-by-day history
    backfill also asks for them, but it used to move on past a stretch whose weigh-in request failed, so this pass (run once on every install,
    Settings.garminWeightsDone) fills in anything missed. Never overwrites a weight typed in Headwind or from Home Assistant. Stops and retries later
    on any failure. Returns the status line it saved, or None when there was nothing to do."""
    import logging
    from datetime import datetime, timezone
    from database import get_db
    db = get_db()
    s = db.execute('SELECT garminHistoryFrom, garminWeightsDone FROM Settings WHERE id=1').fetchone()
    if not s or not s['garminHistoryFrom'] or s['garminWeightsDone'] or rider_id is None:
        return None
    today = today or date.today()
    target = s['garminHistoryFrom']
    floor = (today - timedelta(days=HISTORY_RECENT - 1) if target == 'none'
             else HISTORY_FLOOR if target == 'all' else max(date.fromisoformat(target), HISTORY_FLOOR))
    end, empty, days, added = today, 0, 0, 0
    try:
        api = _client()
        while end >= floor and not (target == 'all' and empty >= WEIGHT_EMPTY_STOP):
            start = max(end - timedelta(days=WEIGHT_WINDOW - 1), floor)
            n, changed = _sync_weigh_ins(api, db, rider_id, start.isoformat(), end.isoformat())
            db.commit()
            days, added = days + n, added + changed
            empty = 0 if n else empty + 1
            end = start - timedelta(days=1)
    except Exception as e:
        db.rollback()
        at = datetime.now(timezone.utc) + timedelta(minutes=HISTORY_RETRY_MINS)
        logging.getLogger(__name__).warning('Garmin weigh-in history failed: %s', e)
        msg = ('Weight history: '
               f'{"Garmin asked Headwind to send fewer requests" if _is_rate_limit(e) else "Headwind could not connect to Garmin"}. Headwind '
               f'will try again at {at.astimezone():%H:%M}.')
        _history_status(db, garminWeightsRetryAt=at.isoformat(timespec='seconds'), garminWeightsStatus=msg)
        return msg
    finally:
        if added:
            _push_weights()
    msg = (f'Weight history: {days} days with a weigh-in on Garmin, {added} added or updated here.' if days
           else 'Weight history: Garmin has no weigh-ins for those dates.')
    _history_status(db, garminWeightsDone=1, garminWeightsRetryAt=None, garminWeightsStatus=msg)
    return msg


def save_laps(db, act_id, laps):
    """The file's laps and pool lengths (services/parser.fit_laps) on an activity that has none yet. Does not commit."""
    if laps:
        db.execute('UPDATE Activity SET laps=? WHERE id=? AND laps IS NULL', [laps, act_id])


def _save_workout(db, wid, rider_id, sport, name, start_utc, start_local, parsed, max_speed, source='garmin', zone=None, garmin_gear=None):
    """Store a Garmin activity that is not a ride (a workout), keeping the watch's calories (the walking/running estimate would be wrong for a swim).
    `source` 'manual' for one typed into Garmin Connect; `zone` the IANA name its local time is in; `garmin_gear` what
    services/garmin_gear.Lookup.ask found. Does not commit."""
    from services.calorie_adjust import pair as _kcal_pair
    from services import workouts
    cal_raw, cal_adj = _kcal_pair(parsed.get('calories'))
    added = db.execute('''INSERT OR IGNORE INTO Activity (id, riderId, type, sportType, name, startDate, startDateLocal, timezone, distance, movingTime,
                  elapsedTime, totalElevationGain, averageSpeed, maxSpeed, averageHeartrate, maxHeartrate, calories, startLat, startLng, source, caloriesRaw,
                  rawData) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,'{}')''',
               [wid, rider_id, sport, sport, (name or '').strip() or None, start_utc, start_local, zone, parsed.get('distance') or 0, parsed.get('movingTime') or 0,
                parsed.get('elapsedTime') or 0, parsed.get('totalElevationGain') or 0, parsed.get('averageSpeed') or 0, max_speed,
                parsed.get('averageHeartrate'), parsed.get('maxHeartrate'), cal_adj, parsed.get('startLat'), parsed.get('startLng'), source, cal_raw]).rowcount
    if added:
        _streams.save(db, wid, parsed.get('streams'))
        from services import originals
        originals.keep(db, wid, parsed)                     # Garmin's upload, when that's kept (Settings)
        from services.checks import auto
        auto.saved(db, wid, parsed)                         # what reading it put right without asking, in its history
    save_laps(db, wid, parsed.get('laps'))
    workouts.refresh_derived(db, wid)                     # a run gets its best times and run-segment efforts
    from services import duplicates, gear
    dup = duplicates.resolve(db, wid)                     # the same session from Strava, a file or the phone: keep the better recording
    if dup:
        import logging
        logging.getLogger(__name__).warning('Garmin activity %s matched an existing recording; kept the better one', wid)
    from services.garmin_gear import arrived
    stamp = arrived(db, wid, rider_id, garmin_gear)       # the shoes Garmin says, when that's on
    gear.on_ride_added(db, (dup or {}).get('kept', wid), stamp=stamp)     # else the rider's default shoes (or other kit) for the sport
    from services import sanity
    sanity.flag(db, (dup or {}).get('kept', wid))        # a run's 9 s moving time over 12 km, a strap's 21 bpm
    from services import segment_race
    segment_race.notify_leaders(db)                      # a race on foot's top spot taken by this one
    from services import together
    together.note(db, (dup or {}).get('kept', wid))      # done with a friend: their activity at the same time and place


def _local_where(utc_iso, lat, lng, sport=None):
    """Garmin's local time for an activity it had no time zone for (it then gives the UTC time as the local time too): the clock where it
    started (services/tz.zone_at), the home zone without a position."""
    from datetime import datetime, timezone
    from services import tz
    try:
        utc = datetime.fromisoformat(utc_iso[:19]).replace(tzinfo=timezone.utc)
    except ValueError:
        return utc_iso
    return tz.local_at(utc, lat, lng, sport)


def _average(a, distance, moving):
    """Garmin's average speed, or the distance over the moving time where they don't agree: Garmin's can be over its timer, stops and all."""
    from services.parser import average_disagrees
    mps = a.get('averageSpeed') or 0
    if mps and not average_disagrees(mps, distance, moving, garmin_sport(((a.get('activityType') or {}).get('typeKey') or '').lower())):
        return mps
    return mps if not moving or not distance else distance / moving


def _from_summary(a):
    """An activity from what Garmin's activity list says about it, in parse_fit's shape: one typed into Garmin Connect has no file. No track."""
    from services.parser import within_elapsed
    dur = a.get('duration') or 0
    moving = within_elapsed(a.get('movingDuration') or dur, a.get('elapsedDuration'))
    return {
        'distance': a.get('distance') or 0, 'movingTime': moving,
        'elapsedTime': int(a.get('elapsedDuration') or dur),
        'totalElevationGain': a.get('elevationGain') or 0, 'averageSpeed': _average(a, a.get('distance') or 0, moving), 'maxSpeed': a.get('maxSpeed') or 0,
        'averageHeartrate': a.get('averageHR'), 'maxHeartrate': a.get('maxHR'), 'averageWatts': a.get('avgPower'), 'averageCadence': None, 'calories': a.get('calories'),
        'startLat': a.get('startLatitude'), 'startLng': a.get('startLongitude'), 'streams': None, 'name': a.get('activityName'),
    }


def _nothing_read(parsed):
    """True when a file was read but holds no distance, no time and no track."""
    return not any(parsed.get(k) for k in ('distance', 'movingTime', 'elapsedTime')) and (parsed.get('streams') or '{}') == '{}'


def read_recording(api, a):
    """An activity from Garmin's list, read: its original upload (a zip: <id>_ACTIVITY.fit from a device, or the .gpx / .tcx someone uploaded), or
    what the list says when there's no file (one typed into Garmin Connect, or an empty zip) or the file has nothing in it: not every activity
    without a recording has manualActivity set, and a 2016 swim's file gave 0 m in 0 s where the list has 500 m in 40 minutes. Returns
    (parsed, None), or (None, (kind, error)) with kind 'download' or 'parse'."""
    from services.limits import safe_zip_read
    from services.parser import parse_fit, parse_activity_file
    if a.get('manualActivity'):
        return _from_summary(a), None
    try:
        zip_bytes = api.download_activity(str(a.get('activityId', '')), dl_fmt=api.ActivityDownloadFormat.ORIGINAL)
        with zipfile.ZipFile(io.BytesIO(zip_bytes)) as zf:
            names = zf.namelist()
            file_name = next((n for n in names if n.lower().endswith('.fit')), None) \
                or next((n for n in names if n.lower().rsplit('.', 1)[-1] in ('gpx', 'tcx')), None)
            file_bytes = safe_zip_read(zf, file_name) if file_name else None
    except Exception as e:
        return None, ('download', e)
    if not file_name:
        return _from_summary(a), None
    try:
        parsed = parse_fit(file_bytes) if file_name.lower().endswith('.fit') else parse_activity_file(file_name, file_bytes)
        err = None if parsed else 'no data in the file'
        if parsed and _nothing_read(parsed):
            return _from_summary(a), None
        if parsed:
            from services import originals                  # Garmin's upload as it is, for services/originals.keep once it's saved
            originals.attach(parsed, file_name.lower().rsplit('.', 1)[-1], file_bytes, _os.path.basename(file_name))
    except Exception as e:
        parsed, err = None, e
    return (garmin_window(parsed, a), None) if parsed else (None, ('parse', f'{file_name}: {err}'))


def garmin_window(parsed, a):
    """The file cut down to what Garmin keeps of it. Cropping an activity in Garmin Connect changes its summary, not its original upload, which
    is what's downloaded (a walk cropped to 1.7 km in 53 minutes came in as 31 km in 94, the drive home included). The window is Garmin's start
    for its elapsed time (services/parser.crop, as for a crop on Strava), and distance, moving time, climb and calories are then Garmin's. The
    parsed file as it was when that's the whole recording, or when the file's clock was out and Garmin's start can't be trusted."""
    from datetime import datetime, timezone
    from services.parser import crop, missing_climb
    gmt = (a.get('startTimeGMT') or '')[:19].replace(' ', 'T')
    seconds = a.get('elapsedDuration') or a.get('duration')
    if not gmt or not seconds or not parsed.get('streams') or parsed.get('clockShiftedFrom'):
        return parsed
    try:
        start = datetime.fromisoformat(gmt).replace(tzinfo=timezone.utc)
    except ValueError:
        return parsed
    cut = crop(parsed, start, seconds, a.get('distance'))
    if not cut.get('cropped'):
        return parsed
    from services.checks import auto
    auto.drop(cut, 'distance', 'moving_time', 'top_speed', 'file_climb')     # Garmin's figures, not the file's put right (crop dropped them too)
    if a.get('distance') is not None:
        cut['distance'] = a['distance']
    cut['movingTime'] = int(min(a.get('movingDuration') or a.get('duration') or cut.get('movingTime') or 0, cut['elapsedTime']))
    if a.get('elevationGain') is not None:
        cut['totalElevationGain'] = a['elevationGain'] or missing_climb(json.loads(cut['streams']), cut.get('sportType'))
    cut['calories'] = a.get('calories')
    cut['averageSpeed'] = _average(a, cut['distance'], cut['movingTime'])
    return cut


def _list_times(a):
    """(local start, UTC start, zoneless) of an entry in Garmin's activity list, the way the sync saves them."""
    start_local = (a.get('startTimeLocal') or '')[:19].replace(' ', 'T')
    start_gmt   = (a.get('startTimeGMT') or '')[:19].replace(' ', 'T')
    zoneless    = bool(start_gmt) and start_gmt == start_local      # Garmin had no zone for it: its "local" time is UTC
    if zoneless:
        start_local = _local_where(start_gmt, a.get('startLatitude'), a.get('startLongitude'), ((a.get('activityType') or {}).get('typeKey') or '').lower())
    return start_local, start_gmt, zoneless


def garmin_twin(db, a, rider_id):
    """True when Garmin itself already gave us this session under another id. A phone or file copy doesn't count: the Garmin one is still
    fetched (it has the sensors) and duplicates.resolve keeps the better recording afterwards."""
    from services import duplicates
    start_local, start_gmt, _ = _list_times(a)
    probe = {'id': f"garmin_{a.get('activityId', '')}", 'startDateLocal': start_local, 'startDate': start_gmt or start_local,     # the real instant: start_local is wherever the ride was
             'riderId': rider_id, 'distance': a.get('distance') or 0,
             'elapsedTime': int(a.get('elapsedDuration') or a.get('duration') or 0), 'movingTime': int(a.get('movingDuration') or a.get('duration') or 0)}
    return any(str(t['id']).startswith('garmin_') for t in duplicates.find_duplicates(db, probe, fragments=False))


def save_activity(db, api, a, rider_id, look=None):
    """Fetch an activity from Garmin's list and save it: a ride with its weather, anything else as a workout, then what follows any import (the
    better of two recordings kept, default gear, Garmin's summary remembered for services/garmin_changes). Returns None, or (kind, error) when it
    couldn't be read or saved, for services/garmin_failures. Commits what's waiting before the download, and asks for the weather before it
    writes, so no write is held open across either; does not commit its own. `look` (services/garmin_gear.Lookup) asks for its gear, likewise."""
    from services import duplicates, garmin_changes, garmin_failures
    from services.parser import _map_sport
    from services.sports import is_ride
    from services.weather import fetch_weather, save_weather

    activity_id = str(a.get('activityId', ''))
    db_id       = f'garmin_{activity_id}'
    type_key    = ((a.get('activityType') or {}).get('typeKey') or '').lower()
    start_local, start_gmt, zoneless = _list_times(a)

    db.commit()
    parsed, fail = read_recording(api, a)
    if not parsed:
        return fail
    garmin_gear = look.ask(activity_id) if look else None

    # Prefer API summary for name and sport; FIT has accurate streams
    sport_type  = garmin_sport(type_key) if type_key else _map_sport(parsed.get('sportType') or 'Ride')
    from services.checks import zwift_sport
    sport_type  = zwift_sport.fix(parsed, sport_type)   # a Zwift ride or run Garmin called a ride or run: the fix kept (services/checks/auto.py)
    name        = a.get('activityName') or parsed.get('name') or 'Garmin Activity'
    start_utc   = start_gmt or start_local
    if zoneless and a.get('startLatitude') is None and parsed.get('startLat') is not None:
        start_local = _local_where(start_gmt, parsed.get('startLat'), parsed.get('startLng'), sport_type)     # where the file's track starts
    if parsed.get('clockShiftedFrom'):          # a RunKeeper file whose clock was out (services/parser.runkeeper_shift): Garmin took its time
        from services.duplicates import instant
        from services.start_times import retime_copies
        right, wrong = instant(parsed['startDateLocal']), instant(parsed['clockShiftedFrom'])
        start_utc = right.strftime('%Y-%m-%dT%H:%M:%S')
        start_local = _local_where(start_utc, parsed.get('startLat'), parsed.get('startLng'), sport_type)
        try:
            retime_copies(db, rider_id, wrong, right, parsed.get('distance'))      # its Strava copy took the same wrong time
        except Exception:
            log.warning('Re-timing the saved copies of Garmin activity %s failed', activity_id, exc_info=True)

    from services import tz
    here = ((parsed.get('startLat'), parsed.get('startLng')) if parsed.get('startLat') is not None
            else (a.get('startLatitude'), a.get('startLongitude')))
    zone = tz.zone_for(start_utc, start_local, *here, sport_type)    # Garmin gives the two times, not the zone: the one they agree on

    # Sanity check: Garmin FIT files from very old devices may give distance in mm
    dist = parsed.get('distance') or 0
    if dist > 800_000:  # >800 km → probably mm
        dist /= 1000
        parsed['distance'] = dist

    # The parser's max ignores impossible spikes (a raw max of the speed stream let one GPS jump make a 137 mph mountain-bike ride)
    max_speed = parsed.get('maxSpeed') or 0.0
    manual = bool(a.get('manualActivity'))                  # typed into Garmin Connect: never taken for a recording (duplicates.is_manual)

    if not is_ride(sport_type):                             # a run, walk, swim, ...: a workout, not a ride
        try:
            _save_workout(db, db_id, rider_id, sport_type, a.get('activityName') or parsed.get('name'), start_utc, start_local, parsed, max_speed,
                          'manual' if manual else 'garmin', zone, garmin_gear)
        except Exception as e:
            return 'insert', f'{sport_type}: {e}'
        garmin_failures.clear(db, activity_id)
        garmin_changes.remember(db, a)                      # what Garmin said, for services/garmin_changes to compare with later
        return None

    w = None
    if parsed.get('startLat') and parsed.get('startLng') and start_local:
        try:
            w = fetch_weather(parsed['startLat'], parsed['startLng'], start_local, parsed.get('streams'), sport_type)
        except Exception:
            log.warning('Weather for a Garmin activity failed', exc_info=True)

    try:
        from services.calorie_adjust import pair as _kcal_pair
        cal_raw, cal_adj = _kcal_pair(parsed.get('calories'))     # global burn adjustment, applied as the figure is pulled in
        added = db.execute('''
            INSERT INTO Activity (
                id, name, type, sportType,
                startDate, startDateLocal, timezone,
                distance, movingTime, elapsedTime, totalElevationGain,
                averageSpeed, maxSpeed, averageHeartrate, maxHeartrate, averageWatts, maxWatts,
                averageCadence, calories,
                startLat, startLng, rawData, riderId, caloriesRaw, source,
                createdAt, updatedAt
            ) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,datetime('now'),datetime('now'))
            ON CONFLICT(id) DO NOTHING
        ''', [
            db_id, name, sport_type, sport_type,
            start_utc, start_local, zone,
            parsed.get('distance') or 0,
            parsed.get('movingTime') or 0,
            parsed.get('elapsedTime') or 0,
            parsed.get('totalElevationGain') or 0,
            parsed.get('averageSpeed') or 0,
            max_speed,
            parsed.get('averageHeartrate'),
            parsed.get('maxHeartrate'),
            parsed.get('averageWatts'),
            parsed.get('maxWatts'),
            parsed.get('averageCadence'),
            cal_adj,
            parsed.get('startLat'),
            parsed.get('startLng'),
            '{}',
            rider_id,
            cal_raw,
            'manual' if manual else None,
        ]).rowcount
        if added:                                               # not one already here (ON CONFLICT DO NOTHING)
            _streams.save(db, db_id, parsed.get('streams'))
            from services import originals
            originals.keep(db, db_id, parsed)                   # Garmin's upload, when that's kept (Settings)
            from services.checks import auto
            auto.saved(db, db_id, parsed)                       # what reading it put right without asking, in its history
    except Exception as e:
        return 'insert', e
    save_laps(db, db_id, parsed.get('laps'))
    garmin_failures.clear(db, activity_id)
    garmin_changes.remember(db, a)
    if w:
        try:
            save_weather(db, db_id, w)
        except Exception:
            log.warning('Saving the weather for a Garmin activity failed', exc_info=True)

    try:
        dup = duplicates.resolve(db, db_id)
        if dup:
            log.warning('Garmin activity %s matched an existing recording; kept the better one', activity_id)
        from services import gear
        from services.garmin_gear import arrived
        stamp = arrived(db, db_id, rider_id, garmin_gear)       # the bike Garmin says, when that's on; else the default
        gear.on_ride_added(db, (dup or {}).get('kept', db_id), stamp=stamp)
        from services.ingest import after_ride_added
        after_ride_added(db, (dup or {}).get('kept', db_id))
    except Exception as e:
        log.error('Duplicate resolution failed for %s: %s', db_id, e)
    return None


NOTIFY_DAYS = 3        # a synced activity older than this is history being filled in, not news: no notification


def _notify_new(db, ids):
    """The "new activity" notification (services/mqtt.push_update) for each activity a Garmin sync brought in that's new here. Not for one set aside as
    a copy of an activity already here, nor for one kept in place of such a copy: that activity was announced when it first arrived. Never raises."""
    for act_id in ids:
        try:
            row = db.execute(f'SELECT *, {_streams.sql()} FROM Activity WHERE id=?', [act_id]).fetchone()
            if not row or db.execute("SELECT 1 FROM ActivityDuplicate WHERE primaryId=? AND status='parked'", [act_id]).fetchone():
                continue
            from services.mqtt import push_update
            push_update(row)
        except Exception:
            log.warning('New activity notification for %s failed', act_id, exc_info=True)


def sync_garmin_activities(rider_id, api=None):
    """
    Generator: pull activities from Garmin Connect, download FIT files, parse and insert.
    Yields dicts: {'msg': str} | {'imported': int, 'skipped': int} | {'done': True, ...}
    Incremental — stores garminActivitySyncDate in Settings so repeated calls only fetch new rides.
    The whole first page (the newest `limit`, one call either way) is looked at whatever the cursor says, so an activity that reached Garmin
    late, after a newer one from another device moved the cursor on, still comes in; one already here is skipped without a download.
    Only imports rides that don't already exist (deduplicates by timestamp & distance). `api`: a client already logged in.
    """
    from database import get_db

    api = api or _client()
    db  = get_db()

    s = db.execute('SELECT garminActivitySyncDate FROM Settings WHERE id=1').fetchone()
    since = s['garminActivitySyncDate'] if s and s['garminActivitySyncDate'] else None
    from services import duplicates, garmin_changes, garmin_failures, garmin_gear
    look = garmin_gear.Lookup(db, api, rider_id)
    since = garmin_failures.rewind(db, since)        # back to an activity given up on that a newer Headwind may read

    yield {'msg': 'Connected to Garmin Connect' + (f' — fetching activities since {since}' if since else ' — full history sync')}

    imported = 0
    skipped  = 0
    newest   = since  # newest date fully handled — the next incremental sync cursor
    first_failed = None  # earliest date with a download/parse/insert failure still being retried; cursor must not pass it
    from services import tz
    fresh_from = (tz.today() - timedelta(days=NOTIFY_DAYS)).isoformat()
    fresh = []           # new activities from the last few days: each gets the "new activity" notification, as a file import does

    def failed(activity_id, kind, error, start_date, name):
        """Remember the failure (services/garmin_failures); one still being retried holds the cursor back, one given up on counts as handled."""
        nonlocal first_failed, skipped, newest
        skipped += 1
        log.warning('Garmin activity %s %s failed: %s', activity_id, kind, error)
        if garmin_failures.record(db, activity_id, kind, error, start_date, name):
            if start_date and (newest is None or start_date > newest):
                newest = start_date
        elif start_date and (first_failed is None or start_date < first_failed):
            first_failed = start_date

    offset = 0
    limit  = 100
    done   = False

    while not done:
        older_page = False      # this page reached past the cursor: no need for the next
        db.commit()             # nothing held open across Garmin's calls (save_activity commits before each download too)
        try:
            activities = api.get_activities(start=offset, limit=limit)
        except Exception as e:
            log.warning('Garmin activity list failed at offset %d', offset, exc_info=True)
            yield {'error': sync_error(e)}
            return

        if not activities:
            break

        if garmin_gear.on(db, rider_id):
            here = lambda i: duplicates.exists_anywhere(db, i) or duplicates.is_deleted(db, i)
            look.expect(sum(not here(f"garmin_{a.get('activityId', '')}") for a in activities))
        for a in activities:
            activity_id  = str(a.get('activityId', ''))
            start_date   = (a.get('startTimeLocal') or '')[:10]

            # A watch with an unset clock stamps rides with bogus dates (one landed in 1999): saved and flagged (services/sanity,
            # before services/dates.EARLIEST_ACTIVITY), for the rider to give the real date

            # Stop once we're strictly older than the cursor (activities are newest-first), after the first page. The cursor day itself
            # is re-scanned so later same-day rides aren't missed; the activity-ID check below prevents re-imports.
            if since and start_date < since:
                if offset:
                    done = True
                    break
                older_page = True

            db_id = f'garmin_{activity_id}'
            # Check if Garmin ID already exists
            if duplicates.exists_anywhere(db, db_id) or duplicates.is_deleted(db, db_id):      # live (any sport), parked, discarded or deleted by the user: never bring it back
                garmin_changes.remember(db, a, replace=False)      # imported before Garmin's summary was kept: this is its baseline
                skipped += 1
                if start_date and (newest is None or start_date > newest):
                    newest = start_date
                continue

            if garmin_twin(db, a, rider_id):
                skipped += 1
                if start_date and (newest is None or start_date > newest):
                    newest = start_date
                continue

            # One that failed before: not until its next try (services/garmin_failures), and never again once given up on
            fail = garmin_failures.get(db, activity_id)
            if fail and not garmin_failures.due(fail):
                skipped += 1
                if fail['gaveUp']:
                    if start_date and (newest is None or start_date > newest):
                        newest = start_date
                elif start_date and (first_failed is None or start_date < first_failed):
                    first_failed = start_date
                continue

            fail = save_activity(db, api, a, rider_id, look)
            if fail:
                failed(activity_id, *fail, start_date, a.get('activityName'))
                continue
            imported += 1
            if start_date and start_date >= fresh_from:
                fresh.append(db_id)
            if start_date and (newest is None or start_date > newest):
                newest = start_date
            if imported % 20 == 0:
                db.commit()
                yield {'imported': imported, 'skipped': skipped}

        if not done and (len(activities) < limit or older_page):
            break
        offset += limit

    if imported:
        from services import nudge
        nudge.activities(db, rider_id)               # once, after the last
    db.commit()
    _notify_new(db, fresh)

    # Never advance the cursor past a failed ride: step back a day from the earliest failure so it's retried
    if first_failed:
        retry_from = (date.fromisoformat(first_failed) - timedelta(days=1)).isoformat()
        if newest is None or retry_from < newest:
            newest = retry_from if (since is None or retry_from > since) else since
        yield {'msg': 'Headwind could not download some activities. It will try again at the next sync'}

    # Save newest date as next incremental cursor
    if newest:
        db.execute('INSERT OR IGNORE INTO Settings (id) VALUES (1)')
        db.execute('UPDATE Settings SET garminActivitySyncDate=? WHERE id=1', [newest])
        db.commit()

    yield {'done': True, 'imported': imported, 'skipped': skipped}
