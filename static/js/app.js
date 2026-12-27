// The messages a request flashed (base.html marks them .flash-auto) fade after 4 s. Other .flash boxes stay:
// placeholders a script fills later (Friends' new-code warning) and messages with their own dismiss button.
document.addEventListener('DOMContentLoaded', function () {
  document.querySelectorAll('.flash-auto').forEach(function (el) {
    setTimeout(function () {
      el.style.transition = 'opacity 0.4s';
      el.style.opacity = '0';
      setTimeout(function () { el.remove(); }, 400);
    }, 4000);
  });
});

// A ⋯ menu (.more-menu) closes on a click outside it or on Esc.
document.addEventListener('click', function (ev) {
  document.querySelectorAll('details.more-menu[open]').forEach(function (d) {
    if (!d.contains(ev.target)) d.removeAttribute('open');
  });
});
document.addEventListener('keydown', function (ev) {
  if (ev.key !== 'Escape') return;
  document.querySelectorAll('details.more-menu[open]').forEach(function (d) {
    d.removeAttribute('open');
    d.querySelector('summary').focus();
  });
});

// For a data-click that only shows, hides or toggles something (static/js/actions.js)
function setDisplay(id, value) { document.getElementById(id).style.display = value; }
function toggleHidden(id) { document.getElementById(id).toggleAttribute('hidden'); }

// The dashboard's Sync: Garmin, Home Assistant and every friend (routes/sync.py). The friends' sync runs in the background worker, so the
// button follows it until it's over, then says how many activities arrived in all and reloads the page if any did.
function doSync() {
  var btn = document.getElementById('syncBtn');
  if (!btn) return;
  function activities(n) { return n + ' activit' + (n === 1 ? 'y' : 'ies'); }
  function done(text, reload) {
    btn.textContent = text;
    setTimeout(function () {
      btn.disabled = false;
      btn.textContent = 'Sync';
      if (reload) location.reload();
    }, 2000);
  }
  function finish(data, friends) {
    var n = (data.synced || 0) + friends;
    if (data.errors && data.errors.length) {
      btn.title = data.errors.join('\n');
      done(n ? 'Synced ' + activities(n) + ', with errors' : data.errors[0], n > 0);
    } else {
      btn.title = '';
      done('Synced ' + activities(n), n > 0);
    }
  }
  function followFriends(data, tries) {
    fetch('/sync/friends/' + data.friends_job)
      .then(function (r) { return r.json(); })
      .then(function (st) {
        if (!st.running) finish(data, st.synced || 0);
        else if (tries < 150) setTimeout(function () { followFriends(data, tries + 1); }, 2000);
        else done('Friends still syncing: see Settings', (data.synced || 0) > 0);    // a first sync can take minutes
      })
      .catch(function () { finish(data, 0); });
  }
  btn.disabled = true;
  btn.textContent = 'Syncing...';
  fetch('/sync', { method: 'POST' })
    .then(function (r) { return r.json(); })
    .then(function (data) {
      if (data.error) return done(data.error, false);
      if (data.friends_job) {
        btn.textContent = 'Syncing friends...';
        followFriends(data, 0);
      } else {
        finish(data, 0);
      }
    })
    .catch(function () { done('Error', false); });
}

function getKudos(rid) {
  var spinner     = document.getElementById('kudosSpinner');
  var card        = document.getElementById('kudosCard');
  var personality = (document.getElementById('personalitySelect') || {}).value || 'default';
  if (spinner) spinner.style.display = '';
  fetch('/activities/' + rid + '/kudos', {
    method: 'POST',
    headers: {'Content-Type': 'application/json'},
    body: JSON.stringify({personality: personality})
  })
    .then(function (r) { return r.json(); })
    .then(function (data) {
      if (spinner) spinner.style.display = 'none';
      if (data.kudos) {
        var el = document.getElementById('kudosText');
        if (el) {
          el.textContent = data.kudos;
        } else {
          var newEl = document.createElement('div');
          newEl.id = 'kudosText';
          newEl.style.cssText = 'line-height:1.9; white-space:pre-wrap;';
          newEl.textContent = data.kudos;
          card.insertBefore(newEl, spinner);
        }
      } else if (data.error) {
        alert('Error: ' + data.error);
      }
    })
    .catch(function () {
      if (spinner) spinner.style.display = 'none';
      alert('Headwind did not reply. Try again.');
    });
}

// A new ride being analysed in the background (services/auto_analyse.py): look every few seconds, and show the page again once it's done.
(function () {
  var el = document.getElementById('kudosPending');
  if (!el) return;
  var rid = el.getAttribute('data-rid');
  var timer = setInterval(function () {
    fetch('/activities/' + rid + '/kudos/status')
      .then(function (r) { return r.json(); })
      .then(function (data) {
        if (!data.pending) { clearInterval(timer); location.reload(); }
      })
      .catch(function () {});
  }, 5000);
})();

