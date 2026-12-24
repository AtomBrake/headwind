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
      text.textContent = '✓ Comparison with your activities complete' + (found ? ': ' + found : '') + '.';
    } else {
      text.textContent = state === 'lost' ? 'The connection to Headwind stopped, but the comparison continues. Settings → Status and logs shows the result.'
                                          : 'The comparison stopped: ' + error + '. To do it again, use Rescan all activities on the Segments page.';
    }
  }, function (p) {
    if (p.text) found = p.text;
    else if (p.total) {
      at(Math.round(100 * p.done / p.total));
      text.textContent = 'Compared: ' + p.done.toLocaleString() + ' of the ' + p.total.toLocaleString() + ' activities that are near. You can leave this page.';
    }
  });
})();
