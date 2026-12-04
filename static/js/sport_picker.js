// The sport picker (templates/_sport_picker.html): Every sport, or families and particular sports. A family ticked covers its own sports, shown
// ticked and fixed (a disabled box isn't sent: the family's key stands for them); unticking it frees them again. Every sport unticks the rest.
function sportPickTick(box) {
  var form = box.form;
  var every = form.querySelector('input[name=every]');
  var boxes = form.querySelectorAll('input[data-change^="sportPickTick"]');
  if (box.checked && box.name === 'every') {
    boxes.forEach(function (b) { if (b !== box) { b.checked = false; b.disabled = false; } });
    return;
  }
  if (box.checked && every) every.checked = false;
  if (box.dataset.group) {
    form.querySelectorAll('input[data-in="' + box.dataset.group + '"]').forEach(function (b) { b.checked = box.checked; b.disabled = box.checked; });
  }
}

// The Gear page's "default for" (templates/gear_form.html): a family's box ticks or unticks every sport in it; it isn't sent itself.
function kitFamilyTick(box) {
  box.form.querySelectorAll('input[data-in="' + box.dataset.family + '"]').forEach(function (b) { b.checked = box.checked; });
}
