// The Share dialog on a route's and an activity's page (templates/_share.html, routes/share_links.py): makes a link, lists the working ones
// with Copy, Send (the phone's share sheet) and Switch off, and hands the GPX file itself to the share sheet where the browser can.
// The file is fetched as the dialog opens: a share sheet only opens straight from a tap, not after waiting for a download.
var SHARE_URL = document.currentScript.dataset.url;
var _shareFile = null, _shareFileFor = 0;

function shareEl(id) { return document.getElementById(id); }

function shareError(text) {
  shareEl('shareError').textContent = text || '';
  shareEl('shareError').hidden = !text;
}

function shareAsk(url, body) {
  var opts = { headers: { Accept: 'application/json' } };
  if (body) opts = { method: 'POST', headers: { 'Content-Type': 'application/json', Accept: 'application/json' }, body: JSON.stringify(body) };
  return fetch(url, opts).then(function (r) {
    return r.json().catch(function () { return {}; }).then(function (d) {
      if (!r.ok) throw new Error(d.error || 'That didn’t work. Try again.');
      return d;
    });
  });
}

function openShare() {
  shareError('');
  shareEl('shareDialog').showModal();
  shareAsk(SHARE_URL).then(function (d) {
    shareEl('shareAll').hidden = d.hidden;
    shareEl('shareCut').hidden = !d.cut;
    shareEl('shareNoZones').hidden = d.cut || d.hidden;
    shareEl('shareForm').hidden = !!d.why;
    shareEl('shareWhy').hidden = !d.why;
    shareEl('shareWhy').firstElementChild.textContent = d.why || '';
    if (d.hidden) { shareError('All of it is inside your privacy zones, so there is nothing to share.'); return; }
    drawShareLinks(d.links);
    shareFile();
  }).catch(function (e) { shareError(e.message); });
}

function closeShare() { shareEl('shareDialog').close(); }

function makeShare(e) {
  e.preventDefault();
  var btn = shareEl('shareMake'), days = shareEl('shareDays').value;
  btn.disabled = true;
  shareError('');
  shareAsk(SHARE_URL, { name: shareEl('shareName').value, days: days ? Number(days) : null })
    .then(function (d) {
      drawShareLinks(d.links);
      var first = shareEl('shareLinks').querySelector('input');
      if (first) { first.focus(); first.select(); }
    })
    .catch(function (err) { shareError(err.message); })
    .finally(function () { btn.disabled = false; });
  return false;
}

function shareButton(text, cls, onClick) {
  var b = document.createElement('button');
  b.type = 'button';
  b.className = 'btn btn-sm ' + cls;
  b.textContent = text;
  b.addEventListener('click', function () { onClick(b); });
  return b;
}

function drawShareLinks(links) {
  var box = shareEl('shareLinks');
  box.textContent = '';
  shareEl('shareHave').hidden = !links.length;
  links.forEach(function (l) {
    var row = document.createElement('div'), name = document.createElement('div'), hint = document.createElement('div');
    row.className = 'share-link';
    name.textContent = l.name;
    hint.className = 'hint';
    hint.textContent = 'Made ' + l.created + (l.expires ? ', works until ' + l.expires : ', works until you switch it off');
    row.append(name, hint);
    var actions = document.createElement('div');
    actions.className = 'form-actions';
    if (l.url) {
      var field = document.createElement('input');
      field.type = 'text';
      field.readOnly = true;
      field.value = l.url;
      field.setAttribute('aria-label', 'Link to ' + l.name);
      row.append(field);
      actions.append(shareButton('Copy', 'btn-secondary', function (b) { copyShare(field, b); }));
      if (navigator.share) actions.append(shareButton('Send', 'btn-secondary', function () { sendShare({ title: l.name, url: l.url }); }));
    }
    actions.append(shareButton('Switch off', 'btn-danger-quiet', function (b) { endShare(l, b); }));
    row.append(actions);
    box.append(row);
  });
}

function copyShare(field, btn) {
  function done() {
    btn.textContent = 'Copied';
    setTimeout(function () { btn.textContent = 'Copy'; }, 1500);
  }
  function byHand() { field.focus(); field.select(); if (document.execCommand('copy')) done(); }      // http: no clipboard API
  if (navigator.clipboard) navigator.clipboard.writeText(field.value).then(done, byHand);
  else byHand();
}

function endShare(l, btn) {
  if (!confirm('Switch off the link ' + l.name + '? Anyone who opens it will see that it has ended. This cannot be undone.')) return;
  btn.disabled = true;
  shareAsk('/shares/' + l.id + '/off', {})
    .then(function () { return shareAsk(SHARE_URL); })
    .then(function (d) { drawShareLinks(d.links); })
    .catch(function (e) { btn.disabled = false; shareError(e.message); });
}

function sendShare(what) {
  navigator.share(what).catch(function (e) {
    if (e.name !== 'AbortError') shareError('This browser wouldn’t share it. Copy the link or download the file instead.');   // AbortError: closed without choosing
  });
}

// ── The GPX file, as a link would serve it ──
function shareFile() {
  var name = shareEl('shareName').value.trim(), url = SHARE_URL + '/route.gpx?name=' + encodeURIComponent(name), mine = ++_shareFileFor;
  shareEl('shareFileGet').href = url;
  _shareFile = null;
  if (!navigator.share || !navigator.canShare || !window.File) return;
  shareEl('shareFileSend').disabled = true;
  fetch(url).then(function (r) { if (!r.ok) throw new Error(r.status); return r.blob(); }).then(function (blob) {
    if (mine !== _shareFileFor) return;                   // renamed since
    var base = (name || 'Shared route').replace(/[\\/:*?"<>|]+/g, ' ').trim() || 'route';
    // Not every phone's sheet takes application/gpx+xml: plain XML is the same file under a type more of them do
    ['application/gpx+xml', 'text/xml'].some(function (type) {
      var f = new File([blob], base + '.gpx', { type: type });
      if (!navigator.canShare({ files: [f] })) return false;
      _shareFile = f;
      return true;
    });
    shareEl('shareFileSend').hidden = !_shareFile;
    shareEl('shareFileSend').disabled = false;
  }).catch(function () { shareEl('shareFileSend').hidden = true; });
}

function sendFile() { if (_shareFile) sendShare({ files: [_shareFile] }); }
