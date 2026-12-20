// An activity done with someone side by side with theirs (templates/together.html, services/together.side_by_side): both tracks, the
// stretches together drawn bold, and each one's speed (or pace) and heart rate along them, every second on the first activity's clock.
var PAGE = JSON.parse(document.getElementById('togetherData').textContent);
(function () {
  var people = PAGE.people, grid = PAGE.grid, stretches = PAGE.stretches, style = PAGE.style;
  var colours = people.map(function (p) { return cssVar(p.colour); });

  function clock(s) {                       // seconds on the clock -> '10:42'
    var c = ((PAGE.clock_s + Math.round(s)) % 86400 + 86400) % 86400;
    return String(Math.floor(c / 3600)).padStart(2, '0') + ':' + String(Math.floor(c % 3600 / 60)).padStart(2, '0');
  }
  function together(s) { return stretches.some(function (w) { return s >= w.from_s && s <= w.to_s; }); }
  function nearest(arr, t) {                // the index of the value in a rising list closest to t
    var lo = 0, hi = arr.length - 1;
    while (lo < hi) { var mid = (lo + hi) >> 1; if (arr[mid] < t) lo = mid + 1; else hi = mid; }
    return lo > 0 && t - arr[lo - 1] < arr[lo] - t ? lo - 1 : lo;
  }

  // ── The map: each track faint, and bold where they were together; the second one as beads, so the first shows through ──
  var map = L.map('togetherMap'), bounds = null;
  HWMap.attach(map, { page: 'together', base: 'satlabel' });
  people.forEach(function (p, i) {
    if (!p.track.length) return;
    L.polyline(p.track, { color: colours[i], weight: 3, opacity: 0.35, interactive: false }).addTo(map);
    var runs = [], cur = null;
    p.track.forEach(function (pt, k) {
      if (together(p.track_s[k])) { if (!cur) { cur = []; runs.push(cur); } cur.push(pt); } else cur = null;
    });
    var bold = i === 0 ? { color: colours[i], weight: 4, opacity: 1 } : { color: colours[i], weight: 5, opacity: 1, dashArray: '1 9', lineCap: 'round' };
    runs.forEach(function (r) { L.polyline(r, Object.assign({ interactive: false }, bold)).addTo(map); });
    var inner = L.latLngBounds(runs.length ? [].concat.apply([], runs) : p.track);
    bounds = bounds ? bounds.extend(inner) : inner;
  });
  if (bounds) map.fitBounds(bounds, { padding: [20, 20] });

  var dots = [];
  function showOnMap(t) {                   // where each was at second t, or null to take the dots away
    people.forEach(function (p, i) {
      var k = t == null || !p.track_s.length ? -1 : nearest(p.track_s, t);
      if (k < 0 || Math.abs(p.track_s[k] - t) > 60) { if (dots[i]) { map.removeLayer(dots[i]); dots[i] = null; } return; }
      if (dots[i]) dots[i].setLatLng(p.track[k]);
      else dots[i] = L.circleMarker(p.track[k], { radius: 7, weight: 2, color: cssVar('--card-bg'), fillColor: colours[i], fillOpacity: 1, interactive: false }).addTo(map);
    });
  }

  // ── The charts: one clock, the times apart shaded ──
  var apart = [], prev = grid[0];
  stretches.forEach(function (w) { if (w.from_s > prev) apart.push([prev, w.from_s]); prev = Math.max(prev, w.to_s); });
  if (prev < grid[grid.length - 1]) apart.push([prev, grid[grid.length - 1]]);
  var shade = { id: 'apart', beforeDatasetsDraw: function (chart) {
    var x = chart.scales.x, a = chart.chartArea, ctx = chart.ctx;
    ctx.save();
    ctx.fillStyle = cssVar('--text-muted', 0.12);
    apart.forEach(function (r) {
      var l = Math.max(a.left, x.getPixelForValue(r[0])), rgt = Math.min(a.right, x.getPixelForValue(r[1]));
      if (rgt > l) ctx.fillRect(l, a.top, rgt - l, a.bottom - a.top);
    });
    ctx.restore();
  } };

  var slow = style === 'swim' ? 0.2 : 0.5;  // slower than this on foot or swimming is standing about: no pace (services/activity_detail)
  function rate(mps) {
    if (mps == null) return null;
    if (style === 'speed') return Math.round(UNITS.toSpeed(mps) * 10) / 10;
    return mps >= slow ? Math.round(UNITS.toPace(mps, style)) : null;
  }
  var rateLabel = style === 'speed' ? 'Speed (' + UNITS.speed + ')' : 'Pace (' + UNITS.paceLabel(style) + ')';
  var rateText = style === 'speed' ? function (v) { return v + ' ' + UNITS.speed; } : function (v) { return UNITS.fmtMinSec(v) + ' ' + UNITS.paceLabel(style); };

  var charts = [];
  function chart(id, title, values, fmt, extraY) {
    var sets = people.map(function (p, i) {
      var v = values(p);
      return v ? { label: p.name, data: grid.map(function (s, k) { return { x: s, y: v[k] }; }), borderColor: colours[i], borderWidth: 1.5,
                   pointRadius: 0, fill: false, tension: 0.2, spanGaps: false } : null;
    }).filter(Boolean);
    if (!sets.length) return null;
    var c = new Chart(document.getElementById(id), { type: 'line', data: { datasets: sets }, plugins: [shade],
      options: { animation: false, maintainAspectRatio: false, parsing: true, interaction: { mode: 'index', intersect: false },
        plugins: { legend: { display: true, labels: { color: cssVar('--text-soft'), boxWidth: 10 } },
                   title: { display: true, text: title, color: cssVar('--text-soft'), font: { size: 11 } },
                   tooltip: { callbacks: { title: function (it) { var s = it[0].parsed.x; return clock(s) + (together(s) ? '' : ' (apart)'); },
                                           label: function (it) { return it.dataset.label + ': ' + fmt(it.parsed.y); } } } },
        scales: { x: { type: 'linear', min: grid[0], max: grid[grid.length - 1],
                       ticks: { color: cssVar('--text-muted'), font: { size: 10 }, maxTicksLimit: 8, callback: function (v) { return clock(v); } }, grid: { display: false } },
                  y: Object.assign({ ticks: { color: cssVar('--text-muted'), font: { size: 10 } }, grid: { color: cssVar('--border') } }, extraY || {}) },
        onHover: function (e) {
          var a = c.chartArea;
          showOnMap(e.x >= a.left && e.x <= a.right ? c.scales.x.getValueForPixel(e.x) : null);
        } } });
    c.canvas.addEventListener('mouseleave', function () { showOnMap(null); });
    charts.push(c);
    return c;
  }
  // Pace: the axis stops a little past the slowest 5 % (as the activity page's), so a shuffle at a junction doesn't squash the rest
  var paces = [].concat.apply([], people.map(function (p) { return p.speed.map(rate); })).filter(function (v) { return v; }).sort(function (x, y) { return x - y; });
  var paceCap = paces.length ? Math.ceil(paces[Math.floor(paces.length * 0.95)] * 1.15) : undefined;
  chart('togetherSpeed', rateLabel, function (p) { return p.speed.map(rate); }, rateText,
        style === 'speed' ? { beginAtZero: true }
                          : { reverse: true, max: paceCap, ticks: { color: cssVar('--text-muted'), font: { size: 10 }, callback: function (v) { return UNITS.fmtMinSec(v); } } });
  if (!chart('togetherHr', 'Heart rate (bpm)', function (p) { return p.hr; }, function (v) { return Math.round(v) + ' bpm'; })) {
    document.getElementById('togetherHrBox').style.display = 'none';
    document.getElementById('togetherNoHr').style.display = '';
  }

  // ── The cursor on either track shows that moment on the charts ──
  var pending = null, shown = false;
  function clearCharts() {
    if (!shown) return;
    shown = false;
    showOnMap(null);
    charts.forEach(function (c) { c.setActiveElements([]); c.tooltip.setActiveElements([], { x: 0, y: 0 }); c.update('none'); });
  }
  function under(latlng) {                  // the second of the track point within 15 px of the cursor, or null
    var z = map.getZoom(), m = map.project(latlng, z), best = null, gap = 15 * 15;
    people.forEach(function (p) {
      p.track.forEach(function (pt, k) {
        var q = map.project(pt, z), dx = q.x - m.x, dy = q.y - m.y, d = dx * dx + dy * dy;
        if (d < gap) { gap = d; best = p.track_s[k]; }
      });
    });
    return best;
  }
  function at(latlng) {
    var t = under(latlng);
    if (t == null || t < grid[0] || t > grid[grid.length - 1]) return clearCharts();
    shown = true;
    showOnMap(t);
    var j = nearest(grid, t);
    charts.forEach(function (c) {
      var active = c.data.datasets.map(function (d, k) { return { datasetIndex: k, index: j }; });
      var pt = c.getDatasetMeta(0).data[j];
      c.setActiveElements(active);
      c.tooltip.setActiveElements(active, { x: pt ? pt.x : 0, y: pt && isFinite(pt.y) ? pt.y : c.chartArea.top });
      c.update('none');
    });
  }
  map.on('mousemove', function (e) {        // once a frame at most
    if (pending === null) requestAnimationFrame(function () { var ll = pending; pending = null; at(ll); });
    pending = e.latlng;
  });
  map.on('mouseout', clearCharts);
})();
