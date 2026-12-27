// While the AI writes a plan, or the workouts of the Workout builder: open the plan when it's there, or load the page again, which then shows the
// workouts or says what went wrong.
(function () {
  let plan = null;
  followJob(document.getElementById('planJob').dataset.job, () => {}, state => {
    if (state === 'lost') return;
    if (plan) location.href = '/training/plan/' + plan;
    else location.reload();
  }, progress => { plan = progress.plan || plan; });
})();
