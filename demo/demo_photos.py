"""Photos on the demo's activities (demo/generate_demo_db.py): real pictures of the places the generated tracks pass, from Wikimedia Commons.

Every one is CC0 (its photographer gave up the copyright, so it needs no credit; they are named here all the same), and shows nobody who could
be recognised. fetch() asks Commons about them once and keeps the pictures in the build's cache, outside the repo. A picture is used only while
Commons still says CC0 and still has the very file that was looked at here (its SHA-1): anyone can upload a new version over a file there.

attach() gives each photo to one of the athlete's activities: the latest that passes near the spot, in daylight, in a month the picture could
have been taken in. It goes through services/photos.save, as an upload does.
"""
import json
import math
import os
import time
from datetime import datetime, timedelta

API = 'https://commons.wikimedia.org/w/api.php'
WIDTH = 1920                        # one of the widths Commons makes; photos.save takes it down to its own
NEAR_M = 400                        # how close to the spot the track must pass
MAX_EACH = 4                        # photos on one activity
DAYLIGHT = (9, 17)                  # the hours, local time, the athlete must be there in
SUMMER, ANY = range(5, 10), range(1, 13)
WINTER = (12, 1, 2, 3)

# (file on Commons, its SHA-1, photographer, lat, lng, months it suits, sports or None for any, caption)
PHOTOS = [
    # Peak District
    ('Ashford in the Water - 2 June 2025.jpg', '09b90c729cc81f7963e656774ad551083cf1bfeb', 'Aethonatic', 53.22475, -1.71124, SUMMER, None,
     'Through Ashford in the Water'),
    ('Peak District view (9) - 2 June 2025.jpg', 'c4c0eec43f9984be8e5cdaadee1a0f72aa04864b', 'Aethonatic', 53.23208, -1.70846, SUMMER, None, None),
    ('Peak District view (33) - 16 June 2025.jpg', '28c0413c29194d24cfeb065691bfe76918568889', 'Aethonatic', 53.21866, -1.66438, SUMMER, None,
     'Bakewell down in the trees'),
    ('Hathersage, United Kingdom (Unsplash EJ3-Zfjxr6Q).jpg', '747793cf3cfc7bf2f9d01953d3eab6c6ccd30b0f', 'Eryk Fudala', 53.34327, -1.60979, SUMMER, None,
     'Under the old bridge'),
    ('Hiking through the hills. (Unsplash).jpg', 'ee4f74a29e97d483335ebe0b6557f2ae7dc84379', 'Luke Ellis-Craven', 53.33875, -1.77758, ANY,
     ('Walk', 'Hike', 'Run', 'MountainBikeRide'), 'Cave Dale'),
    ('Ladybower Reservoir, Hope Valley, United Kingdom (Unsplash RDuy3-ztfWM).jpg', '5ddc933c00300d4c12f20aee490b971ab8b24abc', 'Ryan Booth',
     53.36908, -1.70036, ANY, None, 'The edge, from below'),
    ('Winnats Road, Hope Valley, United Kingdom (Unsplash TT6oGbTEvR0).jpg', 'f48305144643492a8f2ccf2d6e4bd8d95d16d61c', 'George Hiles',
     53.34087, -1.79955, WINTER, None, 'Winnats Pass with a dusting of snow'),
    # Lake District
    ("A Summer's Day at Elter Water. (Explored) - Flickr - Oneterry AKA Terry Kearney.jpg", '97f241d0269b55351c4632a43c402d7a4b83002d', 'Terry Kearney',
     54.43497, -3.04267, SUMMER, None, 'Herdwicks by Elter Water'),
    ('The walls guide the way (Explored) - Flickr - Oneterry AKA Terry Kearney.jpg', '6e9b2297eeed2814eada55c6f9f0785254f38050', 'Terry Kearney',
     54.43544, -3.04611, ANY, None, 'Great Langdale'),
    ('Grasmere from Loughrigg Fell June 2025.jpg', 'e06fa3833ef7851cd5ed947a893fcd30b7571beb', 'JSpens', 54.44160, -3.01353, SUMMER, None,
     'Grasmere from Loughrigg'),
    ('Keswick, United Kingdom (Unsplash).jpg', 'e177b02811e1e6aeadcf3a95f8af7cb88161ce8a', 'Matthew Armstrong', 54.59468, -3.14061, ANY, None,
     'Rowing boats on Derwentwater'),
    ('Lake District (32475950623).jpg', '4a44c99446a3a32748406c5b243624b145e14cc3', 'Alex Liivet', 54.41968, -2.96231, ANY, None, 'The pier at Waterhead'),
    ('Newlands Pass. Explored. - Flickr - Wildlife Terry.jpg', '07dd179bd0a54ab08ddfb0a9a8b58a6227a7e99e', 'Wildlife Terry', 54.54723, -3.24906, ANY, None,
     'Looking back down from Newlands Pass'),
    ('The panorama view from the Cat Bells Hike overlooking Derwentwater Lake.jpg', 'd6b1a4aceca9ea48550d56a5ae08c6f99ea1b5fc', 'Stch2022',
     54.57570, -3.16879, SUMMER, ('Walk', 'Hike', 'Run'), 'All of Derwentwater from Catbells'),
    # Snowdonia
    ('Clouds over green mountains in Scotland (Unsplash).jpg', '2145ef9ad39fbbd09eb529dfb6d35e32ff1b5984', 'Cerys Lowe', 53.11583, -4.11940, ANY, None,
     'Low cloud above Llanberis'),
    ('Llanberis, United Kingdom (Unsplash).jpg', '16d900906d5e78e73f1c2750a159095236d5c97d', 'Cerys Lowe', 53.11803, -4.12755, ANY, None, None),
    ('Tranquil lakeside road (Unsplash).jpg', '2348864e5c7ebcc3bbb91bdb26d57ddcd646e327', 'Mitchell Orr', 53.12219, -4.00487, ANY, None,
     'The road along Llyn Ogwen'),
    ('To the top (Unsplash).jpg', 'bef2bdf0561286bf78f677d7f5d4e683c94eb8ac', 'Alfonso Ninguno', 53.06850, -4.07628, ANY, ('Walk', 'Hike', 'Run'),
     'Cloud coming in at the top'),
    # Yorkshire Dales
    ('Malham, United Kingdom (Unsplash).jpg', '7d14fd37809d0ef1f663d5efd489df6faae56bbb', 'Paul Morris', 54.06134, -2.15304, ANY,
     ('Walk', 'Hike', 'Run'), 'The lonely tree above Malham'),
    ('Ribblehead Viaduct (27425487202).jpg', '6fd83f49a8e5cf52c01b2f4f7b1727648df3b271', 'Michael D Beckwith', 54.20938, -2.36568, ANY, None,
     'Ribblehead Viaduct'),
    ('Ribblehead Viaduct (49217417921).jpg', '2050c28804a4e99675eb2b7c50d3d8e9dcf440ba', 'Michael D Beckwith', 54.21052, -2.37064, ANY, None,
     'All 24 arches'),
    ('Looking southwards over Littondale towards Wharfedale.jpg', '60f54ac5e0d30a2d6b18bf8ebe273fd27f20f66f', 'The joy of all things', 54.11928, -2.04652,
     SUMMER, None, 'Littondale'),
    ('River Skirfare at Hawkswick.jpg', '667bd0af94f557ab4dd049a8e1c3234a6cd08366', 'The joy of all things', 54.12965, -2.06854, SUMMER, None,
     'The Skirfare at Hawkswick'),
]


