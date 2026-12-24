// The Segments page (templates/segments.html, routes/segments.py): the family's segments drawn together on one map (/segments/lines), yours in
// the accent colour and the ones only a friend sends in blue, a click on a line opening its segment. The table under it is filtered by part of
// a name, whose each segment is (Mine, and each friend's) and, unless unticked, the map's view: zoom and drag the map and the table lists the
// segments in sight. The map shows the segments the other filters leave. The filters and where the map is stay in the address, so Back from a
// segment comes back to the same place. And Rescan all activities.
var PAGE_EL = document.getElementById('segmentsData');
var PAGE = PAGE_EL ? JSON.parse(PAGE_EL.textContent) : null;

var map = null, lines = {}, layers = {}, dots = {}, dotGroup = null, drawn = [], lit = null, litLayer = null, pixels = {}, pixelZoom = null;
var ready = false;                                      // the lines have come: until then the map's view filters nothing
var PICK_PX = 8;                                        // how near a click must be to a line to pick it
var DOTS_BELOW = 13;                                    // zoomed out further than this, each segment has a dot at its start, as its line is a speck

function esc(s) {
  return String(s == null ? '' : s).replace(/[&<>"']/g, function (c) {
    return { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c];
  });
}

function plural(n, word) { return n + ' ' + word + (n === 1 ? '' : 's'); }

function row(id) { return document.querySelector('tr[data-seg="' + id + '"]'); }
function nameOf(id) { var tr = row(id); return tr ? tr.querySelector('td a').textContent : ''; }
function isMine(id) { var tr = row(id); return !tr || (' ' + tr.getAttribute('data-whose') + ' ').indexOf(' me ') >= 0; }

// ── The map ──
function initMap() {
  if (!document.getElementById('segmentsMap')) return;
  var at = (new URLSearchParams(location.search).get('at') || '').split(',').map(Number);
  var placed = at.length === 3 && at.every(function (x) { return isFinite(x); });
  map = L.map('segmentsMap', { preferCanvas: true }).setView(placed ? [at[0], at[1]] : [PAGE.lat, PAGE.lng], placed ? at[2] : 9);
  HWMap.attach(map, { page: 'segments', base: 'scheme' });
  dotGroup = L.layerGroup();
  map.on('click', pickAt);
  map.on('mousemove', hoverAt);
  map.on('mouseout', function () { light(null); });
  map.on('popupclose', function () { light(null); });
  map.on('zoomend', showDots);
  map.on('moveend', function () { if (!ready) return; if (document.getElementById('fView').checked) applyFilters(); else remember(); });
  fetch('/segments/lines?sport=' + encodeURIComponent(PAGE.sport))
    .then(function (r) { if (!r.ok) throw new Error(r.status); return r.json(); })
    .then(function (d) {
      lines = d.lines;
      var straight = {};
      d.straight.forEach(function (id) { straight[id] = true; });
      Object.keys(lines).forEach(function (id) {
        if (!row(id) || lines[id].length < 2) return;
        var colour = cssVar(isMine(id) ? '--accent' : '--info');
        layers[id] = L.polyline(lines[id], { color: colour, weight: 4, opacity: 0.85, interactive: false,
                                             dashArray: straight[id] ? '6 6' : null });
        dots[id] = L.circleMarker(lines[id][0], { radius: 4, color: colour, weight: 1, fillColor: colour, fillOpacity: 0.85, interactive: false });
      });
      ready = true;
      applyFilters(true);
      if (!placed) fitShown();
      showDots();
    })
    .catch(function () {
      document.querySelector('.segs-map-foot > span').textContent = 'The map could not show the segments.';
      document.getElementById('fView').checked = false;
      applyFilters(true);
    });
}

function drawShown() {
  Object.keys(layers).forEach(function (id) {
    var on = drawn.indexOf(id) >= 0;
    if (on && !map.hasLayer(layers[id])) { layers[id].addTo(map); dotGroup.addLayer(dots[id]); }
    if (!on && map.hasLayer(layers[id])) { map.removeLayer(layers[id]); dotGroup.removeLayer(dots[id]); }
  });
}

function showDots() {
  if (!dotGroup) return;
  var want = map.getZoom() < DOTS_BELOW;
  if (want && !map.hasLayer(dotGroup)) dotGroup.addTo(map);
  if (!want && map.hasLayer(dotGroup)) map.removeLayer(dotGroup);
}