// Safari draws an empty date field with today's date in it, which reads as a value. Mark empty ones so the CSS can dim them.
(function () {
  function mark(el) { el.classList.toggle('is-empty', !el.value); }
  document.addEventListener('DOMContentLoaded', function () {
    document.querySelectorAll('input[type="date"]').forEach(mark);
  });
  ['input', 'change'].forEach(function (ev) {
    document.addEventListener(ev, function (e) {
      if (e.target.matches && e.target.matches('input[type="date"]')) mark(e.target);
    });
  });
})();

// Sortable tables (docs/UI.md, Tables): click a heading of a <table class="sortable"> to sort on it, click again to turn it round.
// A cell's data-sort is the value to sort on (metres, seconds, an ISO date), else its text. Empty cells go last either way.
// A heading sorts ascending first, or descending with data-first="desc"; aria-sort in the markup marks the order the rows come in.
// A tr.grp heads a group, and its rows sort among themselves; a tr[data-follows] (an edit row) stays under the row before it.
// The choice goes in the URL (?sort=col, ?sort=-col for descending; the parameter is data-sort-name when a page has more than one).
(function () {
  function key(th) {
    return th.dataset.col || th.textContent.trim().toLowerCase().replace(/[^a-z0-9]+/g, '-').replace(/^-|-$/g, '');
  }
  function value(tr, i) {
    var td = tr.cells[i];
    if (!td) return '';
    var v = td.hasAttribute('data-sort') ? td.dataset.sort : td.textContent.trim();
    return v === '—' ? '' : v;
  }
  function compare(a, b) {
    var x = Number(a), y = Number(b);
    if (!isNaN(x) && !isNaN(y)) return x - y;
    return a.localeCompare(b, undefined, {numeric: true, sensitivity: 'base'});
  }
  function apply(table) {
    var st = table._sort;
    if (!st) return;
    var i = st.th.cellIndex, sign = st.dir === 'ascending' ? 1 : -1;
    table.querySelectorAll('thead th').forEach(function (th) {
      if (th === st.th) th.setAttribute('aria-sort', st.dir); else th.removeAttribute('aria-sort');
    });
    Array.prototype.forEach.call(table.tBodies, function (tbody) {
      var groups = [{head: null, blocks: []}];                  // blocks: a row and the rows that follow it
      Array.prototype.slice.call(tbody.rows).forEach(function (tr) {
        var g = groups[groups.length - 1];
        if (tr.classList.contains('grp')) groups.push({head: tr, blocks: []});
        else if (tr.hasAttribute('data-follows') && g.blocks.length) g.blocks[g.blocks.length - 1].push(tr);
        else g.blocks.push([tr]);
      });
      groups.forEach(function (g) {
        g.blocks.sort(function (p, q) {
          var a = value(p[0], i), b = value(q[0], i);
          if (a === '' || b === '') return (a === '') - (b === '');
          return sign * compare(a, b);
        });
        if (g.head) tbody.appendChild(g.head);
        g.blocks.forEach(function (b) { b.forEach(function (tr) { tbody.appendChild(tr); }); });
      });
    });
  }
  function remember(table) {
    var st = table._sort, name = table.dataset.sortName || 'sort';
    try {
      var url = new URL(location.href);
      url.searchParams.set(name, (st.dir === 'descending' ? '-' : '') + key(st.th));
      history.replaceState(history.state, '', url);
    } catch (e) {}
  }
  function setup(table) {
    var wanted = new URLSearchParams(location.search).get(table.dataset.sortName || 'sort') || '';
    var want = wanted.replace(/^-/, ''), wantDir = wanted.charAt(0) === '-' ? 'descending' : 'ascending', fromUrl = null;
    table.querySelectorAll('thead th').forEach(function (th) {
      if (th.hasAttribute('data-nosort') || !th.textContent.trim()) return;
      var btn = document.createElement('button');
      btn.type = 'button';
      btn.className = 'th-sort';
      while (th.firstChild) btn.appendChild(th.firstChild);
      th.appendChild(btn);
      if (th.hasAttribute('aria-sort')) table._sort = {th: th, dir: th.getAttribute('aria-sort')};
      if (want && key(th) === want) fromUrl = {th: th, dir: wantDir};
      btn.addEventListener('click', function () {
        var st = table._sort, first = th.dataset.first === 'desc' ? 'descending' : 'ascending';
        var dir = st && st.th === th ? (st.dir === 'ascending' ? 'descending' : 'ascending') : first;
        table._sort = {th: th, dir: dir};
        apply(table);
        remember(table);
      });
    });
    if (fromUrl) { table._sort = fromUrl; apply(table); }
  }
  // A page that fills or refills a table itself calls this afterwards to put the rows back in the chosen order.
  window.sortTable = function (table) { if (table) apply(table); };
  document.addEventListener('DOMContentLoaded', function () {
    document.querySelectorAll('table.sortable').forEach(setup);
  });
})();

