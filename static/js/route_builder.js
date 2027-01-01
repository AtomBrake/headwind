var PAGE = JSON.parse(document.getElementById('plannerData').textContent);
// ── Map setup ─────────────────────────────────────────────────────
var map = L.map('plannerMap', { zoomControl: false })
           .setView([PAGE.lat, PAGE.lng], 11);

L.control.zoom({ position: 'topright' }).addTo(map);
var hereButton = L.control({ position: 'topright' });
hereButton.onAdd = function() { L.DomEvent.disableClickPropagation($('btnHere')); return $('btnHere'); };
hereButton.addTo(map);

HWMap.attach(map, { page: 'routes', base: 'scheme' });      // starts on the grey that matches the page
if (PAGE.routing) map.attributionControl.addAttribution('Routes: © <a href="https://www.openstreetmap.org/copyright">OpenStreetMap contributors</a>');

// In the part of the map that the panel and the profile leave free
function fit(bounds) {
  var wide = window.matchMedia('(min-width: 701px)').matches;
  map.fitBounds(bounds, wide ? { paddingTopLeft: [340, 40], paddingBottomRight: [60, 190] } : { padding: [30, 30] });
}

// ── Your location ─────────────────────────────────────────────────
var here = L.layerGroup().addTo(map);     // the dot, and the circle of how exact it is. Only this page has them

function goHere() {
  var btn = $('btnHere');
  if (btn.getAttribute('aria-busy') === 'true') return;
  if (!window.isSecureContext || !navigator.geolocation) {
    return hereError('Your browser gives your location only to an https address. Open Headwind at its https address and try again.');
  }
  btn.setAttribute('aria-busy', 'true');
  navigator.geolocation.getCurrentPosition(function(pos) {
    btn.removeAttribute('aria-busy');
    var at = L.latLng(pos.coords.latitude, pos.coords.longitude), exact = pos.coords.accuracy || 0;
    map.closePopup();
    here.clearLayers();
    // not interactive: a click on them adds a waypoint, as on the map
    L.circle(at, { radius: exact, interactive: false, color: cssVar('--info'), weight: 1, fillOpacity: 0.12 }).addTo(here);
    L.circleMarker(at, { radius: 7, interactive: false, className: 'here-dot', weight: 2, fillColor: cssVar('--info'), fillOpacity: 1 }).addTo(here);
    fit(at.toBounds(Math.max(2 * exact, 2000)));
  }, function(e) {
    btn.removeAttribute('aria-busy');
    hereError(e.code === 1 ? 'Your browser did not give your location. Allow this page to use your location, in the settings of the browser, and try again.'
                           : 'Your browser could not find your location. Try again.');
  }, { enableHighAccuracy: true, timeout: 15000, maximumAge: 60000 });
}

function hereError(text) {                  // on the map, because the panel is below it on a phone
  var p = document.createElement('div');
  p.setAttribute('role', 'alert');
  p.textContent = text;
  L.popup({ maxWidth: Math.min(300, map.getSize().x - 150) }).setLatLng(map.getCenter())      // clear of the buttons at the right
   .setContent(p).openOn(map);
}

// ── State ─────────────────────────────────────────────────────────
var waypoints  = [];      // [{lat, lng, straight?, seg?, line?}, ...]: where the athlete clicked; straight: a straight line goes to it; seg: route_segments.js;
                          // line: [[lat, lng, height], ...] from the waypoint before, a part of the route that was opened: it stays until one of its ends moves
var markers    = [];      // L.Marker[], one for each
var legs       = [];      // what the server found between each pair (services/route_planner.plan), or null while it looks
var lines      = [];      // the layers of the legs
var savedRoutes = [];
var clickTimer  = null;
var by = 'bike', surface = 'road', sport = null;
var changed     = false;  // there is something here that isn't saved
var editing     = null;   // the saved route from the planner that Save changes: {id, name}
var shown       = null;   // a saved route that follows a line, while it's on the map: {id, name, track, ...}
var trackLine   = null;
var elevChart   = null;
var elevDot     = null;
var copyName    = '';     // the name the save form offers for an edited copy
var needs       = [];     // the map squares BRouter lacks
var asked       = 0;      // the newest question to the server: an older one's answer is thrown away
var askTimer    = null;
var mapTimer    = null;
var afterMap    = null;   // what to do again when the map is here, in place of replan

function $(id) { return document.getElementById(id); }
function setText(id, text) { $(id).textContent = text; }
function show(id, on) { if ($(id)) $(id).hidden = !on; }

function postJSON(url, body) {
  return fetch(url, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) });
}

function errorOf(r) {                                 // the answer's own words when it has some
  return r.json().catch(function() { return {}; }).then(function(d) {
    var e = new Error(d.error || 'Headwind did not reply correctly (' + r.status + ')');
    e.needsMap = d.needsMap;
    throw e;
  });
}

// ── On foot or by bike, road or off road ──────────────────────────
function remember() {
  try { localStorage.setItem('planner', JSON.stringify({ by: by, surface: surface, sport: sport })); } catch (e) {}
}

