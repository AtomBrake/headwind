"""Endpoints for the phone app (Bearer device token, see services/device_auth.py).

  GET  /api/v1/ping        who this instance is (the app calls it right after pairing), the rider's bikes and kit for the app's pickers, and
                            server_url, the https outside address set in Settings (null when there's none), and favourite_sports: the
                            rider's favourites ({label, icon, group} or {label, icon, sport}, for GET /api/v1/activities' group= or sport=),
                            sports: the families of sports and the sports in each, as the web's menus have them ([{key, label, icon,
                            sports: [{sport, label}]}]), for the Watch's list,
                            and features_off: what's turned off in Settings → Features and sports (services/features.py), e.g. ["nutrition"],
                            and ai: whether an AI provider is set up, for estimating a meal (api 22)
  GET  /api/v1/today       everything the app's home screen needs in ONE request (fast start), with activity_goals and challenges (the
                            ones under way, and invitations), short (_goal_json, _challenge_json); with Nutrition on, meals ([{key,
                            label}], the diary's, in its order) and last_water, the entry Undo takes away ({id, ml}, or null) (api 19),
                            and drinks, Drink's presets ([{name, ml, abv}]), with kcal_per_unit. ?date=YYYY-MM-DD: another day's food diary (api 24)
  GET  /api/v1/goals       the rider's goals, each with its history, and every challenge they have, with its standings (api 4)
  GET  /api/v1/overview    every sport group's totals for the week, month, year and all time, and the last 12 weeks (the app's Overview tab)
  GET  /api/v1/perform     best efforts, biggest climbs and segment PRs
  GET  /api/v1/segments    the segments of one sport as the Segments page lists them, ?sport= and ?only=bike|ebike (segment_list; api 43)
  GET  /api/v1/segments/<id>   one segment as its web page has it: its line, numbers, difficulty and every shown athlete's efforts, fastest
                            first, with ?only=bike|ebike on a ride segment (api 6), and no_efforts, why it has none (api 41)
  GET  /api/v1/segments/<id>/efforts/<effort>   one effort: its stops, and where it was ahead of or behind another one (?with=, else the
                            athlete's PR; services/segment_compare.compare; api 40)
  GET  /api/v1/weight      the weight trend for ?period= W, M, 3M, 6M, Y or ALL (default M), ending on ?end= (default today): the Weight
                            page's graph (routes/nutrition.weight_graph) with the goal weight (api 5) and target, the dated target {kg,
                            date, label, daysLeft, trendKg, diffKg} or null
  POST /api/v1/activities  every activity from the phone, the Watch or Apple Health, whatever its sport (services/uploads.py): multipart
                            with file=GPX for one with a track, JSON for a session with no track (strength, a pool swim, an indoor ride).
                            Idempotent per client_id. POST /api/v1/activities/known {client_ids} says which the server has, and with
                            {no_track: true} which of them have no track, so a route that reached Apple Health after its workout was
                            sent can follow it: the same upload again, now with its file, puts the track on the activity (api 15).
  GET  /api/v1/activities  every activity, newest first and paged, filtered by sport, words, whose, gear and who it was done with
                            (activity_list), the first page with the gear and people to choose from; GET /api/v1/activities/<id> one, with its segment efforts as the web
                            page's table has them (segments), and its charts (series: {d, v, i}, d metres along, i the place in the
                            recording, which track_i has for each point of track: a place on all the charts and the map; api 42), DELETE deletes it; GET /api/v1/activities/<id>/matched the others on the
                            same route (services/matched.compare), as the web page's Same route card (api 8). The detail's findings
                            are what was checked on one of the rider's own activities and wants an answer, or can be undone (never on a
                            friend's: an empty list), each {kind, waiting, can_revert, title, text, answers: [{id, label, confirm}]} and
                            what its kind adds: kind 'climb' (services/elevation.finding: the climb against the map's, and the
                            stretches where the recording left the ground) (api 9), and kind 'uplift' (services/checks/uplift.finding:
                            uplift {snow, climbs}), whose 'uplift' answer has an input, {type: 'lifts', label, options: [{t0, t1,
                            gain_m, ticked}]}, the climbs to tick as lifts, seconds into the activity (api 12), and kind 'looks_wrong'
                            (services/checks/looks_wrong.finding: looks_wrong {reasons, groups, elapsed_s, strava_climb_m, future,
                            early, blip, spikes}), first, which keeps an activity out of the speed and weather analytics until answered (api
                            13); spikes: where the readings behind a top speed or top heart rate are, [{kind: 'speed'|'hr', stream, runs:
                            [{i0, i1, t, d, n, peak, end, at}], fixable, top_after, text}], each text in the finding's text too (api 14); crop: what its 'crop'
                            answer cuts off, {start_s, end_s, first_s, last_s, words}, or null. ?inputs=1 lists the answers that need an input and have no default: 'looks_wrong''s 'set_start',
                            {type: 'datetime', label, value}, sent back as {"input": "YYYY-MM-DDTHH:MM"}, the local start (api 13).
                            Kind 'sport' (services/checks/sport.finding: sport {saved, says: [{by: 'pace'|'power'|'garmin'|'other',
                            sport, ...}], suggested: [sports]}), after looks_wrong: its pace, its power (an e-bike's), Garmin's type or
                            the other recording says another sport; and kind 'merged_gear' (services/checks/merged_gear.finding: merged_gear {ride, kept,
                            other, source, fromStrava}), last: the other recording is on other gear (api 14)
  POST /api/v1/activities/<id>/findings/<kind>/<answer>   answer one, an id from its answers: for 'climb', 'stretches' (the ground's
                            heights only where the recording left it), 'ground' (the ground's throughout), 'keep' (as recorded) and
                            'revert' or 'undo' (back to the recorded heights); for 'uplift', 'uplift' (count it as an uplift day: with
                            JSON {"input": [{t0, t1, ticked}]} the lifts ticked, with none the ones found), 'keep' (not one, never asked
                            again) and 'undo' (back to the figures as recorded, asked again) (api 12); for 'looks_wrong', 'elapsed'
                            (the elapsed time as the moving time), 'strava_climb' (Strava's climb), 'spike' (leave out the spike in
                            the top speed or heart rate, the recording kept; api 14), 'crop' (cut off the start or end it is in;
                            undone from the web page's Changes card), 'set_start' (with its input),
                            'keep' (it's right, never asked again) and 'undo' (back to what the file said, asked again) (api 13);
                            for 'sport', 'use' (the sport suggested, when the sources agree) or a source's id, 'garmin', 'other',
                            'power' or 'pace' (its sport), 'keep' (the sport it has is right) and 'undo' (back to the sport it had, asked again);
                            for 'merged_gear', 'use' (the other recording's gear), 'keep' and 'undo' (api 14).
                            Replies {id, elev_m, findings}, id the one it is kept under now (a date set may find it a copy of another);
                            409 {error} when it isn't waiting for that answer, as the web page's buttons (api 9; services/checks.answer,
                            which every kind of check moved onto it answers through)
                            A finding waiting has show, what the web page's Show on the map picks out: [{label, from_d, to_d, line}], from_d
                            and to_d on the charts (series' d), line the track there ([] with no GPS): a climb's stretches, a top speed's or
                            heart rate's readings, an uplift day's climbs in order (services/phone_checks.add_places). The detail's changes
                            are its history, newest first: [{id, kind, what, figures: [{column, label, before, after}] in words, by_athlete,
                            at, note, undone, can_undo, blocked_by}] ([] for a friend's) (api 17)
  POST /api/v1/activities/<id>/changes/<change>/undo   undo one of those, replying as an answer does; 409 {error} when it can't be (api 17)
  GET  /api/v1/activities/<id>/crop   what the Crop screen draws, as the web's Crop page (services/crop.page): {t: seconds in, ll: [[lat, lng] or
                            null] or null, d: metres along, v: m/s, hr, first, last, start, end, min_s, clock_s}; 409 {error} for one that
                            can't be cropped. POST {start, end, last} cuts off what is before start and after end, seconds in, and replies as
                            an answer does. last is the one GET gave: 409 when the recording isn't that long any more, so that a retry after a
                            lost reply can't cut twice. The detail's can_crop says whether to offer it; its undo is in changes (api 25)
  POST /api/v1/activities/<id>/analysis   the AI coach writes its analysis of one of the athlete's own activities, or writes it again, in the
                            personality last chosen on the web: {kudos}, the detail's text. It can take a minute or more; 400 {error} with no AI
                            provider, 409 while a new activity's is being written (the detail's analysing) (api 25)
  GET  /api/v1/findings    the To check list, ?status=open (or fixed, auto, kept) &kind=&offset=&limit=: {total, offset, counts: [{kind, n,
                            text}] waiting by kind, items: [an activity's id, name, sport, date and figures, and findings: [{kind, title,
                            says}]]}, newest first; limit=0 for the counts alone (services/phone_checks.listed, api 17)
                            The detail's with is who it was done with, found from the tracks (services/together.py), longest together
                            first: [{activity_id, rider_id, rider, own, shared_s, shared_m, text}], own true for the phone's athlete
                            (on a friend's activity), text "Together for 1 h 10 of 2 h 05" when only part of it was, else null; each
                            item of the list has with: [names], empty when done alone (api 10). Since api 11 each one in with has
                            colour, the athlete's (whose.colours: 'accent' for the owner, else blue, green, pink, yellow, violet, teal,
                            sky, lime, purple, red, grey), and track, their [[lat, lng]] to draw over this one's; the detail has
                            track_colour, the colour of its own athlete's line
  GET  /api/v1/activities/<id>/together/<other>   the two side by side (services/together.side_by_side), as the web's compare view:
                            {stretches: [{from_s, to_s, secs}], clock_s, grid: [seconds], style ('speed', 'pace' or 'swim'),
                            people: [this one's athlete, the other's], each {activity_id, activity_name, sport, rider_id, rider, own,
                            colour, track, track_s, speed [m/s or null at each grid second], hr [bpm or null] or null, dist_m, secs,
                            avg_mps, avg_hr, max_hr over the stretches together}}, every second on this activity's clock, clock_s its
                            start's second of the local day; 404 when they weren't done together (api 11)
  POST /api/v1/activities/<id>/bike   change a ride's bike (JSON {bike_id: id or null}); .../kit the shoes or other kit of anything else
                            (JSON {kit_id: id or null}, api 8); .../sport (kept in the activity's history, and settling its sport
                            finding, api 14), .../commute, .../duplicate/<dup>/<action>
  POST /api/v1/activities/<id>/photos   add one photo, or a video (api 33) (multipart: file); DELETE .../photos/<pid>; GET /api/v1/photos/<name> serves one;
                            POST .../photos/order puts them in order (JSON {ids}); PATCH .../photos/<pid> sets a caption (JSON {caption}).
                            ?videos=1 on any of these, and on GET /api/v1/activities/<id>, has the videos in the photos too, each with
                            video true and thumb_url a frame of it (api 33; null before, and for one that can't be decoded); the file answers Range requests, so a player can stream it (api 21)
                            Each has taken_ms, when it was taken, and the detail has photo_span, {from_ms, to_ms}: the photos on the phone
                            that were taken during the activity, for the app to offer (api 34; all in milliseconds since 1970)
  GET  /api/v1/activities/<id>/friend-photo/<pid>   a photo on a friend's activity, full size, and .../<pid>/thumb its thumbnail, fetched from
                            their Headwind each time and kept nowhere (services/friend_photos.py). The detail's photos list a friend's with
                            friend true and these addresses, to look at only: 404 for one no longer shared, 502 with theirs off (api 23)
  GET  /api/v1/gallery     every photo and video of the athlete's own activities, as the web's Gallery page (services/gallery.py), newest activity
                            first: {items: [{photo, one of an activity's photos without its place on the map, activity: {id, name, sport,
                            label, group, date}}], after: what to send as ?after= for the next page, null at the end}, ?limit= at most 100.
                            The filters are the web's: ?sport= (a family or one sport), &year= and &show=photos|videos. The first page has
                            photos and videos, how many match; sport, year and show, the filters that are on ("" for one that is not, or
                            that is no longer offered); sport_choices [{group, choices: [{value, label}]}], years and show_choices
                            [{value, label}], sport_choices [] when there are no photos at all (api 31)
  GET  /api/v1/routes      the rider's saved routes for the app's route picker, ?sport= keeping those for a sport; GET /api/v1/routes/<id>
                            one to follow: its line as a live link keeps it, with metres along and climbed, the athlete's pace and the
                            route's predicted time (api 7)
  GET  /api/v1/shares/<route|activity>/<id>   Share, as on the web (services/share_links.py): the working links anyone can open to a saved
                            route's or one of the athlete's own activities' line, and what to say before making one (shares);
                            POST {name, days} makes one, DELETE /api/v1/shares/<link id> switches one off, and GET .../route.gpx?name=
                            is the file a link would serve. The activity detail's can_share says whether it has a line to share (api 20)
  GET  /api/v1/zwift/<slug>.png   a Zwift world's map, for a virtual ride's zwift_world in GET /api/v1/activities/<id>. Its zwift_route there is the
                            route of Zwift it was on, {slug, name, laps, text}, text "Volcano Flat · 3 laps" (services/zwift_routes.of), or
                            null (api 35)
  POST /api/v1/health/days  Apple Health's daily figures from the iPhone (JSON {days: [{date, metric, value}]}), GET /api/v1/health what's stored,
                            DELETE /api/v1/health forgets it all (services/health.py)
  POST /api/v1/devices/watch   a token of its own for the phone's Apple Watch (services/device_auth.create_child)
  POST /api/v1/friends/tokens  a one-time code for a friend (services/friend_codes.py), for the app to show as a QR code;
                            POST /api/v1/friends/tokens/<id>/code {server_url} a new one in place of one that ran out, sharing the same (api 23);
                            POST /api/v1/friends/probe {code} who a friend's code connects to, POST /api/v1/friends {code, rider, name} adds them;
                            GET /api/v1/friends lists them, for GET /api/v1/activities?rider=<their rider id>|all (a friend's activities, read-only)
  POST /api/v1/live        the phone's live reading while it records (services/live.py), with `recording`, the recording's id;
                            POST /api/v1/live/share {recording, sport, track, route, show_route} starts a live tracking link for it (or
                            gives the running one), following a saved route when given one,
                            DELETE /api/v1/live/share {recording} stops it (services/live_share.py). A new link is emailed to the
                            rider's contacts: GET /api/v1/live/share?recording= says to whom and how it went
  GET  /api/v1/contacts    the people live links are emailed to (services/contacts.py); POST adds one, PATCH/DELETE /api/v1/contacts/<id>
  GET  /api/v1/notices     what's waiting for the athlete and what has happened (services/notices.for_phone), as the web dashboard's list and its
                            News page: {count: how many aren't put away, notices: [{key ('check:uplift', 'gear', 'update', ...), level ('broken',
                            'person', 'news', 'todo' or 'info'), text, hint, count, hidden: put away, action: {url: a path here, or a whole
                            address with external true, label, external}, away: {label: 'Not now' or 'Dismiss', mark}}], most urgent first,
                            news: [{id, kind ('goal', 'challenge', 'race' or 'training'), title, body, at (UTC), seen}], 90 days, newest first} (api 16)
  POST /api/v1/notices/away   Not now, or Dismiss on the news: JSON {key, mark}, as its away gave it. Replies as GET does (api 16)
  POST /api/v1/news/<id>/open   marks an item seen; replies {url}, the path of the page it's about (api 16)
The nutrition endpoints the app also uses (/nutrition/api/log, /water, /search, /lookup/<barcode>, /recent, /favourites, /saved-meals,
/my-foods, /image, /estimate-meal ...) accept the same token. POST /log, /water, /saved-meals/<id>/log (api 19), /log-batch (api 22), /copy-day,
/saved-meals and /my-foods (api 24) take a client_id, so a retry after a lost reply does nothing twice; /log with an id changes that entry, to exactly the fields sent.
An endpoint of a feature turned off in Settings answers 403 {error, feature_off: <name>, settings_url} (services/features.ENDPOINTS); one
that mixes several (/today, /overview, /perform, /sync/nutrition) answers without the parts that are off (null or empty).
The older paths are gone: POST /api/v1/rides and /api/v1/workouts, GET /api/v1/rides, everything under /api/v1/rides/<kind>/<id>, and
GET and DELETE /api/v1/workouts answer 404. They were upstream's Android app's; this repo's iPhone and Watch app has used /activities since
/ping's api 3.
"""
import logging
from datetime import timedelta