// ── Following a background job (services/jobs.py) ──
// followJob(id, onEvent, onEnd): calls onEvent(event) for each event the job says, in order, and onEnd(state, error) once it has finished
// ('done' or 'failed'), or with ('lost', ...) when the page can't reach Headwind. The job runs on whether or not the page stays open.
// onProgress(progress), if given, gets what the job keeps in Job.progress, at each look that finds any.
window.followJob = function (id, onEvent, onEnd, onProgress) {
  var since = 0, misses = 0;
  function poll() {
    fetch('/tasks/job/' + id + '?since=' + since, { headers: { 'Accept': 'application/json' } })
      .then(function (r) { if (!r.ok) throw new Error(r.status); return r.json(); })
      .then(function (d) {
        misses = 0;
        d.events.forEach(onEvent);
        since = d.next;
        if (onProgress && d.progress) onProgress(d.progress);
        if (d.state === 'done' || d.state === 'failed') onEnd(d.state, d.error);
        else setTimeout(poll, 1000);
      })
      .catch(function () {
        if (++misses >= 10) onEnd('lost', 'Connection lost');
        else setTimeout(poll, 2000);
      });
  }
  poll();
};

// Global UK date helpers — available to all templates
var _MONTHS = ['Jan','Feb','Mar','Apr','May','Jun','Jul','Aug','Sep','Oct','Nov','Dec'];
function fmtDate(iso) {
  // "2024-03-15" → "15 Mar 2024"
  var p = iso.split('-');
  return parseInt(p[2]) + ' ' + _MONTHS[parseInt(p[1])-1] + ' ' + p[0];
}
function fmtMonth(ym) {
  // "2024-03" → "Mar 2024"
  var p = ym.split('-');
  return _MONTHS[parseInt(p[1])-1] + ' ' + p[0];
}

// The corrections after an update (the 'updating' notice, services/startup_repairs.py): its words and bar follow the work, and at the end it
// offers the page again, as the figures on it can be the old ones
(function () {
  var bar = document.querySelector('[data-update-progress]');
  if (!bar) return;
  var line = bar.closest('.notice'), text = line.querySelector('.notice-text');
  function next() { setTimeout(poll, 2000); }
  function poll() {
    fetch(bar.dataset.updateProgress).then(function (r) { if (!r.ok) throw new Error(r.status); return r.json(); }).then(function (d) {
      if (d.running) {
        text.firstChild.textContent = d.text + ' ';
        bar.setAttribute('aria-valuenow', d.pct);
        bar.firstElementChild.style.width = d.pct + '%';
        next();
        return;
      }
      text.textContent = d.text;
      bar.remove();
      line.querySelectorAll('a.btn, form').forEach(function (el) { el.remove(); });
      var again = document.createElement('button');
      again.type = 'button';
      again.className = 'btn btn-secondary btn-sm';
      again.textContent = 'Load again';
      again.addEventListener('click', function () { location.reload(); });
      line.append(again);
    }).catch(next);                                     // Headwind starting again, say
  }
  next();
})();

