// Select mode for activity lists (templates/_bulk_bar.html). In select mode a click on a row picks it instead of opening it; shift-click picks
// everything between the last pick and this one. The bar at the bottom of the screen acts on the picked activities through POST /activities/bulk.
// Select mode is for one list at a time, the one whose Select was pressed (the dashboard has two: its flagged card and its activity list, which
// can show the same activity): its rows are the ones picked, and All picks only those.
(function () {
  var bar = document.getElementById('bulkBar');
  if (!bar) return;
  var picked = new Set(), last = null, on = false, list = null, optionsLoaded = false;
  var slice = function (q) { return Array.prototype.slice.call(q); };
  var rows = function () { return list ? slice(list.querySelectorAll('[data-pick]')) : []; };
  var visible = function () { return rows().filter(function (r) { return r.offsetParent !== null; }); };
  var has = function (r, attr, word) { return (r.dataset[attr] || '').split(' ').indexOf(word) >= 0; };
  var pickedWith = function (fix) { return rows().filter(function (r) { return picked.has(r.dataset.pick) && has(r, 'fixes', fix); }).length; };

  function render() {
    slice(document.querySelectorAll('[data-pick-list] [data-pick]')).forEach(function (r) {
      var mine = on && list.contains(r), sel = mine && picked.has(r.dataset.pick);
      r.classList.toggle('picked', sel);
      if (mine) r.setAttribute('aria-pressed', String(sel));
      else r.removeAttribute('aria-pressed');
    });
    var n = picked.size;
    bar.querySelector('.bulk-count').textContent = n + ' picked';
    bar.querySelectorAll('select, .btn').forEach(function (el) { el.disabled = n === 0; });
    fitGear();
    bar.querySelectorAll('[data-fix]').forEach(function (b) { b.hidden = !pickedWith(b.dataset.bulk); });   // a fix only some flagged rows have
  }

  function setMode(v, l) {
    if (list) list.classList.remove('picking');
    on = v;
    list = v ? l : null;
    if (list) list.classList.add('picking');
    document.body.classList.toggle('bulk-mode', on);
    bar.hidden = !on;
    picked.clear();
    last = null;
    document.querySelectorAll('[data-pick-toggle]').forEach(function (b) { b.textContent = on && list.contains(b) ? 'Done' : 'Select'; });
    if (on && !optionsLoaded) loadOptions();
    render();
  }

  function loadOptions() {
    optionsLoaded = true;
    fetch('/activities/bulk/options').then(function (r) { return r.json(); }).then(function (d) {
      var sport = bar.querySelector('[name=sport]'), gear = bar.querySelector('[name=gear]'), rider = bar.querySelector('[name=rider]');
      var fam = null;
      d.sports.forEach(function (s) {                                   // one group per family of the sport tree (services/sports.TREE)
        if (!fam || fam.label !== s.family) { fam = document.createElement('optgroup'); fam.label = s.family; sport.appendChild(fam); }
        fam.appendChild(new Option(s.label, s.value));
      });
      var many = d.riders.length > 1;
      d.riders.forEach(function (r) {
        rider.add(new Option(r.name, r.id));
        // One picker for all gear: the bikes (rides only) and the shoes and other kit (every other sport), a group of each per athlete.
        // The value says which: "bike:<id>" or "kit:<id>"; routes/activities.bulk sends each to its own action (services/bulk.apply).
        [['bike', 'Bikes', r.bikes], ['kit', 'Shoes and other gear', r.kit || []]].forEach(function (p) {
          if (!p[2].length) return;
          var g = document.createElement('optgroup');
          g.label = many ? r.name + ': ' + p[1].toLowerCase() : p[1];
          g.dataset.kind = p[0] === 'bike' ? 'ride' : 'workout';
          p[2].forEach(function (b) { g.appendChild(new Option(b.name, p[0] + ':' + b.id)); });
          gear.appendChild(g);
          gear.hidden = false;
        });
      });
      if (!many) rider.hidden = true;
      render();
    }).catch(function () {});
  }

  // Grey out the gear groups that fit none of the picked rows: bikes with no ride picked, kit with only rides. A row with no data-kind could be either.
  function fitGear() {
    var kinds = {}, unknown = false;
    rows().forEach(function (r) {
      if (!picked.has(r.dataset.pick)) return;
      if (r.dataset.kind) kinds[r.dataset.kind] = true; else unknown = true;
    });
    bar.querySelectorAll('[name=gear] optgroup').forEach(function (g) { g.disabled = !unknown && !kinds[g.dataset.kind]; });
  }

  function toggle(row, shift) {
    var id = row.dataset.pick, list = visible();
    if (shift && last !== null) {
      var a = list.findIndex(function (r) { return r.dataset.pick === last; }), b = list.indexOf(row);
      if (a >= 0 && b >= 0) {
        list.slice(Math.min(a, b), Math.max(a, b) + 1).forEach(function (r) { picked.add(r.dataset.pick); });
        last = id;
        return render();
      }
    }
    picked.has(id) ? picked.delete(id) : picked.add(id);
    last = id;
    render();
  }

  // in select mode a row click picks it (captured before the row's own link or onclick)
  document.addEventListener('click', function (e) {
    if (!on) return;
    var row = e.target.closest('[data-pick-list] [data-pick]');
    if (!row || !list.contains(row) || e.target.closest('#bulkBar')) return;
    e.preventDefault();
    e.stopPropagation();
    toggle(row, e.shiftKey);
  }, true);
  document.addEventListener('keydown', function (e) {
    if (on && e.key === 'Escape') setMode(false);
  });
  document.addEventListener('pick-list-changed', function () { render(); });   // rows added later (the dashboard's months, loaded when opened)
  document.querySelectorAll('[data-pick-toggle]').forEach(function (b) {
    b.addEventListener('click', function (e) {
      e.preventDefault();
      var l = b.closest('[data-pick-list]');
      if (on && list === l) setMode(false);
      else setMode(true, l);                       // on another list, its picks are dropped
    });
  });
  // "Pick by reason": every row of the list with that reason; again, and they're unpicked
  document.querySelectorAll('[data-pick-group]').forEach(function (b) {
    b.addEventListener('click', function (e) {
      e.preventDefault();
      var l = b.closest('[data-pick-list]');
      if (!on || list !== l) setMode(true, l);
      var key = b.dataset.pickGroup, like = visible().filter(function (r) { return has(r, 'groups', key); });
      var all = like.every(function (r) { return picked.has(r.dataset.pick); });
      like.forEach(function (r) { all ? picked.delete(r.dataset.pick) : picked.add(r.dataset.pick); });
      render();
    });
  });

  function submit(action, extra) {
    var ids = bar.querySelector('.bulk-ids');
    ids.replaceChildren();
    picked.forEach(function (id) {
      var i = document.createElement('input');
      i.type = 'hidden'; i.name = 'id'; i.value = id;
      ids.appendChild(i);
    });
    bar.querySelector('[name=action]').value = action;
    bar.action = action === 'download' ? '/activities/bulk/download' : '/activities/bulk';
    if (extra) extra();
    bar.submit();
  }

  var plural = function (n) { return n + ' activit' + (n === 1 ? 'y' : 'ies'); };
  bar.addEventListener('click', function (e) {
    var b = e.target.closest('[data-bulk]');
    if (!b) return;
    var act = b.dataset.bulk, n = picked.size;
    if (act === 'all') { visible().forEach(function (r) { picked.add(r.dataset.pick); }); return render(); }
    if (act === 'none') { picked.clear(); return render(); }
    if (act === 'done') return setMode(false);
    if (!n) return;
    if (act === 'delete' && !confirm('Delete ' + plural(n) + '? They go to Recently deleted on the Import page for 30 days, to restore from there.')) return;
    if (act === 'dismiss' && !confirm('Mark ' + plural(n) + ' as right? Flagged ones count in the speed and weather analytics again.')) return;
    if (act === 'climb' || act === 'elapsed') {
      var k = pickedWith(act), what = act === 'climb' ? 'Use Strava’s climb on ' : 'Use the elapsed time as the moving time of ';
      if (!confirm(what + plural(k) + '?' + (k < n ? ' The other ' + (n - k) + ' picked have none to use and stay as they are.' : ''))) return;
    }
    if (act === 'rename') {
      var name = prompt('New name for ' + plural(n) + ':');
      if (!name || !name.trim()) return;
      return submit('rename', function () { bar.querySelector('[name=name]').value = name.trim(); });
    }
    submit(act);
  });
  bar.addEventListener('change', function (e) {
    var sel = e.target, n = picked.size;
    if (!sel.value || !n) return;
    var label = sel.options[sel.selectedIndex].text;
    var q = { sport: 'Change ' + plural(n) + ' to ' + label + '? Rides that become another sport lose their bike and ride segment times.',
              gear: sel.value.indexOf('bike:') === 0
                ? 'Set the bike on ' + plural(n) + ' to ' + label + '? Only rides of that bike’s athlete change; other sports keep their gear.'
                : 'Set the gear on ' + plural(n) + ' to ' + label + '? Rides keep their bike; only that athlete’s other activities change.',
              rider: 'Move ' + plural(n) + ' to ' + label + '? Their bikes are cleared.',
              commute: (sel.value === '1' ? 'Mark ' + plural(n) + ' as a commute?' : 'Mark ' + plural(n) + ' as not a commute?') }[sel.name];
    if (!q || !confirm(q)) { sel.value = ''; return; }
    bar.querySelectorAll('select').forEach(function (o) { if (o !== sel) o.value = ''; });
    submit(sel.name);
  });
})();
