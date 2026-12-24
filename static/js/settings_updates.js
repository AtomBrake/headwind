// Settings → Updates

function checkForUpdate() {
  var btn      = document.getElementById('update-btn');
  var badge    = document.getElementById('update-badge');
  btn.textContent = 'Checking…';
  btn.disabled = true;
  badge.style.display = 'none';
  badge.textContent = '';

  function show(text, bg, fg, url) {
    if (url) {      // the release's notes on GitHub
      var a = document.createElement('a');
      a.href = url; a.target = '_blank'; a.rel = 'noopener'; a.textContent = text; a.style.color = 'inherit';
      badge.appendChild(a);
    } else {
      badge.textContent = text;
    }
    badge.style.background = bg;
    badge.style.color = fg;
    badge.style.display = 'inline-block';
  }

  // services/update_check.check's answer, kept for the notice at the top of every page as the daily check's is
  fetch('/settings/version-check')
    .then(function(r) { return r.json(); })
    .then(function(data) {
      btn.textContent = 'Check for update';
      btn.disabled = false;
      var line = document.getElementById('update-line');
      if (line) line.textContent = 'Last checked just now.';
      if (data.error) {
        show(data.error, 'var(--raised-bg)', 'var(--text-muted)');
      } else if (data.newer) {
        show(data.channel === 'dev' ? 'Newer :dev build: ' + data.latest : 'Update available: v' + data.latest,
             'var(--due-soft)', 'var(--due)', data.url);
      } else if (data.detail) {
        show(data.detail, 'var(--raised-bg)', 'var(--text-muted)');
      } else if (data.kind === 'dev' && data.channel !== 'dev') {
        show('Dev build, ahead of v' + data.latest, 'var(--success-soft)', 'var(--success-text)', data.url);
      } else {
        show('Up to date', 'var(--success-soft)', 'var(--success-text)', data.url);
      }
    })
    .catch(function() {
      btn.textContent = 'Check for update';
      btn.disabled = false;
      show('The check failed', 'var(--raised-bg)', 'var(--text-muted)');
    });
}