function drawOptions() {
  if (!PAGE.routing) return;
  document.querySelectorAll('#drawPanel [data-by], #drawPanel [data-surface]').forEach(function(b) {
    var on = b.dataset.by ? b.dataset.by === by : b.dataset.surface === surface;
    b.classList.toggle('active', on);
    b.setAttribute('aria-pressed', on);
  });
  var list = PAGE.sports[by];
  if (!list.some(function(s) { return s[0] === sport; })) sport = PAGE.usual[by][surface];
  $('sport').innerHTML = list.map(function(s) {
    return '<option value="' + s[0] + '"' + (s[0] === sport ? ' selected' : '') + '>' + escapeHtml(s[1]) + '</option>';
  }).join('');
}

function setOptions(b, s, sp) {
  by = b; surface = s; sport = sp || PAGE.usual[by][surface];
  drawOptions();
}

function setBy(v)      { if (v !== by)      { setOptions(v, surface); remember(); touched(); replan(0); if (segmentsOpen()) loadSegments(); } }
function setSurface(v) { if (v !== surface) { setOptions(by, v);      remember(); touched(); replan(0); } }
function setSport(el)  { sport = el.value; remember(); touched(); replan(0); }

function touched() { changed = waypoints.length > 0; }

// ── Waypoints ─────────────────────────────────────────────────────
function makeIcon(type) {
  var cls = 'wp-dot' + (type === 'start' ? ' start' : type === 'end' ? ' end' : '');
  return L.divIcon({ className: 'wp-icon', html: '<div class="' + cls + '"></div>', iconSize: [14, 14], iconAnchor: [7, 7] });
}

function refreshIcons() {
  markers.forEach(function(m, i) { m.setIcon(makeIcon(i === 0 ? 'start' : (i === markers.length - 1 ? 'end' : ''))); });
}

map.on('click', function(e) {
  if (shown || justPulled()) return;                  // shown: a line, not waypoints: Edit as a copy first
  clearTimeout(clickTimer);
  clickTimer = setTimeout(function() { addWaypoint(e.latlng); }, 200);      // not on a double click, which zooms
});
map.on('dblclick', function() { clearTimeout(clickTimer); });

function newMarker(wp, i) {                              // i: its place, when the waypoints are there already
  var fixed = typeof i === 'number' && inSegment(i);      // a segment stays where it is
  var m = L.marker([wp.lat, wp.lng], { draggable: !fixed, icon: makeIcon('') }).addTo(map);
  m.on('dragstart', function() { map.closePopup(); });
  m.on('drag', function(e) {
    var i = markers.indexOf(m);
    waypoints[i] = Object.assign({}, waypoints[i], { lat: e.latlng.lat, lng: e.latlng.lng });
    forget(i);
    drawLegs();
  });
  m.on('dragend', function() { touched(); replan(0); });
  m.on('click', function() { if (!justPulled()) waypointMenu(m); });
  return m;
}

// The legs either side of a waypoint are out of date
function forget(i) {
  if (i > 0) { legs[i - 1] = null; loosen(i - 1); }
  if (i < waypoints.length - 1) { legs[i] = null; loosen(i); }
}

// A leg no longer keeps the line that it came with: it follows roads and paths. A new object, because pullLine puts the old one back
function loosen(leg) {
  var to = waypoints[leg + 1];
  if (!to || !to.line) return;
  waypoints[leg + 1] = Object.assign({}, to);
  delete waypoints[leg + 1].line;
}

function addWaypoint(latlng) {
  var wp = { lat: latlng.lat, lng: latlng.lng };
  var box = $('straight');
  if (box && box.checked && waypoints.length) wp.straight = true;
  if (waypoints.length) legs.push(null);
  waypoints.push(wp);
  markers.push(newMarker(wp));
  touched();
  refresh();
}

function insertWaypoint(leg, latlng) {                // a click on the line of a leg
  var line = waypoints[leg + 1].line;
  if (line) {                                         // the line stays, in two parts: the waypoint limits what a later change moves
    var cut = cutLine(line, latlng);
    if (!cut) return;
    putBetween(leg, L.latLng(cut.at[0], cut.at[1]));
    waypoints[leg + 1].line = cut.before;
    waypoints[leg + 2] = Object.assign({}, waypoints[leg + 2], { line: cut.after });
  } else putBetween(leg, latlng);
  touched();
  refresh();
}

