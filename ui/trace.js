// Trace, "KARG files" view (map.js has the other one): folders, chats and files as one glowing map. Drawn on a plain canvas with its own small layout, no library.
// Everything here exists only while the view is open: filesClose() stops the timer, drops the graph and empties the canvas.
let trace = null;
const TR = {
  folder: { r: 17, q: 90, glow: 8.4, a: 1 }, chat: { r: 6.5, q: 22, glow: 6.4, a: .72 }, file: { r: 3, q: 8, glow: 5.2, a: .5 },
  color: { white: '#eef3f6', clean: '#6fd39a', modified: '#f4b64a', error: '#ff5d55', removed: '#7d878e', hand: '#ff9ecb' },
};
const still = () => matchMedia('(prefers-reduced-motion: reduce)').matches;
const tilde = (p) => p.replace(/^\/Users\/[^/]+/, '~');
const plural = (n, w) => `${n} ${w}${n === 1 ? '' : 's'}`;
async function traceGet(path, q) {
  const r = await fetch(`${path}?${new URLSearchParams({ token: TOKEN, ...q })}`, { headers: { 'X-KARG-Token': TOKEN } }).catch(() => null);
  return r && r.ok ? r.json() : null;
}

function filesOpen(host, focus) {
  host.innerHTML = `<div class="trace">
    <canvas tabindex="0" role="application" aria-label="Map of your folders, chats and files. Arrow keys move, plus and minus zoom, 0 shows everything. Use the search box to pick one by name."></canvas>
    <h1 class="sr">Trace</h1>
    <div class="tr-top"><div class="tr-find"><input type="text" role="combobox" aria-expanded="false" aria-controls="tr-list" aria-label="Find a folder, chat or file" placeholder="Find a folder, chat or file" autocomplete="off" spellcheck="false"><div id="tr-list" role="listbox" hidden></div></div>
      <span class="tr-count" aria-live="polite">Reading your folders</span></div>
    <div class="tr-key" aria-hidden="true"><span><i class="k-folder"></i>Folder</span><span><i class="k-chat"></i>Chat</span><span><i class="k-file"></i>File as KARG left it</span><span><i class="k-file modified"></i>Changed since</span><span><i class="k-file error"></i>Error</span><span><b></b>Your link</span></div>
    <div class="tr-ask" role="status" hidden><span></span><button type="button" class="ghost">Cancel</button></div>
    <div class="tr-chip" role="group" aria-label="Your link" hidden><span></span><button type="button" class="ghost">Remove</button></div>
    <div class="tr-zoom"><button type="button" aria-label="Zoom in" title="Zoom in">+</button><button type="button" aria-label="Zoom out" title="Zoom out">−</button><button type="button" class="fit" title="Show everything">Fit</button></div>
    <aside class="tr-side" aria-label="Details" hidden></aside></div>`;
  const root = host.firstElementChild, cv = root.querySelector('canvas');
  const T = trace = { root, cv, g: cv.getContext('2d'), nodes: [], edges: [], byId: new Map(), tag: '', cam: { x: 0, y: 0, k: 1 }, sel: null, hover: null, alpha: 0, raf: 0, sprites: {}, focus, side: root.querySelector('.tr-side'), ask: root.querySelector('.tr-ask'), chip: root.querySelector('.tr-chip'), conn: null, pull: null };
  T.ask.lastElementChild.onclick = () => traceConnect(null);
  T.ro = new ResizeObserver(() => { traceSize(T); traceDraw(); }); T.ro.observe(root); traceSize(T);
  traceInput(T); traceSearch(T); traceLoad();
  T.timer = setInterval(() => { if (!document.hidden) traceLoad(); }, 4000);
}
function filesClose() {
  const T = trace; if (!T) return; trace = null;
  clearInterval(T.timer); clearTimeout(T.kick); cancelAnimationFrame(T.raf); T.ro.disconnect(); T.cv.width = T.cv.height = 0;
  Object.values(T.sprites).forEach((s) => { s.width = s.height = 0; }); T.root.remove();
}
window.traceKick = () => { if (trace) { clearTimeout(trace.kick); trace.kick = setTimeout(traceLoad, 250); } };       // KARG just finished a step

