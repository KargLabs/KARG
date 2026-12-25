// KARG's sidebar: New chat, Trace, Chats, Folders, Agent Tasks, Skills, and the chats of each folder.
// One model stays in memory; the backend saves each chat you leave to the SSD and loads it back when you return.
let lib = { chats: [], projects: [], tasks: [], folders: [], folder: '' }, curChat = { id: null, title: '', project: null }, pageNow = null, pageArg = null;
const page = $('page');

function ago(t) {
  if (!t) return '';
  const s = (Date.now() / 1000) - t;
  if (s < 60) return 'just now';
  if (s < 3600) return `${Math.floor(s / 60)} min ago`;
  if (s < 86400) return `${Math.floor(s / 3600)} h ago`;
  if (s < 86400 * 7) return `${Math.floor(s / 86400)} d ago`;
  return new Date(t * 1000).toLocaleDateString(undefined, { month: 'short', day: 'numeric' });
}
const folderAt = (path) => lib.folders.find((f) => f.path === path) || { path, name: path.split('/').pop() || path, chats: 0 };
const chatsIn = (path) => lib.chats.filter((c) => c.folder === path);
const FOLDER = '<svg viewBox="0 0 20 20" aria-hidden="true"><path d="M2.5 5.5A1.5 1.5 0 0 1 4 4h3.6l1.6 1.8H16a1.5 1.5 0 0 1 1.5 1.5v7.2A1.5 1.5 0 0 1 16 16H4a1.5 1.5 0 0 1-1.5-1.5z"/></svg>';
function openChat(id) { if (busy && !goalBusy && id !== curChat.id) { toast('Wait for KARG to finish this reply first.'); return; } if (goalBusy && id !== curChat.id) toast('KARG makes room for you, and goes back to its goal when you are done.'); showPage(null); if (id !== curChat.id) api('/api/chat/open', { id }); input.focus(); }
let newUnder = false;
async function newChat(folder, objective) {      // objective: the one this chat goes under with its first message
  if (busy && !goalBusy) { toast('Wait for KARG to finish this reply first.'); return; }
  const own = (o) => (o && (lib.objectives || []).find((y) => y.id === o.id) || {}).ais || [], force = own(objective).length || newUnder; newUnder = !!own(objective).length;      // an objective with its own choice of AIs: this chat starts with them
  if (curChat.id || folder !== lib.folder || force) {
    if (phase !== 'ready') { toast('KARG is still starting. Try again in a moment.'); return; }
    const r = await postj('/api/new', { folder, objective: objective ? objective.id : null }); if (!r.ok) { toast(r.error && r.error.includes(' ') ? r.error : 'KARG could not start a chat there.'); libRefresh(); return; }
  }
  api('/api/arena/next', { objective: objective ? objective.id : null }); if (objective) toast(`This chat will be under “${objective.name}”.`);
  showPage(null); input.focus();
}
function chooseFolder() {                              // the Mac's folder window; it answers through kernSetWorkspace
  if (native) native.postMessage({ action: 'pickFolder' }); else { const p = prompt('Folder for KARG to work in', lib.folder); if (p) newChat(p); }
}

async function libRefresh() {
  const d = await getj('/api/library'); if (!d) return;
  lib = d; if (d.chat) curChat = d.chat; if (folderNow) nameFolder();
  drawRecents(); if (pageNow === 'trace') { traceKick(); return; }
  if (pageNow) showPage(pageNow, pageArg, true);
}
function libHello(chat) { if (chat) curChat = chat; if (typeof crewLoad === 'function') crewLoad(); libRefresh(); }
function libChat(ev) {
  if (typeof warmed !== 'undefined') warmed = false;
  curChat = { id: ev.id, title: ev.title, project: ev.project }; if (typeof crewSet === 'function') crewSet(ev.team);
  if (ev.history) {                                  // switched chats: draw the saved conversation
    clearLog(); ev.history.forEach((h) => handle(h)); setBusy(false);
    if (ev.history.length) log.querySelector('#empty') && log.querySelector('#empty').remove();
  }
  if (ev.history) traceLand();
  document.title = ev.title ? `${ev.title} · KARG` : 'KARG';
  libRefresh();
}