// A line in two at its nearest point to a place: {at, before, after}, or null at one of its ends
function cutLine(line, latlng) {
  var k = Math.cos(latlng.lat * Math.PI / 180), best = null;
  for (var i = 1; i < line.length; i++) {
    var a = line[i - 1], b = line[i], dx = (b[1] - a[1]) * k, dy = b[0] - a[0], px = (latlng.lng - a[1]) * k, py = latlng.lat - a[0];
    var t = dx || dy ? Math.max(0, Math.min(1, (px * dx + py * dy) / (dx * dx + dy * dy))) : 0;
    var far = Math.pow(px - t * dx, 2) + Math.pow(py - t * dy, 2);
    if (!best || far < best.far) best = { far: far, i: i, t: t };
  }
  var from = line[best.i - 1], to = line[best.i];
  function part(j) { return from[j] + (to[j] - from[j]) * best.t; }
  var at = [+part(0).toFixed(6), +part(1).toFixed(6), from[2] != null && to[2] != null ? +part(2).toFixed(1) : null];
  function here(p) { return p[0] === at[0] && p[1] === at[1]; }
  if (here(line[0]) || here(line[line.length - 1])) return null;
  return { at: at, before: line.slice(0, best.i).concat([at]), after: [at].concat(line.slice(best.i)) };
}

function putBetween(leg, latlng) {
  loosen(leg);
  var wp = { lat: latlng.lat, lng: latlng.lng };
  if (waypoints[leg + 1].straight) wp.straight = true;
  waypoints.splice(leg + 1, 0, wp);
  markers.splice(leg + 1, 0, newMarker(wp));
  legs.splice(leg, 1, null, null);
  return markers[leg + 1];
}

// ── Pull the line of a leg: a new waypoint that follows the pointer until it is released ──
var PULL_PX  = 5;        // less movement than this is a click, which adds a waypoint there
var pulledAt = 0;
function justPulled() { return Date.now() - pulledAt < 300; }      // the browser can send a click after the release

function pullLine(leg, down) {
  if (down.button !== 0 || down.shiftKey || !down.isPrimary) return;       // Shift: Leaflet's zoom to a box
  var marker = null, old = legs[leg], end = waypoints[leg + 1];
  map.dragging.disable();                             // this comes before the event that would move the map

  function move(e) {
    if (e.pointerId !== down.pointerId) return;
    if (!marker) {
      if (Math.hypot(e.clientX - down.clientX, e.clientY - down.clientY) < PULL_PX) return;
      asked++;                                        // an answer on its way is for the route before this
      clearTimeout(askTimer);
      map.closePopup();
      map.getContainer().classList.add('pulling');
      marker = putBetween(leg, map.mouseEventToLatLng(e));
      refreshIcons();
    }
    var at = map.mouseEventToLatLng(e);
    waypoints[leg + 1] = Object.assign({}, waypoints[leg + 1], { lat: at.lat, lng: at.lng });
    marker.setLatLng(at);
    drawLegs();
  }
  function stop() {
    document.removeEventListener('pointermove', move);
    document.removeEventListener('pointerup', up);
    document.removeEventListener('pointercancel', cancel);
    document.removeEventListener('pointerdown', second, true);
    document.removeEventListener('keydown', key);
    map.dragging.enable();
    map.getContainer().classList.remove('pulling');
    if (marker) pulledAt = Date.now();
  }
  function up(e) {
    if (e.pointerId !== down.pointerId) return;
    stop();
    if (marker) { touched(); replan(0); }
  }
  function cancel() {                                 // back to the route as it was
    stop();
    if (!marker) return;
    waypoints.splice(leg + 1, 1);
    map.removeLayer(markers.splice(leg + 1, 1)[0]);
    legs.splice(leg, 2, old);
    waypoints[leg + 1] = end;
    refresh();
  }
  function second(e) { if (e.pointerId !== down.pointerId) cancel(); }     // a second finger: a zoom
  function key(e) { if (e.key === 'Escape') cancel(); }
  document.addEventListener('pointermove', move);
  document.addEventListener('pointerup', up);
  document.addEventListener('pointercancel', cancel);
  document.addEventListener('pointerdown', second, true);
  document.addEventListener('keydown', key);
}

function removeWaypoint(i) {
  map.closePopup();
  if (inSegment(i)) {                                 // its start and finish go together
    var end = waypoints[i].seg != null ? i : i + 1;
    dropSegment(waypoints[end].seg);
    delete waypoints[end].seg;
    takeOut(end);
    i = end - 1;
  }
  takeOut(i);
  touched();
  refresh();
}

function takeOut(i) {
  loosen(i);
  waypoints.splice(i, 1);
  map.removeLayer(markers.splice(i, 1)[0]);
  if (legs.length) legs.splice(Math.max(0, i - 1), i > 0 && i < waypoints.length ? 2 : 1);
  if (i > 0 && i < waypoints.length) legs.splice(i - 1, 0, null);
  if (waypoints[0]) delete waypoints[0].straight;
}

