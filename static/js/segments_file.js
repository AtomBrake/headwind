// The Segments as a file page (templates/segments_file.html) after an import: how far matching the activities against the new segments has got
(function () {
  var box = document.getElementById('fileMatching');
  if (!box) return;
  var bar = document.getElementById('matchBar'), fill = document.getElementById('matchFill'), text = document.getElementById('matchText'), found = '';

  function at(pct) {
    fill.style.width = pct + '%';
    bar.setAttribute('aria-valuenow', pct);
  }

  followJob(box.dataset.job, function () {}, function (state, error) {
    if (state === 'done') {
      at(100);
      text.textContent = '✓ Matched your activities' + (found ? ': ' + found : '') + '.';
    } else {
      text.textContent = state === 'lost' ? 'Lost touch with Headwind: the matching carries on, and Tasks shows how it went.'
                                          : 'The matching stopped: ' + error + '. Rescan all activities, on the Segments page, does it again.';
    }
  }, function (p) {
    if (p.text) found = p.text;
    else if (p.total) {
      at(Math.round(100 * p.done / p.total));
      text.textContent = 'Matching your activities: ' + p.done.toLocaleString() + ' of the ' + p.total.toLocaleString() + ' near enough. You can leave this page.';
    }
  });
})();