// ---------- data ----------
async function traceLoad() {
  const T = trace; if (!T || T.loading) return;
  T.loading = true; const d = await traceGet('/api/trace', { tag: T.tag }); T.loading = false;
  if (trace !== T) return;
  if (!d) { if (!T.tag) T.root.querySelector('.tr-count').textContent = 'Trace could not read your folders. It tries again in a moment.'; return; }
  if (!d.same) traceBuild(T, d);
}
function hash(s) { let h = 2166136261; for (let i = 0; i < s.length; i++) h = Math.imul(h ^ s.charCodeAt(i), 16777619); return (h >>> 0) / 4294967296; }     // the same start every time, so the map looks the same
function traceBuild(T, d) {
  const old = T.byId, first = !T.tag; T.tag = d.tag; T.nodes = []; T.edges = []; T.byId = new Map(); let fresh = 0;
  const add = (id, kind, label, state, ref, near, dist) => {
    const was = old.get(id), n = { id, kind, label, state, ref, r: TR[kind].r, q: TR[kind].q, x: 0, y: 0, vx: 0, vy: 0, near: [], hand: [], i: T.nodes.length };
    if (was) { n.x = was.x; n.y = was.y; } else { const a = hash(id) * 6.2832; n.x = (near ? near.x : 0) + Math.cos(a) * dist; n.y = (near ? near.y : 0) + Math.sin(a) * dist; fresh++; }
    T.nodes.push(n); T.byId.set(id, n); return n;
  };
  const link = (a, b, kind, len, pull) => { if (a && b && a !== b) { T.edges.push({ a, b, kind, len, pull }); a.near.push(b); b.near.push(a); } };
  const N = d.folders.length, fo = d.folders.map((f, i) => {
    const was = old.has('d:' + f.path), n = add('d:' + f.path, 'folder', f.name, f.state, f, null, 0);
    if (!was) { const a = i * 2.39996, r = N > 1 ? 210 * Math.sqrt(i + .4) : 0; n.x = Math.cos(a) * r; n.y = Math.sin(a) * r; }
    n.chats = 0; n.files = 0; return n;
  });
  const count = {}; d.files.forEach((f) => { if (f.chats[0]) count[f.chats[0]] = (count[f.chats[0]] || 0) + 1; });
  d.chats.forEach((c) => { const p = fo[c.folder], m = count[c.id] || 0, n = add('c:' + c.id, 'chat', c.title, c.state, c, p, 90); p.chats++; n.r += Math.min(3.5, Math.sqrt(m) * .8); link(p, n, 'chat', 74 + Math.sqrt(m) * 13, .09); });
  const fi = d.files.map((f) => {
    const p = fo[f.folder], cs = f.chats.map((c) => T.byId.get('c:' + c)).filter(Boolean), n = add('f:' + f.id, 'file', f.name, f.state, f, cs[0] || p, 30); p.files++;
    if (cs.length) cs.forEach((c) => link(c, n, 'file', 30 + Math.sqrt(count[c.ref.id] || 1) * 4, .12 / cs.length)); else link(p, n, 'file', 60, .08);
    return n;
  });
  d.links.forEach(([a, b]) => link(fi[a], fi[b], 'import', 46, .02));
  (d.hand || []).forEach(([p, q]) => { const a = T.byId.get(p), b = T.byId.get(q); if (a && b) { T.edges.push({ a, b, kind: 'hand', len: 160, pull: .0015 }); a.hand.push(b); b.hand.push(a); } });   // the person's own: beside `near`, which says what belongs to what
  const strong = new Set(d.ties.map((t) => t.join()));
  fo.forEach((a, i) => fo.forEach((b, j) => { if (i < j && (strong.has(i + ',' + j) || N <= 8 || j - i <= 2)) link(a, b, strong.has(i + ',' + j) ? 'tie' : 'far', 300, .012); }));   // every folder is joined: all pairs, or the two before it when there are many
  T.next = new Int32Array(T.nodes.length); T.head = new Int32Array(1024);
  T.root.querySelector('.tr-count').textContent = d.chats.length ? [plural(N, 'folder'), plural(d.chats.length, 'chat'), plural(d.files.length, 'file')].join(', ') + (d.more ? `. ${d.more} older files are not drawn` : '') : 'Nothing to trace yet. Start a chat in a folder, and what it makes shows up here.';
  if (T.sel) { T.sel = T.byId.get(T.sel.id) || null; tracePanel(T); }
  T.hover = null; T.pull = null; if (T.conn && !T.byId.has(T.conn)) traceConnect(null); traceChip(T, null);
  if (fresh) T.alpha = Math.max(T.alpha, first ? 1 : .35);
  if (first) { for (let i = 0; i < 260 && T.alpha > .06; i++) traceStep(T); if (still()) while (T.alpha) traceStep(T); traceFit(T, null, true); const f = T.focus && T.byId.get(T.focus); if (f) tracePick(f, true); }
  traceDraw();
}

