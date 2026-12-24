// Settings → Garmin

var GARMIN = document.currentScript.dataset;     // garminHistoryRunning

function garminSync() {
  var btn = document.getElementById('garminBtn');
  var status = document.getElementById('garminStatus');
  btn.disabled = true;
  status.textContent = 'Syncing…';
  status.style.color = 'var(--text-muted)';
  fetch('/garmin/sync', { method: 'POST' })
    .then(r => r.json())
    .then(d => {
      if (d.error) {
        status.textContent = 'Error: ' + d.error;
        status.style.color = 'var(--danger)';
      } else {
        status.textContent = '✓ Synced ' + d.synced + ' days';
        status.style.color = 'var(--success)';
      }
      btn.disabled = false;
    })
    .catch(() => {
      status.textContent = 'Request failed';
      status.style.color = 'var(--danger)';
      btn.disabled = false;
    });
}

var garminMfaToken = null;

function garminConnectStatusEl() { return document.getElementById('garminConnectStatus'); }
function showGarminConnectStatus(kind, text) {
  var el = garminConnectStatusEl();
  var colors = {ok: 'var(--success)', error: 'var(--danger)', pending: 'var(--warning)'};
  var bg = {ok: 'var(--success-soft)', error: 'var(--danger-soft)', pending: 'var(--warning-soft)'};
  el.style.display = 'block';
  el.style.color = colors[kind];
  el.style.background = bg[kind];
  el.style.border = '1px solid ' + colors[kind];
  el.textContent = text;
}

function garminConnect() {
  var form = document.getElementById('garminConnectBtn').closest('form');
  var email = form.querySelector('input[name="garminEmail"]').value.trim();
  var password = form.querySelector('input[name="garminPassword"]').value;
  if (!email || !password) {
    showGarminConnectStatus('error', 'Enter your Garmin email and password first.');
    return;
  }
  var btn = document.getElementById('garminConnectBtn');
  btn.disabled = true;
  showGarminConnectStatus('pending', 'Connecting to Garmin…');
  fetch('/garmin/connect', {
    method: 'POST',
    headers: {'Content-Type': 'application/json'},
    body: JSON.stringify({email: email, password: password}),
  })
  .then(r => r.json())
  .then(data => {
    btn.disabled = false;
    if (data.error) {
      showGarminConnectStatus('error', data.error);
      return;
    }
    if (data.needs_mfa) {
      garminMfaToken = data.token;
      var box = document.getElementById('garminMfaBox');
      box.style.display = 'flex';
      box.style.alignItems = 'center';
      showGarminConnectStatus('pending', 'Garmin needs a verification code. Look at your phone or email.');
      document.getElementById('garminMfaCode').focus();
      return;
    }
    if (data.ok) {
      showGarminConnectStatus('ok', 'Garmin connected. The page loads again…');
      setTimeout(() => location.reload(), 800);
    }
  })
  .catch(() => {
    btn.disabled = false;
    showGarminConnectStatus('error', 'Headwind did not reply. Check your connection and try again.');
  });
}

function garminSignOut(btn) {
  btn.disabled = true;
  fetch('/garmin/disconnect', { method: 'POST' })
    .then(r => r.json())
    .then(() => location.reload())
    .catch(() => {
      btn.disabled = false;
      showGarminConnectStatus('error', 'Headwind did not reply. Check your connection and try again.');
    });
}

// Saved as it's ticked, by a route of its own (routes/garmin.gear_switch)
function garminGearSwitch(box) {
  var status = document.getElementById('garminGearStatus');
  box.disabled = true;
  fetch('/garmin/gear', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ on: box.checked }) })
    .then(r => { if (!r.ok) throw new Error(); status.textContent = box.checked ? 'Saved. It is on from the next sync.' : 'Saved. It is off.'; })
    .catch(() => { box.checked = !box.checked; status.textContent = 'Not saved. Check your connection and try again.'; })
    .finally(() => { box.disabled = false; });
}

