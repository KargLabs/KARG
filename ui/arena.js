// The Arena: Agent Tasks as a picture. Each objective holds chats and tasks, and each of those shows its agents and how they are doing.
// The backend (arena.py) works the states out from what happened in the chats; this only draws them.
let arenaData = null, arenaTimer = 0, arenaMenu = null, arenaNaming = null;
const arenaOn = () => localStorage.getItem('karg-arena') === '1';
const WORDS = { working: 'Working', loading: 'Getting ready', waiting: 'Waiting for you', next: 'Up next', done: 'Finished', failed: 'Failed', stopped: 'Stopped', idle: 'Not started' };
const MARKS = { waiting: '<path d="M8 4.2v4.6M8 11.6v.2"/>', done: '<path d="M4.6 8.3l2.3 2.3 4.5-5"/>', failed: '<path d="M5.4 5.4l5.2 5.2M10.6 5.4l-5.2 5.2"/>', stopped: '<path d="M6 6h4v4H6z"/>' };

// called by pageTasks once its header and form are there. True: the Arena is on, so the list is not drawn
function arenaPage(col, head, form) {
  const on = arenaOn(), seg = el('div', 'seg', '<button type="button">List</button><button type="button">Arena</button>'), side = el('div', 'seg-side'), add = head.querySelector('.btn');
  seg.setAttribute('role', 'group'); seg.setAttribute('aria-label', 'How to show your tasks');
  [...seg.children].forEach((b, i) => { b.setAttribute('aria-pressed', String(on === !!i)); b.onclick = () => { if (on === !!i) return; localStorage.setItem('karg-arena', i ? '1' : '0'); showPage('tasks'); page.querySelectorAll('.seg button')[i].focus(); }; });
  add.replaceWith(side); side.append(seg, add);
  if (lib.objectives && lib.objectives.length) {
    const l = el('label', '', 'Objective<select name="objective"><option value="">None</option></select>');
    lib.objectives.forEach((o) => { const x = el('option'); x.value = o.id; x.textContent = o.name; l.lastChild.appendChild(x); });
    form.querySelector('.inline').after(l);
  }
  arenaNaming = null; arenaShut(); if (!on) return false;
  col.classList.add('arena-col'); head.querySelector('.lede').textContent = 'Who is doing what, for each chat and task.';
  const box = el('div', 'arena'); col.appendChild(box); if (arenaData) arenaDraw(box);
  arenaLoad(box); clearInterval(arenaTimer);
  arenaTimer = setInterval(() => { if (!box.isConnected) { clearInterval(arenaTimer); return; } if (!document.hidden && !arenaMenu && !arenaNaming) arenaLoad(box); }, 2000);
  return true;
}
async function arenaLoad(box) {
  const d = await getj('/api/arena').catch(() => null); if (!d || !box.isConnected || arenaMenu || arenaNaming) return;
  if (box.firstChild && JSON.stringify(d) === JSON.stringify(arenaData)) return;
  arenaData = d; arenaDraw(box);
}
async function arenaDo(what, body) {
  const r = await post('/api/arena/' + what, body); if (r.error) { toast(r.error); return null; }
  await arenaFresh(); return r;
}
async function arenaFresh() { arenaNaming = null; arenaShut(); const box = page.querySelector('.arena'); if (box) await arenaLoad(box); }
// the task form: which objective the task is under
const arenaOf = (kind, id) => ((lib.objectives || []).find((o) => o.items.includes(`${kind}:${id}`)) || {}).id || '';
function arenaForm(form, id, objective) {
  const s = form.elements.objective, m = form.elements.model, start = () => { const o = (lib.objectives || []).find((y) => y.id === s.value), go = lib.tasks_go || {}, by = [...(go.agents || []), ...Object.entries(go.ais || {}).map(([k, a]) => ({ ...a, id: k }))], ids = ((o || {}).ais || []).filter((i) => by.some((a) => a.id === i)); if (ids.length) form.crew(ids, ids.map((i) => by.find((a) => a.id === i).name)); };
  if (!s) return; s.value = objective || (id ? arenaOf('task', id) : ''); s.onchange = id ? null : start; if (!id && s.value) start();
}
async function arenaSaved(form, id) { const s = form.elements.objective; if (s && s.value !== arenaOf('task', id)) await post('/api/arena/put', { kind: 'task', id, objective: s.value || null }); }
function arenaDraw(box) {
  const had = document.activeElement && box.contains(document.activeElement) && document.activeElement.dataset.k; box.innerHTML = '';
  const d = arenaData, all = [...d.objectives.flatMap((o) => o.items), ...d.loose];
  const top = el('div', 'arena-top', '<p role="status"></p><button class="btn" type="button" data-k="new">New objective</button>'); box.appendChild(top);
  const n = (s) => all.reduce((t, x) => t + x.agents.filter((a) => a.state === s).length, 0), asks = d.objectives.reduce((t, o) => t + (o.goal ? o.goal.asks.length : 0), 0), wait = n('waiting') + asks;
  top.firstChild.textContent = asks ? `${plural(asks, 'question')} waiting for you` : wait ? `${plural(wait, 'agent')} waiting for you` : d.objectives.some((o) => o.goal && o.goal.live) ? 'KARG is working on a goal' : n('working') + n('loading') ? `${plural(n('working') + n('loading'), 'agent')} working` : 'No agent is working right now';
  top.firstChild.className = wait ? 'wait' : '';
  top.lastChild.onclick = () => { if (!box.querySelector('.obj-name')) { const f = arenaName('', async (name, ais) => { if (await arenaDo('objective', { name, ais })) toast('Objective made. Add chats and tasks to it.'); }, true); top.after(f); f.firstChild.focus(); } };
  d.objectives.forEach((o) => box.appendChild(arenaObjective(o)));
  if (d.loose.length) box.appendChild(arenaObjective({ id: null, name: d.objectives.length ? 'No objective' : 'Your chats and tasks', items: d.loose }));
  if (!all.length && !d.objectives.length) box.appendChild(el('p', 'empty-page')).textContent = 'Nothing here yet. Make an objective, such as “Make a video game”, then add chats and tasks to it.';
  if (had) { const b = [...box.querySelectorAll('[data-k]')].find((x) => x.dataset.k === had); if (b) b.focus(); }
}
function arenaName(value, done, pick) {
  const f = el('form', 'obj-name', '<input maxlength="80" required aria-label="Name of the objective" placeholder="Make a video game" autocomplete="off"><button class="btn primary" type="submit">Save</button><button class="btn" type="button">Cancel</button>');
  arenaNaming = f; f.firstChild.value = value;
  f.onsubmit = (e) => { e.preventDefault(); const v = f.firstChild.value.trim(); if (v) done(v, ids); };
  let ids = []; if (pick) { const b = el('button', 'btn', 'Choose AIs'); b.type = 'button'; b.onclick = () => arenaPick(b, { kind: 'new', agents: ids.map((id) => ({ id })) }, (next, names) => { ids = next; b.textContent = names.length ? pickWords(names) : 'Choose AIs'; }); f.firstChild.after(b); }
  const end = () => { arenaNaming = null; const b = page.querySelector('.arena'); if (b) arenaDraw(b); };
  f.lastChild.onclick = end; f.onkeydown = (e) => { if (e.key === 'Escape') { e.preventDefault(); e.stopPropagation(); end(); } }; return f;
}
function arenaObjective(o) {
  const s = el('section', 'obj' + (o.id ? '' : ' loose'), '<header><h2></h2><span class="count"></span></header><div class="floor"></div>'), [h, floor] = s.children, title = h.firstChild;
  title.textContent = o.name; s.setAttribute('aria-label', o.name);
  if (o.id) {
    const done = o.items.filter((x) => x.state === 'done').length; h.querySelector('.count').textContent = o.items.length ? `${done} of ${o.items.length} finished` : '';
    const more = el('button', 'ghost icon', DOTS); more.type = 'button'; more.dataset.k = 'more:' + o.id; more.setAttribute('aria-label', `Change ${o.name}`); h.appendChild(more);
    more.onclick = () => arenaOpen(more, [
      { text: 'Rename', go: () => { arenaShut(); const f = arenaName(o.name, (name) => arenaDo('objective', { id: o.id, name })); h.replaceWith(f); f.firstChild.focus(); f.firstChild.select(); } },
      { text: 'Delete objective', go: () => { arenaShut(); if (confirm(`Delete the objective “${o.name}”? Its chats and tasks stay.${o.docs.length ? ' The documents you added here are removed; your originals stay where they are.' : ''}`)) arenaDo('remove', { id: o.id }); } }]);
  }
  if (o.id) floor.before(arenaWho(o), arenaPicture(o), goalPart(o), arenaOutput(o), arenaDocs(s, o));
  o.items.forEach((x) => floor.appendChild(arenaCard(x, o)));
  if (o.id) {
    const add = el('button', 'lane add', '<svg viewBox="0 0 20 20" aria-hidden="true"><path d="M10 4.5v11M4.5 10h11"/></svg><span>Add a chat or task</span>'); add.type = 'button'; add.dataset.k = 'add:' + o.id; floor.appendChild(add);
    add.onclick = () => arenaAdd(add, o);
  }
  return s;
}
// its output chat: one chat with the folder, documents and agents of the objective, where the results of the others come together
function arenaOutput(o) {
  const b = el('button', 'out s-' + o.output.state, '<svg viewBox="0 0 20 20" aria-hidden="true"><path d="M3.5 4.5h13v9h-7l-3.5 3v-3H3.5z"/></svg><span class="txt"><span class="t">Output chat</span><span class="d"></span></span><span class="new"></span>'), x = o.output; b.type = 'button'; b.dataset.k = 'output:' + o.id;
  b.querySelector('.d').textContent = x.state !== 'idle' ? WORDS[x.state] : x.last ? `${plural(x.results, 'result')}. Latest: ${x.last.title}${x.last.who ? `, by ${x.last.who}` : ''}` : 'Results from the chats and tasks below come together here.';
  const n = b.querySelector('.new'); n.textContent = x.new ? `${x.new} new` : ''; n.hidden = !x.new;
  b.onclick = async () => {
    if (busy && !goalBusy && x.chat !== curChat.id) { toast('Wait for KARG to finish this reply first.'); return; }
    if (phase !== 'ready') { toast('KARG is still starting. Try again in a moment.'); return; }
    b.disabled = true; const r = await post('/api/arena/output', { id: o.id }); b.disabled = false; if (r.error) { toast(r.error); return; } openChat(r.chat);
  };
  return b;
}
// a result in that chat (kern.js)
function resultCard(r) {
  closeMsg(); const c = el('article', 'result', '<header><span class="what"></span><button type="button" class="flink">Open the chat</button></header><div class="md"></div><p class="stay"></p>'), body = c.children[1], stay = c.children[2];
  c.querySelector('.what').textContent = `${r.title || 'Chat'}${r.who || r.ai ? `, by ${r.who || r.ai}` : ''}${r.when ? `  ·  ${ago(r.when)}` : ''}`; c.querySelector('button').onclick = () => openChat(r.chat);
  body.innerHTML = md(r.text || ''); body.hidden = !r.text;
  if ((r.text || '').length > 900) { body.classList.add('cut'); const m = el('button', 'flink', 'Show all'); m.type = 'button'; m.setAttribute('aria-expanded', 'false'); m.onclick = () => { const cut = body.classList.toggle('cut'); m.textContent = cut ? 'Show all' : 'Show less'; m.setAttribute('aria-expanded', String(!cut)); }; body.after(m); }
  stay.textContent = r.home ? 'This answer was made only on this Mac. While a cloud agent works on this chat, its agents are not given it.' : ''; stay.hidden = !r.home;
  add(c); (r.files || []).slice().reverse().forEach((f) => fileCard(c, f)); stick();
}
// the documents every agent of this objective can read
const kb = (n) => n < 1e6 ? `${Math.max(1, Math.round(n / 1000))} KB` : `${(n / 1e6).toFixed(1)} MB`;
function arenaDocs(s, o) {
  const d = el('div', 'docs', '<div class="doc-row"></div><p></p>'), [row, note] = d.children, SHOW = 6;
  o.docs.slice(0, SHOW).forEach((f) => {
    const c = el('span', 'doc', '<svg viewBox="0 0 20 20" aria-hidden="true"><path d="M5.5 3h6l3.5 3.5V17h-9.5zM11.3 3v3.7H15"/></svg><span></span><button type="button">✕</button>'); c.children[1].textContent = f.name; c.title = `${f.name}, ${kb(f.size)}`;
    const x = c.children[2]; x.dataset.k = `undoc:${o.id}:${f.name}`; x.setAttribute('aria-label', `Remove ${f.name}`); x.onclick = () => { if (confirm(`Remove “${f.name}” from “${o.name}”? Your original stays where it is.`)) arenaDo('undoc', { id: o.id, name: f.name }); }; row.appendChild(c);
  });
  if (o.docs.length > SHOW) row.appendChild(el('span', 'more')).textContent = `and ${o.docs.length - SHOW} more`;
  const add = el('button', 'btn small', 'Add documents'), file = el('input'); add.type = 'button'; add.dataset.k = 'docs:' + o.id; file.type = 'file'; file.multiple = true; file.hidden = true; add.onclick = () => file.click(); file.onchange = () => arenaSend(o, file.files); row.append(add, file);
  if (native && o.docs.length) { const f = el('button', 'ghost', 'Show folder'); f.type = 'button'; f.dataset.k = 'folder:' + o.id; f.onclick = async () => { const r = await post('/api/arena/folder', { id: o.id }); if (r.path) native.postMessage({ action: 'revealFile', path: r.path }); }; row.appendChild(f); }
  note.textContent = o.docs.length ? 'Every agent here can open these when it needs to. A cloud agent sends what it opens to its company. Agents get read-only copies and save their own work in the folder of the chat or task.' : 'Drop files here for every agent in this objective. A cloud agent sends what it opens to its company.';
  const has = (e) => [...(e.dataTransfer ? e.dataTransfer.types : [])].includes('Files');
  s.ondragover = s.ondragenter = (e) => { if (has(e)) { e.preventDefault(); e.stopPropagation(); s.classList.add('over'); } };
  s.ondragleave = (e) => { if (!s.contains(e.relatedTarget)) s.classList.remove('over'); };
  s.ondrop = (e) => { if (!has(e)) return; e.preventDefault(); e.stopPropagation(); s.classList.remove('over'); arenaSend(o, e.dataTransfer.files); };
  return d;
}
async function arenaSend(o, files) {
  const list = [...files]; let n = 0; if (!list.length) return;
  toast(`Adding ${plural(list.length, 'document')}`);
  for (const f of list) {
    if (f.size > 2e8) { toast(`${f.name} is over 200 MB.`); return arenaFresh(); }
    const r = await fetch(`/api/arena/doc?objective=${encodeURIComponent(o.id)}&name=${encodeURIComponent(f.name)}`, { method: 'POST', headers: { 'X-KARG-Token': TOKEN, 'Content-Type': 'application/octet-stream' }, body: f }).then((x) => x.json()).catch(() => ({ error: `${f.name} could not be added. Folders can't be added, only files.` }));
    if (r.error) { toast(r.error); return arenaFresh(); } n += 1;
  }
  toast(`${plural(n, 'document')} added to “${o.name}”`); arenaFresh();
}
const DOTS = '<svg viewBox="0 0 20 20" aria-hidden="true"><path d="M4.5 10h.01M10 10h.01M15.5 10h.01" stroke-width="2.4" stroke-linecap="round"/></svg>';
function arenaCard(x, o) {
  const c = el('article', 'lane s-' + x.state, '<header><button type="button" class="name"></button><span class="kind"></span></header><ol></ol><footer></footer>'), [h, list, foot] = c.children, name = h.firstChild, key = `${x.kind}:${x.id}`;
  name.textContent = x.title; name.title = x.chat ? 'Open the chat' : x.title; name.dataset.k = 'open:' + key; name.disabled = !x.chat; name.onclick = () => openChat(x.chat); h.children[1].textContent = x.kind === 'task' ? 'Task' : 'Chat';
  const more = el('button', 'ghost icon', DOTS); more.type = 'button'; more.dataset.k = 'more:' + key; more.setAttribute('aria-label', `Change ${x.title}`); h.appendChild(more);
  more.onclick = () => arenaOpen(more, arenaMoves(x, o));
  x.agents.forEach((a) => {
    const li = el('li', 'fighter s-' + a.state, `<span class="helm"><i></i>${MARKS[a.state] ? `<svg viewBox="0 0 16 16" aria-hidden="true">${MARKS[a.state]}</svg>` : ''}</span><div><div class="who"><b></b><span class="state"></span></div><p class="role"></p><p class="ai"></p></div>`);
    li.querySelector('b').textContent = a.name; li.querySelector('.state').textContent = WORDS[a.state];
    const [role, ai] = li.querySelectorAll('p'); role.textContent = role.title = a.role; role.hidden = !a.role; ai.textContent = ai.title = a.ai.startsWith(a.name + ', ') ? a.ai.slice(a.name.length + 2) : a.ai; ai.hidden = !a.ai || a.ai === a.name; list.appendChild(li);
  });
  if (x.gone) foot.appendChild(el('p')).textContent = 'Its agent was deleted. Choose another one.';
  if (x.why) { const w = foot.appendChild(el('p', 'why')); w.textContent = `Could not run: ${x.why}`; }
  const b = el('button', 'btn small'); b.type = 'button'; b.dataset.k = 'pick:' + key; b.textContent = x.agents.some((a) => a.id) ? 'Change agents' : 'Choose agents'; b.onclick = () => arenaPick(b, x);
  const live = ['working', 'loading', 'waiting', 'next'].includes(x.state);
  if (x.state === 'waiting') { const w = el('button', 'btn primary small'); w.type = 'button'; w.dataset.k = 'answer:' + key; w.textContent = 'Answer'; w.onclick = () => openChat(x.chat); foot.appendChild(w); }
  if (!live) foot.appendChild(b);
  if (x.kind === 'task' && !live && !x.gone) { const r = el('button', 'btn small'); r.type = 'button'; r.dataset.k = 'run:' + key; r.textContent = x.when ? 'Run again' : 'Run now'; r.disabled = !!arenaData.busy; r.title = arenaData.busy ? 'KARG is working. One task runs at a time.' : ''; r.onclick = async () => { r.disabled = true; const a = await post('/api/lib/task/run', { id: x.id }); if (a.error) toast(a.error); setTimeout(arenaFresh, 300); }; foot.appendChild(r); }
  if (!live && x.when) foot.appendChild(el('span', 'ago')).textContent = ago(x.when);
  return c;
}

