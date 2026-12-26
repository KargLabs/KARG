// The person's own agents: the Build an agent page, and the button above the message box that picks who works on the open chat.
// The backend keeps the agents and the order (team.py), and refuses mixes that are not allowed.
let crew = { ids: [], names: [], companies: [] }, agentsMade = [], agentsMost = 6, agentDraft = {};
const crewNames = () => crew.names;
function crewSet(t) { if (!t) return; crew = { ids: t.ids || [], names: t.names || [], companies: t.companies || [] }; crewDraw(); }
async function crewLoad() {
  const d = await getj('/api/agents'); if (!d) return;
  agentsMade = d.agents; agentsMost = d.most; crewSet(d.team); if (pageNow === 'crew') showPage('crew', null, true); homeSmall();
}
const crewWords = (n) => n.length < 3 ? n.join(', then ') : `${n[0]}, then ${n.length - 1} more`;
let crewOpen = false;
function crewClose(back) { if (!crewOpen) return; crewOpen = false; crewDraw(); if (back) $('crew').querySelector('.crew-btn').focus(); }
function crewDraw() {                                     // one button above the message box; its menu holds the agents, picked in the order they work
  const bar = $('crew'), had = bar.contains(document.activeElement) && document.activeElement.dataset.k, was = bar.querySelector('.crew-list'), top = was ? was.scrollTop : 0, names = crewNames(); bar.hidden = !agentsMade.length && !names.length; bar.innerHTML = '';
  const b = el('button', 'crew-btn', '<svg viewBox="0 0 20 20" aria-hidden="true"><circle cx="7.5" cy="7" r="2.8"/><path d="M2.5 16c.4-2.9 2.4-4.4 5-4.4s4.6 1.5 5 4.4M13 4.5a2.6 2.6 0 010 5M14.6 11.9c1.7.5 2.7 1.9 2.9 4.1"/></svg><span class="nm"></span><svg class="chev" viewBox="0 0 20 20" aria-hidden="true"><path d="M6 12l4-4 4 4"/></svg>');
  b.type = 'button'; b.dataset.k = 'btn'; b.classList.toggle('on', !!names.length); b.setAttribute('aria-haspopup', 'menu'); b.setAttribute('aria-expanded', String(crewOpen));
  b.querySelector('.nm').textContent = names.length ? crewWords(names) : 'Choose agents'; b.title = names.length ? `Working on this chat: ${names.join(', then ')}` : 'Choose which of your agents work on this chat';
  b.onclick = (e) => { e.stopPropagation(); crewOpen = !crewOpen; crewDraw(); const f = crewOpen && $('crew').querySelector('.crew-list button'); (f || $('crew').querySelector('.crew-btn')).focus(); }; bar.appendChild(b);
  if (crewOpen) {
    const m = el('div', 'menu wide crew-menu'), list = el('div', 'crew-list'); m.setAttribute('role', 'menu'); m.setAttribute('aria-label', 'Agents for this chat'); m.appendChild(el('div', 'grp')).textContent = 'They work in the order you pick them'; m.appendChild(list);
    const more = crew.ids.map((id, i) => ({ id, name: crew.names[i], role: '', model_label: 'On this chat', cloud: [] })).filter((a) => !agentsMade.some((x) => x.id === a.id));      // AIs picked by themselves, for an objective
    [...agentsMade, ...more].forEach((a) => {
      const n = crew.ids.indexOf(a.id), r = el('button', 'two', `<span class="tick">${n < 0 ? '' : crew.ids.length > 1 ? n + 1 : '✓'}</span><span class="txt"><span class="t"></span><span class="d"></span></span>`); r.type = 'button'; r.dataset.k = a.id;
      r.setAttribute('role', 'menuitemcheckbox'); r.setAttribute('aria-checked', String(n >= 0)); r.querySelector('.t').textContent = a.name; r.querySelector('.d').textContent = `${a.model_label}${a.cloud.length ? `, sent to ${andList(a.cloud)}` : ''}`; r.title = a.role;
      r.onclick = (e) => { e.stopPropagation(); crewPick(n >= 0 ? crew.ids.filter((x) => x !== a.id) : [...crew.ids, a.id]); }; list.appendChild(r);
    });
    const foot = (k, text, go) => { const r = el('button', 'two', '<span class="tick"></span><span class="txt"><span class="t"></span></span>'); r.type = 'button'; r.dataset.k = k; r.setAttribute('role', 'menuitem'); r.querySelector('.t').textContent = text; r.onclick = (e) => { e.stopPropagation(); go(); }; m.appendChild(r); };
    if (crew.ids.length) foot('none', 'Use no agents', () => crewPick([])); foot('build', 'Build an agent…', () => { crewClose(); showPage('agents'); });
    bar.appendChild(m); list.scrollTop = top;
  }
  if (had) (bar.querySelector(`[data-k="${had}"]`) || b).focus();
  if (!cloudNow || cloudNow.local) input.placeholder = names.length ? `Give ${names.length < 3 ? andList(names) : `${names.length} agents`} a task` : 'Ask KARG to do something';
}
document.addEventListener('click', (e) => { if (!$('crew').contains(e.target)) crewClose(); });
$('crew').addEventListener('keydown', (e) => {
  if (!crewOpen) return; if (e.key === 'Escape') { e.stopPropagation(); return crewClose(true); }
  if (e.key === 'Tab') return crewClose();
  if (!['ArrowDown', 'ArrowUp'].includes(e.key)) return; e.preventDefault(); const all = [...$('crew').querySelectorAll('.crew-menu button')], i = all.indexOf(document.activeElement); all[(i + (e.key === 'ArrowDown' ? 1 : -1) + all.length) % all.length].focus();
});
async function crewPick(ids) {
  if (busy) return toast('Wait for KARG to finish this reply first.');
  if (ids.length > agentsMost) return toast(`Up to ${agentsMost} agents can work on a chat.`);
  const off = ids.map((id) => agentsMade.find((a) => a.id === id)).find((a) => a && a.problem);
  if (off) { if (['consent', 'adult'].includes(off.problem)) { if (!(await agentOk(off.model))) return; } else return toast(off.problem); }
  const r = await post('/api/team', { ids }); if (r.error) return toast(r.error);
  crewSet(r); if (off) crewLoad(); if (!crewOpen) input.focus();
}
// the same yes the model menu asks for: where a cloud agent's chats go, or 18 and over for Abliterated
async function agentOk(model, d) {
  d = d || await getj('/api/models'); if (!d) return false;
  const c = d.cloud.agents.find((a) => a.id === model), m = d.models.find((x) => x.id === model);
  if (c && c.state !== 'ready') { cloudSignin(c); return false; }
  if (c && !c.ok) { if (!(await askCloud(c))) return false; const r = await post('/api/cloud/consent', { id: c.id }); if (r.error) { toast(r.error); return false; } }
  return !(m && m.strict && !d.strict_ok) || askAdult();
}

