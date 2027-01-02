// Settings → Phones: pairing and revoking. Stop on a live tracking link is Settings → Privacy and sharing's.
const STALE_DAYS = document.currentScript.dataset.staleDays;
const ph = id => document.getElementById(id);
const PH_EVERY_MS = 2000;
let phCode = Number(document.currentScript.dataset.asking) || null;     // the code on screen, or one whose phone waits already
let phTimer = null;

async function phPost(path, body) {
  const r = await fetch(path, {method:'POST', headers:{'Content-Type':'application/json'}, body: JSON.stringify(body)});
  return {ok: r.ok, ...(await r.json())};
}

/** What the server made once the password was right, or null. */
async function phMake(path, body) {
  const j = await phPost(path, {...body, password: passwordAgain('phPassword')});
  if (j.need_password) { askPassword('phPassword', j.error); return null; }
  hidePassword('phPassword');
  if (!j.ok) { alert(j.error || 'Headwind could not make the code.'); return null; }
  return j;
}

function phShow(part, status) {
  for (const id of ['phResult', 'phAsk']) ph(id).hidden = id !== part;
  ph('phStatus').textContent = status || '';
}

/** Asks how the code on screen stands until it has an answer: the phone that uses it then waits for a yes here. */
async function phWatch() {
  clearTimeout(phTimer);
  const code = phCode;
  if (!code) return;
  let now = null;
  try {
    const r = await fetch('/phones/pairing/' + code);
    if (r.ok && !r.redirected) now = await r.json();
  } catch (e) { /* no connection for a moment: ask again */ }
  if (code !== phCode) return;                     // a new code meanwhile
  if (now && now.state === 'asking' && ph('phAsk').hidden) {
    ph('phNumber').textContent = now.number;
    ph('phName').value = now.name;
    phShow('phAsk');
    ph('phAsk').scrollIntoView({block: 'nearest'});
  } else if (now && now.state === 'ended') {
    phCode = null;
    phShow(null, 'That code expired. Make a new one.');
  } else if (now && (now.state === 'allowed' || now.state === 'denied')) {     // answered on another page
    location.reload();
    return;
  }
  if (phCode) phTimer = setTimeout(phWatch, PH_EVERY_MS);
}

async function answerPhone(what) {
  const j = await phPost('/phones/pairing/' + phCode + '/' + what, {name: ph('phName').value});
  phCode = null;
  if (!j.ok) phShow(null, j.error);
  else if (what === 'allow') location.reload();
  else phShow(null, 'Headwind did not allow the phone.');
}

if (ph('phGo')) ph('phGo').addEventListener('click', async () => {
  const j = await phMake('/phones/pairing', {});
  if (!j) return;
  phCode = j.id;
  ph('phQr').src = j.qr;
  ph('phLink').textContent = j.link;
  phShow('phResult', 'Waiting for the phone…');
  phWatch();
});
if (ph('phToken')) ph('phToken').addEventListener('click', async () => {
  const j = await phMake('/phones/create', {name: 'Phone'});
  if (!j) return;
  ph('phTokenQr').src = j.qr;
  ph('phTokenLink').textContent = j.link;
  ph('phTokenResult').hidden = false;
});
phWatch();
async function revoke(id) {
  if (!confirm('Revoke this phone? The app on it will no longer work.')) return;
  const j = await (await fetch('/phones/' + id + '/revoke', {method:'POST'})).json();
  if (j.paused) alert((j.paused === 1 ? 'Headwind paused a friend code that was' : 'Headwind paused ' + j.paused + ' friend codes that were') + ' made on this phone. Look at the Friends page, and select Share again for each one that you know.');
  location.reload();
}
async function revokeStale(n) {
  if (!confirm('Revoke ' + (n === 1 ? 'the token' : 'the ' + n + ' tokens') + ' not used for more than ' + STALE_DAYS + ' days? The app on those phones and their Apple Watches will not work until you pair them again.')) return;
  await fetch('/phones/revoke-stale', {method:'POST'}); location.reload();
}
async function stopLive(id) {
  if (!confirm('Stop this live tracking link? A person who has the link will see that it has ended.')) return;
  await fetch('/phones/live/' + id + '/stop', {method:'POST'}); location.reload();
}