function waypointMenu(m) {
  var i = markers.indexOf(m), box = document.createElement('div');
  box.className = 'wp-menu';
  function add(text, cls, fn) {                       // not data-click: a popup keeps its clicks from the document
    var b = document.createElement('button');
    b.className = 'btn btn-sm ' + cls;
    b.textContent = text;
    b.addEventListener('click', fn);
    box.appendChild(b);
  }
  function lead(text, straight) {
    add(text, 'btn-secondary', function() {
      map.closePopup();
      loosen(i - 1);
      if (straight) waypoints[i].straight = true; else delete waypoints[i].straight;
      legs[i - 1] = null;
      touched();
      refresh();
    });
  }
  if (PAGE.routing && i > 0 && waypoints[i].seg == null) {
    if (waypoints[i].straight || waypoints[i].line) lead('Follow roads and paths to here', false);
    if (!waypoints[i].straight) lead('Straight line to here', true);
  }
  add(inSegment(i) ? 'Remove the segment' : 'Remove', 'btn-danger-quiet', function() { removeWaypoint(markers.indexOf(m)); });
  L.popup({ closeButton: false, offset: [0, -4] }).setLatLng(m.getLatLng()).setContent(box).openOn(map);
}

function undo() { if (waypoints.length) removeWaypoint(waypoints.length - 1); }

function backToStart() { if (waypoints.length > 1) addWaypoint(waypoints[0]); }

function clearAll() {
  if (waypoints.length && changed && !confirm('Clear this route? You cannot undo this.')) return;
  clearWaypoints();
  stopEditing();
  segmentsFromRoute();
  refresh();
}

function clearWaypoints() {
  show('copyHint', false);
  map.closePopup();
  waypoints = [];
  legs = [];
  markers.forEach(function(m) { map.removeLayer(m); });
  markers = [];
  changed = false;
  drawLegs();
}

function placeWaypoints(wps) {
  clearWaypoints();
  waypoints = wps.map(function(w) { return Object.assign({}, w); });
  legs = waypoints.slice(1).map(function() { return null; });
  markers = waypoints.map(function(w, i) { return newMarker(w, i); });
  refresh();
  if (wps.length) fit(L.latLngBounds(wps.map(function(w) { return [w.lat, w.lng]; })));
}

function refresh() {
  refreshIcons();
  drawLegs();
  replan();
}

// ── The route through them ────────────────────────────────────────
var COLOURS = { unclear: '--c-purple', permissive: '--info', push: '--c-yellow', track: '--c-teal', straight: '--accent' };      // the page's .way, too

function drawLegs() {
  lines.forEach(function(l) { map.removeLayer(l); });
  lines = [];
  function line(pts, options) {
    lines.push(L.polyline(pts, Object.assign({ weight: 5, opacity: 0.9, interactive: false }, options)).addTo(map));
  }
  function grab(pts, i) {                             // not seen, and wider than the line, so that a finger finds it
    var l = L.polyline(pts, { weight: 20, opacity: 0, className: 'leg-grab', bubblingMouseEvents: false }).addTo(map);
    l.on('click', function(e) { if (!justPulled()) insertWaypoint(i, e.latlng); });
    l.getElement().addEventListener('pointerdown', function(e) { pullLine(i, e); });
    lines.push(l);
  }
  for (var i = 0; i < waypoints.length - 1; i++) {
    var leg = legs[i];
    if (!leg) {
      var kept = waypoints[i + 1].line;
      if (kept) kept = kept.map(function(p) { return [p[0], p[1]]; });
      line(kept || [waypoints[i], waypoints[i + 1]], { color: cssVar('--accent'), weight: 3, opacity: 0.5, dashArray: '4 8' });
      if (!isSegStart(i)) grab(kept || [waypoints[i], waypoints[i + 1]], i);
      continue;
    }
    var pts = leg.points.map(function(p) { return [p[0], p[1]]; });
    line(leg.core ? pts.slice(leg.core[0], leg.core[1] + 1) : pts, leg.error ? { color: cssVar('--danger'), dashArray: '2 10' } : leg.segment ? { color: cssVar(leg.segment.checked || !PAGE.routing ? '--success' : '--c-purple') } : { color: cssVar('--accent'), dashArray: leg.straight ? '1 9' : null });
    leg.spans.forEach(function(s) { line(pts.slice(s[0], s[1] + 1), { color: cssVar(COLOURS[s[2]]), dashArray: s[2] === 'straight' ? '1 9' : null }); });
    if (!isSegStart(i)) grab(pts, i);
  }
}

// A waypoint shows on the road or path that the route takes, which can be some metres from the click
function settleMarkers() {
  markers.forEach(function(m, i) {
    var before = legs[i - 1], after = legs[i], p = null;
    if (after && !after.error && !after.straight) p = after.points[0];
    else if (before && !before.error && !before.straight) p = before.points[before.points.length - 1];
    m.setLatLng(p ? [p[0], p[1]] : waypoints[i]);
  });
}

function replan(wait) {
  var mine = ++asked;
  clearTimeout(askTimer);
  buttons();
  if (waypoints.length < 2) { drawPlan(null); return; }
  askTimer = setTimeout(function() {
    postJSON('/planner/plan', { waypoints: waypoints, by: by, surface: surface, sportType: sport })
      .then(function(r) { return r.ok ? r.json() : errorOf(r); })
      .then(function(plan) {
        if (mine !== asked) return;
        legs = plan.legs;
        drawPlan(plan);
        segmentsFromPlan(plan);
        drawLegs();
        settleMarkers();
        buttons(plan.ok);
      })
      .catch(function(e) {
        if (mine !== asked) return;
        drawPlan(null);
        if (e.needsMap) { needs = e.needsMap; afterMap = null; askForMap(); } else planError(e.message);
      });
  }, wait === undefined ? 250 : wait);
}

