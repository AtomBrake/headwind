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

// The sports that count: Every sport, or groups and particular sports. A group ticked covers its own sports, shown ticked and fixed (a disabled
// box isn't sent: the group's key stands for them); unticking it frees them again.
function trailSportTick(box) {
  var form = box.form;
  var boxes = form.querySelectorAll('input[name=every], input[name=sports]');
  if (box.checked && box.name === 'every') {
    boxes.forEach(function (b) { if (b !== box) { b.checked = false; b.disabled = false; } });
    return;
  }
  if (box.checked) form.querySelector('input[name=every]').checked = false;
  if (box.dataset.group) {
    form.querySelectorAll('input[data-in="' + box.dataset.group + '"]').forEach(function (b) { b.checked = box.checked; b.disabled = box.checked; });
  }
}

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