// Your agents: everyone the person built, and deleting them (with Undo)
function pageCrew(col) {
  col.classList.add('wide'); const head = el('div', 'page-head', '<div><h1>Your agents</h1><p class="lede">Pick them for a chat above its message box, or send them on a job in Agent Tasks.</p></div><button class="btn primary" type="button">New agent</button>');
  head.querySelector('button').onclick = () => { agentDraft = {}; showPage('agents'); }; col.appendChild(head);
  if (!agentsMade.length) { col.appendChild(el('p', 'empty-page')).textContent = 'You have not built an agent yet.'; return; }
  const box = col.appendChild(el('div', 'crew-cards')); agentsMade.forEach((a) => box.appendChild(crewCard(a)));
}
function crewCard(a) {
  const c = el('article', 'acard', `<header>${FACE}<div><h2></h2><p class="d"></p></div></header><p class="job"></p><p class="d sent"></p><div class="acts"><button class="btn" type="button">Edit</button><button class="btn" type="button">Delete</button></div>`), [ed, del] = c.querySelectorAll('.acts button');
  c.querySelector('h2').textContent = a.name; c.querySelector('header .d').textContent = a.model_label; c.querySelector('.job').textContent = c.querySelector('.job').title = a.role; c.querySelector('.sent').textContent = a.cloud.length ? `Its chats go to ${andList(a.cloud)}` : 'Stays on this Mac';
  ed.setAttribute('aria-label', `Edit ${a.name}`); del.setAttribute('aria-label', `Delete ${a.name}`);
  ed.onclick = () => { agentDraft = { id: a.id, name: a.name, role: a.role, model: a.model, pick: a.pick || '', pick_name: a.pick_name || '', backup: a.backup || '', backup_pick: a.backup_pick || '', backup_name: a.backup_name || '' }; showPage('agents'); };
  del.onclick = async () => {
    const team = crew.ids.includes(a.id) ? crew.ids : null, x = await post('/api/agents/remove', { id: a.id }); if (x.error) return toast(x.error);
    if (agentDraft.id === a.id) agentDraft = {}; await crewLoad();
    toast(`${a.name} is deleted. The chats it worked on stay.`, async () => { const r = await post('/api/agents/restore', { id: a.id }); if (r.error) return toast(r.error); if (team) await post('/api/team', { ids: team }); crewLoad(); });
  };
  return c;
}

