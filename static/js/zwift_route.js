// The page of a Zwift route (templates/zwift_route.html): its line on the map of its world alone, as the page of a Zwift activity draws a track.
(function () {
  var PAGE = JSON.parse(document.getElementById('zwiftRouteData').textContent), world = PAGE.world;
  var map = L.map('zwiftRouteMap', { maxBounds: world.bounds, maxBoundsViscosity: 1, maxZoom: 18 });
  L.imageOverlay(world.url, world.bounds, { attribution: world.credit, interactive: false }).addTo(map);
  map.setMinZoom(map.getBoundsZoom(world.bounds));
  var line = L.polyline(PAGE.line, { color: cssVar('--accent'), weight: 4, opacity: 0.9, interactive: false }).addTo(map);
  map.fitBounds(line.getBounds(), { padding: [30, 30] });
  L.circleMarker(PAGE.line[0], { color: cssVar('--success'), fillColor: cssVar('--success'), fillOpacity: 1, radius: 7, weight: 2 })
    .addTo(map).bindTooltip('Start');
  L.marker(PAGE.line[PAGE.line.length - 1], {
    icon: L.divIcon({ html: '<div style="font-size:20px;line-height:1;">🏁</div>', className: '', iconAnchor: [4, 20] })
  }).addTo(map).bindTooltip('Finish');
})();
