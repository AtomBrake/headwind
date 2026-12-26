// The page while the tables of the database change (services/wait_page.py): its words and bar follow the work, and when Headwind itself answers,
// or nothing does between the two, it asks until it can open the page that was asked for
(function () {
  var text = document.getElementById('waitText'), bar = document.getElementById('waitBar');
  function poll() {
    fetch('/update-status', { cache: 'no-store' }).then(function (r) {
      if (!r.headers.get('X-Headwind-Update')) {
        if (r.status === 502 || r.status === 503 || r.status === 504) throw new Error(r.status);     // a proxy, with nothing behind it yet
        location.reload();
        return;
      }
      return r.json().then(function (d) {
        text.textContent = d.text;
        bar.style.width = (d.pct || 0) + '%';
        bar.parentElement.setAttribute('aria-valuenow', d.pct || 0);
        setTimeout(poll, 2000);
      });
    }).catch(function () { setTimeout(poll, 2000); });
  }
  setTimeout(poll, 2000);
})();