function planError(text) {
  setText('planError', text || '');
  show('planError', !!text);
}

function km(m) { return UNITS.toDist(m).toFixed(1) + ' ' + UNITS.dist; }

function duration(s) {
  var min = Math.round(s / 60), h = Math.floor(min / 60);
  return h ? h + ' h ' + (min % 60) + ' min' : min + ' min';
}

function drawPlan(plan) {
  planError('');
  show('needsMap', false);
  setText('statDist', plan ? km(plan.distM) : '—');
  setText('statGain', plan && plan.gainM != null ? Math.round(UNITS.toElev(plan.gainM)) + ' ' + UNITS.elev : '—');
  setText('statTime', plan && plan.secs && plan.ok ? duration(plan.secs) : '—');
  var out = [];
  function way(cls, m, text) { if (m >= 1) out.push('<div class="way ' + cls + '"><i></i><span><b>' + (m < 100 ? 'Less than ' + km(100) : km(m)) + '</b> ' + text + '</span></div>'); }
  if (plan) {
    way('segment', plan.segmentsM, 'on segments.');
    if (PAGE.routing) way('unclear', plan.uncheckedM, 'on segments where Headwind cannot find a way that you may use. Check before you go.');
  }
  if (plan && PAGE.routing) {
    way('track', plan.trackM, 'to or from a segment, as you went before. The map has no way there that you may use. Check before you go.');
    var bike = by === 'bike', s = plan.status, k = plan.kinds, f = plan.surfaces;
    way('unclear', s.unclear || 0, 'where the map does not say if you can ' + (bike ? 'cycle' : 'walk') + '. Check before you go.');
    way('push', s.push || 0, 'where you must push the bike.');
    way('permissive', s.permissive || 0, 'where the owner gives permission, which can stop.');
    way('line', plan.lineM, 'on the line of the route that you opened, which Headwind did not check.');
    way('straight', plan.straightM, 'as a straight line, which Headwind did not check.');
    var found = (k.path || 0) + (k.road || 0);
    if (found) {
      out.push('<p class="hint m-0">' + Math.round(100 * (k.path || 0) / found) + '% on paths and tracks, ' + Math.round(100 * (f.paved || 0) / found) +
               '% on a hard surface' + (k.ferry ? ', ' + km(k.ferry) + ' by ferry' : '') + '.</p>');
    }
    var bad = plan.legs.filter(function(x) { return x.error; });
    if (bad.length) planError(bad[0].error + (/segment here/.test(bad[0].error) ? '. Remove it from the route.' : / of the segment /.test(bad[0].error) ? '. Remove the segment, or click the second waypoint and select a straight line.' : '. Move one of them, or click the second one and select a straight line.'));
  }
  $('ways').innerHTML = out.join('');
  drawProfile(plan ? [].concat.apply([], plan.legs.map(function(x) { return x.points; })) : []);
}

function buttons(ok) {
  $('btnUndo').disabled = $('btnClear').disabled = waypoints.length === 0;
  $('btnBack').disabled = waypoints.length < 2;
  $('btnSave').disabled = $('btnExport').disabled = $('btnConfirm').disabled = $('btnAsNew').disabled = !ok || waypoints.length < 2;
}

// ── The map files that BRouter reads ──────────────────────────────
function mb(bytes) { return Math.round(bytes / 1e6) + ' MB'; }

function askForMap() {
  setText('needsMapText', 'Headwind needs the map of this area to find a route. It downloads ' + (needs.length === 1 ? 'one square' : needs.length + ' squares') +
          ' of 5° from brouter.de, usually less than 150 MB each. brouter.de learns which squares, and nothing about your route.');
  show('btnMap', true);
  show('needsMap', true);
}

function getMap(again) {
  postJSON('/planner/map', { squares: again ? [] : needs })
    .then(function(r) { return r.ok ? r.json() : errorOf(r); })
    .then(function() { followMap(true); })
    .catch(function(e) { planError(e.message); });
}

function updateMap() { getMap(true); }

