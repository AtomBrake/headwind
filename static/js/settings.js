// Every page of Settings (templates/settings/): the search box, the way to a setting from it, and what the smaller pages need.

// ── Find a setting ── the index is services/settings_pages.search_index
(function () {
  var box = document.getElementById('settingsSearch'), out = document.getElementById('settingsFound');
  var data = document.getElementById('settingsIndex');
  if (!box || !data) return;
  var index = JSON.parse(data.textContent), at = -1;

  // Every word typed has to begin a word of the setting's name, its page or its other words. A name that matches comes first.
  function words(s) { return s.toLowerCase().split(/[^a-z0-9.]+/).filter(Boolean); }
  function starts(list, w) { return list.some(function (x) { return x.indexOf(w) === 0; }); }
  function find(typed) {
    var want = words(typed);
    if (!want.length) return [];
    return index.map(function (s, i) {
      var name = words(s.label), all = name.concat(words(s.page), words(s.words));
      if (!want.every(function (w) { return starts(all, w); })) return null;
      return { s: s, i: i, named: want.filter(function (w) { return starts(name, w); }).length };
    }).filter(Boolean).sort(function (a, b) { return b.named - a.named || a.i - b.i; }).slice(0, 8).map(function (m) { return m.s; });
  }

  function mark(n) {
    var rows = out.querySelectorAll('a');
    at = rows.length ? (n + rows.length) % rows.length : -1;
    rows.forEach(function (a, i) { a.setAttribute('aria-selected', i === at); });
    if (at >= 0) box.setAttribute('aria-activedescendant', rows[at].id); else box.removeAttribute('aria-activedescendant');
  }

  function show() {
    var found = find(box.value);
    out.textContent = '';
    found.forEach(function (s, i) {
      var a = document.createElement('a'), where = document.createElement('span');
      a.href = s.url; a.id = 'settingsFound' + i; a.setAttribute('role', 'option');
      a.textContent = s.label;
      where.textContent = s.page;
      a.append(where);
      a.addEventListener('click', function () { remember(s.url); });
      out.append(a);
    });
    if (!found.length && box.value.trim()) {
      var none = document.createElement('p');
      none.className = 'hint';
      none.textContent = 'No setting found. Try a different word.';
      out.append(none);
    }
    out.hidden = !box.value.trim();
    box.setAttribute('aria-expanded', String(!out.hidden));
    mark(found.length ? 0 : -1);
  }

  // The page it leads to points the setting out (below); one on this page is only a change of #
  function remember(url) {
    try { sessionStorage.setItem('hwSetting', url.split('#')[1] || ''); } catch (e) {}
    out.hidden = true;
    box.value = '';
    setTimeout(pointOut, 50);
  }

  box.addEventListener('input', show);
  box.addEventListener('keydown', function (e) {
    if (e.key === 'ArrowDown') { mark(at + 1); e.preventDefault(); }
    else if (e.key === 'ArrowUp') { mark(at - 1); e.preventDefault(); }
    else if (e.key === 'Escape') { box.value = ''; show(); }
    else if (e.key === 'Enter') { var a = out.querySelectorAll('a')[at]; if (a) a.click(); e.preventDefault(); }
  });
  document.addEventListener('click', function (e) { if (!e.target.closest('.settings-search')) out.hidden = true; });
})();

// The setting the address names: opened if it's folded away, and pointed out when the search led here
function showNamed() {
  var el = location.hash.length > 1 && document.getElementById(decodeURIComponent(location.hash.slice(1)));
  if (!el) return null;
  var folded = false;
  for (var d = el.closest('details'); d; d = d.parentElement.closest('details')) { if (!d.open) { d.open = true; folded = true; } }
  if (folded) el.scrollIntoView();
  return el;
}
function pointOut() {
  var el = showNamed(), want = null;
  try { want = sessionStorage.getItem('hwSetting'); sessionStorage.removeItem('hwSetting'); } catch (e) {}
  if (!el || el.id !== want) return;
  el.classList.remove('setting-found');
  void el.offsetWidth;                 // so the same one can be pointed out twice
  el.classList.add('setting-found');
}
window.addEventListener('hashchange', showNamed);
pointOut();

// An old link, /settings#garmin: on to the page that has it now. A browser never sends the server the part after the #
(function () {
  var data = document.getElementById('settingsMoved');
  if (!data || location.hash.length < 2) return;
  var to = JSON.parse(data.textContent)[location.hash.slice(1)];
  if (to) location.replace(to);
})();

