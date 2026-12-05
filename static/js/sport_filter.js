function sportSkips(form, changed) {        // the unticked sports become skip=… on the form, for the tick boxes and the form's own button alike
  form.querySelectorAll('input[name="skip"]').forEach(i => i.remove());
  const keep = Array.from(form.elements).filter(b => b.matches('input[data-keep]'));
  if (changed) keep.forEach(b => b.remove());           // a box changed: the list is what's ticked now, not the group= or only= it was opened with
  else if (keep.length) return;
  Array.from(form.elements).filter(b => b.matches('input[data-sport]') && !b.checked).forEach(b => {
    const h = document.createElement('input'); h.type = 'hidden'; h.name = 'skip'; h.value = b.value; form.appendChild(h);
  });
}

function sportFilterAll(form) {             // "Every sport": tick them all
  Array.from(form.elements).forEach(b => { if (b.matches('input[data-sport]')) b.checked = true; });
  sportSkips(form, true);
  form.submit();
}

function sportFamilyTick(box) {             // a family's box: tick or untick every sport in it, at once
  const form = box.form;
  Array.from(form.elements).forEach(b => { if (b.matches('input[data-sport]') && b.dataset.in === box.dataset.family) b.checked = box.checked; });
  sportSkips(form, true);
  form.submit();
}

function sportFamilyShow(family) {          // the family's box and its "3/7" from its sports' boxes: all, some or none ticked
  const boxes = Array.from(document.querySelectorAll('input[data-sport]')).filter(b => b.dataset.in === family);
  const ticked = boxes.filter(b => b.checked).length;
  const fam = document.querySelector('input[data-family="' + family + '"]');
  if (fam) { fam.checked = ticked > 0; fam.indeterminate = ticked > 0 && ticked < boxes.length; }
  const count = document.querySelector('[data-count="' + family + '"]');
  if (count) { count.textContent = ticked + '/' + boxes.length; count.hidden = !ticked || ticked === boxes.length; }
}

function sportMenuTick(box) {               // a sport's box in a family's menu: applies when the menu closes, so several can change in one go
  box.closest('details').dataset.changed = '1';
  sportFamilyShow(box.dataset.in);
}

document.querySelectorAll('input[data-family][data-some]').forEach(b => { b.indeterminate = true; });     // some of its sports ticked, not all

document.querySelectorAll('details.sport-menu').forEach(d => d.addEventListener('toggle', () => {
  if (d.open) {                                         // one menu open at a time
    document.querySelectorAll('details.sport-menu[open]').forEach(o => { if (o !== d) o.removeAttribute('open'); });
  } else if (d.dataset.changed) {
    delete d.dataset.changed;
    const form = document.getElementById(d.dataset.form);
    sportSkips(form, true);
    form.submit();
  }
}));
document.addEventListener('click', ev => {                // a click outside a family's menu closes it
  document.querySelectorAll('details.sport-menu[open]').forEach(d => { if (!d.contains(ev.target)) d.removeAttribute('open'); });
});
document.addEventListener('keydown', ev => {
  if (ev.key !== 'Escape') return;
  document.querySelectorAll('details.sport-menu[open]').forEach(d => { d.removeAttribute('open'); d.querySelector('summary').focus(); });
});
