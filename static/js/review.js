// To review and Recently deleted (templates/review.html, deleted.html)

// the last Garmin changes check, stored in UTC: shown in this browser's time, as on Settings → Status and logs
document.querySelectorAll('#garmin-changes [data-when]').forEach(function (el) {
  var d = new Date(el.dataset.when);
  if (isNaN(d)) return;
  var t = d.toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' });
  el.textContent = '(' + (d.toDateString() === new Date().toDateString() ? 'today ' : d.getDate() + ' ' + _MONTHS[d.getMonth()] + ' ') + t + ')';
});

// Restore all under way (Recently deleted): its count goes up as it works, and the page reloads when it's done
document.querySelectorAll('#deleted [data-poll]').forEach(function (el) {
  var out = el.querySelector('[data-progress]');
  (function poll() {
    setTimeout(function () {
      fetch(el.dataset.poll).then(function (r) { return r.json(); })
        .then(function (s) {
          if (s.state !== 'running') { location.reload(); return; }
          if (out && s.progress) out.textContent = s.progress;
          poll();
        })
        .catch(poll);
    }, 2000);
  })();
});

// Strava segments done on foot and by bike (#segment-choice): each family's line on a small map, drawn when it scrolls into view
(function () {
  var data = document.getElementById('segChoiceData');
  if (!data || typeof L === 'undefined') return;
  data = JSON.parse(data.textContent);
  function cssVar(name) { return getComputedStyle(document.documentElement).getPropertyValue(name).trim(); }
  function draw(el) {
    var lines = data.lines[el.dataset.segChoice] || [];
    var map = L.map(el, { scrollWheelZoom: false, zoomControl: false });
    map.attributionControl.setPrefix(false);
    HWMap.attach(map, { page: 'segment-choice', base: 'satlabel' });
    var bounds = null;
    for (var i = lines.length - 1; i >= 0; i--) {   // the first, the commonest family's, drawn last: on top
      if (!lines[i] || !lines[i].length) continue;
      var pl = L.polyline(lines[i], { color: cssVar(data.colours[i % data.colours.length]), weight: 3, opacity: 0.9 }).addTo(map);
      bounds = bounds ? bounds.extend(pl.getBounds()) : pl.getBounds();
    }
    if (bounds) map.fitBounds(bounds, { padding: [12, 12] });
  }
  var maps = document.querySelectorAll('[data-seg-choice]');
  if (!('IntersectionObserver' in window)) { maps.forEach(draw); return; }
  var seen = new IntersectionObserver(function (entries) {
    entries.forEach(function (e) { if (e.isIntersecting) { seen.unobserve(e.target); draw(e.target); } });
  }, { rootMargin: '200px' });
  maps.forEach(function (el) { seen.observe(el); });
})();

// --- Climbs against the map: one answer for the ticked ones (templates/review.html #terrainBatch) ---
function terrainBoxes() {
  return Array.prototype.slice.call(document.querySelectorAll('input[form="terrainBatch"][name="id"]'));
}

function terrainActivities(n) { return n.toLocaleString() + ' activit' + (n === 1 ? 'y' : 'ies'); }

function pickTerrain(on) {
  terrainBoxes().forEach(function (b) { b.checked = on; });
  countTerrain();
}

function terrainChosen() {
  var chosen = terrainBoxes().filter(function (b) { return b.checked; });
  return { all: chosen.length, stretches: chosen.filter(function (b) { return b.hasAttribute('data-stretches'); }).length };
}

function countTerrain() {
  var all = document.getElementById('terrainAll');
  if (!all) return;
  var boxes = terrainBoxes(), n = terrainChosen(), count = document.getElementById('terrainCount');
  all.checked = boxes.length > 0 && n.all === boxes.length;
  all.indeterminate = n.all > 0 && !all.checked;
  count.textContent = !n.all ? count.getAttribute('data-all') : terrainActivities(n.all) + ' selected' +
    (n.stretches === n.all ? '' : n.stretches ? ', ' + n.stretches.toLocaleString() + ' with stretches to fix' : ', none with stretches to fix');
  document.querySelectorAll('[data-terrain-how]').forEach(function (b) {
    b.disabled = b.getAttribute('data-terrain-how') === 'stretches' ? !n.stretches : !n.all;
  });
}

function askTerrain(button) {
  var n = terrainChosen(), how = button.getAttribute('data-terrain-how'), kept = ' Headwind keeps the recorded heights, thus you can go back to them on the page of each activity.';
  var ask = how === 'stretches'
    ? 'Use the ground\'s heights where the recording left the ground, on ' + terrainActivities(n.stretches) + '?' + kept +
      (n.all > n.stretches ? ' The other ' + (n.all - n.stretches).toLocaleString() + ' have no stretches to fix and stay in the list.' : '')
    : how === 'ground'
      ? 'Use the ground\'s heights for ' + terrainActivities(n.all) + '?' + kept
      : 'Keep the recorded heights for ' + terrainActivities(n.all) + '? They go from this list.';
  if (!confirm(ask)) return false;
  setTimeout(function () {                // once the form has taken the button's how: no second press while it works
    document.querySelectorAll('[data-terrain-how]').forEach(function (b) { b.disabled = true; });
    button.textContent = 'Working…';
  }, 0);
  return true;
}

countTerrain();                           // ticks the browser kept, coming back to the page
