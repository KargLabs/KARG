import { build, colorOf, newestColor } from './layout.js';
import { createMap } from './gl.js';

const $ = (id) => document.getElementById(id);
const el = (tag, props = {}, ...kids) => { const e = Object.assign(document.createElement(tag), props); e.append(...kids.filter((k) => k != null && k !== false)); return e; };
const css = (c) => `rgb(${c.join(' ')})`;
const NAMES = { claude: 'Claude Code', 'claude-app': 'Claude app', codex: 'Codex', chatgpt: 'ChatGPT', antigravity: 'Antigravity',
  copilot: 'GitHub Copilot', grok: 'Grok Build', opencode: 'OpenCode', cursor: 'Cursor', karg: 'KARG' };
const toolName = (s) => NAMES[s] || s;
const madeIn = (s) => (s.source === 'karg' && s.ai && s.ai !== 'karg' ? `${toolName(s.ai)} in KARG` : toolName(s.source));
const date = (t, time) => new Date(t).toLocaleString([], time ? { dateStyle: 'medium', timeStyle: 'short' } : { year: 'numeric', month: 'short', day: 'numeric' });
const count = (n, word) => `${n.toLocaleString()} ${word}${n === 1 ? '' : 's'}`;
async function api(path, body) {
  const r = await fetch(`/api/${path}`, body === undefined ? {} : { method: 'POST', headers: { 'content-type': 'application/json' }, body: JSON.stringify(body) });
  const j = await r.json().catch(() => ({ error: 'KARG Trace did not answer.' }));
  if (r.status === 401 && path !== 'signin') showGate();
  if (!r.ok) throw new Error(j.error);
  return j;
}

// Inside KARG (?in=karg) the page has no ground of its own and wears KARG's look. Its Home shows only the map, in a small square
// (&tile=1): nothing to press, fewer frames, a softer picture. KARG changes between the two with kargMode, without loading the page again.
const inKarg = new URLSearchParams(location.search), root = document.documentElement; let tile = inKarg.get('tile') === '1';
if (inKarg.get('in') === 'karg') root.classList.add('karg');
root.classList.toggle('tile', tile);
window.kargMode = (small) => {
  if (tile === !!small) return;
  tile = !!small; root.classList.toggle('tile', tile); mouse = null; touched = -1e9; $('tip').hidden = true; labels.forEach((l) => { l.w = 0; });
  if ($('dialog').open) $('dialog').close();
  if (!$('card').hidden) closeCard();
  goal.look = [0, 0, 0]; goal.dist = home(); if (data && !tile) requestAnimationFrame(drawBars);
};
let drag = null, spin = 0, touched = -1e9, pinch = 0, mouse = null, lastPick = 0, labels = [];

const canvas = $('map');
let map = null, broken = '';
try { map = createMap(canvas); } catch (e) { broken = e.message; }
if (!map) document.body.append(el('p', { textContent: `This browser cannot draw the map. Try Chrome or Safari with graphics acceleration on. ${broken}`, style: 'position:fixed;inset:40% 10% auto;text-align:center;z-index:5' }));

let graph = null, data = null, version = -1, now = 1.01, selected = null, hits = null, playing = false;
const off = new Set(), reduced = matchMedia('(prefers-reduced-motion: reduce)').matches;
const state = { newest: false, agents: true, project: '' };

/* ---------- loading ---------- */
async function load() {
  const [g, rows] = await Promise.all([api('graph'), fetch('/api/dots').then((r) => r.arrayBuffer())]);
  graph = g; version = g.version; data = build(g, new Uint32Array(rows));
  map?.upload(data); window.kargMap = { map, data };
  $('totals').textContent = data.prompts ? `${count(data.prompts, 'prompt')} in ${count(g.sessions.length, 'chat')}\n${count(data.n, 'dot')}` : '';
  $('totals').style.whiteSpace = 'pre-line';
  drawFilters(); drawBars(); drawLabels(); apply();
}

