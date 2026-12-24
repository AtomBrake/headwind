// Finding a place by what's typed, for a page's "near …" box (the race picker's Nearest to, static/js/challenge_new.js; the heatmap's place
// search later). Three kinds, best first: pasted coordinates (read here, no lookup), the page's own named things with a line (segments, saved
// routes: the caller passes them), then, only when asked (Enter or a button, never as you type), a place name looked up on the server
// (/places/search, services/place_search.py), which sends what was typed to Nominatim and so is off unless Settings says where.
var PlaceSearch = (function () {
  var NUM = '([-+]?\\d{1,3}(?:\\.\\d+)?)';
  var PAIR = new RegExp('^\\s*' + NUM + '\\s*[,;\\s]\\s*' + NUM + '\\s*$');
  var HEMI = /^\s*(\d{1,3}(?:\.\d+)?)\s*°?\s*([NS])\s*[,;\s]\s*(\d{1,3}(?:\.\d+)?)\s*°?\s*([EW])\s*$/i;
  var OSM_HASH = new RegExp('#map=\\d+(?:\\.\\d+)?/' + NUM + '/' + NUM);
  var AT = new RegExp('[@=/]' + NUM + ',' + NUM);

  function ok(lat, lng) {
    return lat >= -90 && lat <= 90 && lng >= -180 && lng <= 180 ? [Math.round(lat * 1e6) / 1e6, Math.round(lng * 1e6) / 1e6] : null;
  }

  // [lat, lng] from "54.45, -3.08", "54.45 -3.08", "54.45° N, 3.08° W", geo:54.45,-3.08, or a map link with them in; else null. As
  // services/place_search.coords.
  function coords(text) {
    var t = String(text || '').trim(), m;
    if (!t) return null;
    if (/^geo:/i.test(t)) t = t.slice(4).split(';')[0].split('?')[0];
    if ((m = PAIR.exec(t))) return ok(parseFloat(m[1]), parseFloat(m[2]));
    if ((m = HEMI.exec(t))) {
      var lat = parseFloat(m[1]), lng = parseFloat(m[3]);
      return ok(m[2].toUpperCase() === 'S' ? -lat : lat, m[4].toUpperCase() === 'W' ? -lng : lng);
    }
    if ((m = OSM_HASH.exec(t))) return ok(parseFloat(m[1]), parseFloat(m[2]));
    if (t.indexOf('://') >= 0 && (m = AT.exec(t))) return ok(parseFloat(m[1]), parseFloat(m[2]));
    return null;
  }

  function key(s) { return String(s || '').toLowerCase().replace(/\s+/g, ' ').trim(); }

  // What's typed, as places with no lookup: coordinates, then the named things whose name has every word typed, names starting with it
  // first. things: [{name, kind ('segment', 'route'), line: [[lat, lng], ...]}]. [{name, kind, line}] at most `most`.
  function local(text, things, most) {
    var c = coords(text);
    if (c) return [{ name: c[0] + ', ' + c[1], kind: 'coords', line: [c] }];
    var q = key(text);
    if (!q) return [];
    var words = q.split(' ');
    var hits = things.filter(function (t) {
      var n = key(t.name);
      return t.line && t.line.length && words.every(function (w) { return n.indexOf(w) >= 0; });
    });
    hits.sort(function (a, b) {
      var x = key(a.name).indexOf(q) === 0 ? 0 : 1, y = key(b.name).indexOf(q) === 0 ? 0 : 1;
      return (x - y) || (key(a.name) < key(b.name) ? -1 : key(a.name) > key(b.name) ? 1 : 0);
    });
    return hits.slice(0, most || 8);
  }

  // Look a place name up on the server. done({places: [{name, kind 'place', line: [[lat, lng]], box}], error}).
  function lookup(text, done) {
    fetch('/places/search?q=' + encodeURIComponent(text), { headers: { Accept: 'application/json' } })
      .then(function (r) { return r.json().catch(function () { return { error: 'The place search did not reply.' }; }); })
      .then(function (d) {
        done({ places: (d.places || []).map(function (p) { return { name: p.name, kind: 'place', line: [[p.lat, p.lng]], box: p.box }; }),
               error: d.error || null });
      })
      .catch(function () { done({ places: [], error: 'Headwind could not connect to the place search.' }); });
  }

  // Roughly how far, in km, from a point to the nearest point of a line (a place is a line of one point)
  function km(p, line) {
    var best = Infinity;
    for (var i = 0; i < line.length; i++) {
      var q = line[i], dy = (p[0] - q[0]) * 111.32, dx = (p[1] - q[1]) * 111.32 * Math.cos(p[0] * Math.PI / 180), d = dx * dx + dy * dy;
      if (d < best) best = d;
    }
    return Math.sqrt(best);
  }

  return { coords: coords, local: local, lookup: lookup, km: km };
})();
