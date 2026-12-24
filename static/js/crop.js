// The Crop page (templates/crop.html, services/crop.page): two sliders, seconds into the recording, with what they cut off dashed on the
// track and shaded on the chart. The server works out the new figures; this only says what is kept.
var CROP = JSON.parse(document.getElementById('cropData').textContent);
(function () {
  var t = CROP.t, startEl = document.getElementById('crop-start'), endEl = document.getElementById('crop-end');
  var at = { start: CROP.start, end: CROP.end }, map = null, lines = {}, dots = {}, chart = null;

  function clock(s) {                       // seconds in -> the time of day
    var c = ((CROP.clock_s + Math.round(s)) % 86400 + 86400) % 86400;
    return [Math.floor(c / 3600), Math.floor(c % 3600 / 60), c % 60].map(function (x) { return String(x).padStart(2, '0'); }).join(':');
  }
  function lasts(s) {
    s = Math.max(0, Math.round(s));
    var h = Math.floor(s / 3600), m = Math.floor(s % 3600 / 60), sec = String(s % 60).padStart(2, '0');
    return h ? h + ':' + String(m).padStart(2, '0') + ':' + sec : m + ':' + sec;
  }
  function from(s) {                        // the first point at or after second s
    var lo = 0, hi = t.length;
    while (lo < hi) { var mid = (lo + hi) >> 1; if (t[mid] < s) lo = mid + 1; else hi = mid; }
    return lo;
  }
  function along(s) {                       // metres along at second s
    var i = Math.min(from(s), t.length - 1), a = i && CROP.d[i - 1], b = CROP.d[i];
    if (!i || a == null || b == null || t[i] <= t[i - 1]) return b || 0;
    return a + (b - a) * Math.min(1, Math.max(0, (s - t[i - 1]) / (t[i] - t[i - 1])));
  }
  function points(a, b) { return CROP.ll.slice(a, b).filter(Boolean); }

  if (CROP.ll) {
    map = L.map('cropMap');
    HWMap.attach(map, { page: 'crop', base: 'satlabel' });
    var off = { className: 'crop-off', weight: 4, opacity: 0.95, dashArray: '6 6', interactive: false }, casing = { className: 'crop-off-case', weight: 6, opacity: 0.55, interactive: false };
    lines.beforeCase = L.polyline([], casing).addTo(map);      // white on black (style.css): seen on a photo and on a pale map alike
    lines.afterCase = L.polyline([], casing).addTo(map);
    lines.before = L.polyline([], off).addTo(map);
    lines.after = L.polyline([], off).addTo(map);
    lines.kept = L.polyline([], { color: cssVar('--accent'), weight: 4, interactive: false }).addTo(map);
    ['start', 'end'].forEach(function (k) {
      dots[k] = L.circleMarker([0, 0], { radius: 7, weight: 2, color: cssVar('--card-bg'), fillColor: cssVar(k === 'start' ? '--success' : '--danger'),
                                         fillOpacity: 1, interactive: false });
    });
    var all = points(0, t.length);
    if (all.length) map.fitBounds(L.latLngBounds(all), { padding: [20, 20] });
  }

  var canvas = document.getElementById('cropChart');
  if (canvas) {
    var speed = !!CROP.v, vals = speed ? CROP.v : CROP.hr;
    var shade = { id: 'cutOff', afterDatasetsDraw: function (c) {
      var x = c.scales.x, a = c.chartArea, ctx = c.ctx;
      ctx.save();
      ctx.fillStyle = cssVar('--text-muted', 0.35);
      [[CROP.first, at.start], [at.end, CROP.last]].forEach(function (r) {
        var l = x.getPixelForValue(r[0] / 60), w = x.getPixelForValue(r[1] / 60) - l;
        if (w > 0) ctx.fillRect(l, a.top, w, a.bottom - a.top);
      });
      ctx.restore();
    } };
    chart = new Chart(canvas, { type: 'line', plugins: [shade],
      data: { datasets: [{ data: t.map(function (s, i) { return { x: s / 60, y: vals[i] == null ? null : speed ? UNITS.toSpeed(vals[i]) : vals[i] }; }),
                           borderColor: cssVar('--accent'), borderWidth: 1.5, pointRadius: 0, fill: false }] },
      options: { animation: false, maintainAspectRatio: false, events: [], plugins: { legend: { display: false }, tooltip: { enabled: false } },
        scales: {
          x: { type: 'linear', min: CROP.first / 60, max: CROP.last / 60, ticks: { color: cssVar('--text-muted'), callback: function (v) { return clock(v * 60).slice(0, 5); } },
               grid: { color: cssVar('--divider') } },
          y: { beginAtZero: speed, title: { display: true, text: speed ? 'Speed (' + UNITS.speed + ')' : 'Heart rate (bpm)', color: cssVar('--text-soft') },
               ticks: { color: cssVar('--text-muted') }, grid: { color: cssVar('--divider') } } } } });
  }

  function draw() {
    startEl.value = at.start; endEl.value = at.end;
    document.getElementById('crop-start-at').textContent = clock(at.start);
    document.getElementById('crop-end-at').textContent = clock(at.end);
    startEl.setAttribute('aria-valuetext', clock(at.start)); endEl.setAttribute('aria-valuetext', clock(at.end));
    var a = from(at.start), b = Math.max(a + 1, from(at.end + 0.001));
    if (map) {
      var before = a ? points(0, a + 1) : [], after = b < t.length ? points(b - 1, t.length) : [];
      lines.before.setLatLngs(before); lines.beforeCase.setLatLngs(before);
      lines.kept.setLatLngs(points(a, b));
      lines.after.setLatLngs(after); lines.afterCase.setLatLngs(after);
      var kept = points(a, b);
      if (kept.length) { dots.start.setLatLng(kept[0]).addTo(map); dots.end.setLatLng(kept[kept.length - 1]).addTo(map); }
    }
    if (chart) chart.draw();
    var first = at.start - CROP.first, last = CROP.last - at.end, cut = [];
    if (first > 0) cut.push('the first ' + lasts(first));
    if (last > 0) cut.push('the last ' + lasts(last));
    var km = CROP.d ? UNITS.toDist(along(at.end) - along(at.start)).toFixed(2) + ' ' + UNITS.dist + ' in ' : '';
    document.getElementById('cropKeeps').textContent = (cut.length ? 'Cuts off ' + cut.join(' and ') + '. Keeps ' : 'Nothing to cut off yet: ') + km + lasts(at.end - at.start) + '.';
    document.getElementById('cropGo').disabled = !cut.length;
    document.getElementById('cropStartField').value = at.start;
    document.getElementById('cropEndField').value = at.end;
  }
  function set(which, s) {                  // the other end stays put, with a little kept between them
    if (which === 'start') at.start = Math.max(CROP.first, Math.min(s, at.end - CROP.min_s));
    else at.end = Math.min(CROP.last, Math.max(s, at.start + CROP.min_s));
    draw();
  }
  window.cropMoved = function (which) { set(which, Number((which === 'start' ? startEl : endEl).value)); };
  window.cropNudge = function (which, by) { set(which, at[which] + by); };
  draw();
})();
