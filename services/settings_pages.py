"""The Settings area's pages, and every setting on them (docs/SETTINGS-PLAN.md): the one list that the front page (/settings/), the page list
beside each page, the search box and the old links (/settings#garmin, /import#changes) all read.

To add a setting: put its card on its page (templates/settings/<slug>.html) with an id, and a Setting here with the words someone might
type for it. tests/test_settings_pages.py fails on a card or a setting whose other half is missing. path(card) gives a card's address for a
redirect or a link: never write "/settings/..." by hand."""
from collections import namedtuple

GROUPS = (('you', 'You'), ('connections', 'Connections'), ('activities', 'Activities'), ('server', 'Server'))

# cards: the ids on the page, the first the one a link to the page alone means. url: a page of another blueprint. demo: shown in the demo.
Page = namedtuple('Page', 'slug group title hint cards url demo', defaults=(None, True))
# words: what else someone might type. feature: gone while that's off (services/features). url: a setting kept on a page outside Settings.
Setting = namedtuple('Setting', 'label card words feature url', defaults=(None, None))

PAGES = (
    Page('display', 'you', 'Display', 'Units, light or dark, the time zone and how weeks are counted.',
         ('display', 'units', 'temperature', 'appearance', 'periods', 'time-zone')),
    Page('features', 'you', 'Features and sports', 'Set the features that you do not use to off, and select the sports for the sidebar.',
         ('features', 'favourites')),
    Page('body', 'you', 'Body and calories', 'The data for your calorie goals.', ('profileCard', 'calories')),
    Page('phones', 'connections', 'Phones', 'Pair the Headwind app, and see the phones that are paired.', ('pair', 'phones'), '/settings/phones'),
    Page('garmin', 'connections', 'Garmin', 'Sign in to Garmin Connect, and select what Headwind gets from it.', ('garmin', 'garmin-sync', 'garmin-history', 'garminGear', 'garmin-check')),
    Page('home-assistant', 'connections', 'Home Assistant', 'Health readings and weather from Home Assistant, and the sensors that Headwind sends to it.',
         ('home-assistant', 'ha-entities', 'ha-weather', 'ha-sync', 'mqtt', 'mqtt-prefix', 'ha-statistics'), '/settings/home-assistant/'),
    Page('ai', 'connections', 'AI', 'The AI that writes the coaching notes.', ('ai',)),
    Page('maps', 'activities', 'Maps and climbs', 'Extra map types, place search, and the check of climbs against the map.',
         ('maps', 'place-search', 'terrain-elevation')),
    Page('sharing', 'activities', 'Privacy and sharing', 'What Headwind removes from the data that you share, and the links that work now.',
         ('privacy', 'segment-privacy', 'shared-links', 'liveLinks', 'contacts')),
    Page('address', 'server', 'Address and login', 'The address of Headwind from outside, and your login.', ('address', 'login', 'second-step', 'browsers')),
    Page('notifications', 'server', 'Notifications and email', 'How Headwind sends you notifications, and its mail server.', ('ntfy', 'email')),
    Page('backup', 'server', 'Backup and export', 'Make a backup, restore one, or export your activities.',
         ('backup', 'restore', 'originals', 'backup-tokens', 'export-activities')),
    Page('updates', 'server', 'Updates', 'The version that you use, and how Headwind tells you about newer ones.', ('about', 'update-check', 'release-channel')),
    Page('status', 'server', 'Status and logs', 'The background jobs of Headwind, and help if there is a problem.',
         ('jobs', 'runs', 'startup', 'logs', 'report', 'copy'), '/settings/status', False),
)

