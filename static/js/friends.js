var FRIENDS = document.currentScript.dataset;      // createUrl, outNowUrl, scannerUrl

function copyToken(text, btn) {
  if (navigator.clipboard) {
    navigator.clipboard.writeText(text).then(function() {
      btn.textContent = 'Copied!';
      setTimeout(function() { btn.textContent = 'Copy'; }, 1500);
    });
  } else {
    var ta = document.createElement('textarea');
    ta.value = text;
    ta.style.position = 'fixed';
    ta.style.opacity = '0';
    document.body.appendChild(ta);
    ta.select();
    document.execCommand('copy');
    document.body.removeChild(ta);
    btn.textContent = 'Copied!';
    setTimeout(function() { btn.textContent = 'Copy'; }, 1500);
  }
}

// Quick ranges, on the new-token form and each Edit form: fill "Activities from", leave "to" open so new activities keep flowing.
document.querySelectorAll('.fr-quick [data-range]').forEach(function(btn) {
  btn.addEventListener('click', function() {
    var form = btn.closest('form');
    var r = btn.dataset.range, d = new Date(), since = '';
    if (r !== 'all') {
      if (r !== 'today') d.setMonth(d.getMonth() - parseInt(r, 10));
      since = d.getFullYear() + '-' + String(d.getMonth() + 1).padStart(2, '0') + '-' + String(d.getDate()).padStart(2, '0');
    }
    form.sinceDate.value = since;
    form.untilDate.value = '';
    [form.sinceDate, form.untilDate].forEach(function(el) { el.dispatchEvent(new Event('input', { bubbles: true })); });
  });
});

// The row under a friend that asks before removing them (and whether to keep their segments): the × and its Cancel open and close it
function toggleRow(id) {
  var row = document.getElementById(id);
  row.hidden = !row.hidden;
  document.querySelectorAll('[aria-controls="' + id + '"]').forEach(function(b) { b.setAttribute('aria-expanded', String(!row.hidden)); });
}

function toggleEdit(btn, id) {
  var row = document.getElementById(id);
  row.hidden = !row.hidden;
  btn.setAttribute('aria-expanded', String(!row.hidden));
  btn.textContent = row.hidden ? 'Edit' : 'Close';
}

// ── The code just made: shown once, works once, for 15 minutes ──
var SHOWN = null;       // {id, name, shares, ends (Date.now() when it runs out)}

function el(id) { return document.getElementById(id); }

function postJson(url, body) {
  return fetch(url, { method: 'POST', body: body, headers: { 'Accept': 'application/json' } }).then(function(r) {
    return r.json().catch(function() { return {}; }).then(function(d) {
      if (!r.ok) throw new Error(d.error || 'HTTP ' + r.status);
      return d;
    });
  });
}

function showCode(d, name, shares) {
  SHOWN = { id: d.id, name: name, shares: shares, ends: Date.now() + d.expires_in * 1000 };
  el('new-token-name').textContent = name;
  el('new-token-shares').textContent = shares;
  el('new-token-qr').src = d.qr;
  el('new-token-code').textContent = d.code;
  el('new-token-expires').textContent = d.expires;
  el('new-token-url').textContent = d.url;
  el('new-token-warn').hidden = !homeOnly(d.url);
  el('new-token-old').hidden = false;
  el('new-token-plain-box').hidden = true;
  el('new-token').style.display = 'flex';
  codeWorks(true);
  tickCode();
}

// The parts about a code that works, or the note that it has run out and the button for a new one
function codeWorks(on) {
  document.querySelectorAll('#new-token .fr-live-code').forEach(function(e) { e.hidden = !on; e.style.display = on ? '' : 'none'; });
  el('new-token-over').hidden = el('new-token-again').hidden = on;
}

function tickCode() {
  if (!SHOWN || !SHOWN.ends) return;
  var secs = Math.ceil((SHOWN.ends - Date.now()) / 1000);
  if (secs <= 0) {
    SHOWN.ends = null;
    codeWorks(false);
    return;
  }
  el('new-token-left').textContent = secs >= 60 ? Math.ceil(secs / 60) + ' min left' : secs + ' s left';
}
setInterval(tickCode, 1000);

