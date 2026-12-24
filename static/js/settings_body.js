// Settings → Body and calories

function calAdjSave(history) {
  var st = document.getElementById('calAdjStatus');
  var pct = document.getElementById('calAdjPct').value;
  st.style.color = 'var(--text-muted)';
  st.textContent = 'Saving…';
  fetch('/settings/calorie-adjust', { method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify({pct: pct}) })
    .then(function(r) { return r.json().then(function(d) { return {ok: r.ok, d: d}; }); })
    .then(function(x) {
      if (!x.ok) { st.textContent = x.d.error || 'Could not save'; st.style.color = 'var(--danger)'; return; }
      if (!history) { st.textContent = '✓ Saved: ' + x.d.pct + '% off new data'; st.style.color = 'var(--success)'; return; }
      st.textContent = 'Applying to history…';
      return fetch('/settings/calorie-adjust/apply-history', { method: 'POST' }).then(function(r) { return r.json(); }).then(function(d) {
        var t = d.touched || {};
        st.textContent = '✓ Saved and applied: ' + (t.Activity || 0) + ' activities, ' + (t.GarminDaily || 0) + ' daily totals';
        st.style.color = 'var(--success)';
      });
    })
    .catch(function() { st.textContent = 'Could not reach the server'; st.style.color = 'var(--danger)'; });
}

