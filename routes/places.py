"""Looking up a typed place (services/place_search.py), for a page's "near …" box: the race picker's Nearest to today, the heatmap's place
search later. GET /places/search?q=… gives {places: [{name, lat, lng, box}]}, or {places: [], error} when lookups are off or the Nominatim
didn't answer. Pasted coordinates come straight back without a lookup. Refused in demo mode (services/demo.DENIED_ENDPOINTS)."""
from flask import Blueprint, jsonify, request

from services import place_search

bp = Blueprint('places', __name__)


@bp.route('/places/search')
def search():
    try:
        return jsonify({'places': place_search.lookup(request.args.get('q', ''))})
    except place_search.Unavailable as e:
        return jsonify({'places': [], 'error': str(e)})