// ---------- layout: springs along lines, a push between neighbours (found through a grid, so it stays fast), then it rests ----------
function traceStep(T) {
  const { nodes, edges, head, next } = T, A = T.alpha, CELL = 150, n = nodes.length;
  for (const e of edges) {
    const dx = e.b.x - e.a.x, dy = e.b.y - e.a.y, d = Math.hypot(dx, dy) || 1, f = (d - e.len) / d * e.pull * A, wa = e.b.q / (e.a.q + e.b.q), wb = 1 - wa;
    e.a.vx += dx * f * wa * 2; e.a.vy += dy * f * wa * 2; e.b.vx -= dx * f * wb * 2; e.b.vy -= dy * f * wb * 2;
  }
  const push = (a, b, far) => {
    let dx = b.x - a.x, dy = b.y - a.y, d2 = dx * dx + dy * dy; if (d2 > far * far) return;
    if (d2 < 1) { dx = a.i < b.i ? 1 : -1; dy = .5; d2 = 1.25; }
    const f = Math.min(4, (a.q + b.q) * 5 / d2) / Math.sqrt(d2) * A * 2, t = a.q + b.q; const fa = f * b.q / t * 2, fb = f * a.q / t * 2;
    a.vx -= dx * fa; a.vy -= dy * fa; b.vx += dx * fb; b.vy += dy * fb;
  };
  head.fill(-1); const cell = (x, y) => ((Math.imul(x, 73856093) ^ Math.imul(y, 19349663)) >>> 0) & 1023;
  for (let i = 0; i < n; i++) { const h = cell(Math.floor(nodes[i].x / CELL), Math.floor(nodes[i].y / CELL)); next[i] = head[h]; head[h] = i; }
  for (let i = 0; i < n; i++) {
    const a = nodes[i], cx = Math.floor(a.x / CELL), cy = Math.floor(a.y / CELL);
    for (let x = cx - 1; x <= cx + 1; x++) for (let y = cy - 1; y <= cy + 1; y++)
      for (let j = head[cell(x, y)]; j >= 0; j = next[j]) { const b = nodes[j]; if (j > i && Math.floor(b.x / CELL) === x && Math.floor(b.y / CELL) === y) push(a, b, CELL); }
  }
  for (let i = 0; i < n && nodes[i].kind === 'folder'; i++) {
    const a = nodes[i]; a.vx -= a.x * .0016 * A; a.vy -= a.y * .0016 * A;
    for (let j = i + 1; j < n && nodes[j].kind === 'folder'; j++) {
      const b = nodes[j], want = 150 + 26 * (Math.sqrt(a.chats * 2 + a.files) + Math.sqrt(b.chats * 2 + b.files)), dx = b.x - a.x, dy = b.y - a.y, d = Math.hypot(dx, dy) || 1;
      if (d < want) { const f = (want - d) / d * .07 * A; a.vx -= dx * f; a.vy -= dy * f; b.vx += dx * f; b.vy += dy * f; }
    }
  }
  for (const a of nodes) { if (a === T.drag) { a.vx = a.vy = 0; continue; } a.vx *= .72; a.vy *= .72; a.x += a.vx; a.y += a.vy; }
  T.alpha *= .984; if (T.alpha < .012) T.alpha = 0;
}

