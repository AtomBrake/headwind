// Segments in the route planner (routes/route_builder.py, services/segment_route.py). It uses the map and the waypoints of route_builder.js.
// A segment in a route is two waypoints, its start and its finish, and the finish has its id in seg. The leg between them follows the segment.
var segs       = {};      // id -> {id, name, distM, gainM, family, line}: what the athlete can select from
var segsFor    = null;    // what `by` they were loaded for
var chosen     = [];      // the ids that the athlete selected, in their order
var insideOf   = {};      // id -> the id of the selected segment that it is part of
var segLines   = L.layerGroup();
var segOrder   = 'mine', segBack = true;
var madeOf     = '';      // the waypoints that Headwind made, to see if the athlete changed them after that
var SEG_ROWS   = 30;

function isSegStart(i) { return !!(waypoints[i + 1] && waypoints[i + 1].seg != null); }
function inSegment(i)  { return waypoints[i].seg != null || isSegStart(i); }
function segName(id)   { return segs[id] ? segs[id].name : 'Segment'; }

function segmentsOpen() { return $('segBox') && $('segBox').open; }

function loadSegments() {
  var want = PAGE.routing ? by : 'all';
  if (!$('segBox') || segsFor === want) return Promise.resolve();
  segsFor = want;
  return fetch('/planner/segments' + (PAGE.routing ? '?by=' + by : ''))
    .then(function(r) { return r.ok ? r.json() : errorOf(r); })
    .then(function(list) {
      if (segsFor !== want) return;
      var kept = {};                                  // the ones in the route stay, also when the other sport has none of them
      chosen.forEach(function(id) { if (segs[id]) kept[id] = segs[id]; });
      segs = kept;
      list.forEach(function(s) { segs[s.id] = s; });
      drawSegments();
    })
    .catch(function(e) { segsFor = null; segError(e.message); });
}

function segmentsToggled() {
  if (segmentsOpen()) { segLines.addTo(map); loadSegments().then(drawSegments); } else map.removeLayer(segLines);
}

function segError(text) {
  setText('segError', text || '');
  show('segError', !!text);
}

// ── On the map ────────────────────────────────────────────────────
function drawSegments() {
  if (!$('segBox')) return;
  segLines.clearLayers();
  Object.keys(segs).forEach(function(id) {
    var s = segs[id];
    if (!s.line) return;
    id = +id;
    var on = chosen.indexOf(id) >= 0, pts = s.line;
    L.polyline(pts, { interactive: false, color: cssVar(on ? '--success' : '--info'), weight: on ? 6 : 3, opacity: on ? 0.9 : 0.7 }).addTo(segLines);
    L.circleMarker(pts[0], { interactive: false, radius: 5, stroke: false, fillColor: cssVar(on ? '--success' : '--info'), fillOpacity: 1 }).addTo(segLines);
    if (on) L.marker(pts[0], { interactive: false, icon: L.divIcon({ className: 'wp-icon', html: '<b class="seg-flag">' + (chosen.indexOf(id) + 1) + '</b>',
                                                                     iconSize: [20, 20], iconAnchor: [-4, 24] }) }).addTo(segLines);
    var grab = L.polyline(pts, { weight: 18, opacity: 0, bubblingMouseEvents: false }).addTo(segLines);
    grab.bindTooltip(HWMap.label(s.name), { sticky: true });
    grab.on('click', function() { if (on) dropSegment(id); else chooseSegment(id); });
  });
  listSegments();
}

// ── The two lists: the selected ones in their order, and the others to select from ──
function segMeta(s) {
  var out = [];
  if (s.distM) out.push(km(s.distM));
  if (s.gainM) out.push(Math.round(UNITS.toElev(s.gainM)) + ' ' + UNITS.elev + ' climb');
  return out.join(' &middot; ');
}

function row(id, before, buttons, note) {
  var s = segs[id] || { name: segName(id) };
  return '<div class="route-row">' + before +
    '<div class="route-info" data-click="showSegment(' + id + ')" title="Show on the map">' +
      '<div class="route-name">' + escapeHtml(s.name) + '</div><div class="route-meta">' + (note || segMeta(s)) + '</div></div>' +
    '<div class="route-actions">' + buttons + '</div></div>';
}

