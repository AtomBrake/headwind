// A trail challenge's map (templates/challenge_trail.html): the trail in grey, each rider's done stretches in their colour (all of them,
// widest underneath so each shows, or one picked in "Show"), its start and finish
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
  trailMapState.layer.clearLayers();
  var riders = d.riders.filter(function (r) { return !who || String(r.id) === who; });
  var n = riders.length;
  riders.slice().reverse().forEach(function (r, k) {           // the first in the table on top, the narrowest
    var weight = n > 1 ? 4 + 3 * (n - 1 - k) : 5;
    r.runs.forEach(function (run) {
      L.polyline(trailSlice(d.line, d.cum, run[0], run[1]), { color: cssVar(r.colour), weight: weight, opacity: 0.95 })
        .addTo(trailMapState.layer).bindTooltip(r.name);
    });
  });
}

(function () {
  var el = document.getElementById('trailMap');
  var data = JSON.parse(document.getElementById('trailData').textContent);
  if (!el || !data || !data.line || data.line.length < 2) { if (el) el.style.display = 'none'; return; }
  var map = L.map('trailMap');
  HWMap.attach(map, { page: 'trail', base: 'satlabel' });
  L.polyline(data.line, { color: cssVar('--c-grey'), weight: 3, opacity: 0.8 }).addTo(map);
  var first = data.line[0], last = data.line[data.line.length - 1];
  L.circleMarker(first, { color: cssVar('--success'), fillColor: cssVar('--success'), fillOpacity: 1, radius: 6 }).addTo(map).bindTooltip('Start');
  L.marker(last, { icon: L.divIcon({ html: '<div style="font-size:18px;line-height:1;">🏁</div>', className: '', iconAnchor: [9, 18] }) }).addTo(map);
  trailMapState = { map: map, data: data, layer: L.layerGroup().addTo(map) };
  map.fitBounds(L.latLngBounds(data.line), { padding: [20, 20] });
  trailDraw();
})();
