// Starting a trail challenge (templates/challenge_trail_new.html): the picked route on a map, with its start and finish
var trailMapState = null;

function trailPreview() {
  var sel = document.getElementById('trailRoute');
  if (!sel || !trailMapState) return;
  var r = trailMapState.routes[sel.value];
  trailMapState.layer.clearLayers();
  if (!r || !r.line || r.line.length < 2) return;
  L.polyline(r.line, { color: cssVar('--accent'), weight: 4 }).addTo(trailMapState.layer);
  L.circleMarker(r.line[0], { color: cssVar('--success'), fillColor: cssVar('--success'), fillOpacity: 1, radius: 6 }).addTo(trailMapState.layer);
  L.marker(r.line[r.line.length - 1], { icon: L.divIcon({ html: '<div style="font-size:18px;line-height:1;">🏁</div>', className: '', iconAnchor: [9, 18] }) })
    .addTo(trailMapState.layer);
  trailMapState.map.fitBounds(L.latLngBounds(r.line), { padding: [20, 20], maxZoom: 15 });
}

// The sports that count: static/js/sport_picker.js.

(function () {
  var el = document.getElementById('trailMap');
  var data = document.getElementById('trailNewData');
  if (!el || !data) return;
  var routes = {};
  JSON.parse(data.textContent).routes.forEach(function (r) { routes[r.id] = r; });
  var map = L.map('trailMap');
  HWMap.attach(map, { page: 'trail', base: 'satlabel' });
  trailMapState = { map: map, routes: routes, layer: L.layerGroup().addTo(map) };
  trailPreview();
})();