// ---------- the small menus ----------
function arenaShut() { if (!arenaMenu) return; const m = arenaMenu; arenaMenu = null; document.removeEventListener('pointerdown', m.out, true); m.box.remove(); m.by.setAttribute('aria-expanded', 'false'); }
function arenaOpen(by, items, note) {
  const again = arenaMenu && arenaMenu.by === by; arenaShut(); if (again) return;
  const box = el('div', 'menu wide arena-menu'); box.setAttribute('role', 'menu');
  items.forEach((i) => {
    if (i.group) { box.appendChild(el('div', 'grp')).textContent = i.group; return; }
    const b = el('button', 'two', '<span class="tick"></span><span class="txt"><span class="t"></span><span class="d"></span></span>'); b.type = 'button';
    b.setAttribute('role', i.on === undefined ? 'menuitem' : 'menuitemcheckbox'); if (i.on !== undefined) b.setAttribute('aria-checked', String(!!i.on)); else b.querySelector('.tick').remove();
    if (i.on) b.querySelector('.tick').textContent = i.mark || '✓'; b.querySelector('.t').textContent = i.text; const d = b.querySelector('.d'); d.textContent = i.sub || ''; d.hidden = !i.sub; b.onclick = () => i.go(b); box.appendChild(b);
  });
  if (note) box.appendChild(el('div', 'empty-note')).textContent = note;
  document.body.appendChild(box); const r = by.getBoundingClientRect(), w = box.offsetWidth, h = box.offsetHeight;
  box.style.left = Math.max(8, Math.min(r.left, innerWidth - w - 8)) + 'px'; box.style.top = (r.bottom + 6 + h < innerHeight ? r.bottom + 6 : Math.max(8, r.top - h - 6)) + 'px';
  const out = (e) => { if (!box.contains(e.target) && !by.contains(e.target)) arenaShut(); };
  arenaMenu = { box, by, out }; by.setAttribute('aria-haspopup', 'menu'); by.setAttribute('aria-expanded', 'true'); document.addEventListener('pointerdown', out, true);
  box.onkeydown = (e) => {
    const bs = [...box.querySelectorAll('button')], at = bs.indexOf(document.activeElement);
    if (e.key === 'Escape') { e.preventDefault(); e.stopPropagation(); arenaShut(); by.focus(); }
    else if (e.key === 'ArrowDown' || e.key === 'ArrowUp') { e.preventDefault(); (bs[(at + (e.key === 'ArrowDown' ? 1 : -1) + bs.length) % bs.length] || by).focus(); }
    else if (e.key === 'Tab') arenaShut();
  };
  const f = box.querySelector('button'); if (f) f.focus();
}
function arenaMoves(x, o) {
  const to = arenaData.objectives.filter((y) => y.id !== o.id), put = (objective) => () => arenaDo('put', { kind: x.kind, id: x.id, objective });
  return [...(x.chat ? [{ text: 'Open the chat', go: () => { arenaShut(); openChat(x.chat); } }] : []), ...(x.kind === 'task' ? [{ text: 'Edit task', go: () => { arenaShut(); arenaEdit(x.id); } }] : []),
    ...(to.length ? [{ group: 'Move to' }, ...to.map((y) => ({ text: y.name, go: put(y.id) }))] : []), ...(o.id ? [{ text: 'Take out of this objective', go: put(null) }] : [])];
}
let arenaEdit = () => {}, arenaNewTask = () => {};      // set by pageTasks: they open its form
function arenaAdd(by, o) {
  const free = arenaData.loose.map((x) => `${x.kind}:${x.id}`), put = (kind, id) => () => arenaDo('put', { kind, id, objective: o.id });
  const tasks = lib.tasks.filter((t) => !arenaOf('task', t.id) || free.includes('task:' + t.id)), chats = lib.chats.filter((c) => !c.task && !arenaOf('chat', c.id) && !(lib.objectives || []).some((y) => y.output === c.id)).slice(0, 12);
  arenaOpen(by, [{ text: 'New chat', go: () => { arenaShut(); newChat(o.output.folder || lib.folder, o); } }, { text: 'New task', go: () => { arenaShut(); arenaNewTask(o.id); } },
    ...(tasks.length ? [{ group: 'Your tasks' }, ...tasks.map((t) => ({ text: t.name, go: put('task', t.id) }))] : []), ...(chats.length ? [{ group: 'Your chats' }, ...chats.map((c) => ({ text: c.title, go: put('chat', c.id) }))] : [])]);
}
// ---------- who works on it ----------
// One menu for an objective, a chat or a task: the person's agents, and every AI by itself. Up to six, in turn; two never work at the same moment.
let aiKnown = null;
async function aiList() {
  const d = await getj('/api/models'); if (!d) return aiKnown || [];
  const c = d.cloud, ok = (id) => async () => { const a = c.agents.find((x) => x.id === id); if (a && a.state === 'missing') { cloudSetup([id]); return false; } return agentOk(id, d); };
  const mine = agentsMade.map((a) => ({ id: a.id, name: a.name, sub: `${a.role}  ·  ${a.model_label}${a.cloud.length ? `, sent to ${andList(a.cloud)}` : ''}`, to: a.cloud, fix: !a.problem ? null : ['consent', 'adult'].includes(a.problem) ? ok(a.model) : a.problem }));
  const ais = [{ id: 'ai:rank', name: 'Your ranking', sub: rankWords(c), to: (lib.tasks_go || {}).rank || [], fix: c.ranked_ok ? null : () => { askRanking(c); return false; } },
    ...c.agents.map((a) => ({ id: 'ai:' + a.id, name: a.label, sub: a.state === 'ready' ? `${agentSub(a)}, sent to ${a.company}` : setupSub(a), to: [a.company], fix: a.state === 'ready' && a.ok ? null : ok(a.id) })),
    ...d.models.filter((m) => m.installed !== false).map((m) => ({ id: 'ai:' + m.id, name: m.label, sub: m.locked ? 'Not part of your plan' : m.server === 'Built in' || m.server === 'KARG' ? 'On this Mac' : m.server, to: [], fix: m.locked ? `${m.label} is not part of your plan.` : m.strict && !d.strict_ok ? ok(m.id) : null }))];
  aiKnown = [...(mine.length ? [{ group: 'Your agents' }, ...mine] : []), { group: 'AIs' }, ...ais]; return aiKnown;
}
const pickWords = (n) => n.length < 4 ? n.join(', then ') : `${n[0]}, then ${n.length - 1} more`;
// x: {kind, id, agents: [{id}]}; keep(ids, names): for a form, which saves them later
async function arenaPick(by, x, keep) {
  if (arenaMenu && arenaMenu.by === by) { arenaShut(); return; }
  by.disabled = true; const all = await aiList(); by.disabled = false;
  if (!by.isConnected) by = [...page.querySelectorAll('[data-k]')].find((b) => b.dataset.k === `pick:${x.kind}:${x.id}`); if (!by) return;      // the page was drawn again meanwhile
  let ids = x.agents.map((a) => a.id).filter(Boolean); const find = (id) => all.find((a) => a.id === id), at = arenaMenu ? 0 : x.top || 0;
  const again = (b, next) => { arenaPick(b, { ...x, agents: next.map((id) => ({ id })), top: x.top }, keep); };
  const save = async (next, more) => {
    const off = next.map(find).find((a) => a && a.fix); x.top = arenaMenu ? arenaMenu.box.scrollTop : 0;
    if (off) { if (typeof off.fix === 'string') return toast(off.fix); arenaShut(); if (!(await off.fix())) return; await crewLoad(); }
    if (keep) { keep(next, next.map((id) => (find(id) || {}).name).filter(Boolean)); arenaShut(); return again(by, next); }
    if (!(await arenaDo(x.kind === 'objective' ? 'ais' : 'agents', { kind: x.kind, id: x.id, ids: next, ...more }))) return;
    crewLoad(); if (more) { toast('Everything in this objective uses them now.'); return; }
    const b = [...page.querySelectorAll('[data-k]')].find((y) => y.dataset.k === `pick:${x.kind}:${x.id}`); if (b) again(b, next);
  };
  const others = x.kind === 'objective' && ids.length && (x.items || []).filter((i) => i.agents.map((a) => a.id).join() !== ids.join()).length;
  arenaOpen(by, [...all.map((a) => { if (a.group) return a; const n = ids.indexOf(a.id); return { text: a.name, sub: a.sub, on: n >= 0, mark: ids.length > 1 ? String(n + 1) : '✓',
    go: () => n < 0 && ids.length >= agentsMost ? toast(`Up to ${agentsMost} can work together.`) : n >= 0 && x.kind === 'task' && ids.length === 1 && !keep ? toast('A task needs at least one. Pick another one first.') : save(n >= 0 ? ids.filter((i) => i !== a.id) : [...ids, a.id]) }; }),
    ...(others ? [{ group: 'Already in this objective' }, { text: `Use them for what is already here too (${others})`, go: () => save(ids, { all: true }) }] : [])],
    x.kind === 'objective' || x.kind === 'new' ? 'The first one leads: it splits the work, and puts it together at the end. They take turns, so two never change the same file at once.' : 'They take turns, in the order you pick them, so two never change the same file at once.');
  if (arenaMenu) arenaMenu.box.scrollTop = at;
}
// the row on an objective
function arenaWho(o) {
  const d = el('div', 'who-row', '<span class="lab">Who works on this</span><button type="button" class="btn small"></button><span class="hint"></span>'), b = d.children[1], n = o.ais.map((a) => a.name);
  b.textContent = n.length ? pickWords(n) : 'Choose AIs'; b.title = o.ais.map((a) => `${a.name}: ${a.ai}`).join('\n'); b.dataset.k = `pick:objective:${o.id}`; b.setAttribute('aria-label', n.length ? `Who works on ${o.name}: ${n.join(', then ')}. Change` : `Choose who works on ${o.name}`);
  d.children[2].textContent = n.length ? 'New chats and tasks here start with this.' : 'Any AI or agent. Without a choice, each chat and task uses its own.'; b.onclick = () => arenaPick(b, { kind: 'objective', id: o.id, agents: o.ais, items: o.items }); return d;
}
