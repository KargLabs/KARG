// Home: the message box and every page as a square that shows what goes on there. The Trace square holds the real map (map.js).
let homeTimer = 0, homeJob = '';
const navIcon = (k) => document.querySelector(`.side-nav [data-page="${k}"] svg`).outerHTML;
const SQUARES = [['trace', 'Trace'], ['tasks', 'Agent Tasks'], ['chats', 'Chats'], ['agents', 'Build an agent'], ['crew', 'Your agents'], ['folders', 'Folders'], ['skills', 'Skills'], ['tools', 'Tools'], ['web', 'Browser']];

function homeOpen(host) {
  homeShut(); $('folder-pick').classList.add('up'); $('perm').closest('.pick').before($('folder-pick'), $('model-pick')); homeJob = '';
  host.innerHTML = `<div class="home">${SQUARES.map(([k, n]) => `<section class="sq glass sq-${k}"><button type="button" class="open" data-to="${k}">${navIcon(k)}<span>${n}</span></button><div class="in"></div></section>`).join('')}</div>`;
  host.querySelectorAll('.open').forEach((b) => { b.onclick = () => showPage(b.dataset.to); });
  const build = homeBox('agents'); build.innerHTML = `${FACE}<div class="ideas"><strong>What should it do?</strong></div>`;
  JOBS.forEach((t) => { const b = build.lastChild.appendChild(el('button', 'hrow', t)); b.type = 'button'; b.onclick = () => { agentDraft = { role: t }; showPage('agents'); }; });
  if (native) mapOpen(homeBox('trace'), true); else homeBox('trace').innerHTML = '<div class="map-host"><div class="map-say"><p>Your chats as a map</p></div></div>';
  homeDraw(); homeArena(); clearInterval(homeTimer); homeTimer = setInterval(() => { if (!document.hidden) homeArena(); }, 4000);
  input.focus({ preventScroll: true });
}
function homeShut() { clearInterval(homeTimer); const p = $('folder-pick'); if (p.classList.contains('up')) { p.classList.remove('up'); $('list-btn').after(p, $('model-pick')); } }
const homeBox = (k) => page.querySelector(`.sq-${k} .in`);
function homeDraw() { homeChats(); homeSmall(); homeTask(); }
async function homeArena() { const d = await getj('/api/arena').catch(() => null); if (!d || pageNow !== 'home') return; arenaData = d; homeTask(); homeChats(); }

