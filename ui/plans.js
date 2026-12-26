// Plans: the unlock screen (pay by month or year on a Stripe page in the browser), "Already paid?", and the plan part of the model menu.
// Uses kern.js: el, add, getj, api helpers, clearSetup, showLicense, backToModels, backToChat, showTop, lockComposer.
const dollars = (c) => '$' + (c % 100 ? (c / 100).toFixed(2) : c / 100);
const planDay = (t) => new Date(t * 1000).toLocaleDateString(undefined, { month: 'long', day: 'numeric', year: 'numeric' });
const planAsk = (what, body) => fetch('/api/plan/' + what, { method: 'POST', headers: { 'Content-Type': 'application/json', 'X-KARG-Token': TOKEN }, body: JSON.stringify(body || {}) }).then((x) => x.json()).catch(() => ({ ok: false, error: 'KARG could not reach its backend.' }));
const openPage = (url) => { if (native) native.postMessage({ action: 'open', url }); else window.open(url, '_blank'); };
let payUrl = '';

function planScreen(kind, html) {
  clearSetup();
  setup = add(el('section', 'setup unlock', HELMET + html + '<p class="dl-err" id="pl-err" role="alert" hidden></p>'));
  setup.dataset.kind = kind; lockComposer(true); setTimeout(showTop, 0); return setup;
}
const planOops = (t) => { const e = $('pl-err'); if (e) { e.hidden = !t; e.textContent = t || ''; } };
function planFoot(back = 'Back to models') {
  const f = setup.appendChild(el('div', 'pl-foot')), b = el('button', 'ghost', back); b.type = 'button'; b.onclick = phase === 'needs_license' ? () => showLicense() : backToModels; f.appendChild(b);
  if (fromChat) f.appendChild(backToChat()); return f;
}
function planLink(foot, text, go) { const b = el('button', 'ghost', text); b.type = 'button'; b.onclick = go; foot.insertBefore(b, foot.firstChild); }