from flask import Blueprint, current_app, g as _g, jsonify, request

from database import get_db, query_db
from services import external_url, features, friend_rides, security_log, tz, whose
from services.sports import is_ride, kind_of
from services import streams as _streams

log = logging.getLogger(__name__)
bp = Blueprint('api_v1', __name__, url_prefix='/api/v1')
MAX_GPX = 25 * 1024 * 1024
CROP_POINTS = 1500                 # on the Crop screen's map and chart
MAX_PHOTOS = 60                    # per activity, from the app
# A whole request is at most limits.MAX_PHONE_REQUEST, or MAX_PHONE_VIDEO for add_photo (the size hook in app.py)


def _today():
    return tz.today().isoformat()


@bp.route('/ping')
def ping():
    r = whose.rider()
    from services import favourites, sports
    from services.ai import get_chat
    s = query_db('SELECT units, calorieAdjustPct, favouriteSports FROM Settings WHERE id=1', one=True)
    # 2: POST /activities takes every upload, and /activities/known is there. 3: GET /activities and /activities/<id>[/...], with no kind.
    # The paths from before 3 are gone, so 3 is the least an app can work with (the iPhone app's APIClient.minimumAPI); it goes up when a
    # path or key an app needs is added, not when an old one is taken away. 4: GET /goals, and /today's activity_goals and challenges.
    # 5: GET /weight. 6: GET /segments/<id>. 7: GET /routes and /routes/<id>. 8: kit in /ping, kit_id on uploads, /activities/<id>/kit and
    # /activities/<id>/matched. 9: findings in /activities/<id>, and POST /activities/<id>/findings/<kind>/<answer>. 10: with, who an
    # activity was done with, in /activities/<id> and each item of /activities. 11: with's colour and track, the detail's track_colour, and
    # GET /activities/<id>/together/<other>. 12: findings of kind 'uplift', and an answer's input ({type: 'lifts', ...}), sent back as
    # {"input": ...} in the answer's POST. 13: findings of kind 'looks_wrong', first, and ?inputs=1 on /activities/<id> and the answer's POST
    # for the answers whose input has no default ({type: 'datetime', ...}). 14: findings of kind 'sport' and 'merged_gear', and a sport
    # changed with POST /activities/<id>/sport is kept in the activity's history and settles its 'sport' finding.
    # 15: POST /activities/known takes no_track, and an upload with a track adds it to the activity its client_id was stored as without one.
    # 16: GET /notices, POST /notices/away and POST /news/<id>/open.
    # 17: GET /findings, changes in /activities/<id> and POST /activities/<id>/changes/<change>/undo, and a finding's show.
    # 18: gear= and with= on GET /activities, with gear_choices and with_choices on its first page.
    # 19: food logging: /today's meals and last_water, and a client_id on POST /nutrition/api/saved-meals/<id>/log.
    # 20: share links: GET and POST /shares/<kind>/<id>, its /route.gpx, DELETE /shares/<id>, and can_share in /activities/<id>.
    # 21: ?videos=1 on /activities/<id> and its /photos calls: the videos among the photos.
    # 22: a client_id on POST /nutrition/api/log-batch, for logging a meal from photos or a description, and ai here.
    # 23: a friend's photos in /activities/<id>, with /activities/<id>/friend-photo/<pid>, and POST /friends/tokens/<id>/code.
    # 24: the rest of the food diary: ?date= on /today, its drinks and kcal_per_unit, and a client_id on POST /nutrition/api/copy-day,
    # /saved-meals and /my-foods.
    # 25: GET and POST /activities/<id>/crop, POST /activities/<id>/analysis, and can_crop and analysing in /activities/<id>.
    # 26: paused_s in the efforts of /segments/<id>. 27: readiness_word in /overview's recovery.
    # 28: turns in /routes/<id>. 29: GET /training, POST /training/suggestion and /training/workouts/<id>/<what>, and workout_id with an upload.
    # 30: leaders and lead_line of a challenge, in /today and /goals, and place in its standings.
    # 31: GET /gallery. 32: done_on in a challenge's standings. 33: POST /activities/<id>/photos takes a video.
    # 34: photo_span in /activities/<id>, and taken_ms of its photos: for the photos on the phone that were taken during it.
    # 35: zwift_route in /activities/<id>, and world= on GET /activities, with world_choices on its first page.
    # 36: goals in the plan of /training, with the predicted time of an event and the thresholds against their targets; and other in its
    # first week, the training that was not planned.
    # 37: exercises in a workout of /training, each set as its own step, and amount, round, about_secs, halfway and exercise in a step.
    # 38: GET /exercises, with the pictures; and start in /training, the way to make a plan when there is none.
    # 39: running_form in /activities/<id>: stride length, ground contact time and vertical oscillation of a run from the Watch.
    # 40: GET /segments/<id>/efforts/<effort>. 41: no_efforts in /segments/<id>.
    # 42: i in the series of /activities/<id>, and track_i: the same point on all the charts and on the map. 43: GET /segments.
    return jsonify({'ok': True, 'api': 43, 'ai': get_chat() is not None,
                    'rider': r['name'] if r else None, 'units': (s['units'] if s else None) or 'imperial',
                    'calorie_adjust_pct': (s['calorieAdjustPct'] if s and s['calorieAdjustPct'] is not None else 0),
                    'favourite_sports': [{'label': d['label'], 'icon': d['icon'], ('group' if d['arg'][0] == 'group' else 'sport'): d['arg'][1]}
                                         for d in map(favourites.describe, favourites.parse(s['favouriteSports'] if s else None))],
                    # the sports to pick from, as every menu of the web has them (services/sports.tree). No key: an older server, which refuses
                    # a session with no track of a sport the apps didn't have then
                    'sports': [{'key': f['key'], 'label': f['label'], 'icon': f['icon'],
                                'sports': [{'sport': s, 'label': lab} for s, lab in f['sports']]} for f in sports.tree()],
                    'server_time': tz.now().isoformat(timespec='seconds'), 'bikes': _bikes(r['id']) if r else [],
                    'kit': _kit(r['id']) if r else [],
                    'server_url': external_url.https() or None,         # the outside address: an app that paired on another can offer to move
                    # what's turned off in Settings → Features and sports for this rider, parts of an upper switch that's off included
                    # (services/features.off); no key (an older server) means everything is on
                    'features_off': sorted(features.off(r['id'])) if r else []})


def _bikes(rider_id):
    """The rider's bikes that aren't archived, for the app's bike picker: id, name, kind (services/gear.BIKE_KINDS), whether it is the default
    for every other ride, and default_for: the kinds of ride it is the default for (sport keys such as 'EBikeRide', 'MountainBikeRide', and
    'Commute'), so the picker can start on the bike the server would pick (services/gear.pick_bike)."""
    from services import gear
    db = get_db()
    d = db.execute('SELECT defaultBikeId FROM Rider WHERE id=?', [rider_id]).fetchone()
    return [{'id': b['id'], 'name': b['name'], 'kind': b['kind'], 'is_default': bool(d and b['id'] == d[0]),
             'default_for': [k for k in gear.bike_defaults_of(db, b['id']) if k != gear.ANY]}
            for b in gear.list_bikes(db, rider_id)]


def _kit(rider_id):
    """The rider's kit that isn't retired (shoes, wetsuits, ...: services/kit.py), for the app's kit picker beside the bike picker: id, name,
    kind (kit.KINDS) and default_for: the sports (their keys, as 'Run', 'VirtualRun', 'Swim') whose new activities get it, the family's shared
    default worked out (kit.picks), and 'Commute' when it is the commutes' item."""
    from services import kit
    db = get_db()
    picks = kit.picks(db, rider_id)
    return [{'id': k['id'], 'name': k['name'], 'kind': k['kind'], 'default_for': picks.get(k['id'], [])} for k in kit.list_kit(db, rider_id)]


def _own_kit(rider_id, kit_id):
    """kit_id as an int if it is one of the rider's items that isn't retired, else None."""
    from services import kit
    if isinstance(kit_id, bool):
        return None
    try:
        k = kit.get(get_db(), int(kit_id))
    except (TypeError, ValueError):
        return None
    return k['id'] if k and k['riderId'] == rider_id and not k['retiredOn'] else None


def _own_bike(rider_id, bike_id):
    """bike_id as an int if it is one of the rider's bikes that isn't archived, else None."""
    from services import gear
    if isinstance(bike_id, bool):
        return None
    try:
        b = gear.get_bike(get_db(), int(bike_id))
    except (TypeError, ValueError):
        return None
    return b['id'] if b and b['riderId'] == rider_id and not b['archived'] else None


def _weight_kg(rider_id):
    # the phone's live calorie estimate needs kilos regardless of the display unit
    try:
        from services import goal_model
        w = goal_model.current_weight_kg(rider_id)
        return round(w, 1) if w else None
    except Exception:
        return None


@bp.route('/today')
def today():
    """The day so far, for the Today screen. ?date= is another day's food diary (api 24): its entries, water, burn and weight, with what's only
    about today (steps, activities, goals, challenges, the foods to pick from) null."""
    from routes import nutrition as nu
    from services import alcohol, workouts
    from services.mqtt import _best_steps_for
    rider = whose.rider()
    if not rider:
        return jsonify({'error': 'no rider'}), 409
    d = request.args.get('date') or _today()
    if not nu._valid_date(d):
        return jsonify({'error': 'date is YYYY-MM-DD'}), 400
    now = d == _today()
    food = features.on('nutrition')                     # the Today screen is still sent with Nutrition off, without the food diary
    day = nu.day_log(d).get_json() if food else {}
    recent = nu.recent_foods().get_json() if food and now else []
    favs = nu.list_favourites().get_json() if food and now else []
    water = query_db('SELECT id, ml FROM HydrationLog WHERE id=?', [day['last_water_id']], one=True) if day.get('last_water_id') else None
    g = query_db('SELECT steps FROM GarminDaily WHERE date=?', [d], one=True)
    goal = (query_db('SELECT stepGoal FROM Settings WHERE id=1', one=True) or {'stepGoal': None})['stepGoal'] or 8000
    eaten = {k: round(sum((e.get(k) or 0) for e in day.get('entries', [])), 1) for k in ('calories', 'protein', 'carbs', 'fat', 'fibre', 'satFat', 'salt')}
    goals = day.get('goals') or {}
    return jsonify({
        'date': d, 'rider': rider['name'],
        'goals': goals,
        'eaten': eaten,
        'remaining': {'calories': round((goals.get('cal') or 0) - eaten['calories']) if goals.get('cal') else None,
                      'protein': round((goals.get('protein') or 0) - eaten['protein']) if goals.get('protein') else None},
        'meals': [{'key': k, 'label': v} for k, v in nu.MEALS.items()] if food else [],     # the diary's meals, in its order
        'drinks': alcohol.DRINKS if food else [], 'kcal_per_unit': alcohol.KCAL_PER_UNIT,   # Drink's presets, and its calories from the alcohol
        'water_ml': day.get('water_ml', 0), 'water_goal_ml': goals.get('water'),
        'last_water': dict(water) if water else None,      # the one Undo takes away
        'burned': day.get('burned'), 'burn_source': day.get('burn_source'),
        'steps': {'today': _best_steps_for(rider['id'], d, g['steps'] if g else None), 'goal': goal} if now and features.on('steps') else None,
        'weight': day.get('weight') if food else nu._weight_snapshot(rider['id'], d) if features.on('weight') else None,
        'weight_kg': _weight_kg(rider['id']) if features.any_on(('weight', 'nutrition')) else None,
        'calorie_adjust_pct': __import__('services.calorie_adjust', fromlist=['get_pct']).get_pct(),   # the phone applies the same % to its own live estimate
        'entries': day.get('entries', []),
        'recent': (recent.get('items') if isinstance(recent, dict) else recent) or [],
        'favourites': favs or [],
        'workouts': [_labelled(w) for w in workouts.recent(rider['id'], 0)] if now else None,
        # the rider's goals and challenges (not `goals`, which is the nutrition goals): null with the feature off
        'activity_goals': [_goal_json(x) for x in _goals_of(rider['id'])] if now and features.on('goals') else None,
        'challenges': [_challenge_json(c) for c in _challenges_of(rider['id']) if c['status'] == 'on' and c['joined'] or c['invitation']]
                      if now and features.on('challenges') else None,
    })


def _goals_of(rid):
    from services import goals, periods
    return goals.goals(get_db(), rid, tz.today(), periods.for_request())


def _challenges_of(rid):
    from services import challenges
    return challenges.challenges(get_db(), rid, tz.today())


def _goal_json(g, history=False):
    """A goal for the apps (services/goals.goals): values in metres, seconds or a count, with the text the pages show beside them."""
    out = {'id': g['id'], 'title': g['title'], 'icon': g['icon'], 'metric': g['metric'], 'period': g['period'], 'sports': g['sports'],
           'done': g['done'], 'target': g['target'], 'done_text': g['done_fmt'], 'target_text': g['target_fmt'], 'to_go_text': g['to_go_fmt'],
           'per_day_text': g['per_day_fmt'], 'pct': g['pct'], 'expected_pct': g['expected_pct'], 'status': g['status'],
           'days_left': g['days_left'], 'period_label': g['period_label'], 'period_dates': g['period_dates'], 'rolling': g['rolling'],
           'streak': g['streak']}
    if history:
        out['history'] = [{'label': h['label'], 'value': h['value'], 'text': h['fmt'], 'pct': h['pct'], 'hit': h['hit']} for h in g['history']]
    return out


def _challenge_json(c, standings=False):
    """A challenge for the apps (services/challenges.challenges): where the rider stands (place of `of`, their value and the leader's), and
    with standings every rider on its board. Riders who are level share a place, and then leader is null and leaders has the names. lead_line is
    who leads in words, for the apps to show as it is. done_on: the day a rider reached the target or finished the trail (YYYY-MM-DD), or null. A segment race's values are its points. start and end may be null (no limit that way)."""
    race = c.get('race')
    rows = ([{'name': o['name'], 'value': o['points'], 'text': f"{o['points']} pt{'s' if o['points'] != 1 else ''}", 'me': o['me'],
              'place': o['place']}
             for o in race['overall']] if race else
            [{'name': s['name'], 'value': s['value'], 'text': s['fmt'], 'me': s['me'], 'place': s['place'], 'done': s['done'],
              'done_on': s.get('reached') or s.get('finished')} for s in c['standings']])
    me = next((i for i, r in enumerate(rows) if r['me']), None)
    lead = rows[0] if rows and c['leader'] else None
    out = {'id': c['id'], 'name': c['name'], 'title': c['title'], 'icon': c['icon'], 'metric': c['metric'], 'status': c['status'],
           'mine': c['mine'], 'joined': c['joined'], 'invitation': c['invitation'], 'creator': c['creator'], 'start': c['start'], 'end': c['end'],
           'days_left': c['days_left'], 'target_text': c['target_fmt'], 'place': rows[me]['place'] if me is not None else None, 'of': len(rows),
           'value': rows[me]['value'] if me is not None else None, 'text': rows[me]['text'] if me is not None else None,
           'leader': c['leader'], 'leader_text': lead['text'] if lead else None, 'leader_is_me': bool(lead and lead['me']),
           'leaders': c['leaders'], 'lead_line': c['lead_line'],
           'url': external_url.get() + ('/challenges/%d' % c['id'] if race else '/challenges')}
    if standings:
        out['standings'] = rows
    return out


@bp.route('/weight')
def weight():
    from routes import nutrition as nu
    period = (request.args.get('period') or 'M').upper()
    end = request.args.get('end')
    if period not in (*nu.WEIGHT_PERIOD_DAYS, 'ALL') or end and not nu._valid_date(end):
        return jsonify({'error': 'period is W, M, 3M, 6M, Y or ALL, and end a date (YYYY-MM-DD)'}), 400
    out = nu.weight_graph(whose.rider_id(), period, end)
    out['goal_weight_kg'] = nu._goal_weight_settings()['goalWeightKg']
    return jsonify(out)


