// Settings → Backup and export

// A backup, or the zip of every activity, being made: the page reloads when it's ready
document.querySelectorAll('[data-poll]').forEach(function (el) {
  (function poll() {
    setTimeout(function () {
      fetch(el.dataset.poll).then(function (r) { return r.json(); })
        .then(function (s) {
          if (s.state !== 'running') { location.reload(); return; }
          var shown = el.querySelector('[data-progress]');
          if (s.progress && shown) shown.textContent = s.progress;
          poll();
        })
        .catch(poll);
    }, 2000);
  })();
});

// A token for a script that fetches backups: shown once, from the answer
function makeBackupToken(event) {
  event.preventDefault();
  var name = document.getElementById('backupTokenName');
  fetch('/settings/backup/tokens', { method: 'POST', body: new URLSearchParams({ name: name.value, password: passwordAgain('backupTokenPassword') }) })
    .then(function (r) { if (!r.ok && r.status !== 403) throw new Error(); return r.json(); })
    .then(function (made) {
      if (made.need_password) { askPassword('backupTokenPassword', made.error); return; }
      hidePassword('backupTokenPassword');
      if (!made.token) throw new Error();
      document.getElementById('backupToken').value = made.token;
      document.getElementById('backupTokenMade').hidden = false;
      name.value = '';
    })
    .catch(function () { alert('Headwind could not make a token. Load the page again and try again.'); });
}

function copyBackupToken(btn) {
  var field = document.getElementById('backupToken');
  function done() {
    btn.textContent = 'Copied';
    setTimeout(function () { btn.textContent = 'Copy'; }, 1500);
  }
  function byHand() { field.focus(); field.select(); if (document.execCommand('copy')) done(); }      // http: no clipboard API
  if (navigator.clipboard) navigator.clipboard.writeText(field.value).then(done, byHand);
  else byHand();
}

// stored in UTC: shown in this browser's time
document.querySelectorAll('[data-backup-when]').forEach(function (el) {
  var d = new Date(el.dataset.backupWhen);
  if (!isNaN(d)) el.textContent = 'on ' + d.getDate() + ' ' + _MONTHS[d.getMonth()] + ' at ' + d.toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' });
});