// What runs in the background, from every page (/tasks/background): an import started on the Import page, a backup or other file being
// made to download, with a link to it when it's ready, and a long job such as a segment scan while it runs. The Import page shows its own
// import, so not here.
(function () {
  var box = document.getElementById('taskPills');
  if (!box) return;                          // not in the demo: its background jobs are the server's
  var onImport = box.hasAttribute('data-hide-import');
  function dismiss(id, pill) {
    pill.remove();
    fetch('/tasks/background/dismiss', { method: 'POST', headers: { 'Content-Type': 'application/x-www-form-urlencoded' },
                                         body: new URLSearchParams({ id: id }) })
      .then(function () { if (id.indexOf('bulk:') === 0) poll(); }).catch(function () {});       // the next one finished, if any
  }
  function poll() {
    fetch('/tasks/background').then(function (r) { return r.json(); }).then(function (d) {
      box.textContent = '';
      var running = false;
      d.items.forEach(function (it) {
        if (onImport && it.id === 'import') return;
        var card = document.getElementById('planJob');
        if (card && it.id === 'plan:' + card.dataset.job) return;       // the page has the card of it
        running = running || it.state === 'running';
        var pill = document.createElement('div');
        pill.className = 'task-pill' + (it.state === 'failed' ? ' task-pill-error' : it.state === 'done' ? ' task-pill-done' : '');
        var a = document.createElement('a');
        a.className = 'task-pill-text';        // a class, so the plain-link colour (a:not([class])) leaves it alone
        a.href = it.url;
        a.textContent = it.text;
        a.title = it.text;
        if (it.state === 'done' && it.id !== 'import') a.addEventListener('click', function () { setTimeout(function () { pill.remove(); }, 0); });
        var bar = document.createElement('div'), fill = document.createElement('div');
        var working = it.state === 'running' && it.id.indexOf('plan:') === 0;       // no known end
        bar.className = 'task-pill-bar' + (working ? ' is-working' : '');
        fill.style.width = (working ? 35 : it.state === 'running' ? (it.pct || 0) : 100) + '%';
        bar.append(fill);
        pill.append(a, bar);
        if (it.state !== 'running') {
          var close = document.createElement('button');
          close.type = 'button';
          close.setAttribute('aria-label', 'Dismiss');
          close.innerHTML = '&times;';
          close.addEventListener('click', function () { dismiss(it.id, pill); });
          pill.append(close);
        }
        box.append(pill);
      });
      if (running) setTimeout(poll, 2000);
    }).catch(function () {});
  }
  poll();
})();

(function () {
  var tip = document.createElement('div');
  tip.style.cssText = 'position:fixed;z-index:9999;pointer-events:none;display:none;'
    + 'border-radius:50%;overflow:hidden;box-shadow:0 4px 20px var(--shadow);'
    + 'border:2px solid var(--border);width:96px;height:96px;';
  var tipImg = document.createElement('img');
  tipImg.style.cssText = 'width:100%;height:100%;object-fit:cover;display:block;';
  tip.appendChild(tipImg);
  document.body.appendChild(tip);

  document.addEventListener('mouseover', function (e) {
    var img = e.target;
    if (img.tagName !== 'IMG' || !img.src.includes('/avatars/')) return;
    tipImg.src = img.src;
    tip.style.display = 'block';
  });
  document.addEventListener('mousemove', function (e) {
    if (tip.style.display === 'none') return;
    var x = e.clientX, y = e.clientY;
    var left = x + 14;
    var top  = y - 48;
    if (left + 100 > window.innerWidth)  left = x - 110;
    if (top  < 8)                         top  = 8;
    if (top  + 100 > window.innerHeight)  top  = window.innerHeight - 104;
    tip.style.left = left + 'px';
    tip.style.top  = top  + 'px';
  });
  document.addEventListener('mouseout', function (e) {
    var img = e.target;
    if (img.tagName === 'IMG' && img.src.includes('/avatars/')) tip.style.display = 'none';
  });
  document.addEventListener('click', function (e) {
    var img = e.target;
    if (img.tagName !== 'IMG' || !img.src.includes('/avatars/')) return;
    var rid = img.getAttribute('data-rider-id');
    if (rid) { e.preventDefault(); window.location = '/athletes/' + rid; }   // the avatar can sit inside a link to the ride
  });
})();

(function () {
  var toggle  = document.getElementById('menuToggle');
  var sidebar = document.getElementById('sidebar');
  var overlay = document.getElementById('sidebarOverlay');
  function openSidebar()  { sidebar.classList.add('open'); overlay.classList.add('open'); }
  function closeSidebar() { sidebar.classList.remove('open'); overlay.classList.remove('open'); }
  if (window.innerWidth >= 768) openSidebar();
  toggle.addEventListener('click', function () {
    sidebar.classList.contains('open') ? closeSidebar() : openSidebar();
  });
  overlay.addEventListener('click', closeSidebar);
  sidebar.querySelectorAll('.nav-item').forEach(function (a) {
    a.addEventListener('click', function () {
      if (window.innerWidth < 768) closeSidebar();
    });
  });
})();

// Says below a large video (the page of an activity, the Gallery) that this browser can't play it, with a link to download it. A phone's HEVC
// video in a browser without HEVC gives an error, or its sound with no picture.
function sayUnplayable(video, caption) {
  function say() {
    if (!video.getAttribute('src')) return;             // only emptied, as its dialog closed
    var link = document.createElement('a');
    link.href = video.getAttribute('src');
    link.download = '';
    link.textContent = 'Download the video';
    link.style.color = 'inherit';
    caption.replaceChildren('This browser cannot play this video. ', link);
  }
  video.addEventListener('error', say);
  video.addEventListener('loadedmetadata', function () { if (!video.videoWidth) say(); });
}
