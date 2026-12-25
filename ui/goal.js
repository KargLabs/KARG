// Persistent mode: an objective's goal. The form to start it, how it is going, and the questions that wait for an answer.
// The backend (goal.py, server.py) does the work and keeps the state; this only draws it.
let goalForm = null, goalBusy = false;            // the open form; whether KARG works on a goal right now, in its output chat
const goalWhen = (t) => new Date(t * 1000).toLocaleString(undefined, { ...(Date.now() / 1000 - t > 72000 ? { weekday: 'short' } : {}), hour: 'numeric', minute: '2-digit' });
const goalSpan = (s) => { const m = Math.floor(s / 60), h = Math.floor(m / 60); return h ? `${h} h${m % 60 ? ` ${m % 60} min` : ''}` : `${m} min`; };
const goalDo = async (what, o, more) => { const r = await arenaDo('goal/' + what, { id: o.id, ...more }); return r; };

// called by arenaObjective: what an objective shows about its goal
function goalPart(o) {
  const g = o.goal, box = el('div', 'goalbox');
  if (!g) {
    const b = el('button', 'btn primary', 'Keep working on this'); b.type = 'button'; b.dataset.k = 'goal:' + o.id; b.onclick = () => goalOpen(o, box, b);
    box.append(b, Object.assign(el('span', 'hint'), { textContent: o.ais.length > 1 ? `Your agents work as a team until your goal is done. ${o.ais[0].name} leads.` : 'KARG goes on by itself until your goal is done.' })); box.classList.add('idle'); return box;
  }
  g.asks.forEach((a) => box.appendChild(goalAsk({ ...a, goal: o.id }, g.ask)));
  const live = g.state === 'working', wait = live && g.wait > Date.now() / 1000, stuck = live && !g.live && !g.held && !wait && g.asks.length, spin = live && g.live, all = g.checks.length && g.checks.every((c) => c.state === 'passed');
  const s = el('section', `goal s-${spin ? 'working' : g.state === 'done' ? 'done' : g.state === 'limit' || stuck ? 'waiting' : 'idle'}`, '<header><span class="helm"><i></i></span><div><h3></h3><p></p></div><div class="acts"></div></header><p class="note" hidden></p><p class="text"></p><ul></ul><div class="meters"></div>');
  s.setAttribute('aria-label', 'Progress'); const [head, sub] = [s.querySelector('h3'), s.querySelector('header p')], acts = s.querySelector('.acts'), L = g.live || {};
  const doing = { plan: 'plans the work', do: g.improving ? 'improves it' : 'works on the next part', check: 'tests the checks', join: 'puts the parts together', final: 'writes the final result' }[L.kind] || 'works';
  head.textContent = live ? wait ? 'Waiting for a cloud AI' : stuck ? 'Waiting for you' : g.held ? 'Paused while you use KARG' : 'Working' : g.state === 'done' ? 'Done. All checks passed' : g.state === 'limit' ? (g.why === 'steps' ? 'Stopped at your cloud AI limit' : 'Stopped at your time limit') : 'Stopped';
  sub.textContent = !live ? { done: `${g.tester ? `Your agent ${g.tester}` : 'KARG'} tested each one. Try it yourself too.`, limit: 'Everything so far is saved. It can go on from here.', stopped: g.why || 'Everything so far is saved. Continue picks up from here.' }[g.state]
    : wait ? `It goes on at ${goalWhen(g.wait)}. Everything so far is saved.` : stuck ? 'The other parts are done or need your answer first.' : g.held ? 'It goes on 3 minutes after you are done, or when you press Go on now.'
      : L.kind ? `${L.who} ${doing}, with ${L.ai}.${L.kind === 'do' && g.next ? ` This part: ${g.next}` : ''}` : 'It starts when KARG has finished what it is doing.';
  if (g.improving && live && all) sub.textContent += ' All checks passed. It keeps improving until you stop it or it reaches a limit.';
  const btn = (text, go, main) => { const b = el('button', 'btn' + (main ? ' primary' : '')); b.type = 'button'; b.textContent = text; b.dataset.k = `goal-${text}:${o.id}`; b.onclick = async () => { b.disabled = true; await go(b); b.disabled = false; }; acts.appendChild(b); };
  if (live) { if (g.held || stuck) btn('Go on now', () => goalDo('go', o), true); btn('Stop', () => goalDo('stop', o)); }
  else {
    if (g.state === 'done') { btn('See the result', () => page.querySelectorAll('[data-k]').forEach((b) => { if (b.dataset.k === 'output:' + o.id) b.click(); }), true); btn('Keep improving', () => goalDo('improve', o)); }
    else if (g.state === 'limit' && g.why !== 'steps') btn('Give it 4 more hours', () => goalDo('extend', o), true);
    else if (g.state === 'stopped') btn('Continue', () => goalDo('go', o), true);
    btn('Change', (b) => goalOpen(o, box, b));
  }
  const n = s.querySelector('.note'); n.textContent = g.note || ''; n.hidden = !g.note || !live; s.querySelector('.text').textContent = g.goal;
  const list = s.querySelector('ul'); list.hidden = !g.checks.length;
  const first = g.checks.findIndex((c) => c.state !== 'passed');
  g.checks.forEach((c, i) => {
    const pass = c.state === 'passed', now = !pass && spin && i === first, li = el('li', pass ? 'pass' : now ? 'now' : '', `<svg viewBox="0 0 16 16" aria-hidden="true"><circle cx="8" cy="8" r="6.5"/>${pass ? '<path d="M5 8.2l2.1 2.1L11.2 6"/>' : ''}</svg><span></span><span class="st"></span>`);
    li.children[1].textContent = c.text; li.title = c.note || ''; li.children[2].textContent = pass ? 'Passed' : now ? 'Working on it' : 'Not yet'; list.appendChild(li);
  });
  const meter = (t, v, part, note) => { const m = el('div', 'meter', '<div><span></span><b></b></div><div class="goal-bar"><i></i></div><p></p>'); m.querySelector('span').textContent = t; m.querySelector('b').textContent = v; m.querySelector('i').style.width = Math.min(100, part * 100) + '%'; m.querySelector('p').textContent = note; s.querySelector('.meters').appendChild(m); };
  meter('Time', `${goalSpan(g.spent)} of ${goalSpan(g.hours * 3600)}`, g.spent / (g.hours * 3600), 'Only counts while it works.');
  if (g.steps) meter('Cloud AI steps', `${Math.min(g.used, g.steps)} of ${g.steps}`, g.used / g.steps, g.backup ? g.capped ? `${g.backup} on this Mac does the work now.` : `Then ${g.backup} on this Mac goes on.` : 'Then KARG stops, because it has no model of its own on this Mac.');
  box.appendChild(s); return box;
}