function iconBtn(call, text, label, off) {
  return '<button class="icon-btn" data-click="' + call + '" title="' + label + '" aria-label="' + label + '"' + (off ? ' disabled' : '') + '>' + text + '</button>';
}

function listSegments() {
  if (!$('segBox')) return;
  $('segChosen').innerHTML = chosen.map(function(id, i) {
    var name = escapeHtml(segName(id));
    return row(id, '<b class="seg-no">' + (i + 1) + '</b>',
      iconBtn('moveSegment(' + i + ', -1)', '&#x2191;', 'Move ' + name + ' up', i === 0) +
      iconBtn('moveSegment(' + i + ', 1)', '&#x2193;', 'Move ' + name + ' down', i === chosen.length - 1) +
      iconBtn('dropSegment(' + id + ')', '&#x2715;', 'Remove ' + name),
      insideOf[id] != null ? 'Part of ' + escapeHtml(segName(insideOf[id])) : '');
  }).join('');
  var other = chosen.filter(function(id) { return PAGE.routing && segs[id] && segs[id].family !== (by === 'bike' ? 'ride' : 'foot'); }).length;
  setText('segOther', other ? 'You selected ' + (other === 1 ? 'a segment' : other + ' segments') + ' for a different sport. Headwind does not record your time there.' : '');
  show('segOther', !!other);
  show('segHint', !chosen.length);
  show('segOptions', chosen.length > 0);
  show('segOrder', chosen.length > 1);
  $('btnSegRoute').disabled = !chosen.length;

  var words = $('segFind').value.trim().toLowerCase(), at = map.getCenter(), view = map.getBounds(), mid;
  var list = Object.keys(segs).map(Number).filter(function(id) {
    if (chosen.indexOf(id) >= 0 || !segs[id].line) return false;
    return words ? segs[id].name.toLowerCase().indexOf(words) >= 0 : view.intersects(L.latLngBounds(segs[id].line));
  });
  function far(id) { mid = segs[id].line[0]; return at.distanceTo([mid[0], mid[1]]); }
  list.sort(function(a, b) { return far(a) - far(b); });
  var text = !Object.keys(segs).length ? 'You have no segments for this. To make one, open an activity that has a map.'
           : list.length > SEG_ROWS ? 'The nearest ' + SEG_ROWS + ' of ' + list.length + '. Type a name, or move the map.'
           : list.length ? '' : words ? 'No other segment has this name.' : 'No other segments in this part of the map.';
  setText('segNone', text);
  show('segNone', !!text);
  $('segList').innerHTML = list.slice(0, SEG_ROWS).map(function(id) {
    return row(id, '', iconBtn('chooseSegment(' + id + ')', '+', 'Add ' + escapeHtml(segName(id))));
  }).join('');
}

function showSegment(id) { if (segs[id] && segs[id].line) fit(L.latLngBounds(segs[id].line)); }

function chooseSegment(id) {
  if (chosen.indexOf(id) >= 0) return;
  if (chosen.length >= PAGE.maxSegments) return segError('A route can have a maximum of ' + PAGE.maxSegments + ' segments');
  chosen.push(id);
  segmentsChanged();
}

function dropSegment(id) {
  chosen = chosen.filter(function(x) { return x !== id; });
  segmentsChanged();
}

function moveSegment(i, by_) {
  chosen.splice(i + by_, 0, chosen.splice(i, 1)[0]);
  setOrder('mine');                                   // an order by hand
  segmentsChanged();
}

function segmentsChanged() {
  insideOf = {};
  segError('');
  show('segResult', false);
  drawSegments();
}

function setOrder(v) {
  segOrder = v;
  document.querySelectorAll('input[name=segOrder]').forEach(function(r) { r.checked = r.value === v; });
}

function setFinish(el) { segBack = el.value === 'start'; }

