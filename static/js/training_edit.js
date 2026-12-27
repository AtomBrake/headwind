// The steps of a workout on its form: rows to fill in, kept in the hidden field in the shape services/training_plan.clean_steps reads.
// That one checks them again; this only turns what's typed into numbers.
const WORKOUT = JSON.parse(document.getElementById('workoutData').textContent);
const LENGTHS = { secs: 'min', metres: 'metres', reps: 'reps' };
const TARGETS = { '': 'No target', power: '% FTP', hr: '% threshold heart rate', pace: '% threshold pace', effort: 'Effort 1 to 10' };
const stepList = document.getElementById('stepList');

function el(tag, attrs, ...children) {
  const n = document.createElement(tag);
  Object.entries(attrs || {}).forEach(([k, v]) => { if (v !== null && v !== undefined && v !== false) n.setAttribute(k, v === true ? '' : v); });
  n.append(...children);
  return n;
}

function select(name, label, options, value) {
  const s = el('select', { 'data-part': name, 'aria-label': label });
  Object.entries(options).forEach(([k, text]) => s.append(el('option', { value: k, selected: k === value }, text)));
  return s;
}

const input = (name, label, value, attrs) => el('input', { type: 'text', inputmode: 'decimal', 'data-part': name, 'aria-label': label, placeholder: label, value: value ?? '', ...attrs });
const button = (text, label, call) => el('button', { type: 'button', class: 'btn btn-secondary btn-sm', 'aria-label': label, title: label, 'data-click': call }, text);

function minutes(secs) {
  return secs % 60 ? Math.floor(secs / 60) + ':' + String(secs % 60).padStart(2, '0') : String(secs / 60);
}

function stepRow(s) {
  const by = 'reps' in s ? 'reps' : 'metres' in s ? 'metres' : 'secs', t = s.target || {};
  const row = el('div', { class: 'step-row' },
    select('kind', 'Type of step', WORKOUT.kinds, s.kind),
    input('name', 'Name (optional)', s.name, { inputmode: 'text', maxlength: 80, list: 'exerciseNames' }),
    input('length', 'Length', by === 'secs' ? (s.secs ? minutes(s.secs) : '') : s[by], { required: true, class: 'short' }),
    select('by', 'Unit', LENGTHS, by),
    el('span', { class: 'only-reps' }, input('sets', 'Sets', s.sets, { class: 'short' }), input('kg', 'kg', s.kg, { class: 'short' }), input('rest', 'Rest (s)', s.rest, { class: 'short' })),
    select('metric', 'Target', TARGETS, t.metric || ''),
    el('span', { class: 'only-target' }, input('low', 'From', t.low, { class: 'short' }), input('high', 'To', t.high, { class: 'short' })),
    el('span', { class: 'step-buttons' }, button('↑', 'Move up', 'moveStep(this, -1)'), button('↓', 'Move down', 'moveStep(this, 1)'), button('×', 'Remove', 'removeStep(this)')));
  show(row);
  return row;
}

function repeatBox(r) {
  const box = el('div', { class: 'repeat-box' },
    el('div', { class: 'step-row' }, el('strong', {}, 'Repeat'), input('repeat', 'Times', r.repeat, { class: 'short', required: true }), el('span', {}, 'times'),
      el('span', { class: 'step-buttons' }, button('+', 'Add step to this repeat', 'addInside(this)'), button('↑', 'Move up', 'moveStep(this, -1)'), button('↓', 'Move down', 'moveStep(this, 1)'), button('×', 'Remove', 'removeStep(this)'))),
    el('div', { class: 'inside-steps' }));
  r.steps.forEach(s => box.lastElementChild.append(stepRow(s)));
  return box;
}

const part = (row, name) => row.querySelector(`[data-part="${name}"]`);

function show(row) {
  row.querySelector('.only-reps').hidden = part(row, 'by').value !== 'reps';
  row.querySelector('.only-target').hidden = !part(row, 'metric').value;
}

// The row a button belongs to: a step, or the whole repeat for the buttons in its head
const owner = btn => { const row = btn.closest('.step-row'); return row.parentElement.classList.contains('repeat-box') ? row.parentElement : row; };
function addStep() { stepList.append(stepRow({ kind: 'work', secs: 600 })); }
function addRepeat() { stepList.append(repeatBox({ repeat: 4, steps: [{ kind: 'work', secs: 240 }, { kind: 'recovery', secs: 120 }] })); }
function addInside(btn) { owner(btn).lastElementChild.append(stepRow({ kind: 'work', secs: 60 })); }
function removeStep(btn) { owner(btn).remove(); }
function moveStep(btn, by) {
  const row = owner(btn), other = by < 0 ? row.previousElementSibling : row.nextElementSibling;
  if (other) other[by < 0 ? 'before' : 'after'](row);
}

function secondsOf(text) {
  const m = /^(\d+):([0-5]\d)$/.exec(text.trim());
  return m ? Number(m[1]) * 60 + Number(m[2]) : Math.round(numberOf(text) * 60);
}

function numberOf(text) {
  const v = Number(String(text).trim().replace(',', '.'));
  if (!String(text).trim() || !Number.isFinite(v)) throw new Error('“' + text + '” is not a number.');
  return v;
}

function readStep(row) {
  const by = part(row, 'by').value, s = { kind: part(row, 'kind').value }, metric = part(row, 'metric').value;
  if (part(row, 'name').value.trim()) s.name = part(row, 'name').value.trim();
  s[by] = by === 'secs' ? secondsOf(part(row, 'length').value) : numberOf(part(row, 'length').value);
  if (by === 'reps') ['sets', 'kg', 'rest'].forEach(k => { if (part(row, k).value.trim()) s[k] = numberOf(part(row, k).value); });
  if (metric) {
    const low = numberOf(part(row, 'low').value);
    s.target = { metric, low, high: part(row, 'high').value.trim() ? numberOf(part(row, 'high').value) : low };
  }
  return s;
}

function keepSteps() {
  const error = document.getElementById('stepError');
  try {
    const steps = [...stepList.children].map(n => n.classList.contains('repeat-box')
      ? { repeat: numberOf(part(n, 'repeat').value), steps: [...n.lastElementChild.children].map(readStep) } : readStep(n));
    document.getElementById('stepsField').value = JSON.stringify(steps);
    error.hidden = true;
    return true;
  } catch (e) {
    error.textContent = e.message;
    error.hidden = false;
    return false;
  }
}

stepList.addEventListener('change', e => { const row = e.target.closest('.step-row'); if (row && part(row, 'by')) show(row); });
WORKOUT.steps.forEach(s => stepList.append('repeat' in s ? repeatBox(s) : stepRow(s)));