// a step that waits for the person: on the objective and in the output chat (kern.js)
function goalAsk(a, mode) {
  const s = el('section', 'goal-ask', '<strong></strong><p></p><pre></pre><p class="at"></p><div class="ask-row"><button class="btn primary" type="button">Allow once</button><button class="btn" type="button">Skip this step</button></div>'), [yes, no] = s.querySelectorAll('button');
  s.dataset.ask = a.id; s.setAttribute('aria-label', 'Needs your OK'); s.children[0].textContent = `${a.who} needs your OK`;
  s.children[1].textContent = a.why || (mode === 'every' ? 'You asked KARG to ask about every command.' : a.name === 'run' ? 'KARG asks before commands that could change or send something outside this folder.' : `This step (${pretty(a.name)}) needs you, so KARG won't do it by itself.`);
  s.children[2].textContent = a.preview; s.children[3].textContent = `Asked at ${goalWhen(a.at)}. KARG works on other parts until you answer.`;
  yes.dataset.k = 'yes:' + a.id; no.dataset.k = 'no:' + a.id;
  const go = (allow) => async () => { yes.disabled = no.disabled = true; const r = await post('/api/arena/goal/answer', { id: a.goal, q: a.id, allow }); if (r.error) { toast(r.error); yes.disabled = no.disabled = false; } arenaFresh(); };
  yes.onclick = go(true); no.onclick = go(false); if (a.answer) goalAnswered(s, a.answer === 'yes'); return s;
}
function goalAnswered(s, allow) { s.classList.add('over'); s.querySelector('.ask-row').remove(); s.querySelector('.at').textContent = allow ? 'Allowed once. KARG does it in one of its next steps.' : 'Skipped. KARG leaves this step out.'; }
const goalAnswer = (ev) => log.querySelectorAll(`[data-ask="${ev.id}"]`).forEach((s) => { if (!s.classList.contains('over')) goalAnswered(s, ev.allow); });

// ---- in the output chat (kern.js) ----
function goalStep(ev) {
  closeMsg(); const w = { plan: 'Plan', check: 'Test', join: 'Putting it together', final: 'Final result' }[ev.kind] || 'Next part', d = add(el('div', 'goal-step', '<strong></strong><span></span><p></p>'));
  d.children[0].textContent = w; d.children[1].textContent = `${goalWhen(ev.when)}  ·  ${ev.who ? ev.who + ', ' : ''}${ev.ai}`; d.children[2].textContent = ev.text || ''; d.children[2].hidden = !ev.text; stick();
}
function goalEnd(ev) {
  closeMsg(); const d = add(el('div', 'note goal-end ' + ev.state)); d.textContent = ev.text; stick(); if (!(ev.files || []).length) return;
  const c = add(el('article', 'result', '<header><span class="what">Files made or changed for this goal</span></header>')); ev.files.slice().reverse().forEach((f) => fileCard(c, f)); stick();
}
function goalLive(on) { goalBusy = !!on; input.placeholder = on ? 'Tell KARG what to change' : 'Ask KARG to do something'; }

