// stored in UTC: show in this browser's time, as on the Tasks page
document.querySelectorAll('[data-when]').forEach(function (el) {
  var d = new Date(el.dataset.when);
  if (isNaN(d)) return;
  var t = d.toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' });
  el.textContent = (d.toDateString() === new Date().toDateString() ? 'today ' : d.getDate() + ' ' + _MONTHS[d.getMonth()] + ' ') + t;
});
if (document.currentScript.hasAttribute('data-running')) setTimeout(function () { location.reload(); }, 5000);

function _picked(form, what) { return form.querySelectorAll('.fix-pick input[value=' + what + ']:checked'); }
function _n(n, one, many) { return n + ' ' + (n == 1 ? one : many); }

// Every one (the card's buttons) or every one of a sport (its group's links) set to change, keep or later.
function pickAll(el, what) {
  var scope = el.closest('.fix-group') || el.closest('form');
  scope.querySelectorAll('.fix-pick input[value=' + what + ']').forEach(function (r) { r.checked = true; });
  countPicks();
  return false;
}

// The button says what pressing it will do.
function countPicks() {
  var form = document.getElementById('fixSave').form;
  var change = _picked(form, 'change').length, keep = _picked(form, 'keep').length, later = _picked(form, 'later').length;
  var what = [];
  if (change) what.push('Change ' + _n(change, 'activity', 'activities'));
  if (keep) what.push((change ? 'keep ' : 'Keep ') + keep + ' as ' + (keep == 1 ? 'it is' : 'they are'));
  var btn = document.getElementById('fixSave');
  btn.disabled = !what.length;
  btn.textContent = what.length ? what.join(', ') : 'Pick what to do with each one';
  document.getElementById('fixLater').textContent = what.length && later ? _n(later, 'stays', 'stay') + ' on this list for later.' : '';
}

function confirmSportFixes(form) {
  var change = _picked(form, 'change').length, keep = _picked(form, 'keep').length;
  var parked = form.querySelectorAll('.fix-pick input[value=change][data-parked]:checked').length;
  var msg = [];
  if (change) msg.push('Change ' + _n(change, 'activity', 'activities') + ' to the sport Garmin recorded.'
                       + (parked ? ' ' + _n(parked, 'other recording', 'other recordings') + ' set aside under them will be removed.' : ''));
  if (keep) msg.push('Keep ' + keep + ' as ' + (keep == 1 ? 'it is' : 'they are') + ': ' + (keep == 1 ? 'it' : 'they') + " won't be suggested again.");
  return confirm(msg.join('\n\n'));
}
if (document.getElementById('fixSave')) countPicks();