document.getElementById('token-form').addEventListener('submit', function(e) {
  e.preventDefault();
  var form = this;
  postJson(FRIENDS.createUrl, new FormData(form))
    .then(function(d) {
      showCode(d, form.elements.name.value, sharesText(form));
      form.reset();
    })
    .catch(function(err) { alert('Headwind could not make the code: ' + err.message); });
});

// New code for one that ran out or got lost, sharing the same
function renewCode(id, btn) {
  btn.disabled = true;
  makeAnother(id, btn.dataset.name, sharesText(document.querySelector('#edit-' + id + ' form')))
    .then(function() { btn.disabled = false; el('new-token').scrollIntoView({ block: 'center' }); });
}

function renewShown() { makeAnother(SHOWN.id, SHOWN.name, SHOWN.shares); }

function makeAnother(id, name, shares) {
  return postJson(FRIENDS.createUrl + '/' + id + '/code')
    .then(function(d) { showCode(d, name, shares); })
    .catch(function(err) { alert(err.message); });
}

// For a friend whose Headwind is too old for a one-time code: the address and a real token, only when asked for
function showPlainToken() {
  if (!confirm('Make a token for ' + SHOWN.name + '? The code then stops working. Each person who sees the token can read what it shares, until you revoke it.')) return;
  postJson(FRIENDS.createUrl + '/' + SHOWN.id + '/plain')
    .then(function(d) {
      SHOWN.ends = null;
      codeWorks(false);
      el('new-token-over').hidden = el('new-token-again').hidden = el('new-token-old').hidden = true;
      el('new-token-addr').textContent = d.url;
      el('new-token-value').textContent = d.token;
      el('new-token-plain-box').hidden = false;
    })
    .catch(function(err) { alert(err.message); });
}

// A code in the list that runs out while the page is open
document.querySelectorAll('[data-code-secs]').forEach(function(s) {
  setTimeout(function() { s.textContent = 'The code expired before it was used'; }, s.dataset.codeSecs * 1000);
});

// What a token form shares, in words: "your activities, segments and foods", or "nothing"
function sharesText(form) {
  var parts = [], el = form.elements;
  if (el.shareActivities.checked) parts.push('your activities');
  if (el.shareSegments.checked) parts.push('segments');
  if (el.shareFoods.checked) parts.push('foods');
  if (el.sharePhotos && el.sharePhotos.checked && el.shareActivities.checked) parts.push('the photos on your activities');
  if (el.shareOutNow && el.shareOutNow.checked) parts.push('when you are out, with your live link');
  return parts.length ? parts.slice(0, -1).join(', ') + (parts.length > 1 ? ' and ' : '') + parts[parts.length - 1] : 'nothing';
}

// An address a friend's instance can't reach from outside: plain http, or a local name or private IP.
function homeOnly(url) {
  var host;
  try { host = new URL(url).hostname; } catch (e) { return true; }
  return !url.startsWith('https://') || host === 'localhost' || host.endsWith('.local')
      || /^(127\.|10\.|192\.168\.|172\.(1[6-9]|2\d|3[01])\.)/.test(host);
}

