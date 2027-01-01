// The map types every Leaflet map offers (activity, segment, roughness, heatmap, route builder, duplicate check) and the picker that
// switches them: one list, so a new type reaches every map. services/map_tiles.py is the server's half, for the heatmap's HD export, and
// has each provider's terms. Thunderforest and OS need a key from Settings → Maps and climbs (#mapKeys in templates/_maps.html); a type whose
// key isn't saved isn't offered. A type picked on one map is every map's until the browser closes (a session cookie, so tabs share it);
// after that each kind of page goes back to the last one picked there, which it keeps in localStorage with its overlays.
var HWMap = (function () {
  var KEYS = JSON.parse(document.getElementById('mapKeys').textContent);
  var OSM = '&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a> contributors';
  var ESRI_IMAGERY = 'Tiles &copy; Esri &mdash; Source: Esri, Maxar, Earthstar Geographics';
  var ESRI_CANVAS = '&copy; Esri, HERE, Garmin, FAO, NOAA, USGS';
  var TF = 'Maps &copy; <a href="https://www.thunderforest.com">Thunderforest</a>, Data ' + OSM;
  var WMT = 'Routes &copy; <a href="https://waymarkedtrails.org">Waymarked Trails</a> (CC-BY-SA)';
  function esri(path) { return 'https://server.arcgisonline.com/ArcGIS/rest/services/' + path + '/MapServer/tile/{z}/{y}/{x}'; }
  function tf(style) { return 'https://tile.thunderforest.com/' + style + '/{z}/{x}/{y}.png?apikey=' + encodeURIComponent(KEYS.thunderforest || ''); }

  // key -> name, layers ([url, Leaflet options], bottom first), exp (what the HD export draws: a services/map_tiles.py layer name, or a
  // tile URL the browser loads itself), needs (the key it needs). maxNativeZoom: the provider's last zoom, enlarged beyond it.
  var TYPES = {
    satlabel:    { name: 'Satellite + labels', exp: ['satellite', 'labels'],
                   layers: [[esri('World_Imagery'), { attribution: ESRI_IMAGERY, maxZoom: 19 }],
                            [esri('Reference/World_Boundaries_and_Places'), { maxZoom: 19 }]] },
    sat:         { name: 'Satellite', exp: ['satellite'], layers: [[esri('World_Imagery'), { attribution: ESRI_IMAGERY, maxZoom: 19 }]] },
    // CARTO's free basemaps need an API key from 2026, so dark/light are Esri's keyless gray canvases (base + place-name overlay)
    dark:        { name: 'Dark', exp: ['dark', 'dark_ref'],
                   layers: [[esri('Canvas/World_Dark_Gray_Base'), { attribution: ESRI_CANVAS, maxNativeZoom: 16, maxZoom: 19 }],
                            [esri('Canvas/World_Dark_Gray_Reference'), { maxNativeZoom: 16, maxZoom: 19 }]] },
    light:       { name: 'Light', exp: ['light', 'light_ref'],
                   layers: [[esri('Canvas/World_Light_Gray_Base'), { attribution: ESRI_CANVAS, maxNativeZoom: 16, maxZoom: 19 }],
                            [esri('Canvas/World_Light_Gray_Reference'), { maxNativeZoom: 16, maxZoom: 19 }]] },
    topo:        { name: 'Esri Topo', exp: ['topo'],
                   layers: [[esri('World_Topo_Map'), { attribution: 'Tiles &copy; Esri &mdash; Esri, HERE, Garmin, FAO, NOAA, USGS, ' + OSM, maxZoom: 19 }]] },
    opentopo:    { name: 'OpenTopoMap', exp: ['opentopo'],
                   layers: [['https://{s}.tile.opentopomap.org/{z}/{x}/{y}.png', { subdomains: 'abc', maxNativeZoom: 17, maxZoom: 19,
                     attribution: 'Map data: ' + OSM + ', SRTM &middot; Style: &copy; <a href="https://opentopomap.org">OpenTopoMap</a> (CC-BY-SA)' }]] },
    cyclosm:     { name: 'CyclOSM', exp: ['cyclosm'],
                   layers: [['https://{s}.tile-cyclosm.openstreetmap.fr/cyclosm/{z}/{x}/{y}.png', { subdomains: 'abc', maxNativeZoom: 20, maxZoom: 20,
                     attribution: '<a href="https://www.cyclosm.org">CyclOSM</a> &middot; Map data: ' + OSM }]] },
    // Thunderforest's terms forbid proxies: the export loads these straight from the browser too
    tf_cycle:    { name: 'OpenCycleMap', needs: 'thunderforest', exp: [tf('cycle')], layers: [[tf('cycle'), { attribution: TF, maxZoom: 19 }]] },
    tf_outdoors: { name: 'Thunderforest Outdoors', needs: 'thunderforest', exp: [tf('outdoors')], layers: [[tf('outdoors'), { attribution: TF, maxZoom: 19 }]] },
    // Zooms 7-16 only: free on the OpenData plan (17 and closer are Premium, charged past an allowance). Great Britain only (part: the box
    // it covers. A map that has to show the whole world doesn't start on it, attach()'s world, and leaves it for a place it can't show, fit()).
    os:          { name: 'OS Outdoor (GB)', needs: 'os', part: [[49.8, -8.8], [60.9, 1.9]], exp: ['os'],
                   layers: [['https://api.os.uk/maps/raster/v1/zxy/Outdoor_3857/{z}/{x}/{y}.png?key=' + encodeURIComponent(KEYS.os || ''),
                             { minZoom: 7, maxNativeZoom: 16, maxZoom: 19,
                               attribution: 'Contains OS data &copy; Crown copyright and database rights ' + new Date().getFullYear() }]] },
  };
  // Overlays that sit on any type: transparent tiles, above the base map
  var TRAILS = {
    wmt_mtb:     { name: 'MTB routes', exp: ['wmt_mtb'],
                   layers: [['https://tile.waymarkedtrails.org/mtb/{z}/{x}/{y}.png', { maxNativeZoom: 18, maxZoom: 19, zIndex: 10, attribution: WMT }]] },
    wmt_cycling: { name: 'Cycle routes', exp: ['wmt_cycling'],
                   layers: [['https://tile.waymarkedtrails.org/cycling/{z}/{x}/{y}.png', { maxNativeZoom: 18, maxZoom: 19, zIndex: 10, attribution: WMT }]] },
  };

  function group(def) { return L.layerGroup(def.layers.map(function (l) { return L.tileLayer(l[0], l[1]); })); }
  function schemeKey() { return document.documentElement.dataset.scheme === 'light' ? 'light' : 'dark'; }
  // Storage can be missing or refuse (a private window, blocked site data): the map then just starts on its defaults
  function load(page) { try { return JSON.parse(localStorage.getItem('headwind.map.' + page)) || {}; } catch (e) { return {}; } }
  function save(page, st) { try { localStorage.setItem('headwind.map.' + page, JSON.stringify(st)); } catch (e) {} }
  function sessionType() { var m = /(?:^|; )headwind_map_type=(\w+)/.exec(document.cookie); return m && m[1]; }
  function setSessionType(k) { document.cookie = 'headwind_map_type=' + k + '; path=/; SameSite=Lax'; }
  function grey(k) { return k === 'dark' || k === 'light'; }

  // Leaflet reads a name in its layers control as HTML
  function text(s) { var d = document.createElement('div'); d.textContent = s; return d.innerHTML; }

  // Put map types and overlays on `map`, with a layers control. opts:
  //   page      the name its viewer's choices are kept under ('activity', 'heatmap', ...)
  //   base      the type to start on: a TYPES key, or 'scheme' for the grey that matches the page (and follows it between light and dark)
  //   world     true for a map that can show any place, and so zoom far out (the heatmap): it doesn't start on a type that covers only a part
  //             of the world, though one was picked before, here or on another map. It can still be picked.
  //   types     false for no map types or trail overlays (a Zwift ride: its world's map is all there is)
  //   extras    the page's own overlays, [{ id, name, layer, on }]: on is whether it shows before the viewer has chosen. name is text: it can
  //             be a friend's
  //   position  the control's corner (Leaflet's: 'topright' unless given)
  // Returns { type(): the type shown, fit(bounds, options): map.fitBounds, on a type that can show them, exportTiles(): (z, x, y) -> tile URL for each layer the HD export draws, bottom first }.
  function attach(map, opts) {
    var page = opts.page, st = load(page), on = st.on || {};
    var keys = opts.types === false ? [] : Object.keys(TYPES).filter(function (k) { return !TYPES[k].needs || KEYS[TYPES[k].needs]; });
    var bases = {}, baseNames = {}, overlayNames = {}, trails = {};
    keys.forEach(function (k) { bases[k] = group(TYPES[k]); bases[k]._hwKey = k; baseNames[TYPES[k].name] = bases[k]; });
    if (opts.types !== false) {
      Object.keys(TRAILS).forEach(function (k) {
        trails[k] = group(TRAILS[k]); trails[k]._hwId = k; overlayNames[TRAILS[k].name] = trails[k];
        if (on[k]) trails[k].addTo(map);
      });
    }
    (opts.extras || []).forEach(function (x) {
      x.layer._hwId = x.id; overlayNames[text(x.name)] = x.layer;
      if (x.id in on ? on[x.id] : x.on) x.layer.addTo(map);
    });
    var follow = opts.base === 'scheme', start = follow ? schemeKey() : opts.base;
    var picked = sessionType();
    function fits(k) { return bases[k] && !(opts.world && TYPES[k].part); }
    var current = fits(picked) ? picked : fits(st.type) ? st.type : bases[start] ? start : keys[0];
    if (current) bases[current].addTo(map);

    var switching = false;       // setType is at work: Leaflet's control fires baselayerchange for that too, and it isn't the viewer's pick
    function remember() { save(page, { type: st.type, on: on }); }
    function setType(k) {
      if (!bases[k] || k === current) return;
      switching = true;
      map.removeLayer(bases[current]); bases[k].addTo(map); current = k;
      switching = false;
    }
    if (keys.length > 1 || Object.keys(overlayNames).length) {
      L.control.layers(keys.length > 1 ? baseNames : {}, overlayNames, { position: opts.position || 'topright' }).addTo(map);
    }
    map.on('baselayerchange', function (e) {
      // The type shown already: a map given its view after attach() adds its first type only then, and that is no pick either
      if (!e.layer._hwKey || switching || e.layer._hwKey === current) return;
      current = st.type = e.layer._hwKey;
      remember(); setSessionType(current);
      dispatchEvent(new Event('maptypechange'));
    });
    map.on('overlayadd overlayremove', function (e) { if (e.layer._hwId) { on[e.layer._hwId] = e.type === 'overlayadd'; remember(); } });
    // The page's other maps change with it, and so does a page the browser kept whole and comes Back to
    function catchUp() { var k = sessionType(); if (fits(k)) setType(k); }
    function shown(e) { if (e.persisted) catchUp(); }
    function rescheme() {
      if (!grey(current)) return;
      setType(schemeKey());
      if (grey(st.type)) { st.type = current; remember(); }
      if (grey(sessionType())) setSessionType(current);
    }
    addEventListener('maptypechange', catchUp);
    addEventListener('pageshow', shown);
    if (follow) addEventListener('schemechange', rescheme);
    map.on('unload', function () {
      removeEventListener('maptypechange', catchUp);
      removeEventListener('pageshow', shown);
      removeEventListener('schemechange', rescheme);
    });

    // Can this type show all of these bounds? One that covers a part of the world has nothing outside it, and can't zoom far out
    function canShow(k, bounds, padding) {
      if (!TYPES[k].part) return true;
      if (!L.latLngBounds(TYPES[k].part).contains(bounds)) return false;
      var z = TYPES[k].layers[0][1].minZoom, size = map.getSize();
      var a = map.project(bounds.getNorthWest(), z), b = map.project(bounds.getSouthEast(), z);
      return b.x - a.x + 2 * padding[0] <= size.x && b.y - a.y + 2 * padding[1] <= size.y;
    }
    // map.fitBounds, but never to a place the type shown can't show: the map then changes to the type it starts on. The viewer's pick stays
    // saved, as this is none
    function fit(bounds, options) {
      bounds = L.latLngBounds(bounds);
      if (current && !canShow(current, bounds, (options && options.padding) || [0, 0])) setType(follow ? schemeKey() : opts.base);
      map.fitBounds(bounds, options);
    }

    return {
      type: function () { return current; },
      fit: fit,
      exportTiles: function () {
        var defs = current ? [TYPES[current]] : [];
        Object.keys(trails).forEach(function (k) { if (map.hasLayer(trails[k])) defs.push(TRAILS[k]); });
        var out = [];
        defs.forEach(function (d) {
          d.exp.forEach(function (e) {
            out.push(e.indexOf('/') < 0 ? function (z, x, y) { return '/heatmap/tile/' + z + '/' + x + '/' + y + '?layer=' + e; }
                                        : function (z, x, y) { return L.Util.template(e, { z: z, x: x, y: y }); });
          });
        });
        return out;
      },
    };
  }

  // A name for bindTooltip, bindPopup or setContent, as an element: Leaflet puts a string on the page as HTML, and a name can be a friend's
  function label(name) {
    var el = document.createElement('span');
    el.textContent = name == null ? '' : name;
    return el;
  }

  return { attach: attach, label: label, TYPES: TYPES, TRAILS: TRAILS };
})();
