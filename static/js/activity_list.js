// The dashboard's history tree carries only the open month's activities; any other month's are fetched the first time it is opened (routes/dashboard.history).
(function () {
var data = document.currentScript.dataset;   // riderQuery
document.addEventListener('toggle', function (e) {
  var det = e.target;
  if (!det.open || !det.classList || !det.classList.contains('tree-month')) return;
  var slot = det.querySelector(':scope > .tree-days-pending');
  if (!slot || slot.dataset.loading) return;
  slot.dataset.loading = '1';
  slot.textContent = 'Loading…';
  var rq = data.riderQuery, q = (rq ? rq + '&' : '') + 'from=' + slot.dataset.historyFrom + '&to=' + slot.dataset.historyTo;
  fetch('/dashboard/history?' + q).then(function (r) {
    if (!r.ok) throw new Error(r.status);
    return r.text();
  }).then(function (html) {
    slot.insertAdjacentHTML('beforebegin', html);
    slot.remove();
    document.dispatchEvent(new Event('pick-list-changed'));   // static/js/bulk.js marks rows already picked
  }).catch(function () {
    delete slot.dataset.loading;
    slot.textContent = 'Could not load this month. Close it and open it again to retry, or use List.';
  });
}, true);
})();

function filterSubmitted(form) { if (window.sportSkips) sportSkips(form); }      // static/js/sport_filter.js, when the list has the sport filter
function confirmBulkSport(form, n) {
  return confirm('Change the type of these ' + n + ' activities to ' + form.sport.options[form.sport.selectedIndex].text + '?');
}

// The Activities table's Columns menu: what's ticked, and the order the rows are dragged into, applies when the menu closes, by its button, a click outside it or Escape.
(function () {
  var menu = document.querySelector('details.col-menu');
  if (!menu) return;
  var changed = false;
  menu.addEventListener('change', function () { changed = true; });
  // Moving a row moves its neighbour past it, never the row itself: taking the grip out of the page would end a touch drag and drop the focus.
  function move(row, up) {
    var other = up ? row.previousElementSibling : row.nextElementSibling;
    if (!other || !other.classList.contains('col-row')) return false;
    if (up) row.after(other); else row.before(other);
    changed = true;
    return true;
  }
  var middle = function (el) { var b = el.getBoundingClientRect(); return b.top + b.height / 2; };
  menu.querySelectorAll('.col-grip').forEach(function (grip) {
    var row = grip.closest('.col-row');
    var end = function () { row.classList.remove('moving'); };
    grip.addEventListener('pointerdown', function (e) {
      if (e.button) return;
      grip.setPointerCapture(e.pointerId);
      row.classList.add('moving');
    });
    grip.addEventListener('pointermove', function (e) {
      if (!row.classList.contains('moving')) return;
      while (row.previousElementSibling && e.clientY < middle(row.previousElementSibling) && move(row, true));
      while (row.nextElementSibling && e.clientY > middle(row.nextElementSibling) && move(row, false));
    });
    grip.addEventListener('pointerup', end);
    grip.addEventListener('pointercancel', end);
    grip.addEventListener('keydown', function (e) {
      if (e.key !== 'ArrowUp' && e.key !== 'ArrowDown') return;
      e.preventDefault();
      move(row, e.key === 'ArrowUp');
    });
  });
  menu.addEventListener('toggle', function () { if (!menu.open && changed) menu.querySelector('form').submit(); });
  document.addEventListener('click', function (e) { if (menu.open && !menu.contains(e.target)) menu.open = false; });
  document.addEventListener('keydown', function (e) {
    if (e.key === 'Escape' && menu.open) { menu.open = false; menu.querySelector('summary').focus(); }
  });
})();
