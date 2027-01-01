"""Sharing user-made foods between Headwind instances (e.g. yours and your partner's).

What is shared: only foods a person wrote themselves — corrected products (FoodOverride, keyed by barcode) and barcode-less
custom foods (CustomFood) — plus their photos. NOT shared: Open Food Facts copies (every instance fetches those itself), food
logs, weights, goals or anything else. AI photo estimates are never in either table, so they never travel.

How it works: each instance serves `GET /api/foods-feed` (same feed token as the ride feed). Friends pull it on the normal
sync timer into their own SharedFood table. Lookup order in the app is: your own edit -> a friend's shared food -> Open Food
Facts -> local cache. A shared food never overwrites anything of yours; to keep your own version you just edit the food.
Each sync replaces that friend's rows completely (only after the whole feed arrived), so their edits and deletions follow.
"""
import json
import logging
import math
import time
import urllib.error
import urllib.request

from database import get_db, query_db
from services.limits import bounded_lines
from services.peer_http import only, open_peer

log = logging.getLogger(__name__)
MAX_PHOTO = 8 * 1024 * 1024
MAX_FOODS = 20_000               # foods taken from one friend
PHOTOS_BYTES = 100 * 1024 ** 2   # new photos fetched in one sync, and the seconds it may take: the next sync fetches the rest
PHOTOS_S = 300
_NUMBERS = ('kcal100g', 'protein100g', 'carbs100g', 'fat100g', 'fibre100g', 'satFat100g', 'salt100g', 'servingG')
_TEXTS = {'key': 300, 'barcode': 40, 'name': 300, 'brand': 300, 'nutriScoreGrade': 10, 'updatedAt': 40, 'imageUrl': 1000}


def _norm(name):
    return ' '.join((name or '').lower().split())


def feed_records(rider_id):
    """This instance's own user-made foods (what /api/foods-feed sends): the shared overrides, and rider_id's custom foods (the feed gives the
    instance's owner)."""
    for r in query_db('SELECT * FROM FoodOverride ORDER BY barcode'):
        yield {'type': 'food', 'kind': 'override', 'key': r['barcode'], 'barcode': r['barcode'], 'name': r['name'],
               'brand': r['brand'], 'kcal100g': r['kcal100g'], 'protein100g': r['protein100g'], 'carbs100g': r['carbs100g'],
               'fat100g': r['fat100g'], 'fibre100g': r['fibre100g'], 'satFat100g': r['satFat100g'], 'salt100g': r['salt100g'],
               'servingG': r['servingG'], 'imageUrl': r['imageUrl'], 'nutriScoreGrade': r['nutriScoreGrade'], 'updatedAt': r['updatedAt']}
    if rider_id is not None:
        for r in query_db('SELECT * FROM CustomFood WHERE riderId=? ORDER BY name COLLATE NOCASE', [rider_id]):
            yield {'type': 'food', 'kind': 'custom', 'key': _norm(r['name']), 'barcode': None, 'name': r['name'], 'brand': r['brand'],
                   'kcal100g': r['calories'], 'protein100g': r['protein'], 'carbs100g': r['carbs'], 'fat100g': r['fat'],
                   'fibre100g': r['fibre100g'], 'satFat100g': r['satFat100g'], 'salt100g': r['salt100g'], 'servingG': r['servingG'],
                   'imageUrl': r['imageUrl'], 'updatedAt': r['createdAt']}


def in_feed(rider_id, image_url):
    """Whether feed_records(rider_id) lists a food with this imageUrl: one query, for each photo a friend asks for, rather than the whole feed."""
    return query_db('SELECT 1 FROM FoodOverride WHERE imageUrl=? UNION ALL SELECT 1 FROM CustomFood WHERE riderId=? AND imageUrl=? LIMIT 1',
                    [image_url, rider_id, image_url], one=True) is not None


def _get(friend, path, timeout=30):
    headers = {'User-Agent': 'Headwind/1.0'}
    if friend['token']:
        headers['X-Feed-Token'] = friend['token']
    return open_peer(friend['url'].rstrip('/') + path, headers, timeout=timeout, **only(friend))


