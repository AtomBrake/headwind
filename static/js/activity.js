var PAGE = JSON.parse(document.getElementById('rideData').textContent);

// ── Commute and sport ────────────────────────────────────────────
function saveCommute(box) {
  fetch('/activities/' + PAGE.id + '/commute', {
    method: 'POST',
    headers: { 'Content-Type': 'application/x-www-form-urlencoded' },
    body: 'commute=' + (box.checked ? '1' : '0')
  }).then(function(r) {
    if (r.status !== 204) { box.checked = !box.checked; return; }
    var s = document.getElementById('commuteSaved');
    s.style.display = 'inline';
    setTimeout(function() { s.style.display = 'none'; }, 1500);
  }).catch(function() { box.checked = !box.checked; });
}
function typeChanged(sel) {
  var f = sel.form, cur = f.getAttribute('data-current');
  if (!sel.value || sel.value === cur) { sel.value = cur; return; }
  var label = sel.options[sel.selectedIndex].text.toLowerCase();
  var isRide = function (s) { return !s || /ride|cycl/i.test(s); };     // as services/sports.RIDE_SQL
  var moves = isRide(sel.value) !== isRide(cur);
  if (confirm('Change this to ' + (/^[aeiou]/.test(label) ? 'an ' : 'a ') + label + '?' + (moves ? (isRide(cur) ? ' It loses its bike and its ride best efforts and segment times. Headwind calculates its calories again for the new sport.' : ' It gets your default bike, and Headwind calculates its calories again as a ride.') : ''))) f.submit();
  else sel.value = cur;
}

// ── Also recorded by another device ──────────────────────────────
// Hide puts the card away on every activity, a cookie the page reads (routes/activities.detail) so it comes without it; the ⋯ menu
// shows it again on this one, where Always show takes the cookie away.
function dupsHide(hide) {
  document.cookie = 'headwind_dups_hidden=' + (hide ? '1; max-age=31536000' : '; max-age=0') + '; path=/; SameSite=Lax';
  var card = document.getElementById('dupsCard'), always = document.getElementById('dupsAlways'), menu = document.getElementById('dupsShow');
  card.hidden = hide;
  always.hidden = !hide;                        // for when the menu brings it back
  if (menu) menu.hidden = !hide;
}
function dupsShow() {
  var card = document.getElementById('dupsCard');
  card.hidden = false;
  document.getElementById('dupsShow').hidden = true;
  document.querySelectorAll('details.more-menu[open]').forEach(function (d) { d.open = false; });
  card.scrollIntoView({ behavior: 'smooth', block: 'center' });
}