@bp.route('/goals')
def goals_list():
    """The rider's goals with their history, and every challenge they have (invitations too, not the ones turned down) with its standings;
    either is null with its feature off."""
    rider = whose.rider()
    if not rider:
        return jsonify({'error': 'no rider'}), 409
    return jsonify({
        'goals': [_goal_json(g, history=True) for g in _goals_of(rider['id'])] if features.on('goals') else None,
        'challenges': [_challenge_json(c, standings=True) for c in _challenges_of(rider['id'])] if features.on('challenges') else None,
    })


@bp.route('/notices')
def notices_list():
    """What's waiting and the news, in the web's words and order (services/notices.for_phone)."""
    from services import notices
    rider = whose.rider()
    if not rider:
        return jsonify({'error': 'no rider'}), 409
    return jsonify(notices.for_phone(get_db(), rider['id']))


@bp.route('/notices/away', methods=['POST'])
def notice_away():
    """Not now or Dismiss, with the key and mark the list gave; replies with the list as it is after."""
    from services import notices
    body = request.get_json(silent=True)
    body = body if isinstance(body, dict) else {}
    try:
        notices.put_away_from_phone(get_db(), str(body.get('key') or ''), str(body.get('mark') or ''))
    except ValueError:
        return jsonify({'error': 'key and mark are what GET /api/v1/notices gave'}), 400
    return notices_list()


@bp.route('/news/<int:nid>/open', methods=['POST'])
def news_open(nid):
    """An item opened: seen, as by its link on the web (routes/news.open_item)."""
    from services import news
    page = news.open_item(get_db(), nid)
    return jsonify({'url': page}) if page else (jsonify({'error': 'no such news'}), 404)


def _labelled(w):
    """A workout as /today and /sync send it, with what a person reads for its sport and its stat group, so the app needn't know every sport."""
    from services import sports as sp
    return {**w, 'label': sp.label(w.get('sport')), 'group': sp.stat_group(w.get('sport'))}


@bp.route('/overview')
def overview():
    """The web Dashboard's numbers, shaped for the phone: every stat group's totals for the week, month, year and all time (groups), the last
    12 weeks with each group's figures (weekly_all), what week, month and year mean for the rider (periods), and the latest recovery."""
    from routes.dashboard import _weekly_data
    rider = whose.rider()
    if not rider:
        return jsonify({'error': 'no rider'}), 409
    rid = rider['id']
    from services import periods as _periods
    p = _periods.for_request()
    now = _periods.currents(p, tz.today())                 # the rider's week and month: the past 7 and 28 days, or calendar ones
    weekly_all = [{'label': w['label'], 'from': w['from'], 'to': w['to'], 'current': w['current'],
                   'by': {g: {'distance_m': v['dist_m'], 'moving_s': v['secs'], 'elev_m': v['elev_m'], 'calories': v['cals']} for g, v in w['by'].items()}}
                  for w in _weekly_data(rid, _EverySport(), p)]
    from services import health
    return jsonify({
        'rider': rider['name'], 'recovery': health.latest_recovery(rid) if features.on('recovery') else None,
        'groups': _group_totals(rid, now), 'weekly_all': weekly_all,
        'periods': {k: now[k].as_json() for k in ('week', 'month', 'year')},    # what week, month and year mean here: label, from, to, days
    })


class _EverySport:
    """A sport filter that leaves every sport in, for _weekly_data's per-group bars."""
    group = None

    def sql(self, col='sportType'):
        return '1=1', []


def _group_totals(rid, periods):
    """Every stat group the rider has (services/sports.stat_group), with its totals for the week, month, year and all time: count, distance, time,
    climbing and calories, and how its speed reads ('speed', 'pace', 'swim', or 'time' for the sports with no distance). Rides first, then on foot,
    swims and the rest by name, as on the dashboard. A distance is only ever added up within one group."""
    from services import sports as sp
    out = {}
    for key, period in [('all', None)] + list(periods.items()):
        q = (f'SELECT sportType, COUNT(*) n, SUM(distance) d, SUM({sp.climb_sql()}) e, SUM(movingTime) t, SUM(calories) c '
             'FROM Activity WHERE riderId=?')
        a = [rid]
        if period:
            q += ' AND date(startDateLocal) BETWEEN ? AND ?'; a += period.sql_range()
        for r in query_db(q + ' GROUP BY sportType', a):
            g = sp.stat_group(r['sportType'])
            if g not in out:
                if key != 'all':
                    continue                             # a group appears once it has anything at all, so 'all' sets the list
                timed = r['sportType'] in sp.NO_DISTANCE
                out[g] = {'key': g, 'label': sp.stat_label(g), 'icon': sp.STAT_ICONS.get(g) or sp.icon(r['sportType']),
                          'style': 'time' if timed else sp.rate_style(group=g), 'has_distance': not timed,
                          'totals': {k: {'count': 0, 'distance_m': 0, 'moving_s': 0, 'elev_m': 0, 'calories': 0} for k in ('week', 'month', 'year', 'all')}}
            t = out[g]['totals'][key]
            t['count'] += r['n'] or 0
            t['distance_m'] += r['d'] or 0
            t['moving_s'] += r['t'] or 0
            t['elev_m'] += r['e'] or 0
            t['calories'] += r['c'] or 0
    for g in out.values():
        for t in g['totals'].values():
            for k in ('distance_m', 'moving_s', 'elev_m', 'calories'):
                t[k] = round(t[k])
    return [out[g] for g in sorted(out, key=sp.stat_order)]


@bp.route('/perform')
def perform():
    """PRs for the Perform tab: all-time fastest at each distance bracket, biggest climbs, and segment PRs.
    Deliberately all-time-only (not the web /data page's year/month grid, which doesn't suit a phone screen) —
    reuses the same BestEffort/Segment/SegmentEffort tables the web page reads, no separate computation."""
    from services.best_efforts import BRACKETS_MI
    from services.sports import indoor_sql
    rider = whose.rider()
    if not rider:
        return jsonify({'error': 'no rider'}), 409
    rid = rider['id']

    best_efforts = []
    for dist_mi in BRACKETS_MI:
        e = query_db('''
            SELECT e.elapsedSecs, e.avgSpeedMps, e.activityId, e.activityDate, a.name as rideName
            FROM BestEffort e JOIN Ride a ON a.id = e.activityId
            WHERE a.riderId=? AND e.distanceMi=? AND {outdoor}
            ORDER BY e.elapsedSecs ASC LIMIT 1
        '''.format(outdoor=indoor_sql(False)), [rid, dist_mi], one=True)
        # the Ride view: BestEffort has rows for anything with a track, and a walk is not a ride's best 5 miles; nor is a Zwift ride
        if e:
            best_efforts.append({
                'distanceMi': dist_mi, 'secs': e['elapsedSecs'], 'avgSpeedMps': e['avgSpeedMps'] or 0,
                'activityId': e['activityId'], 'activityName': e['rideName'], 'date': e['activityDate'],
            })

    climbs = query_db('''
        SELECT id, name, totalElevationGain, date(startDateLocal) as d
        FROM Ride WHERE riderId=? AND totalElevationGain > 0
        ORDER BY totalElevationGain DESC LIMIT 5
    ''', [rid])
    biggest_climbs = [{'activityId': c['id'], 'activityName': c['name'], 'elevM': round(c['totalElevationGain']), 'date': c['d']} for c in climbs]

    segs = [] if not features.on('segments') else query_db('''
        SELECT s.id, s.name, s.distanceM, s.elevationGainM,
               COUNT(e.id) AS effort_count, MIN(e.elapsedSecs) AS best_secs,
               MAX(CASE WHEN e.isPR=1 THEN e.activityDate END) AS pr_date
        FROM Segment s
        JOIN SegmentEffort e ON e.segmentId = s.id
        JOIN Ride a ON a.id = e.activityId AND a.riderId=?
        GROUP BY s.id
        HAVING best_secs IS NOT NULL
        ORDER BY pr_date DESC
    ''', [rid])
    segment_list = []
    # Every rider's fastest effort per segment, in one query rather than one per segment
    ids = [s['id'] for s in segs]
    fastest = {}
    for i in range(0, len(ids), 500):
        chunk = ids[i:i + 500]
        fastest.update({r['segmentId']: r['t'] for r in query_db(
            f"SELECT segmentId, MIN(elapsedSecs) t FROM SegmentEffort WHERE segmentId IN ({','.join('?' * len(chunk))}) GROUP BY segmentId", chunk)})
    for s in segs:
        kom = {'t': fastest.get(s['id'])}
        segment_list.append({
            'id': s['id'], 'name': s['name'], 'distanceM': s['distanceM'], 'elevationGainM': s['elevationGainM'],
            'effortCount': s['effort_count'], 'bestSecs': s['best_secs'], 'prDate': s['pr_date'],
            # global MIN(elapsedSecs) across every rider is always <= the owner's own MIN (their efforts are a subset)
            # — equality means the owner is fastest (or tied), i.e. holds the KOM.
            'isKom': bool(kom and kom['t'] is not None and s['best_secs'] is not None and kom['t'] == s['best_secs']),
        })

    return jsonify({'best_efforts': best_efforts, 'biggest_climbs': biggest_climbs, 'segments': segment_list})


def _upload(rider):
    """One upload from the phone through services/uploads.receive, whatever its sport: multipart with file=GPX (and sport, name, client_id,
    source, bike_id, kit_id, workout_id, calories, steps), or JSON for a session with no track. Returns (result, None) or (None, an error reply)."""
    from services import uploads
    f = request.files.get('file')
    if f is not None:
        if not f.filename:
            return None, (jsonify({'error': 'file (GPX) is required'}), 400)
        data = f.read(MAX_GPX + 1)
        if len(data) > MAX_GPX:
            return None, (jsonify({'error': 'file too large'}), 413)
        form = request.form
        try:
            kcal = float(form['calories']) if form.get('calories') else None
        except ValueError:
            kcal = None
        steps = form.get('steps')
        args = dict(gpx=data, filename=f.filename, sport=form.get('sport'), name=form.get('name'), client_id=form.get('client_id'),
                    source=form.get('source'), calories=kcal, steps=int(steps) if steps and steps.isdigit() else None,
                    bike_id=_own_bike(rider['id'], form.get('bike_id')) if form.get('bike_id') else None)
        kit_id = _own_kit(rider['id'], form.get('kit_id')) if form.get('kit_id') else None
        workout_id = form.get('workout_id')
    else:
        b = request.get_json(silent=True) or {}
        start = str(b['start']) if b.get('start') else f"{b.get('date')}T{str(b.get('time') or '12:00')[:5]}:00"
        args = dict(sport=b.get('sport'), name=b.get('name'), client_id=b.get('client_id'), source=b.get('source'),
                    bike_id=_own_bike(rider['id'], b.get('bike_id')) if b.get('bike_id') is not None else None,
                    session={'start': start, **{k: b.get(k) for k in ('duration_s', 'distance_m', 'elev_m', 'calories', 'avg_hr', 'notes')}})
        kit_id = _own_kit(rider['id'], b.get('kit_id')) if b.get('kit_id') is not None else None
        workout_id = b.get('workout_id')
    try:
        res = uploads.receive(get_db(), rider['id'], **args)
    except uploads.Refused as e:
        return None, (jsonify({'error': str(e)}), e.status)
    if res['created'] and kit_id:
        _put_on_kit(res['id'], kit_id)
    if workout_id and str(workout_id).isdigit() and res['id']:
        from services import training_plan
        training_plan.link(get_db(), rider['id'], int(workout_id), res['id'])
        get_db().commit()
    if res['created']:
        _after_upload(res, rider)
    return res, None


def _put_on_kit(activity_id, kit_id):
    """The kit chosen on the phone for a new activity, in place of the default it was given (never fatal: the default stays)."""
    from services import kit
    db = get_db()
    try:
        kit.set_activity_kit(db, activity_id, kit_id)       # refuses a ride, which has a bike
        db.commit()
    except ValueError as e:
        db.rollback()
        log.info('kit %s not put on %s: %s', kit_id, activity_id, e)


def _after_upload(res, rider):
    """Home Assistant and the push notification for a new activity (never fatal). A ride's import has already updated Home Assistant."""
    try:
        if res['via'] == 'track':
            from services.mqtt import push_workout, push_later
            push_workout(res['workout'], rider['name'], f"{external_url.get()}/activities/{res['id']}")
            push_later(nutrition_only=True)              # the day's burn changed
        elif res['via'] == 'session':
            _refresh_after_change(res['kind'])
    except Exception as e:
        log.warning('upload side effects failed (non-fatal): %s', e)


def _listed_riders(rider, which):
    """{riderId: name} for GET /api/v1/activities?rider=: empty for the phone's own rider, a friend's rider id, or 'all' for both. None for anything
    else, another local rider's and the phone's own id included: the app only ever sees its own and its friends', and asks for its own with
    nothing."""
    friends = friend_rides.friend_riders(get_db())
    if not which:
        return {rider['id']: rider['name']}
    if which == 'all':
        return {rider['id']: rider['name'], **friends}
    view = whose.viewable(which)
    return {view.id: friends[view.id]} if view and view.how == whose.FRIEND else None


def _list_filters(rider, riders, first):
    """GET /api/v1/activities' ?gear=, ?with= and ?world=, as the web lists take them: ([SQL conditions on Activity a], params, the choices to send).
    first: this is the list's first page, which carries the choices; a later one works out only what it filters by. Gear is for the phone's own
    list alone (gear is one athlete's own) and only while Gear is on; a value that isn't offered is no filter, as on the web."""
    from routes.dashboard import _gear_filter
    from services import together
    from services.activity_filters import ActivityFilters, worlds_been_in
    db, conds, params, choices = get_db(), [], [], {}
    gear, with_, world = ((request.args.get(k) or '').strip() for k in ('gear', 'with', 'world'))
    theirs = f"a.riderId IN ({','.join('?' * len(riders))})", list(riders)
    own = list(riders) == [rider['id']]
    if gear or first:
        gf = _gear_filter(db, rider['id'] if own and features.on('gear', rider['id']) else None, gear)
        if gf['sql']:
            conds.append(gf['sql']); params += gf['params']
        choices['gear_choices'] = [{'group': group, 'choices': [{'value': v, 'label': label} for v, label in opts]} for group, opts in gf['choices']]
    if with_ or first:
        people = together.people(db, *theirs)
        af = ActivityFilters({'with': with_} if people else {}, people)
        conds += af.sql()
        choices['with_choices'] = [{'value': v, 'label': label} for v, label, _ in af.with_choices] if people else []
    if world or first:
        af = ActivityFilters({'world': world}, worlds=worlds_been_in(db, *theirs))
        conds += af.sql()
        choices['world_choices'] = [{'value': v, 'label': label} for v, label, _ in af.world_choices]
    return conds, params, choices if first else {}


