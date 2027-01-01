// A saved route without heights, on its own page and in the planner: Calculate the climb, and the wait for it (services/route_heights.py,
// /planner/routes/<id>/heights).
var RouteHeights = (function () {
  var timer = null, newest = 0;

  // route: what /planner/routes/<id> gives. done(): the climb is there
  function show(box, route, done) {
    var mine = ++newest;
    clearTimeout(timer);
    draw(route.heights, 1500);

    function text(words, cls) {
      var p = document.createElement('p');
      p.className = cls;
      p.textContent = words;
      box.appendChild(p);
      return p;
    }

    function draw(h, wait) {
      box.textContent = '';
      box.hidden = !h;
      if (!h) return;
      if (h.state === 'waiting') {
        text('Headwind calculates the climb…', 'hint m-0').setAttribute('role', 'status');
        timer = setTimeout(function () { ask(undefined, Math.min(wait * 1.5, 15000)); }, wait);
        return;
      }
      if (h.error) text(h.error + '.', 'flash flash-error').setAttribute('role', 'alert');
      var b = document.createElement('button');
      b.type = 'button';
      b.className = 'btn btn-secondary btn-sm';
      b.textContent = 'Calculate the climb';
      b.addEventListener('click', function () { b.disabled = true; ask({ method: 'POST' }, 1500); });
      box.appendChild(b);
      text('This route has no heights. ' + h.sends, 'hint m-0 mt-2');
    }

    function ask(options, wait) {
      fetch('/planner/routes/' + route.id + '/heights', options)
        .then(function (r) { if (!r.ok) throw new Error(r.status); return r.json(); })
        .then(function (d) {
          if (mine !== newest) return;
          draw(d.heights, wait);
          if (!d.heights) done();
        })
        .catch(function () {
          if (mine === newest) draw({ state: 'failed', error: 'Headwind did not reply correctly', sends: route.heights.sends });
        });
    }
  }

  function stop() { newest++; clearTimeout(timer); }

  return { show: show, stop: stop };
})();