function apply() {
  if (!data || !map) return;
  const visible = graph.sessions.map((s) => !off.has(s.account) && (state.agents || s.kind === 'main') && (!state.project || s.project === state.project));
  const lit = graph.sessions.map((s, i) => visible[i] && (!state.newest || s.newest) && (selected == null || i === selected.si));
  const focus = state.newest || selected != null;
  for (let i = 0; i < data.n; i++) {
    const s = data.sess[i];
    data.show[i] = !visible[s] ? 0 : hits ? (hits.has(data.owner[i]) && i < data.prompts ? 255 : 26) : lit[s] ? 255 : focus ? 62 : 255;
  }
  const L = data.lines;
  for (let i = 0; i < L.n; i++) { const s = L.sess[i]; L.show[i] = !visible[s] ? 0 : hits ? 34 : lit[s] ? 255 : focus ? 60 : 255; }
  map.refresh();
}

function drawFilters() {
  $('accounts').replaceChildren(...graph.accounts.map((a) => {
    const b = el('button', { className: 'row account', title: `${toolName(a.source)}. ${a.detail || ''} Double-click to rename.` }, el('i', { className: 'swatch' }), el('span', { textContent: a.label }), el('em', { textContent: a.prompts ? a.prompts.toLocaleString() : 'no chats yet' }));
    b.style.setProperty('--c', css(colorOf(a.source))); b.setAttribute('aria-pressed', String(!off.has(a.id)));
    b.onclick = () => { off.has(a.id) ? off.delete(a.id) : off.add(a.id); b.setAttribute('aria-pressed', String(!off.has(a.id))); apply(); };
    b.ondblclick = () => rename(a);
    return el('li', {}, b);
  }));
  const names = [...new Set(graph.sessions.map((s) => s.project))].sort((a, b) => a.localeCompare(b));
  $('project').replaceChildren(new Option('All projects', ''), ...names.map((n) => new Option(n, n)));
  $('project').value = names.includes(state.project) ? state.project : (state.project = '');
}
$('newest').onclick = () => { state.newest = !state.newest; $('newest').setAttribute('aria-pressed', String(state.newest)); apply(); };
$('agents').onchange = (e) => { state.agents = e.target.checked; apply(); };
$('project').onchange = (e) => { state.project = e.target.value; apply(); };

/* ---------- time ---------- */
let bins = [];
const hot = getComputedStyle(root).getPropertyValue('--hot').trim() || '#ff9a52';
function drawBars() {
  const c = $('bars'), w = c.clientWidth * 2, h = c.clientHeight * 2, x = c.getContext('2d');
  if (!w) return;
  c.width = w; c.height = h; bins = new Array(Math.min(160, Math.floor(w / 10))).fill(0);
  for (let i = 0; i < data.prompts; i++) bins[Math.min(bins.length - 1, Math.floor(data.time[i] * bins.length))]++;
  const top = Math.max(1, ...bins), step = w / bins.length;
  bins.forEach((b, i) => { x.fillStyle = i / bins.length <= now ? hot : '#ffffff30'; const t = b ? Math.max(3, Math.sqrt(b / top) * h) : 1; x.fillRect(i * step + 1, h - t, step - 2, t); });
  $('date').textContent = data.prompts ? date((data.t0 + Math.min(1, now) * (data.t1 - data.t0)) * 1000) : '';
}
const setNow = (v) => { now = v >= 1 ? 1.01 : v; $('when').value = Math.min(1000, v * 1000); drawBars(); };
$('when').oninput = (e) => { stop(); setNow(e.target.value / 1000); };
const stop = () => { playing = false; $('play').textContent = 'Replay'; };
$('play').onclick = () => { if (playing) return stop(); playing = true; $('play').textContent = 'Stop'; setNow(0); };

