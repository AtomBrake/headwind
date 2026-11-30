// A trail challenge's map (templates/challenge_trail.html): the trail in grey, each rider's done stretches in their colour (all of them,
// widest underneath so each shows, or one picked in "Show"), its start and finish. A click on a done stretch lists the activities that
// followed it there, as the heatmap's click does, and draws what each of them covered; the pointer over one in the list draws its whole track.
var trailMapState = null;

function trailSlice(line, cum, a, b) {
  // The points of the line from a to b metres along it, the ends interpolated
  function at(s) {
    var j = 0;
    while (j < cum.length - 2 && cum[j + 1] < s) j++;
    var seg = cum[j + 1] - cum[j], f = seg ? Math.max(0, Math.min(1, (s - cum[j]) / seg)) : 0;
    return [line[j][0] + (line[j + 1][0] - line[j][0]) * f, line[j][1] + (line[j + 1][1] - line[j][1]) * f];
  }
  var out = [at(a)];
  for (var i = 0; i < line.length; i++) if (cum[i] > a && cum[i] < b) out.push(line[i]);
  out.push(at(b));
  return out;
}

function trailDraw() {
  if (!trailMapState) return;
  var d = trailMapState.data, sel = document.getElementById('trailWho');
  var who = sel ? sel.value : '';
  trailMapState.map.closePopup();     // its list was of the riders shown before
  trailMapState.layer.clearLayers();
  var riders = d.riders.filter(function (r) { return !who || String(r.id) === who; });
  var n = riders.length;
  riders.slice().reverse().forEach(function (r, k) {           // the first in the table on top, the narrowest
    var weight = n > 1 ? 4 + 3 * (n - 1 - k) : 5;
    r.runs.forEach(function (run) {
      L.polyline(trailSlice(d.line, d.cum, run[0], run[1]), { color: cssVar(r.colour), weight: weight, opacity: 0.95, interactive: false })
        .addTo(trailMapState.layer);
    });
  });
}

// ── A click on a done stretch ───────────────────────────────────
// The lines aren't clickable themselves (one under another would take the click): the click is placed on the trail instead, as metres
// along it, at every pass within a few pixels (out and back passes the same place twice), and each shown rider's activities that covered
// a stretch there are listed, oldest first.
var trailPicked = [];                    // [{key, halo: [lines], line: [lines]}] while the popup is open

function trailPlaces(latlng, tol) {
  // Metres along the trail at each pass within tol pixels of a place on the map
  var map = trailMapState.map, d = trailMapState.data, z = map.getZoom(), c = map.project(latlng, z);
  if (trailMapState.zoom !== z) { trailMapState.px = d.line.map(function (p) { return map.project(p, z); }); trailMapState.zoom = z; }
  var px = trailMapState.px, out = [];
  for (var j = 1; j < px.length; j++) {
    if (L.LineUtil.pointToSegmentDistance(c, px[j - 1], px[j]) > tol) continue;
    var q = L.LineUtil.closestPointOnSegment(c, px[j - 1], px[j]), len = px[j - 1].distanceTo(px[j]);
    var f = len ? px[j - 1].distanceTo(q) / len : 0;
    out.push(d.cum[j - 1] + (d.cum[j] - d.cum[j - 1]) * f);
  }
  return out;
}

function trailShown() {
  var sel = document.getElementById('trailWho'), who = sel ? sel.value : '';
  return trailMapState.data.riders.filter(function (r) { return !who || String(r.id) === who; });
}

function trailHits(latlng, tol, first) {
  // [{rider, act}] for the activities covering the trail here; with first, just whether there's one (for the pointer)
  var at = trailPlaces(latlng, tol), hits = [];
  if (!at.length) return hits;
  var riders = trailShown();
  for (var i = 0; i < riders.length; i++) {
    var covers = riders[i].covers || [];
    for (var k = 0; k < covers.length; k++) {
      var on = covers[k].runs.some(function (run) { return at.some(function (s) { return s >= run[0] && s <= run[1]; }); });
      if (on) { hits.push({ rider: riders[i], act: covers[k] }); if (first) return hits; }
    }
  }
  return hits.sort(function (a, b) { return (a.act.date || '').localeCompare(b.act.date || '') || a.act.id - b.act.id; });
}

function trailPickList(hits) {
  var box = document.createElement('div'), several = trailShown().length > 1;
  box.className = 'pick-list';
  if (hits.length > 1) {
    var head = document.createElement('div');
    head.className = 'pick-head';
    head.textContent = hits.length + ' activities here';
    box.appendChild(head);
  }
  hits.forEach(function (h, n) {
    var a = document.createElement('a'), name = document.createElement('span'), sub = document.createElement('span');
    a.className = 'pick-item';
    a.href = '/activities/' + encodeURIComponent(h.act.id);
    name.className = 'pick-name';
    if (several) {                        // whose it is, in their colour on the map
      var dot = document.createElement('i');
      dot.style.background = 'var(' + h.rider.colour + ')';
      name.appendChild(dot);
    }
    name.appendChild(document.createTextNode(h.act.name || 'Activity'));
    var bits = [];
    if (several) bits.push(h.rider.name);
    if (h.act.date) bits.push(fmtDate(h.act.date));
    if (h.act.sport) bits.push(h.act.sport);
    if (h.act.distance != null) bits.push(UNITS.toDist(h.act.distance).toFixed(1) + ' ' + UNITS.dist);
    sub.className = 'pick-sub';
    sub.textContent = bits.join(' · ');
    a.append(name, sub);
    a.addEventListener('mouseenter', function () { trailEmphasise(n); trailWhole(h, n); });
    a.addEventListener('mouseleave', function () { trailEmphasise(null); trailWhole(null); });
    box.appendChild(a);
  });
  return box;
}

