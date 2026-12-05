// An athlete's page (templates/rider.html), and the owner's notice of leftover athletes on it.

// ── Move to their own Headwind ──
// The zip being made: how far it's got, and the page reloads to offer it when it's ready
document.querySelectorAll('[data-poll]').forEach(function (el) {
  (function poll() {
    setTimeout(function () {
      fetch(el.dataset.poll).then(function (r) { return r.json(); })
        .then(function (s) {
          if (s.state !== 'running') { location.reload(); return; }
          var shown = el.querySelector('[data-progress]');
          if (s.progress && shown) shown.textContent = s.progress;
          poll();
        })
        .catch(poll);
    }, 2000);
  })();
});