async function showUnlock() {
  planScreen('unlock', '<h1>Unlock every model</h1><p id="pl-wait">Getting the price…</p>');
  const d = await getj('/api/plan'); if (!setup || setup.dataset.kind !== 'unlock') return;
  if (!d) return planOops('KARG could not reach its backend.');
  if (!d.on) { if (!d.error) return showLicense(null, true); $('pl-wait').hidden = true; planOops(d.error); const f = planFoot(); planLink(f, 'Have a license key?', () => showLicense(null, true)); return; }
  const sub = d.license && d.license.sub;
  if (sub && sub.waiting) return showPaying();
  d.models.sort((a, b) => b.fits - a.fits || a.size - b.size); const m = d.prices.month.cents, y = d.prices.year.cents, runs = d.models.filter((x) => x.fits), save = m * 12 - y;
  planScreen('unlock', `<h1>Unlock every model</h1>
    <p>One plan covers all of KARG's models on this Mac, with no usage limits. KARG 35B stays free either way.</p>
    <ul class="pl-models" aria-label="Models in the plan"></ul>
    ${runs.length || !d.models.length ? `<form id="pl-form">
      <fieldset class="pl-pick"><legend>Choose how to pay</legend>
        <label><input type="radio" name="plan" value="month"><span><b>${dollars(m)} a month</b><small>Charged every month</small></span></label>
        <label><input type="radio" name="plan" value="year"><span><b>${dollars(y)} a year</b><small>${save > 0 ? 'Saves ' + dollars(save) + ' over twelve months' : 'Charged once a year'}</small></span></label>
      </fieldset>
      <label class="pl-agree"><input type="checkbox" id="pl-agree"><span></span></label>
      <button class="btn primary big" id="pl-go" type="submit">Continue to payment</button>
      <p class="fine">You pay on a Stripe page in your browser. KARG never sees your card. Any sales tax is shown there before you pay.</p>
      ${d.pages ? '<p class="fine pl-pages">By paying you accept the <button type="button" data-page="terms">terms</button>. See also <button type="button" data-page="refunds">refunds</button> and <button type="button" data-page="privacy">privacy</button>.</p>' : ''}
    </form>` : `<p class="pl-none"></p>`}`);
  setup.querySelectorAll('[data-page]').forEach((b) => b.onclick = () => openPage(d.pages[b.dataset.page]));
  const ul = setup.querySelector('.pl-models');
  d.models.forEach((x) => { const li = el('li', x.fits ? '' : 'no', '<span></span><small></small>'); renderModelName(li.children[0], x.name.replace(/\s*\(.*?\)/, '').replace(/ · [0-9]+ GB RAM tier$/, ''));
    li.children[1].textContent = x.fits ? Number.isFinite(d.free_disk) && d.free_disk < x.size + 2e9 ? `Runs on this Mac once ${Math.ceil(x.size / 1e9) + 2} GB is free. ${Math.floor(d.free_disk / 1e9)} GB is free now` : `Runs on this Mac · ${gb(x.size)} GB download` : `Needs ${x.ram} GB of memory. This Mac has ${d.mac_gb} GB`; ul.appendChild(li); });
  ul.hidden = !d.models.length;
  const foot = planFoot();
  planLink(foot, 'Have a license key?', () => showLicense(null, true));
  if (d.move) planLink(foot, 'Already paid?', showMove);
  if (sub && sub.text) planOops(sub.text);
  if (sub && sub.state === 'unpaid') { const b = el('button', 'btn primary big', 'Update your card'); b.type = 'button'; b.onclick = () => planManage(false); const f = $('pl-form'); if (f) f.replaceWith(b); return; }
  const form = $('pl-form'); if (!form) { setup.querySelector('.pl-none').textContent = `This Mac has ${d.mac_gb} GB of memory, which is too little for these models, so a plan would not add anything here.`; return; }
  const chosen = () => form.querySelector('[name=plan]:checked').value;
  const words = () => { const p = chosen(); form.querySelector('.pl-agree span').textContent = `I agree that my plan renews at ${dollars(d.prices[p].cents)} every ${p} until I cancel. I can cancel any time in KARG.`; $('pl-agree').checked = false; };
  form.querySelector('[value=month]').checked = true; words();
  form.querySelectorAll('[name=plan]').forEach((x) => x.onchange = words);
  form.onsubmit = async (e) => {
    e.preventDefault(); planOops('');
    if (!$('pl-agree').checked) { planOops('Tick the box to agree to the renewal first.'); $('pl-agree').focus(); return; }
    const go = $('pl-go'); go.disabled = true; go.textContent = 'Opening Stripe';
    const r = await planAsk('start', { plan: chosen(), agreed: true });
    if (r.ok) { payUrl = r.url; openPage(r.url); showPaying(); return; }
    go.disabled = false; go.textContent = 'Continue to payment'; planOops(r.error);
  };
  setTimeout(() => form.querySelector('[value=month]')?.focus({ preventScroll: true }), 30);
}
function showPaying() {
  planScreen('paying', `<h1 tabindex="-1">Finish paying in your browser</h1><p role="status">This Mac unlocks by itself a few seconds after you pay. Keep KARG open.</p><div class="pl-row"></div>`);
  const row = setup.querySelector('.pl-row');
  if (payUrl) { const b = row.appendChild(el('button', 'btn', 'Open the page again')); b.type = 'button'; b.onclick = () => openPage(payUrl); }
  const c = row.appendChild(el('button', 'ghost', payUrl ? 'Choose again' : 'Start again')); c.type = 'button'; c.onclick = async () => { payUrl = ''; await planAsk('stop'); showUnlock(); };
  setup.querySelector('h1').focus({ preventScroll: true });
}
function showMove() {
  planScreen('move', `<h1>Use your plan on this Mac</h1><p>Copy both from the receipt Stripe emailed you. A plan works on one Mac at a time, so the other one goes back to KARG 35B.</p>
    <form id="mv-form" class="lic"><label for="mv-mail">Email you paid with</label><input id="mv-mail" type="email" autocomplete="email" required maxlength="200">
    <label for="mv-no">Invoice number</label><input id="mv-no" type="text" autocomplete="off" autocapitalize="characters" spellcheck="false" placeholder="AB12CD34-0001" required maxlength="40"><button class="btn primary big" id="mv-go" type="submit">Move my plan here</button></form>
    <p class="fine">Can't find the receipt? Search your email for KARG and "receipt", or write to karglabs@gmail.com.</p>`);
  planFoot(); setTimeout(() => $('mv-mail').focus({ preventScroll: true }), 30);
  $('mv-form').onsubmit = async (e) => {
    e.preventDefault(); planOops(''); const go = $('mv-go'); go.disabled = true; go.textContent = 'Checking';
    const r = await planAsk('move', { email: $('mv-mail').value.trim(), invoice: $('mv-no').value.trim() });
    const again = (why) => { if (!go.isConnected) return; go.disabled = false; go.textContent = 'Move my plan here'; planOops(why); };
    if (!r.ok) again(r.error); else setTimeout(again, 20000, 'KARG could not confirm the move yet. Check your internet connection and try again.');      // planEv shows the unlocked screen first
  };
}
async function planManage(cancel) { const r = await planAsk('manage', { cancel }); if (r.ok) openPage(r.url); else if (setup && $('pl-err')) planOops(r.error); else note(r.error, true); }