function followMap(started) {
  if (!PAGE.routing) return;
  clearTimeout(mapTimer);
  fetch('/planner/map').then(function(r) { return r.ok ? r.json() : errorOf(r); }).then(function(d) {
    var job = d.job, going = job && (job.state === 'queued' || job.state === 'running');
    if (going) {
      var p = job.progress;
      setText('needsMapText', 'Headwind downloads the map' + (p.squares > 1 ? ', ' + p.square + ' of ' + p.squares : '') +
              (p.total ? ': ' + mb(p.done) + ' of ' + mb(p.total) : '…'));
      show('btnMap', false);
      show('needsMap', true);
      mapTimer = setTimeout(function() { followMap(true); }, 1500);
      return;
    }
    if (started) {
      show('needsMap', false);
      if (job && job.state === 'failed') { if (needs.length) askForMap(); planError(job.error); }
      else { needs = []; if (afterMap) afterMap(); else replan(0); afterMap = null; }
    }
    var text = d.squares.length ? 'Map: OpenStreetMap, downloaded ' + fmtDate(new Date(d.updated * 1000).toISOString().slice(0, 10)) + ', ' + mb(d.bytes) + '. ' : '';
    $('mapState').textContent = text;
    if (d.squares.length) {
      var b = document.createElement('button');
      b.className = 'btn btn-secondary btn-sm';
      b.dataset.click = 'updateMap()';
      b.textContent = 'Update the map';
      $('mapState').appendChild(b);
    }
  }).catch(function(e) { if (started) planError(e.message); });
}

// ── Save ──────────────────────────────────────────────────────────
function showSaveForm() {
  show('saveActions', false);
  show('saveForm', true);
  show('btnAsNew', !!editing);
  $('saveInput').value = editing ? editing.name : copyName;
  $('saveInput').focus();
}

function hideSaveForm() {
  show('saveForm', false);
  show('saveActions', true);
}

function saveKey(e) { if (e.key === 'Escape') hideSaveForm(); }

function confirmSave(e) { e.preventDefault(); saveRoute(false); }

function saveRoute(asNew) {
  var name = $('saveInput').value.trim() || 'My Route', id = editing && !asNew ? editing.id : null;
  $('btnConfirm').disabled = $('btnAsNew').disabled = true;
  postJSON('/planner/routes' + (id ? '/' + id : ''), body(name))
    .then(function(r) { return r.ok ? r.json() : errorOf(r); })
    .then(function(d) {
      hideSaveForm();
      copyName = '';
      changed = false;
      startEditing({ id: d.id, name: d.name });
      loadSavedRoutes();
    })
    .catch(function(e) { planError(e.message); })
    .finally(function() { $('btnConfirm').disabled = $('btnAsNew').disabled = false; });
}

function body(name) {
  var b = { name: name, waypoints: waypoints };
  if (PAGE.routing) { b.by = by; b.surface = surface; b.sportType = sport; }
  return b;
}

function startEditing(route) {
  editing = route;
  $('editName').innerHTML = '<a href="/routes/' + route.id + '">' + escapeHtml(route.name) + '</a>';
  show('editName', true);
}

function stopEditing() {
  editing = null;
  copyName = '';
  show('editName', false);
  hideSaveForm();
}

// ── Export GPX ────────────────────────────────────────────────────
function exportGPX() {
  var name = (editing && editing.name) || copyName || 'My Route', btn = $('btnExport');
  btn.disabled = true;
  btn.textContent = 'Making…';
  postJSON('/planner/export', body(name))
    .then(function(r) { return r.ok ? r.blob() : errorOf(r); })
    .then(function(blob) {
      var url = URL.createObjectURL(blob);
      var a   = document.createElement('a');
      a.href  = url;
      a.download = name.replace(/ /g, '_') + '.gpx';
      document.body.appendChild(a);
      a.click();
      document.body.removeChild(a);
      setTimeout(function() { URL.revokeObjectURL(url); }, 2000);
    })
    .catch(function(e) { planError(e.message); })
    .finally(function() { btn.textContent = 'Export GPX'; btn.disabled = false; });
}

// ── Saved routes ──────────────────────────────────────────────────
function escapeHtml(s) {
  return String(s == null ? '' : s).replace(/[&<>"']/g, function (c) {
    return {'&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;'}[c];
  });
}

function loadSavedRoutes() {
  fetch('/planner/routes')
    .then(function(r) { return r.json(); })
    .then(function(routes) {
      savedRoutes = routes;
      renderSavedRoutes();
    });
}

function renderSavedRoutes() {
  var el = document.getElementById('routeList');
  if (!savedRoutes.length) {
    el.innerHTML = '<div class="empty-hint">No saved routes yet.</div>';
    return;
  }
  el.innerHTML = savedRoutes.map(function(r) {
    var meta = [UNITS.toDist(r.distM).toFixed(1) + ' ' + UNITS.dist];
    if (r.gainM != null) meta.push(Math.round(UNITS.toElev(r.gainM)) + ' ' + UNITS.elev + ' climb');
    meta.push(r.hasTrack ? SOURCES[r.source] || escapeHtml(r.source) : r.count + ' wpts');
    return '<div class="route-row" data-id="' + r.id + '">' +
      '<div class="route-info" data-click="loadSaved(' + r.id + ')" title="Load onto map">' +
        '<div class="route-name">' + escapeHtml(r.name) + '</div>' +
        '<div class="route-meta">' + meta.join(' &middot; ') + '</div>' +
      '</div>' +
      '<div class="route-actions">' +
        '<a href="/planner/routes/' + r.id + '/export.gpx" class="icon-btn" title="Download GPX">&#x2193;</a>' +
        '<button class="icon-btn danger" data-click="deleteRoute(' + r.id + ')" title="Delete">&#x2715;</button>' +
      '</div>' +
    '</div>';
  }).join('');
}