def usable(page, sha1):
    """The address of a Commons page's picture if it may be used: still CC0, and still the file looked at. Else None."""
    info = (page.get('imageinfo') or [{}])[0]
    licence = ((info.get('extmetadata') or {}).get('LicenseShortName') or {}).get('value')
    return info.get('thumburl') if licence == 'CC0' and info.get('sha1') == sha1 else None


def fetch(cache, ua, photos=None):
    """{sha1: path} of the pictures, from the cache or else Commons. One that can't be had is left out, and said: the build goes on without it."""
    import requests
    photos = PHOTOS if photos is None else photos
    folder = os.path.join(cache, 'photos')
    os.makedirs(folder, exist_ok=True)
    path = {p[1]: os.path.join(folder, p[1] + '.jpg') for p in photos}
    missing = [p for p in photos if not os.path.exists(path[p[1]])]
    if missing:
        s = requests.Session()
        s.headers['User-Agent'] = ua

        def get(url, **kw):
            for _ in range(5):
                r = s.get(url, timeout=60, **kw)
                if r.status_code != 429:                              # asked too fast: Commons says how long to wait
                    break
                wait = r.headers.get('Retry-After', '')
                time.sleep(min(int(wait) if wait.isdigit() else 5, 30))
            r.raise_for_status()
            return r
        try:
            pages = {}
            for i in range(0, len(missing), 50):
                pages.update({p['title']: p for p in get(API, params={
                    'action': 'query', 'format': 'json', 'formatversion': 2, 'prop': 'imageinfo', 'iiprop': 'url|sha1|extmetadata', 'iiurlwidth': WIDTH,
                    'iiextmetadatafilter': 'LicenseShortName', 'titles': '|'.join('File:' + m[0] for m in missing[i:i + 50])}).json()['query']['pages']})
        except (requests.RequestException, KeyError, ValueError) as ex:
            print(f'  photos: Commons did not answer ({ex})')
            pages = {}
        for title, sha1, *_ in missing:
            url = usable(pages.get('File:' + title) or {}, sha1)
            if not url:
                if pages:
                    print(f'  photo left out, gone, changed or no longer CC0: {title}')
                continue
            try:
                data = get(url).content
            except requests.RequestException as ex:
                print(f'  photo left out: {title} ({ex})')
                continue
            with open(path[sha1] + '.new', 'wb') as fh:
                fh.write(data)
            os.replace(path[sha1] + '.new', path[sha1])
    return {k: v for k, v in path.items() if os.path.exists(v)}


