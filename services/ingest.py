"""What every newly stored ride gets, whichever way it arrived (Garmin sync, file import, phone upload): matched against segments, checked by the
sanity rails, and queued for the AI coach's analysis when that's on. One place, so a new import path cannot forget one of them. Never raises; does
not commit."""
import logging

log = logging.getLogger(__name__)


def after_ride_added(db, act_id):
    from services import sanity
    from services.segments import scan_new_ride
    try:
        sanity.flag(db, act_id)
    except Exception:
        log.warning('Sanity check of a new activity failed', exc_info=True)
    scan_new_ride(db, act_id)
    try:
        from services.checks import uplift
        uplift.note(db, act_id)                 # asked in To check, and found by the lists' check=uplift
    except Exception:
        log.warning('Uplift guess for a new activity failed', exc_info=True)
    try:
        from services import ebike_guess
        ebike_guess.note(db, act_id)            # a ride whose power says e-bike, likewise
    except Exception:
        log.warning('E-bike guess for a new activity failed', exc_info=True)
    from services import auto_analyse, goal_news, segment_race, trail
    segment_race.notify_leaders(db)             # a segment race's top spot taken by this one
    trail.settle(db)                            # the stretches of a trail challenge it follows (queued by a trigger as its streams were stored)
    goal_news.check(db)                         # a goal reached by it, and the challenges' notes of who we're ahead of
    auto_analyse.queue_ride(db, act_id)         # analysed in the background once the import has committed it
    from services import elevation
    elevation.queue_new(db, act_id)             # its climb checked against the map, when that's on, likewise
    from services import together
    together.note(db, act_id)                   # done with a friend: their activity at the same time and place


def after_ride_removed():
    """What every deleted ride gets, once the delete is committed: the Home Assistant sensors are re-published, so their totals drop now rather than
    at the next ride. (The web pages need nothing: they work everything out from Activity on each load.) Never raises."""
    try:
        from services.mqtt import push_later
        push_later()                            # by the worker, so the page doesn't wait for it
    except Exception:
        log.warning('Home Assistant update after a delete failed', exc_info=True)