SETTINGS = (
    Setting('Units', 'units', 'metric imperial km kilometres miles mph distance feet metres elevation'),
    Setting('Temperature', 'temperature', 'celsius fahrenheit degrees weather'),
    Setting('Light or dark', 'appearance', 'dark mode light mode theme colours appearance night'),
    Setting('Weeks and months', 'periods', 'week starts on monday sunday calendar rolling 7 days 28 days month'),
    Setting('Time zone', 'time-zone', 'timezone clock today midnight'),
    Setting('Features', 'features', 'turn off hide switch sidebar health nutrition steps weight recovery gear maintenance gallery photos analytics segments routes zwift heatmap goals challenges training coach friends live roughness planner'),
    Setting('Favourite sports', 'favourites', 'sidebar rides runs swims walks menu shortcut'),
    Setting('Profile and goals', 'profileCard', 'sex age date of birth birthday height weight goal weight kg stone pounds loss target steps goal calories macros', 'nutrition'),
    Setting('Calorie burn adjustment', 'calories', 'kcal percent too high shave estimate'),
    Setting('Pair a phone', 'pair', 'iphone android app qr code token connect mobile'),
    Setting('Paired phones', 'phones', 'revoke lost phone watch token device'),
    Setting('Garmin Connect', 'garmin', 'sign in password watch mfa 2-step disconnect sign out'),
    Setting('What Garmin brings in', 'garmin-sync', 'sync now hours how often activities health sleep hrv interval'),
    Setting('Garmin history', 'garmin-history', 'past health data older years fetch'),
    Setting('Gear from Garmin', 'garminGear', 'bike shoes'),
    Setting('Check everything in Garmin', 'garmin-check', 'full re-sync resync missing deleted renamed activity types wrong sport'),
    Setting('Home Assistant connection', 'home-assistant', 'ha url token'),
    Setting('Readings from Home Assistant', 'ha-entities', 'scale weight body fat entity import'),
    Setting('Current weather', 'ha-weather', 'dashboard met office conditions'),
    Setting('Home Assistant sync', 'ha-sync', 'import now last 10 days'),
    Setting('Sensors to Home Assistant (MQTT)', 'mqtt', 'broker publish mosquitto tls certificate host port'),
    Setting('MQTT prefix', 'mqtt-prefix', 'topic entity ids'),
    Setting('Old statistics in Home Assistant', 'ha-statistics', 'orphaned long-term delete clean up goal challenge no longer state'),
    Setting('AI provider', 'ai', 'openai chatgpt gpt claude anthropic ollama api key model coach'),
    Setting('Map keys', 'maps', 'thunderforest ordnance survey os maps opencyclemap api key tiles'),
    Setting('Place search', 'place-search', 'nominatim openstreetmap geocoding near'),
    Setting('Check climbs against the map', 'terrain-elevation', 'elevation height ground barometer open-meteo terrain squares glo-30 copernicus wrong climb'),
    Setting('Privacy zones', 'privacy', 'hide home work start location address map'),
    Setting('Private segments', 'segment-privacy', 'friends share new segments', ('segments', 'friends')),
    Setting('Shared links', 'shared-links', 'route activity public switch off link'),
    Setting('Live tracking links', 'liveLinks', 'stop running link beacon', 'live'),
    Setting('Contacts and safety alerts', 'contacts', 'emergency email live link crash stopped family', 'live'),
    Setting('Outside address', 'address', 'url https domain tunnel cloudflare reverse proxy external remote'),
    Setting('Username and password', 'login', 'change password log in account security'),
    Setting('Sign-in with a code', 'second-step', 'two-factor 2fa mfa totp authenticator recovery codes security'),
    Setting('Browsers signed in', 'browsers', 'sign out everywhere sessions log out lost computer security'),
    Setting('Notifications (ntfy)', 'ntfy', 'push alerts topic phone'),
    Setting('Email', 'email', 'smtp mail server gmail'),
    Setting('Back up', 'backup', 'backup copy download zip save'),
    Setting('Restore a backup', 'restore', 'import backup move server recover'),
    Setting('Original files', 'originals', 'fit gpx tcx keep disk space'),
    Setting('Backups from a script', 'backup-tokens', 'automatic nightly schedule token nas'),
    Setting('Export every activity', 'export-activities', 'gpx tcx csv download all data leave another app'),
    Setting('Version', 'about', 'update upgrade new release about what is new'),
    Setting('Check for updates every day', 'update-check', 'automatic update github'),
    Setting('Release channel', 'release-channel', 'stable beta dev image tag docker'),
    Setting('Background jobs', 'jobs', 'tasks running failed sync now worker weather storms'),
    Setting('Recent runs', 'runs', 'history tasks log'),
    Setting('Start-up repairs', 'startup', 'update fixed data migration'),
    Setting('Logs', 'logs', 'error debug search reference'),
    Setting('Report a problem', 'report', 'diagnostics bug help support'),
    Setting('A copy of your data for troubleshooting', 'copy', 'database share anonymous help'),
    # kept beside what they change, on pages of their own
    Setting('Import activities', None, 'upload file fit gpx tcx zip strava export', None, '/import'),
    Setting('Auto-import folder', None, 'dropbox syncthing nas watch folder wahoo zwift coros', None, '/import'),
    Setting('Recently deleted', None, 'bin trash restore undo deleted activities', None, '/import/deleted'),
    Setting('Name and picture', None, 'profile avatar photo athlete', None, '/athletes'),
    Setting('Default bike', None, 'gear', 'gear', '/athletes'),
    Setting('Where steps come from', None, 'source apple health garmin phone', 'steps', '/nutrition/steps'),
    Setting('Calorie and macro goals', None, 'protein carbs fat smart goals', 'nutrition', '/nutrition/'),
    Setting('Weight target', None, 'goal weight date', 'weight', '/nutrition/weight'),
    Setting("The AI coach's options", None, 'personality analyse new activities automatically coaching goals', 'coach', '/ai'),
    Setting('Workout builder', None, 'strength calisthenics exercises equipment dumbbells stretches flexibility gym routine', 'training', '/training/builder'),
    Setting('Automatic changes to workouts', None, 'training plan adjust adapt suggestions load illness rebuild easier', 'training', '/training'),
    Setting('Friends: codes and automatic sync', None, 'friend feed token interval share', 'friends', '/friends'),
)