/* ---------- card ---------- */
async function openTurn(id, fly) {
  let t;
  try { t = await api(`turn?id=${id}`); } catch (e) { return say(e.message); }
  const spot = data.at.get(id), s = graph.sessions[spot?.si];
  selected = spot ? { si: spot.si, id } : null; hits = null; apply();
  if (spot && fly) { goal.look = map.where(spot.p, spot.spin); goal.dist = Math.min(map.cam.dist, 15); }
  const c = $('card'), color = s?.newest ? newestColor(t.ai) : colorOf(t.ai);
  c.style.setProperty('--c', css(color));
  const owner = el('select', { ariaLabel: 'Account this chat belongs to' }, ...graph.accounts.filter((a) => a.source === t.source || a.source === t.ai).map((a) => new Option(a.label, a.id, false, a.id === t.account)));
  owner.onchange = async () => { await api('move', { session: t.session, account: owner.value }); await load(); openTurn(id); };
  const row = (k, v) => [el('dt', { textContent: k }), el('dd', {}, v)];
  const go = (turn, text, className = 'link') => { const b = el('button', { className, textContent: text }); b.disabled = !turn; b.onclick = () => openTurn(turn, true); return b; };
  const close = el('button', { textContent: 'Close', onclick: closeCard });
  const copy = el('button', { textContent: 'Copy for another AI' });
  copy.onclick = async () => { await navigator.clipboard.writeText(`From an earlier chat in ${madeIn(t)} ("${t.title}", ${date(t.ts, true)}):\n\nI asked:\n${t.prompt}\n\nIt answered:\n${t.response}${t.files.length ? `\n\nFiles:\n${t.files.map((f) => f.path).join('\n')}` : ''}`); copy.textContent = 'Copied'; setTimeout(() => (copy.textContent = 'Copy for another AI'), 1500); };
  c.replaceChildren(
    el('header', {}, el('span', { textContent: t.title, title: t.title }), close),
    el('div', { className: 'scroll' },
      el('dl', {}, ...row('Tool', madeIn(t)), ...row('Account', owner.options.length > 1 ? owner : t.accountLabel || ''), ...row('Project', t.project), ...row('When', date(t.ts, true)), ...(t.model ? row('Model', t.model) : []), ...(s?.newest ? row('Status', 'Newest chat in this project') : [])),
      el('h3', { textContent: 'Prompt' }), el('pre', { textContent: t.prompt || (t.kind === 'main' ? 'Nothing was typed here. The assistant continued on its own.' : 'Another agent started this one. Its instructions were not saved in readable form.'), className: t.prompt ? '' : 'empty' }),
      el('h3', { textContent: 'Response' }), el('pre', { textContent: t.response || 'No written reply was saved.', className: t.response ? '' : 'empty' }),
      ...(t.files.length ? [el('h3', { textContent: 'Files' }), el('ul', {}, ...t.files.slice(0, 60).map((f) => el('li', {}, el('b', { textContent: f.op === 'write' ? 'changed ' : 'read ' }), f.path, f.uses > 1 ? el('b', { textContent: ` (in ${count(f.uses, 'prompt')})` }) : null)))] : []),
      ...(t.tools.length ? [el('details', {}, el('summary', { textContent: count(t.tools.length, 'step') }), el('ul', {}, ...t.tools.map(([n, a]) => el('li', {}, el('b', { textContent: `${n} ` }), a))))] : []),
      ...(t.related.length ? [el('h3', { textContent: 'Similar chats' }), el('ul', {}, ...t.related.map((r) => el('li', {}, go(r.turn, r.title), el('b', { textContent: ` ${toolName(r.source)}: ${r.words}` }))))] : [])),
    el('footer', {}, go(t.prev, 'Earlier', ''), copy, go(t.next, 'Later', '')));
  c.hidden = false; c.querySelector('.scroll').scrollTop = 0;
}
function closeCard() { $('card').hidden = true; selected = null; apply(); goal.look = [0, 0, 0]; goal.dist = home(); canvas.focus({ preventScroll: true }); }

/* ---------- search ---------- */
let typing = 0;
const find = async () => {
  const q = $('q').value.trim(), box = $('results');
  if (!q) { box.hidden = true; $('filters').hidden = false; hits = null; return apply(); }
  const list = await api(`search?limit=2000&q=${encodeURIComponent(q)}`).catch(() => []);
  if (q !== $('q').value.trim()) return;
  if (selected) closeCard();
  hits = new Set(list.map((r) => r.id)); apply();
  box.replaceChildren(el('p', { textContent: list.length ? `${count(list.length, 'match').replace('matchs', 'matches')} lit on the map` : 'Nothing matched. Try fewer words.' }), ...list.slice(0, 60).map((r) => {
    const b = el('button', { onclick: () => openTurn(r.id, true) }, el('small', { textContent: `${madeIn(r)}, ${date(r.ts)}` }), el('span', { textContent: r.hit }));
    b.style.setProperty('--c', css(colorOf(r.ai))); return b;
  }));
  box.hidden = false; $('filters').hidden = true;
};
$('q').oninput = () => { clearTimeout(typing); typing = setTimeout(find, 180); };
$('find').onsubmit = (e) => { e.preventDefault(); find(); };

