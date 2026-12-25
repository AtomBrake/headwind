const LB_PER_KG = 2.2046226218488;
const PERIOD_DAYS = { W: 7, M: 30, '3M': 90, '6M': 182, Y: 365 };
const MONTH_NAMES = ['Jan','Feb','Mar','Apr','May','Jun','Jul','Aug','Sep','Oct','Nov','Dec'];
const DAY_MS = 86400000;

let period = 'M';
let endDate = new Date(); endDate.setHours(12,0,0,0);
let weightUnit = 'stlb';
let weightSettings = {};
let lastData = null;

// the local calendar date — NOT toISOString(), which is UTC and flips the day for evening/after-midnight users
function localIso(d) { return d.getFullYear() + '-' + String(d.getMonth() + 1).padStart(2, '0') + '-' + String(d.getDate()).padStart(2, '0'); }
function isoDate(d) { return localIso(d); }

function kgToLb(kg) { return kg * LB_PER_KG; }

function fmtWeight(kg) {
  if (weightUnit === 'kg') return kg.toFixed(1);
  const totalLb = kgToLb(kg);
  let stone = Math.floor(totalLb / 14);
  let lb = Math.round((totalLb - stone * 14) * 10) / 10;
  if (lb >= 14) { stone += 1; lb = Math.round((lb - 14) * 10) / 10; }
  return `${stone}st ${lb.toFixed(1)}lb`;
}

function fmtDeltaMain(deltaKg) {
  // Signed change in the unit people track day-to-day deltas in: lb if stlb, kg if kg.
  const val = weightUnit === 'kg' ? deltaKg : kgToLb(deltaKg);
  const unitLbl = weightUnit === 'kg' ? 'kg' : 'lb';
  const sign = val > 0 ? '+' : '';
  return `${sign}${val.toFixed(1)} ${unitLbl}`;
}

document.querySelectorAll('.wg-tab').forEach(btn => {
  btn.addEventListener('click', () => {
    period = btn.dataset.period;
    endDate = new Date(); endDate.setHours(12,0,0,0);
    loadGraph();
  });
});

document.getElementById('wgPrev').addEventListener('click', () => {
  const days = period === 'ALL' ? 365 : PERIOD_DAYS[period];
  endDate.setDate(endDate.getDate() - days);
  loadGraph();
});
document.getElementById('wgNext').addEventListener('click', () => {
  const days = period === 'ALL' ? 365 : PERIOD_DAYS[period];
  const today = new Date(); today.setHours(12,0,0,0);
  endDate.setDate(endDate.getDate() + days);
  if (endDate > today) endDate = today;
  loadGraph();
});

async function loadGraph() {
  hideHover();
  document.querySelectorAll('.wg-tab').forEach(b => b.classList.toggle('active', b.dataset.period === period));
  const r = await fetch(`/nutrition/api/weight/graph?period=${period}&end=${isoDate(endDate)}`);
  const data = await r.json();
  weightUnit = data.unit || weightUnit;
  lastData = data;
  render(data);
  loadMetrics();
}

function spark(points) {
  if (points.length < 2) return '';
  const W = 140, H = 36, vals = points.map(p => p.value);
  let lo = Math.min(...vals), hi = Math.max(...vals); if (lo === hi) { lo -= 1; hi += 1; }
  const t0 = new Date(points[0].date), span = Math.max(1, new Date(points[points.length-1].date) - t0);
  const pts = points.map(p => `${((new Date(p.date) - t0) / span * (W-6) + 3).toFixed(1)},${((1 - (p.value - lo) / (hi - lo)) * (H-6) + 3).toFixed(1)}`).join(' ');
  return `<svg viewBox="0 0 ${W} ${H}" width="100%" height="${H}" preserveAspectRatio="none"><polyline points="${pts}" fill="none" stroke="var(--accent)" stroke-width="2" stroke-linejoin="round"/></svg>`;
}