function toast(msg, undo) {
  document.querySelectorAll('.toast').forEach((t) => t.remove());
  const t = el('div', 'toast', '<span></span>'); t.querySelector('span').textContent = msg;
  if (undo) { const b = el('button'); b.type = 'button'; b.textContent = 'Undo'; b.onclick = () => { t.remove(); undo(); }; t.appendChild(b); }
  document.body.appendChild(t); setTimeout(() => t.remove(), 9000);
}
async function delChat(c) {
  if (c.id === curChat.id && busy) { toast('Wait for KARG to finish this reply first.'); return; }
  if (!(await api('/api/lib/chat/delete', { id: c.id }))) return;
  toast('Chat deleted', () => api('/api/lib/chat/restore', { id: c.id }).then(() => libRefresh()));
}
function renameChat(c, span) {
  const i = el('input', 'rename'); i.value = c.title; i.maxLength = 120; span.replaceWith(i); i.focus(); i.select();
  let done = false;
  const end = (save) => { if (done) return; done = true; const t = i.value.trim(); if (save && t && t !== c.title) api('/api/lib/chat/rename', { id: c.id, title: t }); else libRefresh(); };
  i.onkeydown = (e) => { e.stopPropagation(); if (e.key === 'Enter') end(true); else if (e.key === 'Escape') end(false); };
  i.onblur = () => end(true); i.onclick = (e) => e.stopPropagation();
}

function drawRecents() {
  const box = $('recents'); box.innerHTML = '';
  if (!lib.chats.length) { box.appendChild(el('div', 'none')).textContent = 'Your chats show up here.'; return; }
  lib.folders.filter((f) => f.chats).slice(0, 12).forEach((f) => {
    const g = el('div', 'fgroup', '<button type="button" class="fname"><span></span></button><button type="button" class="plus">+</button>'), [name, plus] = g.children, list = chatsIn(f.path);
    name.firstChild.textContent = f.name; name.title = f.path; name.onclick = () => showPage('folder', f.path); if (pageNow === 'folder' && pageArg === f.path) name.setAttribute('aria-current', 'true');
    plus.title = 'New chat in ' + f.name; plus.setAttribute('aria-label', plus.title); plus.onclick = () => newChat(f.path); box.appendChild(g);
    list.slice(0, 5).forEach((c) => box.appendChild(recentRow(c)));
    if (list.length > 5) { const m = el('button', 'rest'); m.type = 'button'; m.textContent = `${list.length - 5} more`; m.onclick = () => showPage('folder', f.path); box.appendChild(m); }
  });
}
function recentRow(c) {
    const row = el('div', 'crow', '<button type="button" class="main"><span></span></button><button type="button" class="mini ren" aria-label="Rename chat" title="Rename">✎</button><button type="button" class="mini del" aria-label="Delete chat" title="Delete">✕</button>');
    const b = row.querySelector('.main'), span = b.querySelector('span');
    span.textContent = c.title; b.title = c.title;
    if (c.id === curChat.id && !pageNow) b.setAttribute('aria-current', 'true');
    b.onclick = () => openChat(c.id);
    row.querySelector('.ren').onclick = (e) => { e.stopPropagation(); renameChat(c, span); };
    row.querySelector('.del').onclick = (e) => { e.stopPropagation(); delChat(c); };
    row.oncontextmenu = (e) => {                       // right-click: the same two actions, in a small menu
      e.preventDefault(); document.querySelectorAll('.cmenu').forEach((m) => m.remove());
      const m = el('div', 'cmenu', '<button type="button">Rename</button><button type="button">Delete</button>');
      m.style.left = Math.min(e.clientX, innerWidth - 150) + 'px'; m.style.top = Math.min(e.clientY, innerHeight - 90) + 'px';
      const [a, d] = m.querySelectorAll('button');
      a.onclick = () => { m.remove(); renameChat(c, span); }; d.onclick = () => { m.remove(); delChat(c); };
      document.body.appendChild(m);
      setTimeout(() => document.addEventListener('click', () => m.remove(), { once: true }), 0);
    };
    return row;
}