function probeInstance(via) {
  var body  = via === 'code'
    ? {code: document.getElementById('probe-code').value.trim()}
    : {url: document.getElementById('probe-url').value.trim().replace(/\/+$/, ''), token: document.getElementById('probe-token').value.trim()};
  var btns  = document.querySelectorAll('.probe-btn');
  var btn   = btns[via === 'code' ? 0 : 1];
  var errEl = document.getElementById('probe-error');
  if (!(body.code || body.url)) {
    errEl.textContent = via === 'code' ? 'Paste their code first' : 'Enter a URL first';
    errEl.style.display = 'block';
    return;
  }

  btn.textContent = 'Connecting…';
  btns.forEach(function(b) { b.disabled = true; });
  errEl.style.display = 'none';
  document.getElementById('add-form').style.display = 'none';

  fetch('/friends/probe', {
    method: 'POST',
    headers: {'Content-Type': 'application/json'},
    body: JSON.stringify(body)
  })
  .then(r => r.json())
  .then(data => {
    btn.textContent = 'Connect';
    btns.forEach(function(b) { b.disabled = false; });
    if (data.error) {
      errEl.textContent = data.error;
      errEl.style.display = 'block';
      return;
    }
    var riders = data.riders || [];
    // Only a Headwind from before 1.0 can hold several athletes: any other has one, so there's nothing to ask
    var sel = document.getElementById('rider-select');
    sel.disabled = document.getElementById('rider-field').hidden = riders.length < 2;
    sel.innerHTML = '';
    riders.forEach(function(r) {
      var opt = document.createElement('option');
      opt.value = (r.name === 'Default rider') ? '' : r.name;
      opt.textContent = r.name + (r.isDefault ? ' (default)' : '');
      sel.appendChild(opt);
    });

    // Auto-fill display name from first rider
    var firstName = (riders[0] && riders[0].name !== 'Default rider') ? riders[0].name : '';
    document.getElementById('form-name').value = firstName;

    // Update display name when rider selection changes
    sel.onchange = function() {
      var picked = riders.find(function(r) { return (r.name === 'Default rider' ? '' : r.name) === sel.value; });
      if (picked && picked.name !== 'Default rider') {
        document.getElementById('form-name').value = picked.name;
      }
    };

    document.getElementById('form-url').value = data.url;
    document.getElementById('form-token').value = data.token || '';
    document.getElementById('form-code').value = data.code || '';      // a one-time code: used up by Add & Sync
    document.getElementById('add-form').style.display = 'block';
  })
  .catch(function(e) {
    btn.textContent = 'Connect';
    btns.forEach(function(b) { b.disabled = false; });
    errEl.textContent = 'Connection failed: ' + e.message;
    errEl.style.display = 'block';
  });
}

// ── Scan QR code: the camera reads a friend's code, then it's as if it had been pasted ──
// html5-qrcode uses the browser's own BarcodeDetector where there is one, and its own decoder in Safari and Firefox. It's loaded at the
// first scan, as it's large and most visits never scan.
var SCAN_HINT = 'Point the camera at the QR code on the screen of your friend.';
var _scanLib = null, _scanTurn = 0;     // a new turn for each opening and closing: a camera that starts late sees that its turn is over

function scanLibrary() {
  if (!_scanLib) {
    _scanLib = new Promise(function(done, fail) {
      var s = document.createElement('script');
      s.src = FRIENDS.scannerUrl;
      s.onload = done;
      s.onerror = function() { _scanLib = null; s.remove(); fail(new Error('Headwind could not load the scanner. Try again.')); };
      document.head.appendChild(s);
    });
  }
  return _scanLib;
}

function isFriendCode(text) { return /^\s*(hwfc_|headwind:\/\/friend\/?\?)/i.test(text); }

function scanProblem(e) {
  var name = String((e && e.name) || e);
  if (/NotAllowed|Permission/i.test(name)) return 'The browser does not permit the camera. Permit it for this site, or paste the code.';
  if (/NotFound|Overconstrained/i.test(name)) return 'This device has no camera that Headwind can use. Paste the code.';
  if (/NotReadable/i.test(name)) return 'A different app uses the camera. Close that app and try again, or paste the code.';
  return (e && e.message) || 'The camera did not start. Paste the code.';
}

function openScan() {
  var turn = ++_scanTurn, view = el('scan-view');
  view.textContent = '';
  view.hidden = false;
  el('scan-hint').textContent = 'The camera starts…';
  el('scan-dialog').showModal();
  if (!navigator.mediaDevices || !navigator.mediaDevices.getUserMedia) {      // browsers give a page the camera on https (or localhost) only
    scanStopped('The browser permits the camera only on an https address. Open Headwind on its https address, or paste the code.');
    return;
  }
  scanLibrary().then(function() {
    if (turn !== _scanTurn) return;
    var box = document.createElement('div');            // one for each scan: the last one may still be stopping in its own
    box.id = 'scan-camera-' + turn;
    view.appendChild(box);
    var camera = new Html5Qrcode(box.id, { formatsToSupport: [Html5QrcodeSupportedFormats.QR_CODE], verbose: false });
    var started = camera.start({ facingMode: 'environment' }, { fps: 10 }, function(text) {
      if (turn !== _scanTurn) return;
      if (!isFriendCode(text)) {
        el('scan-hint').textContent = 'That is not a friend code from Headwind. ' + SCAN_HINT;
        return;
      }
      closeScan();
      el('probe-code').value = text.trim();
      probeInstance('code');
    }, function() {});                                  // called for each frame with no code in it
    el('scan-dialog').addEventListener('close', function() {
      started.then(function() { return camera.stop(); }).catch(function() {}).then(function() { box.remove(); });
    }, { once: true });
    return started.then(function() { if (turn === _scanTurn) el('scan-hint').textContent = SCAN_HINT; });
  }).catch(function(e) { if (turn === _scanTurn) scanStopped(scanProblem(e)); });
}

