// A trail challenge's map (templates/challenge_trail.html): the trail in grey, each rider's done stretches in their colour (all of them,
// widest underneath so each shows, or one picked in "Show"), its start and finish. A click on a done stretch lists the activities that
// followed it there, as the heatmap's click does, and draws what each of them covered; the pointer over one in the list draws its whole track.
// Under it, the trail's elevation profile with the same stretches (trailProfileDraw).
var trailMapState = null;

function trailBetween(cum, s) {
  // [j, f]: s metres along the trail is the share f of the way from its point j to the next
  var lo = 0, hi = cum.length - 2;
  while (lo < hi) { var mid = (lo + hi) >> 1; if (cum[mid + 1] < s) lo = mid + 1; else hi = mid; }
  var seg = cum[lo + 1] - cum[lo];
  return [lo, seg ? Math.max(0, Math.min(1, (s - cum[lo]) / seg)) : 0];
}

function trailAt(line, cum, s) {
  // [lat, lng] at s metres along the trail
  var at = trailBetween(cum, s), a = line[at[0]], b = line[at[0] + 1], f = at[1];
  return [a[0] + (b[0] - a[0]) * f, a[1] + (b[1] - a[1]) * f];
}

function trailSlice(line, cum, a, b) {
  // The points of the line from a to b metres along it, the ends interpolated
  var out = [trailAt(line, cum, a)];
  for (var i = 0; i < line.length; i++) if (cum[i] > a && cum[i] < b) out.push(line[i]);
  out.push(trailAt(line, cum, b));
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
  trailProfileDraw(riders);
}

// ── The elevation profile ───────────────────────────────────────
// Height against distance, in grey, as the trail is on the map. Under it each shown rider has a bar the length of the trail with their done
// stretches in their colour, so stretches several have done stay apart (the map's widths would hide each other here); with one rider
// shown theirs are shaded under the line too. A stretch with no known height is a gap in the line, and still on the bars. The pointer
// anywhere on it, the bars too, gives the distance, the height and who has done it there, and marks the place on the map.
var TRAIL_STEPS = 400, TRAIL_BAR = 7, TRAIL_BAR_GAP = 3;
var trailProfile = null;                 // {chart, points: [{m, ele}], riders, at: the index of the point the pointer is at, or null, dot}

function trailHeight(d, s) {
  // The height s metres along, or null when either point it's between has none
  var at = trailBetween(d.cum, s), a = d.ele[at[0]], b = d.ele[at[0] + 1];
  if (at[1] === 0) return a;
  if (at[1] === 1) return b;
  return a == null || b == null ? null : a + (b - a) * at[1];
}

function trailProfilePoints(d, ends) {
  // The points to draw, in order: one every step along the trail, and in each step the trail's own points, only the lowest and highest where
  // there are many (a long trail has thousands, and every few hundredth would miss its tops). And one at each of `ends`, metres along
  var total = d.cum[d.cum.length - 1], step = total / TRAIL_STEPS, out = [], i = 0;
  for (var k = 0; k < TRAIL_STEPS; k++) {
    out.push({ m: k * step, ele: trailHeight(d, k * step) });
    var own = [];
    for (; i < d.cum.length && d.cum[i] < (k + 1) * step; i++) own.push(i);
    if (own.length > 2) {
      var low = null, high = null;
      own.forEach(function (j) {
        if (d.ele[j] == null) return;
        if (low === null || d.ele[j] < d.ele[low]) low = j;
        if (high === null || d.ele[j] > d.ele[high]) high = j;
      });
      own = low === null ? [own[0]] : low === high ? [low] : [Math.min(low, high), Math.max(low, high)];
    }
    own.forEach(function (j) { out.push({ m: d.cum[j], ele: d.ele[j] }); });
  }
  out.push({ m: total, ele: trailHeight(d, total) });
  ends.forEach(function (s) { out.push({ m: s, ele: trailHeight(d, s) }); });
  return out.sort(function (a, b) { return a.m - b.m; });
}

function trailDone(runs, s) { return runs.some(function (run) { return s >= run[0] && s <= run[1]; }); }

// The bars, between the plot and the distances under it, and the line at the pointer
var trailBars = { id: 'trailBars', afterDatasetsDraw: function (chart) {
  var ctx = chart.ctx, area = chart.chartArea, x = chart.scales.x, p = trailProfile;
  function px(m) { return x.getPixelForValue(UNITS.toDist(m)); }
  ctx.save();
  p.riders.forEach(function (r, k) {
    var top = area.bottom + 5 + k * (TRAIL_BAR + TRAIL_BAR_GAP);
    ctx.fillStyle = cssVar('--c-grey', 0.25);
    ctx.fillRect(area.left, top, area.right - area.left, TRAIL_BAR);
    ctx.fillStyle = cssVar(r.colour);
    r.runs.forEach(function (run) {
      var a = px(run[0]);
      ctx.fillRect(a, top, Math.max(1, px(run[1]) - a), TRAIL_BAR);       // 100 m of a long trail is less than a pixel
    });
  });
  if (p.at !== null) {
    ctx.fillStyle = cssVar('--text-muted');
    ctx.fillRect(Math.round(px(p.points[p.at].m)), area.top, 1, area.bottom + 5 + p.riders.length * (TRAIL_BAR + TRAIL_BAR_GAP) - area.top);
  }
  ctx.restore();
} };