@bp.route('/activities', methods=['GET'])
def activity_list():
    """Every activity, rides and the rest, as one newest-first list, paged: ?offset=0&limit=30&sport=Ride&group=run&q=text&rider=&gear=&with=&world=. group is a
    family of the sport tree (services/sports.TREE: ride, run, walk, swim, water, ...), foot (runs and walks, as older apps send it) or a stat
    group (the sport itself); rider is a friend's rider id (GET /api/v1/friends) or 'all' for yours and
    every friend's, and each item says whose it is (rider, own). gear and with are the web lists' (routes/dashboard._gear_filter,
    services/activity_filters.WITH): none, bike-none, kit-none, bike-<id> or kit-<id>, on your own list only; any, none or a rider id. world is a
    Zwift world's (services/activity_filters.worlds_been_in): watopia. The first page has what each can be: gear_choices [{group, choices: [{value,
    label}]}], with_choices and world_choices [{value, label}], [] when there's nothing to offer (no gear or Gear off, a friend's list; nothing
    done together; no activity in a world of Zwift). An older server sends none of them (world_choices: before api 35)."""
    rider = whose.rider()
    if not rider:
        return jsonify({'error': 'no rider'}), 409
    riders = _listed_riders(rider, (request.args.get('rider') or '').strip())
    if riders is None:
        return jsonify({'error': 'not found'}), 404
    try:
        offset = max(0, int(request.args.get('offset', 0))); limit = min(100, max(1, int(request.args.get('limit', 30))))
    except ValueError:
        return jsonify({'error': 'bad paging'}), 400
    sport = (request.args.get('sport') or '').strip().lower()
    group = (request.args.get('group') or '').strip()
    q = (request.args.get('q') or '').strip()[:100]
    who = ','.join('?' * len(riders))
    conds, cond_args, choices = _list_filters(rider, riders, offset == 0)
    src = (
        f"SELECT CAST(id AS TEXT) id, riderId, name, sportType sport, startDateLocal, distance, movingTime, totalElevationGain elev, averageSpeed spd, "
        f"averageHeartrate hr, calories, city, summaryPolyline FROM Activity a WHERE {' AND '.join([f'riderId IN ({who})'] + conds)}")
    where, args = [], list(riders) + cond_args
    theirs = [i for i in riders if i != rider['id']]
    if theirs:
        # A friend's that starts more than a day ahead (sanity.future_start, from a friend on a version that still sends them) would top the
        # list until then: left out. It still opens on its own. The phone's own stay, flagged for the rider to fix.
        from services import sanity
        held, held_args = sanity.not_future_sql(get_db(), f"riderId IN ({','.join('?' * len(theirs))})", theirs)
        where.append(held); args += held_args
    if sport:
        where.append('lower(sport)=?'); args.append(sport)
    if group:
        from services import sports as sp
        names = [r[0] for r in query_db(f'SELECT DISTINCT sportType FROM Activity WHERE riderId IN ({who})', list(riders)) if sp.in_group(r[0], group)]
        if not names:
            return jsonify({'total': 0, 'offset': offset, 'items': [], **choices})
        where.append(f"COALESCE(sport, '') IN ({','.join('?' * len(names))})"); args += [n or '' for n in names]
    if q:
        where.append('(name LIKE ? OR city LIKE ?)'); args += [f'%{q}%', f'%{q}%']
    w = (' WHERE ' + ' AND '.join(where)) if where else ''
    total = query_db(f'SELECT COUNT(*) n FROM ({src}){w}', args, one=True)['n']
    rows = query_db(f'SELECT * FROM ({src}){w} ORDER BY startDateLocal DESC LIMIT ? OFFSET ?', args + [limit, offset])
    def preview(r):
        # ~28-point route outline for the list thumbnail: the summary polyline when there is one (small, and already in the page's query), else
        # the stream (a whole ride's JSON, so only read when it has to be)
        import json as _json
        rid_ = r['id']
        try:
            pts = []
            if r['summaryPolyline']:
                import polyline as pl
                pts = pl.decode(r['summaryPolyline'])
            if not pts:
                row = query_db(f'SELECT {_streams.sql()} FROM Activity WHERE id=?', [rid_], one=True)
                pts = ((_json.loads(row['streams']) if row and row['streams'] else {}).get('latlng') or {}).get('data') or []
            return [[round(p[0], 5), round(p[1], 5)] for p in _downsample(pts, 28)]
        except Exception:
            return []

    from services import sports as sp, together
    withs = together.by_activity(get_db()) if rows else {}          # who each was done with (api 10)
    items = [{'id': r['id'], 'preview': preview(r), 'name': r['name'], 'sport': r['sport'],
              'label': sp.label(r['sport']), 'group': sp.stat_group(r['sport']), 'date': str(r['startDateLocal'])[:19],
              'distance_m': round(r['distance'] or 0), 'moving_s': int(r['movingTime'] or 0), 'elev_m': round(r['elev'] or 0),
              'avg_speed_mps': round(r['spd'] or 0, 2), 'avg_hr': round(r['hr']) if r['hr'] else None,
              'calories': round(r['calories']) if r['calories'] else None, 'city': r['city'],
              'rider': riders.get(r['riderId']), 'own': r['riderId'] == rider['id'],
              'with': [w['name'] for w in withs.get(r['id'], [])]} for r in rows]
    return jsonify({'total': total, 'offset': offset, 'items': items, **choices})