// ---------- pages ----------
function showPage(name, arg, redraw) {
  if (name === 'trace' && map && !arg) return;         // the full map is already open: do not load it again
  pageNow = name; pageArg = arg === undefined ? null : arg;
  document.querySelectorAll('.side-nav button').forEach((b) => b.toggleAttribute('aria-current', b.dataset.page === name || (name === 'folder' && b.dataset.page === 'folders')));
  document.querySelectorAll('.side-nav button[aria-current]').forEach((b) => b.setAttribute('aria-current', 'page'));
  if (name !== 'trace') { traceClose(); page.classList.remove('full'); }
  if (!name) { page.hidden = true; page.innerHTML = ''; drawRecents(); return; }
  const keep = redraw && (page.querySelector('input:focus, textarea:focus, select:focus') || (typeof arenaMenu !== 'undefined' && (arenaMenu || arenaNaming && arenaNaming.isConnected)));
  if (keep) return;                                  // do not wipe a form the person is typing in
  page.hidden = false; page.innerHTML = '';
  if (name === 'trace') { page.classList.add('full'); traceOpen(page, pageArg); drawRecents(); return; }
  const col = el('div', 'col'); page.appendChild(col);
  ({ chats: pageChats, start: pageStart, folders: pageFolders, folder: pageFolder, tasks: pageTasks, agents: pageAgents, skills: pageSkills })[name](col, pageArg);
  drawRecents();
  if (name === 'tasks' && !redraw) awakeIntro();
}
document.querySelectorAll('.side-nav button').forEach((b) => { b.onclick = () => { showPage(b.dataset.page); }; });

function chatRow(c, showFolder) {
  const r = el('div', 'row', `<div class="grow"><div class="t"></div><div class="d"></div></div>
    <div class="acts"><button class="ghost" type="button">Rename</button><button class="ghost" type="button">Delete</button></div>`);
  r.querySelector('.t').textContent = c.title;
  r.querySelector('.d').textContent = [showFolder ? folderAt(c.folder).name : '', c.task ? 'Agent task' : '', ago(c.updated)].filter(Boolean).join('  ·  ');
  r.querySelector('.grow').onclick = () => openChat(c.id);
  const [rn, del] = r.querySelectorAll('.acts button');
  rn.onclick = (e) => { e.stopPropagation(); renameChat(c, r.querySelector('.t')); };
  del.onclick = (e) => { e.stopPropagation(); delChat(c); };
  return r;
}

function pageChats(col) {
  col.appendChild(el('h1')).textContent = 'Chats';
  col.appendChild(el('p', 'lede')).textContent = 'Every chat is saved on this Mac. Only the one you have open uses memory.';
  const q = el('input', 'search'); q.type = 'search'; q.placeholder = 'Search your chats'; q.setAttribute('aria-label', 'Search your chats');
  col.appendChild(q);
  const rows = el('div', 'rows'); col.appendChild(rows);
  const draw = () => {
    rows.innerHTML = '';
    const list = lib.chats.filter((c) => !q.value || c.title.toLowerCase().includes(q.value.toLowerCase()));
    if (!list.length) { rows.appendChild(el('p', 'empty-page')).textContent = q.value ? 'No chats match that.' : 'No chats yet. Start one with New chat.'; return; }
    list.forEach((c) => rows.appendChild(chatRow(c, true)));
  };
  q.oninput = draw; draw(); q.focus();
}

// where a chat starts: pick the folder KARG works in
function pageStart(col) {
  col.appendChild(el('h1')).textContent = 'Pick a folder';
  col.appendChild(el('p', 'lede')).textContent = 'KARG works inside it. The files it makes land there, and the chat shows up under that folder in Trace.';
  const box = el('div', 'pick-list'); col.appendChild(box); const fs = lib.folders.filter((f) => f.exists), here = fs.findIndex((f) => f.path === lib.folder);
  if (here > 0) fs.unshift(fs.splice(here, 1)[0]);     // the open one first, so Return carries on there
  fs.slice(0, 12).forEach((f) => {
    const b = el('button', 'pick-row', `${FOLDER}<span class="grow"><span class="t"></span><span class="d"></span></span><span class="n"></span>`); b.type = 'button';
    b.querySelector('.t').textContent = f.name; b.querySelector('.d').textContent = tilde(f.path); b.querySelector('.n').textContent = plural(f.chats, 'chat'); b.onclick = () => newChat(f.path); box.appendChild(b);
  });
  const m = el('div', 'pick-more', '<button class="btn" type="button">Choose another folder</button>'); m.firstChild.onclick = chooseFolder; col.appendChild(m);
  (box.querySelector('button') || m.firstChild).focus();
}

