// The "Check" button beside the outside address (Settings and the setup wizard). It loads the address from this browser, because the server
// often can't reach its own public address (no hairpin NAT). The answer is opaque (no-cors), so this only says something answered there.
function checkAddress(inputId, outId) {
  var out = document.getElementById(outId);
  var url = (document.getElementById(inputId).value || '').trim().replace(/\/+$/, '');
  function say(kind, text) { out.style.color = kind === 'ok' ? 'var(--success)' : 'var(--danger)'; out.textContent = text; }
  if (!/^https?:\/\/[^\s\/?#]+/.test(url)) { say('bad', 'First type the full address, which starts with https://'); return; }
  if (location.protocol === 'https:' && url.indexOf('http:') === 0) {
    say('bad', "This page uses https, thus the browser cannot load an http address to check it."); return;
  }
  out.style.color = 'var(--text-muted)'; out.textContent = 'Checking…';
  var ctl = window.AbortController ? new AbortController() : null;
  var timer = setTimeout(function () { if (ctl) ctl.abort(); }, 8000);
  fetch(url + '/api/v1/ping', {mode: 'no-cors', cache: 'no-store', credentials: 'omit', signal: ctl ? ctl.signal : undefined})
    .then(function () { say('ok', 'The address replied to this browser. To make sure that it works from outside, also try it from your phone on mobile data.'); })
    .catch(function () { say('bad', "This browser got no reply from the address. Check the address, and make sure that your tunnel or reverse proxy runs."); })
    .finally(function () { clearTimeout(timer); });
}