/* ---------- moving around ---------- */
const home = () => (tile ? 38 : 50), goal = { look: [0, 0, 0], dist: home() };
const fingers = new Map();
const settle = () => { touched = performance.now(); };
canvas.onpointerdown = (e) => { canvas.setPointerCapture(e.pointerId); fingers.set(e.pointerId, [e.clientX, e.clientY]); drag = { x: e.clientX, y: e.clientY, moved: 0 }; settle(); };
canvas.onpointermove = (e) => {
  mouse = [e.clientX, e.clientY];
  if (!drag) return;
  fingers.set(e.pointerId, [e.clientX, e.clientY]); settle();
  if (fingers.size === 2) { const [a, b] = [...fingers.values()], d = Math.hypot(a[0] - b[0], a[1] - b[1]); if (pinch) zoom(pinch / d); pinch = d; drag.moved = 99; return; }
  const dx = e.clientX - drag.x, dy = e.clientY - drag.y; drag.x = e.clientX; drag.y = e.clientY; drag.moved += Math.abs(dx) + Math.abs(dy);
  if (drag.moved > 4) { canvas.classList.add('drag'); $('tip').hidden = true; map.cam.yaw += dx * 0.005; map.cam.pitch = Math.max(-1.45, Math.min(1.45, map.cam.pitch + dy * 0.004)); }
};
canvas.onpointerup = canvas.onpointercancel = (e) => {
  fingers.delete(e.pointerId); pinch = 0; canvas.classList.remove('drag');
  const click = drag && drag.moved <= 4 && e.type === 'pointerup'; drag = null;
  if (!click) return;
  const i = map.pick(e.clientX, e.clientY, now, false);
  if (i >= 0) openTurn(data.owner[i]); else if (!$('card').hidden) closeCard();
};
canvas.onpointerleave = () => { mouse = null; canvas.classList.remove('over'); $('tip').hidden = true; };
const zoom = (f) => { goal.dist = Math.max(3, Math.min(90, goal.dist * f)); settle(); };
canvas.onwheel = (e) => { e.preventDefault(); zoom(Math.exp(Math.max(-60, Math.min(60, e.deltaY)) * 0.004)); };
canvas.onkeydown = (e) => {
  const k = { ArrowLeft: [-0.08, 0], ArrowRight: [0.08, 0], ArrowUp: [0, 0.06], ArrowDown: [0, -0.06] }[e.key];
  if (k) { map.cam.yaw += k[0]; map.cam.pitch = Math.max(-1.45, Math.min(1.45, map.cam.pitch + k[1])); settle(); e.preventDefault(); }
  if (e.key === '+' || e.key === '=') zoom(0.88); if (e.key === '-') zoom(1.14);
};
addEventListener('keydown', (e) => {
  if (e.key === '/' && !/INPUT|SELECT/.test(document.activeElement.tagName) && !$('dialog').open && $('gate').hidden) { e.preventDefault(); $('q').focus(); }
  if (e.key === 'Escape' && !$('dialog').open) { if ($('q').value) { $('q').value = ''; find(); } else if (!$('card').hidden) closeCard(); }
});
function hover(t) {
  if (!mouse || drag || t - lastPick < (data.n > 3e5 ? 140 : 45)) return;
  lastPick = t;
  const i = map.pick(mouse[0], mouse[1], now, data.n > 3e5), tip = $('tip');
  canvas.classList.toggle('over', i >= 0);
  if (i < 0) { tip.hidden = true; return; }
  const s = graph.sessions[data.sess[i]];
  tip.replaceChildren(el('b', { textContent: data.files[i] ? 'File' : `${madeIn(s)}, ${date((data.t0 + data.time[i] * (data.t1 - data.t0)) * 1000)}` }), data.files[i] ? data.files[i].split('/').slice(-2).join('/') : s.title);
  tip.hidden = false;
  tip.style.left = `${Math.min(innerWidth - tip.offsetWidth - 12, mouse[0] + 16)}px`; tip.style.top = `${Math.min(innerHeight - tip.offsetHeight - 12, mouse[1] + 16)}px`;
}
function drawLabels() { labels = data.labels.map((l) => { const e = el('span', { textContent: l.name }); return { ...l, e }; }); $('labels').replaceChildren(...labels.map((l) => l.e)); }
function placeLabels() {
  const o = [0, 0, 0], used = [], right = $('card').hidden ? innerWidth - 10 : $('card').offsetLeft;
  for (const l of labels) {
    const ok = map.toScreen(map.where(l.at, l.spin), o) && !hits, w = l.w ||= l.e.offsetWidth, x = o[0] - w / 2, y = o[1] - 10;
    const clear = ok && x > (tile ? 6 : 300) && x + w < right && y > (tile ? 2 : 56) && y < innerHeight - (tile ? 22 : 90) && !used.some((u) => Math.abs(u[1] - y) < 22 && x < u[0] + u[2] + 8 && u[0] < x + w + 8);
    if (clear) used.push([x, y, w]);
    l.e.style.opacity = clear ? Math.max(0.3, Math.min(1, 1.5 - o[2] / 62)) : 0; l.e.style.transform = `translate(${x}px, ${y}px)`;
  }
}

