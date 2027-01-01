// Settings → Phones: pairing and revoking. Stop on a live tracking link is Settings → Privacy and sharing's.
const STALE_DAYS = document.currentScript.dataset.staleDays;
if (document.getElementById('phGo')) document.getElementById('phGo').addEventListener('click', async () => {
  const r = await fetch('/phones/create', {method:'POST', headers:{'Content-Type':'application/json'},
    body: JSON.stringify({name: document.getElementById('phName').value, password: passwordAgain('phPassword')})});
  const j = await r.json();
  if (j.need_password) { askPassword('phPassword', j.error); return; }
  hidePassword('phPassword');
  if (!r.ok) { alert(j.error || 'Could not create token'); return; }
  document.getElementById('phQr').src = j.qr; document.getElementById('phLink').textContent = j.link;
  document.getElementById('phResult').style.display = 'block';
});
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