// ---------- drawing: only when something changed ----------
function traceSize(T) {
  const w = T.root.clientWidth, h = T.root.clientHeight, s = Math.min(2, devicePixelRatio || 1); if (w === T.w && h === T.h) return;
  T.w = w; T.h = h; T.s = s; T.mx = w / 2; T.cv.width = Math.round(w * s); T.cv.height = Math.round(h * s);
}
function traceSprite(T, c) {                              // one soft light per colour, made once and stamped for every dot
  if (T.sprites[c]) return T.sprites[c];
  const s = document.createElement('canvas'); s.width = s.height = 128; const g = s.getContext('2d'), r = g.createRadialGradient(64, 64, 0, 64, 64, 64), hex = TR.color[c];
  [[0, 'e6'], [.12, '99'], [.28, '47'], [.55, '14'], [1, '00']].forEach(([o, a]) => r.addColorStop(o, hex + a)); g.fillStyle = r; g.fillRect(0, 0, 128, 128);
  return (T.sprites[c] = s);
}
const traceColor = (n) => n.kind === 'file' ? n.state : n.state === 'error' ? 'error' : 'white';
const size = (T, n) => n.r * Math.pow(T.cam.k, .62);
function traceDraw() { const T = trace; if (T && !T.raf) T.raf = requestAnimationFrame(traceFrame); }
function traceFrame(now) {
  const T = trace; if (!T) return; T.raf = 0;
  if (T.alpha) traceStep(T);
  if (T.fly) { const f = T.fly, p = Math.min(1, (now - f.t) / 420), e = 1 - Math.pow(1 - Math.max(0, p), 3), c = T.cam; ['x', 'y'].forEach((a) => { c[a] = f.from[a] + (f.to[a] - f.from[a]) * e; }); c.k = f.from.k * Math.pow(f.to.k / f.from.k, e); if (p >= 1) T.fly = null; }
  const { g, cam, w, h } = T, k = cam.k, X = (x) => (x - cam.x) * k + T.mx, Y = (y) => (y - cam.y) * k + h / 2;
  T.mx = (w - (T.side.hidden || w < 720 ? 0 : 340)) / 2;
  g.setTransform(T.s, 0, 0, T.s, 0, 0); g.clearRect(0, 0, w, h);
  const hot = T.hover || T.sel, lit = hot ? new Set([hot, ...hot.near, ...hot.hand]) : null;
  const seen = (x, y, m) => x > -m && y > -m && x < w + m && y < h + m;
  // lines, one stroke per kind
  const styles = { far: ['#93a4b0', .13], tie: ['#d7e2ea', .55], chat: ['#a9b7c1', .3], file: ['#93a4b0', .22], import: ['#7fb4d8', .5], hand: [TR.color.hand, .85] };
  for (const kind in styles) for (const on of lit ? [false, true] : [false]) {
    g.beginPath(); let any = false;
    for (const e of T.edges) {
      if (e.kind !== kind || (lit && (e.a === hot || e.b === hot) !== on)) continue;
      const x1 = X(e.a.x), y1 = Y(e.a.y), x2 = X(e.b.x), y2 = Y(e.b.y); if (Math.max(x1, x2) < 0 || Math.max(y1, y2) < 0 || Math.min(x1, x2) > w || Math.min(y1, y2) > h) continue;
      g.moveTo(x1, y1); g.lineTo(x2, y2); any = true;
    }
    if (any) { g.strokeStyle = styles[kind][0]; g.globalAlpha = Math.min(1, styles[kind][1] * (lit ? (on ? 2.1 : .4) : 1)); g.lineWidth = kind === 'hand' ? 1.6 : kind === 'tie' ? 1.4 : 1; g.setLineDash(kind === 'hand' ? [6, 5] : []); g.stroke(); g.setLineDash([]); }
  }
  if (T.pull) { const a = T.pull.from, b = T.pull.to; g.globalAlpha = 1; g.strokeStyle = TR.color.hand; g.lineWidth = 2; g.setLineDash([6, 5]); g.beginPath(); g.moveTo(X(a.x), Y(a.y)); g.lineTo(b ? X(b.x) : T.pull.x, b ? Y(b.y) : T.pull.y); g.stroke(); g.setLineDash([]); }
  // light first, added together, then the dots
  g.globalCompositeOperation = 'lighter';
  for (const n of T.nodes) { const x = X(n.x), y = Y(n.y), s = size(T, n) * TR[n.kind].glow; if (!seen(x, y, s)) continue;
    g.globalAlpha = TR[n.kind].a * (n.state === 'removed' ? .3 : 1) * (lit && !lit.has(n) ? .25 : 1); g.drawImage(traceSprite(T, traceColor(n)), x - s / 2, y - s / 2, s, s); }
  g.globalCompositeOperation = 'source-over';
  for (const n of T.nodes) {
    const x = X(n.x), y = Y(n.y), r = size(T, n); if (!seen(x, y, r + 8)) continue;
    g.globalAlpha = lit && !lit.has(n) ? .35 : 1; g.fillStyle = TR.color[traceColor(n)]; g.beginPath(); g.arc(x, y, r, 0, 6.2832);
    if (n.state === 'removed') { g.lineWidth = 1; g.strokeStyle = TR.color.removed; g.stroke(); } else g.fill();
    if (T.pull && (n === T.pull.from || n === T.pull.to) || n.id === T.conn) { g.globalAlpha = 1; g.lineWidth = 2; g.strokeStyle = TR.color.hand; g.beginPath(); g.arc(x, y, r + 6, 0, 6.2832); g.stroke(); }
    if (n === T.sel || (n.state === 'error' || n.state === 'modified') && r > 3) { g.lineWidth = n === T.sel ? 2 : 1; g.strokeStyle = n === T.sel ? '#fff' : TR.color[n.state]; g.beginPath(); g.arc(x, y, r + (n === T.sel ? 5 : 3), 0, 6.2832); g.stroke(); }
  }
  // labels: folders always, chats then files as you come closer; none on top of another or of a folder or chat dot
  const dots = T.nodes.filter((n) => n.kind !== 'file' && seen(X(n.x), Y(n.y), 30)).map((n) => { const r = size(T, n), x = X(n.x), y = Y(n.y); return [x - r, y - r, x + r, y + r, n.kind]; }), put = [], tight = (n) => (n.kind === 'folder' ? dots.filter((p) => p[4] === 'folder') : dots);
  const want = (n) => n === hot || n.kind === 'folder' || (n.kind === 'chat' ? k > .7 : k > 1.9) || (lit && lit.has(n) && k > .5);
  const rank = (n) => (n === hot ? 0 : n.kind === 'folder' ? 1 : lit && lit.has(n) ? 2 : n.kind === 'chat' ? 3 : 4);
  g.textAlign = 'center'; g.textBaseline = 'top'; g.lineJoin = 'round';
  T.nodes.filter((n) => want(n) && seen(X(n.x), Y(n.y), 60)).sort((a, b) => rank(a) - rank(b)).slice(0, 260).forEach((n) => {
    const px = n.kind === 'folder' ? 14 : n.kind === 'chat' ? 12 : 11, max = n === hot ? 60 : n.kind === 'folder' ? 28 : 24, t = n.label.length > max ? n.label.slice(0, max - 1).trimEnd() + '…' : n.label;
    g.font = `${n.kind === 'folder' ? 600 : 450} ${px}px -apple-system, BlinkMacSystemFont, "Helvetica Neue", sans-serif`;
    const tw = g.measureText(t).width / 2 + 4, x = X(n.x), r = size(T, n), spots = [Y(n.y) + r + 6, Y(n.y) - r - px - 7], box = (y) => [x - tw, y - 1, x + tw, y + px + 3];
    let y = spots.find((s) => { const b = box(s); return ![...put, ...tight(n)].some((p) => p[0] < b[2] && p[2] > b[0] && p[1] < b[3] && p[3] > b[1]); });
    if (y === undefined) { if (n !== hot) return; y = spots[0]; } put.push(box(y));
    g.globalAlpha = lit && !lit.has(n) ? .3 : 1; g.strokeStyle = 'rgba(9,12,14,.85)'; g.lineWidth = 4; g.strokeText(t, x, y); g.fillStyle = n.kind === 'folder' ? '#f4f7f9' : n.kind === 'chat' ? '#cfd8de' : '#a9b4bb'; g.fillText(t, x, y);
  });
  g.globalAlpha = 1;
  if (T.alpha || T.fly) traceDraw();
}