async function loadMetrics() {
  const list = await (await fetch(`/nutrition/api/metrics?period=${period}&end=${isoDate(endDate)}`)).json();
  const box = document.getElementById('wgMetrics');
  box.style.display = list.length ? '' : 'none';
  document.getElementById('wgMetricCards').innerHTML = list.map(m => {
    const first = m.points[0].value, last = m.points[m.points.length-1].value, d = last - first;
    const delta = m.points.length > 1 ? `${d > 0 ? '+' : ''}${d.toFixed(1)}${m.unit ? ' ' + m.unit : ''} this period` : 'one reading so far';
    return `<div class="card" style="padding:0.6rem 0.7rem;">
      <div style="font-size:0.75rem; color:var(--text-muted);">${m.label}</div>
      <div style="font-size:1.3rem; font-weight:600;">${(+last.toFixed(1))}<span style="font-size:0.8rem; color:var(--text-muted);"> ${m.unit}</span></div>
      ${spark(m.points)}
      <div style="font-size:0.7rem; color:var(--text-muted);">${delta}</div></div>`;
  }).join('');
}

function render(data) {
  const raw = data.raw || [];
  const trend = data.trend || [];
  const svg = document.getElementById('wgSvg');
  const empty = document.getElementById('wgEmpty');
  const headline = document.getElementById('wgHeadline');
  hideHover();

  document.getElementById('wgRangeLabel').textContent =
    data.periodStart && data.periodEnd
      ? `${new Date(data.periodStart).toLocaleDateString('en-GB',{day:'numeric',month:'short',year:'numeric'})} – ${new Date(data.periodEnd).toLocaleDateString('en-GB',{day:'numeric',month:'short',year:'numeric'})}`
      : '—';

  renderLog(raw);
  renderTarget(data.target);
  renderVerdict(data.verdict);

  if (!raw.length && !trend.length) {
    svg.innerHTML = '';
    chartGeom = null;
    empty.style.display = '';
    headline.style.display = 'none';
    return;
  }
  empty.style.display = 'none';

  // ── Headline ──────────────────────────────────────────────────────
  if (data.summary) {
    headline.style.display = '';
    const s = data.summary;
    const big = document.getElementById('wgBig');
    const cls = s.changeKg < -0.05 ? 'loss' : (s.changeKg > 0.05 ? 'gain' : 'flat');
    big.className = 'wg-big ' + cls;
    const arrow = s.changeKg < -0.05 ? '&#8595;' : (s.changeKg > 0.05 ? '&#8593;' : '');
    big.innerHTML = `${arrow} ${fmtDeltaMain(Math.abs(s.changeKg) < 0.05 ? 0 : s.changeKg)}`;
    document.getElementById('wgPill').textContent = 'Change this period (trend)';
    let sub = `${fmtDeltaMain(s.weeklyRateKg)}/week average this period`;
    if (s.changeSinceDietStartKg != null) {
      sub += `<br>${fmtDeltaMain(s.changeSinceDietStartKg)} since diet start (${fmtDeltaMain(s.dietWeeklyRateKg)}/week avg)`;
    }
    document.getElementById('wgSub').innerHTML = sub;
  } else {
    headline.style.display = 'none';
  }

  drawChart(raw, trend, data);
}

// WeightLog.source values; anything else (a newer client) is shown as stored
const SOURCE_LABELS = { manual: 'Entered by hand', settings: 'Entered in Settings', backfill: 'Backfill', homeassistant: 'Scale (Home Assistant)', garmin: 'Scale (Garmin)', apple_health: 'Apple Health' };

function sourceLabel(p) {
  const src = p.source || 'manual';
  if (src === 'garmin' && !p.scale) return 'Entered in Garmin';
  return SOURCE_LABELS[src] || src;
}