def nearest(track, lat, lng):
    """(metres, index) of the track's point nearest a place."""
    k = math.cos(math.radians(lat))
    d, i = min((math.hypot(p[0] - lat, (p[1] - lng) * k), i) for i, p in enumerate(track))
    return d * 111_320, i


def attach(db, db_path, rider, files, photos=None):
    """Put each photo on the rider's latest activity that suits it. Returns (photos used, activities they are on). Commits."""
    from services import photos as svc, streams
    acts = []
    for r in db.execute(f'SELECT id, sportType, startDateLocal, {streams.sql()} FROM Activity WHERE riderId=? ORDER BY startDateLocal DESC', [rider]):
        st = json.loads(r['streams'] or '{}')
        track, secs = (st.get('latlng') or {}).get('data') or [], (st.get('time') or {}).get('data') or []
        if track and len(track) == len(secs):
            acts.append((str(r['id']), r['sportType'], datetime.fromisoformat(r['startDateLocal'][:19]), track, secs))
    found = {}                                                        # activity: [(when, picture, lat, lng, caption, sha1)]
    for title, sha1, _, lat, lng, months, sports, caption in (PHOTOS if photos is None else photos):
        if sha1 not in files:
            continue
        for act_id, sport, start, track, secs in acts:
            if start.month not in months or (sports and sport not in sports) or len(found.get(act_id, ())) >= MAX_EACH:
                continue
            m, i = nearest(track, lat, lng)
            when = start + timedelta(seconds=secs[i])
            if m <= NEAR_M and DAYLIGHT[0] <= when.hour < DAYLIGHT[1]:
                found.setdefault(act_id, []).append((when, files[sha1], lat, lng, caption, sha1))
                break
        else:
            print(f'  no activity for the photo {title}')
    for act_id, got in found.items():
        for pos, (when, path, lat, lng, caption, sha1) in enumerate(sorted(got, key=lambda g: g[0])):      # in the order they were passed
            with open(path, 'rb') as fh:
                svc.save(db, act_id, fh.read(), db_path, caption=caption, source_key=f'commons:{sha1}', position=pos, lat=lat, lng=lng, taken=when)
    db.commit()
    return sum(len(v) for v in found.values()), len(found)