function placeRing() {
  const o = [0, 0, 0], r = $('ring'), spot = selected && data.at.get(selected.id);
  r.hidden = !spot || !map.toScreen(map.where(spot.p, spot.spin), o);
  if (!r.hidden) r.style.transform = `translate(${o[0] - 14}px, ${o[1] - 14}px)`;
}

let last = 0, slow = 0, quality = 1, turn = 0, pace = 1;
function frame(t) {
  requestAnimationFrame(frame);
  if (document.hidden || !map || tile && t - last < 38) return;
  const dt = Math.min(0.1, (t - last) / 1000); last = t;
  // Slower computers get a softer picture instead of a stuttering one.
  if (dt > (tile ? 0.09 : 0.05)) slow++; else slow = Math.max(0, slow - 0.5);
  if (slow > 30 && quality > 0.5) { quality -= 0.25; slow = 0; }
  const ease = 1 - Math.exp(-dt * 4.5);
  map.cam.dist += (goal.dist - map.cam.dist) * ease; for (let i = 0; i < 3; i++) map.cam.look[i] += (goal.look[i] - map.cam.look[i]) * ease;
  const idle = !reduced && !selected && !drag && t - touched > 4000;
  spin += ((idle ? -0.02 : 0) - spin) * Math.min(1, dt * 1.5); map.cam.yaw += spin * dt;
  // The dots wait while you point at one or read one, so that they are easy to click.
  pace += ((selected || canvas.classList.contains('over') ? 0 : 1) - pace) * Math.min(1, dt * 5); if (!reduced) turn += pace * dt;
  if (playing && data) { const v = Math.min(1, now + dt / 24); setNow(v); if (v >= 1) stop(); }
  map.draw(reduced ? 0 : t / 1000, now, tile ? quality * Math.min(1, 1.5 / (devicePixelRatio || 1)) : quality, turn);
  if (data?.n) { if (!tile) hover(t); placeLabels(); placeRing(); }
}
requestAnimationFrame(frame);
addEventListener('resize', () => data && drawBars());

/* ---------- status ---------- */
const say = (t) => { $('state').textContent = t; };
async function watch() {
  try {
    if (!$('gate').hidden) return;
    const s = await api('status');
    if (s.version !== version && !playing) await load();
    say(!s.progress.idle ? `Reading ${toolName(s.progress.source)}, ${s.progress.done + 1} of ${s.progress.total}` : s.synced ? 'Up to date' : 'Looking for your chats');
    if (s.progress.idle && s.synced && !graph.sessions.length && !$('dialog').open && !tile && !watch.told) { watch.told = true; openSetup(); }
  } catch { if ($('gate').hidden) say('KARG Trace has stopped. Open it again to continue.'); }
}
setInterval(watch, 4000);