function scanStopped(why) {
  el('scan-view').hidden = true;
  el('scan-hint').textContent = why;
}

function closeScan() { el('scan-dialog').close(); }
el('scan-dialog').addEventListener('close', function() { _scanTurn++; });      // Cancel, Escape, or a code that was read

function syncFriend(fid, btn) {
  btn.textContent = 'Syncing…';
  btn.disabled = true;
  fetch('/friends/' + fid + '/sync', { method: 'POST' })
    .then(r => r.json())
    .then(d => d.running ? waitForSync(fid, btn) : syncDone(btn, d))
    .catch(e => { btn.textContent = 'Failed'; btn.disabled = false; });
}

// The sync runs in the background (a first one can take minutes): ask how it's going every 2 seconds
function waitForSync(fid, btn) {
  btn.textContent = 'Syncing…';
  btn.disabled = true;
  fetch('/friends/' + fid + '/sync/status')
    .then(r => r.json())
    .then(d => d.running ? setTimeout(() => waitForSync(fid, btn), 2000) : syncDone(btn, d))
    .catch(e => setTimeout(() => waitForSync(fid, btn), 5000));
}

function syncDone(btn, d) {
  btn.textContent = d.ok ? (d.synced ? '✓ ' + d.synced + ' new or changed' : '✓ Nothing new') : ('Error: ' + d.error);
  setTimeout(() => { btn.textContent = 'Sync'; btn.disabled = false; }, 3000);
  if (d.ok) setTimeout(() => location.reload(), 1200);
}

// A sync that was already running when the page loaded
document.querySelectorAll('button[data-syncing]').forEach(b => waitForSync(b.dataset.syncing, b));
function copyFrom(id, btn) { copyToken(document.getElementById(id).textContent, btn); }

// Friends out now, with a live tracking link running: asked of their Headwinds through ours (/friends/out-now) when the page opens and each
// minute while it's in view. Built with textContent, as it comes from other servers.
var FRIEND_NAMES = JSON.parse(document.getElementById('friendNames').textContent);

function showOutNow(d) {
  var box = document.getElementById('outNow');
  box.textContent = '';
  var ids = Object.keys((d && d.friends) || {}).filter(function(id) { return FRIEND_NAMES[id]; });
  ids.sort(function(a, b) { return FRIEND_NAMES[a].localeCompare(FRIEND_NAMES[b]); });
  ids.forEach(function(id) {
    d.friends[id].forEach(function(o) {
      var row = document.createElement('div');
      row.className = 'flash flash-success fr-out';
      var dot = document.createElement('span');
      dot.className = 'fr-dot';
      row.appendChild(dot);
      var text = document.createElement('span');
      var name = document.createElement('b');
      name.textContent = FRIEND_NAMES[id];
      text.appendChild(name);
      text.appendChild(document.createTextNode(' is out now: ' + (o.icon ? o.icon + ' ' : '') + o.sport + (o.since ? ', since ' + o.since : '')));
      row.appendChild(text);
      if (o.url) {
        var a = document.createElement('a');
        a.href = o.url;
        a.target = '_blank';
        a.rel = 'noopener noreferrer';
        a.textContent = 'Follow live';
        row.appendChild(document.createTextNode(' · '));
        row.appendChild(a);
      }
      box.appendChild(row);
    });
  });
  box.hidden = !box.childNodes.length;
}

function askOutNow() {
  if (!Object.keys(FRIEND_NAMES).length || document.hidden) return;
  fetch(FRIENDS.outNowUrl, { headers: { 'Accept': 'application/json' } })
    .then(function(r) { return r.ok ? r.json() : null; })
    .then(function(d) { if (d) showOutNow(d); })
    .catch(function() {});
}
askOutNow();
setInterval(askOutNow, 60000);
document.addEventListener('visibilitychange', function() { if (!document.hidden) askOutNow(); });