BY_SLUG = {p.slug: p for p in PAGES}
_PAGE_OF = {card: p for p in PAGES for card in p.cards}
# #names from before the pages were split up, that aren't a card's now: what was the whole section, and cards that were renamed
_OLD_CARDS = {'you': 'display', 'connections': 'garmin', 'sharing': 'privacy', 'server': 'about'}
# /import#… : the cards that moved to the pages made from it (routes/import_rides.py)
REVIEW_CARDS = ('review', 'to-check', 'terrain-elevation', 'strava-bikes', 'problems', 'out-of-step', 'changes', 'segment-choice', 'garmin-changes')


def url(page):
    """A page's address."""
    return page.url or f'/settings/{page.slug}'


def path(card):
    """The address of a card, or of a setting in one: path('garmin') is '/settings/garmin#garmin'. An unknown one raises KeyError."""
    return f'{url(_PAGE_OF[card])}#{card}'


def old_links():
    """{'garmin': '/settings/garmin#garmin'}: where each /settings#name goes now. The front page's script reads it, as a browser never sends
    the part after the #."""
    return {**{card: path(card) for card in _PAGE_OF}, **{old: path(card) for old, card in _OLD_CARDS.items()}}


def _shown(page):
    from services import demo
    return page.demo or not demo.enabled()


def groups():
    """[(label, [Page])] for the page list and the front page."""
    return [(label, [p for p in PAGES if p.group == key and _shown(p)]) for key, label in GROUPS]


def _on(needs, off):
    return not needs or not any(n in off for n in ([needs] if isinstance(needs, str) else needs))


def search_index(rider_id=None):
    """What the search box looks through: [{label, page, words, url}], without what's switched off."""
    from services import features
    off = features.off(rider_id)
    out = [{'label': p.title, 'page': '', 'words': p.hint.lower(), 'url': url(p)} for p in PAGES if _shown(p)]
    for s in SETTINGS:
        page = _PAGE_OF[s.card] if s.card else None
        if _on(s.feature, off) and (page is None or _shown(page)):
            out.append({'label': s.label, 'page': page.title if page else '', 'words': s.words, 'url': s.url or path(s.card)})
    return out


