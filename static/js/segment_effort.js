// One effort on a segment beside another (templates/segment_effort.html, services/segment_compare): the stops on the segment's line, and the gap,
// speed (or pace), heart rate and power along it. Every chart has the same places along the segment, so pointing at one marks them all, and the
// map shows where each athlete was when the first one got there.
var PAGE = JSON.parse(document.getElementById('effortData').textContent);
(function () {
  var efforts = PAGE.efforts, grid = PAGE.grid, line = PAGE.line, style = PAGE.rate;
  var colours = PAGE.colours.map(function (c) { return cssVar(c); });
  var charts = [], section = null, pressed = null;

  function metres(m) { return UNITS.toDist(m).toFixed(2); }
  function clock(s) {
    s = Math.round(s);
    return s >= 3600 ? Math.floor(s / 3600) + ':' + String(Math.floor(s % 3600 / 60)).padStart(2, '0') + ':' + String(s % 60).padStart(2, '0') : UNITS.fmtMinSec(s);
  }
  function nearest(arr, v) {                // the index of the value in a rising list closest to v; nulls are passed over
    var best = -1;
    arr.forEach(function (x, i) { if (x !== null && (best < 0 || Math.abs(x - v) < Math.abs(arr[best] - v))) best = i; });
    return best;
  }

  function placeAt(secs, t) {               // the last place of the grid somebody had got to after t seconds; -1 in a gap, where nobody knows
    var j = -1;
    (secs || []).forEach(function (s, k) { if (s !== null && s <= t) j = k; });
    return j >= 0 && j + 1 < secs.length && secs[j + 1] === null && t - secs[j] > 5 ? -1 : j;
  }

  // ── The map: the segment's line, never a friend's own track (services/segment_compare) ──
  var map = null, picked = null, dots = [], points = [];
  efforts.forEach(function (e) { e.stops.forEach(function (s) { points.push(s.point); }); });
  if (line || points.length) {
    map = L.map('effortMap');
    HWMap.attach(map, { page: 'segment', base: 'satlabel' });
    if (line) {
      L.polyline(line, { color: cssVar('--card-bg'), weight: 6, opacity: 0.8, interactive: false }).addTo(map);
      L.polyline(line, { color: cssVar('--text-soft'), weight: 3, interactive: false }).addTo(map);
      L.circleMarker(line[0], { color: cssVar('--success'), fillColor: cssVar('--success'), fillOpacity: 1, radius: 6 }).addTo(map).bindPopup('Start');
      L.marker(line[line.length - 1], { icon: L.divIcon({ html: '<div class="effort-finish">🏁</div>', className: '', iconAnchor: [10, 20] }) }).addTo(map).bindPopup('Finish');
    }
    efforts.forEach(function (e, i) {
      e.stops.forEach(function (s) {
        var el = document.createElement('div');
        el.className = 'effort-stop';
        el.style.borderColor = 'var(' + PAGE.colours[i] + ')';
        el.textContent = clock(s.secs);
        L.marker(s.point, { icon: L.divIcon({ html: el, className: '', iconSize: null }) }).addTo(map)
          .bindTooltip(HWMap.label(e.label + ': stopped for ' + clock(s.secs)));
      });
    });
    map.fitBounds(L.latLngBounds((line || []).concat(points)), { padding: [30, 30], maxZoom: 17 });
  } else document.getElementById('effortMapCard').hidden = true;

  function dot(i, at) {
    if (!map) return;
    if (!at) { if (dots[i]) { map.removeLayer(dots[i]); dots[i] = null; } return; }
    if (dots[i]) dots[i].setLatLng(at);
    else dots[i] = L.circleMarker(at, { radius: 7, weight: 2, color: cssVar('--card-bg'), fillColor: colours[i], fillOpacity: 1, interactive: false }).addTo(map);
  }

  // ── The charts ──
  var shade = { id: 'section', beforeDatasetsDraw: function (chart) {
    if (!section) return;
    var x = chart.scales.x, a = chart.chartArea, l = x.getPixelForValue(grid[section[0]]), r = x.getPixelForValue(grid[section[1]]);
    chart.ctx.save();
    chart.ctx.fillStyle = cssVar('--c-purple', 0.18);
    chart.ctx.fillRect(l, a.top, Math.max(2, r - l), a.bottom - a.top);
    chart.ctx.restore();
  } };
  var tick = { color: cssVar('--text-muted'), font: { size: 10 } };

  function chart(id, title, sets, fmt, y) {
    sets = sets.filter(function (s) { return s.values && s.values.some(function (v) { return v !== null; }); });
    if (!sets.length) { document.getElementById(id + 'Box').hidden = true; return; }
    var c = new Chart(document.getElementById(id), { type: 'line', plugins: [shade],
      data: { datasets: sets.map(function (s) {
        return Object.assign({ label: s.label, data: grid.map(function (m, k) { return { x: m, y: s.values[k] }; }), borderColor: s.colour, borderWidth: 1.5,
                               pointRadius: 0, fill: false, spanGaps: false }, s.more || {});
      }) },
      options: { animation: false, maintainAspectRatio: false, interaction: { mode: 'index', intersect: false },
        plugins: { legend: { display: id !== 'effortGap', labels: { color: cssVar('--text-soft'), boxWidth: 10 } },
                   title: { display: true, text: title, color: cssVar('--text-soft'), font: { size: 11 } },
                   tooltip: { callbacks: { title: function (it) { return metres(it[0].parsed.x) + ' ' + UNITS.dist; },
                                           label: function (it) { return fmt(it.parsed.y, it.dataset.label); } } } },
        scales: { x: { type: 'linear', min: 0, max: grid[grid.length - 1], grid: { display: false },
                       ticks: Object.assign({ maxTicksLimit: 8, callback: metres }, tick) },
                  y: Object.assign({ ticks: tick, grid: { color: cssVar('--border') } }, y || {}) } } });
    ChartLink.follow(c, function (e) { show(nearest(grid, c.scales.x.getValueForPixel(e.x)), c); }, function () { show(-1); });
    charts.push(c);
  }
  function each(key, f) {
    return efforts.map(function (e, i) { return { label: e.label, colour: colours[i], values: e[key] && e[key].map(f || function (v) { return v; }) }; });
  }
  function named(unit) { return function (v, name) { return name + ': ' + unit(v); }; }

  chart('effortGap', 'Ahead or behind (seconds)', [{ label: 'Gap', colour: cssVar('--text-soft'), values: PAGE.ahead,
    more: { fill: { target: 'origin', above: cssVar('--success', 0.3), below: cssVar('--danger', 0.3) } } }],
    function (v) { var s = Math.abs(v), t = s < 60 ? (Math.round(s * 10) / 10) + ' s' : clock(s); return s < 0.05 ? 'Level' : t + (v > 0 ? ' ahead' : ' behind'); },
    { suggestedMin: -1, suggestedMax: 1, ticks: Object.assign({ callback: function (v) { return v > 0 ? '+' + v : v; } }, tick) });

  var slow = style === 'swim' ? 0.2 : 0.5;  // slower than this on foot or swimming is standing about: no pace (services/activity_detail)
  function rate(mps) {
    if (mps === null) return null;
    if (style === 'speed') return Math.round(UNITS.toSpeed(mps) * 10) / 10;
    return mps >= slow ? Math.round(UNITS.toPace(mps, style)) : null;
  }
  // Pace: the axis stops a little past the slowest 5 %, as on the other pages, so a shuffle doesn't squash the rest
  var paces = [].concat.apply([], efforts.map(function (e) { return (e.speed || []).map(rate); })).filter(Boolean).sort(function (x, y) { return x - y; });
  if (style === 'speed') {
    chart('effortSpeed', 'Speed (' + UNITS.speed + ')', each('speed', rate), named(function (v) { return v + ' ' + UNITS.speed; }), { beginAtZero: true });
  } else {
    chart('effortSpeed', 'Pace (' + UNITS.paceLabel(style) + ')', each('speed', rate), named(function (v) { return UNITS.fmtMinSec(v) + ' ' + UNITS.paceLabel(style); }),
          { reverse: true, max: paces.length ? Math.ceil(paces[Math.floor(paces.length * 0.95)] * 1.15) : undefined,
            ticks: Object.assign({ callback: function (v) { return UNITS.fmtMinSec(v); } }, tick) });
  }
  chart('effortHr', 'Heart rate (bpm)', each('hr'), named(function (v) { return v + ' bpm'; }));
  chart('effortPower', 'Power (W)', each('power'), named(function (v) { return v + ' W'; }), { beginAtZero: true });
  if (!charts.length) document.getElementById('effortCharts').hidden = true;

  // ── One place on every chart, and on the map where each was when the first got there ──
  function show(k, except) {                // a place of the grid, or -1 to take it away
    var t = k < 0 || !efforts[0].secs ? null : efforts[0].secs[k];
    dot(0, t === null || !line ? null : line[k]);
    if (efforts[1]) {
      var j = t === null ? -1 : placeAt(efforts[1].secs, t);
      dot(1, j < 0 || !line ? null : line[j]);
    }
    charts.forEach(function (c) {
      if (c === except) return;
      ChartLink.mark(c, k < 0 ? [] : c.data.datasets.map(function (d, i) { return { datasetIndex: i, index: k }; }).filter(function (p) {
        return c.data.datasets[p.datasetIndex].data[k].y !== null;
      }));
    });
  }
  if (map && line) {
    var pending = null, on = false;
    map.on('mousemove', function (e) {      // once a frame at most
      if (pending === null) requestAnimationFrame(function () {
        var z = map.getZoom(), m = map.project(pending, z), best = -1, gap = 15 * 15;
        pending = null;
        line.forEach(function (p, k) {
          var q = map.project(p, z), d = (q.x - m.x) * (q.x - m.x) + (q.y - m.y) * (q.y - m.y);
          if (d < gap) { gap = d; best = k; }
        });
        if (best >= 0 || on) { on = best >= 0; show(best); }
      });
      pending = e.latlng;
    });
    map.on('mouseout', function () { if (on) { on = false; show(-1); } });
  }

  // ── A button in the text: shows its part of the segment, or takes it away again ──
  function press(button, i0, i1, at) {
    var off = pressed === button;
    if (pressed) pressed.setAttribute('aria-pressed', 'false');
    if (picked) { map.removeLayer(picked); picked = null; }
    pressed = off ? null : button;
    section = off || i0 === null ? null : [i0, i1];
    if (!off) {
      button.setAttribute('aria-pressed', 'true');
      if (map) {
        picked = (at ? L.circleMarker(at, { radius: 26, weight: 4, color: cssVar('--c-purple'), fill: false, interactive: false })
                     : L.polyline(line.slice(i0, i1 + 1), { color: cssVar('--c-purple'), weight: 7, interactive: false })).addTo(map);
        if (at) map.panTo(at); else map.fitBounds(picked.getBounds(), { padding: [60, 60], maxZoom: 17 });
        document.getElementById('effortMap').scrollIntoView({ block: 'nearest' });
      }
    }
    charts.forEach(function (c) { c.update('none'); });
  }
  window.showSection = function (i0, i1, button) { press(button, i0, i1, null); };
  window.showStop = function (who, n, button) {
    var s = efforts[who].stops[n], k = s.at_m === null ? null : nearest(grid, s.at_m);
    press(button, k, k, s.point);
  };
})();