def _downsample(seq, n):
    if not seq:
        return []
    step = max(1, -(-len(seq) // n))
    out = seq[::step]
    if seq[-1] is not out[-1]:
        out.append(seq[-1])
    return out


@bp.route('/sensors', methods=['POST'])
def post_sensors():
    """A phone's motion-sensor recording (JSON: client_id, fields, rows, mount, device, sensors_only): kept as a sidecar and attached to the ride that overlaps it in time.
    Idempotent per client_id. See services/sensors.py."""
    from services import sensors
    rider = whose.rider()
    if not rider:
        return jsonify({'error': 'no rider'}), 409
    payload = request.get_json(silent=True)
    db = get_db()
    res, err = sensors.store(db, rider['id'], payload)
    if err:
        return jsonify({'error': err}), 400
    db.commit()
    return jsonify(res)


@bp.route('/live', methods=['POST', 'GET'])
def live():
    """POST: the phone's live position/speed/sensors while it records ({state: riding|idle, recording, lat, lng, speed_mps, distance_m, elapsed_s,
    alt_m, accuracy_m, sport, battery_pct, sensors: {rough, tilt, press}}). Published to Home Assistant by services/live.py, and kept for the
    recording's live tracking link if it has one. GET: the last reading (for debugging)."""
    from services import live as live_svc
    if request.method == 'GET':
        return jsonify(live_svc.snapshot(whose.rider_id()) or {})
    c = live_svc.update(request.get_json(silent=True), whose.rider_id())
    return jsonify({'ok': True, 'state': c['state']})


def _share_json(db, row, url):
    from services import live_share as share_svc
    return {'id': row['id'], 'url': url, 'recording': row['recording'], 'expires_at': row['expiresAt'], 'ended': bool(row['endedAt']),
            'send_every_s': 5, 'contacts': share_svc.recipients(db, row['id']),
            'route': {'id': row['routeId'], 'shown': bool(row['showRoute'])} if row['routeLine'] else None}


@bp.route('/live/share', methods=['GET', 'POST', 'DELETE'])
def live_share():
    """POST {recording, sport, track: [[lat, lng, epoch s], ...], route, show_route}: a live tracking link for the recording in progress, or
    the one it already has: {id, url, expires_at, created, contacts, route}. `track` is what was recorded before sharing began, so the page
    has the track so far. `route`: the id of the rider's saved route being followed (GET /planner/routes), whose copy the share keeps, with
    progress along it and a finish time; `show_route` true draws it on the page too. `route` in the answer is {id, shown}, or null when none
    was given or it isn't the rider's. 409
    with {error, settings_url} when there's no outside address anyone could open it on. A new link is emailed to the rider's contacts ticked
    for live links, by the worker: `contacts` is [{name, state: sending|sent|failed, error}], and GET ?recording= gives the share again, for
    the phone to ask until nobody is left at "sending". DELETE {recording} (or ?recording=): stop sharing it, the link ending at once. The
    rider is the default rider, as for the rest of /api/v1."""
    from flask import g
    from services import live_share as share_svc
    rider = whose.rider()
    if not rider:
        return jsonify({'error': 'no rider'}), 409
    body = request.get_json(silent=True)
    body = body if isinstance(body, dict) else {}
    recording = body.get('recording', request.args.get('recording'))
    db = get_db()
    if request.method == 'DELETE':
        return jsonify({'stopped': share_svc.stop(db, rider['id'], recording)})
    if request.method == 'GET':
        row = share_svc.open_share(db, rider['id'], recording)
        token = share_svc.token_of(row)
        base, _ = share_svc.link_base()
        if not row or not token or not base:
            return jsonify({'error': 'This recording has no live link.'}), 404
        return jsonify(_share_json(db, row, share_svc.link(base, token)))
    base, why = share_svc.link_base()
    if not base:
        return jsonify({'error': why, 'settings_url': share_svc.SETTINGS_PATH}), 409
    route, show = body.get('route'), body.get('show_route')
    row, token, created = share_svc.start(db, rider['id'], recording, sport=body.get('sport'), device_id=getattr(g, 'device_id', None),
                                          track=body.get('track'), route=route, show_route=None if show is None else show is True)
    if token is None:               # one already running whose token this server can't open: end it and start again
        share_svc.stop(db, rider['id'], share_id=row['id'])
        row, token, created = share_svc.start(db, rider['id'], recording, sport=body.get('sport'), device_id=getattr(g, 'device_id', None),
                                              track=body.get('track'), route=route, show_route=show is True)
    if created:                     # once per share: the running one given again is not sent again
        share_svc.send_to_contacts(db, row)
    return jsonify(dict(_share_json(db, row, share_svc.link(base, token)), created=created)), 201 if created else 200


@bp.route('/contacts', methods=['GET', 'POST'])
def contacts_list():
    """The rider's contacts (services/contacts.py), each emailed the live tracking link as it starts, and a safety alert, when ticked for
    them. GET: {contacts: [{id, name, email, live_links, safety_alerts}], email: {ready, error, settings_url}, safety: {after_min, choices}},
    `email` saying whether the server can send any, `safety` how long stopped before an alert and what it can be (an older server sends no
    `safety`). POST {name, email, live_links, safety_alerts}: add one; 201 with it, or 400 {error} fit to show."""
    from services import contacts, mail
    rider = whose.rider()
    if not rider:
        return jsonify({'error': 'no rider'}), 409
    db = get_db()
    if request.method == 'GET':
        ok, why = mail.ready(db)
        return jsonify({'contacts': contacts.listing(db, rider['id']),
                        'email': {'ready': ok, 'error': why, 'settings_url': mail.SETTINGS_PATH},
                        'safety': {'after_min': contacts.safety_after_min(db, rider['id']), 'choices': list(contacts.SAFETY_CHOICES)}})
    body = request.get_json(silent=True)
    body = body if isinstance(body, dict) else {}
    try:
        made = contacts.add(db, rider['id'], body.get('name'), body.get('email'), live_links=body.get('live_links', True) is not False,
                            safety_alerts=body.get('safety_alerts') is True)
    except ValueError as e:
        return jsonify({'error': str(e)}), 400
    return jsonify(made), 201


@bp.route('/contacts/safety', methods=['PUT'])
def contacts_safety():
    """PUT {after_min}: how many minutes stopped (one of contacts.SAFETY_CHOICES) before a safety alert; {after_min, choices}, or 400 {error}."""
    from services import contacts
    rider = whose.rider()
    if not rider:
        return jsonify({'error': 'no rider'}), 409
    body = request.get_json(silent=True)
    body = body if isinstance(body, dict) else {}
    try:
        minutes = contacts.set_safety_after_min(get_db(), rider['id'], body.get('after_min'))
    except ValueError as e:
        return jsonify({'error': str(e)}), 400
    return jsonify({'after_min': minutes, 'choices': list(contacts.SAFETY_CHOICES)})


@bp.route('/contacts/<int:contact_id>', methods=['PATCH', 'DELETE'])
def contact_one(contact_id):
    """PATCH {name, email, live_links, safety_alerts} (any of them): change a contact; 400 {error} fit to show. DELETE: remove it."""
    from services import contacts
    rider = whose.rider()
    if not rider:
        return jsonify({'error': 'no rider'}), 409
    db = get_db()
    if request.method == 'DELETE':
        if not contacts.remove(db, rider['id'], contact_id):
            return jsonify({'error': 'not found'}), 404
        return jsonify({'deleted': True})
    body = request.get_json(silent=True)
    body = body if isinstance(body, dict) else {}
    links, safety = body.get('live_links'), body.get('safety_alerts')
    try:
        made = contacts.update(db, rider['id'], contact_id, name=body.get('name'), email=body.get('email'),
                               live_links=None if links is None else bool(links), safety_alerts=None if safety is None else bool(safety))
    except ValueError as e:
        return jsonify({'error': str(e)}), 400
    if made is None:
        return jsonify({'error': 'not found'}), 404
    return jsonify(made)


@bp.route('/activities/<rid>')
def activity_detail(rid):
    """One activity of any sport: all the stats, a route for the map and small elevation/speed/heart-rate series. A friend's opens too, with own
    false, their name and when it was synced (services/friend_rides), for the app to show and leave unchanged."""
    import json as _json
    from services.friend_rides import FRIEND_RIDERS_SQL, friend_of
    rider = whose.rider()
    if not rider:
        return jsonify({'error': 'no rider'}), 409
    row = query_db(f'SELECT *, {_streams.sql()} FROM Activity WHERE id=? AND (riderId=? OR riderId IN ({FRIEND_RIDERS_SQL}))', [rid, rider['id']], one=True)
    if not row:
        return jsonify({'error': 'not found'}), 404
    r = dict(row)
    everyone = whose.colours()                     # each athlete's colour, for the line and those it was done with (api 11)
    friend = friend_of(get_db(), r['id']) if r['riderId'] != rider['id'] else None
    try:
        streams = _json.loads(r.get('streams') or '{}')
    except Exception:
        streams = {}
    from services.checks import distance as _distance_check     # without what a faulty speed sensor made up, as distance_m is (unless kept)
    from services import sensor_distance
    streams = sensor_distance.with_distance(streams, r.get('sportType'), r.get('distance'))       # as the web page
    streams = _distance_check.shown_streams(get_db(), r.get('id'), streams, r.get('sportType'))
    coords = (streams.get('latlng') or {}).get('data') or []
    if not coords and r.get('summaryPolyline'):
        try:
            import polyline as pl
            coords = pl.decode(r['summaryPolyline'])
        except Exception:
            coords = []
    dist = (streams.get('distance') or {}).get('data') or []
    from services import activity_detail as _detail, phone_checks, sports, zwift_routes
    track = _downsample(list(zip(coords, _detail.track_places(coords, streams))), 700)
    recorded = (streams.get('latlng') or {}).get('data') or []          # not the summary's line, which a link doesn't use
    can_share = not friend and len(recorded) > 1 and not sports.is_virtual(r.get('sportType'))
    can_crop = not friend and len((streams.get('time') or {}).get('data') or []) > 2       # as the web page's menu (activities._can_crop)
    from services import auto_analyse
    found = [] if friend else phone_checks.add_places(_findings(r['id'], rider['id'], inputs=request.args.get('inputs') == '1'), streams, _downsample)

    def series(key):
        vals = (streams.get(key) or {}).get('data') or []
        if len(vals) < 5:
            return None
        idx = list(range(len(vals)))
        keep = sorted({*_downsample(idx, 150), *(i for i in phone_checks.spike_points(found, key) if i < len(vals))})
        keep = [i for i in keep if vals[i] is not None]             # a gap of the sensor: the apps read numbers only
        return [{'d': round(dist[i]) if i < len(dist) else i, 'v': round(vals[i], 2), 'i': i} for i in keep]

    def num(k, nd=None):
        v = r.get(k)
        return None if v is None else (round(v, nd) if nd is not None else v)

    dups = []
    if is_ride(r['sportType']) and not friend:
        from services import duplicates
        for d in duplicates.parked_for(get_db(), str(r['id'])):
            try:
                o = _json.loads(d['rowJson'])
            except ValueError:
                continue
            dups.append({'id': d['id'], 'source': duplicates.source_label({**o, 'id': d['id']}), 'reason': d['reason'], 'date': str(o.get('startDateLocal'))[:19], 'distance_m': round(o.get('distance') or 0),
                         'moving_s': o.get('movingTime'), 'avg_hr': o.get('averageHeartrate'), 'avg_watts': o.get('averageWatts')})

    return jsonify({
        'duplicates': dups,
        'can_share': can_share,         # its line, on a link anyone can open (GET /shares/activity/<id>), as the web page's Share (api 20)
        'can_crop': can_crop,           # GET and POST /activities/<id>/crop (api 25)
        'own': not friend, 'rider': friend['name'] if friend else rider['name'],
        'synced': str(r.get('updatedAt') or r.get('createdAt'))[:19] if friend else None,
        'id': str(r['id']), 'name': r.get('name'), 'sport': r.get('sportType'),
        'date': str(r.get('startDateLocal'))[:19], 'city': r.get('city'), 'source': r.get('source'), 'commute': r.get('commute') == 1,
        'timezone': tz.zone_name(r.get('timezone')), 'away_zone': tz.away_label(r),       # where it started (IANA), and its short name when not home
        'distance_m': num('distance', 0), 'moving_s': r.get('movingTime'), 'elapsed_s': r.get('elapsedTime'), 'elev_m': num('totalElevationGain', 0),
        'avg_speed_mps': num('averageSpeed', 2), 'max_speed_mps': num('maxSpeed', 2),
        'avg_hr': num('averageHeartrate', 0), 'max_hr': num('maxHeartrate', 0),
        'avg_watts': num('averageWatts', 0), 'max_watts': num('maxWatts', 0), 'kj': num('kilojoules', 0), 'cadence': num('averageCadence', 0),
        'calories': num('calories', 0), 'steps': r.get('steps'),
        'running_form': _detail.running_form(streams, r.get('sportType')),      # {stride_m, contact_ms, oscillation_cm}, or null (api 39)
        'suffer': num('sufferScore', 0),
        'weather': {'summary': r.get('weatherSummary'), 'temp_c': num('weatherTempC', 1), 'wind_kph': num('weatherWindKph', 0), 'rain_mm': num('weatherRainMm', 1)},
        'description': r.get('description'), 'notes': r.get('notes'), 'kudos': r.get('aiKudos'),
        'analysing': not friend and auto_analyse.is_pending(r['id'], get_db()),      # a new activity's analysis is on its way (api 25)
        'track': [[round(c[0], 6), round(c[1], 6)] for c, _ in track],
        'track_i': [i for _, i in track],       # where each is in the streams, as the i of a point in series: a chart's point on the map (api 42)
        'zwift_world': _zwift_world(r.get('sportType'), coords),
        'zwift_route': zwift_routes.of(get_db(), r['id'], r.get('name'), r.get('sportType')),     # {slug, name, laps, text}, or null (api 35)
        'series': {'elevation': series('altitude'), 'speed': series('velocity_smooth'), 'heartrate': series('heartrate'), 'watts': series('watts')},
        'sensors': __import__('services.sensors', fromlist=['for_ride']).for_ride(get_db(), str(r['id'])),
        'label': __import__('services.sports', fromlist=['label']).label(r.get('sportType')),
        'photos': _friend_photo_list(r['id']) if friend else _photo_list(r['id']),
        'photo_span': None if friend else _photo_span(r['id']),
        'findings': found, 'changes': [] if friend else phone_checks.changes(get_db(), r['id']),
        'with': _with(r, everyone),
        'track_colour': _colour_name(whose.colour_of(r['riderId'], everyone)),
        **_segments_json(r, coords),
    })


def _colour_name(var):
    """'--c-blue' -> 'blue', '--accent' -> 'accent': a person's colour (whose.colours) as the apps name it."""
    return var.removeprefix('--c-').removeprefix('--')


def _with(r, everyone):
    """Who an activity was done with (services/together.for_activity), for the apps (api 10), with their colours and tracks (api 11)."""
    from services import together
    people = together.for_activity(get_db(), r['id'], own_s=r.get('movingTime') or r.get('elapsedTime'))
    lines = together.tracks(get_db(), [w['activity_id'] for w in people]) if people else {}
    return [{'activity_id': w['activity_id'], 'rider_id': w['rider_id'], 'rider': w['name'], 'own': w['own'], 'shared_s': w['shared_s'],
             'shared_m': round(w['shared_m']) if w['shared_m'] is not None else None, 'text': w['text'],
             'colour': _colour_name(whose.colour_of(w['rider_id'], everyone)), 'track': _downsample(lines.get(w['activity_id'], []), 700)}
            for w in people]


@bp.route('/activities/<rid>/together/<other>')
def activity_together(rid, other):
    """Two activities done together side by side (services/together.side_by_side), as the web's compare view (api 11). Either may be a
    friend's: the first must be the rider's own or a friend's, as /activities/<id>; side_by_side keeps the second to those shown."""
    from services import together
    from services.friend_rides import FRIEND_RIDERS_SQL
    rider = whose.rider()
    if not rider:
        return jsonify({'error': 'no rider'}), 409
    if not query_db(f'SELECT 1 FROM Activity WHERE id=? AND (riderId=? OR riderId IN ({FRIEND_RIDERS_SQL}))', [rid, rider['id']], one=True):
        return jsonify({'error': 'not found'}), 404
    data = together.side_by_side(get_db(), rid, other)
    if not data:
        return jsonify({'error': 'not done together'}), 404
    everyone = whose.colours()
    for p in data['people']:
        p['rider'] = p.pop('name')
        p.pop('avatar', None)
        p['own'] = p['rider_id'] == rider['id']
        p['colour'] = _colour_name(whose.colour_of(p['rider_id'], everyone))
    return jsonify(data)


def _findings(activity_id, rider_id, inputs=False):
    """What was checked on one of the rider's activities that wants an answer or can be undone (services/checks.findings): a list, so the other
    checks join it with the same shape and answers as they move onto services/checks, and the apps need no change for each. Looks wrong,
    the sport, the climb against the map, the uplift day and the gear of an activity recorded twice, so far. inputs: the app can give an input that has no default (?inputs=1),
    so those answers are listed; an older app is never shown a button it can't send. "Looks wrong"'s Delete is the web page's only: the apps
    delete an activity from its menu."""
    from services import checks
    return checks.findings(get_db(), activity_id, rider_id, inputs=inputs)


@bp.route('/activities/<rid>/findings/<kind>/<answer>', methods=['POST'])
def answer_finding(rid, kind, answer):
    """Answer one of an activity's findings with an id from its answers (services/checks.answer, as the web page's To check card does). 'climb':
    'stretches' and 'ground' (the ground's heights only where the recording left it, or throughout), 'keep' (as recorded), and 'undo' or
    'revert' (back to the recorded heights). 'uplift': 'uplift' (with {"input": [{t0, t1, ticked}]} the lifts ticked), 'keep' and 'undo'.
    'sport': 'use', 'garmin', 'other', 'power' or 'pace', 'keep' and 'undo'. 'merged_gear': 'use', 'keep' and 'undo'.
    404 for an activity that isn't the rider's, or a kind or answer there isn't; 409 when it isn't waiting for that answer, or its input
    makes no sense. Replies {id, elev_m (the climb now), findings (the activity's, after the answer)}."""
    from services import checks
    rider = whose.rider()
    if not rider or not _own_activity(rid):
        return jsonify({'error': 'not found'}), 404
    db = get_db()
    given = (request.get_json(silent=True) or {}).get('input')
    if kind == 'looks_wrong' and answer == 'delete':
        return jsonify({'error': 'Delete the activity itself: DELETE /api/v1/activities/<id>'}), 404
    try:
        kept = checks.answer(db, rid, rider['id'], kind, answer, given)
    except LookupError:
        return jsonify({'error': f'There is no answer {answer!r} for {kind!r}'}), 404
    except checks.NotWaiting as exc:
        return jsonify({'error': str(exc)}), 409
    except ValueError as exc:
        db.rollback()
        return jsonify({'error': str(exc)}), 409
    now = kept if isinstance(kept, str) else rid
    row = db.execute('SELECT totalElevationGain FROM Activity WHERE id=?', [now]).fetchone()
    return jsonify({'id': str(now), 'elev_m': None if not row or row[0] is None else round(row[0]),
                    'findings': _findings(now, rider['id'], inputs=request.args.get('inputs') == '1')})


@bp.route('/activities/<rid>/changes/<int:change_id>/undo', methods=['POST'])
def undo_change(rid, change_id):
    """Undo one of an activity's changes (services/checks.undo), as the web page's Changes card does (api 17). 404 for an activity that isn't the
    rider's, 409 {error} when it can't be undone. Replies as an answer does: {id, elev_m, findings}."""
    from services import checks
    rider = whose.rider()
    if not rider or not _own_activity(rid):
        return jsonify({'error': 'not found'}), 404
    db = get_db()
    try:
        checks.undo(db, rid, rider['id'], change_id)
    except (checks.NotWaiting, ValueError) as exc:
        db.rollback()
        return jsonify({'error': str(exc)}), 409
    row = db.execute('SELECT totalElevationGain FROM Activity WHERE id=?', [rid]).fetchone()
    return jsonify({'id': str(rid), 'elev_m': None if not row or row[0] is None else round(row[0]),
                    'findings': _findings(rid, rider['id'], inputs=request.args.get('inputs') == '1')})


@bp.route('/activities/<rid>/crop', methods=['GET', 'POST'])
def crop_screen(rid):
    """Cut the start or the end off one of the athlete's activities (services/crop.py), as the web's Crop page (routes/activities.crop_page). GET is
    what the screen draws; POST {start, end, last}, seconds into the recording, crops it. last is the recording's end as GET gave it: a second
    POST after a lost reply finds a shorter recording and is refused, where its seconds would cut into what is left. Replies as an answer does:
    {id, elev_m, findings}. 404 for an activity that isn't the athlete's, 409 {error} when it can't be cropped (there) (api 25)."""
    import json as _json
    import math
    from services import crop
    rider = whose.rider()
    if not rider or not _own_activity(rid):
        return jsonify({'error': 'not found'}), 404
    db = get_db()
    row = db.execute(f'SELECT *, {_streams.sql()} FROM Activity WHERE id=?', [rid]).fetchone()
    try:
        streams = _json.loads(row['streams'] or '{}') or {}
    except ValueError:
        streams = {}
    why = crop.why_not(row, streams)
    if why:
        return jsonify({'error': why}), 409
    if request.method == 'GET':
        return jsonify(crop.page(row, streams, points=CROP_POINTS))
    body = request.get_json(silent=True)
    given = [body.get(k) if isinstance(body, dict) else None for k in ('start', 'end', 'last')]
    if any(isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v) for v in given):
        return jsonify({'error': 'start, end and last must be seconds into the recording'}), 400
    start, end, last = given
    if abs(streams['time']['data'][-1] - last) > 0.5:
        return jsonify({'error': 'The recording changed after you opened this screen, thus Headwind did not crop it. Open the activity again.'}), 409
    try:
        crop.apply(db, rid, start, end)
    except crop.CantCrop as exc:
        db.rollback()
        return jsonify({'error': str(exc)}), 409
    db.commit()
    from services.ingest import after_ride_removed
    after_ride_removed()                                # the Home Assistant totals follow its new figures, as on the web
    elev = db.execute('SELECT totalElevationGain FROM Activity WHERE id=?', [rid]).fetchone()[0]
    return jsonify({'id': str(rid), 'elev_m': None if elev is None else round(elev),
                    'findings': _findings(rid, rider['id'], inputs=request.args.get('inputs') == '1')})


@bp.route('/activities/<rid>/analysis', methods=['POST'])
def write_analysis(rid):
    """The AI coach writes its analysis of one of the athlete's own activities, or writes it again, as the web page's button (routes/kudos.kudos), in
    the personality last chosen there. Replies {kudos: the text}. 404 for an activity that isn't the athlete's, 409 while a new activity's
    analysis is already being written, 400 {error} with no AI provider or when it declined (api 25)."""
    from services import auto_analyse, logs
    from services.ai import AIDeclined, AIUnavailable, analyse_ride
    if not _own_activity(rid):
        return jsonify({'error': 'not found'}), 404
    db = get_db()
    if auto_analyse.is_pending(rid, db):
        return jsonify({'error': 'The AI coach analyses this activity now. Look again in a minute.'}), 409
    activity = db.execute(f'SELECT *, {_streams.sql()} FROM Activity WHERE id=?', [rid]).fetchone()
    try:
        return jsonify({'kudos': analyse_ride(db, activity)})
    except (AIUnavailable, AIDeclined) as e:            # our own words: no key set, or the model said no
        return jsonify({'error': str(e)}), 400
    except Exception:
        log.exception('AI analysis failed')
        return jsonify({'error': logs.failed('The AI analysis failed')}), 500


@bp.route('/findings')
def findings_list():
    """The To check list (services/phone_checks.listed, api 17): ?status=open (or fixed, auto, kept) &kind=&offset=0&limit=30, limit=0 for the
    counts alone. 400 for a status, kind or paging that makes no sense."""
    from services import phone_checks
    rider = whose.rider()
    if not rider:
        return jsonify({'error': 'no rider'}), 409
    try:
        offset, limit = max(0, int(request.args.get('offset', 0))), min(100, max(0, int(request.args.get('limit', 30))))
    except ValueError:
        return jsonify({'error': 'bad paging'}), 400
    try:
        return jsonify(phone_checks.listed(get_db(), rider['id'], request.args.get('status') or 'open', request.args.get('kind') or None, offset, limit))
    except ValueError as exc:
        return jsonify({'error': str(exc)}), 400


@bp.route('/activities/<rid>/matched')
def activity_matched(rid):
    """The activity against the others on its route, as the web page's Same route card (services/matched.compare): {matched: null} when it
    has no route or nobody else has been that way, else {matched: {total (this one too), rank (1 the quickest moving time), first (the date of
    the first time), median_s and delta_s (this one's moving time minus that median; below 0 is quicker) and wins, over recent_count (the
    RECENT before it), best {id, date, moving_s}, series [{id, date, moving_s, speed_mps, current}] oldest first for the chart, and recent
    [{id, name, sport, date, distance_m, moving_s, wind}] newest first, the times before this one, or since it when it's the first}}. A
    friend's opens as its detail does. Asked for after the detail, as the web page does, since it can take a moment."""
    from services import matched
    from services.friend_rides import FRIEND_RIDERS_SQL
    rider = whose.rider()
    if not rider:
        return jsonify({'error': 'no rider'}), 409
    if not query_db(f'SELECT 1 FROM Activity WHERE id=? AND (riderId=? OR riderId IN ({FRIEND_RIDERS_SQL}))', [rid, rider['id']], one=True):
        return jsonify({'error': 'not found'}), 404
    m = matched.compare(get_db(), rid)
    if not m:
        return jsonify({'matched': None})

    def row(r):
        return {'id': str(r['id']), 'name': r.get('name'), 'sport': r.get('sportType'), 'date': str(r['startDateLocal'])[:19],
                'distance_m': round(r['distance'] or 0), 'moving_s': r['movingTime'], 'wind': r.get('weatherWindRel')}
    b = m['best']
    return jsonify({'matched': {
        'total': m['total'], 'rank': m['rank'], 'first': str(m['first'])[:10],
        'median_s': m['median'], 'delta_s': m['delta'], 'wins': m['wins'], 'recent_count': len(m['recent']),
        'best': {'id': str(b['id']), 'date': str(b['startDateLocal'])[:10], 'moving_s': b['movingTime']},
        'series': [{'id': str(p['id']), 'date': p['d'], 'moving_s': p['secs'], 'speed_mps': round(p['mps'], 3) if p['mps'] else None,
                    'current': p['current']} for p in m['series']],
        'recent': [row(r) for r in (m['recent'] or m['others'][:20])],
    }})


def _segments_json(activity, coords):
    """The activity page's segment table for the app (routes/activities.segment_table): `segments`, its efforts in the order done, each with its lap
    when the segment was done more than once, its change since the effort before (trend: dir up is faster, delta_s) and the other riders' fastest
    that day; `segment_rate`, how their speed reads (speed, pace or swim). segments is null where the web shows no table: Segments switched off,
    no map, or a sport with none (an indoor ride, a pool swim)."""
    from routes.activities import segment_table
    from services import sports
    family = sports.family_of(get_db(), activity['id'])
    if not (features.on('segments') and coords and family):
        return {'segments': None, 'segment_rate': None}
    t = segment_table(activity)

    def trend(x):
        return x and {'dir': x['dir'], 'delta_s': x['delta']}

    return {'segment_rate': sports.rate_style(group=family), 'segments': [{
        'id': e['id'], 'segment_id': e['seg_id'], 'name': e['seg_name'], 'distance_m': e['distanceM'] and round(e['distanceM']),
        'elapsed_s': e['elapsedSecs'], 'avg_speed_mps': e['avgSpeedMps'] and round(e['avgSpeedMps'], 2), 'pr': bool(e['isPR']),
        'approx': bool(e['approx']), 'lap': t['seg_laps'].get(e['id']), 'trend': trend(t['seg_trends'].get(e['id'])),
        'rivals': [{'name': x['rider_name'], 'elapsed_s': x['elapsedSecs'], 'pr': bool(x['isPR']),
                    'trend': trend(t['rival_trends'].get(x['rider_id'], {}).get(e['seg_id']))}
                   for x in sorted(t['seg_rivals'].get(e['seg_id'], []), key=lambda x: x['elapsedSecs'])],
    } for e in t['seg_efforts']]}


@bp.route('/segments')
def segment_list():
    """The segments of one family, newest first, as the Segments page lists them (routes/segments.listing): {sport, sports: [{key, label, icon,
    count}], only, segments: [{id, name, distance_m, efforts, best_s, pr_date, fastest: [names], held_label, private}]}. efforts, best_s and
    pr_date are this athlete's own. Without ?sport= it is the first family that has a segment. ?only=bike or ebike on ride segments."""
    from routes import segments as seg_page
    if not whose.rider():
        return jsonify({'error': 'no rider'}), 409
    db = get_db()
    asked = seg_page.family_asked(request.args.get('sport'))
    tabs = seg_page.family_tabs(db, asked)
    sport = asked or next((t['family'] for t in tabs if t['n']), 'ride')
    only = seg_page.only_asked(sport, request.args.get('only'))
    segs, fastest, held = seg_page.listing(db, sport, only)
    return jsonify({
        'sport': sport, 'sports': [{'key': t['family'], 'label': t['label'], 'icon': t['icon'], 'count': t['n']} for t in tabs], 'only': only,
        'segments': [{
            'id': s['id'], 'name': s['name'], 'distance_m': s['distanceM'] and round(s['distanceM']), 'efforts': s['effort_count'],
            'best_s': s['best_secs'], 'pr_date': s['pr_date'], 'fastest': [k['rider_name'] for k in fastest.get(s['id'], [])],
            'held_label': held[s['id']]['label'], 'private': bool(s['private']),
        } for s in segs],
    })


@bp.route('/segments/<int:sid>')
def segment_detail(sid):
    """One segment for the app's segment screen, from what its web page reads (routes/segments.detail): name, family and how its speed reads,
    distance, climb, gradient and difficulty, its line (null when there's none to draw, as the web page says) and ends, whose it is (mine
    false for one only a friend sends, which the app shows and leaves unchanged), and every shown athlete's efforts, fastest first, each with
    its activity, whether it's this athlete's (own), its lap and PR, and paused_s (api 26): the seconds the athlete stood still in it, which
    elapsed_s includes, 0 for no stop and null when Headwind does not know. On a ride segment ?only=bike or ebike keeps the pedal or e-bike
    efforts, as the web's chips do, and classes counts each. no_efforts (api 41) is why it has none (services/segment_no_efforts.for_phone), or
    null when it has some, when Headwind still looks for them, and when no activity goes along it."""
    from routes import segments as seg_page
    from services import segment_no_efforts, segment_sources, sports
    from services.segments import lap_numbers, seg_sport
    rider = whose.rider()
    if not rider:
        return jsonify({'error': 'no rider'}), 409
    db = get_db()
    seg, map_data = seg_page.load_segment(db, sid)
    if not seg:
        return jsonify({'error': 'not found'}), 404
    family = seg_sport(seg)
    efforts, classes, only = seg_page.segment_efforts(seg, family, request.args.get('only'))
    laps = lap_numbers(efforts)
    held = segment_sources.holders(db, [sid])[sid]
    races = [r[0] for r in db.execute('''SELECT DISTINCT c.name FROM ChallengeSegment cs JOIN Challenge c ON c.id = cs.challengeId
                                         WHERE cs.segmentId=? AND c.dismissed=0 ORDER BY c.endDate DESC''', [sid])]
    speeds = [e['avgSpeedMps'] for e in efforts if e['avgSpeedMps'] is not None]
    matching = seg_page.scanning(db, sid) is not None
    dist, gain = seg['distanceM'], seg['elevationGainM']

    def point(p):
        return p and [round(p[0], 6), round(p[1], 6)]

    return jsonify({
        'id': seg['id'], 'name': seg['name'], 'sport': family, 'sport_label': sports.SEGMENT_FAMILY_LABELS[family],
        'rate': sports.rate_style(group=family),
        'distance_m': dist and round(dist), 'elev_gain_m': gain and round(gain, 1),
        'gradient_pct': round(gain / dist * 100, 1) if gain and dist else None,
        'difficulty': seg_page.segment_difficulty(seg, family)[0],
        'mine': segment_sources.ours(seg), 'held_label': None if seg['challengeOnly'] else held['label'],
        'friends': [f[1] for f in held['friends']], 'private': bool(seg['private']), 'challenge_only': bool(seg['challengeOnly']),
        'races': races, 'matching': matching,
        'no_efforts': segment_no_efforts.for_phone(db, seg) if not efforts and not only and not matching else None,
        'start': point(map_data['start']), 'end': point(map_data['end']),
        'line': [point(p) for p in _downsample(map_data['shape'], 700)] if map_data['shape'] else None,
        'only': only, 'classes': classes if family == 'ride' else None,
        'stats': {'total': len(efforts), 'avg_s': round(sum(e['elapsedSecs'] for e in efforts) / len(efforts)) if efforts else None,
                  'avg_speed_mps': round(sum(speeds) / len(speeds), 2) if speeds else None},
        'efforts': [{
            'id': e['id'], 'activity_id': str(e['activityId']), 'activity_name': e['ride_name'], 'sport': e['sportType'],
            'date': e['activityDate'], 'elapsed_s': e['elapsedSecs'], 'avg_speed_mps': e['avgSpeedMps'] and round(e['avgSpeedMps'], 2),
            'paused_s': e['pausedSecs'],
            'pr': bool(e['isPR']), 'approx': bool(e['approx']), 'lap': laps.get(e['id']), 'ebike': e['cls'] == 'ebike',
            'rider': e['rider_name'], 'own': e['rider_id'] == rider['id'],
        } for e in efforts],
    })


@bp.route('/segments/<int:sid>/efforts/<int:eid>')
def segment_effort(sid, eid):
    """One effort on a segment for the apps, as its web page has it (services/segment_compare.compare; api 40): the effort and the one it is
    compared with (?with=, else the usual one) in efforts, each with its stops, and the seconds since its start, speed, hr and power at each
    place of grid_m (metres along the segment, whose points are line); ahead_s there, less than 0 when behind; the stretches where the
    most was gained and lost; summary and notes in words; and choices, the efforts to compare with."""
    from routes import segments as seg_page
    if not whose.rider():
        return jsonify({'error': 'no rider'}), 409
    page = seg_page.load_effort(get_db(), sid, eid)[1]
    return jsonify(page) if page else (jsonify({'error': 'not found'}), 404)


def _pace(db, rider_id, sport):
    """{flat_s_per_m, climb_s_per_m} for the athlete in this sport (route_time.rates: their own activities of the last 90 days, else typical
    figures scaled by how quick they are), for the finish time before there's a recent pace of the day's own; None with nothing to go on."""
    from services import route_time
    got = route_time.rates(db, rider_id, sport) if sport else None
    return {'flat_s_per_m': round(got[0], 4), 'climb_s_per_m': round(got[1], 3)} if got else None


@bp.route('/routes')
def route_list():
    """The rider's saved routes (services/planned_routes.py), newest first, for the phone's and the Watch's route picker: {routes: [{id, name,
    sport, distance_m, climb_m, created_at, outline}]}, outline a thumbnail's [[lat, lng], ...] (route_library.outline). ?sport= (a sport as
    the app records it: Ride, Run, OpenWaterSwim) keeps only the routes for it (route_library.suits: the same family, or no sport at all)."""
    from services import route_library
    rider = whose.rider()
    if not rider:
        return jsonify({'error': 'no rider'}), 409
    sport = (request.args.get('sport') or '').strip() or None
    rows = get_db().execute('SELECT id, name, sportType, distance, elevationGain, createdAt, track, waypoints FROM PlannedRoute '
                            'WHERE riderId = ? ORDER BY createdAt DESC, id DESC', [rider['id']]).fetchall()
    out = []
    for r in rows:
        if sport and not route_library.suits(r['sportType'], sport):
            continue
        line = route_library.outline(r)
        if len(line) < 2:
            continue
        out.append({'id': r['id'], 'name': r['name'], 'sport': r['sportType'], 'distance_m': round(r['distance'] or 0),
                    'climb_m': round(r['elevationGain']) if r['elevationGain'] is not None else None,
                    'created_at': r['createdAt'], 'outline': line})
    return jsonify({'routes': out})


@bp.route('/routes/<int:route_id>')
def route_detail(route_id):
    """One of the rider's routes to follow: {id, name, sport, distance_m, climb_m, created_at, line, turns, pace, predicted_s}. line: what a live link
    following it keeps (live_share.route_line), [[lat, lng, metres along, metres climbed so far], ...], the climb left out when the route has
    no heights, simplified to at most 5,000 points, so the phone, the Watch and the live page agree on where along it the athlete is. turns:
    [{at (metres along the line), lat, lng, way ('left', 'right', 'sharp_left', 'sharp_right' or 'around'), text ('Turn left')}], [] for none
    (route_turns.turns). pace:
    the athlete's (_pace) for ?sport= (what they're recording), else the route's sport. predicted_s: the time the route's page predicts
    (route_time.predict), or for another sport than the route's, its distance and climb at that pace; None when there's none. 404 for a
    route that isn't the rider's."""
    from services import live_share, route_time, route_turns, sports
    rider = whose.rider()
    if not rider:
        return jsonify({'error': 'no rider'}), 409
    db = get_db()
    got = live_share.route_line(db, rider['id'], route_id)
    if not got:
        return jsonify({'error': 'No such route'}), 404
    line, route_sport = got
    r = db.execute('SELECT name, distance, elevationGain, createdAt FROM PlannedRoute WHERE id=?', [route_id]).fetchone()
    want = (request.args.get('sport') or '').strip() or route_sport
    pace = _pace(db, rider['id'], want)
    if want and route_sport and sports.canonical(want) == sports.canonical(route_sport):
        pred = (route_time.predict(db, route_id) or {}).get('secs')
    elif pace:
        climb = line[-1][3] if len(line[-1]) > 3 else 0
        pred = max(60, round((line[-1][2] * pace['flat_s_per_m'] + climb * pace['climb_s_per_m']) / 60) * 60)
    else:
        pred = None
    return jsonify({'id': route_id, 'name': r['name'], 'sport': route_sport, 'distance_m': round(r['distance'] or line[-1][2]),
                    'climb_m': round(r['elevationGain']) if r['elevationGain'] is not None else None, 'created_at': r['createdAt'],
                    'line': line, 'turns': route_turns.turns(line), 'pace': pace, 'predicted_s': pred})


@bp.route('/training')
def training():
    """The Training tab (api 29): {pending, today, form {fitness, fatigue, form, words}, plan {id, name, days_left, due, done}, start {state, title, text, actions [{label, url}]}, suggestions [{id,
    title, reason, text, action ('move', 'ease', 'more' or 'rebuild'), to}], weeks}, with this week and the next (phone_training.page, and .workout for each
    workout). form and plan can be null. start is null with a plan (api 38)."""
    from services import phone_training
    rider = whose.rider()
    if not rider:
        return jsonify({'error': 'no rider'}), 409
    return jsonify(phone_training.page(get_db(), rider['id']))


@bp.route('/exercises')
def exercise_list():
    """How to do exercises, with a moving picture of each (api 38): {exercises: [{id, name, muscles, how, hold, each_side, picture}]}, for ?ids=
    (with commas, from the steps of a workout) or for all of them. exercise_pictures.data says how to draw a picture. An id that Headwind does not
    know is left out. The answer changes only with a new version of Headwind, so an app can keep it."""
    from services import exercise_pictures
    ids = request.args.get('ids')
    return jsonify({'exercises': exercise_pictures.for_apps(None if ids is None else ids.split(','))})


@bp.route('/training/suggestion', methods=['POST'])
def training_suggestion():
    """Make a change that a suggestion offers: JSON {id, action}, both from the suggestion. Replies as GET /training does, or 409 {error} when
    the suggestion is no longer applicable."""
    from services import phone_training, training_plan
    rider = whose.rider()
    if not rider:
        return jsonify({'error': 'no rider'}), 409
    db, b = get_db(), request.get_json(silent=True) or {}
    _, th, form = phone_training.figures(db, rider['id'])
    try:
        training_plan.accept(db, rider['id'], b.get('id'), b.get('action'), form, th)
    except ValueError as e:
        return jsonify({'error': str(e)}), 409
    db.commit()
    return jsonify(phone_training.page(db, rider['id']))


@bp.route('/training/workouts/<int:wid>/<any(skip, unskip, undo):what>', methods=['POST'])
def training_workout(wid, what):
    """Skip a workout, take that back, or undo an accepted suggestion. A retry changes nothing more. Replies as GET /training does; 404 for a
    workout that isn't the rider's."""
    from services import phone_training, training_plan
    rider = whose.rider()
    if not rider:
        return jsonify({'error': 'no rider'}), 409
    db = get_db()
    if not training_plan.get(db, rider['id'], wid):
        return jsonify({'error': 'No such workout'}), 404
    if what == 'undo':
        training_plan.undo(db, rider['id'], wid)
    else:
        db.execute('UPDATE PlannedWorkout SET skipped=? WHERE id=? AND riderId=?', [what == 'skip', wid, rider['id']])
    db.commit()
    return jsonify(phone_training.page(db, rider['id']))


def _shares_json(db, kind, target_id):
    from services import share_links
    return [{k: x[k] for k in ('id', 'name', 'url', 'created', 'expires')}
            for x in share_links.listing(db, kind, target_id) if x['state'] == 'on']


@bp.route('/shares/<any(route, activity):kind>/<target_id>', methods=['GET', 'POST'])
def shares(kind, target_id):
    """Share, for a saved route or one of the athlete's own activities: the web's Share dialog (routes/share_links.links) for the phone.

    GET: {links: the working ones, newest first, [{id, name, url (null when this server can't show it again), created, expires (null: until
    it's switched off)}], both times in UTC; name: what a new link is called to begin with ('' for an activity, as its own name often says
    when and with whom); days: the expiries offered, besides none; cut: privacy zones leave part of it out; hidden: or all of it, so there's
    nothing to share; why: why no link can be made (no outside address anyone could open), or null, and settings_url, where that's put
    right; zones_url: the privacy zones' page}.
    POST {name, days: null or one of days}: make one: 201 {link, links}; 409 {error, settings_url} for GET's why, 400 {error} for the rest.
    404 for what isn't the athlete's to share: a friend's, a virtual ride's, one with no GPS track."""
    from services import live_share, settings_pages, share_links
    db = get_db()
    t = share_links.target(db, kind, target_id)
    if not t:
        return jsonify({'error': 'There is no track here to share.'}), 404
    _, why = share_links.link_base()
    fix = live_share.SETTINGS_PATH if why else None
    if request.method == 'GET':
        got = share_links.shown(db, t)
        return jsonify({'links': _shares_json(db, kind, target_id), 'name': t['name'] or '' if kind == share_links.ROUTE else '',
                        'days': share_links.EXPIRY_DAYS, 'cut': bool(got and got['cut']), 'hidden': not got, 'why': why, 'settings_url': fix,
                        'zones_url': settings_pages.path('privacy')})
    if why:
        return jsonify({'error': why, 'settings_url': fix}), 409
    body = request.get_json(silent=True)
    body = body if isinstance(body, dict) else {}
    try:
        row, _token = share_links.create(db, kind, target_id, body.get('name'), body.get('days'))
    except ValueError as e:
        return jsonify({'error': str(e)}), 400
    made = _shares_json(db, kind, target_id)
    return jsonify({'link': next(x for x in made if x['id'] == row['id']), 'links': made}), 201


@bp.route('/shares/<any(route, activity):kind>/<target_id>/route.gpx')
def share_gpx(kind, target_id):
    """The GPX a link would serve, ?name= as its name, for the phone's share sheet. It needs no outside address."""
    from routes.share_links import gpx_file
    from services import share_links
    t = share_links.target(get_db(), kind, target_id)
    got = share_links.shown(get_db(), t) if t else None
    if not got:
        return jsonify({'error': 'There is no track here to share.'}), 404
    return gpx_file(request.args.get('name'), got['pieces'])


@bp.route('/shares/<int:link_id>', methods=['DELETE'])
def share_off(link_id):
    """Switch a link off, at once and for good: whoever opens it sees that it has ended."""
    from services import share_links
    if not share_links.switch_off(get_db(), link_id):
        return jsonify({'error': 'No such link.'}), 404
    return jsonify({'ok': True})


def _zwift_world(sport, coords):
    """The Zwift world a virtual ride's track is in, as the ride page draws it (routes/activities._zwift_world) but with its map at /api/v1/zwift,
    which takes the device token; None for a real ride."""
    from routes.activities import _zwift_world as world
    from services import zwift_maps
    w = world(sport, coords)
    return w and dict(w, url=f"/api/v1/zwift/{zwift_maps.name(w['slug'])}.png")


@bp.route('/zwift/<name>.png')
def zwift_map(name):
    """A Zwift world's map for the app, as the web's /heatmap/zwift/<name>.png serves it (which wants a login, not a token)."""
    from flask import Response
    from services import zwift_maps
    slug = zwift_maps.world(name)
    png = slug and zwift_maps.image(slug)
    if not png:
        return jsonify({'error': 'Zwift map unavailable' if slug else 'not found'}), 502 if slug else 404
    return Response(png, mimetype='image/png', headers={'Cache-Control': 'public, max-age=604800'})


def _photo(p):
    """One photo or video for the app: its caption and where to fetch it. thumb_url is null for a video that Headwind can't decode."""
    from services import photos
    thumb = photos.thumb_of(p['filename'], current_app.config['DATABASE'])
    return {'id': p['id'], 'caption': p['caption'], 'url': f"/api/v1/photos/{p['filename']}", 'video': photos.is_video(p['filename']),
            'thumb_url': thumb and f'/api/v1/photos/{thumb}'}


def _photo_list(activity_id):
    """An activity's photos for the app: id, caption, where to fetch each (GET /api/v1/photos/<name>, with the device token), and where it's
    pinned on the activity's map (lat, lng and placed_by: 'exif', 'time' or 'manual'; null for one that isn't, services/photos.place).
    With ?videos=1 on the request (api 21), its videos are among them, video true, and thumb_url a frame of it (api 33;
    null before, and for one that can't be decoded). An app that doesn't ask can't play one, so it gets the pictures only, and photos.reorder takes its order without them."""
    from services import photos
    db = get_db()
    rows = photos.for_activity(db, activity_id, videos=request.args.get('videos') == '1')
    return [{**_photo(p), 'lat': p['lat'], 'lng': p['lng'], 'placed_by': p['placedBy'], 'taken_ms': taken}
            for p, taken in zip(rows, photos.taken_ms(db, activity_id, [p['takenAt'] for p in rows]))]


def _photo_span(activity_id):
    """When a photo in the phone's library was taken during the activity (api 34): {from_ms, to_ms}, in milliseconds since 1970, with a few minutes
    on each side; null for an activity with no length. The apps offer those that no photo's taken_ms has yet."""
    from services import photos
    span = photos.span(get_db(), activity_id)
    return span and {'from_ms': span[0], 'to_ms': span[1]}


def _friend_photo_list(rid):
    """_photo_list for a friend's activity: the photos they share, as their last sync listed them. friend is true: they're only looked at, and
    not to be kept. The thumbnail has a path of its own, not a ?size=, since the apps take an address as a path."""
    from services import friend_photos
    return [{'id': p['id'], 'caption': p['caption'], 'url': f"/api/v1/activities/{rid}/friend-photo/{p['id']}", 'video': False, 'friend': True,
             'thumb_url': f"/api/v1/activities/{rid}/friend-photo/{p['id']}/thumb", 'lat': p['lat'], 'lng': p['lng'], 'placed_by': None}
            for p in friend_photos.for_activity(get_db(), rid)]


@bp.route('/gallery')
def gallery_list():
    """The Gallery page for the apps (services/gallery.py, api 31): a page of photos and videos, each with its activity. The first page also has
    the counts and what the filters offer. 400 for a limit that is not a number; any other bad value is no filter, as on the web."""
    from services import gallery, sports as sp
    rider = whose.rider()
    if not rider:
        return jsonify({'error': 'no rider'}), 409
    try:
        limit = min(100, max(1, int(request.args.get('limit', gallery.PAGE))))
    except ValueError:
        return jsonify({'error': 'bad paging'}), 400
    g = gallery.Gallery(get_db(), rider['id'], request.args)
    rows, after = g.page(request.args.get('after'), limit)
    out = {'items': [{'photo': _photo(r), 'activity': {'id': r['activityId'], 'name': r['name'], 'sport': r['sport'], 'label': sp.label(r['sport']),
                                                       'group': sp.stat_group(r['sport']), 'date': r['start'][:19]}} for r in rows], 'after': after}
    if not request.args.get('after'):
        n_photos, n_videos = g.counts()
        out.update(photos=n_photos, videos=n_videos, sport=g.sport, year=g.year, show=g.show, sport_choices=g.sport_choices(), years=g.years,
                   show_choices=[{'value': v, 'label': label} for v, label in gallery.SHOW if v])
    return jsonify(out)


@bp.route('/activities/<rid>/friend-photo/<int:pid>', defaults={'size': 'full'})
@bp.route('/activities/<rid>/friend-photo/<int:pid>/<any(thumb):size>')
def friend_photo(rid, pid, size):
    """A photo on a friend's activity, as the web's activities.friend_photo: their Headwind decides, each time it's asked for."""
    from flask import Response
    from services import friend_photos
    try:
        data = friend_photos.picture(get_db(), rid, pid, full=size == 'full')
    except friend_photos.Unavailable as e:
        return jsonify({'error': 'Not available now'}), 404 if e.gone else 502, {'Cache-Control': 'no-store'}
    return Response(data, mimetype='image/jpeg', headers={'Cache-Control': 'no-store', 'X-Content-Type-Options': 'nosniff'})


def _own_activity(rid):
    """The rider's activity row (id, sportType), or None: another rider's, or a friend's synced one, isn't the phone's to change."""
    rider = whose.rider()
    if not rider:
        return None
    return get_db().execute('SELECT id, sportType FROM Activity WHERE id=? AND riderId=?', [rid, rider['id']]).fetchone()


@bp.route('/activities/<rid>/photos', methods=['POST'])
def add_photo(rid):
    """One photo or video for an activity (multipart: file, optional caption, and lat, lng and taken: where and when it was taken, as the app read
    them from the original, ISO 8601 with its offset; photos.place pins it on the map by them). The app sends a JPEG it has already shrunk;
    photos.save makes the full-size and thumbnail copies and drops the EXIF (location and all). A video (api 33: an MP4 or MOV of at most
    photos.MAX_VIDEO_BYTES, told by its type or name) is kept as it comes, but for where it was taken (photos.save_video). Returns the
    activity's photos."""
    from services import photos
    if not _own_activity(rid):
        return jsonify({'error': 'not found'}), 404
    f = request.files.get('file')
    if not f:
        return jsonify({'error': 'file (a picture or a video) is required'}), 400
    video = photos.is_video_upload(f.filename, f.mimetype)
    data = f.stream if video else f.read(photos.MAX_BYTES + 1)
    db = get_db()
    if db.execute('SELECT COUNT(*) FROM ActivityPhoto WHERE activityId=?', [str(rid)]).fetchone()[0] >= MAX_PHOTOS:
        return jsonify({'error': f'The maximum is {MAX_PHOTOS} photos for each activity.'}), 413
    details = dict(caption=(request.form.get('caption') or '')[:photos.MAX_CAPTION] or None,
                   lat=request.form.get('lat') or None, lng=request.form.get('lng') or None, taken=request.form.get('taken') or None,
                   source_key=_photo_key(rid, request.form.get('client_id')), position=photos.next_position(db, rid))
    try:
        if video:
            photos.save_video(db, rid, data, current_app.config['DATABASE'], on_map=True, **details)
        else:
            photos.save(db, rid, data, current_app.config['DATABASE'], **details)
    except ValueError as e:
        return jsonify({'error': str(e)}), 413 if not video and len(data) > photos.MAX_BYTES else 422
    from services import friend_photos
    friend_photos.changed(db)
    db.commit()
    return jsonify({'photos': _photo_list(rid)}), 201


def _photo_key(rid, client_id):
    """photos.save's sourceKey for a photo the app sends with its own id, so a retried upload isn't added twice."""
    c = (client_id or '').strip()
    return f'app:{rid}:{c[:64]}' if c else None


@bp.route('/activities/<rid>/photos/<int:pid>', methods=['DELETE'])
def remove_photo(rid, pid):
    from services import photos
    if not _own_activity(rid):
        return jsonify({'error': 'not found'}), 404
    db = get_db()
    gone = photos.delete(db, pid, rid, current_app.config['DATABASE'])
    if gone:
        from services import friend_photos
        friend_photos.changed(db)
    db.commit()
    return jsonify({'deleted': gone, 'photos': _photo_list(rid)}), (200 if gone else 404)


@bp.route('/activities/<rid>/photos/order', methods=['POST'])
def order_photos(rid):
    """The activity's photos in a new order: JSON {ids: [...]}, every photo exactly once, or 400. The first is the cover. The videos are in
    it too from an app that shows them; without them, each keeps its place (photos.reorder)."""
    from services import photos
    if not _own_activity(rid):
        return jsonify({'error': 'not found'}), 404
    db = get_db()
    try:
        photos.reorder(db, rid, (request.get_json(silent=True) or {}).get('ids'))
    except ValueError as e:
        return jsonify({'error': str(e), 'photos': _photo_list(rid)}), 400
    db.commit()
    return jsonify({'photos': _photo_list(rid)})


@bp.route('/activities/<rid>/photos/<int:pid>', methods=['PATCH'])
def caption_photo(rid, pid):
    """A photo's caption, its place on the map, or both: JSON {caption} (an empty one clears it) and/or {lat, lng}, where it was put by hand
    (both null takes it off the map)."""
    from services import photos
    if not _own_activity(rid):
        return jsonify({'error': 'not found'}), 404
    body = request.get_json(silent=True) or {}
    if 'caption' in body and not isinstance(body['caption'], (str, type(None))):
        return jsonify({'error': 'caption must be text, or empty to clear it'}), 400
    place = 'lat' in body or 'lng' in body
    if place and (('lat' in body) != ('lng' in body) or (body.get('lat') is None) != (body.get('lng') is None)
                  or not all(isinstance(body.get(k), (int, float, type(None))) and not isinstance(body.get(k), bool) for k in ('lat', 'lng'))):
        return jsonify({'error': 'lat and lng must be numbers together, or both null'}), 400
    if 'caption' not in body and not place:
        return jsonify({'error': 'caption, or lat and lng, is required'}), 400
    db = get_db()
    try:
        if place and not photos.set_place(db, pid, rid, body['lat'], body['lng']):
            return jsonify({'error': 'not found'}), 404
    except ValueError as e:
        return jsonify({'error': str(e)}), 400
    if 'caption' in body and not photos.set_caption(db, pid, rid, body['caption']):
        return jsonify({'error': 'not found'}), 404
    db.commit()
    return jsonify({'photos': _photo_list(rid)})


@bp.route('/photos/<name>')
def photo_file(name):
    """A photo, its thumbnail or a video, as the web's /activities/photo/<name> serves it, for the app (which has a token, not a login).
    Range requests are answered (206), which is how a phone's player streams a video."""
    from flask import send_from_directory
    from services import photos
    if not photos.valid_name(name):
        return jsonify({'error': 'not found'}), 404
    return send_from_directory(photos.photo_dir(current_app.config['DATABASE']), name, max_age=86400)


@bp.route('/sync/nutrition')
def sync_nutrition():
    """Everything the phone's local database needs to mirror this rider's nutrition: food + water logs for the last ?days=120,
    per-day burn for the last fortnight, goals, today's steps and weight. The phone merges it (its own unsent edits win)."""
    from routes import nutrition as nu
    from services import goal_model, workouts
    from services.mqtt import _best_steps_for
    rider = whose.rider()
    if not rider:
        return jsonify({'error': 'no rider'}), 409
    rid = rider['id']
    try:
        days = min(730, max(1, int(request.args.get('days', 120))))
    except ValueError:
        return jsonify({'error': 'bad days'}), 400
    today = tz.today()
    since = (today - timedelta(days=days)).isoformat()
    rows = [dict(r) for r in query_db(
        'SELECT id, logDate, foodName, calories, protein, carbs, fat, fibre, sugar, satFat, salt, alcoholUnits, servingG, quantity, barcode, mealType, source, '
        'brand, imageUrl, '
        'nutriScoreGrade, createdAt FROM FoodLog WHERE riderId=? AND logDate>=? ORDER BY createdAt ASC, id ASC', [rid, since])]
    created = {r['id']: r['createdAt'] for r in rows}
    entries = nu._annotate_food_rows([dict(r) for r in rows])
    for e in entries:
        e['createdAt'] = created.get(e['id'])
    water = [dict(r) for r in query_db('SELECT id, logDate, ml FROM HydrationLog WHERE riderId=? AND logDate>=? ORDER BY id', [rid, since])]
    meta = {}
    for i in range(0, 15):
        d = (today - timedelta(days=i)).isoformat()
        est = goal_model.day_burn(rid, d)
        if est:
            meta[d] = {'burned': est[0], 'burn_source': est[1]}
    g = query_db('SELECT steps FROM GarminDaily WHERE date=?', [today.isoformat()], one=True)
    goal = (query_db('SELECT stepGoal FROM Settings WHERE id=1', one=True) or {'stepGoal': None})['stepGoal'] or 8000
    steps_on = features.on('steps')                     # Nutrition is on (or this endpoint refuses, services/features.ENDPOINTS); Steps may not be
    return jsonify({
        'server_time': tz.now().isoformat(timespec='seconds'), 'since': since, 'today': today.isoformat(),
        'entries': entries, 'water': water, 'days': meta, 'goals': nu._get_goals(),
        'steps': {'today': _best_steps_for(rid, today.isoformat(), g['steps'] if g else None), 'goal': goal} if steps_on else None,
        'weight_kg': _weight_kg(rid), 'workouts': workouts.recent(rid, 30),
        'weights': [{'id': r['id'], 'date': r['logDate'], 'kg': r['weightKg'], 'source': r['source']}
                    for r in query_db('SELECT id, logDate, weightKg, source FROM WeightLog WHERE riderId=? ORDER BY logDate', [rid])],
        'weight_settings': nu._weight_settings(),
        'profile': _profile(rid),
        'steps_days': [{'date': d['date'], 'best': d['best'], 'manual': d['manual']} for d in nu.steps_list().get_json()['days']] if steps_on else [],
        'saved_meals': nu.list_saved_meals().get_json(),
    })


def _profile(rid):
    """The Nutrition profile for the apps. rideKcalWeek is the typical week's exercise, whatever its sports (exerciseSports: keys as favourites
    have them, None for every sport); rideGoalWeek, for older apps (the iPhone app reads every goal from /today and /goals since api 4), is the
    target of their weekly goal of a number of activities (services/goals.weekly_count), None when they have none."""
    from services import favourites, goals
    p = dict(query_db('SELECT sex, birthYear, birthDate, heightCm, lossLbPerWeek, stepGoal, goalAuto, rideKcalWeek, exerciseSports FROM Settings '
                      'WHERE id=1', one=True) or {})
    p['exerciseSports'] = favourites.parse_set(p.get('exerciseSports'))
    wgoal = goals.weekly_count(get_db(), rid)
    p['rideGoalWeek'] = wgoal['target'] if wgoal else None
    return p


@bp.route('/activities', methods=['POST'])
def post_activity():
    """Every activity from the phone, the Watch or Apple Health (services/uploads.py), idempotent per client_id. With a track, multipart:
    file=GPX, sport (the file's own when none), name?, client_id, source (ios or android), bike_id? (a ride's), kit_id? (anything else's),
    calories?, steps?, workout_id? (api 29: the planned workout it was recorded as). With none,
    JSON: {sport, date 'YYYY-MM-DD', time 'HH:MM' (the server's local time) or start (ISO 8601 with its offset, as the iPhone sends it),
    duration_s, distance_m (needed for a ride, a run, a walk, a hike or a swim), elev_m?, calories?, avg_hr?, name?, notes?, client_id?, source? (manual, ios or
    android), bike_id?, kit_id?, workout_id?}; its sports are services/sports.SPORTS. A bike_id that isn't one of the rider's gets the default
    bike, and a kit_id that isn't one of theirs the default kit.
    A client_id stored before without a track, sent now with one, has the track added to it (services/late_track.py): 'exists', with
    track_added true.
    Replies {status 'created'|'exists', created, id, duplicate}, and sport_guess when the pace says another sport."""
    rider = whose.rider()
    if not rider:
        return jsonify({'error': 'no rider'}), 409
    res, err = _upload(rider)
    if err:
        return err
    out = {k: res[k] for k in ('status', 'created', 'id', 'duplicate')}
    for k in ('sport_guess', 'track_added'):
        if res.get(k):
            out[k] = res[k]
    return jsonify(out), (201 if res['created'] else 200)


@bp.route('/activities/known', methods=['POST'])
def known_activities():
    """Which of the phone's client ids the server has (JSON {client_ids: [...]}, at most services/uploads.MAX_KNOWN): live, set aside behind
    another recording, or deleted. Apple Health's sync asks before reading a workout's route, and leaves those out. Replies {known: [...]}.
    With no_track true in the JSON (api 15), no_track lists those of them stored without a track that would take one now: not one deleted, or
    set aside and discarded."""
    from services import late_track, uploads
    rider = whose.rider()
    if not rider:
        return jsonify({'error': 'no rider'}), 409
    body = request.get_json(silent=True) or {}
    ids = body.get('client_ids')
    if not isinstance(ids, list):
        return jsonify({'error': 'client_ids must be a list'}), 400
    if len(ids) > uploads.MAX_KNOWN:
        return jsonify({'error': f'at most {uploads.MAX_KNOWN} client_ids at once'}), 400
    out = {'known': uploads.known(get_db(), rider['id'], ids)}
    if body.get('no_track') is True:
        out['no_track'] = late_track.trackless(get_db(), rider['id'], out['known'])
    return jsonify(out)


def _refresh_after_change(kind):
    """Re-publish the Home Assistant sensors after an activity was added or removed (never fatal), and tell of a goal it reached
    (services/goal_news, which never raises)."""
    from services import goal_news
    try:
        goal_news.check(get_db())
        get_db().commit()
    except Exception as e:
        log.warning('goal check failed (non-fatal): %s', e)
    try:
        from services.mqtt import push_later
        push_later(nutrition_only=kind == 'workout')
    except Exception as e:
        log.warning('sensor refresh failed (non-fatal): %s', e)


@bp.route('/health/days', methods=['POST'])
def health_days():
    """Apple Health's daily figures from the iPhone: JSON {days: [{date: 'YYYY-MM-DD', metric, value}]}, up to health.MAX_ITEMS at once. The metrics
    are health.METRICS plus weight_kg. Sending a day again replaces it. Returns {saved, skipped, errors}."""
    from services import health
    rider = whose.rider()
    if not rider:
        return jsonify({'error': 'no rider'}), 409
    db = get_db()
    try:
        res = health.save_days(db, rider['id'], (request.get_json(silent=True) or {}).get('days'))
    except ValueError as e:
        return jsonify({'error': str(e)}), 400
    db.commit()
    if res['saved']:
        _refresh_after_change('workout')                 # steps, weight and the day's burn are on the nutrition sensors
    return jsonify(res)


@bp.route('/health', methods=['GET', 'DELETE'])
def health_summary():
    """GET: for each Apple Health metric, the last day stored and how many days there are. DELETE: forget all of it."""
    from services import health
    rider = whose.rider()
    if not rider:
        return jsonify({'error': 'no rider'}), 409
    if request.method == 'DELETE':
        db = get_db()
        n = health.delete_all(db, rider['id'])
        db.commit()
        _refresh_after_change('workout')
        return jsonify({'deleted': n})
    return jsonify({'metrics': health.summary(rider['id'])})


@bp.route('/devices/watch', methods=['POST'])
def watch_token():
    """A token for this phone's Apple Watch, so it can upload a ride when the phone isn't with it. Only a phone's own token can ask (not a Watch's,
    and not a web login); an earlier Watch token of this phone's stops working. Returns {token, name}, shown to nobody: the phone passes it on."""
    from flask import g
    from services import device_auth
    parent = getattr(g, 'device_id', None)
    if parent is None:
        return jsonify({'error': 'only a paired phone can do this'}), 403
    name = f"{(getattr(g, 'device_name', None) or 'Phone')[:44]} · Apple Watch"
    made = device_auth.create_child(parent, name)
    if not made:
        return jsonify({'error': 'only a paired phone can do this'}), 403
    return jsonify({'token': made[0], 'name': name}), 201


@bp.route('/friends/tokens', methods=['POST'])
def friend_token():
    """A feed token for one friend, as on the Friends page: JSON {name, rides, segments, foods (true when left out), out_now (false when
    left out: whether it's told the owner is out now, with their live link), photos (false when left out: the photos on those activities), since, until ('YYYY-MM-DD' or empty), server_url (the address the phone paired with, which a friend can reach)}. It shares the owner's activities,
    the only athlete a code shares: `riders`, which chose among several before, is ignored. Returns the one-time code once (services/friend_codes.py),
    with its headwind://friend link for the app to show as a QR code, and when it runs out: expires ('14:32') and expires_in (seconds)."""
    from routes.friends import new_code
    d = request.get_json(silent=True) or {}
    name = (d.get('name') or '').strip()
    if not name:
        return jsonify({'error': 'Enter the name of your friend.'}), 400
    scope = {'shareActivities': d.get('rides', True), 'shareSegments': d.get('segments', True), 'shareFoods': d.get('foods', True),
             'sinceDate': d.get('since'), 'untilDate': d.get('until'), 'shareOutNow': d.get('out_now') is True,
             'sharePhotos': d.get('photos') is True}
    made = new_code(name, scope, _friend_url(d), getattr(_g, 'device_id', None))
    security_log.event('friend code made', 'by a phone', ok=True)
    return jsonify(made), 201


def _friend_url(d):
    """The address a code connects to: the one the phone paired with (server_url), or the web's."""
    from routes.friends import share_url
    url = d.get('server_url')
    url = url.strip().rstrip('/') if isinstance(url, str) else ''
    return url if url.startswith(('https://', 'http://')) else share_url()


@bp.route('/friends/tokens/<int:tid>/code', methods=['POST'])
def friend_token_renew(tid):
    """A new code in place of one that ran out or got lost, sharing the same, as the web's friends.renew_code: JSON {server_url} -> as
    friend_token. The last one stops working. 409 {error} once their Headwind has read anything with it, or it was revoked."""
    from routes.friends import another_code
    made = another_code(tid, _friend_url(request.get_json(silent=True) or {}), getattr(_g, 'device_id', None))
    if not made:
        return jsonify({'error': 'That code was already used or revoked, thus you cannot replace it. The Friends page on your Headwind '
                                 'shows its status.'}), 409
    security_log.event('friend code made', 'by a phone, again', ok=True)
    return jsonify(made), 201


@bp.route('/friends/probe', methods=['POST'])
def friend_probe():
    """What a friend's share code (or its headwind://friend link) connects to: JSON {code} -> {url, riders: [{name, isDefault}]}. A
    one-time code isn't used up by it. An error for someone who is a friend here already."""
    from routes.friends import _here_already, code_riders, probe_riders
    from services import feed_tokens
    shared = feed_tokens.read_code((request.get_json(silent=True) or {}).get('code'))
    if not shared:
        return jsonify({'error': 'That is not a friend code from Headwind. A friend code starts with hwfc_.'}), 400
    url, token, invite = shared
    riders, error = code_riders(url, invite) if invite else probe_riders(url, token)
    error = error or _here_already(url, riders)
    if error:
        return jsonify({'error': error}), 502
    return jsonify({'url': url, 'riders': [{'name': r.get('name'), 'isDefault': bool(r.get('isDefault'))} for r in riders]})


@bp.route('/friends', methods=['POST'])
def friend_add():
    """Add a friend from their share code, as Add & Sync on the Friends page: JSON {code, rider (the name picked from probe, empty for
    their default), name (how they're shown here)}. The first sync runs in the background."""
    from routes.friends import add_from_code
    from services import feed_tokens
    d = request.get_json(silent=True) or {}
    if not feed_tokens.read_code(d.get('code')):
        return jsonify({'error': 'That is not a friend code from Headwind. A friend code starts with hwfc_.'}), 400
    rider = (d.get('rider') or '').strip()
    name = (d.get('name') or '').strip()[:60] or rider
    if not name:
        return jsonify({'error': 'Enter the name to show for this friend.'}), 400
    rider = None if rider in ('', 'Default rider') else rider
    fid, error = add_from_code(name, d['code'], rider)
    if error:
        return jsonify({'error': error}), 502
    return jsonify({'id': fid, 'name': name}), 201


@bp.route('/friends')
def friend_list():
    """The friends synced to here, for the Activities list's Whose picker: [{rider_id (for GET /api/v1/activities?rider=), name, last_synced}].
    A friend added but not synced yet has no rider, so isn't listed."""
    rows = query_db('SELECT riderId, name, lastSynced FROM Friend WHERE riderId IS NOT NULL ORDER BY name COLLATE NOCASE')
    return jsonify({'friends': [{'rider_id': r['riderId'], 'name': r['name'], 'last_synced': r['lastSynced']} for r in rows]})


@bp.route('/activities/<rid>/sport', methods=['POST'])
def change_sport(rid):
    """Change what an activity is, e.g. a walk that was recorded as a ride: JSON {sport: Ride|VirtualRide|Walk|Run|Hike}. Replies
    {kind ('ride' or 'workout'), id, sport, changed} (services/checks/sport.change: kept in its history, settling its sport's question)."""
    from services.checks import sport as sport_check
    rider = whose.rider()
    db = get_db()
    row = db.execute('SELECT riderId FROM Activity WHERE id=?', [rid]).fetchone()
    if not rider or not row or row['riderId'] != rider['id']:
        return jsonify({'error': 'not found'}), 404
    try:
        res = sport_check.change(db, rid, (request.get_json(silent=True) or {}).get('sport'))
        db.commit()
    except ValueError as e:
        db.rollback()
        return jsonify({'error': str(e)}), 400
    if res['changed']:
        _refresh_after_change('ride'); _refresh_after_change('workout')
    return jsonify(res)


@bp.route('/activities/<rid>/bike', methods=['POST'])
def set_bike(rid):
    """Put a ride on another bike, or on none: JSON {bike_id: id or null}. Moving between a pedal bike and an e-bike picks its PRs again
    (services/gear.set_ride_bike)."""
    from services import gear
    from services.sports import is_ride
    rider = whose.rider()
    db = get_db()
    row = db.execute('SELECT riderId, sportType FROM Activity WHERE id=?', [rid]).fetchone()
    if not rider or not row or row['riderId'] != rider['id']:
        return jsonify({'error': 'not found'}), 404
    if not is_ride(row['sportType']):
        return jsonify({'error': 'only rides have a bike'}), 400
    raw = (request.get_json(silent=True) or {}).get('bike_id')
    bike_id = None if raw is None else _own_bike(rider['id'], raw)
    if raw is not None and bike_id is None:
        return jsonify({'error': 'that bike is not available'}), 400
    gear.set_ride_bike(db, rid, bike_id)
    if bike_id:
        gear.evaluate_alerts(db, rider_id=rider['id'])     # as the web's routes/gear.ride_bike: the new bike's parts may now be due
    db.commit()
    _refresh_after_change('ride')
    return jsonify({'id': rid, 'bike_id': bike_id})


@bp.route('/activities/<rid>/kit', methods=['POST'])
def set_kit(rid):
    """Put an activity that isn't a ride in other shoes or kit, or in none: JSON {kit_id: id or null}, as the web's activity page
    (routes/gear.activity_kit)."""
    from services import kit
    rider = whose.rider()
    db = get_db()
    row = db.execute('SELECT riderId, sportType FROM Activity WHERE id=?', [rid]).fetchone()
    if not rider or not row or row['riderId'] != rider['id']:
        return jsonify({'error': 'not found'}), 404
    if is_ride(row['sportType']):
        return jsonify({'error': 'a ride has a bike, not kit'}), 400
    raw = (request.get_json(silent=True) or {}).get('kit_id')
    kit_id = None if raw is None else _own_kit(rider['id'], raw)
    if raw is not None and kit_id is None:
        return jsonify({'error': 'that kit is not available'}), 400
    try:
        kit.set_activity_kit(db, rid, kit_id)
        db.commit()
    except ValueError as e:
        db.rollback()
        return jsonify({'error': str(e)}), 400
    return jsonify({'id': str(rid), 'kit_id': kit_id})


@bp.route('/activities/<rid>/commute', methods=['POST'])
def set_commute(rid):
    """Tick or untick 'Commute' on a ride or a workout: JSON {commute: true|false}. Unticked is stored as 0, as on the web (routes/activities.set_commute)."""
    rider = whose.rider()
    db = get_db()
    row = db.execute('SELECT riderId FROM Activity WHERE id=?', [rid]).fetchone()
    if not rider or not row or row['riderId'] != rider['id']:
        return jsonify({'error': 'not found'}), 404
    commute = (request.get_json(silent=True) or {}).get('commute')
    if not isinstance(commute, bool):
        return jsonify({'error': 'commute must be true or false'}), 400
    db.execute('UPDATE Activity SET commute=? WHERE id=?', [int(commute), rid])
    from services import gear
    gear.regear(db, rid)                    # as on the web: gear given automatically follows the tick
    db.commit()
    return jsonify({'id': str(rid), 'commute': commute})


@bp.route('/activities/<rid>/duplicate/<dup_id>/<action>', methods=['POST'])
def resolve_duplicate(rid, dup_id, action):
    """The same ride recorded twice: action = swap (use the other recording) | keep (both are real rides) | discard (delete the other one).
    Replies with the id of the one kept."""
    from services import duplicates
    rider = whose.rider()
    db = get_db()
    d = db.execute("SELECT primaryId, riderId FROM ActivityDuplicate WHERE id=? AND status='parked'", [dup_id]).fetchone()
    if not rider or not d or str(d['primaryId']) != str(rid) or d['riderId'] != rider['id']:
        return jsonify({'error': 'not found'}), 404
    new_main = rid
    if action == 'swap':
        new_main = duplicates.swap(db, dup_id) or rid
    elif action == 'keep':
        duplicates.keep_both(db, dup_id)
    elif action == 'discard':
        duplicates.discard(db, dup_id)
    else:
        return jsonify({'error': 'action must be swap, keep or discard'}), 400
    db.commit()
    _refresh_after_change('ride')
    return jsonify({'ok': True, 'id': new_main})


@bp.route('/activities/<rid>', methods=['DELETE'])
def delete_activity(rid):
    """Delete an activity from the phone. A deleted ride is remembered so a Garmin re-sync does not bring it back."""
    from services import duplicates
    rider = whose.rider()
    db = get_db()
    kind = kind_of(db, rid) or 'ride'                    # 'ride' or 'workout': which Home Assistant sensors to refresh
    if kind == 'workout':
        from services import workouts as _wk
        n = _wk.delete(db, rid, rider['id'] if rider else -1, 'phone')
    else:
        row = db.execute('SELECT riderId FROM Activity WHERE id=?', [rid]).fetchone()
        n = 1 if (row and rider and row['riderId'] == rider['id'] and duplicates.delete_activity(db, rid, how='phone')) else 0
    db.commit()
    if n:
        _refresh_after_change(kind)
    return jsonify({'deleted': bool(n)}), (200 if n else 404)