function garminVerifyMfa() {
  var code = document.getElementById('garminMfaCode').value.trim();
  if (!code || !garminMfaToken) return;
  showGarminConnectStatus('pending', 'Verifying…');
  fetch('/garmin/connect/mfa', {
    method: 'POST',
    headers: {'Content-Type': 'application/json'},
    body: JSON.stringify({token: garminMfaToken, code: code}),
  })
  .then(r => r.json())
  .then(data => {
    if (data.error) {
      showGarminConnectStatus('error', data.error + '. Check the code and try again.');
      return;
    }
    if (data.ok) {
      document.getElementById('garminMfaBox').style.display = 'none';
      showGarminConnectStatus('ok', 'Garmin connected. The page loads again…');
      setTimeout(() => location.reload(), 800);
    }
  })
  .catch(() => {
    showGarminConnectStatus('error', 'Headwind did not reply. Check your connection and try again.');
  });
}

function garminHistory() {
  var btn = document.getElementById('garminHistoryBtn');
  btn.disabled = true;
  fetch('/garmin/history', {
    method: 'POST',
    headers: {'Content-Type': 'application/json'},
    body: JSON.stringify({range: document.getElementById('garminHistoryRange').value}),
  })
  .then(r => r.json())
  .then(d => {
    btn.disabled = false;
    if (d.error) { showGarminConnectStatus('error', d.error); return; }
    document.getElementById('garminHistoryAsk').style.display = 'none';
    showGarminHistory(d);
    pollGarminHistory();
  })
  .catch(() => {
    btn.disabled = false;
    showGarminConnectStatus('error', 'Headwind did not reply. Check your connection and try again.');
  });
}

function showGarminHistory(d) {
  var el = document.getElementById('garminHistoryStatus');
  if (!el || !d.from) return;
  el.style.display = 'block';
  el.firstChild.textContent = (d.status || '') + ' ';
}

var garminHistoryTimer = null;
function pollGarminHistory() {
  clearTimeout(garminHistoryTimer);
  fetch('/garmin/history').then(r => r.json()).then(d => {
    showGarminHistory(d);
    if (d.from && !d.done) garminHistoryTimer = setTimeout(pollGarminHistory, 15000);
  }).catch(() => {});
}
if (GARMIN.garminHistoryRunning) pollGarminHistory();

function updateGarminMode(mode) {
  var actBtn = document.getElementById('garminActivityBtn');
  if (actBtn) actBtn.style.display = mode === 'full' ? 'inline-flex' : 'none';
}


function garminActivitySync() {
  var btn    = document.getElementById('garminActivityBtn');
  var status = document.getElementById('garminActivityStatus');
  btn.disabled = true;
  status.style.display = 'block';
  status.style.color   = 'var(--text-muted)';
  status.textContent   = 'Connecting to Garmin…';

  function failed(msg) {
    status.textContent = 'Error: ' + msg;
    status.style.color = 'var(--danger)';
    btn.disabled = false;
  }
  // The sync runs in the background (services/jobs.py): leaving the page doesn't stop it, and Settings → Status and logs shows how it went
  fetch('/garmin/sync-activities', { method: 'POST' }).then(function (r) { return r.json(); }).then(function (r) {
    if (!r.job) return failed(r.error || 'could not start the sync');
    var shown = false;
    followJob(r.job, function (d) {
      if (d.error) {
        shown = true;
        failed(d.error);
      } else if (d.done) {
        shown = true;
        status.textContent = '✓ Imported ' + d.imported + ' activit' + (d.imported === 1 ? 'y' : 'ies') + (d.skipped ? ', ' + d.skipped + ' skipped' : '');
        status.style.color = 'var(--success)';
        btn.disabled = false;
      } else if (d.msg) {
        status.textContent = d.msg;
      } else if (d.imported !== undefined) {
        status.textContent = 'Importing… ' + d.imported + ' done, ' + d.skipped + ' skipped';
      }
    }, function (state, error) {
      if (!shown) failed(error || 'the sync stopped');
    });
  }).catch(function () { failed('the connection stopped'); });
}
