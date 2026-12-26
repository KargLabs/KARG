// Phone control, this Mac's side: the code to scan, "Allow this iPhone?" with the number, and the list of phones. See PHONE.md.
let phoneS = null, phoneDlg = null, phoneAsked = false;
const phoneBtn = $('phone-btn');

async function phoneLoad() { const s = await getj('/api/phone'); if (s) { phoneS = s; phoneDraw(); } }
async function phoneDo(what, body) { const r = await postj('/api/phone/' + what, body); if (r.ok) { phoneS = r; phoneDraw(); } else toast(r.error || 'KARG could not do that.'); return r; }
function phoneEv(ev) {
  if (ev.type === 'phone') { phoneLoad(); return; }
  const t = tools[ev.id], box = t && t.querySelector('.ask-box'); if (pending === ev.id) pending = null;      // answered on the phone: the question here closes
  if (box) box.remove();
  if (t) { t.classList.remove('ask'); t.querySelector('.state').textContent = ev.allow ? 'Working' : 'Denied'; }
}

function phoneDraw() {
  const s = phoneS; if (!s) return;
  phoneBtn.hidden = !s.offered; if (!s.offered) return;
  const on = s.phones.filter((p) => p.on); $('phone-text').textContent = on.length ? `${on[0].name} connected` : s.phones.length ? 'Phones' : 'Connect a phone'; phoneBtn.classList.toggle('live', !!on.length);
  if (s.note) { toast(s.note); s.note = ''; postj('/api/phone/noted'); }
  if (s.ask) return phoneAsk(s.ask);
  if (phoneDlg && phoneDlg.kind === 'ask') return phoneClose();
  if (phoneDlg && phoneDlg.kind === 'code') { if (s.pair) phoneCode(s); else if (s.phones.length > phoneDlg.had) { phoneClose(); phoneList(); } else phoneConnect(); return; }
  if (phoneDlg && phoneDlg.kind === 'list') phoneList();
}

function phoneOpen(kind, html, label) {                // one dialog at a time; drawn again in place
  if (phoneDlg && phoneDlg.kind !== kind) phoneClose(true);
  if (!phoneDlg) {
    const v = el('div', 'viewer adult phonedlg', '<div class="vbox" role="dialog" aria-modal="true"></div>'); document.body.appendChild(v);
    phoneDlg = { kind, v, had: phoneS.phones.length, back: document.activeElement }; document.addEventListener('keydown', phoneKey, true);
    v.onclick = (e) => { if (e.target === v && kind !== 'ask') phoneQuit(); };
  }
  const b = phoneDlg.v.firstChild; b.setAttribute('aria-label', label); b.innerHTML = html; return b;
}
function phoneClose(keep) { if (!phoneDlg) return; clearInterval(phoneDlg.timer); document.removeEventListener('keydown', phoneKey, true); phoneDlg.v.remove(); if (!keep && phoneDlg.back) phoneDlg.back.focus(); phoneDlg = null; phoneAsked = false; }
function phoneQuit() { const k = phoneDlg && phoneDlg.kind; phoneClose(); if (k === 'code') postj('/api/phone/cancel'); if (k === 'ask') phoneDo('allow', { ok: false }); }
function phoneKey(e) { if (e.key === 'Escape') { e.preventDefault(); e.stopPropagation(); phoneQuit(); } }

