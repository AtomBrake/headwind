// stored in UTC: show in this browser's time, as on Settings → Status and logs
document.querySelectorAll('[data-when]').forEach(function (el) {
  var d = new Date(el.dataset.when);
  if (isNaN(d)) return;
  var t = d.toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' });
  el.textContent = (d.toDateString() === new Date().toDateString() ? 'today ' : d.getDate() + ' ' + _MONTHS[d.getMonth()] + ' ') + t;
});
if (document.currentScript.hasAttribute('data-running')) setTimeout(function () { location.reload(); }, 5000);
