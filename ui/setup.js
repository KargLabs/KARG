// The Set up button (agentsetup.py): one dialog that installs the companies' own programs and starts their sign-in, for one agent
// from the model menu, for all of them, or as the question on first launch.
let setupOpen = null;                                      // the open dialog's own update function
const setupSub = (a) => a.state === 'account' ? 'Signed in, but this account cannot use it' : a.state === 'signin' ? 'Set up: sign in' : a.state === 'old' ? 'Set up: needs an update' : 'Set up';
function setupEv(ev) {
  if (setupOpen) return setupOpen(ev);
  if (ev.step === 'ready') toast(`${ev.label} is ready. Choose it in the model menu.`);
  else if (ev.step === 'failed') toast(`${ev.label} is not set up yet. ${ev.text}`);
}
async function useAgent(a) {                               // the same question and switch as in the model menu
  if (busy) return toast('Wait for KARG to finish this reply first.');
  if (!a.ok) { if (!(await askCloud(a))) return; const r = await post('/api/cloud/consent', { id: a.id }); if (r.error) return toast(r.error); }
  if (!(await api('/api/model', { id: a.id }))) toast('KARG is busy. Choose it in the model menu when it is done.');
}
async function cloudSetup(ids, first) {
  const r = await post('/api/cloud/setup', { what: 'list' }); if (!r.agents) return toast(r.error || 'KARG could not look for them.');
  const all = r.agents.filter((a) => !ids || ids.includes(a.id)), one = !!ids && all.length === 1, a0 = all[0]; if (!all.length) return;
  const by = Object.fromEntries(all.map((a) => [a.id, a])), pick = new Set(all.filter((a) => one || a.state === 'ready' || live(a)).map((a) => a.id));
  const [v, end] = cloudDialog('setupdlg', `<h2 id="cloud-t"></h2><p class="how"></p><ul class="ranks"></ul><p class="fine-print"></p>
    <div class="row"><button class="btn primary" type="button"></button><button class="btn" type="button"></button></div>`, () => { setupOpen = null; });
  const ul = v.querySelector('.ranks'), [go, no] = v.querySelectorAll('.row .btn'); let started = all.some(live);
  v.querySelector('h2').textContent = one ? (['signin', 'account'].includes(a0.state) ? `Sign in to ${a0.label}` : `Set up ${a0.label}`) : 'Which AIs do you have an account with?';
  v.querySelector('.how').textContent = one ? `KARG ${['signin', 'account'].includes(a0.state) ? '' : `runs ${a0.company}'s own installer, then `}opens ${a0.company}'s sign-in page in your browser.`
    : "Tick the ones you want in KARG. KARG runs each company's own installer, then opens its sign-in page in your browser.";
  v.querySelector('.fine-print').textContent = `KARG never sees your password. Nothing is sent to ${one ? a0.company : 'a company'} until you choose it for a chat.`;
  function live(a) { return !!a.job && ['wait', 'install', 'signin', 'terminal'].includes(a.job.step); }
  const say = (a) => {
    const j = a.job;
    if (j && j.step === 'wait') return 'Waiting for its turn';
    if (j && j.step === 'install') return `Installing from ${a.from}`;
    if (j && j.step === 'signin') return j.code ? `Type this code on ${a.company}'s page:` : 'Finish signing in on the page in your browser.' + (j.text !== 'slow' ? '' : j.url ? ' If no page opened, open it here or use Terminal.' : ' If no page opened, use Terminal.');
    if (j && j.step === 'terminal') return 'Choose how to sign in, in the Terminal window that opened';
    if (a.state === 'ready') return 'Ready';
    if (a.state === 'account') return a.refused;
    if (j && j.step === 'failed') return j.text;
    return [a.about && a.about.replace(/\.?$/, '.'), a.state === 'signin' ? 'On this Mac, not signed in.' : a.state === 'old' ? `Too old. Updates from ${a.from}.` : a.from ? `Installs from ${a.from}.` : ''].filter(Boolean).join(' ');
  };
  const draw = () => {
    const at = document.activeElement && document.activeElement.dataset ? document.activeElement.dataset.k : null;
    ul.innerHTML = '';
    all.forEach((a) => {
      const on = live(a), li = el('li', 'rank', `<span class="grow"><span class="t"></span><span class="d" role="status"></span></span>`), d = li.querySelector('.d');
      li.querySelector('.t').textContent = a.label; d.textContent = say(a); d.classList.toggle('bad', !on && (a.state === 'account' || a.state !== 'ready' && !!a.job && a.job.step === 'failed')); d.classList.toggle('good', !on && a.state === 'ready');
      if (!one) {
        const c = el('input'); c.type = 'checkbox'; c.checked = pick.has(a.id); c.disabled = on; c.dataset.k = a.id; c.setAttribute('aria-label', `Use ${a.label}`);
        c.onchange = () => { c.checked ? pick.add(a.id) : pick.delete(a.id); draw(); }; li.prepend(c);
      }
      if (on && a.job.step === 'signin') {
        if (a.job.code) { const p = el('span', 'code'); p.textContent = a.job.code; li.querySelector('.grow').appendChild(p); }
        if (a.job.url && (a.job.code || a.job.text === 'slow')) { const o = el('button', 'btn'); o.type = 'button'; o.textContent = 'Open the page'; o.dataset.k = a.id + 'page'; o.onclick = () => openOut(a.job.url); li.appendChild(o); }
      }
      const small = (text, k, fn) => { const b = el('button', 'btn'); b.type = 'button'; b.textContent = text; b.dataset.k = a.id + k; b.onclick = fn; li.appendChild(b); };
      if (on && a.job.step === 'install') li.appendChild(el('span', 'spin')).setAttribute('aria-hidden', 'true');
      if (on && a.job.step === 'signin' && a.job.text === 'slow') small('Use Terminal', 'term', () => post('/api/cloud/setup', { what: 'terminal', id: a.id }));
      if (on) small('Stop', 'stop', () => post('/api/cloud/setup', { what: 'stop', id: a.id }));
      else if (a.state === 'signin' && a.job && ['failed', 'stopped'].includes(a.job.step)) small('Use Terminal', 'term', () => cloudSignin(a));
      else if (a.state === 'account') { if (a.fix) small(`Open ${a.company}`, 'fix', () => openOut(a.fix)); small('Other account', 'term', () => cloudSignin(a)); }
      ul.appendChild(li);
    });
    const running = all.some(live), todo = all.filter((a) => pick.has(a.id) && a.state !== 'ready' && !live(a)), ready = all.filter((a) => pick.has(a.id) && a.state === 'ready');
    const failed = todo.some((a) => a.state === 'account' || a.job && a.job.step === 'failed');
    go.dataset.do = todo.length ? 'start' : running ? 'wait' : ready.length ? 'use' : 'none';
    go.textContent = todo.length ? (failed ? 'Try again' : one ? (a0.state === 'signin' ? 'Sign in' : 'Install and sign in') : `Set up ${todo.length}`)
      : running ? 'Setting up' : !one && !ready.length ? 'Set up' : one || ready.length === 1 ? `Use ${ready[0] ? ready[0].label : a0.label}` : 'Choose the order';
    go.disabled = go.dataset.do === 'wait' || go.dataset.do === 'none';
    no.textContent = running ? 'Hide' : ready.length && (started || one) ? 'Done' : first ? "Skip, use KARG's own model" : 'Cancel';
    const b = at && ul.querySelector(`[data-k="${at}"]`); if (b && !b.disabled) b.focus(); else if (!v.contains(document.activeElement) || document.activeElement.disabled) (go.disabled ? no : go).focus();
  };
  setupOpen = (ev) => { const a = by[ev.id]; if (!a) return; a.job = ev; if (ev.step === 'ready') { a.state = 'ready'; pick.add(a.id); } else if (ev.step === 'refused') a.state = 'account'; else if (ev.step === 'signin' || ev.step === 'terminal') a.state = 'signin'; draw(); };
  no.onclick = () => end(null);
  go.onclick = async () => {
    if (go.dataset.do === 'start') {
      started = true; go.disabled = true;
      for (const a of all.filter((x) => pick.has(x.id) && x.state !== 'ready' && !live(x))) { a.job = null; const x = await post('/api/cloud/setup', { what: 'start', id: a.id }); if (x.error) toast(x.error); }
      return;                                              // the rows change as the backend tells what it is doing
    }
    const ready = all.filter((a) => pick.has(a.id) && a.state === 'ready'), d = await getj('/api/models'); end(true); if (!d || !d.cloud) return;
    if (ready.length === 1) { const a = d.cloud.agents.find((x) => x.id === ready[0].id); return a && useAgent(a); }
    const c = d.cloud, has = new Set(ready.map((a) => a.id));
    if (!c.ranked_ok) c.ranking = { ...c.ranking, order: [...c.ranking.order.filter((id) => has.has(id)), ...c.ranking.order.filter((id) => !has.has(id))], off: c.ranking.order.filter((id) => !has.has(id)) };
    askRanking(c);
  };
  draw();
}