def _fetch_photo(friend, ref):
    """Download a friend's uploaded photo ('local:<sha>.<ext>') once; returns our own local reference, or None."""
    from services import food_cache
    if not food_cache.is_local(ref):                 # its ending names our file
        return None
    food_cache.init_path()
    if food_cache.local_image(ref):
        return ref                                   # already have the identical file (the name is a hash of its content)
    try:
        with _get(friend, '/api/food-image/' + ref[len('local:'):]) as resp:
            data = resp.read(MAX_PHOTO + 1)
        if len(data) > MAX_PHOTO:
            return None
        return food_cache.save_local_image(data, ref.rsplit('.', 1)[-1])
    except Exception as e:
        log.warning('Shared foods: photo %s from %s failed: %s', ref, friend['name'], e)
        return None


def _clean(obj):
    """A friend's 'food' line with each value as its column has it, a text cut or a real number, whatever their Headwind sent; None for one without a
    key or a name."""
    out = {'kind': obj['kind']}
    for k, most in _TEXTS.items():
        v = obj.get(k)
        out[k] = v[:most] if isinstance(v, str) else str(v)[:most] if isinstance(v, int) and not isinstance(v, bool) else None
    for k in _NUMBERS:
        v = obj.get(k)
        out[k] = v if isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v) and 0 <= v < 1e6 else None
    return out if out['key'] and out['name'] else None


def _photos(friend, rows):
    """Each food's imageUrl as it's kept here, its photo fetched: before anything is written, so no lock is held while their server answers."""
    from services import food_cache
    size, until = 0, time.monotonic() + PHOTOS_S
    for r in rows:
        img = r['imageUrl']
        if img and food_cache.is_local(img):
            had = food_cache.local_image(img)
            if not had and (size > PHOTOS_BYTES or time.monotonic() > until):
                r['imageUrl'] = None                 # the next sync fetches it
                continue
            r['imageUrl'] = _fetch_photo(friend, img)
            if r['imageUrl'] and not had:
                size += len((food_cache.local_image(r['imageUrl']) or [b''])[0])
        elif img and not food_cache.image_allowed(img):
            r['imageUrl'] = None


def sync_friend(friend):
    """Pull one friend's foods. Returns (count, error). Never raises."""
    try:
        resp = _get(friend, '/api/foods-feed', timeout=(30, 120))
    except urllib.error.HTTPError as e:
        return 0, ('friend has not updated Headwind yet (no foods feed)' if e.code == 404 else f'HTTP {e.code}')
    except Exception as e:
        return 0, str(e)
    rows, origin, complete = [], friend['name'], False
    try:
        for raw in bounded_lines(resp, 20 * 1024 ** 2, 100_000, 120):
            line = raw.strip()
            if not line:
                continue
            obj = json.loads(line.decode())
            if obj.get('type') == 'meta':
                origin = obj['name'][:200] if isinstance(obj.get('name'), str) and obj['name'] else origin
            elif obj.get('type') == 'food' and obj.get('kind') in ('override', 'custom') and len(rows) < MAX_FOODS:
                food = _clean(obj)
                if food:
                    rows.append(food)
            elif obj.get('type') == 'end':
                complete = True
    except Exception as e:
        return 0, f'feed interrupted: {e}'
    finally:
        resp.close()
    if not complete:
        return 0, 'feed incomplete - nothing changed'      # never prune on a partial read
    _photos(friend, rows)
    db = get_db()
    keep = set()
    for r in rows:
        db.execute('''
            INSERT INTO SharedFood (friendId, origin, kind, key, barcode, name, brand, kcal100g, protein100g, carbs100g, fat100g,
                                    fibre100g, satFat100g, salt100g, servingG, imageUrl, nutriScoreGrade, srcUpdatedAt, syncedAt)
            VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?, datetime('now'))
            ON CONFLICT(friendId, kind, key) DO UPDATE SET
                origin=excluded.origin, barcode=excluded.barcode, name=excluded.name, brand=excluded.brand, kcal100g=excluded.kcal100g,
                protein100g=excluded.protein100g, carbs100g=excluded.carbs100g, fat100g=excluded.fat100g, fibre100g=excluded.fibre100g,
                satFat100g=excluded.satFat100g, salt100g=excluded.salt100g,
                servingG=excluded.servingG, imageUrl=excluded.imageUrl, nutriScoreGrade=excluded.nutriScoreGrade,
                srcUpdatedAt=excluded.srcUpdatedAt, syncedAt=datetime('now')
        ''', [friend['id'], origin, r['kind'], r['key'], r['barcode'], r['name'], r['brand'] or '', r.get('kcal100g'),
              r.get('protein100g'), r.get('carbs100g'), r.get('fat100g'), r.get('fibre100g'), r.get('satFat100g'), r.get('salt100g'),
              r.get('servingG'), r['imageUrl'],
              r.get('nutriScoreGrade'), r.get('updatedAt')])
        keep.add((r['kind'], r['key']))
    for old in db.execute('SELECT id, kind, key FROM SharedFood WHERE friendId=?', [friend['id']]).fetchall():
        if (old['kind'], old['key']) not in keep:
            db.execute('DELETE FROM SharedFood WHERE id=?', [old['id']])
    db.execute("UPDATE Friend SET lastFoodSync=datetime('now') WHERE id=?", [friend['id']])
    db.commit()
    log.info('Shared foods: %d food(s) from %s', len(rows), origin)
    return len(rows), None


