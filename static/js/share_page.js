// A shared route's page (templates/share.html, routes/share_links.py): the line on a map, in the pieces left after the sharer's private places
// are cut out, and its elevation profile, where pointing at it marks the place on the map.
(function () {
  var pieces = JSON.parse(document.getElementById('shareData').textContent).pieces;
  function at(p) { return [p[0], p[1]]; }

  var map = L.map('shareMap');
  L.tileLayer('https://server.arcgisonline.com/ArcGIS/rest/services/World_Topo_Map/MapServer/tile/{z}/{y}/{x}', {
    maxZoom: 19,
    attribution: 'Tiles &copy; Esri &mdash; Esri, HERE, Garmin, FAO, NOAA, USGS, &copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a> contributors'
  }).addTo(map);
  var line = L.polyline(pieces.map(function (p) { return p.map(at); }), { color: cssVar('--accent'), weight: 4, opacity: 0.9 }).addTo(map);
  map.fitBounds(line.getBounds(), { padding: [30, 30], maxZoom: 16 });
  var first = pieces[0], last = pieces[pieces.length - 1];
  L.marker(at(last[last.length - 1]), {
    icon: L.divIcon({ html: '<div style="font-size:20px;line-height:1;">🏁</div>', className: '', iconAnchor: [4, 20] })
  }).addTo(map).bindTooltip('Finish');
  L.circleMarker(at(first[0]), { color: cssVar('--success'), fillColor: cssVar('--success'), fillOpacity: 1, radius: 7, weight: 2 })
    .addTo(map).bindTooltip('Start');

  // Distance along at each point, carrying on from one piece to the next; a null between them breaks the profile there
  var pts = [], along = 0;
  pieces.forEach(function (piece, n) {
    if (n) pts.push({ x: UNITS.toDist(along), y: null });
    piece.forEach(function (p, i) {
      if (i) along += map.distance(at(piece[i - 1]), at(p));
      if (p[2] != null) pts.push({ x: UNITS.toDist(along), y: UNITS.toElev(p[2]), at: at(p) });
    });
  });
  if (pts.filter(function (p) { return p.y !== null; }).length < 2) return;
  var box = document.getElementById('shareProfile'), canvas = document.getElementById('profileChart'), dot = null;
  box.hidden = false;
  new Chart(canvas, {
    type: 'line',
    data: { datasets: [{ data: pts, borderColor: cssVar('--accent'), backgroundColor: cssVar('--accent', 0.18), fill: true, borderWidth: 1.5,
                         pointRadius: 0, tension: 0, spanGaps: false }] },
    options: {
      animation: false, maintainAspectRatio: false, parsing: false, interaction: { mode: 'nearest', axis: 'x', intersect: false },
      onHover: function (e, items) {
        var p = items.length ? pts[items[0].index] : null;
        if (!p || !p.at) return;
        if (!dot) dot = L.circleMarker(p.at, { radius: 7, color: cssVar('--card-bg'), weight: 2, fillColor: cssVar('--c-yellow'), fillOpacity: 1,
                                               interactive: false }).addTo(map);
        else dot.setLatLng(p.at);
      },
      plugins: { legend: { display: false }, tooltip: { displayColors: false, callbacks: {
        title: function (c) { return c.length ? c[0].parsed.x.toFixed(1) + ' ' + UNITS.dist : ''; },
        label: function (c) { return Math.round(c.parsed.y) + ' ' + UNITS.elev; } } } },
      scales: { x: { type: 'linear', max: UNITS.toDist(along), ticks: { maxTicksLimit: 8, font: { size: 10 } }, grid: { display: false } },
                y: { ticks: { maxTicksLimit: 4, font: { size: 10 } } } },
    },
  });
  canvas.addEventListener('mouseleave', function () { if (dot) { map.removeLayer(dot); dot = null; } });
})();