/* ---------- connections ---------- */
function shell(title, ...kids) {
  const d = $('dialog');
  d.replaceChildren(el('div', { className: 'in' }, el('header', {}, el('h1', { id: 'dialog-title', textContent: title }), el('button', { textContent: 'Close', onclick: () => d.close() })), ...kids));
  if (!d.open) d.showModal();
}
function rename(a) {
  const input = el('input', { value: a.label, maxLength: 80, required: true }), err = el('p', { className: 'error' });
  const f = el('form', { className: 'grid' }, el('label', { className: 'wide' }, 'Account name', input), err, el('button', { className: 'main', textContent: 'Save name' }));
  f.onsubmit = async (e) => { e.preventDefault(); try { await api('account', { id: a.id, label: input.value }); $('dialog').close(); load(); } catch (x) { err.textContent = x.message; } };
  shell('Rename account', f); input.select();
}
async function openSetup() {
  const s = await api('setup'), chats = Object.fromEntries(s.counts.map((c) => [c.source, c.chats]));
  const note = el('p', { className: 'note', role: 'status' });
  // Apps on this computer first. The rest are one line, since there is nothing to turn on yet.
  const tools = (list) => {
    const here = list.filter((c) => c.found || c.on), missing = list.filter((c) => !c.found && !c.on).map((c) => c.name);
    return [...here.map(appRow), missing.length ? el('p', { className: 'missing', textContent: `Not found on this computer: ${missing.join(', ')}.` }) : null].filter(Boolean);
  };
  const appRow = (c) => {
    const b = el('button', { textContent: c.on ? 'Turn off' : 'Connect', className: c.on ? 'on' : '' }), said = el('p', { className: 'error', role: 'alert' });
    b.setAttribute('aria-label', `${c.on ? 'Turn off' : 'Connect'} ${c.name}`);
    const row = el('div', { className: 'tool' }, el('div', {}, el('strong', { textContent: c.name }), c.on ? ' is connected' : '',
      el('p', { textContent: [c.privacy, c.note].filter(Boolean).join(' ') }),
      c.on && c.used ? el('p', { textContent: `Last looked at your history ${new Date(c.used).toLocaleString([], { dateStyle: 'medium', timeStyle: 'short' })}.` }) : null, said), b);
    const change = async (on, agreed) => {
      for (const x of row.querySelectorAll('button')) x.disabled = true;
      said.textContent = '';
      try {
        const r = await api('connect', { tool: c.id, on, agreed });
        note.textContent = r.message || (on ? `${c.name} is connected. Restart it, then start a new chat there.` : `${c.name} can no longer read your history.`);
        box.replaceChildren(...tools(r.connections)); note.scrollIntoView({ block: 'nearest' });
      } catch (e) { said.textContent = e.message; for (const x of row.querySelectorAll('button')) x.disabled = false; }
    };
    b.onclick = () => {
      if (c.on || c.local) return change(!c.on, c.local);
      const yes = el('button', { className: 'main', textContent: `Connect ${c.name}` }), no = el('button', { textContent: 'Cancel' });
      const ask = el('div', { className: 'ask', role: 'group' }, el('p', { textContent: `${c.name} will be able to look through all of your saved chats, from every AI and account, including private ones you had with KARG. ${c.privacy} KARG can't take back what was already sent.` }), el('div', {}, yes, no));
      ask.setAttribute('aria-label', `Connect ${c.name}?`);
      yes.onclick = () => change(true, true);
      no.onclick = () => { ask.remove(); b.hidden = false; b.focus(); };
      b.hidden = true; row.append(ask); no.focus();
    };
    return row;
  };
  const box = el('div', {}, ...tools(s.connections));
  const tool = el('select', {}, new Option('Claude Code', 'claude'), new Option('Codex', 'codex'), new Option('Antigravity', 'antigravity'), new Option('GitHub Copilot', 'copilot'), new Option('Grok Build', 'grok'), new Option('OpenCode', 'opencode'), new Option('Cursor', 'cursor'), new Option('KARG', 'karg'));
  const label = el('input', { placeholder: 'Work', required: true, maxLength: 80 }), folder = el('input', { placeholder: '~/.claude-work' }), err = el('p', { className: 'error wide' });
  const add = el('form', { className: 'grid' }, el('label', {}, 'Tool', tool), el('label', {}, 'Account name', label), el('label', { className: 'wide' }, 'Its history folder (leave empty to sort chats by hand)', folder), err, el('button', { textContent: 'Add account' }));
  add.onsubmit = async (e) => { e.preventDefault(); err.textContent = ''; try { await api('place', { source: tool.value, label: label.value, path: folder.value }); note.textContent = `${label.value} was added.`; add.reset(); } catch (x) { err.textContent = x.message; } };
  const file = el('input', { type: 'file', accept: '.zip,.json' }), told = el('span', { textContent: 'Drop the .zip here, or click to choose it' });
  const drop = el('label', { className: 'drop' }, told, file);
  const send = async (f) => {
    if (!f) return;
    told.textContent = `Reading ${f.name}`;
    try { const r = await fetch(`/api/import?name=${encodeURIComponent(f.name)}`, { method: 'POST', body: f }), j = await r.json(); if (!r.ok) throw new Error(j.error); told.textContent = `Added ${count(j.added, 'prompt')} from ${count(j.sessions, 'chat')}`; load(); } catch (e) { told.textContent = e.message; }
    file.value = '';
  };
  file.onchange = () => send(file.files[0]);
  drop.ondragover = (e) => { e.preventDefault(); drop.classList.add('over'); }; drop.ondragleave = () => drop.classList.remove('over'); drop.ondrop = (e) => { e.preventDefault(); drop.classList.remove('over'); send(e.dataTransfer.files[0]); };
  shell('Connections', note,
    el('h2', { textContent: 'Share your history with your AI apps' }), el('p', { textContent: 'A connected app can look up your past chats, whichever AI they were in. Every app stays off until you connect it. Connecting adds a few lines to the app\'s own settings and keeps a backup of them.' }), box,
    s.waiting ? el('p', { textContent: `${count(s.waiting, 'older Antigravity chat')} found. Antigravity locked these, so install the free agy-reader tool to add them: github.com/mjacobs/agy-reader` }) : null,
    el('h2', { textContent: 'Add an account' }), el('p', { textContent: 'Tools you are signed in to on this computer are read automatically. Add another account if it keeps its history in its own folder.' }), add,
    el('h2', { textContent: 'Add chats from the Claude and ChatGPT apps' }), el('p', { textContent: 'In each account, open Settings, then Data controls or Privacy, and choose Export data. They email you a .zip. Do this once for each account.' }), drop,
    el('h2', { textContent: 'Any other AI' }), el('p', { textContent: 'Connect "Any other AI" above, then add this to the app\'s MCP settings:' }), el('pre', { textContent: JSON.stringify({ mcpServers: { 'karg-trace': s.mcp } }, null, 2) }),
    el('p', { textContent: 'A tool without MCP can ask for your newest work, or save its own chats to the map, with this key:' }),
    el('pre', { textContent: `curl -H "Authorization: Bearer ${s.key}" "http://127.0.0.1:${s.port}/api/latest?folder=/path/to/project"\n\ncurl -H "Authorization: Bearer ${s.key}" -H "Content-Type: application/json" \\\n  -d '{"source":"my-ai","chat":"chat-1","folder":"/path/to/project","prompt":"...","response":"..."}' \\\n  http://127.0.0.1:${s.port}/api/record` }));
}
$('setup').onclick = openSetup;

/* ---------- sign in ---------- */
let first = false;
function showGate() {
  $('gate').hidden = $('locked').hidden = false; for (const id of ['side', 'top', 'time', 'card']) $(id).hidden = true;
  if ($('dialog').open) $('dialog').close();
  $('gate-text').textContent = first ? 'Every prompt, reply and file from all of your AI tools, on one map. It stays on this computer. Choose a name and password to begin.' : 'Your map is locked.';
  $('name-row').hidden = !first; $('gate-go').textContent = first ? 'Create my map' : 'Sign in'; $('pass').autocomplete = first ? 'new-password' : 'current-password';
}
async function enter() { $('gate').hidden = $('locked').hidden = true; for (const id of ['side', 'top', 'time']) $(id).hidden = false; await load(); watch(); }
$('signin').onsubmit = async (e) => {
  e.preventDefault(); $('gate-error').textContent = '';
  try { await api('signin', { name: $('name').value, pass: $('pass').value }); $('pass').value = ''; first = false; await enter(); } catch (x) { $('gate-error').textContent = x.message; }
};
$('signout').onclick = async () => { await api('signout', {}); location.reload(); };
const me = await api('me').catch(() => null);
first = !!me?.setup;
if (me?.signedIn) await enter(); else showGate();