def _as_product(r):
    return {
        'barcode': r['barcode'], 'name': r['name'], 'brand': r['brand'] or '',
        'kcal_per_100g': r['kcal100g'], 'protein_per_100g': r['protein100g'], 'carbs_per_100g': r['carbs100g'],
        'fat_per_100g': r['fat100g'], 'fibre_per_100g': r['fibre100g'], 'sat_fat_per_100g': r['satFat100g'],
        'salt_per_100g': r['salt100g'], 'serving_g': r['servingG'],
        'image_url': r['imageUrl'], 'nutri_score_grade': r['nutriScoreGrade'],
        'shared_from': r['origin'],
        '_overridden' if r['kind'] == 'override' else '_custom': True,
    }


def by_barcode(barcode):
    """A friend's corrected version of this barcode, as a product dict (or None). Latest edit wins if several friends have one."""
    if not barcode:
        return None
    r = query_db("SELECT * FROM SharedFood WHERE barcode=? AND kind='override' ORDER BY srcUpdatedAt DESC LIMIT 1", [barcode], one=True)
    return _as_product(r) if r else None


def overlay(product, shared):
    """Apply a shared food on top of an Open Food Facts product (same merge the local override does)."""
    return {
        **product,
        'name': shared['name'],
        'brand': shared.get('brand') or product.get('brand', ''),
        'kcal_per_100g': shared['kcal_per_100g'], 'protein_per_100g': shared['protein_per_100g'],
        'carbs_per_100g': shared['carbs_per_100g'], 'fat_per_100g': shared['fat_per_100g'],
        'fibre_per_100g': shared['fibre_per_100g'] if shared.get('fibre_per_100g') is not None else product.get('fibre_per_100g'),
        **{k: shared[k] if shared.get(k) is not None else product.get(k) for k in ('sat_fat_per_100g', 'salt_per_100g')},
        'serving_g': shared.get('serving_g') or product.get('serving_g'),
        'image_url': shared.get('image_url') or product.get('image_url'),
        'nutri_score_grade': shared.get('nutri_score_grade') or product.get('nutri_score_grade'),
        'shared_from': shared['shared_from'],
        '_overridden': True,
    }


def search(q, limit=8):
    """Friends' barcode-less custom foods whose name/brand contains every word of the query."""
    words = [w for w in _norm(q).split() if w]
    if not words:
        return []
    cond = ' AND '.join(["lower(name || ' ' || coalesce(brand,'')) LIKE ?"] * len(words))
    rows = query_db(f"SELECT * FROM SharedFood WHERE kind='custom' AND {cond} ORDER BY name COLLATE NOCASE LIMIT ?",
                    [f'%{w}%' for w in words] + [limit])
    return [_as_product(r) for r in rows]