async function phoneConnect() { const r = await phoneDo('connect'); if (!r.ok) phoneClose(); else if (r.pair) phoneCode(r); }
function phoneQr(text) {
  const q = qrcode(0, 'M'); q.addData(text); q.make(); const n = q.getModuleCount(); let d = '';
  for (let y = 0; y < n; y++) for (let x = 0; x < n; x++) if (q.isDark(y, x)) d += `M${x + 4} ${y + 4}h1v1h-1z`;
  return `<svg class="qr" viewBox="0 0 ${n + 8} ${n + 8}" role="img" aria-label="Code to scan with your phone" shape-rendering="crispEdges"><path fill="#fff" d="M0 0h${n + 8}v${n + 8}H0z"/><path fill="#111517" d="${d}"/></svg>`;
}
function phoneCode(s) {
  if (phoneDlg && phoneDlg.kind === 'code' && phoneDlg.url === s.pair.url && phoneDlg.ready === s.pair.ready) return;
  const b = phoneOpen('code', `<h2>Connect a phone</h2><p>Scan this with your phone's camera. The code works once and changes every 2 minutes.</p><div class="qrbox"></div>
    <div class="row"><button class="btn" type="button">Cancel</button></div>`, 'Connect a phone');
  b.querySelector('.qrbox').innerHTML = s.pair.ready ? phoneQr(s.pair.url) : '<span class="d"></span>';
  if (!s.pair.ready) b.querySelector('.qrbox span').textContent = s.problem === 'offline' || s.problem === 'busy' ? 'KARG can\'t reach the internet right now. Trying again.' : 'Getting a code…';
  b.querySelector('.btn').onclick = phoneQuit; b.querySelector('.btn').focus();
  Object.assign(phoneDlg, { url: s.pair.url, ready: s.pair.ready }); clearInterval(phoneDlg.timer); const till = Date.now() + s.pair.left * 1000;
  phoneDlg.timer = setInterval(() => { if (Date.now() > till && !phoneS.ask) { clearInterval(phoneDlg.timer); phoneConnect(); } }, 1000);
}
function phoneAsk(a) {
  if (phoneDlg && phoneDlg.kind === 'ask' && phoneDlg.number === a.number) return;
  const b = phoneOpen('ask', `<h2>Allow this phone?</h2><p>Only press Allow if your phone shows the same number.</p><div class="phonenum"></div>
    <p class="d">It will be able to see your agents, send messages, allow commands once, and stop work.</p>
    <div class="row"><button class="btn primary" type="button"></button><button class="btn" type="button">Don't allow</button></div>`, 'Allow this phone?');
  b.querySelector('h2').textContent = `Allow this ${a.name}?`; b.querySelector('.phonenum').textContent = a.number.slice(0, 3) + ' ' + a.number.slice(3);
  const [yes, no] = b.querySelectorAll('.btn'); phoneDlg.number = a.number;
  yes.textContent = native ? 'Allow with Touch ID' : 'Allow'; no.onclick = phoneQuit; no.focus();                   // a stray Return never lets a phone in
  yes.onclick = () => { if (phoneAsked) return; if (!native) { phoneDo('allow', { ok: true }); return; } phoneAsked = askOwner(`let this ${a.name} control KARG`, (ok) => { if (!phoneAsked) return; phoneAsked = false; if (ok) phoneDo('allow', { ok: true }); }); };
}
let ownerDone = null;
function askOwner(why, done) { if (ownerDone) return false; ownerDone = done; native.postMessage({ action: 'confirmOwner', why }); return true; }      // one question at a time
window.kernOwner = (ok) => { const done = ownerDone; ownerDone = null; if (done) done(ok); };       // the Mac's own Touch ID or password window answered
window.kernSleep = () => { if (phoneS && phoneS.connected) postj('/api/phone/sleep'); if (typeof friendsS !== 'undefined' && friendsS && friendsS.shares.some((s) => s.state === 'on')) postj('/api/friends/sleep'); };

function phoneList() {
  const s = phoneS, b = phoneOpen('list', `<h2>Phones</h2><div class="rows"></div><div class="stopcode"><p>Stop code, for when you lose your phone while you're out. Write it down.</p><div class="phonenum words"></div><p class="d"></p></div>
    <div class="row"><button class="btn primary" type="button">Done</button><button class="btn" type="button">Connect another phone</button></div>`, 'Phones');
  const rows = b.querySelector('.rows');
  if (!s.phones.length) rows.appendChild(el('p', 'd')).textContent = 'No phone is connected.';
  s.phones.forEach((p) => {
    const r = el('div', 'row', '<div class="grow"><div class="t"></div><div class="d"></div></div><button class="btn" type="button">Remove</button>'); rows.appendChild(r);
    r.querySelector('.t').textContent = p.name; r.querySelector('.d').textContent = [p.on ? 'Connected now' : `Used ${ago(p.last)}`, `added ${ago(p.added)}`, p.faceid ? '' : 'can\'t allow commands'].filter(Boolean).join(' · ');
    r.querySelector('.btn').setAttribute('aria-label', `Remove ${p.name}`); r.querySelector('.btn').onclick = () => phoneDo('remove', { pid: p.pid });
  });
  b.querySelector('.stopcode').hidden = !s.stop; b.querySelector('.words').textContent = s.stop;
  b.querySelector('.stopcode .d').textContent = `Type it at ${(s.site || '').replace(/^https?:\/\//, '')}/lost in any browser. It can only turn phone control off.`;
  const [done, more] = b.querySelectorAll(':scope > .row .btn'); done.onclick = phoneQuit; more.onclick = () => { phoneClose(true); phoneConnect(); }; done.focus();
}
function phonePlan() {
  const b = phoneOpen('plan', '<h2>Use KARG from your phone</h2><p>See your agents, answer them and stop them from anywhere. Phone control is part of the paid plan.</p><div class="row"><button class="btn primary" type="button">OK</button></div>', 'Use KARG from your phone');
  b.querySelector('.btn').onclick = phoneQuit; b.querySelector('.btn').focus();
}
phoneBtn.onclick = async () => { await phoneLoad(); if (!phoneS) return; if (!phoneS.pro) phonePlan(); else if (phoneS.phones.length) phoneList(); else phoneConnect(); };
phoneLoad();