// Appearance: shown as soon as it's picked (static/js/scheme.js), before it's saved
function previewAppearance(theme) { document.documentElement.dataset.theme = theme; applyScheme(); }

// Tests whatever is typed in the form this button sits in — no need to save first
function mqttTlsPort(box) {     // the usual port for each, unless one of their own was typed
  var port = document.getElementById('mqttPort');
  if (port.value === (box.checked ? '1883' : '8883') || !port.value) port.value = box.checked ? '8883' : '1883';
}

function testSetting(kind, btn) {
  var status = document.getElementById(kind + (kind === 'ai' ? 'TestStatus' : 'Status'));
  btn.disabled = true;
  status.style.color = 'var(--text-muted)';
  status.textContent = 'Testing…';
  fetch('/settings/test-' + kind, { method: 'POST', body: new FormData(btn.closest('form')) })
    .then(r => r.json())
    .then(d => {
      if (d.error) {
        status.textContent = '✗ ' + d.error;
        status.style.color = 'var(--danger)';
      } else {
        status.textContent = kind === 'ai' ? '✓ ' + d.model + ' replied in ' + d.ms + ' ms. Press Save to keep it'
          : (d.warning ? '⚠ ' : '✓ ') + (d.message || 'Connected to the broker. Press Save to keep it');
        status.style.color = d.warning ? 'var(--warning-text)' : 'var(--success)';     // the MQTT prefix: another Headwind uses it
      }
    })
    .catch(() => { status.textContent = '✗ The request failed'; status.style.color = 'var(--danger)'; })
    .finally(() => { btn.disabled = false; });
}

function mqttPublish() {
  var btn = document.getElementById('mqttBtn');
  var status = document.getElementById('mqttStatus');
  btn.disabled = true;
  status.textContent = 'Publishing…';
  status.style.color = 'var(--text-muted)';
  fetch('/mqtt/publish', { method: 'POST' })
    .then(r => r.json())
    .then(d => {
      if (d.error) {
        status.textContent = 'Error: ' + d.error;
        status.style.color = 'var(--danger)';
      } else {
        status.textContent = '✓ ' + d.sensors + ' sensors published';
        status.style.color = 'var(--success)';
      }
      btn.disabled = false;
    })
    .catch(() => {
      status.textContent = 'The request failed';
      status.style.color = 'var(--danger)';
      btn.disabled = false;
    });
}

function updateProvider() {
  var p = document.getElementById('providerSelect').value;
  document.getElementById('openaiFields').style.display = p === 'openai' ? 'contents' : 'none';
  document.getElementById('claudeFields').style.display = p === 'claude' ? 'contents' : 'none';
  document.getElementById('ollamaFields').style.display = p === 'ollama' ? 'block' : 'none';
}
if (document.getElementById('providerSelect')) updateProvider();

// ── Features ──
// An upper switch (Health, Gear) off: its parts are dimmed, but keep their ticks and are still sent, so they come back as they were
function featureGroup(box) {
  var parts = document.getElementById('featureParts-' + box.value);
  if (parts) parts.classList.toggle('is-dimmed', !box.checked);
}
(function () {
  try {
    var b = Intl.DateTimeFormat().resolvedOptions().timeZone, sel = document.getElementById('timeZone');
    if (!sel) return;
    var cur = sel.value || sel.dataset.serverZone;
    if (b && b !== cur && sel.querySelector('option[value="' + b + '"]'))
      document.getElementById('tzBrowser').textContent = ' The time zone of this browser is ' + b.replace(/_/g, ' ') + '.';
  } catch (e) {}
})();

// ── The password again, before something that gives lasting access (templates/settings/_password_again.html). `id` holds the field. ──
function passwordField(id) { return document.querySelector('#' + id + ' [data-password-again]'); }
function passwordAgain(id) { return passwordField(id).querySelector('input').value; }
function askPassword(id, why) {
  const field = passwordField(id), input = field.querySelector('input');
  const typed = input.value;
  field.hidden = false;
  input.value = '';
  input.focus();
  if (typed) alert(why);              // the first time, the field says it all
}
function hidePassword(id) { const field = passwordField(id); field.hidden = true; field.querySelector('input').value = ''; }