// ── Profile & goals ──
var PF = { auto: 0, rides: null, rideGoal: null, ws: null };
var KG_PER_LB = 0.45359237;
function pfNum(id) { var v = parseFloat(document.getElementById(id).value); return isNaN(v) ? null : v; }
function pfShowUnit(unit) {
  var kg = unit === 'kg';
  ['pfWtStlb', 'pfGoalStlb'].forEach(function(i) { document.getElementById(i).style.display = kg ? 'none' : 'flex'; });
  ['pfKg', 'pfGKg'].forEach(function(i) { document.getElementById(i).style.display = kg ? '' : 'none'; });
}
function pfFill(id1, id2, idKg, kg) {
  if (!kg) { document.getElementById(id1).value = ''; document.getElementById(id2).value = ''; document.getElementById(idKg).value = ''; return; }
  var lbs = kg / KG_PER_LB;
  document.getElementById(id1).value = Math.floor(lbs / 14); document.getElementById(id2).value = Math.round((lbs % 14) * 10) / 10;
  document.getElementById(idKg).value = Math.round(kg * 10) / 10;
}
function pfKgFrom(unit, idSt, idLb, idKg) {
  if (unit === 'kg') return pfNum(idKg);
  var st = pfNum(idSt), lb = pfNum(idLb);
  if (st === null && lb === null) return null;
  return ((st || 0) * 14 + (lb || 0)) * KG_PER_LB;
}
async function pfLoad() {
  var d = await (await fetch('/nutrition/api/profile')).json();
  var p = d.profile || {};
  PF.auto = p.auto ? 1 : 0; PF.rides = p.ride_kcal_week; PF.ws = d.weight_settings;
  document.getElementById('pfSex').value = p.sex || '';
  document.getElementById('pfBorn').value = (!p.birth_date_guessed && p.birth_date) || '';
  document.getElementById('pfBornHint').textContent = p.birth_date_guessed ? 'Headwind knows only the year (' + p.birth_date.slice(0, 4) + '). Enter the full date.' : (p.age ? 'Age ' + p.age : '');
  if (p.height_cm) { document.getElementById('pfCm').value = Math.round(p.height_cm); pfHeightFrom('cm'); }
  document.getElementById('pfUnit').value = d.weight_unit; pfShowUnit(d.weight_unit);
  pfFill('pfSt', 'pfLb', 'pfKg', d.weight_kg); pfFill('pfGSt', 'pfGLb', 'pfGKg', d.goal_weight_kg);
  pfLossShow(p.loss_lb_week, d.weight_unit); document.getElementById('pfSteps').value = p.step_goal;
  pfRender(d);
}
function pfHeightFrom(which) {                  // the cm field and the ft / in fields say the same height, whichever was typed in
  if (which === 'cm') {
    var cm = pfNum('pfCm'), inch = cm === null ? null : cm / 2.54;
    document.getElementById('pfFt').value = inch === null ? '' : Math.floor(inch / 12);
    document.getElementById('pfIn').value = inch === null ? '' : Math.round((inch % 12) * 2) / 2;
  } else {
    var ft = pfNum('pfFt'), i = pfNum('pfIn');
    document.getElementById('pfCm').value = ft === null && i === null ? '' : Math.round(((ft || 0) * 12 + (i || 0)) * 2.54);
  }
}
// The loss target is kept in lb a week; it's shown and typed in the unit weights are shown in (0.5-2.5 lb is about 0.25-1.1 kg)
function pfLossShow(lb, unit) {
  var kg = unit === 'kg', box = document.getElementById('pfLoss');
  document.getElementById('pfLossLabel').textContent = 'Loss target (' + (kg ? 'kg' : 'lb') + ' / week)';
  box.max = kg ? 1.1 : 2.5; box.step = kg ? 0.05 : 0.25; box.dataset.unit = kg ? 'kg' : 'lb';
  box.value = lb === null || lb === undefined || lb === '' ? '' : (kg ? Math.round(lb * KG_PER_LB * 20) / 20 : lb);
  box.dataset.lb = box.value === '' ? '' : lb; box.dataset.shown = box.value;      // the exact lb, while the figure shown is left alone
}
function pfLossLb() {
  var box = document.getElementById('pfLoss'), v = pfNum('pfLoss');
  if (box.value === box.dataset.shown && box.dataset.lb !== '') return parseFloat(box.dataset.lb);
  return v === null ? '' : (box.dataset.unit === 'kg' ? Math.round(v / KG_PER_LB * 1000) / 1000 : v);
}
function pfLossText(lb, unit) {
  return unit === 'kg' ? (Math.round(lb * KG_PER_LB * 20) / 20) + ' kg' : lb + ' lb';
}
function pfRender(d) {
  var st = document.getElementById('pfStatus'), box = document.getElementById('pfPlan'), apply = document.getElementById('pfApply');
  var miss = [];
  var p = d.profile || {};
  if (!p.sex) miss.push('sex'); if (!p.age) miss.push('date of birth'); if (!p.height_cm) miss.push('height'); if (!d.weight_kg) miss.push('your weight'); if (!d.goal_weight_kg) miss.push('a goal weight');
  st.innerHTML = miss.length ? '<span style="color:var(--warning-text);">Still necessary: ' + miss.join(', ') + '.</span>' : '<span style="color:var(--success-text);">Profile complete.</span>';
  apply.disabled = !!d.plan_error;
  if (d.plan_error) { box.textContent = d.plan_error + '. Enter the missing data above and save.'; return; }
  var pl = d.plan, f = function(n) { return Number(n).toLocaleString('en-GB'); };
  box.innerHTML = '<b>' + f(pl.goal) + ' kcal</b> a day &nbsp;·&nbsp; protein ' + pl.protein + ' g · carbs ' + pl.carbs + ' g · fat ' + pl.fat + ' g<br><span style="color:var(--text-muted)">Calculated from a resting burn of ' + f(pl.bmr) + ' kcal, your step goal and the exercise of a typical week, minus the deficit to lose ' + pfLossText(p.loss_lb_week, d.weight_unit) + ' a week.' + (pl.cut ? ' ' + pl.cut.text : '') + '</span>';
}
async function pfSave() {
  var msg = document.getElementById('pfMsg'); msg.textContent = 'Saving…';
  var unit = document.getElementById('pfUnit').value;
  var height = pfNum('pfCm');                    // kept in step with ft / in as either is typed (pfHeightFrom)
  var post = function(url, body) { return fetch(url, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) }); };
  var r = await post('/nutrition/api/goal-profile', { sex: document.getElementById('pfSex').value, birth_date: document.getElementById('pfBorn').value, height_cm: height,
    loss_lb_week: pfLossLb(), step_goal: document.getElementById('pfSteps').value, ride_kcal_week: PF.rides, auto: !!PF.auto });
  if (!r.ok) { msg.textContent = (await r.json()).error || 'Could not save.'; return; }
  var kg = pfKgFrom(unit, 'pfSt', 'pfLb', 'pfKg');
  if (kg) {
    var today = new Date(); var iso = today.getFullYear() + '-' + String(today.getMonth() + 1).padStart(2, '0') + '-' + String(today.getDate()).padStart(2, '0');
    var w = await (await post('/nutrition/api/weight', { date: iso, unit: 'kg', kg: Math.round(kg * 100) / 100, force: true, source: 'settings' })).json();
    if (w.error) { msg.textContent = w.error; return; }
  }
  var gkg = pfKgFrom(unit, 'pfGSt', 'pfGLb', 'pfGKg'); var ws = PF.ws || {};
  var gr = await post('/nutrition/api/weight/settings', { unit: unit, emaAlpha: ws.emaAlpha || 0.1, dietStartDate: ws.dietStartDate || null, goalWeightKg: gkg ? Math.round(gkg * 10) / 10 : null });
  if (!gr.ok) { msg.textContent = (await gr.json()).error || 'Could not save the goal weight.'; return; }
  msg.textContent = 'Saved.'; pfLoad();
}
async function pfApply() {
  var r = await fetch('/nutrition/api/goal-plan/apply', { method: 'POST' });
  document.getElementById('pfMsg').textContent = r.ok ? 'Your calorie and macro goals are updated.' : ((await r.json()).error || 'Could not apply.');
}
if (document.getElementById('profileCard')) {     // with Nutrition off there's no profile card
  document.getElementById('pfUnit').addEventListener('change', function() { var lb = pfLossLb(); pfShowUnit(this.value); pfLossShow(lb, this.value); });
  pfLoad();
}