var SOURCES = { gpx: 'from a GPX file', activity: 'from an activity', strava: 'from Strava', garmin: 'from Garmin Connect', planner: 'drawn here' };

function loadSaved(id) {
  return fetch('/planner/routes/' + id)
    .then(function(r) { if (!r.ok) throw new Error(r.status); return r.json(); })
    .then(function(route) {
      if (changed && !confirm('Replace the route on the map with "' + route.name + '"? It is not saved.')) return;
      closeTrack();
      stopEditing();
      if (route.track && !route.waypoints.length) { showTrack(route); return; }
      if (route.plan && PAGE.routing) setOptions(route.plan.by, route.plan.surface, route.sportType);
      placeWaypoints(route.plan ? route.waypoints : keptLines(route.waypoints));
      segmentsFromRoute();
      if (route.source === 'planner') startEditing({ id: route.id, name: route.name }); else copyName = route.name;
    });
}

// A route saved without BRouter: its straight lines stay until you move one of their ends, which then follows roads and paths
function keptLines(wps) {
  return wps.map(function(w, i) {
    if (!i || w.line || w.seg != null) return w;
    if (!PAGE.routing) return Object.assign({}, w, { straight: true });
    var to = Object.assign({}, w, { line: [wps[i - 1], w].map(function(p) { return [p.lat, p.lng, null]; }) });
    delete to.straight;
    return to;
  });
}

// ── A route that follows a line ───────────────────────────────────
// Drawn as one line with its elevation profile; hovering the profile marks the place on the map.
function showTrack(route) {
  clearWaypoints();
  segmentsFromRoute();
  map.removeLayer(segLines);
  replan();
  shown = route;
  var pts = route.track.map(function(p) { return [p[0], p[1]]; });
  trackLine = L.polyline(pts, { color: cssVar('--accent'), weight: 4, opacity: 0.9 }).addTo(map);
  fit(trackLine.getBounds());

  show('drawPanel', false);
  show('trackPanel', true);
  document.getElementById('trackName').textContent = route.name;
  var src = document.getElementById('trackSource');
  src.innerHTML = (route.sportType ? escapeHtml(route.sportType.replace(/([a-z])([A-Z])/g, '$1 $2')) + ', ' : '') +
    (route.source === 'activity' && route.sourceId
      ? '<a href="/activities/' + encodeURIComponent(route.sourceId) + '" style="color:var(--accent)">' + SOURCES.activity + '</a>'
      : escapeHtml(SOURCES[route.source] || route.source)) + ' &middot; ' + route.track.length + ' points';
  document.getElementById('trackDist').textContent = UNITS.toDist(route.distM).toFixed(1) + ' ' + UNITS.dist;
  document.getElementById('trackGain').textContent = route.gainM != null ? Math.round(UNITS.toElev(route.gainM)) + ' ' + UNITS.elev : '—';
  document.getElementById('trackExport').href = '/planner/routes/' + route.id + '/export.gpx';
  drawProfile(route.track);
  RouteHeights.show($('trackHeights'), route, function() { loadSavedRoutes(); loadSaved(route.id); });
}

function closeTrack() {
  RouteHeights.stop();
  if (trackLine) { map.removeLayer(trackLine); trackLine = null; }
  if (elevDot)   { map.removeLayer(elevDot); elevDot = null; }
  if (elevChart) { elevChart.destroy(); elevChart = null; }
  document.getElementById('elevBox').style.display    = 'none';
  show('trackPanel', false);
  show('drawPanel', true);
  if (segmentsOpen()) segLines.addTo(map);
  shown = null;
}

var OFF_ROAD = ['Hike', 'TrailRun', 'GravelRide', 'MountainBikeRide', 'EMountainBikeRide'];

function optionsFor(sport) {                          // a changed part of a walk goes on footpaths, whatever was planned last
  ['foot', 'bike'].forEach(function(b) {
    if (PAGE.routing && PAGE.sports[b].some(function(s) { return s[0] === sport; })) setOptions(b, OFF_ROAD.indexOf(sport) >= 0 ? 'offroad' : 'road', sport);
  });
}

// Waypoints on the line, each with its part of it (services/planned_routes.line_waypoints), to drag and save as a new route
function editTrack() {
  if (!shown) return;
  var name = shown.name;
  fetch('/planner/routes/' + shown.id + '/waypoints')
    .then(function(r) { return r.json(); })
    .then(function(d) {
      closeTrack();
      stopEditing();
      copyName = (name + ' (edited)').slice(0, 100);
      optionsFor(d.sportType);
      placeWaypoints(d.waypoints);
      show('copyHint', true);
      changed = true;
    });
}