// ── Photos ───────────────────────────────────────────────────────
function openPhoto(a) {
  var d = document.getElementById('photoDialog');
  if (!d.showModal) return true;                        // no <dialog>: just open the picture
  var img = document.getElementById('photoDialogImg'), video = document.getElementById('photoDialogVideo');
  var isVideo = a.hasAttribute('data-video');           // played here, with its controls
  img.hidden = isVideo;
  if (video) video.hidden = !isVideo;
  if (isVideo) {
    img.removeAttribute('src');
    video.src = a.href;
    video.setAttribute('aria-label', a.getAttribute('data-caption') || 'Video from this activity');
  } else {
    img.src = a.href;
    img.alt = a.getAttribute('data-caption') || 'Photo from this activity';
  }
  document.getElementById('photoDialogCaption').textContent = a.getAttribute('data-caption') || '';
  d.showModal();
  if (isVideo) video.play().catch(function () {});     // a browser that won't start it unasked: its play button is there
  return false;
}
// A video stops when its dialog closes (a click outside it, or Esc)
(function () {
  var d = document.getElementById('photoDialog'), video = document.getElementById('photoDialogVideo');
  if (!d || !video) return;
  d.addEventListener('close', function () { video.pause(); video.removeAttribute('src'); video.load(); });
  sayUnplayable(video, document.getElementById('photoDialogCaption'));
})();
// A pin on the map opens the photo as its thumbnail in the grid does
function showPhoto(pid) {
  var a = document.querySelector('#photoGrid figure[data-pid="' + pid + '"] a');
  if (a) openPhoto(a);
}
// A friend's photo their Headwind doesn't give (it's off, or they've just deleted the photo or stopped sharing it): said on its tile, and no pin
function photoMissing(img) {
  var a = img.closest('a'), pid = img.closest('figure').getAttribute('data-pid');
  var tile = document.createElement('div');
  tile.className = 'photo-missing';
  tile.textContent = 'Not available now';
  a.replaceWith(tile);
  var p = _photoById(Number(pid));
  if (p) p.lat = p.lng = null;                          // the map may not be drawn yet
  if (_photoPins[pid]) { _photoLayer.removeLayer(_photoPins[pid]); delete _photoPins[pid]; }
}
function addPhotos(input) {
  if (!input.files.length) return;
  var max = function (what) { return Number(input.getAttribute('data-max-' + what)); };
  var mb = function (bytes) { return Math.floor(bytes / 1048576) + ' MB'; };
  var files = Array.from(input.files), all = files.reduce(function (sum, f) { return sum + f.size; }, 0);
  var big = files.filter(function (f) { return /^video\//.test(f.type) && f.size > max('video'); })[0];
  var why = big ? big.name + ' is too large. The maximum for a video is ' + mb(max('video')) + '.'
    : files.length > max('files') ? 'You can add ' + max('files') + ' files at one time. Select fewer files.'
    : all > max('all') - 1048576 ? 'These files are too large together. The maximum at one time is ' + mb(max('all')) + '. Select fewer files.' : '';
  if (why) { input.value = ''; alert(why); return; }    // said now, not after minutes of upload
  input.closest('label').firstChild.textContent = 'Adding…';
  input.form.submit();
}
function captionKey(e, input) {                         // Enter saves (by leaving the field), rather than submitting anything
  if (e.key === 'Enter') { e.preventDefault(); input.blur(); }
}
function savePhotoCaption(input) {
  var fig = input.closest('figure');
  fetch('/activities/' + PAGE.id + '/photos/' + fig.getAttribute('data-pid') + '/caption', {
    method: 'POST',
    headers: { 'Content-Type': 'application/x-www-form-urlencoded' },
    body: 'caption=' + encodeURIComponent(input.value)
  }).then(function(r) {
    if (r.status !== 204) { input.classList.add('is-error'); return; }
    var text = input.value.trim();
    input.value = text;
    input.classList.remove('is-error');
    fig.querySelector('a').setAttribute('data-caption', text);
    var img = fig.querySelector('img'), video = fig.querySelector('video');
    if (img) img.alt = text || 'Photo from this activity';
    if (video) video.setAttribute('aria-label', text || 'Video from this activity');
  }).catch(function() { input.classList.add('is-error'); });
}
function photoOrder(grid) {
  return Array.prototype.map.call(grid.querySelectorAll('figure[data-pid]'), function(f) { return f.getAttribute('data-pid'); });
}
function savePhotoOrder(grid) {
  var body = new URLSearchParams();
  photoOrder(grid).forEach(function(id) { body.append('id', id); });
  fetch('/activities/' + PAGE.id + '/photos/order', { method: 'POST', body: body })
    .then(function(r) { if (r.status !== 204) location.reload(); })       // added or deleted in another tab: show what's there now
    .catch(function() { location.reload(); });
}
function movePhoto(btn, step) {
  var fig = btn.closest('figure'), grid = fig.parentNode;
  var other = step < 0 ? fig.previousElementSibling : fig.nextElementSibling;
  if (!other) return;
  grid.insertBefore(fig, step < 0 ? other : other.nextSibling);
  btn.focus();
  savePhotoOrder(grid);
}
(function() {
  var grid = document.getElementById('photoGrid'), dragged = null, before = '';
  if (!PAGE.canEdit || !grid || grid.children.length < 2) return;
  grid.addEventListener('dragstart', function(e) {         // the thumbnail is the handle (a link and an image drag anyway), not the caption field
    if (!e.target.closest || !e.target.closest('a')) return;
    dragged = e.target.closest('figure');
    before = photoOrder(grid).join();
    e.dataTransfer.effectAllowed = 'move';
    dragged.style.opacity = '0.4';
  });
  grid.addEventListener('dragover', function(e) {
    if (!dragged) return;
    e.preventDefault();
    var over = e.target.closest && e.target.closest('figure');
    if (!over || over === dragged) return;
    var box = over.getBoundingClientRect();
    grid.insertBefore(dragged, e.clientX > box.left + box.width / 2 ? over.nextSibling : over);
  });
  grid.addEventListener('drop', function(e) { if (dragged) e.preventDefault(); });
  grid.addEventListener('dragend', function() {
    if (!dragged) return;
    dragged.style.opacity = '';
    dragged = null;
    if (photoOrder(grid).join() !== before) savePhotoOrder(grid);
  });
})();

// ── Photos on the map (services/photos.place): each placed one a pin of its thumbnail. 📍 on a photo in the grid places it by hand: the
// next click on the map is where it was taken, or the bar above the map takes it off.
var _photoLayer = null, _photoPins = {}, _placing = null;
function _photoById(pid) {
  return (PAGE.photos || []).filter(function (p) { return p.id === pid; })[0];
}
document.querySelectorAll('#photoGrid img[data-error]').forEach(function (img) {       // one that failed before this script was here to hear it
  if (img.complete && !img.naturalWidth) photoMissing(img);
});
function _pinPhoto(p) {
  if (_photoPins[p.id]) { _photoLayer.removeLayer(_photoPins[p.id]); delete _photoPins[p.id]; }
  if (p.lat == null || p.lng == null) return;
  var html = p.thumb ? '<div class="map-photo"><img src="' + encodeURI(p.thumb) + '" alt="">' + (p.isVideo ? '<span>▶</span>' : '') + '</div>' : '<div class="map-photo">▶</div>';
  var m = L.marker([p.lat, p.lng], { icon: L.divIcon({ className: '', html: html, iconSize: [34, 34], iconAnchor: [17, 17] }),
                                     title: p.caption || (p.isVideo ? 'Video' : 'Photo'), alt: p.caption || 'Photo from this activity', zIndexOffset: 800 });
  m.on('click', function (e) {                                       // while one is being placed, a click on a pin is on the map too
    if (_placing) _savePlace(_placing, e.latlng.lat, e.latlng.lng); else showPhoto(p.id);
  });
  m.addTo(_photoLayer);
  _photoPins[p.id] = m;
}
function _pinButton(p) {
  var b = document.querySelector('#photoGrid figure[data-pid="' + p.id + '"] .photo-pin');
  if (!b) return;
  var on = p.lat != null;
  b.classList.toggle('is-placed', on);
  b.title = on ? 'On the map: move it' : 'Place it on the map';
  b.setAttribute('aria-label', (on ? 'Move' : 'Place') + ' this ' + (p.isVideo ? 'video' : 'photo') + ' on the map');
}
function startPlacing(pid) {
  var map = window._rideMap, p = _photoById(pid), bar = document.getElementById('photoPlaceBar');
  if (!map || !p || !bar) return;
  stopPlacing();
  _placing = p;
  document.getElementById('photoPlaceText').textContent = 'Click the map at the place of ' + (p.caption ? '“' + p.caption + '”' : 'this ' + (p.isVideo ? 'video' : 'photo')) + '.';
  document.getElementById('photoUnplace').hidden = p.lat == null;
  bar.hidden = false;
  map.getContainer().classList.add('placing-photo');
  if (!map.hasLayer(_photoLayer)) map.addLayer(_photoLayer);        // switched off in the map's picker: it's wanted now
  var pin = _photoPins[pid] && _photoPins[pid].getElement();
  if (pin) pin.firstChild.classList.add('is-moving');
  map.invalidateSize();                                               // the bar took some of the card's height
  bar.scrollIntoView({ behavior: 'smooth', block: 'start' });
}
function stopPlacing() {
  var map = window._rideMap, bar = document.getElementById('photoPlaceBar');
  if (bar && !bar.hidden) { bar.hidden = true; if (map) map.invalidateSize(); }
  if (map) map.getContainer().classList.remove('placing-photo');
  document.querySelectorAll('.map-photo.is-moving').forEach(function (el) { el.classList.remove('is-moving'); });
  _placing = null;
}
function _savePlace(p, lat, lng) {
  var body = new URLSearchParams();
  if (lat != null) { body.append('lat', lat.toFixed(6)); body.append('lng', lng.toFixed(6)); }
  fetch('/activities/' + PAGE.id + '/photos/' + p.id + '/place', { method: 'POST', body: body })
    .then(function (r) { if (!r.ok) throw new Error(); return r.json(); })
    .then(function (d) {
      p.lat = d.lat; p.lng = d.lng; p.placedBy = d.placedBy;
      _pinPhoto(p);
      _pinButton(p);
      stopPlacing();
    })
    .catch(function () { document.getElementById('photoPlaceText').textContent = 'Headwind could not save that. Try again, or Cancel.'; });
}
function unplacePhoto() {
  if (_placing) _savePlace(_placing, null, null);
}
document.addEventListener('keydown', function (e) { if (e.key === 'Escape' && _placing) stopPlacing(); });

// ── Same route (routes/matched.py): the other times this way, fetched after the page; nothing when there are none
(function () {
  var slot = document.getElementById('matchedCard');
  if (!slot) return;
  fetch(PAGE.matchedUrl).then(function (r) { return r.ok ? r.text() : ''; }).then(function (html) {
    if (!html.trim()) { slot.remove(); return; }
    slot.outerHTML = html;
    var el = document.getElementById('matchedChart');
    if (!el || !window.Chart) return;
    var s = JSON.parse(el.dataset.series);
    new Chart(el, { type: 'line',
      data: { labels: s.map(function (p) { return p.d; }),
              datasets: [{ data: s.map(function (p) { return p.secs; }), borderColor: cssVar('--border-strong'), borderWidth: 1, tension: 0,
                           pointRadius: s.map(function (p) { return p.current ? 6 : 3; }),
                           pointBackgroundColor: s.map(function (p) { return p.current ? cssVar('--accent') : cssVar('--text-muted'); }),
                           pointBorderWidth: 0 }] },
      options: { animation: false, maintainAspectRatio: false,
        onClick: function (e, items) { if (items.length && !s[items[0].index].current) location.href = '/activities/' + s[items[0].index].id; },
        plugins: { legend: { display: false }, tooltip: { callbacks: {
          title: function (c) { return s[c[0].dataIndex].name || c[0].label; },
          label: function (c) { return c.label + ': ' + UNITS.fmtMinSec(c.parsed.y); } } } },
        scales: { x: { ticks: { maxTicksLimit: 6, font: { size: 10 } }, grid: { display: false } },
                  y: { ticks: { font: { size: 10 }, callback: function (v) { return UNITS.fmtMinSec(v); } },
                       title: { display: true, text: 'moving time (lower is quicker)', font: { size: 10 } } } } } });
  });
})();

(function() {
  var coords = PAGE.coords || [];
  if (!coords.length) return;
  window._rideCoords = coords;
  window._rideAlt    = PAGE.alt;
  window._rideTime   = PAGE.time;
  var map = L.map('map');
  window._rideMap = map;
  var zw = PAGE.zwiftWorld;
  if (zw) {
    // A virtual ride: drawn over its Zwift world's map alone, with no real place around or under it, and the view kept to that world
    L.imageOverlay(zw.url, zw.bounds, { attribution: zw.credit, interactive: false }).addTo(map);
    map.setMaxBounds(zw.bounds);
    map.options.maxBoundsViscosity = 1;
    map.setMinZoom(map.getBoundsZoom(zw.bounds));
    map.setMaxZoom(18);                                   // no tiles to take it from
    map.getContainer().style.background = cssVar('--card-bg');
  }
  // The track in its athlete's colour (services/whose.people: the accent for the owner's), the direction arrows with it
  var trackColour = PAGE.trackColour || '--accent';
  var line = L.polyline(coords, { color: cssVar(trackColour), weight: 3 }).addTo(map);
  map.fitBounds(line.getBounds(), { padding: [20, 20] });
  // Who it was done with (services/together.py): each one's track as beads in their colour over this one, which shows through where
  // they were together, and on its own where they went another way
  var withTracks = PAGE.withTracks || [], withLayer = null;
  if (withTracks.length) {
    withLayer = L.layerGroup();
    withTracks.forEach(function (w) {
      L.polyline(w.coords, { color: cssVar(w.colour), weight: 4, opacity: 0.95, dashArray: '1 8', lineCap: 'round', interactive: true })
        .bindTooltip(HWMap.label(w.name), { sticky: true }).addTo(withLayer);
    });
  }
  L.circleMarker(coords[0], {
    color: cssVar('--success'), fillColor: cssVar('--success'), fillOpacity: 1, radius: 7, weight: 2
  }).addTo(map).bindPopup('Start');
  L.marker(coords[coords.length - 1], {
    icon: L.divIcon({ html: '<div style="font-size:20px;line-height:1;">🏁</div>', className: '', iconAnchor: [10, 20] })
  }).addTo(map).bindPopup('Finish');

  // Distance along the track at each point, in metres: the distance stream where it matches the points, otherwise worked out from them,
  // and for a summary polyline (which cuts corners) stretched to the activity's own distance
  var dist = PAGE.dist;
  if (!dist) {
    dist = [0];
    for (var i = 1; i < coords.length; i++) dist.push(dist[i - 1] + L.latLng(coords[i - 1]).distanceTo(coords[i]));
    var total = PAGE.distance, last = dist[dist.length - 1];
    if (!PAGE.coordsFromStream && total > 0 && last > 0) dist = dist.map(function (d) { return d * total / last; });
  }
  for (var k = 1; k < dist.length; k++) if (dist[k] == null || dist[k] < dist[k - 1]) dist[k] = dist[k - 1];   // gaps, and GPS going back
  window._rideDist = dist;

  // The track in pixels at the current zoom (map.project: the same wherever the map is panned), worked out again on each zoom. The
  // direction arrows and distance markers are spaced on it, and the map's cursor is matched to it.
  var proj = null;
  window._rideProj = function () {
    var z = map.getZoom();
    if (!proj || proj.zoom !== z) {
      var pts = coords.map(function (c) { return map.project(c, z); }), len = 0;
      for (var i = 1; i < pts.length; i++) len += pts[i].distanceTo(pts[i - 1]);
      proj = { zoom: z, pts: pts, len: len };
    }
    return proj;
  };
  function view() { return map.getPixelBounds().pad(0.25); }

  // Direction arrows: a chevron every ARROW_PX of track on screen, pointing the way it went, so they stay evenly spread at any zoom.
  // Counted from the start, so they don't move when the map is dragged; only the ones in view are drawn.
  var ARROW_PX = 90, arrowLayer = L.layerGroup();
  var chevron = '<svg xmlns="http://www.w3.org/2000/svg" width="14" height="14" viewBox="0 0 14 14" fill="none" stroke-linecap="round" stroke-linejoin="round">'
              + '<path d="M4 2.5 L10 7 L4 11.5" style="stroke:var(' + trackColour + ')" stroke-width="5"/>'   // the track's colour round a light centre,
              + '<path d="M4 2.5 L10 7 L4 11.5" style="stroke:var(--on-accent)" stroke-width="2"/></svg>';  // to show on any map type
  function drawArrows() {
    arrowLayer.clearLayers();
    if (!map.hasLayer(arrowLayer)) return;
    var pr = window._rideProj(), p = pr.pts, box = view(), next = ARROW_PX / 2, run = 0, n = 0;
    for (var i = 1; i < p.length && n < 400; i++) {
      var seg = p[i].distanceTo(p[i - 1]);
      while (seg > 0 && run + seg >= next) {
        var f = (next - run) / seg, at = L.point(p[i - 1].x + (p[i].x - p[i - 1].x) * f, p[i - 1].y + (p[i].y - p[i - 1].y) * f);
        if (box.contains(at)) {
          var deg = Math.atan2(p[i].y - p[i - 1].y, p[i].x - p[i - 1].x) * 180 / Math.PI;
          L.marker(map.unproject(at, pr.zoom), { interactive: false, keyboard: false, icon: L.divIcon({ className: '', iconSize: [14, 14], iconAnchor: [7, 7],
            html: '<div class="map-chevron" style="transform:rotate(' + deg.toFixed(0) + 'deg)">' + chevron + '</div>' }) }).addTo(arrowLayer);
          n++;
        }
        next += ARROW_PX;
      }
      run += seg;
    }
  }

  // Distance markers: every mile or km in the rider's unit, or every 2, 5, 10, ... when they'd be closer than DIST_PX on screen
  var DIST_PX = 70, distLayer = L.layerGroup();
  function drawDistances() {
    distLayer.clearLayers();
    var total = dist[dist.length - 1];
    if (!map.hasLayer(distLayer) || !(total > 0)) return;
    var pr = window._rideProj(), unitPx = pr.len / total * UNITS.distM;
    var every = [1, 2, 5, 10, 20, 50, 100, 200].filter(function (n) { return n * unitPx >= DIST_PX; })[0] || 500;
    var box = view(), i = 1;
    for (var n = every; n * UNITS.distM < total; n += every) {
      var m = n * UNITS.distM;
      while (i < dist.length - 1 && dist[i] < m) i++;
      var span = dist[i] - dist[i - 1], f = span > 0 ? (m - dist[i - 1]) / span : 0;
      var at = L.point(pr.pts[i - 1].x + (pr.pts[i].x - pr.pts[i - 1].x) * f, pr.pts[i - 1].y + (pr.pts[i].y - pr.pts[i - 1].y) * f);
      if (!box.contains(at)) continue;
      L.marker(map.unproject(at, pr.zoom), { interactive: false, keyboard: false, zIndexOffset: 500,
        icon: L.divIcon({ className: '', iconSize: [0, 0], html: '<div class="map-dist">' + n + '</div>' }) }).addTo(distLayer);
    }
  }
  arrowLayer.on('add', drawArrows);
  distLayer.on('add', drawDistances);
  map.on('moveend', function () { drawArrows(); drawDistances(); });          // after a zoom too

  var windLayer = null;
  if (PAGE.windDir != null && PAGE.windKph) {
    // Wind arrows: ten along the track, all pointing the way the wind blew
    windLayer = L.layerGroup();
    var windDir = PAGE.windDir;
    var windKph = PAGE.windKph;
    var arrowDeg = (windDir + 180) % 360;
    var color = windKph < 15 ? 'var(--c-blue)' : windKph < 30 ? 'var(--c-amber)' : 'var(--danger)';
    var sw = windKph < 15 ? 16 : windKph < 30 ? 18 : 20;
    var sh = Math.round(sw * 1.4);
    var svg = '<svg xmlns="http://www.w3.org/2000/svg" width="' + sw + '" height="' + sh + '" viewBox="0 0 10 14">'
            + '<polygon points="5,0 10,14 5,10 0,14" style="fill:' + color + ';stroke:var(--card-bg)" stroke-width="1" stroke-linejoin="round"/></svg>';
    var step = Math.max(1, Math.floor(coords.length / 10));
    for (var w = step; w < coords.length - 1; w += step) {
      L.marker(coords[w], {
        icon: L.divIcon({
          html: '<div style="transform:rotate(' + arrowDeg + 'deg);transform-origin:center;opacity:1;line-height:0;pointer-events:none;filter:drop-shadow(0 0 2px var(--shadow));">' + svg + '</div>',
          className: '',
          iconSize: [sw, sh],
          iconAnchor: [sw / 2, sh / 2]
        }),
        interactive: false, zIndexOffset: 1000
      }).addTo(windLayer);
    }
  }

  // The photos placed on it, and a click on it placing one by hand (startPlacing)
  _photoLayer = L.layerGroup();                                       // on the map by HWMap.attach, unless the viewer turned it off
  (PAGE.photos || []).forEach(_pinPhoto);
  map.on('click', function (e) { if (_placing) _savePlace(_placing, e.latlng.lat, e.latlng.lng); });

  // The picker: map types (none for a Zwift ride, whose world's map is all there is) and what's drawn on the track, remembered per viewer
  HWMap.attach(map, { page: 'activity', base: 'satlabel', types: !zw, extras: (windLayer ? [
    { id: 'wind', name: 'Wind arrows', layer: windLayer, on: true },
  ] : []).concat([
    { id: 'direction', name: 'Direction arrows', layer: arrowLayer, on: true },
    { id: 'distance', name: 'Distance markers', layer: distLayer, on: false },
  ]).concat(withLayer ? [
    { id: 'with', name: withTracks.length === 1 ? withTracks[0].name + '\u2019s track' : 'Their tracks', layer: withLayer, on: true },
  ] : []).concat((PAGE.photos || []).length ? [
    { id: 'photos', name: 'Photos', layer: _photoLayer, on: true },
  ] : []) });
})();

function setWeather(v) {
  var m = document.getElementById('wxMsg');
  var body = new URLSearchParams({ condition: v });
  fetch('/activities/' + PAGE.id + '/weather', { method: 'POST', body: body })
    .then(function(r) { return r.json(); })
    .then(function(d) {
      if (d.error) { m.textContent = 'Could not save: ' + d.error; return; }
      m.textContent = d.manual ? 'Saved. You set this. Headwind does not change it.' : 'Back to automatic' + (d.condition ? ': ' + d.condition : '') + '.';
    })
    .catch(function() { m.textContent = 'Headwind did not reply.'; });
}

// ── Segment creation ─────────────────────────────────────────────
var _segState = { active: false, startIdx: 0, endIdx: null,
                  startMarker: null, endMarker: null, segLine: null, segLineGroup: null,
                  dragging: null };                 // 'start' or 'end' while that marker is held

function enterSegmentMode() {
  var coords = window._rideCoords || [];
  if (!coords.length) return;
  if (_span.btn) clearSpan();
  _segState.active = true;
  _segState.startIdx = 0;
  _segState.endIdx = coords.length - 1;
  _segState.segLineGroup = L.featureGroup();

  document.getElementById('segPanel').style.display = 'block';
  document.getElementById('segSliders').style.display = 'block';
  document.getElementById('segForm').style.display = 'none';

  var maxIdx = coords.length - 1;
  document.getElementById('segStartSlider').max = maxIdx;
  document.getElementById('segStartSlider').value = 0;
  document.getElementById('segEndSlider').max = maxIdx;
  document.getElementById('segEndSlider').value = maxIdx;

  loadFineCharts();
  updateSegmentFromSliders();
  window._rideMap.addLayer(_segState.segLineGroup);
  window._rideMap.getContainer().style.cursor = 'default';
  document.getElementById('map').scrollIntoView({ behavior: 'smooth', block: 'center' });
}

// "+ Segment" on an uplift day's run (templates/_uplift.html): the segment tool with its markers on the run's first and last points, to move
// if need be and name.
function segmentFromRun(i0, i1) {
  var coords = window._rideCoords || [];
  if (!coords.length) return;
  if (!_segState.active) enterSegmentMode();
  else document.getElementById('map').scrollIntoView({ behavior: 'smooth', block: 'center' });
  document.getElementById('segSliders').style.display = 'block';
  document.getElementById('segForm').style.display = 'none';
  document.getElementById('segEndSlider').value = Math.min(i1, coords.length - 1);
  document.getElementById('segStartSlider').value = Math.max(0, Math.min(i0, i1));
  updateSegmentFromSliders('start');
  if (_segState.segLine) window._rideMap.fitBounds(_segState.segLine.getBounds(), { padding: [30, 30] });
}

// ── A stretch of the day on the map ──────────────────────────────
// An uplift day's lift or run (templates/_uplift.html), or where a recording left the ground (templates/_check_climb.html): a button that
// draws that stretch over the track, fits the map to it and shades it on the charts beside the map. Again, or another, takes it away. In a
// table its row is lit too. Only offered when the map's points are the streams' (and, by time, the time stream's: PAGE.time), so a run's
// i0/i1 are the map's indices; a climb's t0/t1 are found by time (showClimb), a stretch in metres along the track by distance (showStretch).
var _span = { line: null, btn: null };

function timeToCoord(s) {                 // the first point at or after `s` seconds of the time stream
  var t = window._rideTime || [], lo = 0, hi = t.length - 1, mid;
  while (lo < hi) { mid = (lo + hi) >> 1; if (t[mid] < s) lo = mid + 1; else hi = mid; }
  return lo;
}

function lightRow(btn, on) {
  var row = btn.closest('tr');
  if (row) row.classList.toggle('span-on', on);
}

function clearSpan() {
  if (_span.line) window._rideMap.removeLayer(_span.line);
  if (_span.btn) { _span.btn.setAttribute('aria-pressed', 'false'); lightRow(_span.btn, false); }
  _span = { line: null, btn: null };
  _linkedCharts.forEach(function (l) { l.chart.$span = null; l.chart.update('none'); });
}

function placeSpan(l) {                   // where the stretch is on a chart, which may show only a new segment's part of the activity
  var j0 = _span.btn ? coordToChart(l.data, _span.i0) : -1, j1 = _span.btn ? coordToChart(l.data, _span.i1) : -1;
  var off = _segState.active && !l.data.mins && (_span.i1 < _segState.startIdx || _span.i0 > _segState.endIdx);
  l.chart.$span = off || j0 < 0 || j1 < 0 ? null : [j0, j1];
}

function showSpan(i0, i1, btn) {
  var map = window._rideMap, coords = window._rideCoords || [];
  if (!map || !coords.length) return;
  var again = _span.btn === btn;
  clearSpan();
  if (again) return;
  i0 = Math.max(0, Math.min(i0, coords.length - 1));
  i1 = Math.max(i0, Math.min(i1, coords.length - 1));
  var pts = coords.slice(i0, i1 + 1);
  if (pts.length < 2) pts = [coords[i0], coords[i0]];
  _span.line = L.featureGroup([
    L.polyline(pts, { color: cssVar('--card-bg'), weight: 9, opacity: 0.9, interactive: false }),
    L.polyline(pts, { color: cssVar('--c-purple'), weight: 5, opacity: 1, interactive: false }),
    L.circleMarker(pts[0], { radius: i0 === i1 ? 8 : 5, weight: 2, color: cssVar('--card-bg'), fillColor: cssVar('--c-purple'), fillOpacity: 1, interactive: false })
  ]).addTo(map);
  _span.btn = btn;
  _span.i0 = i0;
  _span.i1 = i1;
  btn.setAttribute('aria-pressed', 'true');
  lightRow(btn, true);
  _linkedCharts.forEach(function (l) {
    placeSpan(l);
    l.chart.update('none');
  });
  map.fitBounds(_span.line.getBounds(), { padding: [40, 40], maxZoom: 16 });
  document.getElementById('map').scrollIntoView({ behavior: 'smooth', block: 'center' });
}

function showClimb(t0, t1, btn) { showSpan(timeToCoord(t0), timeToCoord(t1), btn); }

function distToCoord(m) {                 // the first point at or after `m` metres along the track
  var d = window._rideDist || [], lo = 0, hi = d.length - 1, mid;
  while (lo < hi) { mid = (lo + hi) >> 1; if (d[mid] < m) lo = mid + 1; else hi = mid; }
  return lo;
}

function showStretch(d0, d1, btn) { showSpan(distToCoord(d0), distToCoord(d1), btn); }

if (window.Chart) Chart.register({ id: 'span', beforeDatasetsDraw: function (chart) {     // showSpan's stretch, shaded behind the lines
  var s = chart.$span, pts = s && chart.getDatasetMeta(0).data;
  if (!s || !pts[s[0]] || !pts[s[1]]) return;
  var a = chart.chartArea, x0 = pts[s[0]].x, x1 = pts[s[1]].x, ctx = chart.ctx;
  if (x1 - x0 < 5) { x0 = (x0 + x1) / 2 - 2.5; x1 = x0 + 5; }                             // one bad reading is still seen
  ctx.save();
  ctx.fillStyle = cssVar('--c-purple', 0.16);
  ctx.fillRect(x0, a.top, x1 - x0, a.bottom - a.top);
  ctx.restore();
} });

function adjustSegStart(delta) {
  var slider = document.getElementById('segStartSlider');
  var newVal = parseInt(slider.value) + delta;
  newVal = Math.max(0, Math.min(newVal, parseInt(slider.max)));
  slider.value = newVal;
  updateSegmentFromSliders('start');
}

function adjustSegEnd(delta) {
  var slider = document.getElementById('segEndSlider');
  var newVal = parseInt(slider.value) + delta;
  newVal = Math.max(0, Math.min(newVal, parseInt(slider.max)));
  slider.value = newVal;
  updateSegmentFromSliders('end');
}

function showSegmentForm() {
  document.getElementById('segSliders').style.display = 'none';
  document.getElementById('segForm').style.display = 'block';
  var nameInput = document.querySelector('#segForm input[name="name"]');
  if (nameInput) nameInput.focus();
}

function cancelSegment() {
  resetSegmentMode();
  document.getElementById('segPanel').style.display = 'none';
}

function resetSegmentMode() {
  var map = window._rideMap;
  if (_segState.segLineGroup && map) map.removeLayer(_segState.segLineGroup);
  _segState = { active: false, startIdx: 0, endIdx: null,
                startMarker: null, endMarker: null, segLine: null, segLineGroup: null,
                dragging: null };
  document.getElementById('segSliders').style.display = 'none';
  document.getElementById('segForm').style.display = 'none';
  if (map) map.getContainer().style.cursor = '';
  cropCharts();
}

function updateSegmentFromSliders(moved) {
  if (!_segState.active) return;
  var coords = window._rideCoords || [];
  var timeData = window._rideTime || [];
  var altData = window._rideAlt || [];

  var si = parseInt(document.getElementById('segStartSlider').value);
  var ei = parseInt(document.getElementById('segEndSlider').value);

  if (si > ei) {                        // crossed: the one being moved stops at the other, the other stays put
    if (moved === 'end') { ei = si; document.getElementById('segEndSlider').value = ei; }
    else                 { si = ei; document.getElementById('segStartSlider').value = si; }
  }
  _segState.startIdx = si;
  _segState.endIdx = ei;

  var segCoords = coords.slice(si, ei + 1);
  if (!segCoords.length) return;

  // Update markers and segment line
  if (_segState.segLineGroup) _segState.segLineGroup.clearLayers();

  // Segment line, under the markers and not clickable, so pressing a marker grabs the marker
  _segState.segLine = L.polyline(segCoords, { color: cssVar('--info'), weight: 5, opacity: 0.85, interactive: false })
    .addTo(_segState.segLineGroup);

  // Start marker
  _segState.startMarker = L.circleMarker(coords[si], {
    color: cssVar('--success'), fillColor: cssVar('--success'), fillOpacity: 1, radius: 10, weight: 2
  }).addTo(_segState.segLineGroup);
  _segState.startMarker.on('mousedown', function(e) { startSegDrag('start', e); });

  // End marker
  _segState.endMarker = L.circleMarker(coords[ei], {
    color: cssVar('--danger'), fillColor: cssVar('--danger'), fillOpacity: 1, radius: 10, weight: 2
  }).addTo(_segState.segLineGroup);
  _segState.endMarker.on('mousedown', function(e) { startSegDrag('end', e); });

  // Calculate distance
  var dist = 0;
  for (var i = si; i < ei; i++) {
    var R = 6371000;
    var lat1 = coords[i][0]*Math.PI/180, lat2 = coords[i+1][0]*Math.PI/180;
    var dlat = (coords[i+1][0]-coords[i][0])*Math.PI/180;
    var dlng = (coords[i+1][1]-coords[i][1])*Math.PI/180;
    var a = Math.sin(dlat/2)*Math.sin(dlat/2) + Math.cos(lat1)*Math.cos(lat2)*Math.sin(dlng/2)*Math.sin(dlng/2);
    dist += 2*R*Math.atan2(Math.sqrt(a), Math.sqrt(1-a));
  }
  var distMi = UNITS.toDist(dist);              // in the rider's unit, despite the name

  // Calculate elevation gain
  var elevGain = 0;
  if (altData.length === coords.length) {
    for (var k = si; k < ei; k++) {
      var dElev = altData[k + 1] - altData[k];
      if (dElev > 0) elevGain += dElev;
    }
  }

  // Update display
  var startDistMi = 0;
  for (var i = 0; i < si; i++) {
    var R = 6371000;
    var lat1 = coords[i][0]*Math.PI/180, lat2 = coords[i+1][0]*Math.PI/180;
    var dlat = (coords[i+1][0]-coords[i][0])*Math.PI/180;
    var dlng = (coords[i+1][1]-coords[i][1])*Math.PI/180;
    var a = Math.sin(dlat/2)*Math.sin(dlat/2) + Math.cos(lat1)*Math.cos(lat2)*Math.sin(dlng/2)*Math.sin(dlng/2);
    startDistMi += UNITS.toDist(2*R*Math.atan2(Math.sqrt(a), Math.sqrt(1-a)));
  }
  var endDistMi = startDistMi + distMi;

  document.getElementById('segStartDist').textContent = startDistMi.toFixed(1);
  document.getElementById('segEndDist').textContent = endDistMi.toFixed(1);
  document.getElementById('segLength').textContent = distMi.toFixed(2);
  document.getElementById('segElevation').textContent = Math.round(UNITS.toElev(elevGain));

  if (timeData[si] !== undefined) {
    document.getElementById('segStartTime').textContent = Math.round(timeData[si]/60) + 'm in';
  }
  if (timeData[ei] !== undefined) {
    document.getElementById('segEndTime').textContent = Math.round(timeData[ei]/60) + 'm in';
  }

  // Update hidden form values
  document.getElementById('segStartLat').value = coords[si][0];
  document.getElementById('segStartLng').value = coords[si][1];
  document.getElementById('segEndLat').value = coords[ei][0];
  document.getElementById('segEndLng').value = coords[ei][1];
  document.getElementById('segDistM').value = Math.round(dist);
  document.getElementById('segElevGainM').value = Math.round(elevGain);
  document.getElementById('segPolyline').value = JSON.stringify(segCoords);

  cropCharts();
  if (moved) keepInView(coords[moved === 'end' ? ei : si]);
}

// The marker that moves stays on the map: the map moves only when the marker gets to its edge, at the same zoom. A smaller margin while the
// marker is dragged, or the map would move away under the cursor.
function keepInView(point) {
  var pad = _segState.dragging ? 15 : 40;
  window._rideMap.panInside(point, { padding: [pad, pad], animate: false });
}

// Holding a marker drags it, not the map, until the button comes up anywhere on the page.
function startSegDrag(which, e) {
  _segState.dragging = which;
  window._rideMap.dragging.disable();
  L.DomEvent.preventDefault(e.originalEvent);
}

// The route point under the cursor for the marker being dragged. Only the part of the route that keeps the start before the end is
// searched, and where a loop or an out-and-back passes under the cursor more than once, the pass nearest the marker's current place
// along the route wins, so the marker stays on the pass it is on.
function segSnapIdx(latlng, which) {
  var map = window._rideMap, coords = window._rideCoords || [];
  var lo = which === 'end' ? _segState.startIdx : 0;
  var hi = which === 'start' ? _segState.endIdx : coords.length - 1;
  var cur = which === 'start' ? _segState.startIdx : _segState.endIdx;
  var p = map.latLngToContainerPoint(latlng), d = [], nearest = Infinity;
  for (var i = lo; i <= hi; i++) {
    d[i - lo] = p.distanceTo(map.latLngToContainerPoint(coords[i]));
    if (d[i - lo] < nearest) nearest = d[i - lo];
  }
  var tol = nearest + 15, pick = cur, pickGap = Infinity, runBest = -1;     // pixels
  for (var j = lo; j <= hi + 1; j++) {
    if (j <= hi && d[j - lo] <= tol) {
      if (runBest < 0 || d[j - lo] < d[runBest - lo]) runBest = j;
    } else if (runBest >= 0) {                                               // one pass under the cursor ends here
      if (Math.abs(runBest - cur) < pickGap) { pickGap = Math.abs(runBest - cur); pick = runBest; }
      runBest = -1;
    }
  }
  return pick;
}

(function() {
  var map = window._rideMap;
  if (!map) return;

  map.on('mousemove', function(e) {
    if (!_segState.active || !_segState.dragging) return;
    var which = _segState.dragging;
    document.getElementById(which === 'start' ? 'segStartSlider' : 'segEndSlider').value = segSnapIdx(e.latlng, which);
    updateSegmentFromSliders(which);
  });

  document.addEventListener('mouseup', function() {
    if (!_segState.dragging) return;
    _segState.dragging = null;
    map.dragging.enable();
    if (_segState.active) {
      document.getElementById('segForm').style.display = 'block';
    }
  });
})();

// ── Charts and the map ───────────────────────────────────────────
// Hovering a chart shows that point on every other chart (chartToChart), and puts a dot on the map where it is. The map's cursor on the track
// shows on every chart too. An activity with no track has the charts alone. A chart point's idx is
// its place in the streams, the same as the map's points when they're the latlng stream; on a track drawn from the summary polyline the
// spot is matched by how far along the activity it is instead (by distance, else time, else idx). Either way it doesn't matter which
// x-axis the charts are drawn against. A chart against minutes (the phone sensors: data.mins) is matched by the time at each point,
// and isn't linked to what has no times; a minute outside the chart, or the track, has no spot.
var _linkedCharts = [], _hoverDot = null, COORDS_FROM_STREAM = PAGE.coordsFromStream;

function chartAlong(data, j) {            // how far along the activity a chart point is, 0 to 1
  if (data.full) return chartAlong(data.full, data.at[j]);     // a part of the activity (cropSeries)
  var xs = data.dist || data.secs || data.idx, last = xs[xs.length - 1];
  return last > 0 && xs[j] != null ? xs[j] / last : 0;
}

function chartToCoord(data, j) {
  var coords = window._rideCoords, dist = window._rideDist, time = window._rideTime, lo, hi, mid;
  if (!coords || !coords.length || (data.mins && !time)) return null;
  if (data.mins) {
    var s = data.mins[j] * 60;
    lo = 0; hi = time.length - 1;
    if (s < time[0] || s > time[hi]) return null;
    while (lo < hi) { mid = (lo + hi) >> 1; if (time[mid] < s) lo = mid + 1; else hi = mid; }
    return lo;
  }
  if (COORDS_FROM_STREAM) return Math.min(data.idx[j], coords.length - 1);
  var m = chartAlong(data, j) * dist[dist.length - 1];
  lo = 0; hi = dist.length - 1;
  while (lo < hi) { mid = (lo + hi) >> 1; if (dist[mid] < m) lo = mid + 1; else hi = mid; }
  return lo;
}

function coordToChart(data, ci) {
  var best = 0, gap = Infinity, k;
  if (data.mins) {
    if (!window._rideTime) return -1;
    var mins = data.mins, at = window._rideTime[ci] / 60;
    if (at < mins[0] || at > mins[mins.length - 1]) return -1;
    for (k = 0; k < mins.length; k++) if (Math.abs(mins[k] - at) < gap) { gap = Math.abs(mins[k] - at); best = k; }
    return best;
  }
  if (COORDS_FROM_STREAM) {                // idx is in order: the last point at or before ci, or the next if that's nearer
    var idx = data.idx, lo = 0, hi = idx.length - 1, mid;
    while (lo < hi) { mid = (lo + hi + 1) >> 1; if (idx[mid] <= ci) lo = mid; else hi = mid - 1; }
    return lo + 1 < idx.length && idx[lo + 1] - ci < ci - idx[lo] ? lo + 1 : lo;
  }
  var dist = window._rideDist, f = dist[ci] / (dist[dist.length - 1] || 1);
  for (k = 0; k < data.idx.length; k++) {
    var g = Math.abs(chartAlong(data, k) - f);
    if (g < gap) { gap = g; best = k; }
  }
  return best;
}

function chartToChart(from, j, to) {      // the point of one chart's data nearest to a point of another's, or -1
  var byTime = from.mins || to.mins, best = -1, gap = Infinity, first = null, last = null, n = 0;
  var value = function (data, k) {
    if (!byTime) return data.idx[k];
    return data.mins ? data.mins[k] * 60 : data.secs ? data.secs[k] : null;
  };
  var v = value(from, j), count = (to.mins || to.idx).length;
  if (v == null) return -1;
  for (var k = 0; k < count; k++) {
    var w = value(to, k);
    if (w == null) continue;
    if (first === null) first = w;
    last = w;
    n++;
    if (Math.abs(w - v) < gap) { gap = Math.abs(w - v); best = k; }
  }
  // Past either end there's no point. The ends of two charts can be a step apart, as each has only some of the points.
  var step = n > 1 ? (last - first) / (n - 1) : 0;
  return best < 0 || v < first - step || v > last + step ? -1 : best;
}

function markChart(l, j) {                // point j on each line of a chart, or -1 for none
  ChartLink.mark(l.chart, j < 0 ? [] : l.chart.data.datasets.map(function (d, k) { return { datasetIndex: k, index: j }; }));
}

function clearPoint() {                   // off the map and every chart
  showOnMap(null);
  _linkedCharts.forEach(function (l) { markChart(l, -1); });
}

function showOnMap(ci) {                  // a point of the track, or null to take the dot away
  var map = window._rideMap;
  if (!map) return;
  if (ci == null) { if (_hoverDot) { map.removeLayer(_hoverDot); _hoverDot = null; } return; }
  var c = window._rideCoords[ci];
  if (_hoverDot) _hoverDot.setLatLng(c);
  else _hoverDot = L.circleMarker(c, { radius: 7, weight: 2, color: cssVar('--card-bg'), fillColor: cssVar('--c-yellow'), fillOpacity: 1, interactive: false }).addTo(map);
}

function linkChart(chart, data) {
  var link = { chart: chart, data: data };           // data changes with the part of the activity the chart shows (drawAxisCharts)
  _linkedCharts.push(link);
  chart.options.interaction = { mode: 'index', intersect: false };
  ChartLink.follow(chart, function (e, active) {
    if (!active.length) return clearPoint();
    var j = active[0].index;
    showOnMap(chartToCoord(link.data, j));
    _linkedCharts.forEach(function (l) { if (l !== link) markChart(l, chartToChart(link.data, j, l.data)); });
  }, clearPoint);
  chart.update('none');
  return link;
}

(function () {
  var map = window._rideMap, shown = false, pending = null;
  if (!map) return;
  function clearCharts() {
    if (!shown) return;
    shown = false;
    clearPoint();
  }
  // The point of the track under the cursor (within 15 px of the line), or -1. Not while a segment is being made: that has the map's cursor.
  function under(latlng) {
    var pr = window._rideProj(), p = pr.pts, m = map.project(latlng, pr.zoom), best = -1, gap = 15 * 15;
    if (p.length === 1) return m.distanceTo(p[0]) <= 15 ? 0 : -1;
    for (var i = 1; i < p.length; i++) {
      var ax = p[i - 1].x, ay = p[i - 1].y, dx = p[i].x - ax, dy = p[i].y - ay, l2 = dx * dx + dy * dy;
      var t = l2 ? Math.max(0, Math.min(1, ((m.x - ax) * dx + (m.y - ay) * dy) / l2)) : 0;
      var ex = ax + t * dx - m.x, ey = ay + t * dy - m.y, d = ex * ex + ey * ey;
      if (d < gap) { gap = d; best = t < 0.5 ? i - 1 : i; }
    }
    return best;
  }
  function at(latlng) {
    var ci = _segState.active || !_linkedCharts.length ? -1 : under(latlng);
    if (ci < 0) return clearCharts();
    shown = true;
    showOnMap(ci);
    _linkedCharts.forEach(function (l) { markChart(l, coordToChart(l.data, ci)); });
  }
  map.on('mousemove', function (e) {            // once a frame at most
    if (pending === null) requestAnimationFrame(function () { var ll = pending; pending = null; at(ll); });
    pending = e.latlng;
  });
  map.on('mouseout', clearCharts);
})();

// ── The charts' x-axis: distance or time ─────────────────────────
// Every chart of the activity's streams is drawn against distance or against time (PAGE.chartAxes: what it has, the first the default),
// switched together by the Distance / Time buttons above them and remembered in localStorage. The x scale is linear, so the ticks fall on
// round figures. Against time, a stop the device paused over (PAGE.pauses) is a gap; against distance it takes no room.
var CHART_AXES = PAGE.chartAxes || [], _axisCharts = [], AXIS_KEY = 'headwind.activity.chartAxis', _chartAxis;
var X_TICKS = 8;

function chartAxis() {
  var saved = null;
  try { saved = localStorage.getItem(AXIS_KEY); } catch (e) {}
  return CHART_AXES.indexOf(saved) >= 0 ? saved : (CHART_AXES[0] || 'index');
}

function hmm(s, secs) {                   // 3725 -> 1:02, or 1:02:05 with secs
  s = Math.round(s);
  var h = Math.floor(s / 3600), m = Math.floor(s % 3600 / 60);
  return h + ':' + String(m).padStart(2, '0') + (secs ? ':' + String(s % 60).padStart(2, '0') : '');
}

function chartXs(series, axis) {
  return (axis === 'time' ? series.secs : axis === 'distance' ? series.dist : null) || series.idx;
}

function chartPoints(series, axis, values) {
  var xs = chartXs(series, axis);
  return values.map(function (v, k) { return { x: xs[k], y: v }; });
}

function chartLast(series, axis) {        // the far end of the axis
  var xs = chartXs(series, axis);
  for (var k = xs.length - 1; k >= 0; k--) if (xs[k] != null) return xs[k];
  return 0;
}

function chartFirst(series, axis) {       // the near end: 0, or where a part of the activity (cropSeries) starts
  var xs = chartXs(series, axis);
  if (series.full) for (var k = 0; k < xs.length; k++) if (xs[k] != null) return xs[k];
  return 0;
}

function chartXScale(axis, series) {
  var min = chartFirst(series, axis), max = chartLast(series, axis);
  if (series.full && max <= min) max = min + (axis === 'distance' ? 0.01 : 1);           // both markers on one spot
  var ticks = { color: cssVar('--text-muted'), font: { size: 10 }, maxTicksLimit: X_TICKS, maxRotation: 0, includeBounds: false };   // no tick at an odd end
  var scale = { type: 'linear', min: min, max: max || undefined, ticks: ticks, grid: { display: false } };
  if (axis === 'time') {                  // whole minutes and hours, as h:mm (h:mm:ss for a part of a few minutes)
    var steps = (series.full ? [5, 10, 15, 30] : []).concat([60, 120, 300, 600, 900, 1200, 1800, 3600, 7200, 10800, 21600, 43200, 86400]), step = steps[steps.length - 1];
    for (var k = 0; k < steps.length; k++) if ((max - min) / steps[k] <= X_TICKS - 1) { step = steps[k]; break; }
    ticks.callback = function (v) { return hmm(v, step < 60); };
    // Made here: given a stepSize, Chart.js stretches it to fit the range whenever that's within stepSize / 1000 steps of whole,
    // which in seconds is nearly always (a 4:57 ride got a tick every 0:59)
    scale.afterBuildTicks = function (sc) { sc.ticks = []; for (var v = Math.ceil(min / step) * step; v <= max; v += step) sc.ticks.push({ value: v }); };
  } else if (axis === 'distance') {
    ticks.callback = function (v) { return +v.toFixed(3); };
  } else {
    ticks.display = false;
  }
  return scale;
}

function chartTitle(series, j) {          // the tooltip's heading: how far, and how long, at this point
  var out = [];
  if (series.dist && series.dist[j] != null) out.push(series.dist[j].toFixed(2) + ' ' + UNITS.dist);
  if (series.secs && series.secs[j] != null) out.push(hmm(series.secs[j], true));
  return out.join(' · ');
}

function inPause(a, b) {                  // is there a stop between these two times?
  if (a == null || b == null) return false;
  for (var k = 0; k < (PAGE.pauses || []).length; k++) if (PAGE.pauses[k][0] >= a && PAGE.pauses[k][1] <= b) return true;
  return false;
}

function pauseSegment(c, k) {             // Chart.js segment styles: nothing drawn across a stop, against time
  var hide = function (ctx) {
    var series = c.shown[k].series;
    return _chartAxis === 'time' && series.secs && inPause(series.secs[ctx.p0DataIndex], series.secs[ctx.p1DataIndex]) ? 'transparent' : undefined;
  };
  return { borderColor: hide, backgroundColor: hide };
}

// A chart drawn from the activity's series (each dataset's series and the values it plots), redrawn when the axis changes.
function axisChart(id, sets, options) {
  var axis = _chartAxis, c = { sets: sets, shown: sets };      // shown: the sets, or their part in a new segment (cropCharts)
  options.scales.x = chartXScale(axis, sets[0].series);
  options.plugins.tooltip.callbacks = Object.assign({ title: function (ctx) { return chartTitle(c.shown[ctx[0].datasetIndex].series, ctx[0].dataIndex); } },
                                                    options.plugins.tooltip.callbacks || {});
  c.chart = new Chart(document.getElementById(id), {
    type: 'line',
    data: { datasets: sets.map(function (s, k) {
      return Object.assign({ data: chartPoints(s.series, axis, s.values), pointRadius: 0, borderWidth: 1.5, segment: pauseSegment(c, k) }, s.style);
    }) },
    options: Object.assign({ animation: false, maintainAspectRatio: false }, options)
  });
  _axisCharts.push(c);
  c.link = linkChart(c.chart, sets[0].series);
}

function drawAxisCharts() {               // the charts again, against the axis chosen and for the part of the activity they show
  _axisCharts.forEach(function (c) {
    c.chart.data.datasets.forEach(function (d, k) { d.data = chartPoints(c.shown[k].series, _chartAxis, c.shown[k].values); });
    c.chart.options.scales.x = chartXScale(_chartAxis, c.shown[0].series);
    if (c.link) { c.link.data = c.shown[0].series; placeSpan(c.link); }
    c.chart.update('none');
  });
}

// ── The charts of a new segment ──────────────────────────────────
// While a segment is made, the charts show only the part between its markers, and follow them as they move. The page's own series have too
// few points for a short part, so every point is loaded when the tool opens (routes/activities.chart_detail); until then, and if that
// fails, the part comes from the page's.
var CROP_POINTS = 400, _fine = null, _fineAsked = false, _cropDue = false;

function loadFineCharts() {
  if (_fineAsked || !_axisCharts.length) return;
  _fineAsked = true;
  fetch('/activities/' + encodeURIComponent(PAGE.id) + '/charts').then(function (r) { if (!r.ok) throw new Error(r.status); return r.json(); }).then(function (d) {
    _fine = {};
    Object.keys(d.charts).forEach(function (name) {
      var values = d.charts[name];
      _fine[name] = { idx: values.map(function (v, i) { return i; }), dist: d.dist, secs: d.secs, values: values };
    });
    cropCharts();
  }).catch(function () { _fineAsked = false; });       // asked again the next time the tool opens
}

// The part of a series between two points of the track, in at most about CROP_POINTS points. The points kept between the ends are multiples
// of the step, so the line stays still while an end moves. `full` and `at`: the series it's from and each point's place in it.
function cropSeries(series, values, i0, i1) {
  var n = series.idx.length, lo = 0, hi = n - 1, k, at = [];
  var dist = window._rideDist, all = dist[dist.length - 1] || 1;
  var pos = function (j) { return COORDS_FROM_STREAM ? series.idx[j] : chartAlong(series, j); };
  var from = COORDS_FROM_STREAM ? i0 : dist[i0] / all, to = COORDS_FROM_STREAM ? i1 : dist[i1] / all;
  for (k = 0; k < n && pos(k) <= from; k++) lo = k;
  for (k = lo; k < n; k++) if (pos(k) >= to) { hi = k; break; }
  var step = Math.max(1, Math.ceil((hi - lo) / CROP_POINTS));
  at.push(lo);
  for (k = (Math.floor(lo / step) + 1) * step; k < hi; k += step) at.push(k);
  if (hi > lo) at.push(hi);
  var pick = function (list) { return list && at.map(function (j) { return list[j] === undefined ? null : list[j]; }); };
  return { series: { idx: pick(series.idx), dist: pick(series.dist), secs: pick(series.secs), full: series, at: at }, values: pick(values) };
}

function cropCharts() {                   // once a frame at most: a marker that's dragged moves more often than that
  if (_cropDue) return;
  _cropDue = true;
  requestAnimationFrame(function () {
    _cropDue = false;
    var i0 = _segState.startIdx, i1 = _segState.endIdx;
    var part = _segState.active && (i0 > 0 || i1 < window._rideCoords.length - 1);
    _axisCharts.forEach(function (c) {
      c.chart.setActiveElements([]);                  // a point that was pointed at may not be there any more
      c.chart.tooltip.setActiveElements([], { x: 0, y: 0 });
      c.shown = !part ? c.sets : c.sets.map(function (s) {
        var fine = _fine && _fine[s.name];
        return fine ? cropSeries(fine, s.fit ? fine.values.map(s.fit) : fine.values, i0, i1) : cropSeries(s.series, s.values, i0, i1);
      });
    });
    drawAxisCharts();
  });
}

function setChartAxis(axis) {
  if (CHART_AXES.indexOf(axis) < 0) return;
  try { localStorage.setItem(AXIS_KEY, axis); } catch (e) {}
  _chartAxis = axis;
  showChartAxis(axis);
  drawAxisCharts();
}

function showChartAxis(axis) {
  document.querySelectorAll('#chartAxis .seg-btn').forEach(function (b) {
    var on = b.getAttribute('data-axis') === axis;
    b.classList.toggle('active', on);
    b.setAttribute('aria-pressed', on ? 'true' : 'false');
  });
}

function yScale(extra) {
  return Object.assign({ ticks: { color: cssVar('--text-muted'), font: { size: 10 } }, grid: { color: cssVar('--border') } }, extra || {});
}

// The ground's heights under the recording's, dashed, while a climb the map disagrees with waits for an answer (PAGE.charts.ground)
function groundSet(ground, axisId) {
  var style = { label: 'Ground (' + UNITS.elev + ')', borderColor: cssVar('--c-purple'), borderDash: [5, 4], fill: false };
  if (axisId) style.yAxisID = axisId;
  return { name: 'ground', series: ground, values: ground.values, style: style };
}

function makeElevGroundChart(id, elevData, ground) {
  axisChart(id, [
    { name: 'elevation', series: elevData, values: elevData.values, style: { label: 'Recorded (' + UNITS.elev + ')', borderColor: cssVar('--success'), fill: true,
      backgroundColor: cssVar('--success', 0.08) } },
    groundSet(ground)
  ], {
    plugins: { legend: { display: false }, tooltip: { mode: 'index', intersect: false } },
    scales: { y: yScale() }
  });
}

function makeChart(id, name, data, colour) {     // name: its key in PAGE.charts. colour: a variable from style.css, e.g. '--success'
  axisChart(id, [{ name: name, series: data, values: data.values,
                   style: { borderColor: cssVar(colour), fill: true, backgroundColor: cssVar(colour, 0.08) } }], {
    plugins: { legend: { display: false }, tooltip: { mode: 'index', intersect: false } },
    scales: { y: yScale() }
  });
}

// The heights that the Watch recorded in more than one way (services/altitudes.py), one line each
function makeHeightsChart(heights) {
  var sets = [['gps', 'GPS', '--success'], ['altimeter', 'Altimeter', '--danger'], ['pressure', 'Air pressure', '--c-purple']]
    .filter(function (s) { return heights[s[0]]; })
    .map(function (s) {
      return { name: 'heights-' + s[0], series: heights[s[0]], values: heights[s[0]].values,
               style: { label: s[1] + ' (' + UNITS.elev + ')', borderColor: cssVar(s[2]), fill: false } };
    });
  axisChart('heightsChart', sets, {
    plugins: { legend: { display: false }, tooltip: { mode: 'index', intersect: false } },
    scales: { y: yScale() }
  });
}

// Pace in seconds per mile / km / 100 m: faster at the top, minutes and seconds on the axis. A gap is a stop.
function makePaceChart(id, data, colour) {
  var mmss = function (v) { v = Math.round(v); return Math.floor(v / 60) + ':' + String(v % 60).padStart(2, '0'); };
  var vals = data.values.filter(function (v) { return v; }).sort(function (a, b) { return a - b; });
  var cap = vals.length ? vals[Math.floor(vals.length * 0.95)] * 1.15 : null;      // a slow shuffle at a junction shouldn't squash the rest
  var fit = function (v) { return v && cap && v > cap ? cap : v; };
  axisChart(id, [{ name: 'pace', series: data, values: data.values.map(fit), fit: fit,
                   style: { borderColor: cssVar(colour), fill: false, spanGaps: false } }], {
    plugins: { legend: { display: false }, tooltip: { mode: 'index', intersect: false, callbacks: { label: function (ctx) { return mmss(ctx.parsed.y); } } } },
    scales: { y: yScale({ reverse: true, ticks: { color: cssVar('--text-muted'), font: { size: 10 }, callback: mmss } }) }
  });
}

function makeElevHrChart(id, elevData, hrData, ground) {
  axisChart(id, [
    { name: 'elevation', series: elevData, values: elevData.values, style: { label: 'Elev (' + UNITS.elev + ')', borderColor: cssVar('--success'), fill: true,
      backgroundColor: cssVar('--success', 0.08), yAxisID: 'yElev' } },
    { name: 'heartrate', series: hrData, values: hrData.values, style: { label: 'HR (bpm)', borderColor: cssVar('--danger'), fill: false, yAxisID: 'yHr' } }
  ].concat(ground ? [groundSet(ground, 'yElev')] : []), {
    plugins: {
      legend: { display: false },     // the card's title names each line in its colour (templates/activity.html): a legend took the plot's height
      tooltip: { mode: 'index', intersect: false }
    },
    scales: {
      yElev: { position: 'left',  ticks: { color: cssVar('--success'), font: { size: 10 } }, grid: { color: cssVar('--border') } },
      yHr:   { position: 'right', ticks: { color: cssVar('--danger'),  font: { size: 10 } }, grid: { drawOnChartArea: false } }
    }
  });
}

(function () {
  var c = PAGE.charts;           // each a series or null (routes/activities.py)
  _chartAxis = chartAxis();
  showChartAxis(_chartAxis);
  if (c.elevation && c.heartrate) makeElevHrChart('elevChart', c.elevation, c.heartrate, c.ground);
  else if (c.elevation && c.ground) makeElevGroundChart('elevChart', c.elevation, c.ground);
  else if (c.elevation) makeChart('elevChart', 'elevation', c.elevation, '--success');
  if (c.speed) makeChart('speedChart', 'speed', c.speed, '--c-sky');
  if (c.pace) makePaceChart('paceChart', c.pace, '--c-sky');
  if (c.heartrate && !c.elevation) makeChart('hrChart', 'heartrate', c.heartrate, '--danger');
  if (c.power) makeChart('powerChart', 'power', c.power, '--accent');
  if (c.cadence) makeChart('cadenceChart', 'cadence', c.cadence, '--c-purple');
  if (PAGE.heights) makeHeightsChart(PAGE.heights);
})();

(function() {
  if (!PAGE.sensors) return;
  var s = PAGE.sensors.series;
  function line(id, vals, color, label, unit) {
    var el = document.getElementById(id); if (!el) return;
    linkChart(new Chart(el, { type: 'line',
      data: { labels: s.min, datasets: [{ data: vals, borderColor: color, borderWidth: 1.3, pointRadius: 0, fill: false, tension: 0.25 }] },
      options: { animation: false, maintainAspectRatio: false, spanGaps: true,
        plugins: { legend: { display: false }, title: { display: true, text: label, color: cssVar('--text-soft'), font: { size: 11 } },
          tooltip: { mode: 'index', intersect: false, callbacks: { title: c => Math.round(c[0].label) + ' min', label: c => c.parsed.y + ' ' + unit } } },
        scales: { x: { ticks: { color: cssVar('--text-muted'), font: { size: 10 }, maxTicksLimit: 8, callback: function(v) { return Math.round(this.getLabelForValue(v)) + 'm'; } }, grid: { display: false } },
                  y: { ticks: { color: cssVar('--text-muted'), font: { size: 10 } }, grid: { color: cssVar('--border') } } } } }), { mins: s.min });
  }
  line('roughChart', s.rough, cssVar('--c-amber'), 'Roughness', 'm/s²');
  // the route itself, coloured by how rough it was (this ride's own smooth-to-rough scale)
  var tr = PAGE.sensors.track, m = window._rideMap;
  if (m && tr.length > 5 && !PAGE.sensors.pocket) {        // a pocket mostly measures the rider, so no road colouring
    var vals = tr.map(function(p) { return p[2]; }).sort(function(a, b) { return a - b; });
    var q = function(f) { return vals[Math.floor(f * (vals.length - 1))]; }, br = [q(0.25), q(0.5), q(0.8), q(0.95)];
    var cols = [cssVar('--c-green'), cssVar('--c-lime'), cssVar('--c-amber'), cssVar('--c-orange'), cssVar('--danger')];
    for (var i = 1; i < tr.length; i++) {
      var r = tr[i][2], c = cols[cols.length - 1];
      for (var k = 0; k < br.length; k++) { if (r < br[k]) { c = cols[k]; break; } }
      L.polyline([[tr[i - 1][0], tr[i - 1][1]], [tr[i][0], tr[i][1]]], { color: c, weight: 6, opacity: 0.9 }).addTo(m);
    }
  }
  if (document.getElementById('cadChart')) line('cadChart', s.cad, cssVar('--c-violet'), 'Cadence (estimated rpm)', 'rpm');
  line('baroChart', s.alt, cssVar('--c-sky'), 'Barometric altitude (m, relative)', 'm');
})();

(function() {
  var deg = PAGE.windDir;
  if (deg == null) return;
  var dirs = ['N','NE','E','SE','S','SW','W','NW'];
  var el = document.getElementById('wdCompass');
  if (el) el.textContent = dirs[Math.round(deg / 45) % 8];
})();

function scanSegments(rid) {
  var btn = document.getElementById('scanBtn');
  var res = document.getElementById('scanResult');
  btn.disabled = true;
  res.style.display = 'none';
  fetch('/activities/' + rid + '/scan', { method: 'POST' })
    .then(function(r) { return r.json(); })
    .then(function(d) {
      res.textContent = d.matched + ' effort' + (d.matched === 1 ? '' : 's') + ' found';
      res.style.display = 'inline';
      btn.disabled = false;
      if (d.matched > 0) setTimeout(function() { location.reload(); }, 800);
    });
}

function saveNotes(rid) {
  var text = document.getElementById('rideNotes').value;
  var saved = document.getElementById('notesSaved');
  fetch('/activities/' + rid + '/notes', {
    method: 'POST',
    headers: { 'Content-Type': 'application/x-www-form-urlencoded' },
    body: 'notes=' + encodeURIComponent(text)
  }).then(function(r) {
    if (r.status === 204) {
      saved.style.display = 'inline';
      setTimeout(function() { saved.style.display = 'none'; }, 2000);
    }
  });
}

// Race these (the segment table's ticks, routes/activities.detail's race_ticks): the ticked segments to the race picker, in the order done
// (data-order), which picks them in that order
function raceTicked() {
  return Array.prototype.slice.call(document.querySelectorAll('.race-tick:checked'))
    .sort(function (a, b) { return Number(a.dataset.order) - Number(b.dataset.order); });
}

function raceTicks() {
  var btn = document.getElementById('raceThese'), hint = document.getElementById('raceTheseHint');
  var n = raceTicked().length, max = Number(btn.dataset.max);
  if (!hint.dataset.idle) hint.dataset.idle = hint.textContent;
  btn.disabled = !n || n > max;
  btn.textContent = n ? '🏁 Race these ' + n : '🏁 Race these';
  hint.textContent = n > max ? 'A race has at most ' + max + ' segments. Clear ' + (n - max) + '.' : n ? 'In the sequence of the activity. You can change it in the next step.' : hint.dataset.idle;
}

function raceThese() {
  var btn = document.getElementById('raceThese');
  location.href = btn.dataset.url + raceTicked().map(function (t) { return '&segment=' + encodeURIComponent(t.value); }).join('');
}
window.addEventListener('pageshow', function () { if (document.getElementById('raceThese')) raceTicks(); });   // ticks the browser kept on Back
