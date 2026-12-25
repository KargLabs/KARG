// Turns the history into positions. The same history always gives the same map.
// Older chats orbit in a flat ring around an empty middle; newer ones stream out from its edge.
const TAU = Math.PI * 2;
export function hash(s) { let h = 2166136261; for (let i = 0; i < s.length; i++) h = Math.imul(h ^ s.charCodeAt(i), 16777619); return h >>> 0; }
const rand = (n) => { n = Math.imul(n ^ (n >>> 15), 0x2c1b3c6d); n = Math.imul(n ^ (n >>> 12), 0x297a2d39); return ((n ^ (n >>> 15)) >>> 0) / 4294967296; };
const norm = (v) => { const l = Math.hypot(...v) || 1; return [v[0] / l, v[1] / l, v[2] / l]; };
const cross = (a, b) => [a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0]];
const smooth = (a, b, x) => { x = Math.min(1, Math.max(0, (x - a) / (b - a))); return x * x * (3 - 2 * x); };

export const COLORS = {
  claude: [255, 138, 76], 'claude-app': [255, 184, 128], codex: [95, 211, 154], chatgpt: [172, 226, 178],
  antigravity: [99, 188, 236], karg: [255, 96, 158],
  copilot: [112, 140, 255], grok: [236, 238, 242], opencode: [240, 214, 92], cursor: [72, 214, 206], other: [196, 186, 240],
};
export const colorOf = (s) => COLORS[s] || COLORS.other;
export const newestColor = (s) => colorOf(s).map((c, i) => Math.round(c * 0.4 + [255, 240, 150][i] * 0.6));
const FILE = [214, 220, 226];
const INNER = 12.6, OUTER = 28;          // the streams
const RING = [5.4, 12.4], RING_SHARE = 0.62;   // the ring, and how much of the history it holds
const DRIFT = 0.012;                     // how fast the streams turn; the ring turns faster toward the middle
const orbit = (r) => 0.15 * Math.pow(RING[0] / r, 1.5);
const MAX_DOTS = 3e6;