function metresBetween(a, b) {
  var rad = Math.PI / 180, dLat = (b[0] - a[0]) * rad, dLng = (b[1] - a[1]) * rad;
  var h = Math.pow(Math.sin(dLat / 2), 2) + Math.cos(a[0] * rad) * Math.cos(b[0] * rad) * Math.pow(Math.sin(dLng / 2), 2);
  return 2 * 6371008.8 * Math.asin(Math.sqrt(Math.min(1, h)));
}

function drawProfile(track) {
  var box = document.getElementById('elevBox');
  if (elevChart) { elevChart.destroy(); elevChart = null; }
  if (elevDot)   { map.removeLayer(elevDot); elevDot = null; }
  if (!window.Chart || !track.some(function(p) { return p[2] != null; })) { box.style.display = 'none'; return; }
  var along = [0];
  for (var i = 1; i < track.length; i++) {
    along.push(along[i - 1] + metresBetween(track[i - 1], track[i]));
  }
  var step = Math.max(1, Math.floor(track.length / 600));
  var idx = [];
  for (var j = 0; j < track.length; j += step) idx.push(j);
  if (idx[idx.length - 1] !== track.length - 1) idx.push(track.length - 1);
  box.style.display = 'block';
  elevChart = new Chart(document.getElementById('elevChart'), {
    type: 'line',
    data: {
      datasets: [{ data: idx.map(function(k) { return { x: UNITS.toDist(along[k]), y: track[k][2] != null ? UNITS.toElev(track[k][2]) : null }; }),
                   borderColor: cssVar('--accent'), backgroundColor: cssVar('--accent', 0.18), fill: true,
                   borderWidth: 1.5, pointRadius: 0, tension: 0.2, spanGaps: true }],
    },
    options: {
      animation: false, maintainAspectRatio: false, interaction: { mode: 'index', intersect: false },
      onHover: function(e, items) {
        if (!items.length) return;
        var p = track[idx[items[0].index]];
        if (!elevDot) elevDot = L.circleMarker([p[0], p[1]], { radius: 7, color: cssVar('--card-bg'), weight: 2,       // as the activity page's
                                                               fillColor: cssVar('--c-yellow'), fillOpacity: 1, interactive: false }).addTo(map);
        else elevDot.setLatLng([p[0], p[1]]);
      },
      plugins: { legend: { display: false }, tooltip: { displayColors: false, callbacks: {
        title: function(c) { return c[0].parsed.x.toFixed(1) + ' ' + UNITS.dist; },
        label: function(c) { return Math.round(c.parsed.y) + ' ' + UNITS.elev; } } } },
      scales: { x: { type: 'linear', max: UNITS.toDist(along[along.length - 1]), ticks: { maxTicksLimit: 8, font: { size: 10 } }, grid: { display: false } },
                y: { ticks: { maxTicksLimit: 4, font: { size: 10 } } } },
    },
  });
}
document.getElementById('elevChart').addEventListener('mouseleave', function() {
  if (elevDot) { map.removeLayer(elevDot); elevDot = null; }
});

// ── Import GPX ────────────────────────────────────────────────────
function importGPX(input) {
  if (!input.files.length) return;
  var fd = new FormData();
  Array.prototype.forEach.call(input.files, function(f) { fd.append('files', f); });
  var out = document.getElementById('importResult');
  out.textContent = 'Reading ' + input.files.length + ' file' + (input.files.length === 1 ? '' : 's') + '…';
  fetch('/planner/routes/import', { method: 'POST', body: fd })
    .then(function(r) { if (!r.ok) throw new Error(r.status); return r.json(); })
    .then(function(res) {
      var saved = res.filter(function(x) { return x.status === 'saved'; });
      var lines = [];
      if (saved.length) lines.push(saved.length + ' route' + (saved.length === 1 ? '' : 's') + ' saved');
      res.forEach(function(x) {
        if (x.status === 'exists') lines.push(escapeHtml(x.file) + ': already saved');
        if (x.status === 'empty') lines.push('<span class="bad">' + escapeHtml(x.file) + ': no points in it</span>');
        if (x.status === 'unreadable') lines.push('<span class="bad">' + escapeHtml(x.file) + ': not a GPX file that Headwind can read</span>');
      });
      out.innerHTML = lines.join('<br>');
      loadSavedRoutes();
      var first = saved[0] || res.find(function(x) { return x.id; });
      if (first && !waypoints.length) loadSaved(first.id);
    })
    .catch(function() { out.innerHTML = '<span class="bad">The import failed.</span>'; })
    .finally(function() { input.value = ''; });
}

function deleteRoute(id) {
  var route = savedRoutes.find(function(r) { return r.id === id; });
  var name  = route ? route.name : 'this route';
  if (!confirm('Delete "' + name + '"? You cannot undo this.')) return;
  fetch('/planner/routes/' + id, { method: 'DELETE' })
    .then(function() {
      if (shown && shown.id === id) closeTrack();
      if (editing && editing.id === id) { stopEditing(); touched(); }
      loadSavedRoutes();
    });
}

window.addEventListener('beforeunload', function(e) { if (changed) e.preventDefault(); });

function chooseGpxFiles() { document.getElementById('gpxFiles').click(); }
