"""A file that can't be trusted about its sport: Strava writes Sport="Biking" into every TCX it exports, a run's too, and a GPX from Strava,
RunKeeper or Trailforks may name no sport at all, which has always made it a ride. Uploaded on their own, with no activities.csv beside them to
say, those runs and walks came in as rides. The track tells them apart well enough to ask, not well enough to decide: the fastest 30 seconds of a
run stay under services/parser.ON_FOOT_KMH where almost every ride's go over, but a slow ride beside a child, a towpath dawdle or a route drawn on
a map at a steady 16 km/h does not. So the activity is saved as its file says, and the athlete is asked: the guess is the pace's evidence for
the sport check (services/checks/sport.py), asked in the To check card with the guess to accept in one click. Nothing changes until they
answer. Cadence doesn't help: a run's is counted per foot, so 85 looks like pedalling, and the runs Strava exported as Biking carry none.

The guess is made as the file is read (services/parser.on_foot), and noted here once the activity is saved."""
import logging

log = logging.getLogger(__name__)


def note(db, act_id, act):
    """After an upload is saved: ask about it when the parser guessed (act['sportGuess']) and it is still saved with the file's sport (not
    another recording's, kept in its place). Does not commit. True when it asks."""
    from services.checks import sport
    guess = act.get('sportGuess')
    if not guess:
        return False
    row = db.execute('SELECT sportType FROM Activity WHERE id=?', [act_id]).fetchone()
    if not row or row['sportType'] == guess or row['sportType'] != act.get('sportType'):   # another recording's sport was kept, or it was changed
        return False
    if not sport.note_pace(db, act_id, guess, act.get('fileSport')):
        return False
    log.info('Upload %s saved as %s, looks like a %s: asking', act_id, row['sportType'], guess)
    return True


def for_activity(db, act_id):
    """What the pace says about this activity while it is asked, {activityId, guess, savedSport, fileSport}, or None (the upload's reply)."""
    from services.checks import sport
    e = sport.asking(db, act_id, 'pace')
    return {'activityId': act_id, 'guess': e['sport'], 'savedSport': e['saved'], 'fileSport': e.get('file')} if e else None
