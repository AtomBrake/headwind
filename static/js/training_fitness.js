const FIT = JSON.parse(document.getElementById('fitnessData').textContent);
const muted = cssVar('--text-muted'), grid = cssVar('--border');
const line = (label, data, colour, more) => ({ label, data, borderColor: cssVar(colour), backgroundColor: cssVar(colour, 0.12), borderWidth: 2, pointRadius: 0, pointHitRadius: 8, tension: 0.2, ...more });
const legend = { position: 'bottom', labels: { color: muted, boxWidth: 12, font: { size: 11 } } };
const ticks = { color: muted, font: { size: 11 } };

new Chart(document.getElementById('formChart'), {
  type: 'line',
  data: {
    labels: FIT.days.map(d => fmtDate(d.date)),
    datasets: [line('Fitness', FIT.days.map(d => d.fitness), '--c-blue', { fill: true }), line('Fatigue', FIT.days.map(d => d.fatigue), '--c-orange', { borderWidth: 1 }),
               line('Form', FIT.days.map(d => d.form), '--c-green', { borderWidth: 1.5 })],
  },
  options: {
    maintainAspectRatio: false, animation: false, interaction: { mode: 'index', intersect: false },
    plugins: { legend, tooltip: { callbacks: { label: c => c.dataset.label + ': ' + Math.round(c.raw), footer: i => 'Load of the day: ' + Math.round(FIT.days[i[0].dataIndex].load) } } },
    scales: { x: { ticks: { ...ticks, maxTicksLimit: 8, maxRotation: 0 }, grid: { display: false } }, y: { ticks, grid: { color: grid } } },
  },
});

if (document.getElementById('curveChart')) {
  const label = s => s < 60 ? s + ' s' : s < 3600 ? s / 60 + ' min' : s / 3600 + ' h';
  const recent = new Map(FIT.recent.map(c => [c.secs, c.watts]));
  new Chart(document.getElementById('curveChart'), {
    type: 'line',
    data: {
      labels: FIT.best.map(c => label(c.secs)),
      datasets: [line('Last 90 days', FIT.best.map(c => recent.get(c.secs) ?? null), '--c-orange', { pointRadius: 3 }), line('Best', FIT.best.map(c => c.watts), '--c-blue', { pointRadius: 3 })],
    },
    options: {
      maintainAspectRatio: false, animation: false, interaction: { mode: 'index', intersect: false },
      plugins: { legend, tooltip: { callbacks: { label: c => c.dataset.label + ': ' + Math.round(c.raw) + ' W' } } },
      scales: { x: { ticks, grid: { display: false } }, y: { beginAtZero: true, ticks: { ...ticks, callback: v => v + ' W' }, grid: { color: grid } } },
    },
  });
}
