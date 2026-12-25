// The Training calendar: drag a workout to another day. On a phone, where nothing drags, the workout's Edit changes its date.
(function () {
  const cal = document.getElementById('trainingCal');
  let held = null;
  cal.addEventListener('dragstart', e => {
    const item = e.target.closest('[data-workout]');
    if (!item) return;
    held = item;
    e.dataTransfer.effectAllowed = 'move';
    e.dataTransfer.setData('text/plain', item.dataset.workout);
  });
  cal.addEventListener('dragover', e => {
    const day = e.target.closest('.cal-day');
    if (!held || !day) return;
    e.preventDefault();
    cal.querySelectorAll('.drop-here').forEach(d => d.classList.toggle('drop-here', d === day));
    day.classList.add('drop-here');
  });
  cal.addEventListener('dragend', () => {
    held = null;
    cal.querySelectorAll('.drop-here').forEach(d => d.classList.remove('drop-here'));
  });
  cal.addEventListener('drop', async e => {
    const day = e.target.closest('.cal-day');
    if (!held || !day) return;
    e.preventDefault();
    const item = held;
    if (item.closest('.cal-day') === day) return;
    let ok = false;
    try {
      ok = (await fetch(`/training/workout/${item.dataset.workout}/move`, { method: 'POST', body: new URLSearchParams({ day: day.dataset.day }) })).ok;
    } catch (_) { /* no connection: said below */ }
    if (ok) location.reload();
    else alert('Headwind could not move the workout. Try again.');
  });
})();