function pageFolders(col) {
  const head = el('div', 'page-head', '<div><h1>Folders</h1><p class="lede">Every chat belongs to a folder on this Mac.</p></div><button class="btn primary" type="button">New folder</button>');
  col.appendChild(head);
  const form = el('form', 'pform', `<div class="inline"><label>Name<input name="name" required maxlength="80" placeholder="Investor demo"></label>
    <label>Place<input name="folder" placeholder="~/KARG/Investor demo" spellcheck="false"></label></div>
    <p class="err" hidden></p><div class="form-row"><button class="btn primary" type="submit">Create folder</button><button class="btn" type="button">Cancel</button></div>`);
  form.hidden = true; col.appendChild(form); const name = form.querySelector('[name="name"]');      // form.name is the form's own name
  head.querySelector('button').onclick = () => { form.hidden = false; name.focus(); };
  form.querySelector('.form-row .btn:not(.primary)').onclick = () => { form.hidden = true; };
  name.oninput = () => { form.folder.placeholder = '~/KARG/' + (name.value.trim() || 'Folder'); };
  form.onsubmit = async (e) => {
    e.preventDefault();
    const r = await postj('/api/lib/project/add', { name: name.value, folder: form.folder.value.trim() || '~/KARG/' + name.value.trim() });
    if (!r.ok) { const er = form.querySelector('.err'); er.hidden = false; er.textContent = r.error || 'Could not create it.'; return; }
    await libRefresh(); showPage('folder', r.project.folder);
  };
  if (!lib.folders.length) { col.appendChild(el('p', 'empty-page')).textContent = 'No folders yet.'; return; }
  const cards = el('div', 'cards'); col.appendChild(cards);
  lib.folders.forEach((f) => {
    const c = el('button', 'pcard', '<span class="t"></span><span class="d"></span><span class="d"></span>'); c.type = 'button';
    const [t, d1, d2] = c.children; t.textContent = f.name; d1.textContent = tilde(f.path);
    d2.textContent = f.exists ? plural(f.chats, 'chat') : 'Not on this Mac any more';
    c.onclick = () => showPage('folder', f.path); cards.appendChild(c);
  });
}

function pageFolder(col, path) {
  const f = folderAt(path), p = lib.projects.find((x) => x.id === f.project);
  const back = el('button', 'ghost back', '← Folders'); back.type = 'button'; back.onclick = () => showPage('folders'); col.appendChild(back);
  const head = el('div', 'page-head', '<div><h1></h1><p class="lede"></p></div><div class="pick-more"><button class="btn" type="button">Show in Trace</button><button class="btn primary" type="button">New chat</button></div>');
  head.querySelector('h1').textContent = f.name; head.querySelector('.lede').textContent = tilde(f.path);
  const [tr, nw] = head.querySelectorAll('button'); tr.onclick = () => showPage('trace', 'd:' + f.path); nw.onclick = () => newChat(f.path);
  col.appendChild(head);
  const rows = el('div', 'rows'); col.appendChild(rows); const list = chatsIn(path);
  if (!list.length) rows.appendChild(el('p', 'empty-page')).textContent = 'No chats in this folder yet.';
  list.forEach((c) => rows.appendChild(chatRow(c, false)));
  if (!p) return;
  const rm = el('button', 'ghost', 'Forget this folder’s name'); rm.type = 'button'; rm.style.marginTop = '18px'; rm.title = 'The folder, its files and its chats stay';
  rm.onclick = () => { if (confirm(`Stop calling this folder “${p.name}”? The folder, its files and its chats stay. Agent tasks set to it will run in whichever folder is open.`)) api('/api/lib/project/remove', { id: p.id }).then(() => showPage('folders')); };
  col.appendChild(rm);
}