def states(db, s):
    """How each page's settings stand now, for the front page: {slug: {'text', 'when' (UTC, or None), 'level': 'ok' | 'off' | 'bad'}}. s is
    the Settings row. Read with one statement beside it."""
    from services import external_url, features, garmin, page_facts, update_check, whose
    from version import __version__
    get = lambda c: s[c] if s is not None and c in s.keys() else None
    n = db.execute('''SELECT (SELECT COUNT(*) FROM DeviceToken WHERE revokedAt IS NULL AND parentId IS NULL) AS phones,
                             (SELECT COUNT(*) FROM PrivacyZone WHERE riderId=?) AS zones,
                             (SELECT finishedAt FROM TaskLog WHERE task='download:backup' AND status='done' ORDER BY id DESC LIMIT 1) AS backedUp''', [whose.rider_id()]).fetchone()
    facts = page_facts.get()
    repairs = facts['startupUnseen'] if facts else 0
    out = {}

    def say(slug, text, level='ok', when=None):
        out[slug] = {'text': text, 'level': level, 'when': when}

    say('display', ', '.join(['Metric' if get('units') == 'metric' else 'Imperial', '°' + (get('tempUnit') or 'C'),
                              {'light': 'light', 'dark': 'dark'}.get(get('appearance'), 'light or dark from each device')]))
    rid = whose.rider_id()
    off = features.stored(rid) - features.automatic_off(rid)           # one that waits for its first activity is not a choice
    say('features', f'{len(off)} set to off' if off else 'Everything on')
    pct = get('calorieAdjustPct')
    say('body', f'{pct:g}% off calorie burn' if pct else 'Calorie burn as recorded')
    address = external_url.describe(s)
    if n['phones']:
        say('phones', f"{n['phones']} paired")
    else:
        say('phones', 'None paired' if address['https'] else 'Needs an outside address first', 'off')
    if not garmin.connected(s):
        say('garmin', 'Not connected', 'off')
    elif get('garminSignInNeeded'):
        say('garmin', 'Sign in again, because the sync stopped', 'bad')
    elif get('garminLastError'):
        say('garmin', 'The last sync failed', 'bad')
    else:
        say('garmin', 'Synced' if get('garminLastOk') else 'Connected', when=get('garminLastOk'))
    ways = [w for w, on in (('health readings in', get('haUrl') and get('haToken')), ('sensors out', get('mqttHost'))) if on]
    say('home-assistant', ' and '.join(ways).capitalize() if ways else 'Not connected', 'ok' if ways else 'off')
    provider = get('aiProvider') or 'openai'
    ready = {'openai': get('openaiKey'), 'claude': get('claudeKey'), 'ollama': get('ollamaUrl')}.get(provider)
    say('ai', {'openai': 'OpenAI', 'claude': 'Claude', 'ollama': 'Ollama'}.get(provider, provider) if ready else 'Not set up', 'ok' if ready else 'off')
    say('maps', 'Climb check on' if get('elevationCheckOptIn') else 'Climb check off', 'ok' if get('elevationCheckOptIn') else 'off')
    say('sharing', f"{n['zones']} privacy zone{'' if n['zones'] == 1 else 's'}" if n['zones'] else 'No privacy zones', 'ok' if n['zones'] else 'off')
    say('address', address['url'] or 'No outside address', 'ok' if address['url'] else 'off')
    to = [w for w, on in (('ntfy', get('ntfyUrl')), ('email', get('smtpHost'))) if on]
    say('notifications', ' and '.join(to).capitalize() + ' set up' if to else 'Not set up', 'ok' if to else 'off')
    say('backup', 'Last made' if n['backedUp'] else 'No backup made yet', 'ok' if n['backedUp'] else 'off', n['backedUp'])
    up = update_check.state(db)
    say('updates', f"{up['latest']} is available. You have {__version__}" if up.get('newer') and up.get('latest') else f'Version {__version__}')
    say('status', f"{repairs} new start-up repair{'' if repairs == 1 else 's'} to see" if repairs else 'Background work and logs')
    return out