// ---------- moving around ----------
const clampK = (k) => Math.min(6, Math.max(.08, k));
function traceFly(T, to, now) { to.k = clampK(to.k); if (now || still()) { T.cam = to; T.fly = null; } else T.fly = { from: { ...T.cam }, to, t: performance.now() }; traceDraw(); }
function traceFit(T, list, now) {
  list = list || T.nodes; if (!list.length) return; const side = T.side.hidden || T.w < 720 ? 0 : 340; let a = 1e9, b = 1e9, c = -1e9, d = -1e9;
  list.forEach((n) => { a = Math.min(a, n.x); b = Math.min(b, n.y); c = Math.max(c, n.x); d = Math.max(d, n.y); });
  traceFly(T, { x: (a + c) / 2, y: (b + d) / 2, k: Math.min(2.4, (T.w - side) / (c - a + 170), (T.h - 90) / (d - b + 110)) }, now);
}
function traceZoom(T, f, px, py) {
  const c = T.fly ? T.fly.to : T.cam, k = clampK(c.k * f); px = px == null ? T.mx : px; py = py == null ? T.h / 2 : py; T.fly = null;
  T.cam = { k, x: c.x + (px - T.mx) * (1 / c.k - 1 / k), y: c.y + (py - T.h / 2) * (1 / c.k - 1 / k) }; traceDraw();
}
function traceInput(T) {
  const cv = T.cv; let down = null;
  const at = (e) => { const b = cv.getBoundingClientRect(); return [e.clientX - b.left, e.clientY - b.top]; };
  const hit = (px, py) => { let best = null, bd = 1e9; for (const n of T.nodes) { const d = Math.hypot((n.x - T.cam.x) * T.cam.k + T.mx - px, (n.y - T.cam.y) * T.cam.k + T.h / 2 - py) - size(T, n); if (d < 9 && d < bd) { bd = d; best = n; } } return best; };
  cv.addEventListener('wheel', (e) => { e.preventDefault(); const [x, y] = at(e); traceZoom(T, Math.exp(-e.deltaY * (e.ctrlKey ? .012 : e.deltaMode ? .06 : .0022)), x, y); }, { passive: false });
  const line = (px, py) => { let best = null, bd = 7; for (const e of T.edges) { if (e.kind !== 'hand') continue;
    const x1 = (e.a.x - T.cam.x) * T.cam.k + T.mx, y1 = (e.a.y - T.cam.y) * T.cam.k + T.h / 2, dx = (e.b.x - e.a.x) * T.cam.k, dy = (e.b.y - e.a.y) * T.cam.k, u = Math.max(0, Math.min(1, ((px - x1) * dx + (py - y1) * dy) / (dx * dx + dy * dy || 1))), d = Math.hypot(x1 + u * dx - px, y1 + u * dy - py); if (d < bd) { bd = d; best = e; } } return best; };
  cv.onpointerdown = (e) => { if (e.button) return; const [x, y] = at(e); T.fly = null; traceChip(T, null); const n = hit(x, y); if (e.shiftKey && n) T.pull = { from: n, to: null, x, y }; down = { x, y, n: hit(x, y), cx: T.cam.x, cy: T.cam.y, moved: false }; cv.setPointerCapture(e.pointerId); };
  cv.onpointermove = (e) => {
    const [x, y] = at(e);
    if (!down) { const n = hit(x, y); cv.style.cursor = n || line(x, y) ? 'pointer' : T.conn ? 'crosshair' : ''; if (n !== T.hover) { T.hover = n; traceDraw(); } return; }
    if (!down.moved && Math.hypot(x - down.x, y - down.y) < 5) return; down.moved = true;
    if (T.pull) { const n = hit(x, y); T.pull.to = n === T.pull.from ? null : n; T.pull.x = x; T.pull.y = y; traceDraw(); return; }
    if (down.n) { T.drag = down.n; down.n.x = (x - T.mx) / T.cam.k + T.cam.x; down.n.y = (y - T.h / 2) / T.cam.k + T.cam.y; T.alpha = Math.max(T.alpha, .25); }
    else { T.cam.x = down.cx - (x - down.x) / T.cam.k; T.cam.y = down.cy - (y - down.y) / T.cam.k; }
    traceDraw();
  };
  cv.onpointerup = () => {
    const d = down, pull = T.pull; down = null; T.drag = null; T.pull = null; if (!d) return;
    if (pull && d.moved) { traceDraw(); if (pull.to) traceLink(pull.from.id, pull.to.id, true); return; }
    if (d.moved) return;
    const e = !d.n && line(d.x, d.y);
    if (e && !T.conn) traceChip(T, e, d.x, d.y); else if (d.n || !T.conn) tracePick(d.n);
  };
  cv.onpointercancel = () => { down = null; T.drag = null; T.pull = null; traceDraw(); };
  cv.onpointerleave = () => { if (!down && T.hover) { T.hover = null; traceDraw(); } };
  cv.ondblclick = (e) => { if (e.shiftKey || T.conn) return; const n = hit(...at(e)); if (n && n.kind === 'chat') openChat(n.ref.id); else if (n && n.kind === 'file' && n.state !== 'removed' && n.ref.words !== 'Outside your folders') viewFile(n.ref.id); };
  T.root.addEventListener('keydown', (e) => {
    if (e.key === 'Escape' && (T.conn || !T.chip.hidden)) { e.stopPropagation(); traceConnect(null); traceChip(T, null); cv.focus(); return; }
    if (e.key === 'Escape' && T.sel) { e.stopPropagation(); tracePick(null); cv.focus(); return; }
    if (e.target !== cv || e.metaKey) return;
    const s = 60 / T.cam.k, m = { ArrowLeft: [-s, 0], ArrowRight: [s, 0], ArrowUp: [0, -s], ArrowDown: [0, s] }[e.key];
    if (m) { T.cam.x += m[0]; T.cam.y += m[1]; traceDraw(); } else if (e.key === '+' || e.key === '=') traceZoom(T, 1.3); else if (e.key === '-') traceZoom(T, 1 / 1.3); else if (e.key === '0') traceFit(T); else return;
    e.preventDefault();
  });
  const [zi, zo, fit] = T.root.querySelectorAll('.tr-zoom button'); zi.onclick = () => traceZoom(T, 1.4); zo.onclick = () => traceZoom(T, 1 / 1.4); fit.onclick = () => traceFit(T);
}
// ---------- links made by hand: Shift and drag from dot to dot, or Connect to… in the panel and then the other dot ----------
async function traceLink(a, b, on) {
  const r = await post('/api/trace/link', { a, b, on }).catch(() => null), T = trace; if (!T) return;
  if (!r || r.error) { toast((r && r.error) || 'KARG could not save that link.'); return; }
  const name = (id) => T.byId.get(id)?.label || 'it'; toast(on ? `Connected ${name(a)} and ${name(b)}` : 'Link removed'); T.loading = false; traceLoad();
}
function traceConnect(n) {
  const T = trace; if (!T) return; T.conn = n ? n.id : null; T.ask.hidden = !n;
  if (n) { T.ask.firstElementChild.textContent = `Click what to connect to ${n.label}, or find it by name.`; T.cv.focus({ preventScroll: true }); traceFit(T); } else T.cv.style.cursor = '';
  traceDraw();
}
function traceChip(T, e, x, y) {                           // on a clicked line: what it joins, and Remove
  T.chip.hidden = !e; if (!e) return; const [t, b] = T.chip.children; t.textContent = `${e.a.label} and ${e.b.label}`;
  b.onclick = () => { traceChip(T, null); traceLink(e.a.id, e.b.id, false); T.cv.focus(); }; const w = T.chip.offsetWidth;
  T.chip.style.left = Math.max(8, Math.min(T.w - w - 8, x - w / 2)) + 'px'; T.chip.style.top = Math.min(T.h - 50, y + 12) + 'px'; b.focus({ preventScroll: true });
}
function tracePick(n, fly) {
  const T = trace; if (!T) return; traceChip(T, null);
  if (T.conn && n) { const a = T.conn; if (n.id === a) return; traceConnect(null); traceLink(a, n.id, true); n = T.byId.get(a); fly = false; } else if (T.conn) traceConnect(null); T.sel = n; T.hover = null; tracePanel(T);
  if (n && n.kind === 'folder') { const all = new Set([n]); n.near.forEach((c) => { if (c.kind !== 'folder') { all.add(c); if (c.kind === 'chat') c.near.forEach((f) => { if (f.kind === 'file') all.add(f); }); } }); traceFit(T, [...all]); }
  else if (n && (fly || T.cam.k < 1.1)) traceFly(T, { x: n.x, y: n.y, k: Math.max(T.cam.k, n.kind === 'file' ? 2 : 1.5) });
  traceDraw();
}
function traceSearch(T) {
  const box = T.root.querySelector('.tr-find input'), list = T.root.querySelector('#tr-list'); let at = -1;
  const shut = () => { list.hidden = true; at = -1; box.setAttribute('aria-expanded', 'false'); box.removeAttribute('aria-activedescendant'); };
  const draw = () => {
    const q = box.value.trim().toLowerCase(), found = T.nodes.filter((n) => (q ? n.label.toLowerCase().includes(q) : n.kind === 'folder')).slice(0, 12); list.innerHTML = ''; at = -1;
    found.forEach((n, i) => { const b = el('div', 'tr-hit', '<span class="t"></span><span class="d"></span>'); b.id = 'tr-hit-' + i; b.setAttribute('role', 'option'); b.children[0].textContent = n.label; b.children[1].textContent = n.kind[0].toUpperCase() + n.kind.slice(1); b.onmousedown = (e) => { e.preventDefault(); go(n); }; b._n = n; list.appendChild(b); });
    if (!found.length) list.appendChild(el('div', 'tr-none')).textContent = q ? 'Nothing has that name.' : 'No folders yet.';
    list.hidden = false; box.setAttribute('aria-expanded', 'true');
  };
  const go = (n) => { box.value = ''; shut(); tracePick(n, true); const b = T.side.querySelector('button'); if (b) b.focus(); };
  box.oninput = draw; box.onfocus = draw; box.onblur = shut;
  box.onkeydown = (e) => {
    const h = [...list.querySelectorAll('.tr-hit')];
    if (e.key === 'ArrowDown' || e.key === 'ArrowUp') { e.preventDefault(); if (!h.length) return; at = (at + (e.key === 'ArrowDown' ? 1 : -1) + h.length) % h.length; h.forEach((x, i) => x.setAttribute('aria-selected', String(i === at))); box.setAttribute('aria-activedescendant', h[at].id); h[at].scrollIntoView({ block: 'nearest' }); }
    else if (e.key === 'Enter' && h.length) { e.preventDefault(); go(h[Math.max(0, at)]._n); }
    else if (e.key === 'Escape' && !list.hidden) { e.stopPropagation(); box.value = ''; shut(); T.cv.focus(); }
  };
}

