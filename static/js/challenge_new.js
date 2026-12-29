// Starting a segment race (templates/challenge_new.html, routes/challenges.new_race): three steps on one form. 1, who races: the class
// (which efforts count) and the friends invited. 2, the segments: a list with a search, sorts and a map that follow each other, and a tray of
// the picked ones in race order (up, down, out). 3, the dates and a name. The picks go as hidden `segments` fields in tray order, the order
// services/segment_race.picked keeps; the rest are the short form's own fields, so challenges.start takes either. Opened from a race being
// drafted (RP.draft, static/js/race_draft.js), the tray is that draft until the race is started.
var RP = JSON.parse(document.getElementById('rpData').textContent);
var rp = { step: 1, picks: RP.picks.slice(), map: null, layers: {}, shown: {}, fitted: null, lit: null,
           near: null, nearLayer: null, nearOptions: [], nearAt: -1, away: {}, awayFrom: null, drag: null };
var RP_BY_ID = {};
RP.segments.forEach(function (s) {
  RP_BY_ID[s.id] = s;
  var pts = s.line || [s.start, s.end];
  var lats = pts.map(function (p) { return p[0]; }), lngs = pts.map(function (p) { return p[1]; });
  s.box = [[Math.min.apply(null, lats), Math.min.apply(null, lngs)], [Math.max.apply(null, lats), Math.max.apply(null, lngs)]];
  s.key = (s.name || '').toLowerCase();
});