const DAYS = ['Monday', 'Tuesday', 'Wednesday', 'Thursday', 'Friday', 'Saturday', 'Sunday'];
function pageTasks(col) {
  const head = el('div', 'page-head', '<div><h1>Agent Tasks</h1><p class="lede">Instructions KARG runs on a schedule, each in a new chat. They run while KARG is open and the Mac is awake, one at a time, after any reply in progress.</p></div><button class="btn primary" type="button">New task</button>');
  col.appendChild(head);
  const form = el('form', 'pform', `<label>Name<input name="name" maxlength="80" placeholder="Morning news brief"></label>
    <label>Instructions<textarea name="prompt" required placeholder="Search the web for today's top AI news and write a 5-point summary to news.md"></textarea></label>
    <div class="inline">
      <label>Repeat<select name="every"><option value="day">Every day</option><option value="weekday">Weekdays</option><option value="week">Every week</option><option value="hour">Every hour</option><option value="hand">Only when I run it</option></select></label>
      <label class="wd" hidden>Day<select name="weekday">${DAYS.map((d, i) => `<option value="${i}">${d}</option>`).join('')}</select></label>
      <label class="tm">Time<input name="at" type="time" value="09:00" required></label>
      <label>Folder<select name="project"><option value="">Whichever is open</option>${lib.folders.map((f) => `<option value="${esc(f.project || f.path)}">${esc(f.name)}</option>`).join('')}</select></label>
    </div>
    <div class="inline">
      <label>Who does it<select name="model"><option value="crew" hidden></option><option value="rank">Your ranking</option><option value="mac">KARG on this Mac</option><option value="">The model in the menu</option>${((lib.tasks_go || {}).agents || []).length ? `<optgroup label="Your agents">${lib.tasks_go.agents.map((a) => `<option value="team:${esc(a.id)}">${esc(a.name)}</option>`).join('')}</optgroup>` : ''}</select></label>
      <label>Commands<select name="allow"><option value="">Ask me and wait</option><option value="1">Run without asking</option></select></label>
    </div>
    <p class="hint" data-go style="margin:0;font-size:12.5px;color:var(--ink-3)"></p>
    <p class="hint" data-may style="margin:0;font-size:12.5px;color:var(--ink-3)"></p>
    <p class="err" hidden></p><div class="form-row"><button class="btn primary" type="submit">Save task</button><button class="btn" type="button">Cancel</button></div>`);
  form.hidden = true; col.appendChild(form);
  const syncWd = () => { form.querySelector('.wd').hidden = form.every.value !== 'week'; form.querySelector('.tm').hidden = form.every.value === 'hand'; };
  const go = lib.tasks_go || { rank: [], menu_to: [] }, rankOpt = form.model.querySelector('[value=rank]'), macOpt = form.model.querySelector('[value=mac]');
  rankOpt.disabled = !go.ranked_ok; if (!go.ranked_ok) rankOpt.textContent = 'Your ranking (set it in the model menu first)'; macOpt.disabled = !go.backup_ok;
  // several agents, or an AI by itself: picked in the same menu as in the Arena
  let ids = []; const crewOpt = form.model.querySelector('[value=crew]'), crewWho = form.model.closest('label');
  form.crew = (next, names) => { ids = next; crewOpt.hidden = !next.length; crewOpt.textContent = pickWords(names); form.model.value = next.length ? 'crew' : go.ranked_ok ? 'rank' : ''; syncGo(); };
  const nameOf = (id) => ((go.agents || []).find((a) => a.id === id) || (go.ais || {})[id] || (aiKnown || []).find((a) => a.id === id) || {}), crewPickTask = () => arenaPick(crewWho.querySelector('button'), { kind: 'task', agents: ids.map((id) => ({ id })) }, (next, names) => form.crew(next, names));
  { const b = el('button', 'btn small', 'Choose AIs and agents'); b.type = 'button'; b.onclick = (e) => { e.preventDefault(); if (form.model.value.startsWith('team:')) ids = [form.model.value.slice(5)]; crewPickTask(); }; crewWho.appendChild(b); }
  const doer = (m) => (go.agents || []).find((a) => 'team:' + a.id === m), isTeam = (m) => String(m || '').startsWith('team:');
  const syncGo = () => {
    const m = form.model.value, all = go.rank.length === 1 ? go.rank[0] : `${go.rank.slice(0, -1).join(', ')} and ${go.rank[go.rank.length - 1]}`;
    const to = [...new Set(ids.flatMap((id) => nameOf(id).to || []))];
    form.querySelector('[data-go]').textContent = m === 'crew' ? `${ids.length > 1 ? 'They take turns, in this order, and each one goes on from what the ones before it did. ' : ''}${to.length ? `The task and the files it reads can go to ${andList(to)}.` : 'It is not sent to a cloud AI.'}` : m === 'rank' ? `Uses cloud AIs: this task, and the files it reads in its folder, can go to ${all}. When one reaches its limit the next goes on, and ${go.backup} on this Mac finishes it.`
      : isTeam(m) ? (doer(m) ? `${doer(m).name} does the task, with ${doer(m).model_label}. ` + (doer(m).to.length ? `The task and the files it reads can go to ${doer(m).to.join(', ')}. ` + (doer(m).to.length > 1 ? 'When it runs out of usage, the next AI goes on in the same role.' : `When it runs out of usage, ${go.backup} on this Mac goes on in the same role.`) : 'It is not sent to a cloud AI.') : 'This agent is gone. Choose another one.')
      : m === 'mac' ? `Stays with ${go.backup}. It is not sent to a cloud AI.` : `Uses whatever is chosen in the menu when it runs, now ${go.menu}.` + (go.menu_to.length ? ` That is a cloud AI: the task and the files it reads can go to ${go.menu_to.join(', ')}.` : '');
    form.querySelector('[data-may]').textContent = form.allow.value ? 'Commands can change anything on this Mac, not only this folder. KARG still asks before ones that look risky, but it can miss some. A question you leave open for 10 minutes counts as no, and the task goes on without that step.'
      : 'A task can use tools marked "Always allow" on its own. Anything else waits for your OK in its chat, so the task stops there until you answer.';
  };
  form.model.onchange = form.allow.onchange = syncGo;
  form.every.onchange = syncWd;
  const fresh = (objective) => { form.hidden = false; form.dataset.id = ''; form.reset(); form.model.value = go.ranked_ok ? 'rank' : ''; if (typeof objective === 'string') form.every.value = 'hand'; arenaForm(form, null, typeof objective === 'string' ? objective : ''); syncWd(); syncGo(); form.prompt.focus(); };
  const edit = (t) => { form.hidden = false; form.dataset.id = t.id; form.name.value = t.name; form.prompt.value = t.prompt; form.every.value = t.every;
      form.at.value = t.at || '09:00'; form.weekday.value = String(t.weekday || 0); form.project.value = t.project || ''; form.model.value = t.model || ''; { const team = isTeam(t.model) ? t.team && t.team.length ? t.team : [t.model.slice(5)] : []; if (team.length > 1 || team[0] && team[0].startsWith('ai:')) form.crew(team, team.map((i) => nameOf(i).name || 'Deleted agent')); } form.allow.value = t.allow ? '1' : ''; arenaForm(form, t.id); syncWd(); syncGo(); form.prompt.focus(); };
  head.querySelector('button').onclick = fresh; arenaNewTask = fresh; arenaEdit = (id) => { const t = lib.tasks.find((x) => x.id === id); if (t) edit(t); };
  form.querySelector('.form-row .btn:not(.primary)').onclick = () => { form.hidden = true; };
  form.onsubmit = async (e) => {
    e.preventDefault();
    let project = form.project.value || null;
    if (project && project[0] === '/') { const a = await postj('/api/lib/project/add', { name: folderAt(project).name, folder: project }); project = a.ok ? a.project.id : null; }
    const body = { id: form.dataset.id || undefined, name: form.name.value, prompt: form.prompt.value, every: form.every.value, at: form.at.value,
      weekday: Number(form.weekday.value), project, ...(form.model.value === 'crew' ? { model: 'team:' + ids[0], team: ids } : { model: form.model.value, team: isTeam(form.model.value) ? [form.model.value.slice(5)] : [] }), allow: form.allow.value === '1' };
    const r = await postj('/api/lib/task/save', body);
    if (!r.ok) { const er = form.querySelector('.err'); er.hidden = false; er.textContent = r.error || 'Could not save it.'; return; }
    await arenaSaved(form, r.task.id); form.hidden = true; document.activeElement.blur(); libRefresh();
  };
  if (arenaPage(col, head, form)) return;
  if (native) {
    const a = el('div', 'awake-card', `<div class="grow"><div class="t">Keep this Mac awake</div><div class="d" data-awake-text></div>
      <p>KARG runs on this Mac, so tasks stop if it goes to sleep. While tasks run:</p>
      <ul><li>Keep the Mac plugged in.</li><li>Leave a MacBook's lid open. Closing it puts the Mac to sleep.</li><li>Keep KARG open. Closing its window quits it.</li></ul>
      <p>The screen can still turn off and lock. On battery this pauses at 20% until you plug in. After a restart, open KARG again.</p></div>`);
    awakeSw(a); col.appendChild(a); drawAwake();
  }
  const rows = el('div', 'rows'); col.appendChild(rows);
  if (!lib.tasks.length) { rows.appendChild(el('p', 'empty-page')).textContent = 'No agent tasks yet.'; return; }
  lib.tasks.forEach((t) => {
    const r = el('div', 'row', `<div class="grow"><div class="t"></div><div class="d when"></div></div>
      <div class="acts show"><button class="ghost" type="button">Run now</button><button class="ghost" type="button">Edit</button><button class="ghost" type="button">Delete</button></div>`);
    r.querySelector('.t').textContent = t.name;
    const next = t.on && t.next_run ? `next ${new Date(t.next_run * 1000).toLocaleString(undefined, { weekday: 'short', hour: 'numeric', minute: '2-digit' })}` : t.every === 'hand' ? '' : 'paused';
    r.querySelector('.d').textContent = [t.when, next, t.last_run ? `last ran ${ago(t.last_run)}` : '', t.model === 'rank' ? `your ranking, can go to ${go.rank.join(', ')}` : isTeam(t.model) ? ((team) => team.length ? `done by ${team.map((x) => x.model_label === x.name ? x.name : `${x.name} (${x.model_label.startsWith(x.name + ', ') ? x.model_label.slice(x.name.length + 2) : x.model_label})`).join(', then ')}${team.some((x) => x.to.length) ? `, can go to ${[...new Set(team.flatMap((x) => x.to))].join(', ')}` : ''}` : 'its agent is gone, choose another one')((t.team && t.team.length ? t.team : [t.model.slice(5)]).map(nameOf).filter((x) => x.model_label)) : t.model === 'mac' ? 'on this Mac' : go.menu_to.length ? `can go to ${go.menu_to.join(', ')}` : '', t.allow ? 'runs commands without asking' : ''].filter(Boolean).join('  ·  ');
    r.querySelector('.grow').onclick = () => { if (t.last_chat && lib.chats.some((c) => c.id === t.last_chat)) openChat(t.last_chat); };
    r.querySelector('.grow').title = t.last_chat ? 'Open its last run' : '';
    const [run, ed, del] = r.querySelectorAll('.acts button');
    run.onclick = async () => { if (busy) { alert('KARG is busy. Try again when the current reply finishes.'); return; } const x = await postj('/api/lib/task/run', { id: t.id }); if (x.ok) showPage(null); else alert(x.error); };
    ed.onclick = () => edit(t);
    del.onclick = () => { if (confirm(`Delete the task “${t.name}”? Chats it already made stay.`)) api('/api/lib/task/remove', { id: t.id }); };
    if (t.every !== 'hand') r.insertBefore(sw(!!t.on, (on) => api('/api/lib/task/toggle', { id: t.id, on }), 'Task on'), r.querySelector('.acts'));
    rows.appendChild(r);
  });
}

