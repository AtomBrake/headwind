var FRIENDS = document.currentScript.dataset;      // createUrl, outNowUrl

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

document.getElementById('token-form').addEventListener('submit', function(e) {
  e.preventDefault();
  var form = this;
  fetch(FRIENDS.createUrl, { method: 'POST', body: new FormData(form) })
    .then(function(r) { if (!r.ok) throw new Error('HTTP ' + r.status); return r.json(); })
    .then(function(d) {
      document.getElementById('new-token-name').textContent = form.elements.name.value;
      document.getElementById('new-token-shares').textContent = sharesText(form);
      document.getElementById('new-token-qr').src = d.qr;
      document.getElementById('new-token-code').textContent = d.code;
      document.getElementById('new-token-url').textContent = d.url;
      document.getElementById('new-token-addr').textContent = d.url;
      document.getElementById('new-token-value').textContent = d.token;
      document.getElementById('new-token-warn').hidden = !homeOnly(d.url);
      document.getElementById('new-token').style.display = 'flex';
      form.reset();
    })
    .catch(function(err) { alert('Could not create the token: ' + err.message); });
});

// What a token form shares, in words: "your activities, segments and foods", or "nothing"
function sharesText(form) {
  var parts = [], el = form.elements;
  if (el.shareActivities.checked) parts.push('your activities');
  if (el.shareSegments.checked) parts.push('segments');
  if (el.shareFoods.checked) parts.push('foods');
  if (el.sharePhotos && el.sharePhotos.checked && el.shareActivities.checked) parts.push('the photos on your activities');
  if (el.shareOutNow && el.shareOutNow.checked) parts.push('when you\'re out now, with your live link');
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
    var sel = document.getElementById('rider-select');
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
    document.getElementById('form-token').value = data.token;
    document.getElementById('add-form').style.display = 'block';
  })
  .catch(function(e) {
    btn.textContent = 'Connect';
    btns.forEach(function(b) { b.disabled = false; });
    errEl.textContent = 'Connection failed: ' + e.message;
    errEl.style.display = 'block';
  });
}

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