// Draw the trail each picked activity covered on top, solid and edged in the text colour, so it stands out from the others
function trailHighlight(hits) {
  var d = trailMapState.data, group = trailMapState.picks;
  group.clearLayers();
  trailPicked = hits.map(function (h, n) {
    var p = { key: n, halo: [], line: [] };
    h.act.runs.forEach(function (run) {
      var pts = trailSlice(d.line, d.cum, run[0], run[1]);
      p.halo.push(L.polyline(pts, { color: cssVar('--text'), weight: 8, opacity: 0.7, interactive: false }).addTo(group));
      p.line.push(L.polyline(pts, { color: cssVar(h.rider.colour), weight: 4, opacity: 1, interactive: false }).addTo(group));
    });
    return p;
  });
}

// Hovering one in the list brings its stretches forward and fades the rest; null puts them all back
function trailEmphasise(n) {
  trailPicked.forEach(function (p) {
    var on = n === null || p.key === n;
    p.halo.forEach(function (l) { l.setStyle({ opacity: on ? 0.7 : 0 }); if (p.key === n) l.bringToFront(); });
    p.line.forEach(function (l) { l.setStyle({ opacity: on ? 1 : 0.3 }); if (p.key === n) l.bringToFront(); });
  });
}

// The whole track of the one the pointer is over, to compare with the trail: the page has only the stretches each covered, so it's fetched
// the first time (a thinned line, as the heatmap draws it) and kept. Light edged dark (dark edged light on a dark page), under its own
// stretches, over everything else.
var trailTracks = {};                    // activity id → [[lat, lng], ...], or a promise of it while it's fetched
var trailWholeId = null;                 // whose track is drawn, or about to be

function trailWhole(h, n) {
  var group = trailMapState.whole;
  group.clearLayers();
  trailWholeId = h ? h.act.id : null;
  if (!h) return;
  var id = h.act.id, got = trailTracks[id];
  function draw(pts) {
    if (trailWholeId !== id || !pts || pts.length < 2) return;      // the pointer has moved on since
    L.polyline(pts, { color: cssVar('--text'), weight: 6, opacity: 0.8, interactive: false }).addTo(group);       // a plain line, not a rider's
    L.polyline(pts, { color: cssVar('--card-bg'), weight: 2.5, opacity: 1, interactive: false }).addTo(group);    // colour: it's no stretch
    trailEmphasise(n);                   // its stretches back on top
  }
  if (Array.isArray(got)) { draw(got); return; }
  if (!got) {
    got = trailTracks[id] = fetch('/challenges/' + trailMapState.data.id + '/trail-track?activity=' + encodeURIComponent(id))
      .then(function (r) { return r.ok ? r.json() : null; })
      .then(function (j) { return (trailTracks[id] = (j && j.line) || []); })
      .catch(function () { delete trailTracks[id]; return null; });      // offline for a moment: tried again next time
  }
  got.then(draw);
}

function trailTolerance(e) {
  var pointer = e.originalEvent && e.originalEvent.pointerType;
  return (pointer ? pointer !== 'mouse' : matchMedia('(pointer: coarse)').matches) ? 14 : 6;     // a finger is less exact than a mouse
}

(function () {
  var el = document.getElementById('trailMap');
  var data = JSON.parse(document.getElementById('trailData').textContent);
  if (!el || !data || !data.line || data.line.length < 2) { if (el) el.style.display = 'none'; return; }
  var map = L.map('trailMap');
  HWMap.attach(map, { page: 'trail', base: 'satlabel' });
  L.polyline(data.line, { color: cssVar('--c-grey'), weight: 3, opacity: 0.8, interactive: false }).addTo(map);
  var first = data.line[0], last = data.line[data.line.length - 1];
  L.circleMarker(first, { color: cssVar('--success'), fillColor: cssVar('--success'), fillOpacity: 1, radius: 6 }).addTo(map).bindTooltip('Start');
  L.marker(last, { icon: L.divIcon({ html: '<div style="font-size:18px;line-height:1;">🏁</div>', className: '', iconAnchor: [9, 18] }) }).addTo(map);
  trailMapState = { map: map, data: data, layer: L.layerGroup().addTo(map), whole: L.layerGroup().addTo(map),
                   picks: L.layerGroup().addTo(map), px: null, zoom: null };
  map.fitBounds(L.latLngBounds(data.line), { padding: [20, 20] });
  trailDraw();

  map.on('click', function (e) {
    var hits = trailHits(e.latlng, trailTolerance(e));
    if (!hits.length) return;
    L.popup({ className: 'map-pick', maxWidth: 320, minWidth: 220, maxHeight: 300 }).setLatLng(e.latlng).setContent(trailPickList(hits)).openOn(map);
    trailHighlight(hits);              // after openOn, which closes the last popup and with it the last highlight
  });
  map.on('popupclose', function () { trailMapState.picks.clearLayers(); trailPicked = []; trailWhole(null); });

  // A hand over a done stretch, which can be clicked; checked once a frame at most, not while dragging or over the popup
  var hoverAt = null, dragging = false;
  function setHover(on) { map.getContainer().classList.toggle('map-hover', on); }
  map.on('mousemove', function (e) {
    if (e.originalEvent.target.closest('.leaflet-popup, .leaflet-control')) { hoverAt = null; setHover(false); return; }
    if (hoverAt === null) requestAnimationFrame(function () {
      var at = hoverAt; hoverAt = null;
      setHover(!!(at && !dragging && trailHits(at, 6, true).length));
    });
    hoverAt = e.latlng;
  });
  map.on('mouseout', function () { hoverAt = null; setHover(false); });
  map.on('dragstart zoomstart', function () { dragging = true; setHover(false); });
  map.on('dragend zoomend', function () { dragging = false; });
})();