function esc(s) { return String(s).replace(/[&<>"']/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' })[c]); }

// "Mon 3 Nov", with the year when it isn't this one
function fmtDay(iso) {
  const d = new Date(iso + 'T12:00:00');
  const opts = { weekday: 'short', day: 'numeric', month: 'short' };
  if (d.getFullYear() !== new Date().getFullYear()) opts.year = 'numeric';
  return d.toLocaleDateString('en-GB', opts);
}

// the change since the last weigh-in, and its colour class, as the table and the chart's box show it
function fmtChange(p) {
  if (p.changeKg == null) return { text: '—', cls: '' };
  return {
    text: fmtDeltaMain(Math.abs(p.changeKg) < 0.05 ? 0 : p.changeKg),
    cls: p.changeKg <= -0.05 ? 'loss' : (p.changeKg >= 0.05 ? 'gain' : ''),
  };
}

function renderLog(raw) {
  const box = document.getElementById('wgLog');
  box.style.display = raw.length ? '' : 'none';
  document.getElementById('wgLogCount').textContent = raw.length ? `· ${raw.length}` : '';
  document.getElementById('wgLogBody').innerHTML = raw.slice().reverse().map(p => {
    const change = fmtChange(p);
    return `<tr>
      <td>${fmtDay(p.date)}</td>
      <td class="num">${fmtWeight(p.kg)}</td>
      <td class="num wg-trend" style="color:var(--text-muted);">${p.trendKg != null ? fmtWeight(p.trendKg) : '—'}</td>
      <td class="num ${change.cls}">${change.text}</td>
      <td><span class="wg-src ${p.scale ? 'scale' : ''}">${esc(sourceLabel(p))}</span></td>
    </tr>`;
  }).join('');
}

// ── What the last weigh-in means (services/weighin.py) ────────────────────────────
function renderVerdict(v) {
  document.getElementById('wgVerdict').hidden = !v;
  if (!v) return;
  document.getElementById('wgVerdictHead').textContent = `${fmtDate(v.date)}: ${v.headline}`;
  document.getElementById('wgVerdictWhy').replaceChildren(...v.reasons.map(r => { const li = document.createElement('li'); li.textContent = r; return li; }));
  document.getElementById('wgVerdictWhy').hidden = !v.reasons.length;
  document.getElementById('wgVerdictTrend').textContent = v.trend || '';
}

// ── The dated target: its card under the chart (drawChart draws its line) ─────────
function fmtWeightUnit(kg) { return fmtWeight(kg) + (weightUnit === 'kg' ? ' kg' : ''); }

function fmtDate(iso) {
  return new Date(iso + 'T12:00:00').toLocaleDateString('en-GB', { day: 'numeric', month: 'short', year: 'numeric' });
}

// how the trend stands against it: "1.2 kg above it", between the two figures as they're shown, so the sum adds up
function fmtAgainst(t) {
  const kg = weightUnit === 'kg', shown = v => Math.round((kg ? v : kgToLb(v)) * 10);
  const tenths = shown(t.trendKg) - shown(t.kg);
  return tenths ? `${(Math.abs(tenths) / 10).toFixed(1)} ${kg ? 'kg' : 'lb'} ${tenths > 0 ? 'above' : 'below'} it` : 'exactly on it';
}

function renderTarget(t) {
  const text = document.getElementById('wgTargetText'), hint = document.getElementById('wgTargetHint');
  document.getElementById('wgTargetEdit').textContent = t ? 'Edit' : 'Set a target';
  document.getElementById('wgTargetRemove').style.display = t ? '' : 'none';
  if (!t) {
    text.textContent = '';
    hint.textContent = 'A weight that you want to reach by a date. The graph shows it.';
    return;
  }
  text.textContent = `${t.label ? t.label + ': ' : ''}${fmtWeightUnit(t.kg)} by ${fmtDate(t.date)}`;
  const n = Math.abs(t.daysLeft), days = `${n.toLocaleString('en-GB')} day${n === 1 ? '' : 's'}`;
  const when = t.daysLeft > 0 ? `${days} to go.` : (t.daysLeft === 0 ? 'The date is today.' : `The date was ${days} ago.`);
  const stands = t.diffKg == null ? ''
    : (t.daysLeft < 0 ? ` Your trend was ${fmtWeightUnit(t.trendKg)} that day, ${fmtAgainst(t)}.`
                      : ` Your trend is ${fmtWeightUnit(t.trendKg)}, ${fmtAgainst(t)}.`);
  hint.textContent = when + stands;
}

function showTargetForm(on) {
  document.getElementById('wgTargetForm').style.display = on ? '' : 'none';
  document.getElementById('wgTargetView').style.display = on ? 'none' : '';
  document.getElementById('wgTargetError').hidden = true;
}

function targetError(message) {
  const box = document.getElementById('wgTargetError');
  box.textContent = message;
  box.hidden = false;
}

document.getElementById('wgTargetEdit').addEventListener('click', () => {
  const t = lastData && lastData.target, kg = weightUnit === 'kg', set = (id, v) => { document.getElementById(id).value = v; };
  document.getElementById('wgTargetKgBox').style.display = kg ? '' : 'none';
  ['wgTargetStBox', 'wgTargetLbBox'].forEach(id => { document.getElementById(id).style.display = kg ? 'none' : ''; });
  const lb = t ? Math.round(kgToLb(t.kg) * 10) / 10 : 0;            // rounded first, so 13.96 lb is the next stone, not 14.0 lb
  set('wgTargetKg', t ? Math.round(t.kg * 10) / 10 : '');
  set('wgTargetSt', t ? Math.floor(lb / 14) : '');
  set('wgTargetLb', t ? Math.round((lb - Math.floor(lb / 14) * 14) * 10) / 10 : '');
  set('wgTargetDate', t ? t.date : '');
  document.getElementById('wgTargetDate').dispatchEvent(new Event('input', { bubbles: true }));     // app.js dims an empty date
  set('wgTargetLabel', (t && t.label) || '');
  showTargetForm(true);
  document.getElementById(kg ? 'wgTargetKg' : 'wgTargetSt').focus();
});
document.getElementById('wgTargetCancel').addEventListener('click', () => showTargetForm(false));
document.getElementById('wgTargetForm').addEventListener('submit', async e => {
  e.preventDefault();
  const val = id => document.getElementById(id).value;
  const r = await fetch('/nutrition/api/weight/target', {
    method: 'POST', headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ unit: weightUnit, kg: val('wgTargetKg'), stone: val('wgTargetSt'), lb: val('wgTargetLb'), date: val('wgTargetDate'), label: val('wgTargetLabel') }),
  });
  if (!r.ok) { targetError((await r.json().catch(() => ({}))).error || 'Could not save the target.'); return; }
  showTargetForm(false);
  loadGraph();
});
document.getElementById('wgTargetRemove').addEventListener('click', async () => {
  if (!confirm('Remove the target from the graph? Your weigh-ins and goal weight stay. You cannot undo this.')) return;
  await fetch('/nutrition/api/weight/target', { method: 'DELETE' });
  loadGraph();
});

// Gridline step in the unit being shown (kg, or lb for stone): the smallest that leaves at most 6 gaps
function tickStepKg(spanKg) {
  const steps = weightUnit === 'kg' ? [0.2, 0.5, 1, 2, 5, 10, 20, 50] : [0.5, 1, 2, 3.5, 7, 14, 28, 70];
  const toKg = weightUnit === 'kg' ? 1 : 1 / LB_PER_KG;
  const step = steps.find(st => spanKg / (st * toKg) <= 6) || steps[steps.length - 1];
  return step * toKg;
}

// x-axis labels to suit the span: days for a few weeks, months up to about a year and a half, then years
function xLabels(start, end, plotW) {
  const spanDays = (end - start) / DAY_MS;
  const out = [];
  if (spanDays <= 100) {
    const every = spanDays <= 10 ? 1 : 7;
    for (let t = end.getTime(); t >= start.getTime(); t -= every * DAY_MS) {   // count back from the newest day, so it is always labelled
      const d = new Date(t);
      out.push({ t, text: d.toLocaleDateString('en-GB', every === 1 ? { weekday: 'short', day: 'numeric', timeZone: 'UTC' } : { day: 'numeric', month: 'short', timeZone: 'UTC' }) });
    }
    return { labels: out, yearLines: false };
  }
  const pxPerMonth = plotW * 30.44 / spanDays;
  if (pxPerMonth >= 32) {
    const every = pxPerMonth >= 48 ? 1 : 2;
    for (let d = new Date(Date.UTC(start.getUTCFullYear(), start.getUTCMonth(), 1)); d <= end; d = new Date(Date.UTC(d.getUTCFullYear(), d.getUTCMonth() + 1, 1))) {
      if (d < start || d.getUTCMonth() % every) continue;   // odd months skipped, so January (the year) always shows
      out.push({ t: d.getTime(), text: d.getUTCMonth() === 0 ? String(d.getUTCFullYear()) : MONTH_NAMES[d.getUTCMonth()], strong: d.getUTCMonth() === 0 });
    }
    return { labels: out, yearLines: false };
  }
  const pxPerYear = pxPerMonth * 12;
  const every = Math.max(1, Math.ceil(40 / pxPerYear));
  for (let y = start.getUTCFullYear() + 1; y <= end.getUTCFullYear(); y++) {
    if (y % every) continue;
    out.push({ t: Date.UTC(y, 0, 1), text: String(y) });
  }
  return { labels: out, yearLines: true };
}

// a gridline label: "13st" or "12st 3.5lb", "85" or "82.5"
function fmtTick(kg, stepKg) {
  if (weightUnit === 'kg') return kg.toFixed(stepKg < 1 ? 1 : 0);
  const totalLb = Math.round(kgToLb(kg) * 2) / 2, stone = Math.floor(totalLb / 14), lb = totalLb - stone * 14;
  return lb ? `${stone}st ${lb}lb` : `${stone}st`;
}

function drawChart(raw, trend, data) {
  const svg = document.getElementById('wgSvg');
  const W = 800, H = 420;
  const padL = 20, padR = weightUnit === 'kg' ? 48 : 72, padT = 16, padB = 36;   // room for "13st 10.5lb"
  const plotW = W - padL - padR, plotH = H - padT - padB;

  const start = new Date(data.periodStart);
  const end   = new Date(data.periodEnd);
  const spanMs = Math.max(1, end - start);

  // fit the axis to what's in view; milestone lines show only if they land inside it
  const allKg = raw.map(p => p.kg).concat(trend.map(p => p.kg));
  let minKg = Math.min(...allKg), maxKg = Math.max(...allKg);
  const MIN_SPAN_KG = 1;   // so a flat week doesn't blow 0.2 kg of scale noise up to full height
  if (maxKg - minKg < MIN_SPAN_KG) { const mid = (minKg + maxKg) / 2; minKg = mid - MIN_SPAN_KG / 2; maxKg = mid + MIN_SPAN_KG / 2; }
  // The dated target: on a period that reaches today, or that its date is in (not one from years before it, nor after it passed). The axis
  // stretches to take it in unless that would squash the weigh-ins to under a third of the height: then a label at the edge says where it is.
  const target = data.target, targetAt = target ? new Date(target.date) : null;
  const showTarget = target && targetAt >= start && (targetAt <= end || data.periodEnd >= isoDate(new Date()));
  let targetOff = '';
  if (showTarget) {
    const lo = Math.min(minKg, target.kg), hi = Math.max(maxKg, target.kg);
    if (hi - lo <= 3 * (maxKg - minKg)) { minKg = lo; maxKg = hi; }
    else targetOff = target.kg < minKg ? '↓' : '↑';
  }
  const pad = (maxKg - minKg) * 0.08;
  minKg -= pad; maxKg += pad;

  const x = (d) => padL + ((new Date(d) - start) / spanMs) * plotW;
  const y = (kg) => padT + (1 - (kg - minKg) / (maxKg - minKg)) * plotH;

  let svgEls = [];
  let overlay = [];   // labels drawn last, over the dots

  // Gridlines on round weights, labelled on the right
  const step = tickStepKg(maxKg - minKg);
  for (let i = Math.ceil(minKg / step - 1e-9); i * step <= maxKg + 1e-9; i++) {
    const kg = i * step, yy = y(kg).toFixed(1);
    svgEls.push(`<line x1="${padL}" y1="${yy}" x2="${W-padR}" y2="${yy}" stroke="var(--border)" stroke-dasharray="3,4" stroke-width="1"/>`);
    svgEls.push(`<text x="${W-padR+8}" y="${+yy+4}" font-size="12" fill="var(--text-muted)">${fmtTick(kg, step)}</text>`);
  }

  // Milestone lines (every stone, or every 5 kg in metric), unless switched off
  if (weightSettings.milestoneLines !== false) {
    (data.milestones || []).forEach(m => {
      if (m.kg < minKg || m.kg > maxKg) return;
      const yy = y(m.kg).toFixed(1);
      svgEls.push(`<line x1="${padL}" y1="${yy}" x2="${W-padR}" y2="${yy}" stroke="var(--accent)" stroke-opacity="0.35" stroke-dasharray="1,3" stroke-width="1.5"/>`);
      overlay.push(`<text x="${padL+4}" y="${yy-4}" font-size="10" fill="var(--accent)" stroke="var(--card-bg)" stroke-width="3" paint-order="stroke">${esc(m.label)}</text>`);
    });
  }

  // The dated target's line, ending in a ring on its date, or running off the right edge when that's still to come
  if (showTarget) {
    const ahead = targetAt > end, xx = ahead ? W - padR : x(targetAt);
    const words = `${target.label ? target.label + ': ' : ''}${fmtWeightUnit(target.kg)} by ${fmtDate(target.date)}`;
    const right = xx > padL + plotW / 2;                      // the label on the side with room for it
    const ly = targetOff ? (targetOff === '↓' ? H - padB - 8 : padT + 26) : y(target.kg) + (y(target.kg) < padT + 20 ? 16 : -6);
    if (!targetOff) {
      const yy = y(target.kg).toFixed(1);
      svgEls.push(`<line x1="${padL}" y1="${yy}" x2="${xx.toFixed(1)}" y2="${yy}" stroke="var(--info)" stroke-dasharray="7,4" stroke-width="1.5"/>`);
      if (!ahead) overlay.push(`<circle cx="${xx.toFixed(1)}" cy="${yy}" r="6" fill="var(--card-bg)" stroke="var(--info)" stroke-width="2.5"/>`);
    }
    overlay.push(`<text x="${(targetOff ? W - padR - 4 : (right ? xx - 4 : xx + 10)).toFixed(1)}" y="${ly.toFixed(1)}" font-size="12" font-weight="600" text-anchor="${targetOff || right ? 'end' : 'start'}" fill="var(--info-text)" stroke="var(--card-bg)" stroke-width="3" paint-order="stroke">${targetOff ? targetOff + ' ' : ''}${esc(words)}${ahead ? ' →' : ''}</text>`);
  }

  // Diet start marker
  if (data.dietStartDate) {
    const ds = new Date(data.dietStartDate);
    if (ds >= start && ds <= end) {
      const xx = x(ds);
      svgEls.push(`<line x1="${xx}" y1="${padT}" x2="${xx}" y2="${H-padB}" stroke="var(--warning)" stroke-dasharray="4,3" stroke-width="1.5"/>`);
      overlay.push(`<text x="${xx+4}" y="${padT+12}" font-size="10" fill="var(--warning)" stroke="var(--card-bg)" stroke-width="3" paint-order="stroke">Diet start</text>`);
    }
  }

  // Dates along the bottom; over years, a faint line at each new year too
  const { labels, yearLines } = xLabels(start, end, plotW);
  labels.forEach(l => {
    const xx = x(l.t);
    if (xx < padL - 1 || xx > W - padR + 1) return;
    if (yearLines) svgEls.push(`<line x1="${xx.toFixed(1)}" y1="${padT}" x2="${xx.toFixed(1)}" y2="${H-padB}" stroke="var(--border)" stroke-width="1"/>`);
    svgEls.push(`<text x="${xx.toFixed(1)}" y="${H-padB+18}" font-size="11" fill="${l.strong ? 'var(--text)' : 'var(--text-muted)'}" text-anchor="middle">${l.text}</text>`);
  });

  const trendEls = [];
  if (trend.length > 1) {
    const pts = trend.map(p => `${x(p.date).toFixed(1)},${y(p.kg).toFixed(1)}`).join(' ');
    trendEls.push(`<polyline points="${pts}" fill="none" stroke="var(--accent)" stroke-width="2.5" stroke-linejoin="round" stroke-linecap="round"/>`);
  } else if (trend.length === 1) {
    trendEls.push(`<circle cx="${x(trend[0].date)}" cy="${y(trend[0].kg)}" r="4" fill="var(--accent)"/>`);
  }

  // Weigh-in dots. Spread out, they're full size and sit on the trend line; packed in (a year or more of
  // daily readings), they shrink and fade behind it so the trend stays readable.
  const pxPerDay = plotW / (spanMs / DAY_MS);
  const dense = pxPerDay < 8 && raw.length > plotW / 10;
  const dotEls = raw.map(p => {
    const scale = p.scale, cx = x(p.date).toFixed(1), cy = y(p.kg).toFixed(1);
    if (dense) {
      const r = Math.max(1.4, Math.min(3, pxPerDay * 1.2));
      return `<circle cx="${cx}" cy="${cy}" r="${r.toFixed(1)}" fill="${scale ? 'var(--accent)' : 'var(--text)'}" fill-opacity="0.35"/>`;
    }
    return `<circle cx="${cx}" cy="${cy}" r="${scale ? 5 : 4}" fill="${scale ? 'var(--accent)' : 'var(--text)'}" stroke="var(--card-bg)" stroke-width="1.5"/>`;
  });
  if (dense) svgEls.push(...dotEls, ...trendEls);
  else svgEls.push(...trendEls, ...dotEls);

  svgEls.push('<g id="wgHover"></g>');
  svg.innerHTML = svgEls.concat(overlay).join('');
  chartGeom = { x, y, top: padT, bottom: H - padB, left: padL, right: W - padR, start, pxPerDay, raw, trend };
}

// ── Hover: the nearest weigh-in by date, or the trend alone between them ─────────
let chartGeom = null;   // set by drawChart: its scales and the points drawn
const tip = document.getElementById('wgTip');

function hideHover() {
  tip.hidden = true;
  const g = document.getElementById('wgHover');
  if (g) g.innerHTML = '';
}

// nearest by x: a binary search, since raw and trend come sorted by date
function nearestByX(points, vx) {
  let lo = 0, hi = points.length - 1;
  while (hi - lo > 1) {
    const mid = (lo + hi) >> 1;
    if (chartGeom.x(points[mid].date) < vx) lo = mid; else hi = mid;
  }
  return Math.abs(chartGeom.x(points[lo].date) - vx) <= Math.abs(chartGeom.x(points[hi].date) - vx) ? points[lo] : points[hi];
}

function showHover(e) {
  const svg = document.getElementById('wgSvg');
  const g = document.getElementById('wgHover');
  const ctm = svg.getScreenCTM();
  if (!chartGeom || !g || !ctm) return;
  const G = chartGeom;
  // the SVG scales with its viewBox, so map the pointer into chart units rather than trusting offsetX
  const pt = svg.createSVGPoint();
  pt.x = e.clientX; pt.y = e.clientY;
  const vx = pt.matrixTransform(ctm.inverse()).x;
  if (vx < G.left - 10 || vx > G.right + 10) { hideHover(); return; }

  // a weigh-in within half a day (or a dot's width, when days are narrow) wins; otherwise the trend that day
  let p = G.raw.length ? nearestByX(G.raw, vx) : null;
  if (p && Math.abs(G.x(p.date) - vx) > Math.max(G.pxPerDay / 2, 14)) p = null;
  const t = p ? null : (G.trend.length ? nearestByX(G.trend, vx) : null);
  if (!p && !t) { hideHover(); return; }

  const date = p ? p.date : t.date, kg = p ? p.kg : t.kg;
  const cx = G.x(date), cy = G.y(kg);
  g.innerHTML = `<line x1="${cx.toFixed(1)}" y1="${G.top}" x2="${cx.toFixed(1)}" y2="${G.bottom}" stroke="var(--text-muted)" stroke-width="1"/>
    <circle cx="${cx.toFixed(1)}" cy="${cy.toFixed(1)}" r="${p ? 8 : 6}" fill="none" stroke="var(--text-strong)" stroke-width="2"/>`;

  if (p) {
    const change = fmtChange(p);
    tip.innerHTML = `<div class="wg-tip-date">${fmtDay(p.date)}</div>
      <div class="wg-tip-kg">${fmtWeight(p.kg)}</div>
      ${p.trendKg != null ? `<div>Trend ${fmtWeight(p.trendKg)}</div>` : ''}
      ${p.changeKg != null ? `<div class="${change.cls}">${change.text} since last</div>` : ''}
      <span class="wg-src ${p.scale ? 'scale' : ''}">${esc(sourceLabel(p))}</span>`;
  } else {
    tip.innerHTML = `<div class="wg-tip-date">${fmtDay(t.date)}</div>
      <div class="wg-tip-kg">${fmtWeight(t.kg)}</div>
      <div class="wg-tip-date">Trend · no weigh-in</div>`;
  }
  tip.hidden = false;

  // beside the guide line, level with the dot, flipped or clamped to stay inside the chart's box
  const wrap = tip.offsetParent.getBoundingClientRect();
  pt.x = cx; pt.y = cy;
  const at = pt.matrixTransform(ctm);
  const px = at.x - wrap.left, py = at.y - wrap.top, gap = 12;
  const tw = tip.offsetWidth, th = tip.offsetHeight;
  let left = px + gap;
  if (left + tw > wrap.width - 4) left = px - gap - tw;
  left = Math.max(4, Math.min(left, wrap.width - tw - 4));
  const top = Math.max(4, Math.min(py - th / 2, wrap.height - th - 4));
  tip.style.left = left + 'px';
  tip.style.top = top + 'px';
}

const chartSvg = document.getElementById('wgSvg');
chartSvg.addEventListener('pointermove', showHover);
chartSvg.addEventListener('pointerdown', showHover);   // a tap on a phone
// a finger lifting fires pointerleave too, so a tapped box stays until a tap elsewhere
chartSvg.addEventListener('pointerleave', e => { if (e.pointerType !== 'touch') hideHover(); });
document.addEventListener('pointerdown', e => { if (!chartSvg.contains(e.target)) hideHover(); });

const milestoneBox = document.getElementById('wgMilestones');
milestoneBox.addEventListener('change', async () => {
  weightSettings.milestoneLines = milestoneBox.checked;
  if (lastData) render(lastData);
  await fetch('/nutrition/api/weight/settings', {
    method: 'POST', headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ ...weightSettings }),
  });
});

// ── Init ──────────────────────────────────────────────────────────────
(async () => {
  const ws = await (await fetch('/nutrition/api/weight/settings')).json();
  weightSettings = ws;
  weightUnit = ws.unit || 'stlb';
  milestoneBox.checked = ws.milestoneLines !== false;
  loadGraph();
})();
