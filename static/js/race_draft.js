// A segment race being drafted: segments added one at a time with Add to a race on their pages, kept in this browser (localStorage, one draft
// for each rider) until the race is started or the draft dropped. Its card (#raceDraft) shows on a segment's page and the Challenges page; the
// race picker (static/js/challenge_new.js), opened from it with draft=1, keeps the draft in step with its tray. What the page knows is in
// #raceDraftData: {rider, url (the picker's, ending in its query), max, seg: {id, name, family} on a segment's page}.
var RaceDraft = {
  key: function (rider) { return 'hw.raceDraft.' + rider; },
  get: function (rider) {
    try {
      var d = JSON.parse(localStorage.getItem(RaceDraft.key(rider)));
      if (d && (d.family === 'ride' || d.family === 'foot') && Array.isArray(d.segs) && d.segs.length) return d;
    } catch (e) { /* none, or not ours */ }
    return null;
  },
  // segs: [{id, name}] in race order; none drops the draft
  save: function (rider, family, segs) {
    try {
      if (segs && segs.length) localStorage.setItem(RaceDraft.key(rider), JSON.stringify({ family: family, segs: segs }));
      else localStorage.removeItem(RaceDraft.key(rider));
    } catch (e) { /* storage off: the draft only lasts the page */ }
  },
  drop: function (rider) { RaceDraft.save(rider, null, []); },
  url: function (base, d) {
    return base + d.segs.map(function (s) { return '&segment=' + encodeURIComponent(s.id); }).join('') + '&draft=1';
  }
};

var RD = (function () {
  var el = document.getElementById('raceDraftData');
  return el ? JSON.parse(el.textContent) : null;
})();
var RD_FAMILY = { ride: 'ride', foot: 'on-foot' };

function rdEsc(s) {
  return String(s == null ? '' : s).replace(/[&<>"']/g, function (c) { return { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]; });
}

function rdHas(d, id) { return !!d && d.segs.some(function (s) { return s.id === id; }); }

function rdDraw() {
  if (!RD) return;
  var d = RaceDraft.get(RD.rider), card = document.getElementById('raceDraft'), add = document.getElementById('raceAdd'), seg = RD.seg;
  if (add && seg) {
    var has = rdHas(d, seg.id), other = d && d.family !== seg.family, full = d && d.segs.length >= RD.max;
    add.hidden = false;
    add.textContent = has ? 'Take out of the race' : d ? 'Add to the race' : 'Add to a race';
    add.disabled = !has && (other || full);
    add.title = has ? 'Take this segment out of the race you’re putting together'
      : other ? 'The race you’re putting together is on ' + RD_FAMILY[d.family] + ' segments: start it or drop it first'
      : full ? 'That race has ' + RD.max + ' segments, the most a race has'
      : 'Put this segment in a race you’re putting together, then add more from their pages';
  }
  if (!card) return;
  card.hidden = !d;
  if (!d) { card.innerHTML = ''; return; }
  var note = '';
  if (seg && !rdHas(d, seg.id)) {
    if (d.family !== seg.family) note = 'It’s a race on ' + RD_FAMILY[d.family] + ' segments, so this one can’t go in: start it or drop it first.';
    else if (d.segs.length >= RD.max) note = 'It has ' + RD.max + ' segments, the most a race has.';
  }
  card.innerHTML = '<strong>🏁 A race you’re putting together</strong>' +
    '<ol>' + d.segs.map(function (s, i) { return '<li><span class="race-num">' + (i + 1) + '</span>' + rdEsc(s.name) + '</li>'; }).join('') + '</ol>' +
    '<a class="btn btn-primary btn-sm" href="' + rdEsc(RaceDraft.url(RD.url, d)) + '">Carry on: who and when</a>' +
    '<button type="button" class="btn btn-danger-quiet btn-sm" data-click="rdDrop()">Drop it</button>' +
    '<p class="hint">' + d.segs.length + ' segment' + (d.segs.length !== 1 ? 's' : '') + ', kept in this browser. Add more with Add to a race on a segment’s page.' +
    (note ? ' ' + note : '') + '</p>';
}

function rdAdd() {
  var d = RaceDraft.get(RD.rider), seg = RD.seg;
  var segs = d ? d.segs.slice() : [];
  if (rdHas(d, seg.id)) segs = segs.filter(function (s) { return s.id !== seg.id; });
  else if ((!d || d.family === seg.family) && segs.length < RD.max) segs.push({ id: seg.id, name: seg.name });
  RaceDraft.save(RD.rider, d ? d.family : seg.family, segs);
  rdDraw();
}

function rdDrop() { RaceDraft.drop(RD.rider); rdDraw(); }

rdDraw();
window.addEventListener('storage', function (e) { if (RD && e.key === RaceDraft.key(RD.rider)) rdDraw(); });   // another tab changed it
window.addEventListener('pageshow', rdDraw);