// the server's answer changed: paid, cancelled, moved, or a payment failed
function planEv(ev) {
  const s = ev.license.sub || {}, waitingHere = setup && ['paying', 'unlock', 'move'].includes(setup.dataset.kind);
  if (ev.license.plan === 'paid' && waitingHere && phase !== 'needs_license') {
    payUrl = ''; planScreen('unlocked', '<h1 tabindex="-1">Every model is unlocked</h1><p role="status">Pick one to download. You can manage or cancel your plan from the model menu.</p>');
    const b = setup.appendChild(el('button', 'btn primary big', 'See the models')); b.type = 'button'; b.onclick = backToModels; b.focus({ preventScroll: true });
    if (fromChat) setup.appendChild(el('div', 'pl-foot')).appendChild(backToChat());
  } else if (setup && setup.dataset.kind === 'paying' && !s.waiting && ev.license.plan !== 'paid') showUnlock();
  else if (setup && setup.dataset.kind === 'models' && phase === 'needs_model') backToModels();
}
function planLine(s) {
  if (s.state === 'ending') return `All models until ${planDay(s.ends)}. Cancelled, so it won't renew.`;
  if (s.state === 'past_due') return `Your last payment didn't go through. Update your card by ${planDay(s.until)} to keep the paid models.`;
  return `All models, ${s.cents ? dollars(s.cents) + ' a ' + s.interval + ', ' : ''}renews ${planDay(s.renews)}`;
}
// the plan part of the model menu and of Settings; returns false when there is none, so the menu shows the free or key lines
function planMenu(lic, menu, done) {
  const s = lic.sub, item = (t, go) => { const b = menu.appendChild(el('button', '', '<span class="tick"></span><span></span>')); b.type = 'button'; b.children[1].textContent = t; b.onclick = () => { done(); go(); }; };
  if (lic.plan === 'paid' && s) {
    menu.appendChild(el('div', 'empty-note' + (s.state === 'past_due' ? ' bad' : ''))).textContent = planLine(s);
    item(s.state === 'past_due' ? 'Update your card…' : 'Manage plan, card and receipts…', () => planManage(false));
    if (s.state !== 'ending') item('Cancel plan…', () => planManage(true));
    return true;
  }
  if (s && s.text) menu.appendChild(el('div', 'empty-note bad')).textContent = s.text;
  if (s && s.state === 'unpaid') { item('Update your card…', () => planManage(false)); item('Cancel plan…', () => planManage(true)); }
  return false;
}