// ---- the form ----
function goalOpen(o, box, by) {
  const g = o.goal, f = el('form', 'pform goal-form', `<div><h3>Keep working until it's done</h3><p class="hint">KARG plans the next step, does it, saves, and goes again. You can leave.</p></div>
    <label>Goal<textarea name="goal" rows="2" maxlength="4000" required placeholder="A jump-and-run game for the Mac with three levels, sound and a score."></textarea></label>
    <div class="when"><span class="lab">It's done when</span><div class="checks"></div><div class="form-row"><button class="btn small" type="button">Add a check</button><p class="hint">Leave this empty and KARG writes the checks from your goal.</p></div></div>
    <div class="inline"><label>Time limit<select name="hours"><option value="2">2 hours</option><option value="8">8 hours</option><option value="24">1 day</option><option value="72">3 days</option></select></label>
      <label>Cloud AI limit<select name="steps"><option value="0">None, stay on this Mac</option><option value="20">20 steps</option><option value="40">40 steps</option><option value="100">100 steps</option></select></label>
      <label>Commands<select name="ask"><option value="risky">Ask about risky ones</option><option value="every">Ask about every one</option></select></label></div>
    <p class="hint to" role="status"></p>
    <label class="more"><span class="sw"><input name="more" type="checkbox"><i></i></span><span><b>Keep improving after it's done</b><span class="hint">Goes on until you stop it or it reaches a limit.</span></span></label>
    <p class="err" role="alert" hidden></p>
    <div class="form-row"><button class="btn primary" type="submit">Start working</button><button class="btn" type="button" data-end>Cancel</button><p class="hint">Leave your Mac plugged in with the lid open.</p></div>`);
  const E = f.elements, checks = f.querySelector('.checks'), err = f.querySelector('.err'), to = f.querySelector('.to'); let info = null;
  const line = (v, focus) => { const r = el('div', '', '<input maxlength="200" aria-label="Check" placeholder="Level one can be played to the end" autocomplete="off"><button class="ghost icon" type="button" aria-label="Remove this check">✕</button>'); r.firstChild.value = v; r.lastChild.onclick = () => { r.remove(); checks.parentNode.querySelector('.btn').focus(); }; r.firstChild.onkeydown = (e) => { if (e.key === 'Enter') { e.preventDefault(); if (r.firstChild.value.trim()) line('', true); } }; checks.appendChild(r); if (focus) r.firstChild.focus(); };
  if (g) { E.goal.value = g.goal; E.hours.value = [2, 8, 24, 72].includes(g.hours) ? g.hours : 8; E.steps.value = g.steps; E.ask.value = g.ask; E.more.checked = g.more; g.checks.forEach((c) => line(c.text)); } else { E.hours.value = 8; E.steps.value = 40; }
  const tell = () => {
    if (!info) { to.textContent = 'Looking up which AIs work on this.'; return; }
    const n = +E.steps.value, own = info.backup ? `${info.backup} on this Mac` : '';
    to.textContent = !info.to.length ? `${andList(info.who)} ${info.who.length > 1 ? 'work' : 'works'} on it, on this Mac.` : !n ? own ? `The goal and your files stay on this Mac. ${own} does the work.` : 'KARG has no model of its own on this Mac, so it needs some cloud AI steps.'
      : `The goal and the files KARG opens for it can go to ${andList(info.to)}. After ${n} steps, or when your plan runs out, ${own ? own + ' goes on' : 'KARG stops, because it has no model of its own on this Mac'}.`;
  };
  const end = () => { goalForm = null; arenaNaming = null; const b = page.querySelector('.arena'); if (b) { arenaDraw(b); const k = [...b.querySelectorAll('[data-k]')].find((x) => x.dataset.k === by.dataset.k); if (k) k.focus(); } };
  E.steps.onchange = tell; tell(); f.querySelector('.when .btn').onclick = () => line('', true); f.querySelector('[data-end]').onclick = end;
  f.onkeydown = (e) => { if (e.key === 'Escape') { e.preventDefault(); e.stopPropagation(); end(); } };
  f.onsubmit = async (e) => {
    e.preventDefault(); const go = f.querySelector('[type=submit]'); go.disabled = true; err.hidden = true;
    const r = await post('/api/arena/goal/start', { id: o.id, goal: E.goal.value, checks: [...checks.querySelectorAll('input')].map((i) => i.value).filter((v) => v.trim()), hours: +E.hours.value, steps: +E.steps.value, ask: E.ask.value, more: E.more.checked });
    go.disabled = false; if (r.error) { err.textContent = r.error; err.hidden = false; return; } goalForm = null; toast('KARG is working on it. You can leave.'); arenaFresh();
  };
  goalForm = arenaNaming = f; box.classList.remove('idle'); box.replaceChildren(f); E.goal.focus();
  post('/api/arena/goal/info', { id: o.id }).then((r) => { if (r.error) { err.textContent = r.error; err.hidden = false; to.textContent = ''; return; } info = r.info; tell(); });
}
