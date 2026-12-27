// While the AI writes a plan, or the workouts of the Workout builder: the time since the start and what it does now. At the end, open the plan, or
// load the page again, which then shows the workouts or says what went wrong.
(function () {
  const card = document.getElementById('planJob'), step = card.querySelector('[data-step]'), clock = card.querySelector('[data-clock]');
  const began = Date.now() - card.dataset.secs * 1000;
  let plan = null;
  function tick() {
    const s = Math.round((Date.now() - began) / 1000);
    clock.textContent = Math.floor(s / 60) + ':' + String(s % 60).padStart(2, '0');
  }
  tick();
  const ticking = setInterval(tick, 1000);
  followJob(card.dataset.job, () => {}, state => {
    clearInterval(ticking);
    card.classList.add('is-over');
    if (state === 'lost') {
      step.textContent = 'This page has no connection to Headwind. The work continues. Load the page again to see it.';
    } else if (plan) {
      step.textContent = 'Your plan is ready. Headwind opens it now.';
      setTimeout(() => { location.href = '/training/plan/' + plan; }, 1000);
    } else {
      location.reload();
    }
  }, progress => {
    plan = progress.plan || plan;
    if (progress.step && step.textContent !== progress.step) step.textContent = progress.step;
  });
})();