export function build(graph, rows) {
  const S = graph.sessions, count = rows.length / 4;
  const index = new Map(S.map((s, i) => [s.id, i]));
  for (const s of S) { s.turns = []; s.steps = 0; }
  for (let i = 0; i < count; i++) { const s = S[rows[i * 4 + 1]]; s.turns.push(i); s.steps += rows[i * 4 + 3] >>> 1; }

  // Half by date and half by order, so that a quiet month does not leave a hole and a busy day is not a clump.
  const t0 = count ? rows[2] : 0, t1 = count ? rows[(count - 1) * 4 + 2] : 1, span = Math.max(1, t1 - t0);
  const age = (sec) => {
    let a = 0, b = count;
    while (a < b) { const m = (a + b) >> 1; if (rows[m * 4 + 2] < sec) a = m + 1; else b = m; }
    return 0.4 * Math.min(1, Math.max(0, (sec - t0) / span)) + 0.6 * (a / Math.max(1, count));
  };

  // Each project gets its own direction; its chats fan out around it.
  const projects = new Map();
  for (const s of S) { const p = projects.get(s.project) || { name: s.project, prompts: 0, sessions: [] }; p.prompts += s.turns.length; p.sessions.push(s); projects.set(s.project, p); }
  const order = [...projects.values()].sort((a, b) => b.prompts - a.prompts || (a.name < b.name ? -1 : 1));
  order.forEach((p, i) => {
    const y = 0.78 * (((i * 0.618034 + 0.52) % 1) * 2 - 1), a = i * 2.399963 + 0.7;
    p.dir = [Math.cos(a) * Math.sqrt(1 - y * y), y, Math.sin(a) * Math.sqrt(1 - y * y)];
    p.cone = Math.min(0.75, 0.1 + 0.085 * Math.sqrt(p.sessions.length));
  });

  const curve = (s, u, k = 0) => {
    if (s.ring) {
      const j = (n) => rand(k * 5 + n + s.seed) - 0.5, r = Math.max(RING[0] - 0.3 * rand(k * 5 + s.seed), s.ra + (s.rb - s.ra) * u + (j(1) + j(2)) * s.wr);
      const a = s.a0 + s.arc * u + j(3) * Math.min(0.12, s.arc * 0.1);
      return [Math.cos(a) * r, (j(4) + j(0)) * 0.035 * r, Math.sin(a) * r];
    }
    if (s.root) {
      const l = s.len * u, c = Math.sin(u * 2.4 + s.phase) * 0.3 * u;
      const w = 0.12 + 0.35 * u;
      return [0, 1, 2].map((d) => s.root[d] + s.dir[d] * l + s.side[d] * c + (rand(k * 3 + d + s.seed) - 0.5) * w * (u > 0 ? 1 : 0));
    }
    const r = s.r0 + (s.r1 - s.r0) * u;
    return along(s, r, k);
  };
  const along = (s, r, k) => {
    const rise = smooth(INNER - 1, 21, r), twist = -0.75 * Math.log(r / 10);
    let d = [s.dir[0], s.dir[1] * (0.08 + 0.92 * rise), s.dir[2]];
    d = norm(d);
    const c = Math.cos(twist), n = Math.sin(twist);
    d = [d[0] * c - d[2] * n, d[1], d[0] * n + d[2] * c];
    const spread = (0.05 + s.wide * smooth(INNER, OUTER, r)) * (0.35 + 0.65 * Math.abs(Math.sin(r * 0.31 + s.phase)));
    const a = rand(k * 7 + s.seed) * TAU, m = Math.sqrt(rand(k * 7 + 1 + s.seed)) * spread * (1 + 0.3 * Math.sin(r * 0.9 + k));
    const e = norm(cross(d, [0, 1, 0.01])), f = cross(d, e), wave = 0.35 * rise * Math.sin(r * 0.42 + s.phase);
    return [0, 1, 2].map((i) => d[i] * r + e[i] * (Math.cos(a) * m + wave) + f[i] * Math.sin(a) * m);
  };

  // The oldest chats fill the ring, oldest innermost. The newest chat of a project always stays outside it.
  const rootOf = (s) => { for (let i = 0; i < 12 && s.parent && index.has(s.parent) && S[index.get(s.parent)] !== s; i++) s = S[index.get(s.parent)]; return s; };
  for (const s of S) s.load = 0;
  for (const s of S) rootOf(s).load += s.turns.length * 2 + s.steps;
  const roots = S.filter((s) => s.load && rootOf(s) === s).sort((a, b) => a.updated - b.updated), whole = roots.reduce((n, s) => n + s.load, 0);
  const pool = roots.filter((s) => !s.newest), ringed = [];
  let held = 0;
  for (const s of pool.length || roots.length < 3 ? pool : roots.slice(0, roots.length >> 1)) { if (held >= whole * RING_SHARE) break; ringed.push(s); held += s.load; }
  const reach = (f) => RING[0] + (RING[1] - RING[0]) * Math.pow(f, 1.35);
  let used = 0;
  ringed.forEach((s, i) => {
    s.ring = true; s.ra = reach(used / held); s.rb = reach((used += s.load) / held);
    const band = s.rb - s.ra; s.wr = Math.max(0.55, Math.min(1.1, band));
    s.a0 = i * 2.399963; s.arc = Math.max(0.12, TAU * Math.min(3, band / s.wr)); s.spin = orbit((s.ra + s.rb) / 2);
  });
  const edge = ringed.length ? age(ringed.at(-1).updated / 1000) : 0, fresh = (sec) => Math.max(0, (age(sec) - edge) / Math.max(0.05, 1 - edge));

  const later = [];
  for (const p of order) for (const [i, s] of p.sessions.entries()) {
    s.seed = hash(s.id) & 0xffffff; s.phase = rand(s.seed) * TAU;
    const parent = s.parent && index.has(s.parent) ? S[index.get(s.parent)] : null;
    if (parent && parent !== s) { later.push([s, parent]); continue; }
    if (s.ring) continue;
    s.spin = DRIFT;
    const a = i * 2.399963 + p.name.length, m = p.cone * Math.sqrt((i + 0.5) / p.sessions.length);
    const e = norm(cross(p.dir, [0, 1, 0.01])), f = cross(p.dir, e);
    s.dir = norm([0, 1, 2].map((d) => p.dir[d] + e[d] * Math.cos(a) * m + f[d] * Math.sin(a) * m));
    s.wide = Math.min(2.6, 0.18 + 0.11 * Math.sqrt(s.turns.length));
    const start = fresh(s.started / 1000), end = fresh(s.updated / 1000);
    s.r0 = INNER + (OUTER - INNER - 2) * start;
    s.r1 = Math.min(OUTER + 3, Math.max(INNER + (OUTER - INNER) * end, s.r0 + Math.min(9, 0.7 + 0.5 * Math.sqrt(s.turns.length + s.steps / 8))));
  }
  // Helper agents branch off the chat that started them, at the moment they were started.
  for (let pass = 0; later.length && pass < 12; pass++) for (let i = later.length - 1; i >= 0; i--) {
    const [s, p] = later[i];
    if (!p.dir && !p.ring) { if (pass < 11) continue; p.dir = [1, 0, 0]; p.r0 = 14; p.r1 = 16; p.wide = 0.3; p.spin = DRIFT; }
    later.splice(i, 1); s.spin = p.spin;
    const from = Math.min(1, Math.max(0, (s.started - p.started) / Math.max(1, p.updated - p.started)));
    if (p.ring) { s.ring = true; s.ra = s.rb = p.ra + (p.rb - p.ra) * from; s.wr = p.wr; s.a0 = p.a0 + p.arc * from; s.arc = Math.min(TAU, 0.12 + 0.004 * (s.turns.length * 2 + s.steps)); continue; }
    s.root = curve(p, from, 1);
    const out = norm(s.root), side = norm([rand(s.seed + 5) - 0.5, rand(s.seed + 6) - 0.5, rand(s.seed + 7) - 0.5]);
    s.dir = norm([0, 1, 2].map((d) => out[d] * 0.55 + side[d])); s.side = norm(cross(s.dir, out));
    s.len = 1.2 + 0.4 * Math.sqrt(s.turns.length + s.steps / 6);
  }

  /* dots */
  const steps = S.reduce((n, s) => n + s.steps, 0), share = Math.min(1, Math.max(0, MAX_DOTS - count * 2 - graph.files.length) / Math.max(1, steps));
  const cap = count * 2 + graph.files.length + Math.ceil(steps * share) + 16;
  const pos = new Float32Array(cap * 3), rgb = new Uint8Array(cap * 4), size = new Float32Array(cap), time = new Float32Array(cap), spin = new Float32Array(cap);
  const owner = new Int32Array(cap), sess = new Int32Array(cap), at = new Map(), born = (sec) => (sec - t0) / span;
  let n = 0;
  const dot = (p, c, bright, big, when, turn, si) => {
    pos.set(p, n * 3); rgb[n * 4] = c[0]; rgb[n * 4 + 1] = c[1]; rgb[n * 4 + 2] = c[2]; rgb[n * 4 + 3] = bright;
    size[n] = big; time[n] = when; owner[n] = turn; sess[n] = si; spin[n] = S[si].spin; return n++;
  };
  // Prompts first, so that they can be found quickly under the pointer.
  S.forEach((s, si) => {
    const c = s.newest ? newestColor(s.ai || s.source) : colorOf(s.ai || s.source), total = s.turns.length;
    s.turns.forEach((i, k) => {
      const p = curve(s, total > 1 ? k / total : 0.02, i + 2);
      at.set(rows[i * 4], { p, si, spin: s.spin, when: born(rows[i * 4 + 2]), dot: n });
      dot(p, c, s.kind === 'main' ? 215 : 140, s.kind === 'main' ? 1 : 0.62, born(rows[i * 4 + 2]), rows[i * 4], si);
    });
  });
  const prompts = n;
  S.forEach((s, si) => {
    const c = s.newest ? newestColor(s.ai || s.source) : colorOf(s.ai || s.source), total = s.turns.length;
    s.turns.forEach((i, k) => {
      const id = rows[i * 4], when = born(rows[i * 4 + 2]), flags = rows[i * 4 + 3], many = Math.floor((flags >>> 1) * share);
      if (flags & 1) dot(curve(s, (k + 0.4) / total, i + 2), c, 105, 0.6, when, id, si);
      for (let j = 0; j < many && n < cap; j++) dot(curve(s, (k + (j + 0.5) / many) / total, i * 131 + j), c, 70, 0.36, when, id, si);
    });
  });

  /* fibers */
  const L = { pos: [], rgb: [], meta: [], sess: [], spin: [] };
  const line = (pts, c, a, si, when, seed) => {
    for (let i = 1; i < pts.length; i++) for (const j of [i - 1, i]) {
      L.pos.push(...pts[j]); L.rgb.push(c[0], c[1], c[2], Array.isArray(a) ? a[j] : a);
      L.meta.push(j / (pts.length - 1), when[0] + (when[1] - when[0]) * (j / (pts.length - 1)), seed); L.sess.push(si); L.spin.push(S[si].spin);
    }
  };
  const strands = Math.min(26, Math.max(2, 2600 / Math.max(1, S.length)));
  S.forEach((s, si) => {
    const c = s.newest ? newestColor(s.ai || s.source) : colorOf(s.ai || s.source), w = [born(s.started / 1000), born(s.updated / 1000)];
    const huge = S.length > 6000, many = Math.max(huge ? 1 : 2, Math.round(strands * (s.root ? 0.3 : 0.45 + Math.min(0.9, s.turns.length / 60))));
    for (let k = 0; k < many; k++) {
      const pts = [], alpha = [], N = huge ? 10 : s.root ? 12 : s.ring ? Math.ceil(8 + s.arc * 9) : 34;
      for (let j = 0; j <= N; j++) {
        const u = j / N;
        if (s.ring) { const r = s.ra + (s.rb - s.ra) * u + (rand(k * 3 + s.seed) - 0.5) * 1.6 * s.wr, a = s.a0 + s.arc * u; pts.push([Math.cos(a) * r, (rand(k * 3 + 1 + s.seed) - 0.5) * 0.04 * r, Math.sin(a) * r]); alpha.push(26 * Math.sin(Math.PI * (0.1 + 0.8 * u))); }
        else if (s.root) { pts.push(curve(s, u, k + 900)); alpha.push(60 * (1 - u * 0.7)); }
        else { const r = INNER - 1.5 + (s.r1 * (0.86 + 0.14 * rand(k + s.seed)) - INNER + 1.5) * u; pts.push(along(s, r, k + 900)); alpha.push((r < s.r0 ? 24 : 58) * (1 - 0.5 * u) * smooth(INNER - 1.8, INNER + 3, r)); }
      }
      line(pts, c, alpha, si, w, rand(k * 31 + s.seed));
    }
  });
  const arc = (a, b, bend, seed) => {
    const mid = [0, 1, 2].map((d) => (a[d] + b[d]) / 2 * bend + (rand(seed + d) - 0.5) * 1.4), out = [];
    for (let i = 0; i <= 14; i++) { const u = i / 14, v = 1 - u; out.push([0, 1, 2].map((d) => v * v * a[d] + 2 * u * v * mid[d] + u * u * b[d])); }
    return out;
  };
  for (const [a, b, weight] of graph.links) {
    const ia = index.get(a), ib = index.get(b), x = S[ia], y = S[ib];
    if (!x?.turns.length || !y?.turns.length || x.spin !== y.spin) continue;   // chats on different orbits drift apart, so no line can join them
    const w = Math.max(born(x.started / 1000), born(y.started / 1000));
    for (let k = 0; k < 5; k++) line(arc(curve(x, rand(k + x.seed), k), curve(y, rand(k + y.seed), k), 0.72, x.seed + k * 9), [150, 158, 168], 7 + 22 * weight, ia, [w, w], rand(k + y.seed));
  }

  /* files */
  const files = [];
  for (const [path, ids] of graph.files) {
    const found = ids.map((i) => at.get(i)).filter(Boolean), last = found.at(-1);
    if (!last) continue;
    const ring = S[last.si].ring, near = (x) => !ring || Math.hypot(x.p[0] - last.p[0], x.p[2] - last.p[2]) < 3;
    const hits = found.filter((x) => x.spin === last.spin && near(x));
    const few = hits.length > 14 ? hits.filter((_, i) => i % Math.ceil(hits.length / 14) === 0) : hits, h = hash(path);
    const p = [0, 1, 2].map((d) => few.reduce((s, x) => s + x.p[d], 0) / few.length * 1.03 + (rand(h + d) - 0.5) * (ring ? (d === 1 ? 0.4 : 0.8) : 1.5));
    const when = Math.min(...found.map((x) => x.when));
    files[n] = path;
    dot(p, FILE, 150, 0.55 + Math.min(0.6, found.length * 0.04), when, ids.at(-1), last.si);
    for (const x of few) line([p, x.p], FILE, few.length > 1 ? 24 : 14, x.si, [x.when, x.when], 0.5);
  }
  const labels = order.filter((p) => p.sessions.some((s) => !s.root)).slice(0, 9).map((p) => {
    const m = p.sessions.filter((s) => !s.root).sort((a, b) => !!a.ring - !!b.ring || b.turns.length - a.turns.length)[0];
    return { name: p.name, spin: m.spin, at: m.ring ? curve(m, 0.5) : along(m, Math.min(OUTER + 4, m.r1 + 1.2), 0) };
  });
  const cut = (a) => a.subarray(0, n), many = (a) => a.subarray(0, n * 3);
  return { n, prompts, pos: many(pos), rgb: rgb.subarray(0, n * 4), size: cut(size), time: cut(time), spin: cut(spin), owner: cut(owner), sess: cut(sess), at, files, labels, t0, t1,
    lines: { n: L.sess.length, pos: new Float32Array(L.pos), rgb: new Uint8Array(L.rgb), meta: new Float32Array(L.meta), sess: new Int32Array(L.sess), spin: new Float32Array(L.spin) } };
}
