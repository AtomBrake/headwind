// The moving figures of the exercises (exercise_picture in templates/_training.html). A tap stops one and starts it again. For a person who asked
// their device for less motion, they start still, at half of the movement.
function playPicture(button) {
  var svg = button.querySelector('svg');
  if (svg.animationsPaused()) svg.unpauseAnimations(); else svg.pauseAnimations();
}

if (window.matchMedia('(prefers-reduced-motion: reduce)').matches) {
  document.querySelectorAll('svg.exercise-picture').forEach(function (svg) {
    var move = svg.querySelector('animate');
    svg.pauseAnimations();
    if (move) svg.setCurrentTime(parseFloat(move.getAttribute('dur')) / 2);
  });
}