// what each chat is doing now, from the same news as the Arena
function chatNow(c) {
  if (c.id === curChat.id && pending) return ['Needs your OK', 'needs']; if (c.id === curChat.id && busy) return ['Working on it', 'on'];
  const all = arenaData ? [...arenaData.objectives.flatMap((o) => o.items), ...arenaData.loose] : [], x = all.find((i) => i.chat === c.id);
  if (x && x.state === 'waiting') return ['Needs your OK', 'needs']; if (x && x.state === 'working') return ['Working on it', 'on'];
  return [`${ago(c.updated)}, ${folderAt(c.folder).name}`.replace(/^just/, 'Just'), ''];
}
function homeChats() {
  const box = homeBox('chats'); if (!box || pageNow !== 'home') return; const had = box.contains(document.activeElement) && document.activeElement.dataset.k; box.innerHTML = '';
  if (!lib.chats.length) { box.appendChild(el('p', 'd')).textContent = 'Your chats show up here. Write a message above to start one.'; return; }
  lib.chats.slice(0, 6).forEach((c) => { const [t, k] = chatNow(c), b = box.appendChild(el('button', 'hrow two', '<strong></strong><span></span>')); b.type = 'button'; b.dataset.k = c.id; b.firstChild.textContent = b.title = c.title; b.lastChild.textContent = t; b.lastChild.className = k; b.onclick = () => openChat(c.id); });
  if (had) box.querySelector(`[data-k="${had}"]`)?.focus();
}
function homeSmall() {                                // the small squares: a number each
  if (document.body.dataset.at !== 'home' || !homeBox('crew')) return;
  const say = (k, n, w) => { homeBox(k).innerHTML = '<b></b><span></span>'; homeBox(k).firstChild.textContent = n; homeBox(k).lastChild.textContent = w; }, t = toolData;
  say('crew', agentsMade.length, agentsMade.length === 1 ? 'agent' : 'agents'); say('folders', lib.folders.length, lib.folders.length === 1 ? 'folder' : 'folders');
  if (t) { say('skills', t.skills.length, 'ready'); say('tools', t.tools.filter((x) => x.on).length, 'turned on'); }
  const n = pageOpen() ? Math.max(1, (pstate.list || []).length) : 0; say('web', n, n === 1 ? 'page open' : 'pages open');
}
const wheel = (n, of) => `<svg class="wheel" viewBox="0 0 100 100" role="img" aria-label="${n} of ${of} done"><circle cx="50" cy="50" r="42"/>${n ? `<circle class="on" cx="50" cy="50" r="42" pathLength="100" stroke-dasharray="${100 * n / of} 100" transform="rotate(-90 50 50)"/>` : ''}<text x="50" y="57" text-anchor="middle">${n}/${of}</text></svg>`;
function homeTask() {                                 // Agent Tasks: the job that needs the person, else the one at work, else the newest
  const box = homeBox('tasks'), d = arenaData; if (!box || !d || pageNow !== 'home') return;
  const jobs = arenaJobs(d), key = JSON.stringify([jobs, lib.tasks.length]); if (key === homeJob) return; homeJob = key; box.innerHTML = '';
  const j = jobs.find((x) => x.ask) || jobs.find((x) => x.on) || jobs[0];
  if (!j) { box.innerHTML = `<div class="jobnow">${FACE}<div><strong>Give your agents a job</strong><span class="d">They work on it by themselves, and ask when they need you.</span></div></div>`; return; }
  const now = box.appendChild(el('div', 'jobnow', `${j.o && j.all ? wheel(j.done, j.all) : FACE}<div><strong></strong><span class="d"></span><div class="faces"></div></div>`)), txt = now.lastChild; txt.children[0].textContent = j.name;
  txt.children[1].textContent = j.o && j.o.goal && j.o.goal.live ? `${goalSpan(j.o.goal.spent) === '0 min' ? 'Just started' : 'Working for ' + goalSpan(j.o.goal.spent)}` : j.o ? j.text : (() => { const t = lib.tasks.filter((x) => x.on && x.next_run).sort((a, b) => a.next_run - b.next_run)[0]; return j.on || j.ask || !t ? j.text : `${j.text}. ${taskNext(t)}, ${t.name}`; })();
  if (j.o) picNodes(j.o).slice(0, 6).forEach((a) => { const f = txt.children[2].appendChild(el('span', 'face s-' + a.state, '<i></i>')); f.title = `${a.name}: ${picWord(a.state)}`; });
  const a = j.o && j.o.goal && j.o.goal.asks[0], w = (j.items || j.o.items).find((x) => x.state === 'waiting'); if (!a && !w) return;
  const r = box.appendChild(el('div', 'askline', '<span></span>')), btn = (t, main, go) => { const b = r.appendChild(el('button', 'btn' + (main ? ' primary' : ''), t)); b.type = 'button'; b.onclick = go; };
  r.firstChild.textContent = r.firstChild.title = a ? `${a.who}: ${a.why || a.preview}` : `${(w.agents.find((x) => x.state === 'waiting') || {}).name || 'KARG'} needs your answer in “${w.title}”`;
  btn('See it', true, () => { if (w) return openChat(w.chat); arenaGo(j.id); showPage('tasks'); });
}
// a message written on Home starts a new chat in the folder shown in the box
async function homeSend() {
  if (!input.value.trim() && !pics.length) return;
  if (await newChat(lib.folder)) submit();
}