// ---------- keep awake: the app holds the state (Awake in main.swift) and calls kernAwake whenever it changes ----------
let awake = { on: false, paused: false, seen: true };
function awakeSw(host) {                              // adds the switch; a click anywhere on host flips it, and so does Space on the switch
  const w = sw(awake.on, () => {}, 'Keep this Mac awake');
  w.querySelector('input').dataset.awake = ''; host.appendChild(w);
  host.onclick = () => native.postMessage({ action: 'keepAwake', on: !awake.on });
}
function drawAwake() {
  document.querySelectorAll('[data-awake]').forEach((i) => { i.checked = awake.on; });
  const text = awake.paused ? 'Paused, battery is low. Plug in to resume.' : awake.on ? (awake.battery == null ? 'On. Leave the lid open and KARG running.' : 'On. Plug in your Mac and leave the lid open.') : 'Lets tasks run while you are away.';
  document.querySelectorAll('[data-awake-text]').forEach((d) => { d.textContent = text; });
  $('awake-on').hidden = !awake.on;
  $('awake-on').textContent = awake.paused ? 'Keep awake is paused' : 'Keeping this Mac awake';
}
window.kernAwake = (s) => { awake = s; drawAwake(); };
function awakeIntro() {                               // once, on the first visit to Agent Tasks
  if (!native || awake.seen || awake.on) return;
  native.postMessage({ action: 'awakeIntroSeen' }); awake.seen = true;
  const v = el('div', 'viewer adult', `<div class="vbox" role="dialog" aria-modal="true" aria-labelledby="awake-t"><h2 id="awake-t">Keep your Mac awake for Agent Tasks</h2>
    <p>KARG runs on this Mac, so tasks stop if it goes to sleep. Turn this on, keep your Mac plugged in, and leave the lid open with KARG running. The screen can still turn off.</p>
    <p>You can change it any time in the sidebar.</p>
    <div class="row"><button class="btn primary" type="button">Turn on</button><button class="btn" type="button">Not now</button></div></div>`);
  const [go, no] = v.querySelectorAll('.btn');
  const end = (on) => { document.removeEventListener('keydown', key, true); v.remove(); if (on) native.postMessage({ action: 'keepAwake', on: true }); };
  const key = (e) => {
    if (e.key === 'Escape') { e.preventDefault(); e.stopPropagation(); end(false); }
    else if (e.key === 'Tab') { e.preventDefault(); (document.activeElement === go ? no : go).focus(); }
  };
  go.onclick = () => end(true); no.onclick = () => end(false); document.addEventListener('keydown', key, true);
  document.body.appendChild(v); go.focus();
}
$('awake-on').onclick = () => showPage('tasks');
if (native) { const awakeRow = $('awake'); awakeSw(awakeRow); awakeRow.hidden = false; drawAwake(); }

