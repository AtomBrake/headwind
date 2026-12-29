// A segment race's map (templates/challenge_race.html): each segment's line, numbered as on its board, with its start and finish. A click on a
// segment opens its page; where several overlap, a list to choose from, as on the Segments page (static/js/segments.js)
(function () {
  var segs = JSON.parse(document.getElementById('raceData').textContent);
  var el = document.getElementById('raceMap');
  if (!segs.length || !el) { if (el) el.style.display = 'none'; return; }
  var PICK_PX = 9;                                           // how near a click must be to a line to pick it
  var map = L.map('raceMap');
  HWMap.attach(map, { page: 'race', base: 'satlabel' });
  var bounds = L.latLngBounds([]);
  var straight = 0;

  function lineOf(s) { return s.shape || [s.start, s.end]; }

  // The segments drawn within PICK_PX of a point on the map, nearest first
  function near(latlng) {
    var p = map.latLngToLayerPoint(latlng), hits = [];
    segs.forEach(function (s) {
      var px = lineOf(s).map(function (q) { return map.latLngToLayerPoint(q); }), best = Infinity;
      for (var i = 1; i < px.length; i++) best = Math.min(best, L.LineUtil.pointToSegmentDistance(p, px[i - 1], px[i]));
      if (best <= PICK_PX) hits.push({ s: s, d: best });
    });
    return hits.sort(function (a, b) { return a.d - b.d; }).map(function (h) { return h.s; });
  }

  // The segments whose numbers are on top of this one's, with it
  function sameStart(s) {
    var p = map.latLngToLayerPoint(s.start);
    return segs.filter(function (o) { return o === s || p.distanceTo(map.latLngToLayerPoint(o.start)) <= PICK_PX; });
  }

  // One segment: its page. Several, or one that isn't found here yet (no url): a box on the map
  function open(hits, latlng) {
    if (!hits.length) return;
    if (hits.length === 1 && hits[0].url) { location.href = hits[0].url; return; }
    var box = document.createElement('div');
    if (hits.length > 1) {
      var head = document.createElement('div');
      head.className = 'hint';
      head.textContent = hits.length + ' segments here';
      box.appendChild(head);
    }
    var ul = document.createElement('ul');
    ul.className = 'seg-pick';
    hits.forEach(function (s) {
      var li = document.createElement('li'), name = document.createElement(s.url ? 'a' : 'span');
      if (s.url) name.href = s.url;
      name.textContent = s.n + '. ' + s.name;
      li.appendChild(name);
      if (!s.url) {
        var why = document.createElement('span');
        why.className = 'hint';
        why.textContent = 'Not found here yet';
        li.appendChild(why);
      }
      ul.appendChild(li);
    });
    box.appendChild(ul);
    map.eachLayer(function (l) { if (l.getTooltip && l.getTooltip()) l.closeTooltip(); });      // else a line's name stays beside the box
    L.popup({ maxWidth: 320 }).setLatLng(latlng).setContent(box).openOn(map);
  }

  segs.forEach(function (s) {
    var line = lineOf(s), name = s.n + '. ' + s.name;
    if (!s.shape) straight++;
    var opts = { color: cssVar('--accent'), weight: 4, interactive: false };
    if (!s.shape) opts.dashArray = '6 6';                    // no shape known: the two ends, not a route
    L.polyline(line, opts).addTo(map);
    L.circleMarker(s.start, { color: cssVar('--success'), fillColor: cssVar('--success'), fillOpacity: 1, radius: 6, interactive: false }).addTo(map);
    // Unseen and wider, so that a finger can hit it; its click goes on to the map
    L.polyline(line, { opacity: 0, weight: 2 * PICK_PX }).addTo(map).bindTooltip(HWMap.label(name), { sticky: true });
    L.marker(s.start, { icon: L.divIcon({ html: '<span class="race-num">' + s.n + '</span>', className: '', iconSize: null, iconAnchor: [-6, 22] }), title: name })
      .addTo(map).on('click', function () { open(sameStart(s), s.start); });
    L.marker(s.end, { icon: L.divIcon({ html: '<div style="font-size:18px;line-height:1;">🏁</div>', className: '', iconAnchor: [9, 18] }), title: name, keyboard: false })
      .addTo(map).on('click', function () { open(near(s.end), s.end); });
    line.forEach(function (p) { bounds.extend(p); });
  });
  map.on('click', function (e) { open(near(e.latlng), e.latlng); });
  map.fitBounds(bounds, { padding: [30, 30], maxZoom: 16 });
  if (straight) {
    var note = document.getElementById('raceMapNote');
    note.textContent = 'A dashed line is a segment with an unknown shape. It goes from the start to the finish.';
    note.style.display = 'block';
  }
})();