// ── The route through them ────────────────────────────────────────
function routeSegments() {
  var start = waypoints[0], btn = $('btnSegRoute');
  segError('');
  if (!start) return segError('First click the map where the route starts.');
  if (waypoints.length > 1 && JSON.stringify(waypoints) !== madeOf &&
      !confirm('Make the route again from the start point? This removes the other waypoints that you added or moved. You cannot undo this.')) return;
  var asked_ = chosen.slice(), text = btn.textContent;
  btn.disabled = true;
  btn.setAttribute('aria-busy', 'true');
  btn.textContent = segOrder === 'best' && chosen.length > 1 ? 'Looking for the best order…' : 'Making the route…';
  postJSON('/planner/segments/route', { start: start, segments: chosen, order: segOrder, back: segBack, by: by, surface: surface, sportType: sport })
    .then(function(r) { return r.ok ? r.json() : errorOf(r); })
    .then(function(d) {
      if (JSON.stringify(asked_) !== JSON.stringify(chosen)) return;       // changed while Headwind looked
      insideOf = d.inside;
      chosen = d.segments.concat(chosen.filter(function(id) { return d.segments.indexOf(id) < 0; }));
      placeWaypoints(d.waypoints);
      changed = true;
      madeOf = JSON.stringify(waypoints);
      drawSegments();
      segResult(d, asked_);
    })
    .catch(function(e) {
      if (e.needsMap) { needs = e.needsMap; afterMap = routeSegments; askForMap(); } else segError(e.message);
    })
    .finally(function() { btn.removeAttribute('aria-busy'); btn.textContent = text; btn.disabled = !chosen.length; });
}

function segResult(d, before) {                       // what the best order saves
  var text = '';
  if (d.links && d.asked) {
    var far = d.asked.distM - d.links.distM, up = d.asked.gainM - d.links.gainM, parts = [];
    if (Math.abs(far) >= 100) parts.push(km(Math.abs(far)) + (far > 0 ? ' shorter' : ' longer'));
    if (Math.abs(up) >= 5) parts.push(Math.round(UNITS.toElev(Math.abs(up))) + ' ' + UNITS.elev + (up > 0 ? ' less climb' : ' more climb'));
    var same = d.segments.join() === before.filter(function(id) { return d.segments.indexOf(id) >= 0; }).join();
    text = same ? 'Your order is already the best one that Headwind found.'
         : parts.length ? 'Compared with your order: ' + parts.join(', ') + '.' : 'This order is about the same as yours.';
    if (!d.sure) text += ' Headwind did not have the time to compare all orders, so there can be a better one.';
  }
  setText('segResult', text);
  show('segResult', !!text);
}

// The selected segments are the ones in the route that opened, or that the athlete changed on the map
function segmentsFromRoute() {
  var ids = waypoints.filter(function(w) { return w.seg != null; }).map(function(w) { return w.seg; });
  chosen = ids.filter(function(id, i) { return ids.indexOf(id) === i; });
  insideOf = {};
  if (!$('segBox')) return;
  show('segResult', false);
  if (chosen.length) $('segBox').open = true;
  drawSegments();
}

function segmentsFromPlan(plan) {                     // names of segments that the list doesn't have
  var more = false;
  plan.legs.forEach(function(x) {
    if (x.segment && !segs[x.segment.id]) { segs[x.segment.id] = Object.assign({ line: x.points.map(function(p) { return [p[0], p[1]]; }) }, x.segment); more = true; }
  });
  if (more) drawSegments();
}

if ($('segBox')) {
  $('segBox').addEventListener('toggle', segmentsToggled);
  map.on('moveend', function() { if (segmentsOpen()) listSegments(); });
}

// ── Init ──────────────────────────────────────────────────────────
(function() {
  try {
    var last = JSON.parse(localStorage.getItem('planner') || 'null');
    if (last && PAGE.usual[last.by] && PAGE.usual[last.by][last.surface]) { by = last.by; surface = last.surface; sport = last.sport; }
  } catch (e) {}
  drawOptions();
  replan();
  loadSavedRoutes();
  followMap(false);
  if (PAGE.editRoute) loadSaved(PAGE.editRoute).then(function() { if (shown) editTrack(); }).catch(function() {});
  else if (PAGE.segment && $('segBox')) {             // Plan a route on the page of a segment
    if (PAGE.routing && by !== PAGE.segment.by) setOptions(PAGE.segment.by, surface);
    $('segBox').open = true;
    loadSegments().then(function() { chooseSegment(PAGE.segment.id); showSegment(PAGE.segment.id); });
  }
  else if (PAGE.openRoute) loadSaved(PAGE.openRoute).catch(function() {});
})();
