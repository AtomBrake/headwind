// Starting a segment race (templates/challenge_new.html, routes/challenges.new_race): three steps on one form. 1, who races: the class
// (which efforts count) and the friends invited. 2, the segments: a list with a search, sorts and a map that follow each other, and a tray of
// the picked ones in race order (up, down, out). 3, the dates and a name. The picks go as hidden `segments` fields in tray order, the order
// services/segment_race.picked keeps; the rest are the short form's own fields, so challenges.start takes either. Opened from a race being
// drafted (RP.draft, static/js/race_draft.js), the tray is that draft until the race is started.
var RP = JSON.parse(document.getElementById('rpData').textContent);
var rp = { step: 1, picks: RP.picks.slice(), map: null, layers: {}, shown: {}, fitted: null, lit: null };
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
    return all || !anyDone || rpStats(s, racers).by || rp.picks.indexOf(s.id) >= 0;
  });
  return { family: ofFamily, keep: keep, anyDone: anyDone, racers: racers, all: all, q: q };
}

function rpSorted(list, racers) {
  var how = document.getElementById('rpSort').value, c = rp.map && rp.map._loaded ? rp.map.getCenter() : null;
  var stats = {};
  list.forEach(function (s) { stats[s.id] = rpStats(s, racers); });
  function byName(a, b) { return a.key < b.key ? -1 : a.key > b.key ? 1 : (a.distanceM || 0) - (b.distanceM || 0); }
  function away(s) {
    var dy = s.start[0] - c.lat, dx = (s.start[1] - c.lng) * Math.cos(c.lat * Math.PI / 180);
    return dx * dx + dy * dy;
  }
  return list.slice().sort(function (a, b) {
    var x = stats[a.id], y = stats[b.id];
    if (how === 'all') return (y.by - x.by) || (y.total - x.total) || byName(a, b);
    if (how === 'most') return (y.total - x.total) || (y.by - x.by) || byName(a, b);
    if (how === 'recent') return ((y.last || '') < (x.last || '') ? -1 : (y.last || '') > (x.last || '') ? 1 : 0) || byName(a, b);
    if (how === 'near' && c) return away(a) - away(b) || byName(a, b);
    return byName(a, b);
  });
}

function rpRow(s, racers, full) {
  var st = rpStats(s, racers), on = rp.picks.indexOf(s.id) >= 0;
  var meta = [rpDist(s.distanceM)];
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
  var f = rpFilter(), full = rp.picks.length >= RP.max;
  rpLines(f.keep);
  var inView = document.getElementById('rpInView').checked && rp.map;
  var view = inView ? rp.map.getBounds() : null;
  var rows = f.keep.filter(function (s) { return !view || view.intersects(s.box); });
  var note = [];
  if (!f.family.length) note.push('No ' + (rpFamily() === 'foot' ? 'on-foot ' : 'ride ') + 'segments for this race yet: make one on an activity’s page, or follow a friend who shares theirs.');
  else {
    note.push(rows.length + ' of ' + f.family.length + ' segment' + (f.family.length !== 1 ? 's' : ''));
    if (view && rows.length < f.keep.length) note.push((f.keep.length - rows.length) + ' more off the map');
    if (!f.all && f.anyDone && f.keep.length < f.family.length && !f.q) note.push('the rest nobody in the race has done (Show all)');
    if (!f.anyDone) note.push('nobody in the race has done any of these yet, so all are shown');
  }
  var unknown = [];
  document.querySelectorAll('input[name=tokens]:checked').forEach(function (b) {
    var t = RP.tokens.find(function (t) { return String(t.id) === b.value; });
    if (t && !t.rider) unknown.push(t.name);
  });
  if (unknown.length) note.push('what ' + unknown.join(' and ') + (unknown.length > 1 ? ' have' : ' has') + ' done isn’t known here');
  document.getElementById('rpListNote').textContent = note.join(' · ') + '.';
  var list = document.getElementById('rpList');
  list.innerHTML = rows.length ? rpSorted(rows, f.racers).map(function (s) { return rpRow(s, f.racers, full); }).join('')
                               : (f.family.length ? '<li class="rp-empty">Nothing here' + (f.q ? ' by that name' : '') + (view ? ' on this part of the map' : '') + '.</li>' : '');
  rpTray();
}

function rpRowClick(id, ev) {
  if (ev && ev.target && ev.target.tagName === 'INPUT') return;
  rpToggle(id);
}

function rpToggle(id) {
  var at = rp.picks.indexOf(id);
  if (at >= 0) rp.picks.splice(at, 1);
  else if (rp.picks.length >= RP.max) { rpSay('A race has at most ' + RP.max + ' segments: take one out first.'); rpDraw(); return; }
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

function rpTray() {
  var segs = rp.picks.map(function (id) { return RP_BY_ID[id]; });
  var dist = 0, gain = 0;
  segs.forEach(function (s) { dist += s.distanceM || 0; gain += s.elevationGainM || 0; });
  document.getElementById('rpCount').textContent = segs.length ? segs.length + ' of ' + RP.max + ' segments' : 'No segments picked yet (up to ' + RP.max + ')';
  document.getElementById('rpTotals').textContent = segs.length ? rpDist(dist) + ' · ' + rpElev(gain) + ' in all' : '';
  document.getElementById('rpTrayList').innerHTML = segs.map(function (s, i) {
    return '<li><span class="race-num">' + (i + 1) + '</span><span class="rp-name">' + rpEsc(s.name) + '</span>' +
      '<span class="hint">' + rpDist(s.distanceM) + (s.elevationGainM ? ' · ' + rpElev(s.elevationGainM) : '') + '</span>' +
      '<button type="button" class="btn btn-secondary btn-sm" aria-label="Earlier" data-click="rpMove(' + i + ', -1)"' + (i ? '' : ' disabled') + '>↑</button>' +
      '<button type="button" class="btn btn-secondary btn-sm" aria-label="Later" data-click="rpMove(' + i + ', 1)"' + (i < segs.length - 1 ? '' : ' disabled') + '>↓</button>' +
      '<button type="button" class="btn btn-danger-quiet btn-sm" aria-label="Take out" data-click="rpDrop(' + i + ')">✕</button></li>';
  }).join('');
  if (segs.length < RP.max) rpSay(segs.length ? 'The race goes in this order.' : 'Tick segments in the list, or click their lines on the map.');
  else if (document.getElementById('rpTrayHint').textContent.indexOf('at most') < 0) rpSay('That’s the most a race has.');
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
    if (document.getElementById('rpInView').checked || document.getElementById('rpSort').value === 'near') rpDraw();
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
      var line = L.polyline(s.line || [s.start, s.end], rpStyle(s)).bindTooltip(s.name, { sticky: true });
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
  if (b.isValid()) rp.map.fitBounds(b, { padding: [20, 20], maxZoom: 15 });
  else rp.map.setView([54, -2], 5);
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
  if (n === 3 && !rp.picks.length) { rpSay('Pick at least one segment.'); return; }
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
    (who.length ? 'with ' + who.join(', ') : 'on your own: nobody invited');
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