async function pageSkills(col) {
  col.appendChild(el('h1')).textContent = 'Skills';
  col.appendChild(el('p', 'lede')).textContent = 'Instructions KARG loads only when a task needs them, for every model you use.';
  const form = el('form', 'pform', `<label>Add skills from a GitHub link<input name="url" placeholder="https://github.com/owner/repo" spellcheck="false" required></label>
    <div class="form-row"><button class="btn primary" type="submit">Add</button></div>`);
  col.appendChild(form);
  form.onsubmit = (e) => { e.preventDefault(); const v = form.url.value.trim(); if (!v) return; install('auto', v, {}); form.url.value = ''; openDrawer(true); };
  const rows = el('div', 'rows'); col.appendChild(rows);
  const d = await getj('/api/tools'); if (!d) return;
  if (!d.skills.length) { rows.appendChild(el('p', 'empty-page')).textContent = 'No skills yet.'; return; }
  d.skills.forEach((x) => {
    const r = el('div', 'row', '<div class="grow" style="cursor:default"><div class="t"></div><div class="d"></div></div><div class="acts show"><button class="ghost" type="button">Remove</button></div>');
    r.querySelector('.t').textContent = x.name; r.querySelector('.d').textContent = x.description; r.querySelector('.d').title = x.description;
    r.querySelector('button').onclick = () => { if (confirm(`Remove the skill ${x.name}?`)) api('/api/skills/remove', { name: x.name }).then(() => showPage('skills')); };
    rows.appendChild(r);
  });
}

async function postj(path, body) {
  const r = await fetch(path, { method: 'POST', headers: { 'Content-Type': 'application/json', 'X-KARG-Token': TOKEN }, body: JSON.stringify(body || {}) });
  const j = await r.json().catch(() => ({}));
  return { ok: r.ok, ...j };
}

// sidebar show / hide (remembered)
function sideOn(on) {
  document.body.classList.toggle('side-off', !on); $('side-show').hidden = on; localStorage.setItem('kern-side', on ? '1' : '0');
}
$('side-hide').onclick = () => sideOn(false);
$('side-show').onclick = () => sideOn(true);
sideOn(localStorage.getItem('kern-side') !== '0');
document.addEventListener('keydown', (e) => {
  if (e.key === 'Escape' && pageNow && !document.querySelector('.drawer:not([hidden])')) showPage(null);
  if ((e.metaKey || e.ctrlKey) && e.key === '\\') { e.preventDefault(); sideOn(document.body.classList.contains('side-off')); }
});