const FACE = '<span class="face"><i></i></span>';            // the helmet every agent wears
const JOBS = ['Writes my emails', 'Checks my homework', 'Plans a trip'];
function pageAgents(col) {
  const side = page.appendChild(el('aside', 'glass agent-look', `${FACE}<strong></strong><span class="d"></span><p></p>`)); side.setAttribute('aria-label', 'How it will look'); col.classList.add('glass');
  col.appendChild(el('h1')).textContent = agentDraft.id ? `Edit ${agentDraft.name}` : 'Build an agent';
  const form = el('form', 'pform', `<label>Name<input name="who" required maxlength="30" autocomplete="off" placeholder="Scout"></label>
    <label>What it does<input name="role" required maxlength="200" autocomplete="off" placeholder="Finds facts on the web and lists the sources"></label>
    <label>AI<select name="model" required><option value="">Looking for models…</option></select></label>
    <label hidden>Model<select name="pick"></select></label>
    <div class="inline" hidden data-backup><label>Backup when it runs out of usage<select name="backup"></select></label><label hidden>Backup model<select name="backup_pick"></select></label></div>
    <p class="hint" data-then role="status" hidden></p>
    <p class="err" role="alert" hidden></p>
    <div class="form-row"><button class="btn primary" type="submit"></button><button class="btn" type="button">Cancel</button></div>`);
  col.appendChild(form); if (!agentDraft.role) { const ideas = el('div', 'chips'); JOBS.forEach((t) => { const b = ideas.appendChild(el('button', 'chip', t)); b.type = 'button'; b.onclick = () => { form.elements.role.value = t; form.oninput({ target: form.elements.role }); form.elements.who.focus(); }; }); form.elements.role.closest('label').after(ideas); }
  const [go, no] = form.querySelectorAll('.form-row .btn'), sel = form.elements.model, pick = form.elements.pick, bak = form.elements.backup, bpick = form.elements.backup_pick, then = form.querySelector('[data-then]'), err = form.querySelector('.err'); let models = null;
  const which = () => { const a = models && models.cloud.agents.find((x) => x.id === sel.value), on = !!a && a.state === 'ready'; pick.closest('label').hidden = !on; if (on) fillModels(pick, a, agentDraft.pick, agentDraft.pick_name); else pick.dataset.ai = ''; backup(true); };
  const backup = (list) => {                              // who goes on when the plan of this agent's AI is used up, in plain words
    const c = models && models.cloud, a = c && c.agents.find((x) => x.id === sel.value), by = (id) => c.agents.find((x) => x.id === id), box = form.querySelector('[data-backup]'); box.hidden = !a; then.hidden = !a && sel.value !== 'rank';
    if (sel.value === 'rank') then.textContent = 'When one AI runs out of usage, the next company in your ranking takes over, on its middle model unless you chose another.';
    if (!a) { bpick.dataset.ai = ''; return; }
    const next = (c.after[a.id] || []).filter((id) => by(id).state === 'ready'), home = (c.backups.find((x) => x.id === c.ranking.backup) || {}).label || 'KARG';
    if (list) {
      bak.innerHTML = ''; const opt = (id, text) => { const o = el('option'); o.value = id; o.textContent = text; bak.appendChild(o); };
      opt('', next.length ? `Next in your ranking (${by(next[0]).label})` : `${home} on this Mac`); c.agents.filter((x) => x.id !== a.id && (x.state === 'ready' || x.id === agentDraft.backup)).forEach((x) => opt(x.id, x.label)); if (next.length) opt('mac', `Only ${home}, on this Mac`);
      bak.value = agentDraft.backup || ''; if (bak.selectedIndex < 0) bak.value = '';
    }
    const b = by(bak.value), wrap = bpick.closest('label'); if (wrap.hidden !== !b || (b && bpick.dataset.ai !== b.id)) { wrap.hidden = !b; if (b) fillModels(bpick, b, agentDraft.backup_pick, agentDraft.backup_name, true); else bpick.dataset.ai = ''; }
    const line = bak.value === 'mac' ? [] : [...(b ? [b.id] : []), ...next.filter((id) => !b || id !== b.id)];
    then.textContent = line.length ? `If ${a.label} runs out of usage, ${by(line[0]).label} (${by(line[0]).company}) takes over with the same role${line[0] === (b && b.id) && agentDraft.backup_pick ? '' : (c.mids || []).includes(line[0]) ? ', on its middle model' : ', on its default model'}. After that: ${thenList([...line.slice(1).map((id) => by(id).label), `${home} on this Mac`])}. The chat goes along to each one.`
      : `If ${a.label} runs out of usage, ${home} on this Mac takes over with the same role.` + (bak.value ? '' : ' To let another company take over, choose a backup or set your ranking in the model menu.');
  };
  const show = () => { const o = sel.selectedOptions[0]; side.querySelector('strong').textContent = form.elements.who.value.trim() || 'Your agent'; side.querySelector('.d').textContent = sel.value ? o.textContent : 'No model yet'; side.querySelector('p').textContent = form.elements.role.value.trim() || 'Say what it does, and it shows up here.'; };
  const fill = () => { form.elements.who.value = agentDraft.name || ''; form.elements.role.value = agentDraft.role || ''; if (models) { sel.value = agentDraft.model || ''; which(); } go.textContent = agentDraft.id ? 'Save changes' : 'Create agent'; no.hidden = !agentDraft.id; err.hidden = true; show(); };
  form.oninput = (e) => {
    agentDraft = { ...agentDraft, name: form.elements.who.value, role: form.elements.role.value, model: sel.value || agentDraft.model };
    if (e.target === sel) { agentDraft.pick = ''; if (agentDraft.backup === sel.value) agentDraft.backup = agentDraft.backup_pick = ''; which(); } else if (e.target === bak) { agentDraft.backup = bak.value; agentDraft.backup_pick = ''; bpick.dataset.ai = ''; backup(); } else if (e.target === bpick) { agentDraft.backup_pick = bpick.value; agentDraft.backup_name = bpick.selectedOptions[0].textContent; backup(); } else if (e.target === pick) { agentDraft.pick = pick.value; agentDraft.pick_name = pick.selectedOptions[0].textContent; } show();
  };
  no.onclick = () => { agentDraft = {}; showPage('crew'); };
  form.onsubmit = async (e) => {
    e.preventDefault(); if (!models) return; err.hidden = true; go.disabled = true;
    const body = { id: agentDraft.id, name: form.elements.who.value, role: form.elements.role.value, model: sel.value, pick: agentDraft.pick || '', backup: bak.closest('[data-backup]').hidden ? '' : agentDraft.backup || '', backup_pick: agentDraft.backup_pick || '' };
    const r = (await agentOk(body.model)) && (!body.backup || body.backup === 'mac' || (await agentOk(body.backup))) ? await post('/api/agents/save', body) : { stay: true }; go.disabled = false;
    if (r.stay) return; if (r.error) { err.hidden = false; err.textContent = r.error; return; }
    const isNew = !agentDraft.id; agentDraft = {}; document.activeElement.blur(); await crewLoad(); showPage('crew');
    toast(isNew ? `${r.agent.name} is ready. Pick it in a chat, above the message box, or in Agent Tasks.` : `${r.agent.name} is saved.`);
  };
  fill();
  getj('/api/models').then((d) => {
    if (!d || !form.isConnected) return; models = d; sel.innerHTML = '<option value="">Choose a model</option>';
    const group = (label, items) => { if (!items.length) return; const g = el('optgroup'); g.label = label; items.forEach(([id, text, off]) => { const o = el('option'); o.value = id; o.textContent = text; o.disabled = !!off; g.appendChild(o); }); sel.appendChild(g); };
    group('On this Mac', d.models.filter((m) => !m.locked && m.installed !== false).map((m) => [m.id, m.label]));
    group('Cloud, chats leave this Mac', [...d.cloud.agents.map((a) => [a.id, a.label + (a.state === 'ready' ? '' : a.state === 'account' ? ' (this account cannot use it)' : a.state === 'signin' ? ' (sign in first)' : a.state === 'old' ? ' (needs an update)' : ' (not on this Mac)')]), ['rank', 'Your ranking' + (d.cloud.ranked_ok ? '' : ' (set it up in the model menu)'), !d.cloud.ranked_ok]]);
    sel.value = agentDraft.model || ''; if (sel.selectedIndex < 0) sel.value = ''; which(); show();
  });
}
crewLoad();