// ---------- the panel ----------
function traceRow(n, words) {
  const b = el('button', 'tr-row', '<i></i><span class="t"></span><span class="d"></span>'); b.type = 'button'; b.children[0].className = `k-${n.kind} ${n.state}`;
  b.children[1].textContent = n.label; b.children[1].title = n.label; b.children[2].textContent = words; b.onclick = () => tracePick(n, true); return b;
}
function tracePanel(T) {
  const n = T.sel, s = T.side, stamp = n && JSON.stringify([n.id, n.label, n.state, n.ref, n.near.length, n.hand.map((x) => x.id)]);
  if (!n) { s.hidden = true; s.innerHTML = ''; T.stamp = ''; return; }
  if (T.stamp === stamp && !s.hidden) return; const same = T.shown === n.id && !s.hidden; T.stamp = stamp; T.shown = n.id;
  const keep = same ? s.scrollTop : 0; s.hidden = false; s.innerHTML = '';
  const head = s.appendChild(el('div', 'tr-head', '<div class="grow"><p class="k"></p><h2></h2></div><button type="button" class="ghost icon" aria-label="Close details"><svg viewBox="0 0 20 20" aria-hidden="true"><path d="M5.5 5.5l9 9M14.5 5.5l-9 9"/></svg></button>'));
  head.querySelector('.k').textContent = { folder: 'Folder', chat: n.ref.task ? 'Agent task' : 'Chat', file: 'File' }[n.kind]; head.querySelector('h2').textContent = n.label; head.querySelector('button').onclick = () => { tracePick(null); T.cv.focus(); };
  const p = (cls, t) => { const x = s.appendChild(el('p', cls)); x.textContent = t; return x; }, h = (t) => { s.appendChild(el('h3')).textContent = t; };
  const acts = (list) => { const r = s.appendChild(el('div', 'tr-acts')); list.filter(Boolean).forEach(([t, f], i) => { const b = el('button', 'btn' + (i ? '' : ' primary'), ''); b.type = 'button'; b.textContent = t; b.onclick = f; r.appendChild(b); }); return r; };
  const mine = () => {
    if (n.hand.length) h('Your links');
    n.hand.forEach((x) => { const r = s.appendChild(el('div', 'tr-mine')), b = el('button', 'ghost', 'Remove'); r.appendChild(traceRow(x, x.kind[0].toUpperCase() + x.kind.slice(1))); b.type = 'button'; b.setAttribute('aria-label', 'Remove the link to ' + x.label); b.onclick = () => traceLink(n.id, x.id, false); r.appendChild(b); });
    const c = s.querySelector('.tr-acts').appendChild(el('button', 'btn', 'Connect to…')); c.type = 'button'; c.title = 'Or hold Shift and drag from one dot to another'; c.onclick = () => traceConnect(n);
  };
  const of = (kind) => n.near.filter((x) => x.kind === kind);
  if (n.kind === 'folder') {
    p('path', tilde(n.ref.path)); if (n.state === 'error') p('state error', 'This folder is not on your Mac any more');
    acts([n.state !== 'error' && ['New chat here', () => newChat(n.ref.path)], native && n.state !== 'error' && ['Show in Finder', () => fileAct('revealFile', n.ref.path)]]); mine();
    const chats = of('chat').sort((a, b) => b.ref.updated - a.ref.updated), tied = T.edges.filter((e) => e.kind === 'tie' && (e.a === n || e.b === n)).map((e) => (e.a === n ? e.b : e.a));
    if (tied.length) { h('Connected folders'); tied.forEach((f) => s.appendChild(traceRow(f, ''))); }
    h(plural(chats.length, 'chat')); chats.slice(0, 100).forEach((c) => s.appendChild(traceRow(c, ago(c.ref.updated))));
  } else if (n.kind === 'chat') {
    const f = of('folder')[0]; p('path', [f && 'In ' + f.label, ago(n.ref.updated)].filter(Boolean).join(', ')); if (n.state === 'error') p('state error', 'Its last file or terminal step stopped with an error');
    acts([['Open this chat', () => openChat(n.ref.id)]]); mine(); const files = of('file').sort((a, b) => b.ref.t - a.ref.t);
    h(files.length ? plural(files.length, 'file') : 'No files'); if (!files.length) p('path', 'This chat did not make or change any.'); files.forEach((x) => s.appendChild(traceRow(x, x.ref.words)));
  } else {
    p('state ' + n.state, n.ref.words); const wait = p('path', 'Reading what happened'); s.scrollTop = keep;
    traceGet('/api/trace/file', { path: n.ref.id }).then((d) => { if (trace !== T || T.sel?.id !== n.id || T.stamp !== stamp) return; wait.remove(); if (!d) { p('path', 'KARG has no record of this file any more.'); return; } traceFile(T, n, d, s, p, h, acts, mine); s.scrollTop = keep; });
    return;
  }
  s.scrollTop = keep;
}
function traceFile(T, n, d, s, p, h, acts, mine) {
  const x = d.steps[0], back = d.steps.find((q) => q.chat && q.step);
  p('say', `${x.say}, ${ago(x.t)}`); if (d.asked) p('asked', `You asked: “${d.asked}”`);
  acts([back && ['Go to this point in the chat', () => traceJump(back.chat, back.step)], d.exists && ['Open', () => fileAct('openFile', d.id)], d.exists && native && ['Show in Finder', () => fileAct('revealFile', d.id)]]); mine();
  const ext = (d.name.split('.').pop() || '').toLowerCase();
  if (d.exists && ext === 'pdf') { h('Preview'); const f = el('iframe', 'tr-pdf'); f.title = 'Preview of ' + d.name; f.src = fileUrl(d.id); s.appendChild(f); }
  else if (d.exists && ['png', 'jpg', 'jpeg', 'gif', 'webp', 'svg'].includes(ext)) { h('Preview'); const i = el('img', 'tr-img'); i.alt = 'Preview of ' + d.name; i.src = fileUrl(d.id); s.appendChild(i); }
  else if (d.diff) {
    h('Last change'); const pre = s.appendChild(el('pre', 'tr-diff')); pre.tabIndex = 0; if (!d.diff.length) pre.textContent = 'No difference from before.';
    d.diff.forEach((l) => { pre.appendChild(el('span', l[0] === '+' ? 'add' : l[0] === '-' ? 'del' : l.startsWith('@@') ? 'at' : '')).textContent = (l.startsWith('@@') ? (l.includes('not shown') ? 'More changes are not shown' : '⋯') : l) + '\n'; });
  } else if (d.text != null) { h('Preview'); const pre = s.appendChild(el('pre', 'tr-diff')); pre.tabIndex = 0; pre.textContent = d.text + (d.cut ? '\n…' : ''); }
  else if (d.exists) p('path', 'No preview for this kind of file. Open shows it in its own app.');
  const im = T.edges.filter((e) => e.kind === 'import' && (e.a === n || e.b === n)); if (im.length) { h('Linked files'); im.forEach((e) => s.appendChild(traceRow(e.a === n ? e.b : e.a, e.a === n ? 'used by this file' : 'uses this file'))); }
  h('History'); d.steps.forEach((q) => { const c = q.chat && T.byId.get('c:' + q.chat), b = el(c ? 'button' : 'div', 'tr-row', '<span class="t"></span><span class="d"></span>'); if (c) { b.type = 'button'; b.title = c.label; b.onclick = () => traceJump(q.chat, q.step); } b.children[0].textContent = q.say; b.children[1].textContent = ago(q.t); s.appendChild(b); });
}

// ---------- back to the exact step in the chat ----------
let jumpTo = null;
function traceJump(chat, step) {
  if (chat !== curChat.id && busy) { toast('Wait for KARG to finish this reply first.'); return; }
  jumpTo = step; if (chat === curChat.id) { showPage(null); traceLand(); } else openChat(chat);
}
function traceLand() {                                   // called once the chat is drawn
  const step = jumpTo; jumpTo = null; if (!step) return;
  setTimeout(() => { const t = tools[step]; if (!t) { toast('That step is no longer in the chat.'); return; } t.scrollIntoView({ block: 'center' }); t.classList.add('landed'); setTimeout(() => t.classList.remove('landed'), 2600); }, 90);
}