function rpEsc(s) {
  return String(s == null ? '' : s).replace(/[&<>"']/g, function (c) { return { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]; });
}
function rpDist(m) { var v = UNITS.toDist(m); return v.toFixed(v < 1 ? 2 : 1) + ' ' + UNITS.dist; }
function rpElev(m) { return Math.round(UNITS.toElev(m)) + ' ' + UNITS.elev; }

function rpClassNow() { return document.getElementById('rpClass').value; }
function rpFamily() { return RP.classFamily[rpClassNow()]; }

// The riders in the race whose efforts are known here: the rider, and each invited friend whose feed we follow (paired by name, server side)
function rpRacers() {
  if (RP.racers) return RP.racers.map(String);                  // a friend's race, a change to it being suggested: those in it
  var out = [String(RP.me)];
  document.querySelectorAll('input[name=tokens]:checked').forEach(function (b) {
    var t = RP.tokens.find(function (t) { return String(t.id) === b.value; });
    if (t && t.rider && out.indexOf(String(t.rider)) < 0) out.push(String(t.rider));
  });
  return out;
}

// How often a rider has done a segment, counting what the race's class would: pedalled ('p'), e-bike ('e'), or both for all rides
function rpDone(s, rid) {
  var e = s.efforts[rid];
  if (!e) return [0, null];
  var cls = rpClassNow(), n = 0, last = null;
  ['p', 'e'].forEach(function (k) {
    if (!e[k] || (cls === 'bike' && k === 'e') || (cls === 'ebike' && k === 'p')) return;
    n += e[k][0];
    if (!last || e[k][1] > last) last = e[k][1];
  });
  return [n, last];
}

function rpStats(s, racers) {
  var by = 0, total = 0, last = null, mine = [0, null];
  racers.forEach(function (rid, i) {
    var d = rpDone(s, rid);
    if (i === 0) mine = d;
    if (d[0]) { by++; total += d[0]; if (!last || d[1] > last) last = d[1]; }
  });
  return { by: by, total: total, last: last, mine: mine };
}

function rpFace(r, title) {
  if (r.avatar) return '<img src="' + rpEsc(r.avatar) + '" class="rider-avatar" alt="" title="' + rpEsc(title) + '">';
  return '<span class="rider-initial" title="' + rpEsc(title) + '">' + rpEsc((r.name || '?')[0].toUpperCase()) + '</span>';
}

// ── The list ──

function rpShowAll() { rpDraw(); rpFit(); }

function rpFilter() {
  var fam = rpFamily(), racers = rpRacers(), q = document.getElementById('rpSearch').value.trim().toLowerCase();
  var all = document.getElementById('rpShowAll').checked;
  var ofFamily = RP.segments.filter(function (s) { return s.family === fam; });
  var anyDone = ofFamily.some(function (s) { return rpStats(s, racers).by; });
  var keep = ofFamily.filter(function (s) {
    if (q && s.key.indexOf(q) < 0) return false;
    return all || q || !anyDone || rpStats(s, racers).by || rp.picks.indexOf(s.id) >= 0;
  });
  return { family: ofFamily, keep: keep, anyDone: anyDone, racers: racers, all: all, q: q };
}

function rpSorted(list, racers) {
  var how = document.getElementById('rpSort').value, from = how === 'near' ? rpNearFrom() : null;
  var stats = {};
  list.forEach(function (s) { stats[s.id] = rpStats(s, racers); });
  function byName(a, b) { return a.key < b.key ? -1 : a.key > b.key ? 1 : (a.distanceM || 0) - (b.distanceM || 0); }
  return list.slice().sort(function (a, b) {
    var x = stats[a.id], y = stats[b.id];
    if (how === 'all') return (y.by - x.by) || (y.total - x.total) || byName(a, b);
    if (how === 'most') return (y.total - x.total) || (y.by - x.by) || byName(a, b);
    if (how === 'recent') return ((y.last || '') < (x.last || '') ? -1 : (y.last || '') > (x.last || '') ? 1 : 0) || byName(a, b);
    if (from) return rpAway(a, from) - rpAway(b, from) || byName(a, b);
    return byName(a, b);
  });
}

// ── Nearest to: the map's centre, or a place picked from the box (coordinates, a segment, a saved route, a place looked up) ──

// The line to measure from for the nearest sort: the place picked, else the map's centre; null before the map has one
function rpNearFrom() {
  if (rp.near) return rp.near.line;
  if (rp.map && rp.map._loaded) { var c = rp.map.getCenter(); return [[c.lat, c.lng]]; }
  return null;
}

// How far a segment is from a line, in km: its nearest point (of its thinned line) to the line's nearest point
function rpAway(s, from) {
  var key = from === rp.awayFrom ? s.id : null;
  if (key !== null && rp.away[key] !== undefined) return rp.away[key];
  var pts = s.line || [s.start, s.end], best = Infinity;
  for (var i = 0; i < from.length; i++) best = Math.min(best, PlaceSearch.km(from[i], pts));
  if (key !== null) rp.away[key] = best;
  return best;
}

function rpSortChange() {
  var near = document.getElementById('rpSort').value === 'near';
  document.getElementById('rpNearBox').hidden = !near;
  if (!near) rpNearOptions([]);
  rpDraw();
}

// What the box offers as it's typed in: coordinates, segments and routes by name (no lookup), and Find for a place name
function rpNearType() {
  var text = document.getElementById('rpNear').value;
  rpNearError(null);
  if (!text.trim()) { rpNearSet(null); rpNearOptions([]); return; }
  var things = RP.segments.filter(function (s) { return s.family === rpFamily(); })
    .map(function (s) { return { name: s.name, kind: 'segment', line: s.line || [s.start, s.end] }; })
    .concat(RP.routes.map(function (r) { return { name: r.name, kind: 'route', line: r.line }; }));
  var found = PlaceSearch.local(text, things, 8);
  if (RP.lookup && !PlaceSearch.coords(text)) found.push({ name: text.trim(), kind: 'lookup' });
  rpNearOptions(found);
}

var RP_NEAR_KIND = { coords: 'Coordinates', segment: 'Segment', route: 'Saved route', place: 'Place', lookup: 'Look up' };

function rpNearOptions(list) {
  rp.nearOptions = list;
  rp.nearAt = list.length ? 0 : -1;
  var ul = document.getElementById('rpNearList'), box = document.getElementById('rpNear');
  ul.innerHTML = list.map(function (o, i) {
    return '<li role="option" id="rpNearOpt' + i + '" class="' + (i === rp.nearAt ? 'on' : '') + '" aria-selected="' + (i === rp.nearAt) + '" ' +
      'data-click="rpNearPick(' + i + ')"><span class="rp-near-kind">' + RP_NEAR_KIND[o.kind] + '</span> ' +
      (o.kind === 'lookup' ? '“' + rpEsc(o.name) + '” on the map' : rpEsc(o.name)) + '</li>';
  }).join('');
  ul.hidden = !list.length;
  box.setAttribute('aria-expanded', list.length ? 'true' : 'false');
  if (list.length) box.setAttribute('aria-activedescendant', 'rpNearOpt0'); else box.removeAttribute('aria-activedescendant');
}

function rpNearKey(ev) {
  var n = rp.nearOptions.length;
  if (ev.key === 'ArrowDown' || ev.key === 'ArrowUp') {
    if (!n) return;
    ev.preventDefault();
    rp.nearAt = (rp.nearAt + (ev.key === 'ArrowDown' ? 1 : n - 1)) % n;
    document.querySelectorAll('#rpNearList li').forEach(function (li, i) {
      li.classList.toggle('on', i === rp.nearAt);
      li.setAttribute('aria-selected', i === rp.nearAt ? 'true' : 'false');
    });
    document.getElementById('rpNear').setAttribute('aria-activedescendant', 'rpNearOpt' + rp.nearAt);
  } else if (ev.key === 'Enter') {
    ev.preventDefault();                            // never submits the race form
    if (n) rpNearPick(rp.nearAt);
    else if (RP.lookup && document.getElementById('rpNear').value.trim()) rpNearLookup();
  } else if (ev.key === 'Escape') {
    rpNearOptions([]);
  }
}

function rpNearPick(i) {
  var o = rp.nearOptions[i];
  if (!o) return;
  if (o.kind === 'lookup') { rpNearLookup(); return; }
  document.getElementById('rpNear').value = o.name;
  rpNearOptions([]);
  rpNearSet(o);
}

// Look the typed name up on the server (services/place_search.py): only on Enter or Find, never as it's typed
function rpNearLookup() {
  var text = document.getElementById('rpNear').value.trim();
  if (!text || !RP.lookup) return;
  rpNearError('Looking up “' + text + '”…');
  PlaceSearch.lookup(text, function (r) {
    if (document.getElementById('rpNear').value.trim() !== text) return;      // typed on since
    if (r.error) { rpNearOptions([]); rpNearError(r.error); return; }
    if (!r.places.length) { rpNearOptions([]); rpNearError('No place found with the name “' + text + '”.'); return; }
    rpNearError(r.places.length > 1 ? 'Select one:' : null);
    if (r.places.length === 1) { document.getElementById('rpNear').value = r.places[0].name; rpNearOptions([]); rpNearSet(r.places[0]); }
    else rpNearOptions(r.places);
  });
}

function rpNearError(text) {
  var p = document.getElementById('rpNearError');
  p.textContent = text || '';
  p.hidden = !text;
}

// Measure from this place (null: the map's centre again), with a pin, and move the map to it
function rpNearSet(o) {
  rp.near = o ? { name: o.name, line: o.line } : null;
  rp.away = {}; rp.awayFrom = rp.near ? rp.near.line : null;
  if (rp.nearLayer) { rp.map.removeLayer(rp.nearLayer); rp.nearLayer = null; }
  if (o && rp.map) {
    var style = { color: cssVar('--c-orange'), weight: 3, opacity: 0.9, dashArray: '2 6', interactive: false };
    rp.nearLayer = o.line.length > 1 ? L.polyline(o.line, style)
                                     : L.circleMarker(o.line[0], { radius: 7, color: cssVar('--c-orange'), weight: 3, fillOpacity: 0.25, interactive: false });
    rp.nearLayer.addTo(rp.map);
    var b = o.box ? L.latLngBounds(o.box) : L.latLngBounds(o.line);
    var mine = rp.near;
    rpMapMove(function () {
      if (rp.near !== mine) return;                // another place picked, or the box emptied, before the map was free
      if (o.line.length > 1 || o.box) rp.map.fitBounds(b, { padding: [20, 20], maxZoom: 14, animate: false });
      else rp.map.setView(o.line[0], Math.max(rp.map.getZoom(), 12), { animate: false });
    });
  }
  rpDraw();
}

function rpRow(s, racers, full, from) {
  var st = rpStats(s, racers), on = rp.picks.indexOf(s.id) >= 0;
  var meta = [rpDist(s.distanceM)];
  if (from) meta.unshift(rpDist(rpAway(s, from) * 1000) + ' away');
  if (s.elevationGainM) {
    meta.push(rpElev(s.elevationGainM));
    if (s.distanceM) meta.push((100 * s.elevationGainM / s.distanceM).toFixed(1) + '% avg');
  }
  meta.push(st.mine[0] ? 'you: ' + st.mine[0] + '×, last ' + fmtDate(st.mine[1]) : 'not done by you');
  if (s.holders) meta.push(rpEsc(s.holders));                // who has it: "From Sam and Alex", "Yours and Sam’s"
  var faces = racers.slice(1).map(function (rid) {
    var d = rpDone(s, rid), r = RP.riders[rid];
    return d[0] && r ? rpFace(r, r.name + ': ' + d[0] + '×, last ' + fmtDate(d[1])) : '';
  }).join('');
  var dis = full && !on;
  return '<li class="rp-row' + (on ? ' picked' : '') + (dis ? ' full' : '') + '" data-seg="' + s.id + '" data-click="rpRowClick(' + s.id + ', event)">' +
    '<input type="checkbox" aria-label="Race ' + rpEsc(s.name) + '"' + (on ? ' checked' : '') + (dis ? ' disabled' : '') +
    ' data-change="rpToggle(' + s.id + ')">' +
    '<span class="rp-name">' + (on ? '<span class="race-num">' + (rp.picks.indexOf(s.id) + 1) + '</span> ' : '') + rpEsc(s.name) + '</span>' +
    '<span class="rp-faces">' + faces + '</span>' +
    '<span class="rp-meta">' + meta.join(' · ') + '</span></li>';
}

function rpDraw() {
  var f = rpFilter(), full = rp.picks.length >= RP.max, from = document.getElementById('rpSort').value === 'near' ? rpNearFrom() : null;
  rpLines(f.keep);
  var inView = document.getElementById('rpInView').checked && rp.map;
  var view = inView ? rp.map.getBounds() : null;
  var rows = f.keep.filter(function (s) { return !view || view.intersects(s.box); });
  var note = [];
  if (!f.family.length) note.push('No ' + (RP.familyNouns[rpFamily()] || 'ride') + ' segments for this race yet. Make one on the page of an activity, or follow a friend who shares segments.');
  else {
    note.push(rows.length + ' of ' + f.family.length + ' segment' + (f.family.length !== 1 ? 's' : ''));
    if (view && rows.length < f.keep.length) note.push((f.keep.length - rows.length) + ' more not on this part of the map');
    if (!f.all && f.anyDone && f.keep.length < f.family.length && !f.q) note.push('nobody in the race did the others (Show all)');
    if (!f.anyDone) note.push('nobody in the race did one of these yet, thus the list shows all');
  }
  var unknown = [];
  document.querySelectorAll('input[name=tokens]:checked').forEach(function (b) {
    var t = RP.tokens.find(function (t) { return String(t.id) === b.value; });
    if (t && !t.rider) unknown.push(t.name);
  });
  if (unknown.length) note.push('this Headwind does not know which segments ' + unknown.join(' and ') + ' did');
  document.getElementById('rpListNote').textContent = note.join(' · ') + '.';
  var list = document.getElementById('rpList');
  list.innerHTML = rows.length ? rpSorted(rows, f.racers).map(function (s) { return rpRow(s, f.racers, full, from); }).join('')
                               : (f.family.length ? '<li class="rp-empty">Nothing here' + (f.q ? ' with that name' : '') + (view ? ' on this part of the map' : '') + '.</li>' : '');
  rpTray();
}

function rpRowClick(id, ev) {
  if (ev && ev.target && ev.target.tagName === 'INPUT') return;
  rpToggle(id);
}

function rpToggle(id) {
  var at = rp.picks.indexOf(id);
  if (at >= 0) rp.picks.splice(at, 1);
  else if (rp.picks.length >= RP.max) { rpSay('A race has a maximum of ' + RP.max + ' segments. First take one out.'); rpDraw(); return; }
  else rp.picks.push(id);
  rpDraw();
}

// ── The tray: the picks in race order ──

function rpSay(text) { document.getElementById('rpTrayHint').textContent = text; }

function rpMove(i, by) {
  var j = i + by;
  if (j < 0 || j >= rp.picks.length) return;
  var t = rp.picks[i]; rp.picks[i] = rp.picks[j]; rp.picks[j] = t;
  rpDraw();
}

function rpDrop(i) { rp.picks.splice(i, 1); rpDraw(); }

// Drag a pick by its grip to another place in the race, with a mouse, a pen or a finger (pointer events, so one path for all three). The row
// moves among the others as it's dragged, and the order is kept when it's let go; the up and down buttons do the same from the keyboard.
var RP_EDGE = 32;                                // px from the top or bottom of a tray that scrolls (a phone's): it scrolls while dragging there

function rpDragStart(ev) {
  var grip = ev.target.closest ? ev.target.closest('.rp-grip') : null;
  if (!grip || rp.drag || (ev.pointerType === 'mouse' && ev.button !== 0)) return;
  ev.preventDefault();
  var li = grip.parentNode, list = li.parentNode;
  rp.drag = { li: li, list: list, pointer: ev.pointerId, grab: ev.clientY - li.getBoundingClientRect().top, y: ev.clientY, timer: null };
  try { grip.setPointerCapture(ev.pointerId); } catch (e) { /* the pointer is already gone */ }
  li.classList.add('dragging');
  list.classList.add('sorting');
  rp.drag.timer = setInterval(rpDragScroll, 30);
}

function rpDragMove(ev) {
  var d = rp.drag;
  if (!d || ev.pointerId !== d.pointer) return;
  ev.preventDefault();
  d.y = ev.clientY;
  rpDragPlace();
}

// The dragged row goes after the other rows whose middle is above the pointer, and is drawn under the pointer. The others move round it, not
// it among them: taking the row out of the page, even to put it straight back, would end its hold on the pointer.
function rpDragPlace() {
  var d = rp.drag;
  d.li.style.transform = '';
  var others = Array.prototype.filter.call(d.list.children, function (c) { return c !== d.li; });
  var n = others.filter(function (c) { var r = c.getBoundingClientRect(); return d.y > r.top + r.height / 2; }).length;
  others.slice(0, n).forEach(function (c) {
    if (d.li.compareDocumentPosition(c) & Node.DOCUMENT_POSITION_FOLLOWING) d.list.insertBefore(c, d.li);
  });
  var after = others.slice(n);
  for (var k = after.length - 1; k >= 0; k--) {
    if (d.li.compareDocumentPosition(after[k]) & Node.DOCUMENT_POSITION_PRECEDING) d.list.insertBefore(after[k], d.li.nextSibling);
  }
  d.li.style.transform = 'translateY(' + Math.round(d.y - d.grab - d.li.getBoundingClientRect().top) + 'px)';
}

function rpDragScroll() {
  var d = rp.drag;
  if (!d || d.list.scrollHeight <= d.list.clientHeight) return;
  var r = d.list.getBoundingClientRect(), by = d.y < r.top + RP_EDGE ? -8 : d.y > r.bottom - RP_EDGE ? 8 : 0;
  if (by) { d.list.scrollTop += by; rpDragPlace(); }
}

function rpDragEnd(ev) {
  var d = rp.drag;
  if (!d || ev.pointerId !== d.pointer) return;
  clearInterval(d.timer);
  rp.drag = null;
  var order = Array.prototype.map.call(d.list.children, function (c) { return rp.picks[Number(c.dataset.i)]; });
  var at = Array.prototype.indexOf.call(d.list.children, d.li);
  var moved = ev.type !== 'pointercancel' && order.join() !== rp.picks.join();
  if (moved) rp.picks = order;
  rpDraw();                                      // let go where it started, or cancelled: drawn as it was
  if (moved) rpSay(RP_BY_ID[order[at]].name + ' is number ' + (at + 1) + ' now.');
}

(function () {
  var tray = document.getElementById('rpTrayList');
  tray.addEventListener('pointerdown', rpDragStart);
  tray.addEventListener('pointermove', rpDragMove);
  tray.addEventListener('pointerup', rpDragEnd);
  tray.addEventListener('pointercancel', rpDragEnd);
  document.addEventListener('click', function (ev) {          // the Nearest to choices close on a click anywhere else
    if (rp.nearOptions.length && !document.getElementById('rpNearBox').contains(ev.target)) rpNearOptions([]);
  });
})();

function rpTray() {
  if (rp.drag) return;                           // drawn again when the row is let go
  var segs = rp.picks.map(function (id) { return RP_BY_ID[id]; });
  var dist = 0, gain = 0;
  segs.forEach(function (s) { dist += s.distanceM || 0; gain += s.elevationGainM || 0; });
  document.getElementById('rpCount').textContent = segs.length ? segs.length + ' segment' + (segs.length !== 1 ? 's' : '') : 'No segments selected yet';
  document.getElementById('rpTotals').textContent = segs.length ? rpDist(dist) + ' · ' + rpElev(gain) + ' in total' : '';
  document.getElementById('rpTrayList').innerHTML = segs.map(function (s, i) {
    return '<li data-i="' + i + '">' + (segs.length > 1 ? '<span class="rp-grip" title="Drag to move it" aria-hidden="true"></span>' : '') +
      '<span class="race-num">' + (i + 1) + '</span><span class="rp-name">' + rpEsc(s.name) + '</span>' +
      '<span class="hint">' + rpDist(s.distanceM) + (s.elevationGainM ? ' · ' + rpElev(s.elevationGainM) : '') + '</span>' +
      '<button type="button" class="btn btn-secondary btn-sm" aria-label="Earlier" data-click="rpMove(' + i + ', -1)"' + (i ? '' : ' disabled') + '>↑</button>' +
      '<button type="button" class="btn btn-secondary btn-sm" aria-label="Later" data-click="rpMove(' + i + ', 1)"' + (i < segs.length - 1 ? '' : ' disabled') + '>↓</button>' +
      '<button type="button" class="btn btn-danger-quiet btn-sm" aria-label="Take out" data-click="rpDrop(' + i + ')">✕</button></li>';
  }).join('');
  if (segs.length < RP.max) rpSay(segs.length ? 'This is the sequence of the race.' : 'Select segments in the list, or click their lines on the map.');
  else if (document.getElementById('rpTrayHint').textContent.indexOf('maximum') < 0) rpSay('This is the maximum for a race.');
  document.getElementById('rpNext2').disabled = !segs.length;
  document.getElementById('rpPicked').innerHTML = rp.picks.map(function (id) { return '<input type="hidden" name="segments" value="' + id + '">'; }).join('');
  var name = document.getElementById('rpName');
  if (name) name.placeholder = segs.length ? 'Race: ' + segs[0].name : 'Race';
  if (RP.draft) RaceDraft.save(RP.me, rpFamily(), segs.map(function (s) { return { id: s.id, name: s.name }; }));   // the tray is the draft
  rpRestyle();
}

// ── The map ──

function rpStyle(s) {
  var on = rp.picks.indexOf(s.id) >= 0, lit = rp.lit === s.id;
  var o = { color: lit ? cssVar('--c-orange') : on ? cssVar('--accent') : cssVar('--c-sky'), weight: lit ? 7 : on ? 6 : 4, opacity: on || lit ? 1 : 0.7 };
  if (!s.line) o.dashArray = '6 6';
  return o;
}

function rpMapOn() {
  if (rp.map) { rp.map.invalidateSize(); return; }
  rp.map = L.map('rpMap');
  HWMap.attach(rp.map, { page: 'racepick', base: 'satlabel' });
  rp.map.on('moveend', function () {
    if (rp.drag) return;
    if (document.getElementById('rpInView').checked || (document.getElementById('rpSort').value === 'near' && !rp.near)) rpDraw();
  });
}

function rpLines(keep) {
  if (!rp.map) return;
  var want = {};
  keep.forEach(function (s) { want[s.id] = true; });
  Object.keys(rp.shown).forEach(function (id) {
    if (!want[id]) { rp.map.removeLayer(rp.layers[id]); delete rp.shown[id]; }
  });
  keep.forEach(function (s) {
    if (!rp.layers[s.id]) {
      var line = L.polyline(s.line || [s.start, s.end], rpStyle(s)).bindTooltip(HWMap.label(s.name), { sticky: true });
      line.on('click', function () { rpToggle(s.id); });
      line.on('mouseover', function () { rpLight(s.id); });
      line.on('mouseout', function () { rpLight(null); });
      rp.layers[s.id] = line;
    }
    if (!rp.shown[s.id]) { rp.layers[s.id].addTo(rp.map); rp.shown[s.id] = true; }
  });
}

function rpRestyle() {
  Object.keys(rp.shown).forEach(function (id) {
    var line = rp.layers[id];
    line.setStyle(rpStyle(RP_BY_ID[id]));
    if (rp.picks.indexOf(Number(id)) >= 0 || rp.lit === Number(id)) line.bringToFront();
  });
}

function rpLight(id) {
  rp.lit = id;
  document.querySelectorAll('#rpList .rp-row.lit').forEach(function (r) { r.classList.remove('lit'); });
  if (id !== null) {
    var row = document.querySelector('#rpList .rp-row[data-seg="' + id + '"]');
    if (row) row.classList.add('lit');
  }
  rpRestyle();
}

// Move the map, at once (no animation, so no zoom is left waiting for a frame to undo it), or once a zoom of the rider's own has ended:
// Leaflet ignores a new view asked for while it zooms, and the map would stay where it was
function rpMapMove(fn) {
  if (rp.map._animatingZoom) rp.map.once('zoomend', function () { rpMapMove(fn); });
  else fn();
}

function rpKm(a, b) {
  var dy = (a[0] - b[0]) * 111.32, dx = (a[1] - b[1]) * 111.32 * Math.cos(a[0] * Math.PI / 180);
  return Math.sqrt(dx * dx + dy * dy);
}

// The map round the picks, else round the top of the list and what's near it (FIT_KM): segments can be continents apart, and the whole world
// is no help. Once for each class's family; panning after that is the rider's.
var RP_FIT_KM = 30, RP_FIT_MOST = 25;
function rpFit() {
  if (!rp.map) return;
  var f = rpFilter(), b = L.latLngBounds([]);
  var around = rp.picks.map(function (id) { return RP_BY_ID[id]; });
  if (!around.length && f.keep.length) {
    var sorted = rpSorted(f.keep, f.racers), first = sorted[0];
    around = sorted.filter(function (s) { return rpKm(s.start, first.start) <= RP_FIT_KM; }).slice(0, RP_FIT_MOST);
  }
  around.forEach(function (s) { b.extend(s.box); });
  rpMapMove(function () {
    if (b.isValid()) rp.map.fitBounds(b, { padding: [20, 20], maxZoom: 15, animate: false });
    else rp.map.setView([54, -2], 5, { animate: false });
  });
  rp.fitted = f.family.length ? rpFamily() : null;
}

function rpFold() {
  var box = document.getElementById('rpMapBox'), folded = box.classList.toggle('folded');
  document.getElementById('rpMapFold').textContent = folded ? 'Show the map' : 'Hide the map';
  if (folded) document.getElementById('rpInView').checked = false;
  else rp.map.invalidateSize();
  rpDraw();
}

// ── Steps ──

function rpGo(n) {
  if (n === 3 && !rp.picks.length) { rpSay('Select a minimum of one segment.'); return; }
  rp.step = n;
  [1, 2, 3].forEach(function (i) { document.getElementById('rpStep' + i).hidden = i !== n; });
  document.querySelectorAll('#rpSteps li').forEach(function (li) {
    var i = Number(li.dataset.step);
    li.className = i === n ? 'on' : i < n ? 'done' : '';
  });
  if (n === 2) {
    rpMapOn();
    if (rp.fitted !== rpFamily()) rpFit();
    rpDraw();
  }
  if (n === 3) rpSummary();
  window.scrollTo(0, 0);
}

function rpSummary() {
  document.getElementById('rpSummary').innerHTML = rp.picks.map(function (id) {
    var s = RP_BY_ID[id];
    return '<li>' + rpEsc(s.name) + ' <span class="hint">' + rpDist(s.distanceM) + (s.elevationGainM ? ' · ' + rpElev(s.elevationGainM) : '') + '</span></li>';
  }).join('');
  var who = [];
  document.querySelectorAll('input[name=tokens]:checked').forEach(function (b) { who.push(b.dataset.name); });
  var opt = document.getElementById('rpClass');
  document.getElementById('rpWho').textContent = opt.options[opt.selectedIndex].textContent.trim() + ' · ' +
    (RP.racers ? 'a suggestion for ' + RP.starter : who.length ? 'with ' + who.join(', ') : 'only you: no friends invited');
}

// Only the segments of the class's family; a pick of the other family is let go
function rpClass() {
  var sel = document.getElementById('rpClass');
  document.getElementById('rpClassHint').textContent = sel.options[sel.selectedIndex].dataset.hint || '';
  var fam = rpFamily();
  rp.picks = rp.picks.filter(function (id) { return RP_BY_ID[id].family === fam; });
  rpTray();
}

function rpInvite() { if (rp.step === 2) rpDraw(); }

function rpSubmit() {
  if (!rp.picks.length) { rpGo(2); return false; }
  if (RP.draft) RaceDraft.drop(RP.me);         // started: an error comes back with draft=1, and the tray saves it again
  return true;
}

rpTray();