// The map fitted to the segments it shows: at first to where most of them are (within CLUSTER_KM of their middle), so a few on a holiday
// don't zoom it out to the whole world; to every one of them with the link under the map (all)
var CLUSTER_KM = 150;
function fitShown(all) {
  if (!map) return false;
  var ids = drawn.filter(function (id) { return layers[id]; }), b = null;
  if (!all && ids.length > 2) {
    var mid = function (xs) { xs = xs.slice().sort(function (a, b) { return a - b; }); return xs[Math.floor(xs.length / 2)]; };
    var centres = ids.map(function (id) { return layers[id].getBounds().getCenter(); });
    var middle = L.latLng(mid(centres.map(function (c) { return c.lat; })), mid(centres.map(function (c) { return c.lng; })));
    var near = ids.filter(function (id, i) { return centres[i].distanceTo(middle) <= CLUSTER_KM * 1000; });
    if (near.length) ids = near;
  }
  ids.forEach(function (id) {
    var lb = layers[id].getBounds();                    // a copy to extend: extending the layer's own would move the line's bounds
    b = b ? b.extend(lb) : L.latLngBounds(lb.getSouthWest(), lb.getNorthEast());
  });
  if (b && b.isValid()) map.fitBounds(b, { padding: [20, 20], maxZoom: 15 });
  return false;
}

// One segment drawn over the others: the one under the mouse, or the row being pointed at
function light(id) {
  id = id == null ? null : String(id);
  if (lit === id) return;
  if (litLayer) { map.removeLayer(litLayer); litLayer = null; }
  if (lit && row(lit)) row(lit).classList.remove('lit');
  lit = id;
  if (id && layers[id]) {
    litLayer = L.layerGroup([
      L.polyline(lines[id], { color: cssVar('--c-yellow'), weight: 6, opacity: 1, interactive: false }),
      L.circleMarker(lines[id][0], { radius: 5, color: cssVar('--c-yellow'), fillColor: cssVar('--c-yellow'), fillOpacity: 1, interactive: false }),
    ]).addTo(map);
    if (row(id)) row(id).classList.add('lit');
  }
}

// The segments drawn within PICK_PX of a point on the map, nearest first, from their lines in pixels at this zoom. Zoomed out, a short
// segment is a few pixels across, so its dot is found by its line.
function segmentsNear(latlng) {
  var z = map.getZoom();
  if (pixelZoom !== z) { pixels = {}; pixelZoom = z; }
  var p = map.project(latlng, z), tol2 = PICK_PX * PICK_PX, hits = [];
  drawn.forEach(function (id) {
    var line = lines[id];
    if (!layers[id]) return;
    var px = pixels[id] || (pixels[id] = line.map(function (q) { return map.project(q, z); }));
    var best = Infinity;
    for (var i = 1; i < px.length; i++) {
      var a = px[i - 1], b = px[i], dx = b.x - a.x, dy = b.y - a.y, ll = dx * dx + dy * dy;
      var t = ll ? Math.max(0, Math.min(1, ((p.x - a.x) * dx + (p.y - a.y) * dy) / ll)) : 0;
      var ex = a.x + t * dx - p.x, ey = a.y + t * dy - p.y, d2 = ex * ex + ey * ey;
      if (d2 < best) best = d2;
    }
    if (best <= tol2) hits.push({ id: id, d: best });
  });
  return hits.sort(function (a, b) { return a.d - b.d; }).map(function (h) { return h.id; });
}

var hoverTimer = null;
function hoverAt(e) {
  if (hoverTimer) return;
  hoverTimer = setTimeout(function () {
    hoverTimer = null;
    if (map._popup && map.hasLayer(map._popup)) return;      // a list of segments is open: it lights them itself
    var hits = segmentsNear(e.latlng);
    map.getContainer().classList.toggle('seg-hover', hits.length > 0);
    light(hits[0]);
  }, 30);
}

// A click on one segment opens it; on several where they overlap, a list to choose from
function segmentHref(id) {
  var tr = row(id);
  return tr ? tr.querySelector('td a').getAttribute('href') : '/segments/' + id;
}

function pickAt(e) {
  var hits = segmentsNear(e.latlng);
  if (!hits.length) return;
  if (hits.length === 1) { location.href = segmentHref(hits[0]); return; }
  var ul = document.createElement('ul');
  ul.className = 'seg-pick';
  hits.forEach(function (id) {
    var tr = row(id), li = document.createElement('li'), a = document.createElement('a');
    a.href = segmentHref(id);
    a.textContent = nameOf(id);
    a.addEventListener('mouseenter', function () { light(id); });
    li.appendChild(a);
    if (tr) {
      var facts = document.createElement('span');
      facts.className = 'hint';
      facts.textContent = tr.cells[4].textContent.trim();
      li.appendChild(facts);
    }
    ul.appendChild(li);
  });
  var head = document.createElement('div');
  head.className = 'hint';
  head.textContent = hits.length + ' segments here';
  var box = document.createElement('div');
  box.append(head, ul);
  L.popup({ maxWidth: 320 }).setLatLng(e.latlng).setContent(box).openOn(map);
}

// ── The table's filters: part of a name, whose, and the map's view; kept in the address with where the map is ──
function whoseBoxes() { return Array.prototype.slice.call(document.querySelectorAll('#fWhose input[type=checkbox]')); }