function trailProfileDraw(riders) {
  var canvas = document.getElementById('trailProfileChart'), d = trailMapState.data;
  if (!canvas || !window.Chart || !d.ele) return;
  if (trailProfile) { trailPoint(null); trailProfile.chart.destroy(); }
  var one = riders.length === 1 ? riders[0] : null, ends = [];
  (one ? one.runs : []).forEach(function (run, k) {
    if (k) ends.push((one.runs[k - 1][1] + run[0]) / 2);                 // a point in the gap, so the shading stops across it
    ends.push(run[0], run[1]);
  });
  var points = trailProfilePoints(d, ends), bars = riders.length * (TRAIL_BAR + TRAIL_BAR_GAP);
  function data(keep) {
    return points.map(function (p) { return { x: UNITS.toDist(p.m), y: p.ele == null || !keep(p) ? null : UNITS.toElev(p.ele) }; });
  }
  var style = { fill: 'start', borderWidth: 1.5, pointRadius: 0, pointHoverRadius: 0, tension: 0 };
  var sets = [Object.assign({ data: data(function () { return true; }), borderColor: cssVar('--c-grey'), backgroundColor: cssVar('--c-grey', 0.15) }, style)];
  if (one) sets.unshift(Object.assign({ data: data(function (p) { return trailDone(one.runs, p.m); }),       // first: on top
                                        borderColor: cssVar(one.colour), backgroundColor: cssVar(one.colour, 0.4) }, style));
  canvas.parentNode.style.height = 170 + bars + 'px';
  trailProfile = { chart: null, points: points, riders: riders, at: null, dot: null };
  Chart.Tooltip.positioners.trail = function (items, pos) { return items.length ? { x: pos.x, y: pos.y } : false; };   // a gap too: no point there
  trailProfile.chart = new Chart(canvas, {
    type: 'line',
    data: { datasets: sets },
    plugins: [trailBars],
    options: {
      animation: false, maintainAspectRatio: false, events: [],          // the pointer is trailPoint's: Chart.js's stops at the plot's edge
      plugins: { legend: { display: false }, tooltip: { displayColors: false, position: 'trail', callbacks: {
        title: function () { return UNITS.toDist(points[trailProfile.at].m).toFixed(1) + ' ' + UNITS.dist; },
        label: function () {
          var p = points[trailProfile.at];
          return p.ele == null ? 'Height not known' : Math.round(UNITS.toElev(p.ele)) + ' ' + UNITS.elev;
        },
        afterBody: function () {
          var by = riders.filter(function (r) { return trailDone(r.runs, points[trailProfile.at].m); });
          if (!by.length) return 'Not done yet';
          return one ? 'Done' : ['Done by'].concat(by.map(function (r) { return r.name + (r.me ? ' (you)' : ''); }));
        } } } },
      scales: {
        x: { type: 'linear', afterFit: function (s) { s.height -= bars; },      // Chart.js leaves the ticks' padding under them too
             min: 0, max: UNITS.toDist(d.cum[d.cum.length - 1]), grid: { display: false },
             ticks: { maxTicksLimit: 8, maxRotation: 0, includeBounds: false, font: { size: 10 }, padding: bars + 5,
                      callback: function (v) { return +v.toFixed(2); } } },
        y: { ticks: { maxTicksLimit: 5, font: { size: 10 }, callback: function (v) { return +v.toFixed(1) + ' ' + UNITS.elev; } } },
      },
    },
  });
}

function trailPoint(px) {
  // The pointer px across the profile, or null when it has left
  var p = trailProfile, map = trailMapState.map;
  if (!p) return;
  if (px === null) {
    if (p.at === null) return;
    p.at = null;
    if (p.dot) { map.removeLayer(p.dot); p.dot = null; }
    p.chart.tooltip.setActiveElements([], { x: 0, y: 0 });
    p.chart.update('none');
    return;
  }
  var x = p.chart.scales.x, m = Math.max(0, Math.min(x.max, x.getValueForPixel(px))) * UNITS.distM, lo = 0, hi = p.points.length - 1;
  while (lo < hi) { var mid = (lo + hi) >> 1; if (p.points[mid].m < m) lo = mid + 1; else hi = mid; }
  if (lo && m - p.points[lo - 1].m < p.points[lo].m - m) lo--;
  p.at = lo;
  var place = trailAt(trailMapState.data.line, trailMapState.data.cum, p.points[lo].m);
  if (p.dot) p.dot.setLatLng(place);
  else p.dot = L.circleMarker(place, { radius: 7, color: cssVar('--card-bg'), weight: 2, fillColor: cssVar('--c-yellow'), fillOpacity: 1,
                                       interactive: false }).addTo(map);
  var area = p.chart.chartArea;
  p.chart.tooltip.setActiveElements([{ datasetIndex: 0, index: lo }],
                                    { x: x.getPixelForValue(UNITS.toDist(p.points[lo].m)), y: (area.top + area.bottom) / 2 });   // clear of the bars
  p.chart.update('none');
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

  var canvas = document.getElementById('trailProfileChart'), profileAt = null;
  if (canvas) {
    var point = function (e) {                                           // once a frame at most
      if (profileAt === null) requestAnimationFrame(function () { var at = profileAt; profileAt = null; if (at !== null) trailPoint(at); });
      profileAt = e.offsetX;
    };
    canvas.addEventListener('pointermove', point);
    canvas.addEventListener('pointerdown', point);
    canvas.addEventListener('pointerleave', function (e) {               // a tap's stays, to be read, until the next one
      if (e.pointerType === 'mouse') { profileAt = null; trailPoint(null); }
    });
  }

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