function applyFilters(first) {
  var table = document.getElementById('segmentsTable');
  if (!table) return;
  var q = document.getElementById('fName').value.trim().toLowerCase();
  var boxes = whoseBoxes(), wanted = {}, allWhose = true;
  boxes.forEach(function (b) { if (b.checked) wanted[b.value] = true; else allWhose = false; });
  var view = document.getElementById('fView').checked && map && ready ? map.getBounds() : null;
  var rows = table.tBodies[0].rows, total = rows.length, listed = 0;
  drawn = [];
  Array.prototype.forEach.call(rows, function (tr) {
    var id = tr.getAttribute('data-seg');
    var who = (tr.getAttribute('data-whose') || '').split(' ').filter(Boolean);
    var ok = (!q || tr.getAttribute('data-find').indexOf(q) >= 0) &&
             (allWhose || who.some(function (w) { return wanted[w]; }));
    if (ok) drawn.push(id);
    ok = ok && (!view || !!(layers[id] && view.intersects(layers[id].getBounds())));
    tr.hidden = !ok;
    if (ok) listed++;
  });
  document.getElementById('fCount').textContent = listed < total ? listed + ' of ' + plural(total, 'segment') : plural(total, 'segment');
  document.getElementById('fClear').hidden = !(q || !allWhose);
  document.getElementById('fNone').hidden = listed > 0;
  table.hidden = !listed;
  if (map && ready) {
    if (lit && drawn.indexOf(lit) < 0) light(null);
    drawShown();
  }
  if (first !== true) remember();
}

function clearFilters() {
  document.getElementById('fName').value = '';
  whoseBoxes().forEach(function (b) { b.checked = true; });
  applyFilters();
  return false;
}

function remember() {
  try {
    var url = new URL(location.href), q = document.getElementById('fName').value.trim();
    var hide = whoseBoxes().filter(function (b) { return !b.checked; }).map(function (b) { return b.value; });
    if (q) url.searchParams.set('q', q); else url.searchParams.delete('q');
    if (hide.length) url.searchParams.set('hide', hide.join(',')); else url.searchParams.delete('hide');
    if (document.getElementById('fView').checked) url.searchParams.delete('view'); else url.searchParams.set('view', '0');
    if (map && ready) {
      var c = map.getCenter();
      url.searchParams.set('at', c.lat.toFixed(5) + ',' + c.lng.toFixed(5) + ',' + map.getZoom());
    }
    history.replaceState(history.state, '', url);
    // + Mine comes back to the page as it is now
    var here = url.pathname + url.search;
    document.querySelectorAll('#segmentsTable input[name=next]').forEach(function (i) { i.value = here; });
  } catch (e) {}
}

function restoreFilters() {
  var qs = new URLSearchParams(location.search);
  if (!document.getElementById('fName')) return;
  if (qs.get('q')) document.getElementById('fName').value = qs.get('q');
  var hide = (qs.get('hide') || '').split(',');
  whoseBoxes().forEach(function (b) { b.checked = hide.indexOf(b.value) < 0; });
  if (qs.get('view') === '0') document.getElementById('fView').checked = false;
}

// Pointing at a row lights its segment on the map
function initRows() {
  var table = document.getElementById('segmentsTable');
  if (!table) return;
  table.tBodies[0].addEventListener('mouseover', function (e) {
    var tr = e.target.closest('tr[data-seg]');
    if (tr && map) light(tr.getAttribute('data-seg'));
  });
  table.tBodies[0].addEventListener('mouseleave', function () { if (map) light(null); });
}

if (PAGE) {
  restoreFilters();
  initRows();
  applyFilters(true);
  initMap();
}

// ── Rescan ──
function scanAll() {
  const btn = document.getElementById('scanBtn');
  const status = document.getElementById('scanStatus');
  const label = btn.innerHTML;
  const again = () => { btn.disabled = false; btn.innerHTML = label; };
  btn.disabled = true;
  btn.textContent = 'Scanning…';
  status.style.display = 'block';
  status.textContent = 'Headwind now compares each activity with the segments of its type, in the background. You can leave this page. Settings → Status and logs shows the progress.';
  fetch('/segments/scan', { method: 'POST' })
    .then(r => r.json())
    .then(d => {
      if (!d.job) { status.textContent = '✓ Scan complete. Load the page again to see the new results'; again(); return; }
      followJob(d.job, () => {}, (state, error) => {
        status.textContent = state === 'done' ? '✓ Scan of all activities complete. Load the page again to see the new results'
                           : state === 'lost' ? 'The connection to Headwind stopped, but the scan continues. Settings → Status and logs shows the result.'
                           : `The scan failed: ${error}`;
        again();
      });
    })
    .catch(() => { status.textContent = 'Scan failed'; again(); });
}
